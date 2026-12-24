import React, { useState } from 'react';
import {
  Cpu,
  HardDrive,
  Network,
  Terminal,
  Copy,
  Check,
  Trash2,
  AlertTriangle,
  CheckCircle2,
  Sparkles,
  ExternalLink,
} from 'lucide-react';
import { api } from '../api';
import TelemetryPanel from './TelemetryPanel';

export default function OverviewView({ hardware, telemetry, services, onRefresh, onNavigate, notify }) {
  const [copiedKey, setCopiedKey] = useState(null);
  const [droppingCache, setDroppingCache] = useState(false);

  if (!hardware) {
    return <div className="panel">正在读取 DGX Spark 硬件状态...</div>;
  }

  const { gpu, memory, storage, network, runtime, warnings, recommendations } = hardware;
  const total = Math.max(1, memory.total_gib);
  const activePct = Math.min(100, (memory.used_active_gib / total) * 100);
  const cachePct = Math.min(100 - activePct, (memory.page_cache_gib / total) * 100);
  const reservedPct = Math.min(35, (memory.os_reserved_gib / total) * 100);

  const runningCount = services.filter((s) => s.status === 'running').length;

  async function copyText(key, text) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      notify('已复制到剪贴板', 'ok');
      setTimeout(() => setCopiedKey(null), 1800);
    } catch {
      notify('浏览器未授予剪贴板权限，请手动复制', 'info');
    }
  }

  async function handleDropCaches() {
    setDroppingCache(true);
    try {
      const res = await api.dropCaches();
      notify(res.message, res.ok ? 'ok' : 'info');
      await onRefresh();
    } catch (err) {
      notify(err.message, 'error');
    } finally {
      setDroppingCache(false);
    }
  }

  return (
    <>
      {warnings?.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          {warnings.map((w, i) => (
            <div key={i} className="notice notice-warn">
              <AlertTriangle size={16} style={{ flexShrink: 0, marginTop: 2 }} />
              <span>{w}</span>
            </div>
          ))}
        </div>
      )}

      {/* Key Hardware Telemetry Strip */}
      <div className="grid-4">
        <div className="metric-card">
          <div className="metric-label">
            <span>GB10 GPU 状态</span>
            <span className="badge badge-ok">{gpu.compute_capability}</span>
          </div>
          <div className="metric-value">
            {gpu.sm_clock_mhz ?? '--'} <span style={{ fontSize: 13, fontWeight: 500, color: 'var(--text-secondary)' }}>MHz</span>
          </div>
          <div className="metric-foot">
            温度 {gpu.temperature_c ?? '--'}°C · 功耗 {gpu.power_draw_w ?? '--'}W · CUDA {gpu.cuda_version}
          </div>
        </div>

        <div className="metric-card">
          <div className="metric-label">
            <span>UMA 安全 AI 预算</span>
            <span className={`badge ${memory.memory_pressure === 'critical' ? 'badge-danger' : memory.memory_pressure === 'elevated' ? 'badge-warn' : 'badge-ok'}`}>
              {memory.memory_pressure}
            </span>
          </div>
          <div className="metric-value">
            {memory.safe_ai_budget_gib.toFixed(1)} <span style={{ fontSize: 13, fontWeight: 500, color: 'var(--text-secondary)' }}>GiB</span>
          </div>
          <div className="metric-foot">
            总可见 {memory.total_gib.toFixed(1)} GiB · OS 预留 {memory.os_reserved_gib.toFixed(0)} GiB
          </div>
        </div>

        <div className="metric-card">
          <div className="metric-label">
            <span>当前运行 AI 栈</span>
            <span className="badge badge-info">{runningCount} / 3</span>
          </div>
          <div className="metric-value">
            {services.reduce((acc, s) => acc + (s.status === 'running' ? s.allocated_memory_gib : 0), 0).toFixed(1)}{' '}
            <span style={{ fontSize: 13, fontWeight: 500, color: 'var(--text-secondary)' }}>GiB</span>
          </div>
          <div className="metric-foot">
            {runningCount > 0
              ? services
                  .filter((s) => s.status === 'running')
                  .map((s) => s.name)
                  .join(' + ')
              : '暂无运行中的模型或工作栈'}
          </div>
        </div>

        <div className="metric-card">
          <div className="metric-label">
            <span>容器与 SSH 运行时</span>
            <span className={`badge ${runtime.docker_running && network.ssh_active ? 'badge-ok' : 'badge-warn'}`}>
              {runtime.arch}
            </span>
          </div>
          <div className="metric-value" style={{ fontSize: 18, paddingTop: 4 }}>
            {runtime.docker_running ? 'Docker 就绪' : 'Docker 未运行'}
          </div>
          <div className="metric-foot">
            NV-CTK: {runtime.nvidia_container_toolkit ? '已就绪' : '未检测'} · SSH: {network.ssh_active ? '运行中' : '未运行'}
          </div>
        </div>
      </div>

      {/* Unified Memory Breakdown + LAN/SSH Quick Card */}
      <div className="grid-2-asym">
        <section className="panel">
          <div className="panel-header">
            <div>
              <h3 className="panel-title">
                <Cpu size={16} /> 统一内存（UMA）实时分布
              </h3>
              <p className="panel-subtitle">
                DGX Spark 为 iGPU UMA 架构，nvidia-smi 不显示显存，系统通过 /proc/meminfo 精准监控共享内存池
              </p>
            </div>
            <button
              id="btn-drop-caches"
              className="btn btn-sm"
              onClick={handleDropCaches}
              disabled={droppingCache}
            >
              <Trash2 size={14} />
              {droppingCache ? '清理中...' : '清理 Page Cache'}
            </button>
          </div>

          <div className="uma-bar-wrap">
            <div className="uma-bar" aria-label="Unified Memory Breakdown">
              <div className="uma-seg-active" style={{ width: `${activePct}%` }} title={`活跃占用 ${memory.used_active_gib} GiB`} />
              <div className="uma-seg-cache" style={{ width: `${cachePct}%` }} title={`Page Cache ${memory.page_cache_gib} GiB`} />
              <div className="uma-seg-free" />
              <div className="uma-seg-reserved" style={{ width: `${reservedPct}%` }} title={`OS 预留防死机保护区 ${memory.os_reserved_gib} GiB`} />
            </div>

            <div className="uma-legend">
              <span className="legend-item">
                <i className="legend-swatch" style={{ background: 'var(--accent-green)' }} />
                活跃占用 <strong className="mono">{memory.used_active_gib.toFixed(1)} GiB</strong>
              </span>
              <span className="legend-item">
                <i className="legend-swatch" style={{ background: 'var(--status-warn)' }} />
                Page Cache <strong className="mono">{memory.page_cache_gib.toFixed(1)} GiB</strong>
              </span>
              <span className="legend-item">
                <i className="legend-swatch" style={{ background: 'rgba(255,255,255,0.18)' }} />
                当前可用 <strong className="mono">{memory.available_gib.toFixed(1)} GiB</strong>
              </span>
              <span className="legend-item">
                <i className="legend-swatch" style={{ border: '1px dashed rgba(255,255,255,0.45)' }} />
                OS 保护余量 <strong className="mono">{memory.os_reserved_gib.toFixed(0)} GiB</strong>
              </span>
              <span className="legend-item">
                Swap <strong className="mono">{memory.swap_used_gib.toFixed(1)} / {memory.swap_total_gib.toFixed(1)} GiB</strong>
              </span>
            </div>
          </div>

          <div className="divider" style={{ margin: '18px 0 14px' }} />

          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', display: 'flex', alignItems: 'center', gap: 6 }}>
              <Sparkles size={14} color="var(--accent-green-bright)" /> 硬件感知与架构建议
            </div>
            <ul className="opt-list">
              {recommendations.map((rec, idx) => (
                <li key={idx}>{rec}</li>
              ))}
            </ul>
          </div>
        </section>

        <section className="panel" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div className="panel-header" style={{ marginBottom: 0 }}>
            <div>
              <h3 className="panel-title">
                <Network size={16} /> 局域网直连与 SSH 运维
              </h3>
              <p className="panel-subtitle">默认 0.0.0.0 局域网免密可访问 · 支持 SSH 命令行协同</p>
            </div>
            <span className={`badge ${network.ssh_active ? 'badge-ok' : 'badge-warn'}`}>
              SSH {network.ssh_active ? 'ONLINE' : 'OFF'}
            </span>
          </div>

          <div className="field">
            <label>局域网 SSH 登录命令</label>
            <div className="cmd-bar">
              <span>{network.ssh_command}</span>
              <button className="btn btn-sm" onClick={() => copyText('ssh', network.ssh_command)}>
                {copiedKey === 'ssh' ? <Check size={13} /> : <Copy size={13} />}
              </button>
            </div>
          </div>

          <div className="field">
            <label>局域网 Web 管理地址（本机与局域网设备直接打开）</label>
            <div className="cmd-bar">
              <span>{network.web_url}</span>
              <button className="btn btn-sm" onClick={() => copyText('web', network.web_url)}>
                {copiedKey === 'web' ? <Check size={13} /> : <Copy size={13} />}
              </button>
            </div>
          </div>

          <div className="field">
            <label>mDNS 主机名 · 高速互联 · Tailscale 远程穿透</label>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
              <span className="badge badge-neutral">{network.mdns_host}</span>
              <span className={`badge ${network.connectx7_detected ? 'badge-info' : 'badge-neutral'}`}>
                ConnectX-7: {network.connectx7_detected ? (network.connectx7_link_up ? '双机链路已通' : '网卡就绪(单机)') : '未检测'}
              </span>
              <span className={`badge ${network.tailscale_active ? 'badge-ok' : 'badge-neutral'}`}>
                Tailscale: {network.tailscale_active ? network.tailscale_ip : '未配置'}
              </span>
            </div>
          </div>

          {network.tailscale_active ? (
            <div className="field">
              <label>Tailscale 外网穿透访问（无需公网 IP / 路由器映射）</label>
              <div className="cmd-bar" style={{ fontSize: 11.5 }}>
                <span>{network.tailscale_web_url}</span>
                <button className="btn btn-sm" onClick={() => copyText('ts', network.tailscale_web_url)}>
                  {copiedKey === 'ts' ? <Check size={13} /> : <Copy size={13} />}
                </button>
              </div>
            </div>
          ) : (
            <div className="field">
              <label>外网远程穿透提示（可选安装 Tailscale）</label>
              <div className="cmd-bar" style={{ fontSize: 11.5 }}>
                <span>curl -fsSL https://tailscale.com/install.sh | sh &amp;&amp; sudo tailscale up</span>
                <button className="btn btn-sm" onClick={() => copyText('ts-inst', 'curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up')}>
                  {copiedKey === 'ts-inst' ? <Check size={13} /> : <Copy size={13} />}
                </button>
              </div>
            </div>
          )}

          <div className="field">
            <label>固定 OpenAI 兼容网关（Cursor / Continue 永久配置，换模型免改地址）</label>
            <div className="cmd-bar" style={{ fontSize: 11.5 }}>
              <span>{network.web_url}/api/engine/v1</span>
              <button className="btn btn-sm" onClick={() => copyText('gw', `${network.web_url}/api/engine/v1`)}>
                {copiedKey === 'gw' ? <Check size={13} /> : <Copy size={13} />}
              </button>
            </div>
          </div>

          <div style={{ display: 'flex', gap: 10, marginTop: 'auto' }}>
            <button className="btn btn-primary" style={{ flex: 1 }} onClick={() => onNavigate('deploy')}>
              前往快速部署 (A/C/D)
            </button>
            <a
              className="btn"
              href={network.dgx_dashboard_url}
              target="_blank"
              rel="noreferrer"
              title="打开 NVIDIA 官方 DGX Dashboard"
            >
              DGX Dashboard <ExternalLink size={13} />
            </a>
          </div>
        </section>
      </div>

      {/* 5-Minute Live Telemetry Trends & Per-Process UMA Breakdown */}
      <TelemetryPanel telemetry={telemetry} />

      {/* Storage Volumes & System Summary */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">
              <HardDrive size={16} /> 存储卷与外接备份盘探测
            </h3>
            <p className="panel-subtitle">自动区分本机 NVMe 模型盘与外接 USB 移动硬盘（用于 L2 权重冷备）</p>
          </div>
          <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            {runtime.os_name} · Kernel {runtime.kernel}
          </span>
        </div>

        <table className="data-table">
          <thead>
            <tr>
              <th>挂载路径</th>
              <th>设备</th>
              <th>已用 / 总容量</th>
              <th>剩余可用</th>
              <th>推荐用途</th>
            </tr>
          </thead>
          <tbody>
            {storage.map((vol) => (
              <tr key={vol.mount_point}>
                <td className="mono">{vol.mount_point}</td>
                <td className="mono" style={{ color: 'var(--text-secondary)' }}>{vol.device}</td>
                <td className="mono">
                  {vol.used_gib.toFixed(1)} / {vol.total_gib.toFixed(1)} GiB
                </td>
                <td className="mono" style={{ color: 'var(--status-ok)', fontWeight: 600 }}>
                  {vol.free_gib.toFixed(1)} GiB
                </td>
                <td>
                  {vol.is_removable ? (
                    <span className="badge badge-info">外接存储 · 适合 L2 备份</span>
                  ) : vol.recommended_for_models ? (
                    <span className="badge badge-ok">默认模型盘</span>
                  ) : (
                    <span className="badge badge-neutral">本地卷</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {/* Active Services Snapshot */}
      <section className="panel">
        <div className="panel-header">
          <h3 className="panel-title">
            <Terminal size={16} /> 已部署工作栈概览
          </h3>
          <button className="btn btn-sm" onClick={() => onNavigate('services')}>
            管理服务与实时日志
          </button>
        </div>

        <div className="grid-3">
          {services.map((svc) => (
            <div
              key={svc.id}
              style={{
                background: 'var(--bg-terminal)',
                border: '1px solid var(--border-subtle)',
                borderRadius: 'var(--radius-sm)',
                padding: '14px',
                display: 'flex',
                flexDirection: 'column',
                gap: 8,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <span style={{ fontWeight: 600 }}>
                  [{svc.code}] {svc.name}
                </span>
                <span
                  className={`badge ${
                    svc.status === 'running'
                      ? 'badge-ok'
                      : svc.status === 'stopped'
                        ? 'badge-warn'
                        : 'badge-neutral'
                  }`}
                >
                  {svc.status === 'running' && <CheckCircle2 size={11} />}
                  {svc.status}
                </span>
              </div>
              <div className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                UMA 分配: {svc.allocated_memory_gib.toFixed(1)} GiB
                {svc.load_time_s != null && svc.memory_delta_gib != null && (
                  <span style={{ color: 'var(--accent-green-bright)', marginLeft: 8 }}>
                    · loaded in {svc.load_time_s}s (+{svc.memory_delta_gib}G)
                  </span>
                )}
              </div>
              {Object.keys(svc.urls || {}).length > 0 && svc.status === 'running' && (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 4 }}>
                  {Object.entries(svc.urls).map(([label, url]) => (
                    <a key={label} href={url} target="_blank" rel="noreferrer" className="btn btn-sm">
                      {label} <ExternalLink size={12} />
                    </a>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
