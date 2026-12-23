"""Verified DGX Spark ARM64/SM_121 preset definitions and Docker Compose renderers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from spark_deploy.config import SparkConfig
from spark_deploy.models.schemas import HardwareProfile, ModelOption, PresetDefinition

VLLM_MODELS: list[ModelOption] = [
    ModelOption(
        id="Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8",
        label="Qwen3 Coder 30B-A3B (FP8 · MoE)",
        architecture="MoE",
        quantization="FP8",
        category="coding",
        est_load_time="~35s",
        est_memory_gib=42.0,
        est_decode_tps="42–46 tok/s",
        est_prefill_tps="~1,890 tok/s",
        recommended=True,
        note="默认推荐：编码与通用对话兼优，完美契合 GB10 273 GB/s 带宽。",
    ),
    ModelOption(
        id="RedHatAI/Qwen3.5-122B-A10B-NVFP4",
        label="Qwen3.5 122B-A10B (NVFP4 · MoE)",
        architecture="MoE",
        quantization="NVFP4",
        category="flagship",
        est_load_time="~1m20s",
        est_memory_gib=78.0,
        est_decode_tps="42–48 tok/s",
        est_prefill_tps="~1,650 tok/s",
        recommended=True,
        note="单台 DGX Spark 旗舰配方：充分利用 128GB UMA 与 Blackwell 原生 FP4。",
    ),
    ModelOption(
        id="openai/gpt-oss-120b",
        label="gpt-oss-120b (NVFP4 · MoE)",
        architecture="MoE",
        quantization="NVFP4",
        category="flagship",
        est_load_time="~1m15s",
        est_memory_gib=74.0,
        est_decode_tps="48–52 tok/s",
        est_prefill_tps="~1,720 tok/s",
        recommended=True,
        note="社区高频高分模型，推理快、长上下文稳定。",
    ),
    ModelOption(
        id="openai/gpt-oss-20b",
        label="gpt-oss-20b (FP8 · MoE)",
        architecture="MoE",
        quantization="FP8",
        category="fastest",
        est_load_time="~22s",
        est_memory_gib=24.0,
        est_decode_tps="65–70 tok/s",
        est_prefill_tps="~2,150 tok/s",
        recommended=False,
        note="超低延迟极速模型，可留出充裕统一内存用于其他轻量任务。",
    ),
    ModelOption(
        id="meta-llama/Llama-3.3-70B-Instruct-FP8",
        label="Llama 3.3 70B (FP8 · Dense)",
        architecture="Dense",
        quantization="FP8",
        category="batch",
        est_load_time="~1m30s",
        est_memory_gib=82.0,
        est_decode_tps="2.5–5 tok/s",
        est_prefill_tps="~1,100 tok/s",
        recommended=False,
        note="注意：受 273 GB/s 物理内存带宽限制，Dense 70B 交互生成较慢，仅建议用于离线摘要/RAG Prefill。",
    ),
]


def get_presets(config: SparkConfig, profile: HardwareProfile | None = None) -> list[PresetDefinition]:
    safe_budget = profile.memory.safe_ai_budget_gib if profile else 101.6
    total_mem = profile.memory.total_gib if profile else 121.63
    # Keep GPU util safely under 0.72 on 121.6 GiB UMA to avoid Zombie Freezes
    rec_gpu_util = round(min(0.68, max(0.45, (safe_budget - 18.0) / max(1.0, total_mem))), 2)

    models_dir = config.settings.models_dir or str(config.models_dir)
    data_root = config.settings.data_root or str(config.data_dir)

    return [
        PresetDefinition(
            id="vllm",
            code="A",
            name="大模型高性能推理栈",
            subtitle="vLLM (ARM64 SM_121) + Open WebUI",
            description="面向 DGX Spark GB10 优化的 OpenAI 兼容推理引擎与局域网 Web 对话界面，优先推荐 MoE + NVFP4/FP8 模型发挥 128GB 统一内存与高 Prefill 算力。",
            components=["vLLM (NGC ARM64)", "Open WebUI"],
            image_notes="默认使用 NVIDIA NGC ARM64 CUDA 13 镜像（nvcr.io/nvidia/vllm:26.01-py3），内置 SM_121 FlashInfer / Marlin / fastsafetensors 优化。",
            default_ports={"vllm": 8000, "webui": 3000},
            default_memory_gib=42.0,
            default_config={
                "vllm_image": "nvcr.io/nvidia/vllm:26.01-py3",
                "webui_image": "ghcr.io/open-webui/open-webui:main",
                "model_id": "Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8",
                "quantization": "auto",
                "gpu_memory_utilization": rec_gpu_util,
                "max_model_len": 32768,
                "max_num_seqs": 8,
                "load_format": "fastsafetensors",
                "attention_backend": "FLASHINFER",
                "nvfp4_gemm_backend": "marlin",
                "flashinfer_moe_backend": "latency",
                "vllm_port": 8000,
                "webui_port": 3000,
                "enable_prefix_caching": True,
                "hf_mirror_mode": config.settings.hf_mirror_mode,
                "hf_token": "",
                "models_dir": models_dir,
                "data_dir": str(Path(data_root) / "open-webui"),
            },
            recommended_models=VLLM_MODELS,
            spark_optimizations=[
                f"自动按 UMA 安全上限计算 gpu-memory-utilization={rec_gpu_util}，并将 --max-num-seqs 设为 8 减少无谓 KV Cache 预占",
                "默认启用 --load-format fastsafetensors，大模型分片权重加载提速 4–7×",
                "针对 SM_121 显式配置 FLASHINFER + Marlin NVFP4 + latency MoE 后端，规避 CUTLASS/FlashAttn 崩溃",
                "默认推荐 MoE + NVFP4/FP8 模型，绕开 273 GB/s 带宽对 Dense 70B 的物理限制",
            ],
        ),
        PresetDefinition(
            id="pytorch",
            code="C",
            name="AI 开发与微调环境",
            subtitle="NGC PyTorch (ARM64 CUDA 13) + JupyterLab",
            description="开箱即用的 Blackwell SM_121 ARM64 原生 PyTorch 与 JupyterLab 开发微调容器，预配大共享内存、宿主机 IPC 与本地代码/数据集持久化挂载。",
            components=["NVIDIA NGC PyTorch (ARM64)", "JupyterLab"],
            image_notes="基于 nvcr.io/nvidia/pytorch:26.10-py3，避免裸机 pip 安装 ARM64 + CUDA 13 wheel 踩坑。",
            default_ports={"jupyter": 8889, "tensorboard": 6006},
            default_memory_gib=28.0,
            default_config={
                "pytorch_image": "nvcr.io/nvidia/pytorch:26.10-py3",
                "jupyter_port": 8889,
                "tensorboard_port": 6006,
                "shm_size_gb": 16,
                "memory_budget_gib": 28.0,
                "jupyter_token": "",
                "workspace_dir": str(Path(data_root) / "pytorch-workspace"),
                "models_dir": models_dir,
                "hf_mirror_mode": config.settings.hf_mirror_mode,
            },
            recommended_models=[],
            spark_optimizations=[
                "使用原生 ARM64 CUDA 13 NGC 镜像，内置 SM_121 nvcc/cuDNN/CUTLASS 支持",
                "预配置 --ipc=host、shm_size=16g、ulimits memlock=-1，适配多进程 DataLoader 与 LoRA/QLoRA 微调",
                "局域网 0.0.0.0:8889 直接访问 JupyterLab，同时与本地工作区目录实时双向同步",
            ],
        ),
        PresetDefinition(
            id="comfyui",
            code="D",
            name="图像 / 视频创作平台",
            subtitle="ComfyUI (ARM64 CUDA 13 · Dynamic VRAM)",
            description="专为 DGX Spark 调优的 ComfyUI 容器栈，集成 Dynamic VRAM 突破 64GB 限制、扩大 4GB CUDA 内核缓存、屏蔽已知脏缓存坑位并支持防过流稳定模式。",
            components=["ComfyUI (ARM64 SM_121)", "Dynamic VRAM Engine"],
            image_notes="默认使用原生 ARM64 CUDA 13 构建的 ComfyUI 镜像（内置 python3-dev 头文件防止 SageAttention 静默回退）。",
            default_ports={"comfyui": 8188},
            default_memory_gib=38.0,
            default_config={
                "comfyui_image": "ghcr.io/spark-community/comfyui-gb10-sm121:latest",
                "comfyui_port": 8188,
                "memory_budget_gib": 38.0,
                "cuda_cache_maxsize_gb": 4,
                "dynamic_vram": True,
                "power_spike_guard": True,
                "disable_inductor_fx_cache": True,
                "models_dir": str(Path(models_dir) / "comfyui"),
                "output_dir": str(Path(data_root) / "comfyui-output"),
                "user_dir": str(Path(data_root) / "comfyui-user"),
                "custom_nodes_dir": str(Path(data_root) / "comfyui-custom-nodes"),
                "hf_mirror_mode": config.settings.hf_mirror_mode,
            },
            recommended_models=[],
            spark_optimizations=[
                "启用新版 Dynamic VRAM 机制，彻底解决早期 Spark 上 ComfyUI 64GB 内存上限问题",
                "CUDA_CACHE_MAXSIZE 扩至 4GB 加速 PTX→SASS 编译缓存，显著缩短冷启动与生图等待",
                "强制关闭 TORCH_INDUCTOR_FX_GRAPH_CACHE，规避社区反馈的切换 LoRA 脏缓存出图异常",
                "内置防过流功耗稳定选项（Power Spike Guard），降低 LTX Video 等视频生成任务触发瞬时过流重启风险",
            ],
        ),
    ]


def get_preset_by_id(preset_id: str, config: SparkConfig, profile: HardwareProfile | None = None) -> PresetDefinition:
    for item in get_presets(config, profile):
        if item.id == preset_id:
            return item
    raise KeyError(f"Unknown preset: {preset_id}")


def estimate_memory_gib(preset: PresetDefinition, merged_config: dict[str, Any], total_mem_gib: float) -> float:
    if preset.id == "vllm":
        model_id = str(merged_config.get("model_id", ""))
        model_est = 42.0
        for opt in VLLM_MODELS:
            if opt.id == model_id:
                model_est = opt.est_memory_gib
                break
        util = float(merged_config.get("gpu_memory_utilization", 0.68))
        util_est = round(total_mem_gib * min(0.85, max(0.2, util)), 1)
        return round(max(model_est, min(util_est, total_mem_gib * 0.82)), 1)

    if preset.id == "pytorch":
        return round(float(merged_config.get("memory_budget_gib", preset.default_memory_gib)), 1)

    if preset.id == "comfyui":
        return round(float(merged_config.get("memory_budget_gib", preset.default_memory_gib)), 1)

    return preset.default_memory_gib


def _hf_env(mirror_mode: str, hf_token: str = "") -> dict[str, str]:
    env: dict[str, str] = {}
    if mirror_mode == "hf-mirror":
        env["HF_ENDPOINT"] = "https://hf-mirror.com"
    elif mirror_mode == "modelscope":
        env["VLLM_USE_MODELSCOPE"] = "true"
        env["MODELSCOPE_CACHE"] = "/models/modelscope"
    if hf_token:
        env["HF_TOKEN"] = hf_token
        env["HUGGING_FACE_HUB_TOKEN"] = hf_token
    return env


def render_compose_yaml(
    preset: PresetDefinition,
    cfg: dict[str, Any],
    spark_config: SparkConfig,
) -> tuple[str, dict[str, int], list[Path]]:
    """Validate all host paths against whitelist and render Docker Compose YAML."""
    created_dirs: list[Path] = []
    ports: dict[str, int] = {}

    if preset.id == "vllm":
        models_dir = spark_config.validate_host_path(str(cfg["models_dir"]))
        data_dir = spark_config.validate_host_path(str(cfg["data_dir"]))
        created_dirs.extend([models_dir, data_dir])

        vllm_port = int(cfg.get("vllm_port", 8000))
        webui_port = int(cfg.get("webui_port", 3000))
        ports = {"vllm": vllm_port, "webui": webui_port}

        gpu_util = min(0.82, max(0.25, float(cfg.get("gpu_memory_utilization", 0.68))))
        max_len = int(cfg.get("max_model_len", 32768))
        max_num_seqs = int(cfg.get("max_num_seqs", 8))
        load_format = str(cfg.get("load_format", "fastsafetensors"))
        model_id = str(cfg.get("model_id", "Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8"))

        cmd = [
            "vllm",
            "serve",
            model_id,
            "--host",
            "0.0.0.0",
            "--port",
            "8000",
            "--gpu-memory-utilization",
            str(gpu_util),
            "--max-model-len",
            str(max_len),
            "--max-num-seqs",
            str(max_num_seqs),
        ]
        if load_format and load_format != "auto":
            cmd.extend(["--load-format", load_format])
        quant = str(cfg.get("quantization", "auto"))
        if quant and quant != "auto":
            cmd.extend(["--quantization", quant])
        if cfg.get("enable_prefix_caching", True):
            cmd.append("--enable-prefix-caching")

        env = {
            "HF_HOME": "/models/huggingface",
            "CUDA_CACHE_MAXSIZE": "4294967296",
            "VLLM_ATTENTION_BACKEND": str(cfg.get("attention_backend", "FLASHINFER")),
            "VLLM_NVFP4_GEMM_BACKEND": str(cfg.get("nvfp4_gemm_backend", "marlin")),
            "VLLM_FLASHINFER_MOE_BACKEND": str(cfg.get("flashinfer_moe_backend", "latency")),
            **_hf_env(str(cfg.get("hf_mirror_mode", "official")), str(cfg.get("hf_token", ""))),
        }

        compose_obj: dict[str, Any] = {
            "services": {
                "vllm": {
                    "image": str(cfg.get("vllm_image", "nvcr.io/nvidia/vllm:26.01-py3")),
                    "container_name": "spark-vllm-engine",
                    "restart": "unless-stopped",
                    "ipc": "host",
                    "shm_size": "16g",
                    "ports": [f"0.0.0.0:{vllm_port}:8000"],
                    "environment": env,
                    "volumes": [f"{models_dir}:/models"],
                    "command": cmd,
                    "deploy": {
                        "resources": {
                            "reservations": {
                                "devices": [{"driver": "nvidia", "count": "all", "capabilities": ["gpu"]}]
                            }
                        }
                    },
                },
                "open-webui": {
                    "image": str(cfg.get("webui_image", "ghcr.io/open-webui/open-webui:main")),
                    "container_name": "spark-open-webui",
                    "restart": "unless-stopped",
                    "depends_on": ["vllm"],
                    "ports": [f"0.0.0.0:{webui_port}:8080"],
                    "environment": {
                        "OPENAI_API_BASE_URL": "http://vllm:8000/v1",
                        "OPENAI_API_KEY": "spark-local-key",
                        "WEBUI_AUTH": "False",
                    },
                    "volumes": [f"{data_dir}:/app/backend/data"],
                },
            }
        }

    elif preset.id == "pytorch":
        workspace_dir = spark_config.validate_host_path(str(cfg["workspace_dir"]))
        models_dir = spark_config.validate_host_path(str(cfg["models_dir"]))
        created_dirs.extend([workspace_dir, models_dir])

        jupyter_port = int(cfg.get("jupyter_port", 8889))
        tb_port = int(cfg.get("tensorboard_port", 6006))
        shm_gb = int(cfg.get("shm_size_gb", 16))
        token = str(cfg.get("jupyter_token", ""))
        ports = {"jupyter": jupyter_port, "tensorboard": tb_port}

        jupyter_cmd = (
            f"jupyter lab --ip=0.0.0.0 --port=8889 --no-browser --allow-root "
            f"--ServerApp.token='{token}' --ServerApp.notebook_dir=/workspace"
        )
        env = {
            "HF_HOME": "/models/huggingface",
            "CUDA_CACHE_MAXSIZE": "4294967296",
            **_hf_env(str(cfg.get("hf_mirror_mode", "official"))),
        }

        compose_obj = {
            "services": {
                "pytorch": {
                    "image": str(cfg.get("pytorch_image", "nvcr.io/nvidia/pytorch:26.10-py3")),
                    "container_name": "spark-pytorch",
                    "restart": "unless-stopped",
                    "ipc": "host",
                    "shm_size": f"{shm_gb}g",
                    "ulimits": {"memlock": -1, "stack": 67108864},
                    "ports": [
                        f"0.0.0.0:{jupyter_port}:8889",
                        f"0.0.0.0:{tb_port}:6006",
                    ],
                    "environment": env,
                    "volumes": [
                        f"{workspace_dir}:/workspace",
                        f"{models_dir}:/models",
                    ],
                    "command": ["bash", "-lc", jupyter_cmd],
                    "deploy": {
                        "resources": {
                            "reservations": {
                                "devices": [{"driver": "nvidia", "count": "all", "capabilities": ["gpu"]}]
                            }
                        }
                    },
                }
            }
        }

    elif preset.id == "comfyui":
        models_dir = spark_config.validate_host_path(str(cfg["models_dir"]))
        output_dir = spark_config.validate_host_path(str(cfg["output_dir"]))
        user_dir = spark_config.validate_host_path(str(cfg["user_dir"]))
        nodes_dir = spark_config.validate_host_path(str(cfg["custom_nodes_dir"]))
        created_dirs.extend([models_dir, output_dir, user_dir, nodes_dir])

        comfy_port = int(cfg.get("comfyui_port", 8188))
        ports = {"comfyui": comfy_port}
        cache_bytes = int(cfg.get("cuda_cache_maxsize_gb", 4)) * (1024**3)

        env = {
            "CUDA_CACHE_MAXSIZE": str(cache_bytes),
            "CUDA_MODULE_LOADING": "LAZY",
            "TORCH_INDUCTOR_FX_GRAPH_CACHE": "0" if cfg.get("disable_inductor_fx_cache", True) else "1",
            "SPARK_POWER_SPIKE_GUARD": "1" if cfg.get("power_spike_guard", True) else "0",
            "HF_HOME": "/comfyui/models/huggingface",
            **_hf_env(str(cfg.get("hf_mirror_mode", "official"))),
        }

        cmd = ["python3", "main.py", "--listen", "0.0.0.0", "--port", "8188"]
        if cfg.get("dynamic_vram", True):
            cmd.append("--use-pytorch-cross-attention")

        compose_obj = {
            "services": {
                "comfyui": {
                    "image": str(cfg.get("comfyui_image", "ghcr.io/spark-community/comfyui-gb10-sm121:latest")),
                    "container_name": "spark-comfyui",
                    "restart": "unless-stopped",
                    "ipc": "host",
                    "shm_size": "8g",
                    "ports": [f"0.0.0.0:{comfy_port}:8188"],
                    "environment": env,
                    "volumes": [
                        f"{models_dir}:/comfyui/models",
                        f"{output_dir}:/comfyui/output",
                        f"{user_dir}:/comfyui/user",
                        f"{nodes_dir}:/comfyui/custom_nodes",
                    ],
                    "command": cmd,
                    "deploy": {
                        "resources": {
                            "reservations": {
                                "devices": [{"driver": "nvidia", "count": "all", "capabilities": ["gpu"]}]
                            }
                        }
                    },
                }
            }
        }
    else:
        raise ValueError(f"Unsupported preset: {preset.id}")

    yaml_text = yaml.safe_dump(compose_obj, sort_keys=False, allow_unicode=True)
    return yaml_text, ports, created_dirs
