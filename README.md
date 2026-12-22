# SparkDeploy

专为 **NVIDIA DGX Spark (GB10 Grace Blackwell · ARM64 · 128GB UMA)** 打造的高性能部署、防死机内存调度、深度自检与分层备份控制平台。

支持 **DGX Spark 本机图形化桌面窗口** + **局域网免密 Web 直连（`0.0.0.0:8888`）** + **局域网 SSH 命令行工具（`sparkctl`）** 三位一体管理。

---

## 核心特性

1. **UMA 统一内存感知（Hardware Profiler）**
   - 规避 `nvidia-smi` 在 DGX Spark iGPU 上显示 `Memory-Usage: Not Supported` 的问题，基于 `/proc/meminfo` 精准监控活跃内存、Linux Page Cache、OS 预留保护余量与 Swap 状态。
   - 支持一键清理 Page Cache（`drop_caches`），防止缓存挤占 CUDA 统一内存池。
   - 自动识别本机 NVMe 模型盘、外接 USB 移动硬盘、ConnectX-7 网卡和局域网 SSH/Web 入口。
2. **UMA 防死机互斥调度器（Exclusive Guard）**
   - 强制保留 OS 安全余量（默认 20 GiB），防止多容器并发逼近 110+ GiB 触发 DGX Spark 社区高频的“僵尸死机（Zombie Freeze）”。
   - 冲突时弹窗一键“停止旧服务并启动新服务”，同时保留“强制并行”高级开关。
3. **三大社区验证高性能模板（A / C / D）**
   - **[A] vLLM + Open WebUI**：基于 NGC ARM64 镜像；针对 GB10 273 GB/s 物理带宽，默认精选 **MoE + NVFP4/FP8** 推荐模型（如 `Qwen3-Coder-30B-A3B`、`Qwen3.5-122B-A10B`、`gpt-oss-120b`），默认开启 Prefix Caching & Chunked Prefill，并安全封顶 `gpu-memory-utilization`。
   - **[C] NGC PyTorch (ARM64 CUDA 13) + JupyterLab**：内置 `--ipc=host`、`shm_size=16g` 与本地代码持久化。
   - **[D] ComfyUI (ARM64 SM_121)**：集成 Dynamic VRAM（解决 64GB 上限）、4GB `CUDA_CACHE_MAXSIZE`、关闭 `TORCH_INDUCTOR_FX_GRAPH_CACHE`（防换 LoRA 脏图）与防过流功耗稳定选项。
4. **Spark Doctor 静默故障自检 + vLLM 轻量压测**
   - 自动排查 GPU 锁频 Bug（513–721 MHz）、Page Cache 泄漏、Swap 风险、NVFP4/Attention 静默回退。
   - 支持对运行中的 vLLM 一键测量首字延迟（TTFT）与吞吐量（Tokens/s）。
5. **分层备份与安全恢复（L1 / L2）**
   - **L1 轻量快照**：配置、`docker-compose.yml`、Open WebUI SQLite 在线一致性热备、Notebooks、ComfyUI 工作流/节点清单与模型拉取清单（Manifest）。
   - **L2 完整冷备**：支持外接 USB 盘与局域网 SSH `rsync` 增量同步，可选 LoRA/输出图/模型权重。
   - 备份前校验磁盘余量，恢复前自动创建 `pre-restore` 回滚点。
6. **HardwareProvider 抽象与 Mock 仿真模式**
   - 在真实 DGX Spark 上自动走真实 Linux/NVIDIA/Docker 驱动；在无 GPU 的普通开发机上自动切换 **DGX Spark Mock 仿真模式**（含故障演练注入器），开箱即体验全流程。

---

## 快速安装与使用

### 在 NVIDIA DGX Spark 上一键安装
```bash
chmod +x scripts/install.sh
./scripts/install.sh
```
安装脚本将自动：
- 安装 Python 虚拟环境与 `sparkctl` 命令
- 注册 `systemd` 开机自启服务（默认监听 `0.0.0.0:8888`，避开官方 `DGX Dashboard` 的 `11000` 端口）
- 在桌面安装 **SparkDeploy** 快捷方式（双击即以独立 App 窗口运行）

### 局域网 SSH 命令行（`sparkctl`）
```bash
sparkctl inspect                       # 查看 GB10 / UMA / 存储 / SSH 硬件画像
sparkctl presets                       # 查看 A / C / D 默认高性能模板
sparkctl deploy vllm                   # 一键默认部署 vLLM + Open WebUI
sparkctl deploy comfyui --stop-conflicting  # 切换部署 ComfyUI（自动停止冲突旧服务）
sparkctl status                        # 查看服务状态与局域网访问地址
sparkctl logs vllm                     # 查看实时日志
sparkctl doctor                        # 运行 Spark Doctor 深度自检
sparkctl benchmark                     # 运行 vLLM 轻量性能压测
sparkctl backup create --tier L1       # 创建 L1 轻量核心快照
sparkctl backup list                   # 查看历史快照
sparkctl backup restore <backup-id>    # 安全还原（自动生成回滚点）
sparkctl serve --host 0.0.0.0 --port 8888   # 启动 Web 控制台
```
