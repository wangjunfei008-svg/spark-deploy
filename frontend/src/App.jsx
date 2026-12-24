import React, { useCallback, useEffect, useState } from 'react';
import {
  LayoutDashboard,
  Rocket,
  Server,
  Stethoscope,
  Archive,
  Settings,
  RefreshCw,
  ExternalLink,
  CheckCircle2,
  AlertCircle,
  Info,
  Sparkles,
  Boxes,
} from 'lucide-react';
import { api } from './api';
import OverviewView from './components/OverviewView';
import DeployView from './components/DeployView';
import ModelsRecipesView from './components/ModelsRecipesView';
import ServicesView from './components/ServicesView';
import DoctorView from './components/DoctorView';
import BackupView from './components/BackupView';
import SettingsView from './components/SettingsView';
import FirstRunWizard from './components/FirstRunWizard';

const NAV_ITEMS = [
  { id: 'overview', label: '硬件与概览', subtitle: 'GB10 遥测、128GB UMA 内存与局域网 SSH', icon: LayoutDashboard },
  { id: 'deploy', label: '快速部署', subtitle: 'A(vLLM) / C(PyTorch) / D(ComfyUI) 默认高性能配方', icon: Rocket },
  { id: 'models', label: '模型与配方', subtitle: '本地磁盘缓存管理与上游社区配方自动同步', icon: Boxes },
  { id: 'services', label: '服务与日志', subtitle: '容器生命周期管理、Compose 预览与实时日志流', icon: Server },
  { id: 'doctor', label: '自检与压测', subtitle: 'Spark Doctor 静默故障排查与 vLLM 吞吐实测', icon: Stethoscope },
  { id: 'backup', label: '备份与恢复', subtitle: 'L1/L2 分层快照、USB/SSH 同步与回滚恢复', icon: Archive },
  { id: 'settings', label: '系统设置', subtitle: 'REAL/MOCK 模式、UMA 保护阈值与挂载白名单', icon: Settings },
];

export default function App() {
  const [activeTab, setActiveTab] = useState('overview');
  const [hardware, setHardware] = useState(null);
  const [telemetry, setTelemetry] = useState(null);
  const [presets, setPresets] = useState([]);
  const [services, setServices] = useState([]);
  const [refreshing, setRefreshing] = useState(false);
  const [toasts, setToasts] = useState([]);
  const [showWizard, setShowWizard] = useState(() => !localStorage.getItem('spark_wizard_done'));

  const notify = useCallback((message, type = 'info') => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4000);
  }, []);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    try {
      const [hw, tel, ps, svcs] = await Promise.all([
        api.hardware(),
        api.telemetryHistory(),
        api.presets(),
        api.services(),
      ]);
      setHardware(hw);
      setTelemetry(tel);
      setPresets(ps);
      setServices(svcs);
    } catch (err) {
      notify(`连接后端失败: ${err.message}`, 'error');
    } finally {
      setRefreshing(false);
    }
  }, [notify]);

  function closeWizard() {
    localStorage.setItem('spark_wizard_done', '1');
    setShowWizard(false);
  }

  useEffect(() => {
    refreshAll();
    const timer = setInterval(refreshAll, 15000);
    return () => clearInterval(timer);
  }, [refreshAll]);

  const currentNav = NAV_ITEMS.find((n) => n.id === activeTab) || NAV_ITEMS[0];
  const runningCount = services.filter((s) => s.status === 'running').length;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">SP</div>
          <div className="brand-text">
            <h2>SparkDeploy</h2>
            <span>DGX Spark · GB10 Control</span>
          </div>
        </div>

        <nav className="nav-list" aria-label="主导航">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                id={`nav-${item.id}`}
                className={`nav-item ${activeTab === item.id ? 'active' : ''}`}
                onClick={() => setActiveTab(item.id)}
              >
                <Icon size={16} />
                <span>{item.label}</span>
                {item.id === 'services' && runningCount > 0 && (
                  <span className="nav-badge">{runningCount}</span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          <div className="mode-indicator">
            <span style={{ color: 'var(--text-secondary)' }}>驱动模式</span>
            <span
              className={`badge ${
                hardware?.provider_mode === 'real' ? 'badge-ok' : 'badge-warn'
              }`}
            >
              {hardware?.provider_mode === 'real' ? 'REAL SPARK' : 'MOCK SIM'}
            </span>
          </div>

          {hardware?.network?.dgx_dashboard_url && (
            <a
              className="external-link-btn"
              href={hardware.network.dgx_dashboard_url}
              target="_blank"
              rel="noreferrer"
            >
              <span>NVIDIA DGX Dashboard</span>
              <ExternalLink size={13} />
            </a>
          )}
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-title">
            <h1>{currentNav.label}</h1>
            <span className="topbar-subtitle">{currentNav.subtitle}</span>
          </div>

          <div className="topbar-actions">
            {hardware && (
              <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                {hardware.network.lan_ip} · UMA {hardware.memory.used_active_gib.toFixed(1)}/{hardware.memory.total_gib.toFixed(0)}G
              </span>
            )}
            <button id="btn-open-wizard" className="btn btn-sm" onClick={() => setShowWizard(true)}>
              <Sparkles size={13} /> 引导向导
            </button>
            <button id="btn-refresh" className="btn btn-sm" onClick={refreshAll} disabled={refreshing}>
              <RefreshCw size={13} />
              {refreshing ? '刷新中' : '刷新'}
            </button>
          </div>
        </header>

        <main className="content-wrap">
          {activeTab === 'overview' && (
            <OverviewView
              hardware={hardware}
              telemetry={telemetry}
              services={services}
              onRefresh={refreshAll}
              onNavigate={setActiveTab}
              notify={notify}
            />
          )}
          {activeTab === 'deploy' && (
            <DeployView
              presets={presets}
              hardware={hardware}
              services={services}
              onRefresh={refreshAll}
              onNavigate={setActiveTab}
              notify={notify}
            />
          )}
          {activeTab === 'models' && (
            <ModelsRecipesView
              onRefresh={refreshAll}
              onNavigate={setActiveTab}
              notify={notify}
            />
          )}
          {activeTab === 'services' && (
            <ServicesView services={services} onRefresh={refreshAll} notify={notify} />
          )}
          {activeTab === 'doctor' && (
            <DoctorView hardware={hardware} services={services} onRefresh={refreshAll} notify={notify} />
          )}
          {activeTab === 'backup' && (
            <BackupView hardware={hardware} onRefresh={refreshAll} notify={notify} />
          )}
          {activeTab === 'settings' && (
            <SettingsView onRefresh={refreshAll} notify={notify} />
          )}
        </main>
      </div>

      {showWizard && (
        <FirstRunWizard
          hardware={hardware}
          onClose={closeWizard}
          onRefresh={refreshAll}
          onNavigate={setActiveTab}
          notify={notify}
        />
      )}

      <div className="toast-stack" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.type}`}>
            {t.type === 'ok' && <CheckCircle2 size={15} color="var(--status-ok)" />}
            {t.type === 'error' && <AlertCircle size={15} color="var(--status-danger)" />}
            {t.type === 'info' && <Info size={15} color="var(--status-info)" />}
            <span>{t.message}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
