"""Local model cache scanner & disk space manager (HuggingFace / ModelScope / local dirs)."""

from __future__ import annotations

import hashlib
import os
import shutil
from datetime import datetime
from pathlib import Path

from spark_deploy.config import SparkConfig
from spark_deploy.core.profiler import HardwareProfiler
from spark_deploy.core.provider import ProviderManager
from spark_deploy.models.schemas import LocalModelItem


def _dir_size_bytes(path: Path) -> int:
    total = 0
    for root, _, files in os.walk(path, followlinks=False):
        for fname in files:
            fp = Path(root) / fname
            try:
                if not fp.is_symlink():
                    total += fp.stat().st_size
            except OSError:
                pass
    return total


def _guess_quant(name: str) -> str:
    upper = name.upper()
    for tag in ("NVFP4", "MXFP8", "FP8", "FP4", "AWQ", "GPTQ", "EXL3", "GGUF", "BF16"):
        if tag in upper:
            return tag
    return "auto"


def _make_id(path_str: str) -> str:
    return hashlib.sha1(path_str.encode("utf-8")).hexdigest()[:12]


class LocalModelManager:
    """Scans HuggingFace/ModelScope/local model caches, computes true disk usage, and deletes models safely."""

    def __init__(self, config: SparkConfig, providers: ProviderManager, profiler: HardwareProfiler) -> None:
        self.config = config
        self.providers = providers
        self.profiler = profiler
        self._deleted_mock_ids: set[str] = set()

    def _candidate_roots(self) -> list[tuple[str, Path]]:
        roots: list[tuple[str, Path]] = []
        seen: set[Path] = set()

        def add(source: str, raw: str | Path | None) -> None:
            if not raw:
                return
            p = Path(raw).expanduser()
            try:
                resolved = p.resolve()
            except OSError:
                return
            if resolved.exists() and resolved.is_dir() and resolved not in seen:
                seen.add(resolved)
                roots.append((source, resolved))

        models_dir = Path(self.config.settings.models_dir or self.config.models_dir)
        add("huggingface", models_dir / "huggingface" / "hub")
        add("modelscope", models_dir / "modelscope")
        add("local_dir", models_dir)

        hf_home = os.environ.get("HF_HOME")
        if hf_home:
            add("huggingface", Path(hf_home) / "hub")
        hf_hub_cache = os.environ.get("HUGGINGFACE_HUB_CACHE")
        if hf_hub_cache:
            add("huggingface", Path(hf_hub_cache))
        add("huggingface", Path.home() / ".cache" / "huggingface" / "hub")
        return roots

    def _mock_models(self, safe_budget: float) -> list[LocalModelItem]:
        models_root = Path(self.config.settings.models_dir or self.config.models_dir)
        catalog = [
            ("Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8", 31.4, "FP8", "2026-12-20 14:22"),
            ("openai/gpt-oss-120b", 64.8, "NVFP4", "2026-12-21 09:15"),
            ("RedHatAI/Qwen3.5-122B-A10B-NVFP4", 68.2, "NVFP4", "2026-12-22 18:40"),
            ("openai/gpt-oss-20b", 18.6, "FP8", "2026-12-18 11:05"),
        ]
        items: list[LocalModelItem] = []
        for model_id, size_gib, quant, mtime in catalog:
            folder = f"models--{model_id.replace('/', '--')}"
            fake_path = str(models_root / "huggingface" / "hub" / folder)
            mid = _make_id(fake_path)
            if mid in self._deleted_mock_ids:
                continue
            items.append(
                LocalModelItem(
                    id=mid,
                    model_id=model_id,
                    source="huggingface",
                    path=fake_path,
                    size_gib=size_gib,
                    modified_at=mtime,
                    quantization=quant,
                    fits_in_uma=(size_gib * 1.15) <= safe_budget,
                    is_mock=True,
                )
            )
        return items

    def scan_models(self, allocated_services: dict[str, float] | None = None) -> dict:
        profile = self.profiler.inspect(allocated_services=allocated_services)
        safe_budget = profile.memory.safe_ai_budget_gib
        items: list[LocalModelItem] = []
        seen_ids: set[str] = set()

        for source, root in self._candidate_roots():
            try:
                entries = sorted(root.iterdir())
            except OSError:
                continue

            for entry in entries:
                if not entry.is_dir():
                    continue
                if source == "huggingface":
                    if not entry.name.startswith("models--"):
                        continue
                    model_id = entry.name[len("models--") :].replace("--", "/")
                elif source == "local_dir":
                    if entry.name in ("huggingface", "modelscope", "comfyui"):
                        continue
                    model_id = entry.name
                else:
                    model_id = entry.name

                path_str = str(entry.resolve())
                mid = _make_id(path_str)
                if mid in seen_ids:
                    continue
                seen_ids.add(mid)

                size_gib = round(_dir_size_bytes(entry) / (1024**3), 2)
                try:
                    mtime = datetime.fromtimestamp(entry.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                except OSError:
                    mtime = "-"

                items.append(
                    LocalModelItem(
                        id=mid,
                        model_id=model_id,
                        source=source,  # type: ignore[arg-type]
                        path=path_str,
                        size_gib=size_gib,
                        modified_at=mtime,
                        quantization=_guess_quant(model_id),
                        fits_in_uma=(max(size_gib, 1.0) * 1.15) <= safe_budget,
                        is_mock=False,
                    )
                )

        if not items and self.providers.get_provider().mode == "mock":
            items = self._mock_models(safe_budget)

        items.sort(key=lambda x: x.size_gib, reverse=True)
        total_disk_gib = round(sum(x.size_gib for x in items), 2)
        return {
            "total_count": len(items),
            "total_disk_gib": total_disk_gib,
            "safe_ai_budget_gib": safe_budget,
            "models": [m.model_dump() for m in items],
        }

    def delete_model(self, item_id: str) -> dict:
        scanned = self.scan_models()
        target = next((m for m in scanned["models"] if m["id"] == item_id), None)
        if not target:
            raise KeyError(f"未找到本地模型记录: {item_id}")

        if target["is_mock"]:
            self._deleted_mock_ids.add(item_id)
            return {
                "ok": True,
                "deleted_id": item_id,
                "model_id": target["model_id"],
                "freed_gib": target["size_gib"],
                "message": f"[Mock] 已清理本地缓存 {target['model_id']}，释放 {target['size_gib']:.2f} GiB 磁盘空间。",
            }

        target_path = self.config.validate_host_path(target["path"])
        if not target_path.exists():
            raise FileNotFoundError(f"模型目录不存在: {target_path}")
        shutil.rmtree(target_path)
        return {
            "ok": True,
            "deleted_id": item_id,
            "model_id": target["model_id"],
            "freed_gib": target["size_gib"],
            "message": f"已删除本地模型目录 {target['model_id']}，释放 {target['size_gib']:.2f} GiB 磁盘空间。",
        }
