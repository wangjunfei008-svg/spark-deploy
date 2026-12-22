"""Tiered Backup & Safe Restore Engine (L1 fast snapshot + L2 cold backup, SQLite-safe, USB/SSH rsync)."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from spark_deploy.config import SparkConfig
from spark_deploy.core.deployer import DeployManager
from spark_deploy.models.schemas import (
    BackupCreateRequest,
    BackupRecord,
    RestoreRequest,
    RestoreResult,
    now_iso,
)

SSH_TARGET_RE = re.compile(r"^[a-zA-Z0-9._-]+@[a-zA-Z0-9._-]+:/[a-zA-Z0-9._/\-]+$")


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def _sqlite_consistent_copy(src_db: Path, dst_db: Path) -> bool:
    """Use SQLite online backup API so running Open WebUI DBs are never corrupted."""
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    try:
        src_conn = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True)
        dst_conn = sqlite3.connect(dst_db)
        try:
            src_conn.backup(dst_conn)
            return True
        finally:
            dst_conn.close()
            src_conn.close()
    except Exception:
        shutil.copy2(src_db, dst_db)
        return False


class BackupManager:
    """Handles L1/L2 snapshots, space safety checks, USB/SSH sync, retention, and pre-restore rollback."""

    def __init__(self, config: SparkConfig, deployer: DeployManager) -> None:
        self.config = config
        self.deployer = deployer
        self.index_file = self.config.base_dir / "backups_index.json"

    def _load_index(self) -> list[BackupRecord]:
        if not self.index_file.exists():
            return []
        try:
            raw = json.loads(self.index_file.read_text(encoding="utf-8"))
            return [BackupRecord(**item) for item in raw]
        except Exception:
            return []

    def _save_index(self, records: list[BackupRecord]) -> None:
        self.index_file.write_text(
            json.dumps([r.model_dump() for r in records], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def list_backups(self) -> list[BackupRecord]:
        records = self._load_index()
        # Sort newest first
        records.sort(key=lambda r: r.created_at, reverse=True)
        return records

    def _build_model_manifest(self) -> list[dict[str, Any]]:
        manifest: list[dict[str, Any]] = []
        services = self.deployer.list_services()
        for svc in services:
            if svc.id == "vllm" and svc.config.get("model_id"):
                mid = str(svc.config["model_id"])
                mirror = str(svc.config.get("hf_mirror_mode", "official"))
                env_prefix = "HF_ENDPOINT=https://hf-mirror.com " if mirror == "hf-mirror" else ""
                manifest.append(
                    {
                        "service": "vllm",
                        "model_id": mid,
                        "mirror_mode": mirror,
                        "pull_command": f"{env_prefix}huggingface-cli download {mid}",
                    }
                )
        models_root = Path(self.config.settings.models_dir or self.config.models_dir)
        if models_root.exists():
            for child in sorted(models_root.iterdir()):
                if child.is_dir() and child.name not in ("huggingface", "modelscope"):
                    manifest.append(
                        {
                            "service": "local",
                            "model_id": child.name,
                            "mirror_mode": "local",
                            "pull_command": f"# 本地模型目录: {child}",
                        }
                    )
        return manifest

    def _collect_custom_nodes_list(self, nodes_dir: Path) -> list[str]:
        if not nodes_dir.exists():
            return []
        return sorted([p.name for p in nodes_dir.iterdir() if p.is_dir() and not p.name.startswith(".")])

    def _resolve_backup_dir(self, req: BackupCreateRequest) -> Path:
        if req.target_type in ("local", "usb") and req.target_path:
            dest = self.config.validate_host_path(req.target_path)
            dest.mkdir(parents=True, exist_ok=True)
            return dest
        dest = self.config.validate_host_path(self.config.settings.backups_dir or str(self.config.backups_dir))
        dest.mkdir(parents=True, exist_ok=True)
        return dest

    def _check_disk_space(self, target_dir: Path, estimated_bytes: int) -> None:
        usage = shutil.disk_usage(target_dir)
        # Keep at least 1 GiB free safety floor and 1.5x estimated backup size
        required = max(int(estimated_bytes * 1.5), 100 * 1024 * 1024)
        min_floor = 1 * 1024**3
        if usage.free < required or (usage.free - estimated_bytes) < min_floor:
            free_gib = usage.free / (1024**3)
            need_gib = (estimated_bytes + min_floor) / (1024**3)
            raise ValueError(
                f"目标磁盘 {target_dir} 空间不足（当前可用 {free_gib:.2f} GiB，安全备份至少需要 {need_gib:.2f} GiB）。"
                "请更换外接 USB 盘或清理磁盘后重试。"
            )

    def create_backup(self, req: BackupCreateRequest, is_pre_restore: bool = False) -> BackupRecord:
        ts_slug = datetime.now().strftime("%Y%m%d-%H%M%S")
        prefix = "pre-restore" if is_pre_restore else req.tier.lower()
        backup_id = f"spark-{prefix}-{ts_slug}"
        label = req.label.strip() or (
            "恢复前自动回滚点" if is_pre_restore else ("L1 轻量核心快照" if req.tier == "L1" else "L2 完整冷备快照")
        )

        dest_dir = self._resolve_backup_dir(req)

        if req.target_type == "ssh":
            if not req.ssh_target or not SSH_TARGET_RE.match(req.ssh_target.strip()):
                raise ValueError("SSH 远程目标格式无效，请使用类似 user@192.168.1.50:/volume1/backups/spark 的格式。")

        services = self.deployer.list_services()
        services_included = [s.id for s in services if s.status != "not_deployed"]
        manifest = self._build_model_manifest()

        # Estimate size for space check
        est_bytes = _dir_size_bytes(self.config.stacks_dir) + _dir_size_bytes(self.config.data_dir)
        if req.tier == "L2" and req.include_models_weights:
            models_dir = Path(self.config.settings.models_dir or self.config.models_dir)
            est_bytes += _dir_size_bytes(models_dir)
        self._check_disk_space(dest_dir, est_bytes)

        sqlite_ok = True
        archive_path = dest_dir / f"{backup_id}.tar.gz"

        with tempfile.TemporaryDirectory(prefix="spark_bak_") as tmp:
            stage = Path(tmp) / backup_id
            stage.mkdir(parents=True, exist_ok=True)

            # Platform config & state
            meta_dir = stage / "platform"
            meta_dir.mkdir()
            for fname in ("settings.json", "state.json"):
                src = self.config.base_dir / fname
                if src.exists():
                    shutil.copy2(src, meta_dir / fname)

            # Rendered docker-compose & stack configs
            if self.config.stacks_dir.exists():
                shutil.copytree(self.config.stacks_dir, stage / "stacks", dirs_exist_ok=True)

            # L1 User data (SQLite-safe copy for Open WebUI + PyTorch notebooks + ComfyUI workflows)
            data_stage = stage / "data"
            data_stage.mkdir()

            for svc in services:
                if svc.id == "vllm":
                    webui_dir = Path(str(svc.config.get("data_dir", self.config.data_dir / "open-webui")))
                    if webui_dir.exists():
                        out_dir = data_stage / "open-webui"
                        out_dir.mkdir(parents=True, exist_ok=True)
                        for f in webui_dir.rglob("*"):
                            if f.is_file():
                                rel = f.relative_to(webui_dir)
                                target_f = out_dir / rel
                                if f.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
                                    ok = _sqlite_consistent_copy(f, target_f)
                                    sqlite_ok = sqlite_ok and ok
                                else:
                                    target_f.parent.mkdir(parents=True, exist_ok=True)
                                    shutil.copy2(f, target_f)
                elif svc.id == "pytorch":
                    ws_dir = Path(str(svc.config.get("workspace_dir", self.config.data_dir / "pytorch-workspace")))
                    if ws_dir.exists():
                        out_ws = data_stage / "pytorch-workspace"
                        for f in ws_dir.rglob("*"):
                            if not f.is_file():
                                continue
                            # In L1 skip huge checkpoints (>200MB); include in L2
                            if req.tier == "L1" and f.stat().st_size > 200 * 1024 * 1024:
                                continue
                            rel = f.relative_to(ws_dir)
                            dst = out_ws / rel
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(f, dst)
                elif svc.id == "comfyui":
                    user_dir = Path(str(svc.config.get("user_dir", self.config.data_dir / "comfyui-user")))
                    if user_dir.exists():
                        shutil.copytree(user_dir, data_stage / "comfyui-user", dirs_exist_ok=True)
                    nodes_dir = Path(str(svc.config.get("custom_nodes_dir", self.config.data_dir / "comfyui-custom-nodes")))
                    nodes_list = self._collect_custom_nodes_list(nodes_dir)
                    (data_stage / "comfyui_custom_nodes.json").write_text(
                        json.dumps(nodes_list, indent=2, ensure_ascii=False),
                        encoding="utf-8",
                    )
                    if req.tier == "L2":
                        out_dir = Path(str(svc.config.get("output_dir", self.config.data_dir / "comfyui-output")))
                        if out_dir.exists():
                            shutil.copytree(out_dir, data_stage / "comfyui-output", dirs_exist_ok=True)

            # L2 optional model weights
            if req.tier == "L2" and req.include_models_weights:
                models_dir = Path(self.config.settings.models_dir or self.config.models_dir)
                if models_dir.exists():
                    shutil.copytree(models_dir, stage / "models", dirs_exist_ok=True)

            # Write manifest
            manifest_payload = {
                "backup_id": backup_id,
                "created_at": now_iso(),
                "tier": req.tier,
                "label": label,
                "services_included": services_included,
                "sqlite_consistent": sqlite_ok,
                "models": manifest,
            }
            (stage / "manifest.json").write_text(
                json.dumps(manifest_payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

            with tarfile.open(archive_path, "w:gz") as tar:
                tar.add(stage, arcname=backup_id)

        final_archive_ref = str(archive_path)
        if req.target_type == "ssh" and req.ssh_target:
            if shutil.which("rsync"):
                proc = subprocess.run(
                    ["rsync", "-az", "--partial", str(archive_path), req.ssh_target.strip()],
                    capture_output=True,
                    text=True,
                    timeout=600,
                    check=False,
                )
                if proc.returncode != 0:
                    raise RuntimeError(f"SSH rsync 传输失败: {proc.stderr.strip() or proc.stdout.strip()}")
                final_archive_ref = f"{req.ssh_target.strip().rstrip('/')}/{archive_path.name}"
            else:
                raise RuntimeError("宿主机未安装 rsync，无法执行 SSH 局域网增量备份。")

        size_mb = round(archive_path.stat().st_size / (1024 * 1024), 3)
        record = BackupRecord(
            id=backup_id,
            created_at=now_iso(),
            tier=req.tier,
            label=label,
            target_type=req.target_type,
            archive_path=final_archive_ref,
            size_mb=size_mb,
            services_included=services_included,
            model_manifest_count=len(manifest),
            sqlite_consistent=sqlite_ok,
            is_pre_restore=is_pre_restore,
        )

        records = self._load_index()
        records.append(record)
        records = self._apply_retention(records)
        self._save_index(records)
        return record

    def _apply_retention(self, records: list[BackupRecord]) -> list[BackupRecord]:
        limit = self.config.settings.backup_retention_count
        normal = [r for r in records if not r.is_pre_restore]
        pre = [r for r in records if r.is_pre_restore]
        normal.sort(key=lambda r: r.created_at, reverse=True)
        keep_normal = normal[:limit]
        drop_normal = normal[limit:]
        for item in drop_normal:
            if item.target_type in ("local", "usb"):
                p = Path(item.archive_path)
                if p.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass
        pre.sort(key=lambda r: r.created_at, reverse=True)
        return keep_normal + pre[:3]

    def delete_backup(self, backup_id: str) -> bool:
        records = self._load_index()
        kept: list[BackupRecord] = []
        found = False
        for rec in records:
            if rec.id == backup_id:
                found = True
                if rec.target_type in ("local", "usb"):
                    p = Path(rec.archive_path)
                    if p.exists():
                        p.unlink(missing_ok=True)
            else:
                kept.append(rec)
        if found:
            self._save_index(kept)
        return found

    def restore_backup(self, req: RestoreRequest) -> RestoreResult:
        records = self._load_index()
        target = next((r for r in records if r.id == req.backup_id), None)
        if not target:
            raise KeyError(f"未找到备份记录: {req.backup_id}")

        archive = Path(target.archive_path)
        if not archive.exists():
            raise FileNotFoundError(f"备份归档文件不存在: {archive}")

        rollback_id: str | None = None
        if req.create_rollback_snapshot:
            rollback = self.create_backup(
                BackupCreateRequest(tier="L1", label=f"恢复 {req.backup_id} 前的回滚点", target_type="local"),
                is_pre_restore=True,
            )
            rollback_id = rollback.id

        restored_items: list[str] = []
        pull_commands: list[str] = []

        with tempfile.TemporaryDirectory(prefix="spark_restore_") as tmp:
            with tarfile.open(archive, "r:gz") as tar:
                tar.extractall(path=tmp, filter="data")

            extracted_root = Path(tmp) / target.id
            if not extracted_root.exists():
                children = [p for p in Path(tmp).iterdir() if p.is_dir()]
                extracted_root = children[0] if children else Path(tmp)

            # Restore platform state & settings
            platform_dir = extracted_root / "platform"
            if platform_dir.exists():
                for fname in ("settings.json", "state.json"):
                    src = platform_dir / fname
                    if src.exists():
                        shutil.copy2(src, self.config.base_dir / fname)
                        restored_items.append(f"platform/{fname}")

            # Restore stacks compose files
            stacks_src = extracted_root / "stacks"
            if stacks_src.exists():
                shutil.copytree(stacks_src, self.config.stacks_dir, dirs_exist_ok=True)
                restored_items.append("stacks/docker-compose.yml")

            # Restore data directory
            data_src = extracted_root / "data"
            if data_src.exists():
                for sub in data_src.iterdir():
                    if sub.is_dir():
                        shutil.copytree(sub, self.config.data_dir / sub.name, dirs_exist_ok=True)
                        restored_items.append(f"data/{sub.name}")

            # Parse model manifest
            manifest_file = extracted_root / "manifest.json"
            if manifest_file.exists():
                m = json.loads(manifest_file.read_text(encoding="utf-8"))
                for item in m.get("models", []):
                    cmd = item.get("pull_command")
                    if cmd:
                        pull_commands.append(cmd)

        self.deployer.reload_state()

        return RestoreResult(
            backup_id=req.backup_id,
            restored_at=now_iso(),
            rollback_backup_id=rollback_id,
            restored_items=restored_items,
            model_pull_commands=pull_commands,
            message=f"已成功还原备份 {req.backup_id}（共恢复 {len(restored_items)} 项配置与数据）。",
        )
