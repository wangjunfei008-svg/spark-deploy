"""Unified runtime container shared by FastAPI backend and sparkctl CLI."""

from __future__ import annotations

from pathlib import Path

from spark_deploy.config import SparkConfig, get_config, reset_config
from spark_deploy.core.backup import BackupManager
from spark_deploy.core.deployer import DeployManager
from spark_deploy.core.doctor import BenchmarkRunner, SparkDoctor
from spark_deploy.core.models_manager import LocalModelManager
from spark_deploy.core.profiler import HardwareProfiler
from spark_deploy.core.provider import ProviderManager
from spark_deploy.core.registry import RecipeRegistry
from spark_deploy.core.scheduler import UmaScheduler
from spark_deploy.core.telemetry import TelemetryStore


class SparkRuntime:
    """Single source of truth wiring all SparkDeploy core engines."""

    def __init__(self, config: SparkConfig) -> None:
        self.config = config
        self.providers = ProviderManager(config)
        self.profiler = HardwareProfiler(config, self.providers)
        self.scheduler = UmaScheduler(config)
        self.deployer = DeployManager(config, self.providers, self.profiler, self.scheduler)
        self.doctor = SparkDoctor(config, self.providers, self.profiler)
        self.benchmark = BenchmarkRunner(config, self.providers, self.profiler)
        self.backup = BackupManager(config, self.deployer)
        self.telemetry = TelemetryStore(self.providers, self.profiler)
        self.models = LocalModelManager(config, self.providers, self.profiler)
        self.registry = RecipeRegistry(config)


_runtime_singleton: SparkRuntime | None = None


def get_runtime() -> SparkRuntime:
    global _runtime_singleton
    if _runtime_singleton is None:
        _runtime_singleton = SparkRuntime(get_config())
    return _runtime_singleton


def reset_runtime(base_dir: Path | None = None) -> SparkRuntime:
    global _runtime_singleton
    cfg = reset_config(base_dir=base_dir)
    _runtime_singleton = SparkRuntime(cfg)
    return _runtime_singleton
