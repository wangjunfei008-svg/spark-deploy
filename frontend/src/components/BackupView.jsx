import React, { useEffect, useState } from 'react';
import {
  Archive,
  RotateCcw,
  Trash2,
  HardDrive,
  Server,
  ShieldCheck,
  CheckCircle2,
} from 'lucide-react';
import { api } from '../api';

export default function BackupView({ hardware, onRefresh, notify }) {
  const [backups, setBackups] = useState([]);
  const [tier, setTier] = useState('L1');
  const [label, setLabel] = useState('');
  const [targetType, setTargetType] = useState('local');
  const [targetPath, setTargetPath] = useState('');
  const [sshTarget, setSshTarget] = useState('');
  const [includeWeights, setIncludeWeights] = useState(false);
  const [creating, setCreating] = useState(false);
  const [restoringId, setRestoringId] = useState(null);
  const [restoreResult, setRestoreResult] = useState(null);

  const usbDrives = (hardware?.storage || []).filter((v) => v.is_removable);

  async function loadBackups() {
    try {
      const list = await api.backups();
      setBackups(list);
    } catch (err) {
      notify(err.message, 'error');
    }
  }

  useEffect(() => {
    loadBackups();
  }, []);

  async function handleCreate() {
    setCreating(true);
    try {
      const rec = await api.createBackup({
        tier,
        label,
        target_type: targetType,
        target_path: targetType === 'usb' ? targetPath || (usbDrives[0]?.mount_point ? `${usbDrives[0].mount_point}/spark-backups` : '') : targetPath || null,
        ssh_target: targetType === 'ssh' ? sshTarget : null,
        include_models_weights: tier === 'L2' ? includeWeights : false,
      });
      notify(`快照创建成功：${rec.id} (${rec.size_mb.toFixed(2)} MB)`, 'ok');
      setLabel('');
      await loadBackups();
    } catch (err) {
      notify(`备份失败: ${err.message}`, 'error');
    } finally {
      setCreating(false);
    }
  }

  async function handleRestore(backupId) {
    setRestoringId(backupId);
    try {
      const res = await api.restoreBackup({
        backup_id: backupId,
        create_rollback_snapshot: true,
      });
      setRestoreResult(res);
      notify(res.message, 'ok');
      await loadBackups();
      await onRefresh();
    } catch (err) {
      notify(`恢复失败: ${err.message}`, 'error');
    } finally {
      setRestoringId(null);
    }
  }

  async function handleDelete(backupId) {
    try {
      await api.deleteBackup(backupId);
      notify(`已删除备份 ${backupId}`, 'info');
      await loadBackups();
    } catch (err) {
      notify(err.message, 'error');
    }
  }

  return (
    <>
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">
              <Archive size={16} /> 分层快照备份（L1 极速轻备 / L2 完整冷备）
            </h3>
            <p className="panel-subtitle">
              内置 SQLite 在线一致性热备（防 Open WebUI 损坏）、目标盘余量校验与恢复前自动回滚点
            </p>
          </div>
          <span className="badge badge-ok">
            <ShieldCheck size={12} /> SQLite 一致性保障
          </span>
        </div>

        <div className="grid-2" style={{ marginBottom: 16 }}>
          <div
            className={`preset-card ${tier === 'L1' ? 'selected' : ''}`}
            onClick={() => setTier('L1')}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <strong>L1 轻量核心快照（推荐日常使用）</strong>
              <span className="badge badge-ok">秒级 · 低占用</span>
            </div>
            <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-secondary)' }}>
              备份所有服务的 docker-compose 配置、Open WebUI 对话库（在线一致备份）、PyTorch 代码与 Notebook、ComfyUI 工作流/插件清单，以及大模型拉取清单（Manifest）。
            </p>
          </div>

          <div
            className={`preset-card ${tier === 'L2' ? 'selected' : ''}`}
            onClick={() => setTier('L2')}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <strong>L2 完整资产冷备（适合外接盘 / NAS）</strong>
              <span className="badge badge-info">含微调产出 &amp; 生成图</span>
            </div>
            <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-secondary)' }}>
              包含全部 L1 内容，额外备份微调产出的 LoRA/Checkpoint、ComfyUI 输出图片/视频，以及可选的大模型原始权重。
            </p>
          </div>
        </div>

        <div className="form-grid" style={{ marginBottom: 14 }}>
          <div className="field">
            <label>备份备注标签（可选）</label>
            <input
              type="text"
              placeholder="例如：微调 Qwen3 前基线 / 升级系统前快照"
              value={label}
              onChange={(e) => setLabel(e.target.value)}
            />
          </div>

          <div className="field">
            <label>备份目标位置</label>
            <select value={targetType} onChange={(e) => setTargetType(e.target.value)}>
              <option value="local">本机 NVMe 备份目录（默认）</option>
              <option value="usb">
                外接 USB 移动硬盘 {usbDrives.length > 0 ? `(${usbDrives[0].mount_point})` : '(请手动指定挂载路径)'}
              </option>
              <option value="ssh">局域网 SSH / rsync 增量同步到 NAS 或另一台主机</option>
            </select>
          </div>

          {targetType === 'usb' && (
            <div className="field">
              <label>外接盘目标路径（需在 /mnt 或 /media 白名单内）</label>
              <input
                type="text"
                className="mono"
                placeholder={usbDrives[0] ? `${usbDrives[0].mount_point}/spark-backups` : '/mnt/usb-backup/spark-backups'}
                value={targetPath}
                onChange={(e) => setTargetPath(e.target.value)}
              />
            </div>
          )}

          {targetType === 'ssh' && (
            <div className="field">
              <label>SSH rsync 目标（格式: user@host:/path/to/dir）</label>
              <input
                type="text"
                className="mono"
                placeholder="nasadmin@192.168.1.50:/volume1/backups/dgx-spark"
                value={sshTarget}
                onChange={(e) => setSshTarget(e.target.value)}
              />
            </div>
          )}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12 }}>
          <div>
            {tier === 'L2' && (
              <label className="checkbox-row">
                <input
                  type="checkbox"
                  checked={includeWeights}
                  onChange={(e) => setIncludeWeights(e.target.checked)}
                />
                同时打包本地大模型原始权重（体积可能超过 100GB，建议仅对外接盘勾选）
              </label>
            )}
          </div>
          <button
            id="btn-create-backup"
            className="btn btn-primary"
            disabled={creating}
            onClick={handleCreate}
          >
            <Archive size={15} />
            {creating ? '正在打包校验...' : `立即创建 ${tier} 快照`}
          </button>
        </div>
      </section>

      {restoreResult && (
        <section className="panel">
          <div className="panel-header">
            <h3 className="panel-title">
              <CheckCircle2 size={16} color="var(--status-ok)" /> 恢复完成
            </h3>
          </div>
          <div className="notice notice-ok" style={{ marginBottom: 12 }}>
            <span>
              {restoreResult.message}
              {restoreResult.rollback_backup_id && `（已自动留存回滚点：${restoreResult.rollback_backup_id}）`}
            </span>
          </div>
          {restoreResult.model_pull_commands?.length > 0 && (
            <div>
              <div style={{ fontSize: 12.5, color: 'var(--text-secondary)', marginBottom: 6 }}>
                模型清单（Manifest）一键拉回命令：
              </div>
              <div className="terminal-box">{restoreResult.model_pull_commands.join('\n')}</div>
            </div>
          )}
        </section>
      )}

      {/* Backup History Table */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">历史备份与一键恢复</h3>
            <p className="panel-subtitle">恢复任意快照前系统会自动保存当前状态作为回滚点，防止误操作</p>
          </div>
          <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            共 {backups.length} 份快照
          </span>
        </div>

        {backups.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', padding: '20px 0', textAlign: 'center' }}>
            暂无备份记录，点击上方「立即创建 L1 快照」保存当前配置与工作数据。
          </div>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>快照 ID / 标签</th>
                <th>层级与目标</th>
                <th>包含服务</th>
                <th>大小</th>
                <th>创建时间</th>
                <th style={{ textAlign: 'right' }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {backups.map((b) => (
                <tr key={b.id}>
                  <td>
                    <div className="mono" style={{ fontWeight: 600, fontSize: 12.5 }}>
                      {b.id}
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)', display: 'flex', gap: 6, alignItems: 'center' }}>
                      <span>{b.label}</span>
                      {b.is_pre_restore && <span className="badge badge-warn">自动回滚点</span>}
                    </div>
                  </td>
                  <td>
                    <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                      <span className={`badge ${b.tier === 'L1' ? 'badge-ok' : 'badge-info'}`}>{b.tier}</span>
                      <span className="badge badge-neutral">
                        {b.target_type === 'ssh' ? <Server size={11} /> : <HardDrive size={11} />}
                        {b.target_type}
                      </span>
                    </div>
                  </td>
                  <td className="mono" style={{ fontSize: 12 }}>
                    {b.services_included.length > 0 ? b.services_included.join(', ') : '仅平台配置'}
                    <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                      模型清单: {b.model_manifest_count} 项
                    </div>
                  </td>
                  <td className="mono">
                    {b.size_mb < 1 ? `${Math.max(1, Math.round(b.size_mb * 1024))} KB` : `${b.size_mb.toFixed(2)} MB`}
                  </td>
                  <td className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                    {b.created_at.replace('T', ' ').slice(0, 19)}
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    <div style={{ display: 'inline-flex', gap: 6 }}>
                      <button
                        className="btn btn-sm btn-primary"
                        disabled={restoringId !== null || b.target_type === 'ssh'}
                        onClick={() => handleRestore(b.id)}
                      >
                        <RotateCcw size={13} />
                        {restoringId === b.id ? '恢复中...' : '安全恢复'}
                      </button>
                      <button className="btn btn-sm btn-danger" onClick={() => handleDelete(b.id)}>
                        <Trash2 size={13} />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}
