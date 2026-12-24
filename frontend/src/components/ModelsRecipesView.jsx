import React, { useEffect, useState } from 'react';
import {
  HardDrive,
  RefreshCw,
  Rocket,
  Trash2,
  Sparkles,
  BookOpen,
  CheckCircle2,
} from 'lucide-react';
import { api } from '../api';

export default function ModelsRecipesView({ onRefresh, onNavigate, notify }) {
  const [modelsData, setModelsData] = useState(null);
  const [recipesData, setRecipesData] = useState(null);
  const [loadingModels, setLoadingModels] = useState(false);
  const [syncingRecipes, setSyncingRecipes] = useState(false);
  const [busyKey, setBusyKey] = useState(null);

  async function loadAll() {
    setLoadingModels(true);
    try {
      const [m, r] = await Promise.all([api.localModels(), api.recipes()]);
      setModelsData(m);
      setRecipesData(r);
    } catch (err) {
      notify(`加载失败: ${err.message}`, 'error');
    } finally {
      setLoadingModels(false);
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function handleServeModel(modelId, overrides = {}) {
    setBusyKey(`serve-${modelId}`);
    try {
      await api.deploy({
        preset_id: 'vllm',
        config: { model_id: modelId, ...overrides },
        stop_conflicting: true,
        drop_caches: true,
      });
      notify(`已通过 vLLM 启动模型 ${modelId}（固定网关 /api/engine/v1 已自动切换）`, 'ok');
      await onRefresh();
      onNavigate('services');
    } catch (err) {
      notify(`启动失败: ${err.message}`, 'error');
    } finally {
      setBusyKey(null);
    }
  }

  async function handleDeleteModel(item) {
    setBusyKey(`del-${item.id}`);
    try {
      const res = await api.deleteLocalModel(item.id);
      notify(res.message, 'info');
      await loadAll();
    } catch (err) {
      notify(`删除失败: ${err.message}`, 'error');
    } finally {
      setBusyKey(null);
    }
  }

  async function handleSyncRecipes() {
    setSyncingRecipes(true);
    try {
      const res = await api.syncRecipes();
      setRecipesData(res);
      notify(`社区配方库同步完成（共 ${res.count} 项，发现 ${res.new_count} 项新配方）`, 'ok');
    } catch (err) {
      notify(`同步失败: ${err.message}`, 'error');
    } finally {
      setSyncingRecipes(false);
    }
  }

  return (
    <>
      {/* Local Models Disk Scanner */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">
              <HardDrive size={16} /> 本地模型磁盘管理（HF / ModelScope 缓存扫描）
            </h3>
            <p className="panel-subtitle">
              查看本地已下载模型的真实磁盘占用，一键启动 vLLM 或删除释放 NVMe 空间
            </p>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            {modelsData && (
              <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                {modelsData.total_count} 个模型 · 共占 {modelsData.total_disk_gib.toFixed(1)} GiB
              </span>
            )}
            <button className="btn btn-sm" onClick={loadAll} disabled={loadingModels}>
              <RefreshCw size={13} /> {loadingModels ? '扫描中...' : '重新扫描'}
            </button>
          </div>
        </div>

        {!modelsData || modelsData.models.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', padding: '18px 0', textAlign: 'center' }}>
            暂未在本地缓存目录发现已下载的模型权重。
          </div>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>模型 ID / 缓存路径</th>
                <th>来源 &amp; 量化</th>
                <th>磁盘占用</th>
                <th>UMA 适配</th>
                <th style={{ textAlign: 'right' }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {modelsData.models.map((m) => (
                <tr key={m.id}>
                  <td>
                    <div style={{ fontWeight: 600 }} className="mono">
                      {m.model_id}
                    </div>
                    <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                      {m.path} · {m.modified_at}
                    </div>
                  </td>
                  <td>
                    <div style={{ display: 'flex', gap: 6 }}>
                      <span className="badge badge-neutral">{m.source}</span>
                      <span className="badge badge-info">{m.quantization}</span>
                    </div>
                  </td>
                  <td className="mono" style={{ fontWeight: 600 }}>
                    {m.size_gib.toFixed(1)} GiB
                  </td>
                  <td>
                    <span className={`badge ${m.fits_in_uma ? 'badge-ok' : 'badge-danger'}`}>
                      {m.fits_in_uma ? '可装入 UMA' : '超出安全上限'}
                    </span>
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    <div style={{ display: 'inline-flex', gap: 6 }}>
                      <button
                        className="btn btn-sm btn-primary"
                        disabled={busyKey !== null}
                        onClick={() => handleServeModel(m.model_id)}
                      >
                        <Rocket size={13} />
                        {busyKey === `serve-${m.model_id}` ? '启动中...' : '用 vLLM 启动'}
                      </button>
                      <button
                        className="btn btn-sm btn-danger"
                        disabled={busyKey !== null}
                        onClick={() => handleDeleteModel(m)}
                      >
                        <Trash2 size={13} /> 删除
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {/* Upstream Community Recipe Registry */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3 className="panel-title">
              <BookOpen size={16} /> 上游社区验证配方库（Registry Sync）
            </h3>
            <p className="panel-subtitle">
              同步 eugr/spark-vllm-docker 与 spark-arena/recipe-registry 最新 GB10 SM_121 配方，支持一键直接部署
            </p>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            {recipesData?.last_synced_at && (
              <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                上次同步 {recipesData.last_synced_at.replace('T', ' ').slice(0, 19)}
              </span>
            )}
            <button
              id="btn-sync-recipes"
              className="btn btn-primary btn-sm"
              disabled={syncingRecipes}
              onClick={handleSyncRecipes}
            >
              <RefreshCw size={13} /> {syncingRecipes ? '同步中...' : '同步上游配方'}
            </button>
          </div>
        </div>

        {recipesData?.repos?.length > 0 && (
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 14 }}>
            {recipesData.repos.map((repo) => (
              <div
                key={repo.id}
                style={{
                  padding: '6px 10px',
                  borderRadius: 'var(--radius-sm)',
                  background: 'var(--bg-terminal)',
                  border: '1px solid var(--border-subtle)',
                  fontSize: 12,
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 8,
                }}
              >
                <CheckCircle2 size={13} color="var(--status-ok)" />
                <span className="mono">{repo.name}</span>
                <span className="badge badge-neutral">{repo.status}</span>
                {repo.commit && <span className="mono" style={{ color: 'var(--text-muted)' }}>{repo.commit}</span>}
              </div>
            ))}
          </div>
        )}

        <div className="grid-2">
          {(recipesData?.recipes || []).map((rec) => (
            <div
              key={rec.id}
              style={{
                background: 'var(--bg-terminal)',
                border: '1px solid var(--border-subtle)',
                borderRadius: 'var(--radius-sm)',
                padding: '15px 16px',
                display: 'flex',
                flexDirection: 'column',
                gap: 8,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <strong style={{ fontSize: 14, display: 'flex', alignItems: 'center', gap: 6 }}>
                  {rec.is_new && (
                    <span className="badge badge-ok" title="最近同步的新配方">
                      <Sparkles size={11} /> NEW
                    </span>
                  )}
                  {rec.name}
                </strong>
                <span className="mono" style={{ fontSize: 12.5, color: 'var(--accent-green-bright)', fontWeight: 600 }}>
                  {rec.est_decode_tps}
                </span>
              </div>

              <div className="mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                {rec.model_id} · 来自 {rec.repo}
              </div>

              <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                {rec.description}
              </p>

              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: 'auto', paddingTop: 6 }}>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  <span className="badge badge-info">{rec.quantization}</span>
                  <span className="badge badge-neutral">~{rec.est_memory_gib} GiB</span>
                  {(rec.tags || []).slice(0, 2).map((t) => (
                    <span key={t} className="badge badge-neutral">
                      {t}
                    </span>
                  ))}
                </div>
                <button
                  className="btn btn-sm btn-primary"
                  disabled={busyKey !== null}
                  onClick={() => handleServeModel(rec.model_id, rec.config_overrides)}
                >
                  <Rocket size={13} /> 一键部署
                </button>
              </div>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
