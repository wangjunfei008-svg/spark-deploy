"""sparkctl: SSH-friendly CLI sharing the exact same engine as the Web UI."""

from __future__ import annotations

import os
from typing import Literal, Optional

import typer
import uvicorn
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from spark_deploy.core.deployer import DeployConflictError
from spark_deploy.core.runtime import get_runtime
from spark_deploy.models.schemas import (
    BackupCreateRequest,
    BenchmarkRequest,
    DeployRequest,
    RestoreRequest,
)
from spark_deploy.presets.catalog import get_presets

app = typer.Typer(
    name="sparkctl",
    help="SparkDeploy CLI · NVIDIA DGX Spark (GB10 / 128GB UMA) 部署、自检与备份管理工具",
    no_args_is_help=True,
)
backup_app = typer.Typer(help="分层备份与安全恢复管理")
app.add_typer(backup_app, name="backup")

console = Console()


@app.command()
def inspect() -> None:
    """自动检测 DGX Spark 硬件、UMA 统一内存分布、存储与局域网 SSH 状态。"""
    rt = get_runtime()
    profile = rt.profiler.inspect(allocated_services=rt.deployer.get_allocated_map())

    mode_badge = "[bold green]REAL[/]" if profile.provider_mode == "real" else "[bold yellow]MOCK (DGX Spark 仿真)[/]"
    console.print(
        Panel.fit(
            f"[bold]NVIDIA DGX Spark 硬件画像[/]  |  模式: {mode_badge}\n"
            f"GPU: [cyan]{profile.gpu.name}[/] ({profile.gpu.compute_capability}, Driver {profile.gpu.driver_version}, CUDA {profile.gpu.cuda_version})\n"
            f"OS : {profile.runtime.os_name} ({profile.runtime.arch}, {profile.runtime.cpu_cores} cores)\n"
            f"SSH: [bold green]{profile.network.ssh_command}[/]  |  Web: [bold underline]{profile.network.web_url}[/]",
            title="SparkDeploy Inspect",
            border_style="green",
        )
    )

    mem = profile.memory
    mem_table = Table(title="统一内存 (UMA) 状态", box=box.SIMPLE_HEAVY)
    mem_table.add_column("指标", style="bold")
    mem_table.add_column("数值", justify="right")
    mem_table.add_column("说明")
    mem_table.add_row("物理总内存", f"{mem.total_gib:.2f} GiB", "OS 可见统一内存池")
    mem_table.add_row("当前活跃占用", f"{mem.used_active_gib:.2f} GiB", f"压力等级: {mem.memory_pressure}")
    mem_table.add_row("Linux Page Cache", f"{mem.page_cache_gib:.2f} GiB", "偏高告警" if mem.page_cache_warning else "正常")
    mem_table.add_row("OS 预留保护余量", f"{mem.os_reserved_gib:.1f} GiB", "防止 UMA OOM 引发整机假死")
    mem_table.add_row("安全 AI 预算上限", f"[bold green]{mem.safe_ai_budget_gib:.2f} GiB[/]", "调度器强保护红线")
    mem_table.add_row("Swap 交换空间", f"{mem.swap_used_gib:.2f} / {mem.swap_total_gib:.2f} GiB", "已禁用(安全)" if mem.swap_total_gib == 0 else "建议关闭 Swap")
    console.print(mem_table)

    vol_table = Table(title="存储卷与外接盘", box=box.SIMPLE_HEAVY)
    vol_table.add_column("挂载点")
    vol_table.add_column("设备")
    vol_table.add_column("可用 / 总量", justify="right")
    vol_table.add_column("用途标记")
    for v in profile.storage:
        tag = "外接盘 (适合L2冷备)" if v.is_removable else ("推荐模型盘" if v.recommended_for_models else "本地卷")
        vol_table.add_row(v.mount_point, v.device, f"{v.free_gib:.1f} / {v.total_gib:.1f} GiB", tag)
    console.print(vol_table)

    if profile.warnings:
        console.print("\n[bold yellow]告警提示:[/]")
        for w in profile.warnings:
            console.print(f"  [yellow]![/] {w}")
    if profile.recommendations:
        console.print("\n[bold green]优化建议:[/]")
        for r in profile.recommendations:
            console.print(f"  [green]•[/] {r}")


@app.command()
def presets() -> None:
    """查看内置的 A / C / D 高性能预设配方与默认配置。"""
    rt = get_runtime()
    profile = rt.profiler.inspect(allocated_services=rt.deployer.get_allocated_map())
    table = Table(title="DGX Spark 内置高性能部署模板", box=box.ROUNDED)
    table.add_column("编号", style="bold green")
    table.add_column("ID", style="cyan")
    table.add_column("名称")
    table.add_column("默认内存估算", justify="right")
    table.add_column("默认端口")
    for p in get_presets(rt.config, profile):
        ports_str = ", ".join(f"{k}:{v}" for k, v in p.default_ports.items())
        table.add_row(p.code, p.id, f"{p.name}\n[dim]{p.subtitle}[/]", f"{p.default_memory_gib:.0f} GiB", ports_str)
    console.print(table)


@app.command()
def deploy(
    preset_id: Literal["vllm", "pytorch", "comfyui"] = typer.Argument(..., help="要部署的预设 ID: vllm / pytorch / comfyui"),
    model: Optional[str] = typer.Option(None, "--model", "-m", help="仅 vLLM: 指定 HuggingFace 模型 ID"),
    stop_conflicting: bool = typer.Option(False, "--stop-conflicting", help="遇到 UMA 内存冲突时自动停止旧服务"),
    force_concurrent: bool = typer.Option(False, "--force-concurrent", help="跳过 UMA 防死机互斥保护强行并行"),
    no_drop_caches: bool = typer.Option(False, "--no-drop-caches", help="跳过部署前自动清理 Page Cache"),
) -> None:
    """使用默认优化配置或指定参数一键部署服务栈。"""
    rt = get_runtime()
    cfg: dict = {}
    if model and preset_id == "vllm":
        cfg["model_id"] = model

    req = DeployRequest(
        preset_id=preset_id,
        config=cfg,
        stop_conflicting=stop_conflicting,
        force_concurrent=force_concurrent,
        drop_caches=not no_drop_caches,
    )
    try:
        res = rt.deployer.deploy(req)
    except DeployConflictError as exc:
        console.print(f"[bold red]UMA 防死机互斥保护已拦截部署:[/] {exc.conflict.message}")
        console.print("提示: 可追加 [cyan]--stop-conflicting[/] 自动切换旧服务，或 [yellow]--force-concurrent[/] 强制并行。")
        raise typer.Exit(code=2)

    svc = res["service"]
    console.print(f"[bold green]部署成功:[/] {svc.name} ({svc.id}) · 分配内存约 {svc.allocated_memory_gib:.1f} GiB")
    for label, url in svc.urls.items():
        console.print(f"  → {label}: [bold underline cyan]{url}[/]")


@app.command()
def status() -> None:
    """查看所有已部署服务状态、内存预算与局域网访问入口。"""
    rt = get_runtime()
    services = rt.deployer.list_services()
    table = Table(title="SparkDeploy 服务状态", box=box.ROUNDED)
    table.add_column("编号")
    table.add_column("服务")
    table.add_column("状态")
    table.add_column("内存占用", justify="right")
    table.add_column("局域网入口")
    for s in services:
        color = {"running": "green", "stopped": "yellow", "error": "red"}.get(s.status, "dim")
        urls = "\n".join(f"{k}: {v}" for k, v in s.urls.items()) or "-"
        table.add_row(s.code, f"{s.name} ({s.id})", f"[{color}]{s.status}[/]", f"{s.allocated_memory_gib:.1f} GiB", urls)
    console.print(table)


@app.command()
def stop(service_id: Literal["vllm", "pytorch", "comfyui"]) -> None:
    """停止指定服务并释放统一内存。"""
    rt = get_runtime()
    res = rt.deployer.stop_service(service_id)
    console.print(f"[yellow]已停止[/] {service_id}: {res['logs'][-1] if res['logs'] else 'ok'}")


@app.command()
def start(
    service_id: Literal["vllm", "pytorch", "comfyui"],
    stop_conflicting: bool = typer.Option(False, "--stop-conflicting"),
    force_concurrent: bool = typer.Option(False, "--force-concurrent"),
) -> None:
    """启动已部署服务。"""
    rt = get_runtime()
    try:
        res = rt.deployer.start_service(service_id, stop_conflicting=stop_conflicting, force_concurrent=force_concurrent)
        console.print(f"[green]已启动[/] {service_id} -> {res['service'].urls}")
    except DeployConflictError as exc:
        console.print(f"[bold red]UMA 冲突拦截:[/] {exc.conflict.message}")
        raise typer.Exit(code=2)


@app.command()
def logs(service_id: Literal["vllm", "pytorch", "comfyui"], tail: int = typer.Option(60, "--tail", "-n")) -> None:
    """查看指定服务的运行日志。"""
    rt = get_runtime()
    lines = rt.deployer.get_logs(service_id, tail=tail)
    if not lines:
        console.print("[dim]暂无日志[/]")
        return
    for line in lines:
        console.print(line)


@app.command()
def doctor() -> None:
    """运行 Spark Doctor 深度自检（排查锁频、Page Cache 泄漏、Swap 风险与内核静默回退）。"""
    rt = get_runtime()
    report = rt.doctor.run_diagnostics(allocated_services=rt.deployer.get_allocated_map())
    table = Table(title=f"Spark Doctor 诊断报告 (总体: {report.overall_status.upper()})", box=box.ROUNDED)
    table.add_column("状态", width=8)
    table.add_column("检查项")
    table.add_column("结论与建议")
    for item in report.checks:
        badge = {"pass": "[bold green]PASS[/]", "warn": "[bold yellow]WARN[/]", "fail": "[bold red]FAIL[/]"}[item.status]
        text = f"[bold]{item.summary}[/]\n{item.detail}"
        if item.remediation:
            text += f"\n[cyan]修复建议: {item.remediation}[/]"
        table.add_row(badge, item.title, text)
    console.print(table)


@app.command()
def benchmark(
    prompt_tokens: int = typer.Option(512, "--prompt-tokens"),
    output_tokens: int = typer.Option(128, "--output-tokens"),
) -> None:
    """对正在运行的 vLLM 服务执行轻量性能压测（TTFT & Tokens/s）。"""
    rt = get_runtime()
    svc = rt.deployer.get_service("vllm")
    try:
        res = rt.benchmark.run_vllm_benchmark(
            BenchmarkRequest(prompt_tokens=prompt_tokens, output_tokens=output_tokens),
            svc,
        )
    except Exception as exc:
        console.print(f"[red]压测失败:[/] {exc}")
        raise typer.Exit(code=1)

    console.print(
        Panel.fit(
            f"模型: [bold cyan]{res.model}[/] ({res.mode})\n"
            f"首字延迟 (TTFT): [bold]{res.ttft_ms:.1f} ms[/]\n"
            f"生成速度 (Decode): [bold green]{res.decode_tps:.1f} tok/s[/]\n"
            f"提示处理 (Prefill): [bold]{res.prefill_tps:.1f} tok/s[/]\n"
            f"说明: {res.note}",
            title="vLLM Benchmark",
            border_style="cyan",
        )
    )


@app.command()
def models() -> None:
    """扫描本地模型缓存与真实磁盘占用。"""
    rt = get_runtime()
    data = rt.models.scan_models(allocated_services=rt.deployer.get_allocated_map())
    table = Table(title=f"本地模型缓存 (共 {data['total_count']} 个 · 占用 {data['total_disk_gib']:.2f} GiB)", box=box.ROUNDED)
    table.add_column("ID", style="dim")
    table.add_column("模型名称", style="cyan")
    table.add_column("来源")
    table.add_column("量化")
    table.add_column("磁盘占用", justify="right")
    table.add_column("UMA 适配")
    for m in data["models"]:
        fit = "[green]可装入[/]" if m["fits_in_uma"] else "[red]超出预算[/]"
        table.add_row(m["id"], m["model_id"], m["source"], m["quantization"], f"{m['size_gib']:.2f} GiB", fit)
    console.print(table)


@app.command()
def recipes(sync: bool = typer.Option(False, "--sync", help="从上游 GitHub 仓库同步最新 DGX Spark 社区配方")) -> None:
    """查看或同步 DGX Spark 社区验证推理配方库。"""
    rt = get_runtime()
    data = rt.registry.sync(allow_network=True) if sync else rt.registry.list_recipes()
    table = Table(title=f"社区配方库 ({data['count']} 项 · 新增 {data['new_count']} 项)", box=box.ROUNDED)
    table.add_column("名称", style="bold")
    table.add_column("模型 ID", style="cyan")
    table.add_column("来源仓库")
    table.add_column("预计速度", justify="right")
    for r in data["recipes"]:
        badge = "✨ " if r["is_new"] else ""
        table.add_row(f"{badge}{r['name']}", r["model_id"], r["repo"], r["est_decode_tps"])
    console.print(table)


@backup_app.command("create")
def backup_create(
    tier: Literal["L1", "L2"] = typer.Option("L1", "--tier", help="L1 轻量核心快照 / L2 完整冷备"),
    label: str = typer.Option("", "--label", "-l"),
    target_type: Literal["local", "usb", "ssh"] = typer.Option("local", "--target-type"),
    target_path: Optional[str] = typer.Option(None, "--target-path"),
    ssh_target: Optional[str] = typer.Option(None, "--ssh-target"),
    include_weights: bool = typer.Option(False, "--include-weights"),
) -> None:
    """创建 L1 或 L2 备份快照。"""
    rt = get_runtime()
    rec = rt.backup.create_backup(
        BackupCreateRequest(
            tier=tier,
            label=label,
            target_type=target_type,
            target_path=target_path,
            ssh_target=ssh_target,
            include_models_weights=include_weights,
        )
    )
    console.print(
        f"[bold green]备份完成:[/] {rec.id} ({rec.tier}) · {rec.size_mb:.2f} MB -> {rec.archive_path}"
    )


@backup_app.command("list")
def backup_list() -> None:
    """列出全部历史备份快照。"""
    rt = get_runtime()
    records = rt.backup.list_backups()
    if not records:
        console.print("[dim]暂无备份记录[/]")
        return
    table = Table(title="历史备份快照", box=box.ROUNDED)
    table.add_column("ID", style="cyan")
    table.add_column("层级")
    table.add_column("标签")
    table.add_column("大小", justify="right")
    table.add_column("时间")
    for r in records:
        table.add_row(r.id, r.tier, r.label, f"{r.size_mb:.2f} MB", r.created_at)
    console.print(table)


@backup_app.command("restore")
def backup_restore(
    backup_id: str = typer.Argument(..., help="要恢复的备份 ID"),
    no_rollback: bool = typer.Option(False, "--no-rollback", help="跳过恢复前自动创建回滚点"),
) -> None:
    """从指定备份快照安全还原配置与数据。"""
    rt = get_runtime()
    res = rt.backup.restore_backup(
        RestoreRequest(backup_id=backup_id, create_rollback_snapshot=not no_rollback)
    )
    console.print(f"[bold green]{res.message}[/]")
    if res.rollback_backup_id:
        console.print(f"已自动创建恢复前回滚点: [cyan]{res.rollback_backup_id}[/]")
    if res.model_pull_commands:
        console.print("\n[bold]模型清单拉取命令:[/]")
        for cmd in res.model_pull_commands:
            console.print(f"  {cmd}")


@app.command()
def serve(
    host: str = typer.Option("0.0.0.0", "--host", help="监听地址（默认 0.0.0.0 支持局域网直连）"),
    port: int = typer.Option(8888, "--port", "-p", help="Web 端口（避开官方 DGX Dashboard 11000）"),
    mode: Optional[Literal["auto", "real", "mock"]] = typer.Option(None, "--mode", help="运行模式: auto / real / mock"),
) -> None:
    """启动 SparkDeploy 图形化 Web 控制服务（默认局域网直连免密）。"""
    if mode:
        os.environ["SPARK_DEPLOY_MODE"] = mode
    os.environ["SPARK_DEPLOY_HOST"] = host
    os.environ["SPARK_DEPLOY_PORT"] = str(port)
    console.print(f"[bold green]Starting SparkDeploy Web Console on http://{host}:{port}[/]")
    uvicorn.run("spark_deploy.main:app", host=host, port=port, log_level="info")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
