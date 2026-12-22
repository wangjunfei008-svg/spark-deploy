"""Runtime configuration, directory layout, and mount-path whitelist."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class AppSettings(BaseModel):
    """Persisted user-adjustable platform settings."""

    provider_mode: Literal["auto", "real", "mock"] = "auto"
    host: str = "0.0.0.0"
    port: int = 8888
    dgx_dashboard_port: int = 11000
    data_root: str = ""
    models_dir: str = ""
    backups_dir: str = ""
    os_reserved_gib: float = Field(default=20.0, ge=8.0, le=64.0)
    enforce_exclusive_guard: bool = True
    auto_drop_caches_before_deploy: bool = True
    hf_mirror_mode: Literal["official", "hf-mirror", "modelscope"] = "official"
    lan_pin_enabled: bool = False
    lan_pin: str = ""
    backup_retention_count: int = Field(default=5, ge=1, le=50)
    auto_backup_enabled: bool = False
    auto_backup_schedule: str = "weekly"


SENSITIVE_MOUNT_PREFIXES = (
    "/etc",
    "/root",
    "/boot",
    "/proc",
    "/sys",
    "/dev",
    "/var/run/docker.sock",
    "/usr",
    "/bin",
    "/sbin",
    "/lib",
)


class PathPolicyError(ValueError):
    """Raised when a requested host mount path violates safety whitelist rules."""


class SparkConfig:
    """Centralized configuration manager."""

    def __init__(self, base_dir: Path | None = None) -> None:
        env_base = os.environ.get("SPARK_DEPLOY_HOME")
        self.base_dir = Path(base_dir or env_base or (Path.home() / ".spark-deploy")).expanduser().resolve()
        self.stacks_dir = self.base_dir / "stacks"
        self.data_dir = self.base_dir / "data"
        self.models_dir = self.base_dir / "models"
        self.backups_dir = self.base_dir / "backups"
        self.logs_dir = self.base_dir / "logs"
        self.settings_file = self.base_dir / "settings.json"
        self.state_file = self.base_dir / "state.json"

        for d in (self.base_dir, self.stacks_dir, self.data_dir, self.models_dir, self.backups_dir, self.logs_dir):
            d.mkdir(parents=True, exist_ok=True)

        self._settings = self._load_settings()

    def _load_settings(self) -> AppSettings:
        defaults = AppSettings(
            provider_mode=os.environ.get("SPARK_DEPLOY_MODE", "auto"),  # type: ignore[arg-type]
            host=os.environ.get("SPARK_DEPLOY_HOST", "0.0.0.0"),
            port=int(os.environ.get("SPARK_DEPLOY_PORT", "8888")),
            data_root=str(self.data_dir),
            models_dir=str(self.models_dir),
            backups_dir=str(self.backups_dir),
        )
        if self.settings_file.exists():
            try:
                raw = json.loads(self.settings_file.read_text(encoding="utf-8"))
                merged = defaults.model_dump()
                merged.update(raw)
                return AppSettings(**merged)
            except Exception:
                return defaults
        return defaults

    @property
    def settings(self) -> AppSettings:
        return self._settings

    def update_settings(self, patch: dict) -> AppSettings:
        current = self._settings.model_dump()
        for key, value in patch.items():
            if key in current and value is not None:
                current[key] = value
        updated = AppSettings(**current)
        # Validate paths if updated
        if updated.data_root:
            self.validate_host_path(updated.data_root)
        if updated.models_dir:
            self.validate_host_path(updated.models_dir)
        if updated.backups_dir:
            self.validate_host_path(updated.backups_dir)
        self._settings = updated
        self.settings_file.write_text(
            json.dumps(self._settings.model_dump(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return self._settings

    def allowed_mount_roots(self) -> list[Path]:
        """Host directories permitted for Docker volume mounts and backups."""
        roots = [
            self.base_dir,
            Path.home().resolve(),
            Path("/data"),
            Path("/mnt"),
            Path("/media"),
            Path("/tmp/spark-deploy"),
        ]
        extra = os.environ.get("SPARK_DEPLOY_ALLOWED_ROOTS", "")
        for item in extra.split(":"):
            item = item.strip()
            if item:
                roots.append(Path(item).expanduser().resolve())
        return roots

    def validate_host_path(self, raw_path: str) -> Path:
        """Ensure host mount path is inside allowed roots and never targets sensitive OS paths."""
        if not raw_path or not raw_path.strip():
            raise PathPolicyError("路径不能为空")
        resolved = Path(raw_path).expanduser().resolve()
        path_str = str(resolved)

        if path_str == "/":
            raise PathPolicyError("安全策略禁止挂载宿主机根目录 /")

        for prefix in SENSITIVE_MOUNT_PREFIXES:
            if path_str == prefix or path_str.startswith(prefix + "/"):
                raise PathPolicyError(f"安全策略禁止挂载或写入系统敏感路径: {prefix}")

        allowed = self.allowed_mount_roots()
        for root in allowed:
            try:
                resolved.relative_to(root)
                return resolved
            except ValueError:
                continue

        allowed_text = ", ".join(str(r) for r in allowed)
        raise PathPolicyError(f"路径 {path_str} 不在允许挂载目录白名单内 ({allowed_text})")


_config_singleton: SparkConfig | None = None


def get_config() -> SparkConfig:
    global _config_singleton
    if _config_singleton is None:
        _config_singleton = SparkConfig()
    return _config_singleton


def reset_config(base_dir: Path | None = None) -> SparkConfig:
    global _config_singleton
    _config_singleton = SparkConfig(base_dir=base_dir)
    return _config_singleton
