import React, { useEffect, useRef, useState } from 'react';
import {
  Play,
  Square,
  RotateCw,
  Trash2,
  FileCode2,
  Terminal,
  ExternalLink,
  ShieldAlert,
} from 'lucide-react';
import { api, createLogsWebSocket } from '../api';

export default function ServicesView({ services, onRefresh, notify }) {
  const [activeLogId, setActiveLogId] = useState('vllm');
  const [logLines, setLogLines] = useState([]);
  const [composeYaml, setComposeYaml] = useState('');
  const [viewMode, setViewMode] = useState('logs'); // 'logs' | 'compose'
  const [busyId, setBusyId] = useState(null);
  const [startConflict, setStartConflict] = useState(null);
  const terminalRef = useRef(null);

  useEffect(() => {
    let ws = null;
    let cancelled = false;

    async function init() {
      setLogLines([]);
      try {
        const res = await api.serviceLogs(activeLogId, 150);
        if (!cancelled) setLogLines(res.lines || []);
      } catch {
        // ignore
      }
      try {
        const comp = await api.serviceCompose(activeLogId);
        if (!cancelled) setComposeYaml(comp.yaml || '# 该服务尚未部署，暂未生成 docker-compose.yml');
      } catch {
        // ignore
      }

      ws = createLogsWebSocket(activeLogId, (newLines) => {
        setLogLines((prev) => {
          const merged = [...prev];
          for (const line of newLines) {
            if (!merged.includes(line)) merged.push(line);
          }
          return merged.slice(-250);
        });
      });
    }

    init();
    return () => {
      cancelled = true;
      if (ws) ws.close();
    };
  }, [activeLogId, services]);

  useEffect(() => {
    if (terminalRef.current) {
      terminalRef.current.scrollTop = terminalRef.current.scrollHeight;
    }
  }, [logLines]);

  async function runAction(id, action, extraBody = {}) {
    setBusyId(`${id}-${action}`);
    setStartConflict(null);
    try {
      if (action === 'start') {
        await api.startService(id, extraBody);
        notify(`已启动服务 ${id}`, 'ok');
      } else if (action === 'stop') {
        await api.stopService(id);
        notify(`已停止服务 ${id} 并释放统一内存`, 'info');
      } else if (action === 'restart') {
        await api.restartService(id);
        notify(`已重启服务 ${id}`, 'ok');
      } else if (action === 'uninstall') {
        await api.uninstallService(id);
        notify(`已卸载服务容器 ${id}（持久化模型与用户数据已保留）`, 'info');
      }
      await onRefresh();
    } catch (err) {
      if (err.status === 409 && err.data?.detail?.conflict) {
        setStartConflict({ serviceId: id, conflict: err.data.detail.conflict });
      } else {
        notify(`操作失败: ${err.message}`, 'error');
      }
    } finally {
      setBusyId(null);
    }
  }

  return (
    <>
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">已部署服务与生命周期管理</h3>
            <p className="panel-subtitle">统一管理 A / C / D 容器栈启停、局域网入口与 UMA 内存释放</p>
          </div>
        </div>

        <table className="data-table">
          <thead>
            <tr>
              <th>服务栈</th>
              <th>状态</th>
              <th>UMA 内存</th>
              <th>局域网访问入口</th>
              <th style={{ textAlign: 'right' }}>操作</th>
            </tr>
          </thead>
          <tbody>
            {services.map((svc) => {
              const isRunning = svc.status === 'running';
              const isDeployed = svc.status !== 'not_deployed';
              return (
                <tr key={svc.id}>
                  <td>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
                      <span className="preset-code">{svc.code}</span>
                      <div>
                        <div style={{ fontWeight: 600 }}>{svc.name}</div>
                        <div className="mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                          {svc.id}
                          {svc.deployed_at ? ` · 部署于 ${svc.deployed_at.replace('T', ' ').slice(0, 19)}` : ''}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td>
                    <span
                      className={`badge ${
                        isRunning ? 'badge-ok' : svc.status === 'stopped' ? 'badge-warn' : 'badge-neutral'
                      }`}
                    >
                      {svc.status}
                    </span>
                  </td>
                  <td className="mono">
                    <div>{svc.allocated_memory_gib.toFixed(1)} GiB</div>
                    {svc.load_time_s != null && svc.memory_delta_gib != null && (
                      <div style={{ fontSize: 11, color: 'var(--accent-green-bright)' }}>
                        loaded in {svc.load_time_s}s · +{svc.memory_delta_gib}G
                      </div>
                    )}
                  </td>
                  <td>
                    {isRunning && Object.keys(svc.urls || {}).length > 0 ? (
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                        {Object.entries(svc.urls).map(([label, url]) => (
                          <a key={label} href={url} target="_blank" rel="noreferrer" className="btn btn-sm">
                            {label} <ExternalLink size={12} />
                          </a>
                        ))}
                      </div>
                    ) : (
                      <span style={{ color: 'var(--text-muted)', fontSize: 12 }}>未运行</span>
                    )}
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    <div style={{ display: 'inline-flex', gap: 6, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                      {isDeployed && !isRunning && (
                        <button
                          className="btn btn-sm btn-primary"
                          disabled={busyId !== null}
                          onClick={() => runAction(svc.id, 'start')}
                        >
                          <Play size={13} /> 启动
                        </button>
                      )}
                      {isRunning && (
                        <>
                          <button
                            className="btn btn-sm"
                            disabled={busyId !== null}
                            onClick={() => runAction(svc.id, 'restart')}
                          >
                            <RotateCw size={13} /> 重启
                          </button>
                          <button
                            className="btn btn-sm btn-warn"
                            disabled={busyId !== null}
                            onClick={() => runAction(svc.id, 'stop')}
                          >
                            <Square size={13} /> 停止
                          </button>
                        </>
                      )}
                      {isDeployed && (
                        <button
                          className="btn btn-sm btn-danger"
                          disabled={busyId !== null}
                          onClick={() => runAction(svc.id, 'uninstall')}
                        >
                          <Trash2 size={13} /> 卸载
                        </button>
                      )}
                      <button
                        className={`btn btn-sm ${activeLogId === svc.id ? 'btn-primary' : ''}`}
                        onClick={() => setActiveLogId(svc.id)}
                      >
                        <Terminal size={13} /> 日志
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>

      {/* Live WebSocket Logs & Compose YAML Viewer */}
      <section className="panel">
        <div className="panel-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <h3 className="panel-title">
              {viewMode === 'logs' ? <Terminal size={16} /> : <FileCode2 size={16} />}
              {activeLogId.toUpperCase()} {viewMode === 'logs' ? '实时日志流 (WebSocket)' : '渲染后的 docker-compose.yml'}
            </h3>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            {(['vllm', 'pytorch', 'comfyui']).map((id) => (
              <button
                key={id}
                className={`btn btn-sm ${activeLogId === id ? 'btn-primary' : ''}`}
                onClick={() => setActiveLogId(id)}
              >
                {id}
              </button>
            ))}
            <button
              className="btn btn-sm"
              onClick={() => setViewMode((m) => (m === 'logs' ? 'compose' : 'logs'))}
            >
              {viewMode === 'logs' ? '查看 Compose YAML' : '切换实时日志'}
            </button>
          </div>
        </div>

        {viewMode === 'logs' ? (
          <div ref={terminalRef} className="terminal-box">
            {logLines.length > 0 ? logLines.join('\n') : '暂无该服务日志，部署或启动服务后将在此实时滚动输出。'}
          </div>
        ) : (
          <div className="terminal-box">{composeYaml}</div>
        )}
      </section>

      {startConflict && (
        <div className="modal-backdrop" role="dialog" aria-modal="true">
          <div className="modal-card">
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <ShieldAlert size={22} color="var(--status-warn)" />
              <h3 style={{ margin: 0, fontSize: 16 }}>启动服务触发 UMA 内存互斥保护</h3>
            </div>
            <p style={{ margin: 0, fontSize: 13.5, color: 'var(--text-secondary)' }}>
              {startConflict.conflict.message}
            </p>
            <div className="modal-actions">
              <button className="btn" onClick={() => setStartConflict(null)}>
                取消
              </button>
              <button
                className="btn btn-warn"
                onClick={() => runAction(startConflict.serviceId, 'start', { force_concurrent: true })}
              >
                强制并行启动
              </button>
              <button
                className="btn btn-primary"
                onClick={() => runAction(startConflict.serviceId, 'start', { stop_conflicting: true })}
              >
                停止旧服务并启动（推荐）
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
