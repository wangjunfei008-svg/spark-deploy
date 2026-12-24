"""Deployment orchestrator: manages stack lifecycle, UMA guard, Compose files, and logs."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from spark_deploy.config import SparkConfig
from spark_deploy.core.profiler import HardwareProfiler
from spark_deploy.core.provider import ProviderManager
from spark_deploy.core.scheduler import UmaScheduler
from spark_deploy.models.schemas import (
    ConflictCheckResult,
    DeployRequest,
    ServiceStatus,
    now_iso,
)
from spark_deploy.presets.catalog import (
    estimate_memory_gib,
    get_preset_by_id,
    get_presets,
    render_compose_yaml,
)


class DeployConflictError(Exception):
    """Raised when deploying would violate UMA safety guard unless resolved."""

    def __init__(self, conflict: ConflictCheckResult) -> None:
        super().__init__(conflict.message)
        self.conflict = conflict


class DeployManager:
    """Manages deployment, lifecycle, persisted state, and logs of A/C/D stacks."""

    def __init__(
        self,
        config: SparkConfig,
        providers: ProviderManager,
        profiler: HardwareProfiler,
        scheduler: UmaScheduler,
    ) -> None:
        self.config = config
        self.providers = providers
        self.profiler = profiler
        self.scheduler = scheduler
        self._services: dict[str, ServiceStatus] = {}
        self._load_state()

    def _load_state(self) -> None:
        # Initialize entries for all presets
        for preset in get_presets(self.config):
            self._services[preset.id] = ServiceStatus(
                id=preset.id,
                code=preset.code,
                name=preset.name,
                status="not_deployed",
                ports=dict(preset.default_ports),
                config=dict(preset.default_config),
            )

        if self.config.state_file.exists():
            try:
                raw = json.loads(self.config.state_file.read_text(encoding="utf-8"))
                for sid, item in raw.get("services", {}).items():
                    if sid in self._services:
                        self._services[sid] = ServiceStatus(**item)
            except Exception:
                pass

    def _save_state(self) -> None:
        payload = {
            "updated_at": now_iso(),
            "services": {sid: svc.model_dump() for sid, svc in self._services.items()},
        }
        self.config.state_file.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def get_allocated_map(self) -> dict[str, float]:
        return {
            sid: svc.allocated_memory_gib
            for sid, svc in self._services.items()
            if svc.status == "running"
        }

    def _build_urls(self, preset_id: str, ports: dict[str, int], lan_ip: str) -> dict[str, str]:
        web_port = self.config.settings.port
        if preset_id == "vllm":
            return {
                "Open WebUI": f"http://{lan_ip}:{ports.get('webui', 3000)}",
                "vLLM OpenAI API": f"http://{lan_ip}:{ports.get('vllm', 8000)}/v1",
                "固定网关 (Cursor/IDE)": f"http://{lan_ip}:{web_port}/api/engine/v1",
            }
        if preset_id == "pytorch":
            return {
                "JupyterLab": f"http://{lan_ip}:{ports.get('jupyter', 8889)}",
                "TensorBoard": f"http://{lan_ip}:{ports.get('tensorboard', 6006)}",
            }
        if preset_id == "comfyui":
            return {
                "ComfyUI Studio": f"http://{lan_ip}:{ports.get('comfyui', 8188)}",
            }
        return {}

    def _wait_for_uma_release(
        self,
        required_free_gib: float,
        timeout_s: float = 20.0,
    ) -> tuple[bool, float, str]:
        """Poll UMA memory until stopped container memory has actually drained (prevents swap/OOM freeze)."""
        provider = self.providers.get_provider()
        t0 = time.perf_counter()
        if provider.mode == "mock":
            # Mock releases immediately after stop_service; simulate brief confirmation poll
            prof = self.profiler.inspect(allocated_services=self.get_allocated_map())
            elapsed = round(time.perf_counter() - t0 + 0.15, 2)
            return (
                True,
                elapsed,
                f"已确认旧服务 UMA 内存完全回落（当前可用 {prof.memory.available_gib:.1f} GiB，耗时 {elapsed:.2f}s）。",
            )

        deadline = t0 + timeout_s
        last_avail = 0.0
        while time.perf_counter() < deadline:
            prof = self.profiler.inspect(allocated_services=self.get_allocated_map())
            last_avail = prof.memory.available_gib
            if last_avail >= min(required_free_gib, prof.memory.safe_ai_budget_gib * 0.8):
                elapsed = round(time.perf_counter() - t0, 2)
                return True, elapsed, f"已确认旧服务 UMA 内存释放完成（可用 {last_avail:.1f} GiB，等待 {elapsed:.1f}s）。"
            time.sleep(1.0)

        elapsed = round(time.perf_counter() - t0, 2)
        return False, elapsed, f"等待 UMA 内存回落超时（{elapsed:.1f}s 后可用 {last_avail:.1f} GiB），继续谨慎启动。"

    def _seed_workspace_artifacts(self, preset_id: str, cfg: dict[str, Any]) -> None:
        """Create baseline structured files/SQLite DB so backups & workflows work immediately."""
        if preset_id == "vllm":
            data_dir = Path(cfg["data_dir"])
            db_path = data_dir / "webui.db"
            if not db_path.exists():
                conn = sqlite3.connect(db_path)
                try:
                    conn.execute(
                        "CREATE TABLE IF NOT EXISTS spark_meta (k TEXT PRIMARY KEY, v TEXT)"
                    )
                    conn.execute(
                        "INSERT OR REPLACE INTO spark_meta(k, v) VALUES (?, ?)",
                        ("model_id", str(cfg.get("model_id", ""))),
                    )
                    conn.execute(
                        "INSERT OR REPLACE INTO spark_meta(k, v) VALUES (?, ?)",
                        ("initialized_at", now_iso()),
                    )
                    conn.commit()
                finally:
                    conn.close()
        elif preset_id == "pytorch":
            ws = Path(cfg["workspace_dir"])
            readme = ws / "SPARK_README.md"
            if not readme.exists():
                readme.write_text(
                    "# DGX Spark PyTorch Workspace\n\nPre-configured for GB10 (sm_121) ARM64 + CUDA 13.\n",
                    encoding="utf-8",
                )
        elif preset_id == "comfyui":
            user_dir = Path(cfg["user_dir"])
            wf_dir = user_dir / "default" / "workflows"
            wf_dir.mkdir(parents=True, exist_ok=True)
            sample = wf_dir / "spark_flux_starter.json"
            if not sample.exists():
                sample.write_text(
                    json.dumps(
                        {
                            "name": "DGX Spark Flux Starter",
                            "dynamic_vram": bool(cfg.get("dynamic_vram", True)),
                            "created_at": now_iso(),
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )

    def list_services(self) -> list[ServiceStatus]:
        provider = self.providers.get_provider()
        profile = self.profiler.inspect(allocated_services=self.get_allocated_map())
        lan_ip = profile.network.lan_ip

        result: list[ServiceStatus] = []
        for sid in ("vllm", "pytorch", "comfyui"):
            svc = self._services[sid]
            compose_path = Path(svc.compose_path) if svc.compose_path else None
            containers = provider.get_container_statuses(sid, compose_path)
            svc.containers = containers
            if svc.status in ("running", "stopped"):
                svc.urls = self._build_urls(sid, svc.ports, lan_ip)
            result.append(svc)
        return result

    def get_service(self, service_id: str) -> ServiceStatus:
        if service_id not in self._services:
            raise KeyError(f"Unknown service: {service_id}")
        for svc in self.list_services():
            if svc.id == service_id:
                return svc
        return self._services[service_id]

    def check_conflict(self, req: DeployRequest) -> ConflictCheckResult:
        profile = self.profiler.inspect(allocated_services=self.get_allocated_map())
        preset = get_preset_by_id(req.preset_id, self.config, profile)
        merged = dict(preset.default_config)
        merged.update(req.config)
        est_mem = estimate_memory_gib(preset, merged, profile.memory.total_gib)
        return self.scheduler.check_conflict(req.preset_id, est_mem, profile, self._services)

    def deploy(self, req: DeployRequest) -> dict[str, Any]:
        profile = self.profiler.inspect(allocated_services=self.get_allocated_map())
        preset = get_preset_by_id(req.preset_id, self.config, profile)
        merged = dict(preset.default_config)
        merged.update(req.config)
        est_mem = estimate_memory_gib(preset, merged, profile.memory.total_gib)

        conflict = self.scheduler.check_conflict(req.preset_id, est_mem, profile, self._services)
        stopped_services: list[str] = []
        logs: list[str] = []

        if not conflict.can_deploy:
            if conflict.requires_switch and req.stop_conflicting:
                for other_id in conflict.conflicting_services:
                    stop_res = self.stop_service(other_id)
                    stopped_services.append(other_id)
                    logs.extend(stop_res["logs"])
                # Wait for UMA memory pool to genuinely drain before launching new stack
                _, _, drain_msg = self._wait_for_uma_release(required_free_gib=est_mem)
                logs.append(f"[{now_iso()}] [uma-drain] {drain_msg}")
            elif req.force_concurrent:
                logs.append(
                    f"[{now_iso()}] [uma-guard] WARNING: 用户启用「强制并行」，跳过防死机互斥保护（预计 {conflict.projected_total_gib:.1f} GiB）。"
                )
            else:
                raise DeployConflictError(conflict)

        # Render Compose YAML & validate whitelist paths before touching system
        yaml_text, ports, dirs_to_create = render_compose_yaml(preset, merged, self.config)
        for d in dirs_to_create:
            d.mkdir(parents=True, exist_ok=True)
        self._seed_workspace_artifacts(preset.id, merged)

        stack_dir = self.config.stacks_dir / preset.id
        stack_dir.mkdir(parents=True, exist_ok=True)
        compose_file = stack_dir / "docker-compose.yml"
        compose_file.write_text(yaml_text, encoding="utf-8")
        (stack_dir / "config.json").write_text(
            json.dumps(merged, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        provider = self.providers.get_provider()

        if req.drop_caches and self.config.settings.auto_drop_caches_before_deploy:
            ok_cache, cache_msg = provider.drop_page_caches()
            logs.append(f"[{now_iso()}] [uma-cache] {'OK' if ok_cache else 'SKIP'}: {cache_msg}")

        mem_before = self.profiler.inspect(allocated_services=self.get_allocated_map()).memory.used_active_gib
        t_start = time.perf_counter()
        ok, up_logs = provider.compose_up(preset.id, compose_file, est_mem, ports, merged)
        elapsed_s = round(time.perf_counter() - t_start, 2)
        logs.extend(up_logs)

        svc = self._services[preset.id]
        svc.status = "running" if ok else "error"
        svc.allocated_memory_gib = est_mem if ok else 0.0
        svc.ports = ports
        svc.config = merged
        svc.compose_path = str(compose_file)
        svc.deployed_at = now_iso()
        svc.last_error = None if ok else (up_logs[-1] if up_logs else "Deployment failed")
        svc.urls = self._build_urls(preset.id, ports, profile.network.lan_ip)
        svc.containers = provider.get_container_statuses(preset.id, compose_file)

        if ok:
            mem_after = self.profiler.inspect(allocated_services=self.get_allocated_map()).memory.used_active_gib
            mem_delta = round(max(0.1, mem_after - mem_before), 1)
            # In mock mode give realistic Spark load telemetry based on model/stack size
            if provider.mode == "mock":
                sim_load_s = round(14.0 + est_mem * 0.45, 1) if preset.id == "vllm" else round(6.5 + est_mem * 0.18, 1)
                svc.load_time_s = sim_load_s
                svc.memory_delta_gib = round(est_mem, 1)
            else:
                svc.load_time_s = elapsed_s
                svc.memory_delta_gib = mem_delta
            logs.append(
                f"[{now_iso()}] [telemetry] Ready: loaded in {svc.load_time_s:.1f}s · +{svc.memory_delta_gib:.1f} GiB UMA"
            )
        else:
            svc.load_time_s = None
            svc.memory_delta_gib = None

        self._save_state()

        log_file = self.config.logs_dir / f"{preset.id}.log"
        with log_file.open("a", encoding="utf-8") as fh:
            for line in logs:
                fh.write(line + "\n")

        return {
            "ok": ok,
            "service": svc,
            "stopped_services": stopped_services,
            "compose_yaml": yaml_text,
            "logs": logs,
        }

    def start_service(self, service_id: str, stop_conflicting: bool = False, force_concurrent: bool = False) -> dict[str, Any]:
        if service_id not in self._services:
            raise KeyError(f"Unknown service: {service_id}")
        svc = self._services[service_id]
        if svc.status == "not_deployed" or not svc.compose_path:
            raise ValueError(f"服务 {service_id} 尚未部署，请先执行部署。")

        req = DeployRequest(
            preset_id=svc.id,
            config=svc.config,
            stop_conflicting=stop_conflicting,
            force_concurrent=force_concurrent,
            drop_caches=self.config.settings.auto_drop_caches_before_deploy,
        )
        return self.deploy(req)

    def stop_service(self, service_id: str) -> dict[str, Any]:
        if service_id not in self._services:
            raise KeyError(f"Unknown service: {service_id}")
        svc = self._services[service_id]
        compose_file = Path(svc.compose_path) if svc.compose_path else (self.config.stacks_dir / service_id / "docker-compose.yml")
        provider = self.providers.get_provider()
        ok, logs = provider.compose_stop(service_id, compose_file)
        if ok:
            svc.status = "stopped"
            svc.allocated_memory_gib = 0.0
            svc.containers = provider.get_container_statuses(service_id, compose_file)
            self._save_state()
        return {"ok": ok, "service": svc, "logs": logs}

    def restart_service(self, service_id: str) -> dict[str, Any]:
        if service_id not in self._services:
            raise KeyError(f"Unknown service: {service_id}")
        svc = self._services[service_id]
        if svc.status == "not_deployed" or not svc.compose_path:
            raise ValueError(f"服务 {service_id} 尚未部署。")
        compose_file = Path(svc.compose_path)
        provider = self.providers.get_provider()
        ok, logs = provider.compose_restart(service_id, compose_file)
        if ok:
            svc.status = "running"
            svc.containers = provider.get_container_statuses(service_id, compose_file)
            self._save_state()
        return {"ok": ok, "service": svc, "logs": logs}

    def uninstall_service(self, service_id: str) -> dict[str, Any]:
        if service_id not in self._services:
            raise KeyError(f"Unknown service: {service_id}")
        svc = self._services[service_id]
        compose_file = Path(svc.compose_path) if svc.compose_path else (self.config.stacks_dir / service_id / "docker-compose.yml")
        provider = self.providers.get_provider()
        ok, logs = provider.compose_down(service_id, compose_file)
        preset = get_preset_by_id(service_id, self.config)
        svc.status = "not_deployed"
        svc.allocated_memory_gib = 0.0
        svc.containers = []
        svc.urls = {}
        svc.compose_path = None
        svc.deployed_at = None
        svc.ports = dict(preset.default_ports)
        self._save_state()
        return {"ok": ok, "service": svc, "logs": logs}

    def get_logs(self, service_id: str, tail: int = 100) -> list[str]:
        if service_id not in self._services:
            raise KeyError(f"Unknown service: {service_id}")
        svc = self._services[service_id]
        compose_file = Path(svc.compose_path) if svc.compose_path else None
        provider = self.providers.get_provider()
        live_logs = provider.get_logs(service_id, compose_file, tail=tail)
        if live_logs:
            return live_logs
        log_file = self.config.logs_dir / f"{service_id}.log"
        if log_file.exists():
            return log_file.read_text(encoding="utf-8", errors="ignore").splitlines()[-tail:]
        return []

    def reload_state(self) -> None:
        """Reload persisted state after a backup restore."""
        self._load_state()
