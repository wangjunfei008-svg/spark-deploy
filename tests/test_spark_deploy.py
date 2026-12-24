"""End-to-end tests covering profiler, UMA scheduler, A/C/D deployer, doctor, backup/restore, API, and CLI."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from spark_deploy.cli.sparkctl import app as cli_app
from spark_deploy.config import PathPolicyError
from spark_deploy.core.runtime import reset_runtime
from spark_deploy.main import create_app


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SPARK_DEPLOY_HOME", str(tmp_path))
    monkeypatch.setenv("SPARK_DEPLOY_MODE", "mock")
    rt = reset_runtime(base_dir=tmp_path)
    app = create_app()
    client = TestClient(app)
    return rt, client, tmp_path


def test_hardware_profile_and_cache_drop(isolated_env):
    _, client, _ = isolated_env
    res = client.get("/api/hardware")
    assert res.status_code == 200
    hw = res.json()
    assert hw["provider_mode"] == "mock"
    assert hw["gpu"]["compute_capability"] == "sm_121"
    assert hw["memory"]["total_gib"] == pytest.approx(121.63, abs=0.1)
    assert hw["memory"]["safe_ai_budget_gib"] == pytest.approx(101.63, abs=0.1)

    # Inject high page cache fault then drop caches
    client.post("/api/mock/faults", json={"high_page_cache": True})
    hw2 = client.get("/api/hardware").json()
    assert hw2["memory"]["page_cache_warning"] is True

    drop = client.post("/api/hardware/drop-caches").json()
    assert drop["ok"] is True
    assert drop["memory"]["page_cache_gib"] < 5.0


def test_presets_and_uma_exclusive_conflict_guard(isolated_env):
    _, client, _ = isolated_env
    presets = client.get("/api/presets").json()
    assert [p["code"] for p in presets] == ["A", "C", "D"]
    vllm_preset = next(p for p in presets if p["id"] == "vllm")
    assert any(m["architecture"] == "MoE" and m["recommended"] for m in vllm_preset["recommended_models"])

    # Deploy A (vLLM)
    dep_vllm = client.post("/api/deploy", json={"preset_id": "vllm"})
    assert dep_vllm.status_code == 200
    assert dep_vllm.json()["service"]["status"] == "running"
    assert "vllm" in dep_vllm.json()["compose_yaml"]

    # Attempting to deploy D (ComfyUI) concurrently should trigger HTTP 409 UMA protection
    dep_comfy_blocked = client.post("/api/deploy", json={"preset_id": "comfyui"})
    assert dep_comfy_blocked.status_code == 409
    conflict = dep_comfy_blocked.json()["detail"]["conflict"]
    assert conflict["requires_switch"] is True
    assert "vllm" in conflict["conflicting_services"]

    # Deploy D with stop_conflicting=True switches cleanly
    dep_comfy_switch = client.post(
        "/api/deploy",
        json={"preset_id": "comfyui", "stop_conflicting": True},
    )
    assert dep_comfy_switch.status_code == 200
    assert "vllm" in dep_comfy_switch.json()["stopped_services"]
    assert "TORCH_INDUCTOR_FX_GRAPH_CACHE: '0'" in dep_comfy_switch.json()["compose_yaml"]

    # Force concurrent deployment of C (PyTorch) succeeds when explicitly requested
    dep_pytorch_force = client.post(
        "/api/deploy",
        json={"preset_id": "pytorch", "force_concurrent": True},
    )
    assert dep_pytorch_force.status_code == 200
    services = {s["id"]: s for s in client.get("/api/services").json()}
    assert services["vllm"]["status"] == "stopped"
    assert services["comfyui"]["status"] == "running"
    assert services["pytorch"]["status"] == "running"


def test_path_whitelist_blocks_sensitive_host_mounts(isolated_env):
    rt, client, _ = isolated_env
    with pytest.raises(PathPolicyError):
        rt.config.validate_host_path("/")
    with pytest.raises(PathPolicyError):
        rt.config.validate_host_path("/etc/shadow")

    resp = client.post(
        "/api/deploy",
        json={"preset_id": "pytorch", "config": {"workspace_dir": "/etc/spark-bad"}},
    )
    assert resp.status_code == 400
    assert "安全策略禁止" in resp.json()["detail"]


def test_doctor_fault_detection_and_benchmark(isolated_env):
    _, client, _ = isolated_env
    # Clean state -> healthy
    doc_ok = client.get("/api/doctor").json()
    assert doc_ok["overall_status"] == "healthy"

    # Inject stuck clock + swap + nvfp4 fallback -> critical
    client.post(
        "/api/mock/faults",
        json={"stuck_clock": True, "swap_active": True, "nvfp4_fallback": True},
    )
    doc_fail = client.get("/api/doctor").json()
    assert doc_fail["overall_status"] == "critical"
    failed_ids = {c["id"] for c in doc_fail["checks"] if c["status"] == "fail"}
    assert {"gpu_stuck_clock", "uma_swap_guard", "kernel_silent_fallback"}.issubset(failed_ids)

    # Clear stuck clock, deploy vLLM and benchmark
    client.post("/api/mock/faults", json={"stuck_clock": False, "swap_active": False, "nvfp4_fallback": False})
    client.post("/api/deploy", json={"preset_id": "vllm"})
    bench = client.post("/api/benchmark", json={"service_id": "vllm", "prompt_tokens": 512, "output_tokens": 128})
    assert bench.status_code == 200
    data = bench.json()
    assert data["decode_tps"] > 30.0
    assert data["prefill_tps"] > 1000.0


def test_tiered_backup_sqlite_consistency_and_rollback_restore(isolated_env):
    _, client, _ = isolated_env
    # Deploy vLLM so SQLite webui.db and compose exist
    assert client.post("/api/deploy", json={"preset_id": "vllm"}).status_code == 200

    # Create L1 backup
    bak = client.post("/api/backups", json={"tier": "L1", "label": "baseline-vllm", "target_type": "local"})
    assert bak.status_code == 200
    rec = bak.json()
    assert rec["tier"] == "L1"
    assert rec["sqlite_consistent"] is True
    assert rec["model_manifest_count"] >= 1
    assert Path(rec["archive_path"]).exists()

    # Uninstall vLLM, then restore backup and verify rollback snapshot created
    client.post("/api/services/vllm/uninstall")
    restore = client.post("/api/backups/restore", json={"backup_id": rec["id"], "create_rollback_snapshot": True})
    assert restore.status_code == 200
    res_data = restore.json()
    assert res_data["rollback_backup_id"] is not None
    assert len(res_data["model_pull_commands"]) >= 1

    all_baks = client.get("/api/backups").json()
    assert any(b["is_pre_restore"] for b in all_baks)


def test_sparkctl_cli_commands(isolated_env):
    runner = CliRunner()
    r1 = runner.invoke(cli_app, ["inspect"])
    assert r1.exit_code == 0
    assert "DGX Spark" in r1.stdout

    r2 = runner.invoke(cli_app, ["deploy", "vllm"])
    assert r2.exit_code == 0
    assert "部署成功" in r2.stdout

    r3 = runner.invoke(cli_app, ["doctor"])
    assert r3.exit_code == 0
    assert "PASS" in r3.stdout

    r4 = runner.invoke(cli_app, ["backup", "create", "--tier", "L1", "--label", "cli-test"])
    assert r4.exit_code == 0
    assert "备份完成" in r4.stdout


def test_v02_telemetry_tailscale_and_sm121_flags(isolated_env):
    _, client, _ = isolated_env
    hw = client.get("/api/hardware").json()
    assert hw["network"]["tailscale_active"] is True
    assert hw["network"]["tailscale_web_url"].startswith("http://100.")

    tel = client.get("/api/telemetry/history").json()
    assert len(tel["points"]) >= 12
    assert len(tel["top_processes"]) >= 1

    dep = client.post("/api/deploy", json={"preset_id": "vllm"}).json()
    compose = dep["compose_yaml"]
    assert "fastsafetensors" in compose
    assert "--max-num-seqs" in compose
    assert "VLLM_ATTENTION_BACKEND: FLASHINFER" in compose
    assert "VLLM_NVFP4_GEMM_BACKEND: marlin" in compose
    assert "VLLM_FLASHINFER_MOE_BACKEND: latency" in compose


def test_v03_models_recipes_gateway_drain_and_bench_history(isolated_env):
    _, client, _ = isolated_env

    # 1. Local models scan & delete
    models_res = client.get("/api/models")
    assert models_res.status_code == 200
    mdata = models_res.json()
    assert mdata["total_count"] >= 3
    assert mdata["total_disk_gib"] > 50.0
    first_id = mdata["models"][0]["id"]
    del_res = client.delete(f"/api/models/{first_id}")
    assert del_res.status_code == 200
    assert client.get("/api/models").json()["total_count"] == mdata["total_count"] - 1

    # 2. Upstream recipes list & offline-safe sync
    rec_list = client.get("/api/recipes").json()
    assert rec_list["count"] >= 4
    sync_res = client.post("/api/recipes/sync?allow_network=false")
    assert sync_res.status_code == 200
    assert sync_res.json()["last_synced_at"] is not None

    # 3. Gateway returns 503 when vLLM is not running
    gw_down = client.get("/api/engine/v1/models")
    assert gw_down.status_code == 503

    # 4. Deploy vLLM -> load telemetry stamped + gateway active
    dep_vllm = client.post("/api/deploy", json={"preset_id": "vllm"}).json()
    assert dep_vllm["service"]["load_time_s"] is not None
    assert dep_vllm["service"]["memory_delta_gib"] is not None
    assert "固定网关 (Cursor/IDE)" in dep_vllm["service"]["urls"]

    gw_models = client.get("/api/engine/v1/models")
    assert gw_models.status_code == 200
    assert gw_models.json()["object"] == "list"

    gw_chat = client.post(
        "/api/engine/v1/chat/completions",
        json={"model": "auto", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert gw_chat.status_code == 200
    assert "choices" in gw_chat.json()

    # 5. Benchmark persists to history with Markdown report
    b1 = client.post("/api/benchmark", json={"service_id": "vllm"}).json()
    assert "DGX Spark Benchmark Report" in b1["markdown_report"]
    hist = client.get("/api/benchmarks/history").json()
    assert len(hist) == 1
    assert hist[0]["id"] == b1["id"]

    # 6. Switch from vLLM to ComfyUI logs UMA memory drain wait
    sw = client.post("/api/deploy", json={"preset_id": "comfyui", "stop_conflicting": True}).json()
    assert any("[uma-drain]" in line for line in sw["logs"])
    assert sw["service"]["load_time_s"] is not None


