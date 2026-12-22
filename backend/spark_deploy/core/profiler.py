"""Hardware Profiler: generates enriched DGX Spark UMA profile & actionable recommendations."""

from __future__ import annotations

from spark_deploy.config import SparkConfig
from spark_deploy.core.provider import ProviderManager
from spark_deploy.models.schemas import HardwareProfile


class HardwareProfiler:
    def __init__(self, config: SparkConfig, providers: ProviderManager) -> None:
        self.config = config
        self.providers = providers

    def inspect(self, allocated_services: dict[str, float] | None = None) -> HardwareProfile:
        settings = self.config.settings
        provider = self.providers.get_provider()
        profile = provider.collect_hardware_profile(
            os_reserved_gib=settings.os_reserved_gib,
            web_port=settings.port,
            dgx_dashboard_port=settings.dgx_dashboard_port,
            allocated_services=allocated_services,
        )

        recs: list[str] = []
        warns: list[str] = []

        mem = profile.memory
        gpu = profile.gpu

        # UMA & bandwidth guidance
        recs.append(
            f"统一内存安全预算为 {mem.safe_ai_budget_gib:.1f} GiB（已为 OS 预留 {mem.os_reserved_gib:.0f} GiB 防假死余量）。"
        )
        if gpu.is_dgx_spark:
            recs.append(
                "GB10 带宽约 273 GB/s：vLLM 优先选用 MoE + NVFP4/FP8 模型（如 Qwen3-Coder-30B-A3B / gpt-oss-120b），交互速度可达 40–68 tok/s。"
            )

        if mem.page_cache_warning:
            warns.append(
                f"Page Cache 当前占用 {mem.page_cache_gib:.1f} GiB，可能与 CUDA 争夺统一内存池；建议在部署大模型前执行「清理缓存」。"
            )
        if mem.swap_warning or mem.swap_total_gib > 0:
            warns.append(
                f"检测到系统启用了 Swap（总量 {mem.swap_total_gib:.1f} GiB，已用 {mem.swap_used_gib:.1f} GiB）。社区实测 UMA 触发 Swap 抖动极易导致整机卡死，建议关闭 Swap。"
            )
        if gpu.sm_clock_mhz is not None and 0 < gpu.sm_clock_mhz <= 750 and (gpu.utilization_pct or 0) > 20:
            warns.append(
                f"GPU 高负载下 SM 频率仅 {gpu.sm_clock_mhz} MHz，疑似触发 DGX Spark 锁频 Bug，请立即运行 Spark Doctor 核验。"
            )
        if not profile.runtime.docker_running:
            warns.append("Docker 服务未运行或当前用户无权限访问 Docker，部署前请先启动 Docker 并将用户加入 docker 组。")
        if not profile.network.ssh_active:
            warns.append("OpenSSH 服务未运行，局域网 SSH 管理将不可用。")

        usb_vols = [v for v in profile.storage if v.is_removable]
        if usb_vols:
            recs.append(f"检测到外接存储 {usb_vols[0].mount_point}（可用 {usb_vols[0].free_gib:.0f} GiB），可用于 L2 权重冷备。")

        profile.recommendations = recs
        profile.warnings = warns
        return profile
