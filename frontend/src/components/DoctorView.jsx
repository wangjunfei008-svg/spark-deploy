import React, { useEffect, useState } from 'react';
import {
  Stethoscope,
  Gauge,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  RefreshCw,
  Bug,
  Copy,
  Trash2,
} from 'lucide-react';
import { api } from '../api';

export default function DoctorView({ hardware, services, onRefresh, notify }) {
  const [report, setReport] = useState(null);
  const [loadingDoctor, setLoadingDoctor] = useState(false);

  const [promptTokens, setPromptTokens] = useState(512);
  const [outputTokens, setOutputTokens] = useState(128);
  const [benchResult, setBenchResult] = useState(null);
  const [benchHistory, setBenchHistory] = useState([]);
  const [compareIds, setCompareIds] = useState([]);
  const [runningBench, setRunningBench] = useState(false);

  const [mockFaults, setMockFaults] = useState(null);

  const vllmSvc = services.find((s) => s.id === 'vllm');

  async function runDoctor() {
    setLoadingDoctor(true);
    try {
      const data = await api.doctor();
      setReport(data);
    } catch (err) {
      notify(`自检失败: ${err.message}`, 'error');
    } finally {
      setLoadingDoctor(false);
    }
  }

  async function loadHistory() {
    try {
      const list = await api.benchmarkHistory();
      setBenchHistory(list);
    } catch {
      // ignore
    }
  }

  async function loadFaults() {
    try {
      const res = await api.getMockFaults();
      setMockFaults(res);
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    runDoctor();
    loadHistory();
    loadFaults();
  }, []);

  async function toggleFault(key) {
    if (!mockFaults) return;
    const nextVal = !mockFaults.faults[key];
    try {
      await api.setMockFaults({ [key]: nextVal });
      await loadFaults();
      await onRefresh();
      await runDoctor();
      notify(`Mock 故障演练: ${key} -> ${nextVal ? '已注入' : '已清除'}`, 'info');
    } catch (err) {
      notify(err.message, 'error');
    }
  }

  async function handleBenchmark() {
    setRunningBench(true);
    try {
      const res = await api.benchmark({
        service_id: 'vllm',
        prompt_tokens: Number(promptTokens),
        output_tokens: Number(outputTokens),
      });
      setBenchResult(res);
      await loadHistory();
      notify('vLLM 轻量压测完成并已保存至历史记录', 'ok');
    } catch (err) {
      notify(err.message, 'error');
    } finally {
      setRunningBench(false);
    }
  }

  async function copyMarkdown(md) {
    try {
      await navigator.clipboard.writeText(md);
      notify('已复制 Markdown 性能战报到剪贴板', 'ok');
    } catch {
      notify('浏览器未授予剪贴板权限', 'info');
    }
  }

  async function handleDeleteBench(id) {
    try {
      await api.deleteBenchmark(id);
      setCompareIds((prev) => prev.filter((x) => x !== id));
      await loadHistory();
    } catch (err) {
      notify(err.message, 'error');
    }
  }

  function toggleCompare(id) {
    setCompareIds((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id);
      if (prev.length >= 2) return [prev[1], id];
      return [...prev, id];
    });
  }

  const comparedRuns = compareIds
    .map((id) => benchHistory.find((b) => b.id === id))
    .filter(Boolean);

  return (
    <>
      {/* Spark Doctor Diagnostics */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">
              <Stethoscope size={16} /> Spark Doctor 深度自检
            </h3>
            <p className="panel-subtitle">
              专治 DGX Spark 社区高频“静默故障”：GPU 锁频（513–721 MHz）、Page Cache 泄漏、Swap 死机风险与 NVFP4 内核回退
            </p>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            {report && (
              <span
                className={`badge ${
                  report.overall_status === 'healthy'
                    ? 'badge-ok'
                    : report.overall_status === 'degraded'
                      ? 'badge-warn'
                      : 'badge-danger'
                }`}
              >
                总体: {report.overall_status}
              </span>
            )}
            <button id="btn-run-doctor" className="btn btn-primary btn-sm" onClick={runDoctor} disabled={loadingDoctor}>
              <RefreshCw size={13} />
              {loadingDoctor ? '诊断中...' : '重新运行自检'}
            </button>
          </div>
        </div>

        {report && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {report.checks.map((item) => (
              <div
                key={item.id}
                style={{
                  background: 'var(--bg-terminal)',
                  border: '1px solid var(--border-subtle)',
                  borderRadius: 'var(--radius-sm)',
                  padding: '13px 15px',
                  display: 'flex',
                  alignItems: 'flex-start',
                  gap: 12,
                }}
              >
                <div style={{ marginTop: 2, flexShrink: 0 }}>
                  {item.status === 'pass' && <CheckCircle2 size={18} color="var(--status-ok)" />}
                  {item.status === 'warn' && <AlertTriangle size={18} color="var(--status-warn)" />}
                  {item.status === 'fail' && <XCircle size={18} color="var(--status-danger)" />}
                </div>
                <div style={{ flex: 1 }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
                    <strong style={{ fontSize: 13.5 }}>{item.title}</strong>
                    <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                      {item.summary}
                    </span>
                  </div>
                  <p style={{ margin: '5px 0 0', fontSize: 12.5, color: 'var(--text-secondary)' }}>
                    {item.detail}
                  </p>
                  {item.remediation && (
                    <div
                      style={{
                        marginTop: 8,
                        padding: '7px 10px',
                        borderRadius: 4,
                        background: 'rgba(56, 189, 248, 0.08)',
                        color: '#bae6fd',
                        fontSize: 12,
                      }}
                    >
                      修复建议：{item.remediation}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Lightweight vLLM Benchmark & History */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">
              <Gauge size={16} /> vLLM 轻量性能压测与历史对比（TTFT &amp; Tokens/s）
            </h3>
            <p className="panel-subtitle">自动持久化历史记录，支持勾选两条压测并排对比，或一键复制 Markdown 社区战报</p>
          </div>
          <span className={`badge ${vllmSvc?.status === 'running' ? 'badge-ok' : 'badge-neutral'}`}>
            vLLM: {vllmSvc?.status || 'not_deployed'}
          </span>
        </div>

        <div style={{ display: 'flex', alignItems: 'flex-end', gap: 14, flexWrap: 'wrap', marginBottom: 16 }}>
          <div className="field" style={{ width: 170 }}>
            <label>Prompt Tokens</label>
            <input
              type="number"
              min="32"
              max="16384"
              value={promptTokens}
              onChange={(e) => setPromptTokens(e.target.value)}
            />
          </div>
          <div className="field" style={{ width: 170 }}>
            <label>Output Tokens</label>
            <input
              type="number"
              min="16"
              max="2048"
              value={outputTokens}
              onChange={(e) => setOutputTokens(e.target.value)}
            />
          </div>
          <button
            id="btn-run-benchmark"
            className="btn btn-primary"
            disabled={runningBench || vllmSvc?.status !== 'running'}
            onClick={handleBenchmark}
          >
            <Gauge size={15} />
            {runningBench ? '正在压测...' : '开始轻量压测'}
          </button>
          {benchResult?.markdown_report && (
            <button className="btn" onClick={() => copyMarkdown(benchResult.markdown_report)}>
              <Copy size={14} /> 复制 Markdown 战报
            </button>
          )}
          {vllmSvc?.status !== 'running' && (
            <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              需先在部署中心启动 [A] vLLM 推理栈
            </span>
          )}
        </div>

        {benchResult && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginBottom: 18 }}>
            <div className="grid-4">
              <div className="metric-card" style={{ background: 'var(--bg-terminal)' }}>
                <div className="metric-label">首字延迟 (TTFT)</div>
                <div className="metric-value">{benchResult.ttft_ms.toFixed(1)} ms</div>
              </div>
              <div className="metric-card" style={{ background: 'var(--bg-terminal)' }}>
                <div className="metric-label">生成吞吐 (Decode)</div>
                <div className="metric-value" style={{ color: 'var(--accent-green-bright)' }}>
                  {benchResult.decode_tps.toFixed(1)} tok/s
                </div>
              </div>
              <div className="metric-card" style={{ background: 'var(--bg-terminal)' }}>
                <div className="metric-label">提示吞吐 (Prefill)</div>
                <div className="metric-value">{benchResult.prefill_tps.toFixed(0)} tok/s</div>
              </div>
              <div className="metric-card" style={{ background: 'var(--bg-terminal)' }}>
                <div className="metric-label">总耗时 / 内存</div>
                <div className="metric-value" style={{ fontSize: 18 }}>
                  {benchResult.total_time_s}s · {benchResult.peak_memory_gib}G
                </div>
              </div>
            </div>
            <div className="notice notice-info">
              <span>
                <strong>{benchResult.model}</strong>（{benchResult.mode}）：{benchResult.note}
              </span>
            </div>
          </div>
        )}

        {/* Side-by-side comparison box */}
        {comparedRuns.length === 2 && (
          <div
            style={{
              background: 'var(--bg-terminal)',
              border: '1px solid var(--border-strong)',
              borderRadius: 'var(--radius-sm)',
              padding: '14px 16px',
              marginBottom: 16,
            }}
          >
            <div style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--accent-green-bright)', marginBottom: 10 }}>
              双压测对比（A vs B）
            </div>
            <div className="grid-3 mono" style={{ fontSize: 12.5 }}>
              <div>
                <div style={{ color: 'var(--text-muted)' }}>Decode 速度</div>
                <div>
                  {comparedRuns[0].decode_tps} vs {comparedRuns[1].decode_tps} tok/s (
                  {(comparedRuns[0].decode_tps - comparedRuns[1].decode_tps) >= 0 ? '+' : ''}
                  {(comparedRuns[0].decode_tps - comparedRuns[1].decode_tps).toFixed(1)})
                </div>
              </div>
              <div>
                <div style={{ color: 'var(--text-muted)' }}>Prefill 速度</div>
                <div>
                  {comparedRuns[0].prefill_tps.toFixed(0)} vs {comparedRuns[1].prefill_tps.toFixed(0)} tok/s
                </div>
              </div>
              <div>
                <div style={{ color: 'var(--text-muted)' }}>首字延迟 (TTFT)</div>
                <div>
                  {comparedRuns[0].ttft_ms} ms vs {comparedRuns[1].ttft_ms} ms
                </div>
              </div>
            </div>
          </div>
        )}

        {/* History Table */}
        {benchHistory.length > 0 && (
          <table className="data-table">
            <thead>
              <tr>
                <th style={{ width: 42 }}>对比</th>
                <th>模型 &amp; 时间</th>
                <th>Decode</th>
                <th>Prefill</th>
                <th>TTFT</th>
                <th style={{ textAlign: 'right' }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {benchHistory.slice(0, 10).map((b) => (
                <tr key={b.id}>
                  <td>
                    <input
                      type="checkbox"
                      checked={compareIds.includes(b.id)}
                      onChange={() => toggleCompare(b.id)}
                      aria-label={`选择对比 ${b.model}`}
                    />
                  </td>
                  <td>
                    <div className="mono" style={{ fontWeight: 600, fontSize: 12 }}>{b.model}</div>
                    <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                      {b.timestamp.replace('T', ' ').slice(0, 19)} · {b.prompt_tokens}→{b.output_tokens} tok
                    </div>
                  </td>
                  <td className="mono" style={{ color: 'var(--accent-green-bright)', fontWeight: 600 }}>
                    {b.decode_tps.toFixed(1)} tok/s
                  </td>
                  <td className="mono">{b.prefill_tps.toFixed(0)} tok/s</td>
                  <td className="mono">{b.ttft_ms.toFixed(1)} ms</td>
                  <td style={{ textAlign: 'right' }}>
                    <div style={{ display: 'inline-flex', gap: 6 }}>
                      <button
                        className="btn btn-sm"
                        title="复制 Markdown 战报"
                        onClick={() => copyMarkdown(b.markdown_report)}
                      >
                        <Copy size={12} /> 战报
                      </button>
                      <button className="btn btn-sm btn-danger" onClick={() => handleDeleteBench(b.id)}>
                        <Trash2 size={12} />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {/* Mock Fault Injection Panel (visible in Mock mode for live demos & testing) */}
      {hardware?.provider_mode === 'mock' && mockFaults && (
        <section className="panel">
          <div className="panel-header">
            <div>
              <h3 className="panel-title">
                <Bug size={16} /> DGX Spark Mock 故障演练控制台
              </h3>
              <p className="panel-subtitle">
                当前运行在仿真模式，可一键模拟社区真实硬件故障，验证 Doctor 诊断与压测告警逻辑
              </p>
            </div>
            <span className="badge badge-warn">MOCK LAB</span>
          </div>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
            {[
              { key: 'stuck_clock', label: '注入 GPU 锁频故障 (615 MHz)' },
              { key: 'high_page_cache', label: '注入 Page Cache 暴涨 (34.8 GiB)' },
              { key: 'swap_active', label: '注入 Swap 活跃写入风险' },
              { key: 'nvfp4_fallback', label: '注入 NVFP4/Attention 静默回退' },
            ].map((item) => {
              const active = Boolean(mockFaults.faults[item.key]);
              return (
                <button
                  key={item.key}
                  className={`btn btn-sm ${active ? 'btn-danger' : ''}`}
                  onClick={() => toggleFault(item.key)}
                >
                  {active ? '✓ 已注入: ' : '+ '}
                  {item.label}
                </button>
              );
            })}
          </div>
        </section>
      )}
    </>
  );
}
