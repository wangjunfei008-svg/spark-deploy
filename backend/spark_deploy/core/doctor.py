"""Spark Doctor diagnostics & lightweight vLLM benchmark runner."""

from __future__ import annotations

import time
from typing import Any

import httpx

from spark_deploy.config import SparkConfig
from spark_deploy.core.profiler import HardwareProfiler
from spark_deploy.core.provider import ProviderManager
from spark_deploy.models.schemas import (
    BenchmarkRequest,
    BenchmarkResult,
    DoctorCheckItem,
    DoctorReport,
    ServiceStatus,
    now_iso,
)


class SparkDoctor:
    """Detects silent DGX Spark failures: stuck clocks, page cache creep, swap thrash, kernel fallback."""

    def __init__(self, config: SparkConfig, providers: ProviderManager, profiler: HardwareProfiler) -> None:
        self.config = config
        self.providers = providers
        self.profiler = profiler

    def run_diagnostics(self, allocated_services: dict[str, float] | None = None) -> DoctorReport:
        provider = self.providers.get_provider()
        profile = self.profiler.inspect(allocated_services=allocated_services)
        checks: list[DoctorCheckItem] = []

        # 1. Architecture & Platform Check
        arch_ok = profile.runtime.arch == "aarch64" and profile.gpu.is_dgx_spark
        checks.append(
            DoctorCheckItem(
                id="platform_gb10",
                title="GB10 / ARM64 / CUDA 13 平台核验",
                category="hardware",
                status="pass" if arch_ok else "warn",
                summary=f"{profile.gpu.name} · {profile.runtime.arch} · CUDA {profile.gpu.cuda_version}",
                detail=(
                    "检测到原生 DGX Spark (GB10 sm_121 + ARM64) 环境，适配 NGC ARM64 镜像配方。"
                    if arch_ok
                    else f"当前为 {profile.runtime.arch} / {profile.gpu.name}（若在开发机测试可启用 Mock 模式）。"
                ),
                remediation=None if arch_ok else "生产部署请在 NVIDIA DGX Spark 本机运行。",
            )
        )

        # 2. UMA Memory & Page Cache Check
        mem = profile.memory
        if mem.page_cache_warning:
            checks.append(
                DoctorCheckItem(
                    id="uma_page_cache",
                    title="UMA 统一内存与 Page Cache 泄漏检查",
                    category="memory",
                    status="warn",
                    summary=f"Page Cache 占用 {mem.page_cache_gib:.1f} GiB（偏高）",
                    detail="Linux 文件页缓存与 CUDA 共享 128GB 物理内存池，过高缓存会导致大模型加载时莫名 OOM。",
                    remediation="点击界面「一键清理 Page Cache」或在部署时勾选「部署前自动清缓存」。",
                )
            )
        else:
            checks.append(
                DoctorCheckItem(
                    id="uma_page_cache",
                    title="UMA 统一内存与 Page Cache 泄漏检查",
                    category="memory",
                    status="pass",
                    summary=f"可用 {mem.available_gib:.1f} GiB · Page Cache {mem.page_cache_gib:.1f} GiB",
                    detail="统一内存池健康，Page Cache 处于正常水位，未发现 Memory Creep 挤占风险。",
                )
            )

        # 3. Swap Thrashing Guard
        if mem.swap_warning:
            checks.append(
                DoctorCheckItem(
                    id="uma_swap_guard",
                    title="Swap 交换抖动（防僵尸死机）检查",
                    category="memory",
                    status="fail",
                    summary=f"Swap 正在活跃写入（已用 {mem.swap_used_gib:.1f} / {mem.swap_total_gib:.1f} GiB）",
                    detail="DGX Spark 社区实测：UMA 内存不足触发 Swap 时极易导致整机彻底卡死无响应（SSH 断连）。",
                    remediation="建议立即停止非必要服务，并执行 `sudo swapoff -a` 关闭 Swap。",
                )
            )
        elif mem.swap_total_gib > 0:
            checks.append(
                DoctorCheckItem(
                    id="uma_swap_guard",
                    title="Swap 交换抖动（防僵尸死机）检查",
                    category="memory",
                    status="warn",
                    summary=f"系统配置了 {mem.swap_total_gib:.1f} GiB Swap（当前未写入）",
                    detail="虽然当前无 Swap 写入，但建议在运行大型 ComfyUI/vLLM 负载前关闭 Swap 以防死机。",
                    remediation="可执行 `sudo swapoff -a` 或在启动脚本中保持防死机余量。",
                )
            )
        else:
            checks.append(
                DoctorCheckItem(
                    id="uma_swap_guard",
                    title="Swap 交换抖动（防僵尸死机）检查",
                    category="memory",
                    status="pass",
                    summary="Swap 已禁用（推荐状态）",
                    detail="已规避 UMA Swap Thrashing 引发整机假死的风险。",
                )
            )

        # 4. Stuck-Clock Probe (513-721 MHz bug)
        clock_probe = provider.run_clock_load_probe()
        if clock_probe["stuck_clock_detected"]:
            checks.append(
                DoctorCheckItem(
                    id="gpu_stuck_clock",
                    title="GPU 满载频率与锁频（Stuck-Clock）探测",
                    category="clock",
                    status="fail",
                    summary=f"异常锁频：{clock_probe['measured_sm_clock_mhz']} MHz / {clock_probe['max_sm_clock_mhz']} MHz",
                    detail=clock_probe["detail"],
                    remediation="该硬件状态无法通过重启容器恢复，请保存数据后对 DGX Spark 执行完整重启（Cold Reboot）。",
                )
            )
        else:
            checks.append(
                DoctorCheckItem(
                    id="gpu_stuck_clock",
                    title="GPU 满载频率与锁频（Stuck-Clock）探测",
                    category="clock",
                    status="pass",
                    summary=f"满载探测 {clock_probe['measured_sm_clock_mhz']} MHz（正常）",
                    detail=clock_probe["detail"],
                )
            )

        # 5. Kernel Silent Fallback Check (NVFP4 / Attention)
        kernel_probe = provider.run_kernel_capability_probe()
        if kernel_probe["silent_fallback_detected"]:
            checks.append(
                DoctorCheckItem(
                    id="kernel_silent_fallback",
                    title="NVFP4 / Attention 内核静默回退检测",
                    category="kernel",
                    status="fail",
                    summary="检测到内核静默回退至纯 PyTorch 路径",
                    detail=kernel_probe["detail"],
                    remediation="请切换至 SparkDeploy 内置的原生 ARM64 SM_121 镜像配方，避免手动 pip 安装覆盖优化库。",
                )
            )
        else:
            checks.append(
                DoctorCheckItem(
                    id="kernel_silent_fallback",
                    title="NVFP4 / Attention 内核静默回退检测",
                    category="kernel",
                    status="pass",
                    summary="NVFP4 TensorCore & 优化 Attention 已验证",
                    detail=kernel_probe["detail"],
                )
            )

        # 6. Docker & NVIDIA Container Toolkit & SSH
        rt = profile.runtime
        runtime_ok = rt.docker_running and rt.docker_compose_available and rt.nvidia_container_toolkit
        checks.append(
            DoctorCheckItem(
                id="docker_nvidia_runtime",
                title="Docker / NVIDIA Container Toolkit / SSH 就绪",
                category="runtime",
                status="pass" if (runtime_ok and profile.network.ssh_active) else "warn",
                summary=(
                    f"Docker={'OK' if rt.docker_running else 'NO'} · "
                    f"Compose={'OK' if rt.docker_compose_available else 'NO'} · "
                    f"NV-CTK={'OK' if rt.nvidia_container_toolkit else 'NO'} · "
                    f"SSH={'OK' if profile.network.ssh_active else 'NO'}"
                ),
                detail="容器编排运行时与局域网 SSH 管理通道状态检查。",
                remediation=None
                if (runtime_ok and profile.network.ssh_active)
                else "请确保 docker、nvidia-container-toolkit 与 openssh-server 均已安装并处于 active 状态。",
            )
        )

        statuses = [c.status for c in checks]
        overall = "critical" if "fail" in statuses else ("degraded" if "warn" in statuses else "healthy")

        return DoctorReport(
            timestamp=now_iso(),
            provider_mode=profile.provider_mode,
            overall_status=overall,
            checks=checks,
        )


class BenchmarkRunner:
    """Runs quick latency/throughput benchmarks, persists history, and exports shareable Markdown reports."""

    def __init__(self, config: SparkConfig, providers: ProviderManager, profiler: HardwareProfiler) -> None:
        self.config = config
        self.providers = providers
        self.profiler = profiler
        self.history_file = self.config.base_dir / "benchmarks.json"

    def _load_history(self) -> list[BenchmarkResult]:
        if not self.history_file.exists():
            return []
        try:
            import json

            raw = json.loads(self.history_file.read_text(encoding="utf-8"))
            return [BenchmarkResult(**item) for item in raw]
        except Exception:
            return []

    def _save_history(self, items: list[BenchmarkResult]) -> None:
        import json

        self.history_file.write_text(
            json.dumps([i.model_dump() for i in items[:50]], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def list_history(self) -> list[BenchmarkResult]:
        items = self._load_history()
        items.sort(key=lambda x: x.timestamp, reverse=True)
        return items

    def delete_history(self, bench_id: str) -> bool:
        items = self._load_history()
        kept = [i for i in items if i.id != bench_id]
        if len(kept) == len(items):
            return False
        self._save_history(kept)
        return True

    def _format_markdown_report(self, res: BenchmarkResult) -> str:
        return (
            f"### DGX Spark Benchmark Report (`{res.model}`)\n"
            f"- **Hardware**: {res.hardware_summary}\n"
            f"- **Engine**: {res.engine_version} ({res.mode})\n"
            f"- **Workload**: prompt `{res.prompt_tokens}` tok → output `{res.output_tokens}` tok\n"
            f"- **TTFT**: `{res.ttft_ms:.1f} ms`\n"
            f"- **Decode**: `{res.decode_tps:.1f} tok/s`\n"
            f"- **Prefill**: `{res.prefill_tps:.0f} tok/s`\n"
            f"- **Peak UMA Memory**: `{res.peak_memory_gib:.1f} GiB` | **Total Time**: `{res.total_time_s:.2f}s`\n"
            f"- **Timestamp**: {res.timestamp}\n"
            f"- **Note**: {res.note}\n"
        )

    def run_vllm_benchmark(self, req: BenchmarkRequest, service: ServiceStatus) -> BenchmarkResult:
        if service.status != "running":
            raise ValueError("vLLM 服务当前未运行，请先启动 vLLM 推理栈后再执行性能测试。")

        provider = self.providers.get_provider()
        profile = self.profiler.inspect(allocated_services={service.id: service.allocated_memory_gib})
        model_id = str(service.config.get("model_id", "Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8"))
        engine_ver = str(service.config.get("vllm_image", "nvcr.io/nvidia/vllm:26.01-py3"))
        hw_summary = f"{profile.gpu.name} ({profile.gpu.compute_capability}, CUDA {profile.gpu.cuda_version}, {profile.memory.total_gib:.1f} GiB UMA)"
        bench_id = f"bench-{int(time.time() * 1000)}"

        if provider.mode == "mock":
            is_dense_70b = "70B" in model_id.upper() and "A" not in model_id.upper().split("70B")[-1]
            is_moe_120b = "120B" in model_id.upper() or "122B" in model_id.upper()
            is_small_20b = "20B" in model_id.upper()
            is_qwen4 = "QWEN4" in model_id.upper()

            if is_dense_70b:
                decode_tps = 4.2
                prefill_tps = 1120.0
                ttft_ms = round((req.prompt_tokens / prefill_tps) * 1000 + 85.0, 1)
                note = "Dense 70B 受限于 273 GB/s 物理内存带宽，Decode 较慢但 Prefill 依然强劲。"
            elif is_qwen4:
                decode_tps = 61.4
                prefill_tps = 2040.0
                ttft_ms = round((req.prompt_tokens / prefill_tps) * 1000 + 34.0, 1)
                note = "Qwen4 MoE + NVFP4 在 GB10 SM_121 上表现极佳，兼顾超高速与低显存占用。"
            elif is_moe_120b:
                decode_tps = 49.6
                prefill_tps = 1680.0
                ttft_ms = round((req.prompt_tokens / prefill_tps) * 1000 + 48.0, 1)
                note = "MoE + NVFP4 充分发挥 GB10 128GB 大容量与低激活参数优势。"
            elif is_small_20b:
                decode_tps = 67.8
                prefill_tps = 2150.0
                ttft_ms = round((req.prompt_tokens / prefill_tps) * 1000 + 32.0, 1)
                note = "轻量 MoE 模型极速交互模式。"
            else:
                decode_tps = 44.3
                prefill_tps = 1890.0
                ttft_ms = round((req.prompt_tokens / prefill_tps) * 1000 + 41.0, 1)
                note = "MoE Coding 模型达到 DGX Spark 理想交互吞吐。"

            if getattr(provider, "faults", {}).get("stuck_clock"):
                decode_tps = round(decode_tps * 0.28, 1)
                prefill_tps = round(prefill_tps * 0.25, 1)
                ttft_ms = round(ttft_ms * 3.6, 1)
                note = "警告：检测到 GPU 锁频（615 MHz），吞吐量暴跌至正常的 ~28%，请执行冷重启！"

            total_s = round((ttft_ms / 1000.0) + (req.output_tokens / decode_tps), 2)
            res = BenchmarkResult(
                id=bench_id,
                timestamp=now_iso(),
                service_id=req.service_id,
                model=model_id,
                engine_version=engine_ver,
                hardware_summary=hw_summary,
                prompt_tokens=req.prompt_tokens,
                output_tokens=req.output_tokens,
                ttft_ms=ttft_ms,
                decode_tps=decode_tps,
                prefill_tps=prefill_tps,
                total_time_s=total_s,
                peak_memory_gib=service.allocated_memory_gib,
                mode="simulated",
                note=note,
            )
            res.markdown_report = self._format_markdown_report(res)
            history = self._load_history()
            history.insert(0, res)
            self._save_history(history)
            return res

        # Live OpenAI-compatible vLLM benchmark
        port = service.ports.get("vllm", 8000)
        url = f"http://127.0.0.1:{port}/v1/chat/completions"
        prompt_text = "Summarize the benefits of unified memory for MoE inference. " * max(1, req.prompt_tokens // 12)
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": [{"role": "user", "content": prompt_text}],
            "max_tokens": req.output_tokens,
            "temperature": 0.1,
            "stream": True,
        }

        t0 = time.perf_counter()
        first_token_t: float | None = None
        chunks = 0
        with httpx.Client(timeout=120.0) as client:
            with client.stream("POST", url, json=payload) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line or not line.startswith("data: "):
                        continue
                    data_str = line[6:].strip()
                    if data_str == "[DONE]":
                        break
                    if first_token_t is None:
                        first_token_t = time.perf_counter()
                    chunks += 1
        t_end = time.perf_counter()

        ttft_s = (first_token_t - t0) if first_token_t else (t_end - t0)
        gen_s = max(0.05, t_end - (first_token_t or t0))
        tokens_est = max(1, chunks)
        res = BenchmarkResult(
            id=bench_id,
            timestamp=now_iso(),
            service_id=req.service_id,
            model=model_id,
            engine_version=engine_ver,
            hardware_summary=hw_summary,
            prompt_tokens=req.prompt_tokens,
            output_tokens=req.output_tokens,
            ttft_ms=round(ttft_s * 1000, 1),
            decode_tps=round(tokens_est / gen_s, 1),
            prefill_tps=round(req.prompt_tokens / max(0.05, ttft_s), 1),
            total_time_s=round(t_end - t0, 2),
            peak_memory_gib=service.allocated_memory_gib,
            mode="live",
            note="已向本地 vLLM OpenAI 流式接口完成真实压测。",
        )
        res.markdown_report = self._format_markdown_report(res)
        history = self._load_history()
        history.insert(0, res)
        self._save_history(history)
        return res
