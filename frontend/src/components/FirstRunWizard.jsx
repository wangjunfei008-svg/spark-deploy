import React, { useState } from 'react';
import {
  CheckCircle2,
  AlertTriangle,
  Rocket,
  Sparkles,
  Gauge,
  ExternalLink,
  X,
} from 'lucide-react';
import { api } from '../api';

const GOALS = [
  {
    id: 'coding',
    presetId: 'vllm',
    title: '极速编码与日常大模型对话',
    desc: '部署 vLLM + Open WebUI，加载 Qwen3-Coder-30B-A3B (FP8 MoE)，实测 ~44 tok/s，加载仅需 ~35 秒。',
    config: { model_id: 'Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8' },
    tag: '最推荐',
  },
  {
    id: 'flagship',
    presetId: 'vllm',
    title: '旗舰 120B 超大模型体验',
    desc: '发挥 128GB 统一内存与原生 NVFP4 优势，运行 gpt-oss-120b (~50 tok/s)。',
    config: { model_id: 'openai/gpt-oss-120b' },
    tag: '128GB 满血',
  },
  {
    id: 'pytorch',
    presetId: 'pytorch',
    title: 'AI 研发与 LoRA 微调环境',
    desc: '启动 NGC ARM64 CUDA 13 PyTorch + JupyterLab，内置 --ipc=host 与 16GB 共享内存。',
    config: {},
    tag: '科研微调',
  },
  {
    id: 'comfyui',
    presetId: 'comfyui',
    title: 'Flux / 视频生成创作平台',
    desc: '启动 ComfyUI (Dynamic VRAM + 4GB CUDA 缓存 + 防过流保护)，局域网浏览器直接作图。',
    config: {},
    tag: '多模态',
  },
];

export default function FirstRunWizard({ hardware, onClose, onRefresh, onNavigate, notify }) {
  const [step, setStep] = useState(1);
  const [selectedGoal, setSelectedGoal] = useState(GOALS[0]);
  const [launching, setLaunching] = useState(false);
  const [deployRes, setDeployRes] = useState(null);

  if (!hardware) return null;

  const checks = [
    { ok: hardware.gpu.is_dgx_spark, label: `GPU: ${hardware.gpu.name} (${hardware.gpu.compute_capability})` },
    { ok: hardware.memory.total_gib > 64, label: `统一内存: ${hardware.memory.total_gib.toFixed(1)} GiB (安全 AI 预算 ${hardware.memory.safe_ai_budget_gib.toFixed(1)} GiB)` },
    { ok: hardware.runtime.docker_running, label: `Docker & NVIDIA Container Toolkit: ${hardware.runtime.docker_running ? '已就绪' : '未就绪'}` },
    { ok: hardware.network.ssh_active, label: `局域网直连与 SSH: ${hardware.network.lan_ip} (${hardware.network.ssh_active ? '在线' : '离线'})` },
  ];

  async function handleLaunch() {
    setLaunching(true);
    try {
      const res = await api.deploy({
        preset_id: selectedGoal.presetId,
        config: selectedGoal.config,
        stop_conflicting: true,
        drop_caches: true,
      });
      setDeployRes(res);
      setStep(3);
      await onRefresh();
      notify(`${res.service.name} 启动完成！`, 'ok');
    } catch (err) {
      notify(`启动失败: ${err.message}`, 'error');
    } finally {
      setLaunching(false);
    }
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="首次使用引导向导">
      <div className="modal-card" style={{ maxWidth: 660 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
            <Sparkles size={20} color="var(--accent-green-bright)" />
            <h3 style={{ margin: 0, fontSize: 16 }}>
              DGX Spark 快速上手向导 · 步骤 {step} / 3
            </h3>
          </div>
          <button className="btn btn-sm" onClick={onClose} aria-label="关闭向导">
            <X size={14} />
          </button>
        </div>

        {step === 1 && (
          <>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
              已完成本机硬件与环境体检，所有核心参数已按 DGX Spark 128GB UMA 架构自动适配：
            </p>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {checks.map((c, idx) => (
                <div
                  key={idx}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    padding: '10px 12px',
                    borderRadius: 'var(--radius-sm)',
                    background: 'var(--bg-terminal)',
                    border: '1px solid var(--border-subtle)',
                    fontSize: 13,
                  }}
                >
                  {c.ok ? (
                    <CheckCircle2 size={16} color="var(--status-ok)" />
                  ) : (
                    <AlertTriangle size={16} color="var(--status-warn)" />
                  )}
                  <span>{c.label}</span>
                </div>
              ))}
            </div>
            <div className="modal-actions">
              <button className="btn" onClick={onClose}>
                跳过向导
              </button>
              <button id="wizard-next-1" className="btn btn-primary" onClick={() => setStep(2)}>
                下一步：选择使用场景
              </button>
            </div>
          </>
        )}

        {step === 2 && (
          <>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
              选择你现在最想在 DGX Spark 上运行的工作流，点击一键启动即可按社区最优默认配置完成部署：
            </p>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {GOALS.map((g) => (
                <div
                  key={g.id}
                  className={`model-row ${selectedGoal.id === g.id ? 'selected' : ''}`}
                  onClick={() => setSelectedGoal(g)}
                >
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <strong>{g.title}</strong>
                      <span className="badge badge-ok">{g.tag}</span>
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 3 }}>{g.desc}</div>
                  </div>
                </div>
              ))}
            </div>
            <div className="modal-actions">
              <button className="btn" onClick={() => setStep(1)}>
                上一步
              </button>
              <button
                id="wizard-launch"
                className="btn btn-primary"
                disabled={launching}
                onClick={handleLaunch}
              >
                <Rocket size={15} />
                {launching ? '正在编排并启动...' : `一键启动：${selectedGoal.title}`}
              </button>
            </div>
          </>
        )}

        {step === 3 && deployRes && (
          <>
            <div className="notice notice-ok">
              <CheckCircle2 size={18} style={{ flexShrink: 0 }} />
              <span>
                <strong>{deployRes.service.name}</strong> 已就绪！分配 UMA 内存约{' '}
                <span className="mono">{deployRes.service.allocated_memory_gib} GiB</span>。
              </span>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {Object.entries(deployRes.service.urls || {}).map(([label, url]) => (
                <div key={label} className="cmd-bar">
                  <span>
                    {label}: {url}
                  </span>
                  <a href={url} target="_blank" rel="noreferrer" className="btn btn-sm btn-primary">
                    打开 <ExternalLink size={12} />
                  </a>
                </div>
              ))}
            </div>

            <div className="modal-actions">
              {deployRes.service.id === 'vllm' && (
                <button
                  className="btn"
                  onClick={() => {
                    onClose();
                    onNavigate('doctor');
                  }}
                >
                  <Gauge size={14} /> 跑一次性能压测
                </button>
              )}
              <button
                className="btn btn-primary"
                onClick={() => {
                  onClose();
                  onNavigate('services');
                }}
              >
                进入控制台
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
