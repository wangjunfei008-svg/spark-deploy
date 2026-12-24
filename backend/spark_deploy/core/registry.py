"""Upstream DGX Spark community recipe registry sync (spark-vllm-docker & spark-arena/recipe-registry)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from spark_deploy.config import SparkConfig
from spark_deploy.models.schemas import CommunityRecipe, now_iso

UPSTREAM_REPOS: list[dict[str, str]] = [
    {
        "id": "spark-vllm-docker",
        "name": "eugr/spark-vllm-docker",
        "url": "https://github.com/eugr/spark-vllm-docker.git",
        "description": "社区维护的 DGX Spark (GB10 SM_121) vLLM Docker 镜像与模型启动配方",
    },
    {
        "id": "recipe-registry",
        "name": "spark-arena/recipe-registry",
        "url": "https://github.com/spark-arena/recipe-registry.git",
        "description": "Spark Arena 社区验证的高性能单机/多机模型推理配方库",
    },
]

CURATED_FALLBACK_RECIPES: list[dict[str, Any]] = [
    {
        "id": "qwen4-35b-a3b-nvfp4",
        "name": "Qwen4 35B-A3B NVFP4 (Spark 极速编码配方)",
        "repo": "spark-arena/recipe-registry",
        "engine": "vllm",
        "model_id": "RadixArk/Qwen4-35B-A3B-NVFP4",
        "quantization": "NVFP4",
        "est_memory_gib": 36.0,
        "est_decode_tps": "55–68 tok/s",
        "tags": ["MoE", "NVFP4", "SM_121", "Coding"],
        "is_new": True,
        "description": "针对 GB10 调优的新一代 MoE NVFP4 配方，配合 fastsafetensors 与 Prefix Caching，兼顾极速响应与 262K 长上下文。",
        "config_overrides": {
            "model_id": "RadixArk/Qwen4-35B-A3B-NVFP4",
            "gpu_memory_utilization": 0.62,
            "max_model_len": 65536,
            "max_num_seqs": 8,
            "load_format": "fastsafetensors",
            "attention_backend": "FLASHINFER",
            "nvfp4_gemm_backend": "marlin",
            "flashinfer_moe_backend": "latency",
        },
    },
    {
        "id": "qwen35-122b-a10b-albond",
        "name": "Qwen3.5 122B-A10B NVFP4 (单机旗舰配方)",
        "repo": "eugr/spark-vllm-docker",
        "engine": "vllm",
        "model_id": "RedHatAI/Qwen3.5-122B-A10B-NVFP4",
        "quantization": "NVFP4",
        "est_memory_gib": 78.0,
        "est_decode_tps": "42–48 tok/s",
        "tags": ["MoE", "Flagship", "128GB UMA"],
        "is_new": False,
        "description": "Reddit r/LocalLLM 社区公认的单台 DGX Spark 最强综合模型配方。",
        "config_overrides": {
            "model_id": "RedHatAI/Qwen3.5-122B-A10B-NVFP4",
            "gpu_memory_utilization": 0.72,
            "max_model_len": 32768,
            "max_num_seqs": 4,
            "load_format": "fastsafetensors",
        },
    },
    {
        "id": "gpt-oss-120b-nvfp4",
        "name": "gpt-oss-120b NVFP4 (高吞吐推理配方)",
        "repo": "spark-arena/recipe-registry",
        "engine": "vllm",
        "model_id": "openai/gpt-oss-120b",
        "quantization": "NVFP4",
        "est_memory_gib": 74.0,
        "est_decode_tps": "48–52 tok/s",
        "tags": ["MoE", "NVFP4", "Tool Calling"],
        "is_new": False,
        "description": "原生工具调用与长文推理兼优，实测 50 tok/s 流畅交互。",
        "config_overrides": {
            "model_id": "openai/gpt-oss-120b",
            "gpu_memory_utilization": 0.70,
            "max_model_len": 32768,
            "max_num_seqs": 6,
            "load_format": "fastsafetensors",
        },
    },
    {
        "id": "nemotron-3-super-120b",
        "name": "NVIDIA Nemotron-3 Super 120B (官方推理配方)",
        "repo": "eugr/spark-vllm-docker",
        "engine": "vllm",
        "model_id": "nvidia/Nemotron-3-Super-120B-NVFP4",
        "quantization": "NVFP4",
        "est_memory_gib": 76.0,
        "est_decode_tps": "44–50 tok/s",
        "tags": ["NVIDIA", "Reasoning", "NVFP4"],
        "is_new": True,
        "description": "NVIDIA 官方面向 Blackwell NVFP4 深度优化的推理与 Agent 规划模型。",
        "config_overrides": {
            "model_id": "nvidia/Nemotron-3-Super-120B-NVFP4",
            "gpu_memory_utilization": 0.70,
            "max_model_len": 32768,
            "max_num_seqs": 6,
            "load_format": "fastsafetensors",
        },
    },
    {
        "id": "qwen3-coder-30b-a3b-fast",
        "name": "Qwen3 Coder 30B-A3B FP8 (IDE 编程助手)",
        "repo": "eugr/spark-vllm-docker",
        "engine": "vllm",
        "model_id": "Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8",
        "quantization": "FP8",
        "est_memory_gib": 42.0,
        "est_decode_tps": "42–46 tok/s",
        "tags": ["Coding", "Cursor", "Fast Load"],
        "is_new": False,
        "description": "搭配固定网关 /api/engine/v1 直连 Cursor / Continue，预留充裕内存不卡机。",
        "config_overrides": {
            "model_id": "Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8",
            "gpu_memory_utilization": 0.58,
            "max_model_len": 32768,
            "max_num_seqs": 8,
            "load_format": "fastsafetensors",
        },
    },
]


class RecipeRegistry:
    """Syncs upstream DGX Spark community recipe repos and exposes one-click deployable recipes."""

    def __init__(self, config: SparkConfig) -> None:
        self.config = config
        self.registry_dir = self.config.base_dir / "registry"
        self.registry_dir.mkdir(parents=True, exist_ok=True)
        self.cache_file = self.registry_dir / "recipes_cache.json"

    def _load_cache(self) -> dict[str, Any]:
        if self.cache_file.exists():
            try:
                return json.loads(self.cache_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {
            "last_synced_at": None,
            "repos": [
                {**r, "status": "curated_builtin", "commit": None}
                for r in UPSTREAM_REPOS
            ],
            "known_ids": [r["id"] for r in CURATED_FALLBACK_RECIPES if not r.get("is_new")],
            "recipes": CURATED_FALLBACK_RECIPES,
        }

    def _save_cache(self, data: dict[str, Any]) -> None:
        self.cache_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def list_recipes(self) -> dict[str, Any]:
        cache = self._load_cache()
        recipes = [CommunityRecipe(**r).model_dump() for r in cache.get("recipes", CURATED_FALLBACK_RECIPES)]
        return {
            "last_synced_at": cache.get("last_synced_at"),
            "repos": cache.get("repos", []),
            "count": len(recipes),
            "new_count": sum(1 for r in recipes if r.get("is_new")),
            "recipes": recipes,
        }

    def _scan_cloned_repo_recipes(self, repo_dir: Path, repo_name: str) -> list[dict[str, Any]]:
        """Extract YAML/JSON recipe metadata if present in an upstream repo."""
        discovered: list[dict[str, Any]] = []
        import yaml

        for ext in ("*.yaml", "*.yml", "*.json"):
            for fp in list(repo_dir.glob(f"recipes/{ext}"))[:20]:
                try:
                    raw = yaml.safe_load(fp.read_text(encoding="utf-8", errors="ignore"))
                    if not isinstance(raw, dict):
                        continue
                    model_id = raw.get("model") or raw.get("model_id")
                    if not model_id or not isinstance(model_id, str):
                        continue
                    rid = f"upstream-{fp.stem.lower()}"
                    discovered.append(
                        {
                            "id": rid,
                            "name": str(raw.get("name") or fp.stem),
                            "repo": repo_name,
                            "engine": "vllm",
                            "model_id": model_id,
                            "quantization": str(raw.get("quantization") or "auto"),
                            "est_memory_gib": float(raw.get("memory_gib") or 48.0),
                            "est_decode_tps": str(raw.get("est_decode_tps") or "35–55 tok/s"),
                            "tags": ["Upstream", "Synced"],
                            "is_new": True,
                            "description": str(raw.get("description") or f"同步自 {repo_name}/{fp.name}"),
                            "config_overrides": {"model_id": model_id},
                        }
                    )
                except Exception:
                    continue
        return discovered

    def sync(self, allow_network: bool = True) -> dict[str, Any]:
        prev = self._load_cache()
        prev_ids = set(prev.get("known_ids", []))
        repo_statuses: list[dict[str, Any]] = []
        merged_map: dict[str, dict[str, Any]] = {
            r["id"]: dict(r) for r in CURATED_FALLBACK_RECIPES
        }

        has_git = shutil.which("git") is not None
        for repo in UPSTREAM_REPOS:
            target_dir = self.registry_dir / repo["id"]
            status = "curated_fallback"
            commit_sha: str | None = None

            if allow_network and has_git:
                try:
                    if target_dir.exists() and (target_dir / ".git").exists():
                        proc = subprocess.run(
                            ["git", "-C", str(target_dir), "pull", "--ff-only"],
                            capture_output=True,
                            text=True,
                            timeout=12,
                            check=False,
                        )
                    else:
                        proc = subprocess.run(
                            ["git", "clone", "--depth", "1", repo["url"], str(target_dir)],
                            capture_output=True,
                            text=True,
                            timeout=15,
                            check=False,
                        )
                    if proc.returncode == 0:
                        status = "synced"
                        rc_sha = subprocess.run(
                            ["git", "-C", str(target_dir), "rev-parse", "--short", "HEAD"],
                            capture_output=True,
                            text=True,
                            timeout=5,
                            check=False,
                        )
                        if rc_sha.returncode == 0:
                            commit_sha = rc_sha.stdout.strip()
                        for rec in self._scan_cloned_repo_recipes(target_dir, repo["name"]):
                            merged_map[rec["id"]] = rec
                    else:
                        status = "offline_fallback"
                except Exception:
                    status = "offline_fallback"

            repo_statuses.append({**repo, "status": status, "commit": commit_sha})

        recipes_out: list[dict[str, Any]] = []
        for rid, rec in merged_map.items():
            rec_copy = dict(rec)
            rec_copy["is_new"] = (rid not in prev_ids) or bool(rec.get("is_new", False))
            recipes_out.append(CommunityRecipe(**rec_copy).model_dump())

        payload = {
            "last_synced_at": now_iso(),
            "repos": repo_statuses,
            "known_ids": list(merged_map.keys()),
            "recipes": recipes_out,
        }
        self._save_cache(payload)
        return self.list_recipes()
