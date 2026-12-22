"""UMA Memory Budget & Exclusive Workload Scheduler to prevent DGX Spark Zombie Freezes."""

from __future__ import annotations

from spark_deploy.config import SparkConfig
from spark_deploy.models.schemas import ConflictCheckResult, HardwareProfile, ServiceStatus


class UmaScheduler:
    """Enforces unified memory safety guardrails across concurrent AI stacks."""

    def __init__(self, config: SparkConfig) -> None:
        self.config = config

    def check_conflict(
        self,
        target_preset_id: str,
        requested_gib: float,
        profile: HardwareProfile,
        services: dict[str, ServiceStatus],
    ) -> ConflictCheckResult:
        budget = profile.memory.safe_ai_budget_gib
        running_others = [
            svc
            for sid, svc in services.items()
            if sid != target_preset_id and svc.status == "running"
        ]
        current_allocated = round(sum(s.allocated_memory_gib for s in running_others), 2)
        projected = round(current_allocated + requested_gib, 2)
        conflicting_ids = [s.id for s in running_others]

        enforce_guard = self.config.settings.enforce_exclusive_guard

        if not running_others:
            if requested_gib > budget:
                return ConflictCheckResult(
                    can_deploy=False,
                    requires_switch=False,
                    budget_total_gib=budget,
                    current_allocated_gib=0.0,
                    requested_gib=requested_gib,
                    projected_total_gib=requested_gib,
                    conflicting_services=[],
                    message=(
                        f"请求内存 {requested_gib:.1f} GiB 超出统一内存安全上限 {budget:.1f} GiB"
                        f"（总内存 {profile.memory.total_gib:.1f} GiB，OS 预留 {profile.memory.os_reserved_gib:.0f} GiB）。"
                        "请调低显存比例或选用更轻量的量化模型以防止整机卡死。"
                    ),
                )
            return ConflictCheckResult(
                can_deploy=True,
                requires_switch=False,
                budget_total_gib=budget,
                current_allocated_gib=0.0,
                requested_gib=requested_gib,
                projected_total_gib=requested_gib,
                conflicting_services=[],
                message=f"统一内存预算充足（预计使用 {requested_gib:.1f} / {budget:.1f} GiB）。",
            )

        # Other AI services are currently running
        exceeds_budget = projected > budget
        high_mem_overlap = (current_allocated >= 24.0 and requested_gib >= 24.0)

        if exceeds_budget or (enforce_guard and high_mem_overlap):
            names = ", ".join(s.name for s in running_others)
            reason = (
                f"并发总内存将达 {projected:.1f} GiB，超出安全上限 {budget:.1f} GiB"
                if exceeds_budget
                else f"当前已开启强保护防死机模式，高内存服务并发（{projected:.1f} GiB）存在 UMA 瞬时峰值 OOM 风险"
            )
            return ConflictCheckResult(
                can_deploy=False,
                requires_switch=True,
                budget_total_gib=budget,
                current_allocated_gib=current_allocated,
                requested_gib=requested_gib,
                projected_total_gib=projected,
                conflicting_services=conflicting_ids,
                message=f"{reason}。建议一键停止正在运行的 [{names}] 后再启动新服务。",
            )

        return ConflictCheckResult(
            can_deploy=True,
            requires_switch=False,
            budget_total_gib=budget,
            current_allocated_gib=current_allocated,
            requested_gib=requested_gib,
            projected_total_gib=projected,
            conflicting_services=[],
            message=f"允许并发运行（预计总占用 {projected:.1f} / {budget:.1f} GiB）。",
        )
