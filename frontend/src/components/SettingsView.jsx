import React, { useEffect, useState } from 'react';
import { Settings, Shield, Save } from 'lucide-react';
import { api } from '../api';

export default function SettingsView({ onRefresh, notify }) {
  const [form, setForm] = useState(null);
  const [effectiveMode, setEffectiveMode] = useState('mock');
  const [allowedRoots, setAllowedRoots] = useState([]);
  const [saving, setSaving] = useState(false);

  async function load() {
    try {
      const res = await api.getSettings();
      setForm(res.settings);
      setEffectiveMode(res.effective_provider_mode);
      setAllowedRoots(res.allowed_mount_roots || []);
    } catch (err) {
      notify(err.message, 'error');
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function handleSave() {
    setSaving(true);
    try {
      const res = await api.updateSettings(form);
      setForm(res.settings);
      setEffectiveMode(res.effective_provider_mode);
      await onRefresh();
      notify('平台设置已保存并立即生效', 'ok');
    } catch (err) {
      notify(`保存失败: ${err.message}`, 'error');
    } finally {
      setSaving(false);
    }
  }

  if (!form) {
    return <div className="panel">正在读取设置...</div>;
  }

  return (
    <>
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">
              <Settings size={16} /> 平台运行模式与 UMA 安全策略
            </h3>
            <p className="panel-subtitle">
              当前生效驱动模式：<strong className="mono">{effectiveMode.toUpperCase()}</strong>（生产 Spark 选 auto/real，无 GPU 开发环境自动使用 mock 仿真）
            </p>
          </div>
          <button id="btn-save-settings" className="btn btn-primary" disabled={saving} onClick={handleSave}>
            <Save size={15} /> {saving ? '保存中...' : '保存设置'}
          </button>
        </div>

        <div className="form-grid" style={{ marginBottom: 16 }}>
          <div className="field">
            <label>硬件探测与执行模式 (HardwareProvider)</label>
            <select
              value={form.provider_mode}
              onChange={(e) => setForm({ ...form, provider_mode: e.target.value })}
            >
              <option value="auto">auto（有真实 NVIDIA GPU 走 real，否则自动 mock）</option>
              <option value="real">real（强制读取真实 Linux / nvidia-smi / Docker）</option>
              <option value="mock">mock（DGX Spark GB10 128GB UMA 完整仿真）</option>
            </select>
          </div>

          <div className="field">
            <label>默认模型下载镜像源</label>
            <select
              value={form.hf_mirror_mode}
              onChange={(e) => setForm({ ...form, hf_mirror_mode: e.target.value })}
            >
              <option value="official">HuggingFace 官方源</option>
              <option value="hf-mirror">HF-Mirror 镜像</option>
              <option value="modelscope">ModelScope 魔搭</option>
            </select>
          </div>

          <div className="field">
            <label>OS 预留保护内存（GiB，防止 UMA 整机假死）</label>
            <input
              type="number"
              min="8"
              max="64"
              value={form.os_reserved_gib}
              onChange={(e) => setForm({ ...form, os_reserved_gib: Number(e.target.value) })}
            />
          </div>

          <div className="field">
            <label>历史快照保留数量（Retention）</label>
            <input
              type="number"
              min="1"
              max="50"
              value={form.backup_retention_count}
              onChange={(e) => setForm({ ...form, backup_retention_count: Number(e.target.value) })}
            />
          </div>

          <div className="field">
            <label>默认模型权重目录</label>
            <input
              type="text"
              className="mono"
              value={form.models_dir}
              onChange={(e) => setForm({ ...form, models_dir: e.target.value })}
            />
          </div>

          <div className="field">
            <label>默认本地备份目录</label>
            <input
              type="text"
              className="mono"
              value={form.backups_dir}
              onChange={(e) => setForm({ ...form, backups_dir: e.target.value })}
            />
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <label className="checkbox-row">
            <input
              type="checkbox"
              checked={Boolean(form.enforce_exclusive_guard)}
              onChange={(e) => setForm({ ...form, enforce_exclusive_guard: e.target.checked })}
            />
            启用高内存服务「防死机互斥强保护」（默认推荐，冲突时弹窗一键切换旧服务，同时仍保留强制并行按钮）
          </label>
          <label className="checkbox-row">
            <input
              type="checkbox"
              checked={Boolean(form.auto_drop_caches_before_deploy)}
              onChange={(e) => setForm({ ...form, auto_drop_caches_before_deploy: e.target.checked })}
            />
            部署前默认自动清理 Linux Page Cache 释放统一内存
          </label>
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">
              <Shield size={16} /> 局域网免密访问与目录安全白名单
            </h3>
            <p className="panel-subtitle">
              局域网默认彻底免密直连（0.0.0.0:{form.port}）；为防宿主机越权风险，所有容器卷挂载与备份路径均受目录白名单保护
            </p>
          </div>
          <span className="badge badge-ok">局域网直连免密</span>
        </div>

        <div style={{ fontSize: 12.5, color: 'var(--text-secondary)', marginBottom: 10 }}>
          允许挂载与写入的宿主机根路径白名单（禁止挂载 /、/etc、/root、/var/run/docker.sock 等系统敏感目录）：
        </div>
        <div className="terminal-box" style={{ maxHeight: 180 }}>
          {allowedRoots.join('\n')}
        </div>
      </section>
    </>
  );
}
