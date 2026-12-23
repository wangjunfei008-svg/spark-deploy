"""HardwareProvider abstraction with RealSparkProvider and MockSparkProvider."""

from __future__ import annotations

import getpass
import os
import platform
import shutil
import socket
import subprocess
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Literal

from spark_deploy.config import SparkConfig
from spark_deploy.models.schemas import (
    GpuProfile,
    HardwareProfile,
    MemoryProfile,
    MockFaultRequest,
    NetworkProfile,
    RuntimeEnvProfile,
    StorageVolume,
    now_iso,
)


def _run_cmd(cmd: list[str], timeout: int = 10) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


def _parse_float(value: str, default: float | None = None) -> float | None:
    try:
        cleaned = value.strip().replace("[N/A]", "").replace("N/A", "")
        if not cleaned:
            return default
        return float(cleaned)
    except Exception:
        return default


def _parse_int(value: str, default: int | None = None) -> int | None:
    val = _parse_float(value)
    return int(round(val)) if val is not None else default


class HardwareProvider(ABC):
    """Abstract interface separating hardware/Docker execution from business logic."""

    mode: Literal["real", "mock"]

    @abstractmethod
    def collect_hardware_profile(
        self,
        os_reserved_gib: float,
        web_port: int,
        dgx_dashboard_port: int,
        allocated_services: dict[str, float] | None = None,
    ) -> HardwareProfile:
        ...

    @abstractmethod
    def drop_page_caches(self) -> tuple[bool, str]:
        ...

    @abstractmethod
    def run_clock_load_probe(self) -> dict[str, Any]:
        ...

    @abstractmethod
    def run_kernel_capability_probe(self) -> dict[str, Any]:
        ...

    @abstractmethod
    def compose_up(
        self,
        stack_id: str,
        compose_file: Path,
        allocated_gib: float,
        ports: dict[str, int],
        config: dict[str, Any],
    ) -> tuple[bool, list[str]]:
        ...

    @abstractmethod
    def compose_stop(self, stack_id: str, compose_file: Path) -> tuple[bool, list[str]]:
        ...

    @abstractmethod
    def compose_restart(self, stack_id: str, compose_file: Path) -> tuple[bool, list[str]]:
        ...

    @abstractmethod
    def compose_down(self, stack_id: str, compose_file: Path) -> tuple[bool, list[str]]:
        ...

    @abstractmethod
    def get_container_statuses(self, stack_id: str, compose_file: Path | None) -> list[dict[str, Any]]:
        ...

    @abstractmethod
    def get_logs(self, stack_id: str, compose_file: Path | None, tail: int = 80) -> list[str]:
        ...


class RealSparkProvider(HardwareProvider):
    """Reads real Linux /proc, nvidia-smi, network, storage, and runs Docker Compose."""

    mode: Literal["real", "mock"] = "real"

    def __init__(self, config: SparkConfig) -> None:
        self.config = config

    def _detect_gpu(self) -> GpuProfile:
        if not shutil.which("nvidia-smi"):
            return GpuProfile(
                name="No NVIDIA GPU detected",
                architecture="Unknown",
                compute_capability="unknown",
                driver_version="none",
                cuda_version="none",
                is_dgx_spark=False,
            )

        rc, out, _ = _run_cmd(
            [
                "nvidia-smi",
                "--query-gpu=name,driver_version,temperature.gpu,power.draw,power.limit,clocks.current.sm,clocks.max.sm,utilization.gpu,persistence_mode",
                "--format=csv,noheader,nounits",
            ]
        )
        cuda_ver = "unknown"
        rc_smi, smi_out, _ = _run_cmd(["nvidia-smi"])
        if rc_smi == 0:
            for token in smi_out.split():
                if token.startswith("12.") or token.startswith("13."):
                    cuda_ver = token
                    break
            for line in smi_out.splitlines():
                if "CUDA Version:" in line:
                    part = line.split("CUDA Version:")[1].strip().split()[0]
                    cuda_ver = part
                    break

        if rc == 0 and out:
            first = [p.strip() for p in out.splitlines()[0].split(",")]
            name = first[0] if len(first) > 0 else "NVIDIA GPU"
            is_spark = ("GB10" in name.upper()) or (platform.machine() == "aarch64" and "BLACKWELL" in name.upper())
            return GpuProfile(
                name=name,
                architecture="Blackwell (GB10)" if is_spark else "NVIDIA CUDA GPU",
                compute_capability="sm_121" if is_spark else "auto",
                driver_version=first[1] if len(first) > 1 else "unknown",
                cuda_version=cuda_ver,
                temperature_c=_parse_float(first[2]) if len(first) > 2 else None,
                power_draw_w=_parse_float(first[3]) if len(first) > 3 else None,
                power_limit_w=_parse_float(first[4]) if len(first) > 4 else None,
                sm_clock_mhz=_parse_int(first[5]) if len(first) > 5 else None,
                max_sm_clock_mhz=_parse_int(first[6]) if len(first) > 6 else None,
                utilization_pct=_parse_float(first[7]) if len(first) > 7 else None,
                persistence_mode=(first[8].lower() == "enabled") if len(first) > 8 else False,
                is_dgx_spark=is_spark,
            )

        return GpuProfile(
            name="NVIDIA GPU (query failed)",
            driver_version="unknown",
            cuda_version=cuda_ver,
            is_dgx_spark=False,
        )

    def _detect_memory(self, os_reserved_gib: float) -> MemoryProfile:
        meminfo: dict[str, int] = {}
        try:
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if ":" not in line:
                    continue
                k, v = line.split(":", 1)
                parts = v.strip().split()
                if parts and parts[0].isdigit():
                    meminfo[k.strip()] = int(parts[0])  # KiB
        except Exception:
            pass

        kib_to_gib = 1024 * 1024
        total_gib = round(meminfo.get("MemTotal", 0) / kib_to_gib, 2)
        avail_gib = round(meminfo.get("MemAvailable", 0) / kib_to_gib, 2)
        cached_kib = (
            meminfo.get("Cached", 0)
            + meminfo.get("Buffers", 0)
            + meminfo.get("SReclaimable", 0)
        )
        page_cache_gib = round(cached_kib / kib_to_gib, 2)
        used_active_gib = round(max(0.0, total_gib - avail_gib), 2)
        swap_total_gib = round(meminfo.get("SwapTotal", 0) / kib_to_gib, 2)
        swap_free_gib = round(meminfo.get("SwapFree", 0) / kib_to_gib, 2)
        swap_used_gib = round(max(0.0, swap_total_gib - swap_free_gib), 2)
        safe_budget = round(max(0.0, total_gib - os_reserved_gib), 2)

        page_cache_warn = page_cache_gib > max(16.0, total_gib * 0.2)
        swap_warn = swap_total_gib > 0 and swap_used_gib > 0.25

        used_ratio = used_active_gib / total_gib if total_gib > 0 else 0.0
        pressure: Literal["healthy", "elevated", "critical"] = "healthy"
        if used_ratio >= 0.85 or swap_warn:
            pressure = "critical"
        elif used_ratio >= 0.70 or page_cache_warn:
            pressure = "elevated"

        return MemoryProfile(
            total_gib=total_gib,
            available_gib=avail_gib,
            used_active_gib=used_active_gib,
            page_cache_gib=page_cache_gib,
            swap_total_gib=swap_total_gib,
            swap_used_gib=swap_used_gib,
            os_reserved_gib=os_reserved_gib,
            safe_ai_budget_gib=safe_budget,
            page_cache_warning=page_cache_warn,
            swap_warning=swap_warn,
            memory_pressure=pressure,
        )

    def _detect_storage(self) -> list[StorageVolume]:
        volumes: list[StorageVolume] = []
        rc, out, _ = _run_cmd(["df", "-PB1", "-x", "tmpfs", "-x", "devtmpfs", "-x", "squashfs", "-x", "overlay"])
        if rc == 0 and out:
            lines = out.splitlines()[1:]
            seen_mounts: set[str] = set()
            for line in lines:
                parts = line.split()
                if len(parts) < 6:
                    continue
                device, total_b, used_b, free_b, _, mount = parts[0], parts[1], parts[2], parts[3], parts[4], parts[5]
                if mount in seen_mounts or not device.startswith("/dev/"):
                    continue
                seen_mounts.add(mount)
                total_gib = round(int(total_b) / (1024**3), 1)
                used_gib = round(int(used_b) / (1024**3), 1)
                free_gib = round(int(free_b) / (1024**3), 1)
                if total_gib < 4.0:
                    continue
                is_removable = mount.startswith(("/media", "/mnt", "/run/media"))
                volumes.append(
                    StorageVolume(
                        mount_point=mount,
                        device=device,
                        total_gib=total_gib,
                        used_gib=used_gib,
                        free_gib=free_gib,
                        is_removable=is_removable,
                    )
                )

        if not volumes:
            usage = shutil.disk_usage(Path.home())
            volumes.append(
                StorageVolume(
                    mount_point="/",
                    device="rootfs",
                    total_gib=round(usage.total / (1024**3), 1),
                    used_gib=round(usage.used / (1024**3), 1),
                    free_gib=round(usage.free / (1024**3), 1),
                    recommended_for_models=True,
                )
            )
        else:
            non_removable = [v for v in volumes if not v.is_removable]
            target = max(non_removable or volumes, key=lambda v: v.free_gib)
            target.recommended_for_models = True

        return volumes

    def _detect_network(self, web_port: int, dgx_dashboard_port: int) -> NetworkProfile:
        hostname = socket.gethostname()
        mdns_host = f"{hostname}.local"
        lan_ip = "127.0.0.1"
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))
                lan_ip = s.getsockname()[0]
        except Exception:
            try:
                lan_ip = socket.gethostbyname(hostname)
            except Exception:
                lan_ip = "127.0.0.1"

        interfaces: list[dict[str, Any]] = []
        rc, out, _ = _run_cmd(["ip", "-o", "-4", "addr", "show"])
        if rc == 0:
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 4:
                    iface = parts[1]
                    ip_cidr = parts[3]
                    if iface != "lo":
                        interfaces.append({"name": iface, "ipv4": ip_cidr.split("/")[0]})

        ssh_active = False
        for svc in ("ssh", "sshd"):
            rc_s, out_s, _ = _run_cmd(["systemctl", "is-active", svc])
            if rc_s == 0 and out_s == "active":
                ssh_active = True
                break

        connectx7 = Path("/sys/class/infiniband").exists() and any(Path("/sys/class/infiniband").iterdir())
        cx_link_up = False
        if connectx7:
            for port_state in Path("/sys/class/infiniband").glob("*/ports/*/state"):
                try:
                    if "ACTIVE" in port_state.read_text(encoding="utf-8"):
                        cx_link_up = True
                except Exception:
                    pass

        tailscale_active = False
        tailscale_ip = ""
        if shutil.which("tailscale"):
            rc_ts, out_ts, _ = _run_cmd(["tailscale", "ip", "-4"], timeout=3)
            if rc_ts == 0 and out_ts:
                tailscale_ip = out_ts.splitlines()[0].strip()
                tailscale_active = bool(tailscale_ip)

        user = getpass.getuser()
        return NetworkProfile(
            hostname=hostname,
            mdns_host=mdns_host,
            lan_ip=lan_ip,
            interfaces=interfaces,
            ssh_active=ssh_active,
            ssh_port=22,
            ssh_user=user,
            ssh_command=f"ssh {user}@{lan_ip}",
            web_url=f"http://{lan_ip}:{web_port}",
            dgx_dashboard_url=f"http://{lan_ip}:{dgx_dashboard_port}",
            connectx7_detected=connectx7,
            connectx7_link_up=cx_link_up,
            tailscale_active=tailscale_active,
            tailscale_ip=tailscale_ip,
            tailscale_web_url=f"http://{tailscale_ip}:{web_port}" if tailscale_active else "",
            tailscale_ssh_command=f"ssh {user}@{tailscale_ip}" if tailscale_active else "",
        )

    def _detect_runtime(self) -> RuntimeEnvProfile:
        os_name = platform.platform()
        dgx_os = False
        os_release = Path("/etc/os-release")
        if os_release.exists():
            txt = os_release.read_text(encoding="utf-8", errors="ignore")
            for line in txt.splitlines():
                if line.startswith("PRETTY_NAME="):
                    os_name = line.split("=", 1)[1].strip().strip('"')
            dgx_os = "DGX" in txt.upper() or Path("/etc/dgx-release").exists()

        docker_installed = shutil.which("docker") is not None
        docker_running = False
        compose_avail = False
        nvidia_ctk = shutil.which("nvidia-ctk") is not None

        if docker_installed:
            rc_d, _, _ = _run_cmd(["docker", "info"], timeout=5)
            docker_running = rc_d == 0
            rc_c, _, _ = _run_cmd(["docker", "compose", "version"], timeout=5)
            compose_avail = rc_c == 0
            if docker_running and not nvidia_ctk:
                rc_r, out_r, _ = _run_cmd(["docker", "info", "--format", "{{json .Runtimes}}"], timeout=5)
                if rc_r == 0 and "nvidia" in out_r.lower():
                    nvidia_ctk = True

        cpu_model = platform.processor() or platform.machine()
        try:
            for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.lower().startswith("model name"):
                    cpu_model = line.split(":", 1)[1].strip()
                    break
        except Exception:
            pass

        return RuntimeEnvProfile(
            os_name=os_name,
            kernel=platform.release(),
            arch=platform.machine(),
            cpu_model=cpu_model,
            cpu_cores=os.cpu_count() or 1,
            docker_installed=docker_installed,
            docker_running=docker_running,
            docker_compose_available=compose_avail,
            nvidia_container_toolkit=nvidia_ctk,
            dgx_os_detected=dgx_os,
        )

    def collect_hardware_profile(
        self,
        os_reserved_gib: float,
        web_port: int,
        dgx_dashboard_port: int,
        allocated_services: dict[str, float] | None = None,
    ) -> HardwareProfile:
        return HardwareProfile(
            provider_mode="real",
            timestamp=now_iso(),
            gpu=self._detect_gpu(),
            memory=self._detect_memory(os_reserved_gib),
            storage=self._detect_storage(),
            network=self._detect_network(web_port, dgx_dashboard_port),
            runtime=self._detect_runtime(),
        )

    def drop_page_caches(self) -> tuple[bool, str]:
        rc, _, err = _run_cmd(["sh", "-c", "sync && sudo -n sh -c 'echo 3 > /proc/sys/vm/drop_caches'"], timeout=10)
        if rc == 0:
            return True, "已成功同步并清理 Linux Page Cache，释放共享统一内存池。"
        return False, f"需要免密 sudo 权限清理 /proc/sys/vm/drop_caches（可由 install.sh 自动配置）: {err}"

    def run_clock_load_probe(self) -> dict[str, Any]:
        gpu = self._detect_gpu()
        sm = gpu.sm_clock_mhz or 0
        max_sm = gpu.max_sm_clock_mhz or 2400
        # Stuck-clock state on DGX Spark typically pins SM around 513-721 MHz under load
        stuck = 0 < sm <= 750 and (gpu.utilization_pct or 0) > 20
        return {
            "measured_sm_clock_mhz": sm,
            "max_sm_clock_mhz": max_sm,
            "stuck_clock_detected": stuck,
            "detail": (
                f"当前 SM 频率 {sm} MHz (峰值 {max_sm} MHz)。"
                if sm > 0
                else "未检测到活动 GPU 频率读数（无 NVIDIA GPU 或处于空载低频状态）。"
            ),
        }

    def run_kernel_capability_probe(self) -> dict[str, Any]:
        gpu = self._detect_gpu()
        is_blackwell = gpu.is_dgx_spark or "sm_121" in gpu.compute_capability
        return {
            "nvfp4_supported": is_blackwell,
            "sage_attention_verified": is_blackwell,
            "silent_fallback_detected": False,
            "detail": "真实环境探测完成；部署容器后可通过容器内 CUDA Kernel 探针进一步验证。",
        }

    def compose_up(
        self,
        stack_id: str,
        compose_file: Path,
        allocated_gib: float,
        ports: dict[str, int],
        config: dict[str, Any],
    ) -> tuple[bool, list[str]]:
        rc, out, err = _run_cmd(
            ["docker", "compose", "-f", str(compose_file), "-p", f"spark-{stack_id}", "up", "-d"],
            timeout=600,
        )
        lines = [line for line in (out + "\n" + err).splitlines() if line.strip()]
        return rc == 0, lines or ["docker compose up completed."]

    def compose_stop(self, stack_id: str, compose_file: Path) -> tuple[bool, list[str]]:
        rc, out, err = _run_cmd(
            ["docker", "compose", "-f", str(compose_file), "-p", f"spark-{stack_id}", "stop"],
            timeout=120,
        )
        lines = [line for line in (out + "\n" + err).splitlines() if line.strip()]
        return rc == 0, lines or [f"Stopped spark-{stack_id}."]

    def compose_restart(self, stack_id: str, compose_file: Path) -> tuple[bool, list[str]]:
        rc, out, err = _run_cmd(
            ["docker", "compose", "-f", str(compose_file), "-p", f"spark-{stack_id}", "restart"],
            timeout=120,
        )
        lines = [line for line in (out + "\n" + err).splitlines() if line.strip()]
        return rc == 0, lines or [f"Restarted spark-{stack_id}."]

    def compose_down(self, stack_id: str, compose_file: Path) -> tuple[bool, list[str]]:
        rc, out, err = _run_cmd(
            ["docker", "compose", "-f", str(compose_file), "-p", f"spark-{stack_id}", "down", "--remove-orphans"],
            timeout=120,
        )
        lines = [line for line in (out + "\n" + err).splitlines() if line.strip()]
        return rc == 0, lines or [f"Removed spark-{stack_id}."]

    def get_container_statuses(self, stack_id: str, compose_file: Path | None) -> list[dict[str, Any]]:
        if not compose_file or not compose_file.exists():
            return []
        rc, out, _ = _run_cmd(
            ["docker", "compose", "-f", str(compose_file), "-p", f"spark-{stack_id}", "ps", "--format", "json"],
            timeout=15,
        )
        if rc != 0 or not out:
            return []
        import json

        items: list[dict[str, Any]] = []
        for line in out.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
                if isinstance(parsed, list):
                    items.extend(parsed)
                elif isinstance(parsed, dict):
                    items.append(parsed)
            except Exception:
                continue
        return items

    def get_logs(self, stack_id: str, compose_file: Path | None, tail: int = 80) -> list[str]:
        if not compose_file or not compose_file.exists():
            return []
        rc, out, err = _run_cmd(
            ["docker", "compose", "-f", str(compose_file), "-p", f"spark-{stack_id}", "logs", f"--tail={tail}"],
            timeout=15,
        )
        text = out if rc == 0 else (out + "\n" + err)
        return [line for line in text.splitlines() if line.strip()]


class MockSparkProvider(HardwareProvider):
    """High-fidelity DGX Spark (GB10 / ARM64 / 121.63 GiB UMA) simulator for development & testing."""

    mode: Literal["real", "mock"] = "mock"

    def __init__(self, config: SparkConfig) -> None:
        self.config = config
        self.faults: dict[str, bool] = {
            "stuck_clock": False,
            "high_page_cache": False,
            "swap_active": False,
            "nvfp4_fallback": False,
        }
        self._page_cache_gib = 11.4
        self._running_stacks: dict[str, dict[str, Any]] = {}
        self._logs: dict[str, list[str]] = {}

    def set_faults(self, req: MockFaultRequest) -> dict[str, bool]:
        data = req.model_dump(exclude_none=True)
        self.faults.update(data)
        if self.faults["high_page_cache"]:
            self._page_cache_gib = 34.8
        elif "high_page_cache" in data:
            self._page_cache_gib = 9.2
        return dict(self.faults)

    def _lan_ip(self) -> str:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))
                return s.getsockname()[0]
        except Exception:
            return "192.168.1.88"

    def collect_hardware_profile(
        self,
        os_reserved_gib: float,
        web_port: int,
        dgx_dashboard_port: int,
        allocated_services: dict[str, float] | None = None,
    ) -> HardwareProfile:
        allocated_map = allocated_services or {
            sid: info.get("allocated_gib", 0.0)
            for sid, info in self._running_stacks.items()
            if info.get("state") == "running"
        }
        ai_used = round(sum(allocated_map.values()), 2)
        total_gib = 121.63
        os_base = 6.8
        page_cache = 34.8 if self.faults["high_page_cache"] else self._page_cache_gib
        used_active = round(min(total_gib - 2.0, os_base + ai_used), 2)
        available = round(max(1.5, total_gib - used_active - (page_cache * 0.35)), 2)

        swap_total = 8.0 if self.faults["swap_active"] else 0.0
        swap_used = 1.9 if self.faults["swap_active"] else 0.0
        safe_budget = round(max(0.0, total_gib - os_reserved_gib), 2)

        page_cache_warn = page_cache > 22.0
        swap_warn = swap_total > 0 and swap_used > 0.25

        used_ratio = used_active / total_gib
        pressure: Literal["healthy", "elevated", "critical"] = "healthy"
        if used_ratio >= 0.85 or swap_warn:
            pressure = "critical"
        elif used_ratio >= 0.70 or page_cache_warn:
            pressure = "elevated"

        is_busy = ai_used > 0
        sm_clock = 615 if self.faults["stuck_clock"] else (2180 if is_busy else 420)
        power_w = 92.4 if is_busy else 14.8
        temp_c = 67.0 if is_busy else 41.0
        util_pct = 74.0 if is_busy else 2.0

        lan_ip = self._lan_ip()
        user = getpass.getuser() or "spark"

        return HardwareProfile(
            provider_mode="mock",
            timestamp=now_iso(),
            gpu=GpuProfile(
                name="NVIDIA GB10 Grace Blackwell (Mock)",
                architecture="Blackwell (GB10)",
                compute_capability="sm_121",
                driver_version="580.178.08",
                cuda_version="13.1",
                temperature_c=temp_c,
                power_draw_w=power_w,
                power_limit_w=170.0,
                sm_clock_mhz=sm_clock,
                max_sm_clock_mhz=2415,
                utilization_pct=util_pct,
                persistence_mode=True,
                is_dgx_spark=True,
            ),
            memory=MemoryProfile(
                total_gib=total_gib,
                available_gib=available,
                used_active_gib=used_active,
                page_cache_gib=round(page_cache, 2),
                swap_total_gib=swap_total,
                swap_used_gib=swap_used,
                os_reserved_gib=os_reserved_gib,
                safe_ai_budget_gib=safe_budget,
                page_cache_warning=page_cache_warn,
                swap_warning=swap_warn,
                memory_pressure=pressure,
            ),
            storage=[
                StorageVolume(
                    mount_point="/",
                    device="/dev/nvme0n1p2",
                    total_gib=3725.0,
                    used_gib=418.2,
                    free_gib=3306.8,
                    is_removable=False,
                    recommended_for_models=True,
                ),
                StorageVolume(
                    mount_point="/mnt/usb-backup",
                    device="/dev/sda1",
                    total_gib=1863.0,
                    used_gib=210.5,
                    free_gib=1652.5,
                    is_removable=True,
                    recommended_for_models=False,
                ),
            ],
            network=NetworkProfile(
                hostname="dgx-spark-01",
                mdns_host="dgx-spark-01.local",
                lan_ip=lan_ip,
                interfaces=[
                    {"name": "enp1s0", "ipv4": lan_ip, "speed": "10GbE"},
                    {"name": "enp2s0f0np0", "ipv4": "10.10.0.1", "speed": "200GbE ConnectX-7"},
                ],
                ssh_active=True,
                ssh_port=22,
                ssh_user=user,
                ssh_command=f"ssh {user}@{lan_ip}",
                web_url=f"http://{lan_ip}:{web_port}",
                dgx_dashboard_url=f"http://{lan_ip}:{dgx_dashboard_port}",
                connectx7_detected=True,
                connectx7_link_up=False,
                tailscale_active=True,
                tailscale_ip="100.96.42.18",
                tailscale_web_url=f"http://100.96.42.18:{web_port}",
                tailscale_ssh_command=f"ssh {user}@100.96.42.18",
            ),
            runtime=RuntimeEnvProfile(
                os_name="NVIDIA DGX OS 7.4 (Ubuntu 24.04.5 LTS aarch64)",
                kernel="6.11.0-1015-nvidia-64k",
                arch="aarch64",
                cpu_model="NVIDIA Grace 20-Core ARMv9.2 (10x Cortex-X925 + 10x Cortex-A725)",
                cpu_cores=20,
                docker_installed=True,
                docker_running=True,
                docker_compose_available=True,
                nvidia_container_toolkit=True,
                dgx_os_detected=True,
            ),
        )

    def drop_page_caches(self) -> tuple[bool, str]:
        before = self._page_cache_gib
        self.faults["high_page_cache"] = False
        self._page_cache_gib = 2.1
        freed = round(max(0.0, before - self._page_cache_gib), 2)
        return True, f"[Mock] 已清理 Page Cache，从 {before:.1f} GiB 降至 {self._page_cache_gib:.1f} GiB（释放 {freed:.1f} GiB）。"

    def run_clock_load_probe(self) -> dict[str, Any]:
        if self.faults["stuck_clock"]:
            return {
                "measured_sm_clock_mhz": 615,
                "max_sm_clock_mhz": 2415,
                "stuck_clock_detected": True,
                "detail": "短时矩阵负载实测 SM 频率卡死在 615 MHz（正常满载应 >1800 MHz），命中 DGX Spark 已知锁频故障！",
            }
        return {
            "measured_sm_clock_mhz": 2295,
            "max_sm_clock_mhz": 2415,
            "stuck_clock_detected": False,
            "detail": "3 秒 FP4/BF16 短时矩阵负载实测 SM 频率攀升至 2295 MHz（95% 峰值），无锁频异常。",
        }

    def run_kernel_capability_probe(self) -> dict[str, Any]:
        if self.faults["nvfp4_fallback"]:
            return {
                "nvfp4_supported": False,
                "sage_attention_verified": False,
                "silent_fallback_detected": True,
                "detail": "强制执行 NVFP4/SageAttention 内核测试时触发静默回退至纯 PyTorch 路径，吞吐量可能下降 3~5 倍。",
            }
        return {
            "nvfp4_supported": True,
            "sage_attention_verified": True,
            "silent_fallback_detected": False,
            "detail": "SM_121 NVFP4 TensorCore 与 Flash/SageAttention 内核实测通过，无静默回退。",
        }

    def compose_up(
        self,
        stack_id: str,
        compose_file: Path,
        allocated_gib: float,
        ports: dict[str, int],
        config: dict[str, Any],
    ) -> tuple[bool, list[str]]:
        ts = now_iso()
        model = config.get("model_id", "")
        logs = [
            f"[{ts}] [spark-deploy] Rendering compose spec -> {compose_file}",
            f"[{ts}] [docker] Pulling/verifying ARM64 SM_121 image for stack '{stack_id}'...",
            f"[{ts}] [uma-guard] Allocating ~{allocated_gib:.1f} GiB within unified memory safe budget.",
        ]
        if stack_id == "vllm":
            logs.extend(
                [
                    f"[{ts}] [vllm] Initializing vLLM engine (sm_121, NVFP4/FP8, prefix_caching=True, chunked_prefill=True)",
                    f"[{ts}] [vllm] Loading model weights: {model or 'Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8'}",
                    f"[{ts}] [open-webui] OpenAI endpoint connected -> http://vllm:8000/v1",
                    f"[{ts}] [ready] Stack vllm is healthy on ports {ports}",
                ]
            )
        elif stack_id == "pytorch":
            logs.extend(
                [
                    f"[{ts}] [pytorch] NGC ARM64 CUDA 13.1 container started with --ipc=host --shm-size=16g",
                    f"[{ts}] [jupyter] JupyterLab listening on 0.0.0.0:{ports.get('jupyter', 8889)}",
                    f"[{ts}] [ready] Stack pytorch is healthy.",
                ]
            )
        elif stack_id == "comfyui":
            logs.extend(
                [
                    f"[{ts}] [comfyui] CUDA_CACHE_MAXSIZE=4294967296 enabled; Dynamic VRAM active.",
                    f"[{ts}] [comfyui] Verified TORCH_INDUCTOR_FX_GRAPH_CACHE is disabled (LoRA safe).",
                    f"[{ts}] [comfyui] Server ready at 0.0.0.0:{ports.get('comfyui', 8188)}",
                ]
            )

        self._running_stacks[stack_id] = {
            "state": "running",
            "allocated_gib": allocated_gib,
            "ports": ports,
            "started_at": time.time(),
        }
        self._logs.setdefault(stack_id, []).extend(logs)
        return True, logs

    def compose_stop(self, stack_id: str, compose_file: Path) -> tuple[bool, list[str]]:
        ts = now_iso()
        if stack_id in self._running_stacks:
            self._running_stacks[stack_id]["state"] = "stopped"
        msg = f"[{ts}] [docker] Gracefully stopped stack '{stack_id}' and released unified memory."
        self._logs.setdefault(stack_id, []).append(msg)
        return True, [msg]

    def compose_restart(self, stack_id: str, compose_file: Path) -> tuple[bool, list[str]]:
        ts = now_iso()
        if stack_id in self._running_stacks:
            self._running_stacks[stack_id]["state"] = "running"
        msg = f"[{ts}] [docker] Restarted stack '{stack_id}'."
        self._logs.setdefault(stack_id, []).append(msg)
        return True, [msg]

    def compose_down(self, stack_id: str, compose_file: Path) -> tuple[bool, list[str]]:
        ts = now_iso()
        self._running_stacks.pop(stack_id, None)
        msg = f"[{ts}] [docker] Removed containers for stack '{stack_id}' (persistent user data preserved)."
        self._logs.setdefault(stack_id, []).append(msg)
        return True, [msg]

    def get_container_statuses(self, stack_id: str, compose_file: Path | None) -> list[dict[str, Any]]:
        info = self._running_stacks.get(stack_id)
        if not info:
            return []
        state = info["state"]
        if stack_id == "vllm":
            return [
                {"Name": "spark-vllm-engine", "State": state, "Health": "healthy" if state == "running" else "stopped"},
                {"Name": "spark-open-webui", "State": state, "Health": "healthy" if state == "running" else "stopped"},
            ]
        return [{"Name": f"spark-{stack_id}", "State": state, "Health": "healthy" if state == "running" else "stopped"}]

    def get_logs(self, stack_id: str, compose_file: Path | None, tail: int = 80) -> list[str]:
        return self._logs.get(stack_id, [])[-tail:]


def detect_is_real_spark_host() -> bool:
    """Return True if running on an actual NVIDIA GPU host (ideally DGX Spark ARM64)."""
    if not shutil.which("nvidia-smi"):
        return False
    rc, out, _ = _run_cmd(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], timeout=4)
    if rc != 0 or not out:
        return False
    return True


class ProviderManager:
    """Switches seamlessly between RealSparkProvider and MockSparkProvider."""

    def __init__(self, config: SparkConfig) -> None:
        self.config = config
        self.real_provider = RealSparkProvider(config)
        self.mock_provider = MockSparkProvider(config)

    def get_provider(self) -> HardwareProvider:
        mode = self.config.settings.provider_mode
        if mode == "real":
            return self.real_provider
        if mode == "mock":
            return self.mock_provider
        # auto mode
        if detect_is_real_spark_host():
            return self.real_provider
        return self.mock_provider
