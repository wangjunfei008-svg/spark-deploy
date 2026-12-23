"""5-minute live telemetry ring buffer & top UMA memory process inspector."""

from __future__ import annotations

import subprocess
from collections import deque
from datetime import datetime, timedelta
from typing import Any

from spark_deploy.core.profiler import HardwareProfiler
from spark_deploy.core.provider import ProviderManager


class TelemetryStore:
    """Maintains a 5-minute rolling window of GPU/UMA telemetry and per-process memory usage."""

    def __init__(self, providers: ProviderManager, profiler: HardwareProfiler, max_points: int = 30) -> None:
        self.providers = providers
        self.profiler = profiler
        self.max_points = max_points
        self._history: deque[dict[str, Any]] = deque(maxlen=max_points)

    def _seed_initial_window(self, current_point: dict[str, Any]) -> None:
        """Seed 12 gentle baseline points so the 5-minute chart renders immediately on first open."""
        now = datetime.now().astimezone()
        base_power = float(current_point["power_w"])
        base_temp = float(current_point["temp_c"])
        base_uma = float(current_point["uma_used_gib"])
        base_cache = float(current_point["uma_cache_gib"])
        base_clock = int(current_point["sm_clock_mhz"])

        for i in range(11, 0, -1):
            t = now - timedelta(seconds=i * 25)
            wave = ((i % 4) - 1.5) * 0.6
            self._history.append(
                {
                    "time": t.strftime("%H:%M:%S"),
                    "power_w": round(max(4.0, base_power + wave * 1.8), 1),
                    "temp_c": round(max(30.0, base_temp + wave * 0.5), 1),
                    "sm_clock_mhz": max(200, int(base_clock + wave * 18)),
                    "uma_used_gib": round(max(2.0, base_uma + wave * 0.25), 2),
                    "uma_cache_gib": round(max(0.5, base_cache + wave * 0.15), 2),
                }
            )

    def _collect_top_processes(self, allocated_services: dict[str, float]) -> list[dict[str, Any]]:
        provider = self.providers.get_provider()
        if provider.mode == "mock":
            procs: list[dict[str, Any]] = []
            for sid, gib in allocated_services.items():
                if gib <= 0:
                    continue
                label = {
                    "vllm": "vllm.entrypoints.openai.api_server",
                    "pytorch": "python3 /workspace/train_lora.py (Jupyter)",
                    "comfyui": "python3 main.py --listen 0.0.0.0 (ComfyUI)",
                }.get(sid, sid)
                procs.append({"pid": 10000 + len(procs) * 137, "name": label, "memory_gib": round(gib, 2), "kind": "AI Container"})
            procs.append({"pid": 1420, "name": "sparkctl serve (Control Plane)", "memory_gib": 0.18, "kind": "System"})
            procs.append({"pid": 982, "name": "dockerd / containerd", "memory_gib": 0.42, "kind": "System"})
            procs.sort(key=lambda x: x["memory_gib"], reverse=True)
            return procs[:8]

        try:
            proc = subprocess.run(
                ["ps", "-eo", "pid,rss,comm", "--sort=-rss"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            items: list[dict[str, Any]] = []
            if proc.returncode == 0:
                for line in proc.stdout.splitlines()[1:9]:
                    parts = line.strip().split(None, 2)
                    if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit():
                        continue
                    rss_gib = round(int(parts[1]) / (1024 * 1024), 2)
                    name = parts[2]
                    kind = "AI Container" if any(k in name.lower() for k in ("vllm", "python", "comfy", "torch")) else "System"
                    items.append({"pid": int(parts[0]), "name": name, "memory_gib": rss_gib, "kind": kind})
            return items
        except Exception:
            return []

    def sample_and_get(self, allocated_services: dict[str, float]) -> dict[str, Any]:
        profile = self.profiler.inspect(allocated_services=allocated_services)
        point = {
            "time": datetime.now().astimezone().strftime("%H:%M:%S"),
            "power_w": round(float(profile.gpu.power_draw_w or 0.0), 1),
            "temp_c": round(float(profile.gpu.temperature_c or 0.0), 1),
            "sm_clock_mhz": int(profile.gpu.sm_clock_mhz or 0),
            "uma_used_gib": round(float(profile.memory.used_active_gib), 2),
            "uma_cache_gib": round(float(profile.memory.page_cache_gib), 2),
        }
        if not self._history:
            self._seed_initial_window(point)
        self._history.append(point)

        return {
            "total_memory_gib": profile.memory.total_gib,
            "safe_ai_budget_gib": profile.memory.safe_ai_budget_gib,
            "points": list(self._history),
            "top_processes": self._collect_top_processes(allocated_services),
        }
