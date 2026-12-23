import React from 'react';
import { Activity, Layers } from 'lucide-react';

function SparklineCard({ title, unit, color, values, maxVal, latest, subtext }) {
  const width = 320;
  const height = 84;
  const padX = 6;
  const padY = 8;

  const safeVals = values.length > 1 ? values : [0, 0];
  const upper = Math.max(maxVal || 1, ...safeVals, 1);
  const stepX = (width - padX * 2) / Math.max(1, safeVals.length - 1);

  const coords = safeVals.map((v, i) => {
    const x = padX + i * stepX;
    const y = height - padY - (Math.min(upper, Math.max(0, v)) / upper) * (height - padY * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  const linePath = `M ${coords.join(' L ')}`;
  const areaPath = `${linePath} L ${(padX + (safeVals.length - 1) * stepX).toFixed(1)},${height - padY} L ${padX},${height - padY} Z`;

  return (
    <div
      style={{
        background: 'var(--bg-terminal)',
        border: '1px solid var(--border-subtle)',
        borderRadius: 'var(--radius-sm)',
        padding: '12px 14px',
        display: 'flex',
        flexDirection: 'column',
        gap: 6,
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
        <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{title}</span>
        <span className="mono" style={{ fontSize: 16, fontWeight: 600, color }}>
          {latest}
          <span style={{ fontSize: 11, fontWeight: 400, color: 'var(--text-muted)', marginLeft: 3 }}>{unit}</span>
        </span>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        style={{ width: '100%', height: 78, display: 'block' }}
        role="img"
        aria-label={`${title} 趋势图`}
      >
        <line x1={padX} y1={padY} x2={width - padX} y2={padY} stroke="rgba(255,255,255,0.06)" strokeDasharray="3 3" />
        <line x1={padX} y1={height / 2} x2={width - padX} y2={height / 2} stroke="rgba(255,255,255,0.06)" strokeDasharray="3 3" />
        <path d={areaPath} fill={color} fillOpacity="0.12" />
        <path d={linePath} fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      </svg>

      <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
        {subtext}
      </div>
    </div>
  );
}

export default function TelemetryPanel({ telemetry }) {
  if (!telemetry || !telemetry.points || telemetry.points.length === 0) {
    return null;
  }

  const pts = telemetry.points;
  const last = pts[pts.length - 1];

  return (
    <div className="grid-2-asym">
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">
              <Activity size={16} /> 近 5 分钟实时遥测趋势
            </h3>
            <p className="panel-subtitle">追踪 UMA 内存爬升、GB10 功耗尖峰与核心温度变化（每 15 秒自动采样）</p>
          </div>
          <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
            最新采样 {last.time}
          </span>
        </div>

        <div className="grid-3">
          <SparklineCard
            title="UMA 活跃内存"
            unit="GiB"
            color="#76b900"
            values={pts.map((p) => p.uma_used_gib)}
            maxVal={telemetry.total_memory_gib || 122}
            latest={last.uma_used_gib.toFixed(1)}
            subtext={`红线 ${telemetry.safe_ai_budget_gib.toFixed(0)} GiB / 总计 ${telemetry.total_memory_gib.toFixed(0)} GiB`}
          />
          <SparklineCard
            title="GB10 实时功耗"
            unit="W"
            color="#38bdf8"
            values={pts.map((p) => p.power_w)}
            maxVal={170}
            latest={last.power_w.toFixed(1)}
            subtext={`SM 频率 ${last.sm_clock_mhz} MHz`}
          />
          <SparklineCard
            title="GPU 核心温度"
            unit="°C"
            color="#eab308"
            values={pts.map((p) => p.temp_c)}
            maxVal={95}
            latest={last.temp_c.toFixed(0)}
            subtext="安全温控阈值 < 85°C"
          />
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">
              <Layers size={16} /> 进程级 UMA 内存分布
            </h3>
            <p className="panel-subtitle">看清当前 128GB 统一内存正在被哪些容器与进程占用</p>
          </div>
        </div>

        <table className="data-table">
          <thead>
            <tr>
              <th>进程 / 容器</th>
              <th>类型</th>
              <th style={{ textAlign: 'right' }}>占用</th>
            </tr>
          </thead>
          <tbody>
            {(telemetry.top_processes || []).map((proc) => (
              <tr key={`${proc.pid}-${proc.name}`}>
                <td>
                  <div className="mono" style={{ fontSize: 12, color: 'var(--text-primary)' }}>
                    {proc.name}
                  </div>
                  <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    PID {proc.pid}
                  </div>
                </td>
                <td>
                  <span className={`badge ${proc.kind === 'AI Container' ? 'badge-ok' : 'badge-neutral'}`}>
                    {proc.kind === 'AI Container' ? 'AI' : 'SYS'}
                  </span>
                </td>
                <td className="mono" style={{ textAlign: 'right', fontWeight: 600 }}>
                  {proc.memory_gib.toFixed(2)} GiB
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
