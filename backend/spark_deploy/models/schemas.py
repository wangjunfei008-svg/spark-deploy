"""Pydantic domain schemas for SparkDeploy."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class GpuProfile(BaseModel):
    name: str
    architecture: str = "Blackwell (GB10)"
    compute_capability: str = "sm_121"
    driver_version: str = "unknown"
    cuda_version: str = "13.0"
    temperature_c: float | None = None
    power_draw_w: float | None = None
    power_limit_w: float | None = None
    sm_clock_mhz: int | None = None
    max_sm_clock_mhz: int | None = None
    utilization_pct: float | None = None
    persistence_mode: bool = False
    is_dgx_spark: bool = False
    nvidia_smi_memory_note: str = "UMA iGPU: nvidia-smi reports Memory-Usage as Not Supported; tracked via /proc/meminfo."


class MemoryProfile(BaseModel):
    """Unified Memory Architecture (UMA) memory breakdown in GiB."""

    total_gib: float
    available_gib: float
    used_active_gib: float
    page_cache_gib: float
    swap_total_gib: float
    swap_used_gib: float
    os_reserved_gib: float
    safe_ai_budget_gib: float
    page_cache_warning: bool = False
    swap_warning: bool = False
    memory_pressure: Literal["healthy", "elevated", "critical"] = "healthy"


class StorageVolume(BaseModel):
    mount_point: str
    device: str
    total_gib: float
    used_gib: float
    free_gib: float
    is_removable: bool = False
    recommended_for_models: bool = False


class NetworkProfile(BaseModel):
    hostname: str
    mdns_host: str
    lan_ip: str
    interfaces: list[dict[str, Any]] = Field(default_factory=list)
    ssh_active: bool = False
    ssh_port: int = 22
    ssh_user: str = "spark"
    ssh_command: str = ""
    web_url: str = ""
    dgx_dashboard_url: str = ""
    connectx7_detected: bool = False
    connectx7_link_up: bool = False
    tailscale_active: bool = False
    tailscale_ip: str = ""
    tailscale_web_url: str = ""
    tailscale_ssh_command: str = ""


class RuntimeEnvProfile(BaseModel):
    os_name: str
    kernel: str
    arch: str
    cpu_model: str
    cpu_cores: int
    docker_installed: bool
    docker_running: bool
    docker_compose_available: bool
    nvidia_container_toolkit: bool
    dgx_os_detected: bool = False


class HardwareProfile(BaseModel):
    provider_mode: Literal["real", "mock"]
    timestamp: str
    gpu: GpuProfile
    memory: MemoryProfile
    storage: list[StorageVolume]
    network: NetworkProfile
    runtime: RuntimeEnvProfile
    recommendations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ModelOption(BaseModel):
    id: str
    label: str
    architecture: Literal["MoE", "Dense"]
    quantization: str
    category: Literal["coding", "flagship", "fastest", "low_memory", "batch"] = "coding"
    est_load_time: str = "~45s"
    est_memory_gib: float
    est_decode_tps: str
    est_prefill_tps: str
    recommended: bool = False
    note: str = ""


class PresetDefinition(BaseModel):
    id: Literal["vllm", "pytorch", "comfyui"]
    code: Literal["A", "C", "D"]
    name: str
    subtitle: str
    description: str
    components: list[str]
    image_notes: str
    default_ports: dict[str, int]
    default_memory_gib: float
    default_config: dict[str, Any]
    recommended_models: list[ModelOption] = Field(default_factory=list)
    spark_optimizations: list[str] = Field(default_factory=list)


class ConflictCheckResult(BaseModel):
    can_deploy: bool
    requires_switch: bool = False
    budget_total_gib: float
    current_allocated_gib: float
    requested_gib: float
    projected_total_gib: float
    conflicting_services: list[str] = Field(default_factory=list)
    message: str = ""


class DeployRequest(BaseModel):
    preset_id: Literal["vllm", "pytorch", "comfyui"]
    config: dict[str, Any] = Field(default_factory=dict)
    stop_conflicting: bool = False
    force_concurrent: bool = False
    drop_caches: bool = True


class ServiceStatus(BaseModel):
    id: Literal["vllm", "pytorch", "comfyui"]
    code: Literal["A", "C", "D"]
    name: str
    status: Literal["not_deployed", "deploying", "running", "stopped", "error"]
    allocated_memory_gib: float = 0.0
    load_time_s: float | None = None
    memory_delta_gib: float | None = None
    ports: dict[str, int] = Field(default_factory=dict)
    urls: dict[str, str] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)
    compose_path: str | None = None
    deployed_at: str | None = None
    containers: list[dict[str, Any]] = Field(default_factory=list)
    last_error: str | None = None


class LocalModelItem(BaseModel):
    id: str
    model_id: str
    source: Literal["huggingface", "modelscope", "local_dir"]
    path: str
    size_gib: float
    modified_at: str
    quantization: str = "auto"
    fits_in_uma: bool = True
    is_mock: bool = False


class CommunityRecipe(BaseModel):
    id: str
    name: str
    repo: str
    engine: Literal["vllm", "sglang", "comfyui", "pytorch"] = "vllm"
    model_id: str
    quantization: str
    est_memory_gib: float
    est_decode_tps: str
    tags: list[str] = Field(default_factory=list)
    is_new: bool = False
    description: str = ""
    config_overrides: dict[str, Any] = Field(default_factory=dict)


class DoctorCheckItem(BaseModel):
    id: str
    title: str
    category: Literal["hardware", "memory", "clock", "runtime", "kernel"]
    status: Literal["pass", "warn", "fail"]
    summary: str
    detail: str
    remediation: str | None = None


class DoctorReport(BaseModel):
    timestamp: str
    provider_mode: Literal["real", "mock"]
    overall_status: Literal["healthy", "degraded", "critical"]
    checks: list[DoctorCheckItem]


class BenchmarkRequest(BaseModel):
    service_id: Literal["vllm"] = "vllm"
    prompt_tokens: int = Field(default=512, ge=32, le=16384)
    output_tokens: int = Field(default=128, ge=16, le=2048)


class BenchmarkResult(BaseModel):
    id: str = ""
    timestamp: str
    service_id: str
    model: str
    engine_version: str = "vLLM (NGC 26.01 SM_121)"
    hardware_summary: str = "NVIDIA GB10 · 128GB UMA"
    prompt_tokens: int = 512
    output_tokens: int = 128
    ttft_ms: float
    decode_tps: float
    prefill_tps: float
    total_time_s: float
    peak_memory_gib: float
    mode: Literal["live", "simulated"]
    note: str = ""
    markdown_report: str = ""


class BackupCreateRequest(BaseModel):
    tier: Literal["L1", "L2"] = "L1"
    label: str = ""
    target_type: Literal["local", "usb", "ssh"] = "local"
    target_path: str | None = None
    ssh_target: str | None = None  # e.g. user@192.168.1.50:/volume1/backups/spark
    include_models_weights: bool = False


class BackupRecord(BaseModel):
    id: str
    created_at: str
    tier: Literal["L1", "L2"]
    label: str
    target_type: Literal["local", "usb", "ssh"]
    archive_path: str
    size_mb: float
    services_included: list[str]
    model_manifest_count: int
    sqlite_consistent: bool = True
    is_pre_restore: bool = False


class RestoreRequest(BaseModel):
    backup_id: str
    create_rollback_snapshot: bool = True


class RestoreResult(BaseModel):
    backup_id: str
    restored_at: str
    rollback_backup_id: str | None = None
    restored_items: list[str] = Field(default_factory=list)
    model_pull_commands: list[str] = Field(default_factory=list)
    message: str


class MockFaultRequest(BaseModel):
    stuck_clock: bool | None = None
    high_page_cache: bool | None = None
    swap_active: bool | None = None
    nvfp4_fallback: bool | None = None


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
