import React, { useEffect, useState } from 'react';
import {
  Stethoscope,
  Gauge,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  RefreshCw,
  Bug,
} from 'lucide-react';
import { api } from '../api';

export default function DoctorView({ hardware, services, onRefresh, notify }) {
  const [report, setReport] = useState(null);
  const [loadingDoctor, setLoadingDoctor] = useState(false);

  const [promptTokens, setPromptTokens] = useState(512);
  const [outputTokens, setOutputTokens] = useState(128);
  const [benchResult, setBenchResult] = useState(null);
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
      notify('vLLM 轻量压测完成', 'ok');
    } catch (err) {
      notify(err.message, 'error');
    } finally {
      setRunningBench(false);
    }
  }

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

      {/* Lightweight vLLM Benchmark */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">
              <Gauge size={16} /> vLLM 轻量性能压测（TTFT &amp; Tokens/s）
            </h3>
            <p className="panel-subtitle">实测当前部署模型在 DGX Spark 上的首字延迟与真实生成吞吐</p>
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
          {vllmSvc?.status !== 'running' && (
            <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              需先在部署中心启动 [A] vLLM 推理栈
            </span>
          )}
        </div>

        {benchResult && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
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
