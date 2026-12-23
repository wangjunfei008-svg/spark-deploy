import React, { useEffect, useState } from 'react';
import {
  Rocket,
  Sliders,
  ShieldAlert,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cpu,
  AlertTriangle,
} from 'lucide-react';
import { api } from '../api';

export default function DeployView({ presets, hardware, services, onRefresh, onNavigate, notify }) {
  const [selectedId, setSelectedId] = useState('vllm');
  const [modelCategory, setModelCategory] = useState('all');
  const [configMap, setConfigMap] = useState({});
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [dropCaches, setDropCaches] = useState(true);
  const [deploying, setDeploying] = useState(false);
  const [conflictModal, setConflictModal] = useState(null);
  const [lastResult, setLastResult] = useState(null);

  useEffect(() => {
    if (!presets || presets.length === 0) return;
    setConfigMap((prev) => {
      const next = { ...prev };
      for (const p of presets) {
        if (!next[p.id]) {
          next[p.id] = { ...p.default_config };
        }
      }
      return next;
    });
  }, [presets]);

  const currentPreset = presets.find((p) => p.id === selectedId) || presets[0];
  const currentConfig = configMap[selectedId] || currentPreset?.default_config || {};
  const existingSvc = services.find((s) => s.id === selectedId);

  function updateField(key, value) {
    setConfigMap((prev) => ({
      ...prev,
      [selectedId]: {
        ...(prev[selectedId] || currentPreset.default_config),
        [key]: value,
      },
    }));
  }

  function resetToDefault() {
    if (!currentPreset) return;
    setConfigMap((prev) => ({
      ...prev,
      [selectedId]: { ...currentPreset.default_config },
    }));
    notify(`已恢复 [${currentPreset.code}] 默认高性能配置`, 'info');
  }

  async function executeDeploy({ stopConflicting = false, forceConcurrent = false } = {}) {
    if (!currentPreset) return;
    setDeploying(true);
    setConflictModal(null);
    try {
      const res = await api.deploy({
        preset_id: currentPreset.id,
        config: currentConfig,
        stop_conflicting: stopConflicting,
        force_concurrent: forceConcurrent,
        drop_caches: dropCaches,
      });
      setLastResult(res);
      notify(`${currentPreset.name} 部署完成并已启动！`, 'ok');
      await onRefresh();
    } catch (err) {
      if (err.status === 409 && err.data?.detail?.conflict) {
        setConflictModal(err.data.detail.conflict);
      } else {
        notify(`部署失败: ${err.message}`, 'error');
      }
    } finally {
      setDeploying(false);
    }
  }

  if (!currentPreset) {
    return <div className="panel">正在加载预设配方...</div>;
  }

  return (
    <>
      {/* 3 Scenario Cards (A / C / D) */}
      <div className="grid-3">
        {presets.map((p) => {
          const svc = services.find((s) => s.id === p.id);
          const isSelected = p.id === selectedId;
          return (
            <div
              key={p.id}
              id={`preset-card-${p.id}`}
              className={`preset-card ${isSelected ? 'selected' : ''}`}
              onClick={() => {
                setSelectedId(p.id);
                setLastResult(null);
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <span className="preset-code">{p.code}</span>
                  <div>
                    <div style={{ fontWeight: 600, fontSize: 15 }}>{p.name}</div>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{p.subtitle}</div>
                  </div>
                </div>
                {svc && svc.status !== 'not_deployed' && (
                  <span className={`badge ${svc.status === 'running' ? 'badge-ok' : 'badge-warn'}`}>
                    {svc.status}
                  </span>
                )}
              </div>
              <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-secondary)', lineHeight: 1.55 }}>
                {p.description}
              </p>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: 'auto', paddingTop: 6 }}>
                <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                  默认内存 ~{p.default_memory_gib} GiB
                </span>
                <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
                  {Object.entries(p.default_ports)
                    .map(([k, v]) => `${k}:${v}`)
                    .join(' · ')}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Main Configuration & One-Click Deploy Panel */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">
              <span className="preset-code">{currentPreset.code}</span>
              {currentPreset.name} — DGX Spark 智能默认配置
            </h3>
            <p className="panel-subtitle">{currentPreset.image_notes}</p>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn btn-sm" onClick={resetToDefault}>
              恢复默认参数
            </button>
            <button
              id="btn-toggle-advanced"
              className="btn btn-sm"
              onClick={() => setShowAdvanced((v) => !v)}
            >
              <Sliders size={14} />
              {showAdvanced ? '收起高级参数' : '展开高级参数'}
              {showAdvanced ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            </button>
          </div>
        </div>

        {/* Built-in Spark Optimizations */}
        <div
          style={{
            background: 'var(--bg-terminal)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 'var(--radius-sm)',
            padding: '14px 16px',
            marginBottom: 18,
          }}
        >
          <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--accent-green-bright)', marginBottom: 8 }}>
            已针对 GB10 (SM_121 / ARM64 / 128GB UMA) 自动预置的社区最优参数：
          </div>
          <ul className="opt-list">
            {currentPreset.spark_optimizations.map((opt, idx) => (
              <li key={idx}>{opt}</li>
            ))}
          </ul>
        </div>

        {/* Preset A: MoE Model Selector with Category Filter */}
        {currentPreset.id === 'vllm' && (
          <div style={{ marginBottom: 18 }}>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: 10,
                marginBottom: 10,
              }}
            >
              <div style={{ fontSize: 13, fontWeight: 600, display: 'flex', alignItems: 'center', gap: 8 }}>
                <Cpu size={15} /> 选择推理模型（按 273 GB/s 带宽优选 MoE + NVFP4/FP8）
              </div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {[
                  { id: 'all', label: '全部' },
                  { id: 'coding', label: '最佳编码' },
                  { id: 'flagship', label: '旗舰 120B' },
                  { id: 'fastest', label: '极速轻量' },
                  { id: 'batch', label: '离线批处理' },
                ].map((cat) => (
                  <button
                    key={cat.id}
                    className={`btn btn-sm ${modelCategory === cat.id ? 'btn-primary' : ''}`}
                    onClick={() => setModelCategory(cat.id)}
                  >
                    {cat.label}
                  </button>
                ))}
              </div>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {currentPreset.recommended_models
                .filter((m) => modelCategory === 'all' || m.category === modelCategory)
                .map((m) => {
                  const selected = currentConfig.model_id === m.id;
                  return (
                    <div
                      key={m.id}
                      className={`model-row ${selected ? 'selected' : ''}`}
                      onClick={() => updateField('model_id', m.id)}
                    >
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <strong style={{ fontSize: 13.5 }}>{m.label}</strong>
                          <span className={`badge ${m.architecture === 'MoE' ? 'badge-ok' : 'badge-warn'}`}>
                            {m.architecture}
                          </span>
                          <span className="badge badge-info">{m.quantization}</span>
                          {m.recommended && <span className="badge badge-ok">推荐</span>}
                        </div>
                        <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                          {m.id}
                        </span>
                        <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{m.note}</span>
                      </div>
                      <div style={{ textAlign: 'right', flexShrink: 0 }} className="mono">
                        <div style={{ fontSize: 13, fontWeight: 600, color: m.architecture === 'MoE' ? 'var(--status-ok)' : 'var(--status-warn)' }}>
                          {m.est_decode_tps}
                        </div>
                        <div style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                          Prefill {m.est_prefill_tps} · 加载 {m.est_load_time || '~45s'}
                        </div>
                        <div style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
                          预计 ~{m.est_memory_gib} GiB
                        </div>
                      </div>
                    </div>
                  );
                })}
            </div>
          </div>
        )}

        {/* Quick Essential Fields */}
        <div className="form-grid" style={{ marginBottom: 16 }}>
          {currentPreset.id === 'vllm' && (
            <>
              <div className="field">
                <label>模型 HuggingFace / ModelScope ID（支持自定义）</label>
                <input
                  type="text"
                  className="mono"
                  value={currentConfig.model_id || ''}
                  onChange={(e) => updateField('model_id', e.target.value)}
                />
              </div>
              <div className="field">
                <label>模型下载源</label>
                <select
                  value={currentConfig.hf_mirror_mode || 'official'}
                  onChange={(e) => updateField('hf_mirror_mode', e.target.value)}
                >
                  <option value="official">HuggingFace 官方源</option>
                  <option value="hf-mirror">HF-Mirror 国内加速镜像</option>
                  <option value="modelscope">ModelScope 魔搭社区</option>
                </select>
              </div>
            </>
          )}

          {currentPreset.id === 'pytorch' && (
            <>
              <div className="field">
                <label>JupyterLab 局域网端口</label>
                <input
                  type="number"
                  value={currentConfig.jupyter_port ?? 8889}
                  onChange={(e) => updateField('jupyter_port', Number(e.target.value))}
                />
              </div>
              <div className="field">
                <label>预计 UMA 内存预算（GiB）</label>
                <input
                  type="number"
                  value={currentConfig.memory_budget_gib ?? 28}
                  onChange={(e) => updateField('memory_budget_gib', Number(e.target.value))}
                />
              </div>
            </>
          )}

          {currentPreset.id === 'comfyui' && (
            <>
              <div className="field">
                <label>ComfyUI 局域网访问端口</label>
                <input
                  type="number"
                  value={currentConfig.comfyui_port ?? 8188}
                  onChange={(e) => updateField('comfyui_port', Number(e.target.value))}
                />
              </div>
              <div className="field">
                <label>预计 UMA 内存预算（GiB）</label>
                <input
                  type="number"
                  value={currentConfig.memory_budget_gib ?? 38}
                  onChange={(e) => updateField('memory_budget_gib', Number(e.target.value))}
                />
              </div>
            </>
          )}
        </div>

        {/* Advanced Options Accordion */}
        {showAdvanced && (
          <div
            style={{
              borderTop: '1px solid var(--border-subtle)',
              paddingTop: 16,
              marginBottom: 18,
              display: 'flex',
              flexDirection: 'column',
              gap: 14,
            }}
          >
            <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-secondary)' }}>高级参数微调</div>

            {currentPreset.id === 'vllm' && (
              <div className="form-grid">
                <div className="field">
                  <label>gpu-memory-utilization（UMA 建议 ≤ 0.78）</label>
                  <input
                    type="number"
                    step="0.02"
                    min="0.30"
                    max="0.82"
                    value={currentConfig.gpu_memory_utilization ?? 0.74}
                    onChange={(e) => updateField('gpu_memory_utilization', Number(e.target.value))}
                  />
                </div>
                <div className="field">
                  <label>最大上下文长度（max-model-len）</label>
                  <input
                    type="number"
                    step="1024"
                    value={currentConfig.max_model_len ?? 32768}
                    onChange={(e) => updateField('max_model_len', Number(e.target.value))}
                  />
                </div>
                <div className="field">
                  <label>vLLM API 端口</label>
                  <input
                    type="number"
                    value={currentConfig.vllm_port ?? 8000}
                    onChange={(e) => updateField('vllm_port', Number(e.target.value))}
                  />
                </div>
                <div className="field">
                  <label>Open WebUI 端口</label>
                  <input
                    type="number"
                    value={currentConfig.webui_port ?? 3000}
                    onChange={(e) => updateField('webui_port', Number(e.target.value))}
                  />
                </div>
                <div className="field">
                  <label>模型权重目录（需在安全白名单内）</label>
                  <input
                    type="text"
                    className="mono"
                    value={currentConfig.models_dir || ''}
                    onChange={(e) => updateField('models_dir', e.target.value)}
                  />
                </div>
                <div className="field">
                  <label>vLLM 容器镜像</label>
                  <input
                    type="text"
                    className="mono"
                    value={currentConfig.vllm_image || ''}
                    onChange={(e) => updateField('vllm_image', e.target.value)}
                  />
                </div>
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={Boolean(currentConfig.enable_prefix_caching)}
                    onChange={(e) => updateField('enable_prefix_caching', e.target.checked)}
                  />
                  启用 Prefix Caching（长提示/RAG 加速）
                </label>
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={Boolean(currentConfig.enable_chunked_prefill)}
                    onChange={(e) => updateField('enable_chunked_prefill', e.target.checked)}
                  />
                  启用 Chunked Prefill
                </label>
              </div>
            )}

            {currentPreset.id === 'pytorch' && (
              <div className="form-grid">
                <div className="field">
                  <label>NGC PyTorch ARM64 镜像</label>
                  <input
                    type="text"
                    className="mono"
                    value={currentConfig.pytorch_image || ''}
                    onChange={(e) => updateField('pytorch_image', e.target.value)}
                  />
                </div>
                <div className="field">
                  <label>共享内存 shm_size (GB)</label>
                  <input
                    type="number"
                    value={currentConfig.shm_size_gb ?? 16}
                    onChange={(e) => updateField('shm_size_gb', Number(e.target.value))}
                  />
                </div>
                <div className="field">
                  <label>本地代码与微调目录</label>
                  <input
                    type="text"
                    className="mono"
                    value={currentConfig.workspace_dir || ''}
                    onChange={(e) => updateField('workspace_dir', e.target.value)}
                  />
                </div>
                <div className="field">
                  <label>Jupyter Token（留空为局域网免密）</label>
                  <input
                    type="text"
                    value={currentConfig.jupyter_token || ''}
                    onChange={(e) => updateField('jupyter_token', e.target.value)}
                  />
                </div>
              </div>
            )}

            {currentPreset.id === 'comfyui' && (
              <div className="form-grid">
                <div className="field">
                  <label>ComfyUI ARM64 SM_121 镜像</label>
                  <input
                    type="text"
                    className="mono"
                    value={currentConfig.comfyui_image || ''}
                    onChange={(e) => updateField('comfyui_image', e.target.value)}
                  />
                </div>
                <div className="field">
                  <label>CUDA PTX→SASS 缓存上限 (GB)</label>
                  <input
                    type="number"
                    min="1"
                    max="16"
                    value={currentConfig.cuda_cache_maxsize_gb ?? 4}
                    onChange={(e) => updateField('cuda_cache_maxsize_gb', Number(e.target.value))}
                  />
                </div>
                <div className="field">
                  <label>模型权重目录</label>
                  <input
                    type="text"
                    className="mono"
                    value={currentConfig.models_dir || ''}
                    onChange={(e) => updateField('models_dir', e.target.value)}
                  />
                </div>
                <div className="field">
                  <label>工作流与用户配置目录</label>
                  <input
                    type="text"
                    className="mono"
                    value={currentConfig.user_dir || ''}
                    onChange={(e) => updateField('user_dir', e.target.value)}
                  />
                </div>
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={Boolean(currentConfig.dynamic_vram)}
                    onChange={(e) => updateField('dynamic_vram', e.target.checked)}
                  />
                  启用 Dynamic VRAM（解除 64GB 上限）
                </label>
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={Boolean(currentConfig.power_spike_guard)}
                    onChange={(e) => updateField('power_spike_guard', e.target.checked)}
                  />
                  启用防过流功耗稳定模式（视频生成防硬重启）
                </label>
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={Boolean(currentConfig.disable_inductor_fx_cache)}
                    onChange={(e) => updateField('disable_inductor_fx_cache', e.target.checked)}
                  />
                  强制关闭 TORCH_INDUCTOR_FX_GRAPH_CACHE（防 LoRA 脏图）
                </label>
              </div>
            )}
          </div>
        )}

        {/* Action Bar */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: 12,
            borderTop: '1px solid var(--border-subtle)',
            paddingTop: 16,
          }}
        >
          <label className="checkbox-row">
            <input
              type="checkbox"
              checked={dropCaches}
              onChange={(e) => setDropCaches(e.target.checked)}
            />
            部署前自动清理 Linux Page Cache（释放共享统一内存池）
          </label>

          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            {hardware && (
              <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                安全上限 {hardware.memory.safe_ai_budget_gib.toFixed(1)} GiB
              </span>
            )}
            <button
              id="btn-deploy-now"
              className="btn btn-primary"
              disabled={deploying}
              onClick={() => executeDeploy()}
            >
              <Rocket size={15} />
              {deploying
                ? '正在编排并启动...'
                : existingSvc?.status === 'running'
                  ? `重新部署 ${currentPreset.name}`
                  : `一键高性能部署 [${currentPreset.code}]`}
            </button>
          </div>
        </div>
      </section>

      {/* Deployment Output Panel */}
      {lastResult && (
        <section className="panel">
          <div className="panel-header">
            <h3 className="panel-title">
              <CheckCircle2 size={16} color="var(--status-ok)" /> 部署执行结果
            </h3>
            <button className="btn btn-sm" onClick={() => onNavigate('services')}>
              前往服务管理页
            </button>
          </div>
          {lastResult.stopped_services?.length > 0 && (
            <div className="notice notice-info" style={{ marginBottom: 12 }}>
              已按 UMA 防死机策略自动停止旧服务：{lastResult.stopped_services.join(', ')}
            </div>
          )}
          <div className="terminal-box">{(lastResult.logs || []).join('\n')}</div>
        </section>
      )}

      {/* UMA Exclusive Protection Conflict Modal */}
      {conflictModal && (
        <div className="modal-backdrop" role="dialog" aria-modal="true">
          <div className="modal-card">
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <ShieldAlert size={22} color="var(--status-warn)" />
              <h3 style={{ margin: 0, fontSize: 16 }}>UMA 防死机互斥保护已拦截部署</h3>
            </div>

            <p style={{ margin: 0, fontSize: 13.5, color: 'var(--text-secondary)', lineHeight: 1.6 }}>
              {conflictModal.message}
            </p>

            <div
              style={{
                background: 'var(--bg-terminal)',
                border: '1px solid var(--border-subtle)',
                borderRadius: 'var(--radius-sm)',
                padding: '12px 14px',
                display: 'grid',
                gridTemplateColumns: 'repeat(3, 1fr)',
                gap: 10,
              }}
              className="mono"
            >
              <div>
                <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>当前已分配</div>
                <div style={{ fontSize: 16, fontWeight: 600 }}>{conflictModal.current_allocated_gib.toFixed(1)} GiB</div>
              </div>
              <div>
                <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>新服务请求</div>
                <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--status-info)' }}>
                  +{conflictModal.requested_gib.toFixed(1)} GiB
                </div>
              </div>
              <div>
                <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>UMA 安全红线</div>
                <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--status-warn)' }}>
                  {conflictModal.budget_total_gib.toFixed(1)} GiB
                </div>
              </div>
            </div>

            <div className="notice notice-warn" style={{ fontSize: 12 }}>
              <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
              <span>
                DGX Spark 社区实测：高内存容器强行并发极易触发 UMA 假死（Zombie Freeze）。推荐先停止旧服务释放内存。
              </span>
            </div>

            <div className="modal-actions">
              <button className="btn" onClick={() => setConflictModal(null)}>
                取消
              </button>
              <button
                id="btn-force-concurrent"
                className="btn btn-warn"
                onClick={() => executeDeploy({ forceConcurrent: true })}
              >
                风险自担：强制并行
              </button>
              {conflictModal.requires_switch && (
                <button
                  id="btn-stop-and-deploy"
                  className="btn btn-primary"
                  onClick={() => executeDeploy({ stopConflicting: true })}
                >
                  停止旧服务并立即部署（推荐）
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
