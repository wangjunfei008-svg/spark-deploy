/**
 * SparkDeploy REST & WebSocket API client
 */

async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  });

  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }

  if (!res.ok) {
    const err = new Error(
      typeof data?.detail === 'string'
        ? data.detail
        : data?.detail?.conflict?.message || `HTTP ${res.status}`
    );
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

export const api = {
  health: () => request('/api/health'),
  hardware: () => request('/api/hardware'),
  telemetryHistory: () => request('/api/telemetry/history'),
  dropCaches: () => request('/api/hardware/drop-caches', { method: 'POST' }),
  presets: () => request('/api/presets'),
  checkDeploy: (payload) =>
    request('/api/deploy/check', { method: 'POST', body: JSON.stringify(payload) }),
  deploy: (payload) =>
    request('/api/deploy', { method: 'POST', body: JSON.stringify(payload) }),
  services: () => request('/api/services'),
  startService: (id, body = {}) =>
    request(`/api/services/${id}/start`, { method: 'POST', body: JSON.stringify(body) }),
  stopService: (id) => request(`/api/services/${id}/stop`, { method: 'POST' }),
  restartService: (id) => request(`/api/services/${id}/restart`, { method: 'POST' }),
  uninstallService: (id) => request(`/api/services/${id}/uninstall`, { method: 'POST' }),
  serviceLogs: (id, tail = 120) => request(`/api/services/${id}/logs?tail=${tail}`),
  serviceCompose: (id) => request(`/api/services/${id}/compose`),
  doctor: () => request('/api/doctor'),
  benchmark: (payload) =>
    request('/api/benchmark', { method: 'POST', body: JSON.stringify(payload) }),
  benchmarkHistory: () => request('/api/benchmarks/history'),
  deleteBenchmark: (id) => request(`/api/benchmarks/${id}`, { method: 'DELETE' }),
  localModels: () => request('/api/models'),
  deleteLocalModel: (id) => request(`/api/models/${id}`, { method: 'DELETE' }),
  recipes: () => request('/api/recipes'),
  syncRecipes: () => request('/api/recipes/sync', { method: 'POST' }),
  backups: () => request('/api/backups'),
  createBackup: (payload) =>
    request('/api/backups', { method: 'POST', body: JSON.stringify(payload) }),
  restoreBackup: (payload) =>
    request('/api/backups/restore', { method: 'POST', body: JSON.stringify(payload) }),
  deleteBackup: (id) => request(`/api/backups/${id}`, { method: 'DELETE' }),
  getSettings: () => request('/api/settings'),
  updateSettings: (patch) =>
    request('/api/settings', { method: 'PATCH', body: JSON.stringify(patch) }),
  getMockFaults: () => request('/api/mock/faults'),
  setMockFaults: (payload) =>
    request('/api/mock/faults', { method: 'POST', body: JSON.stringify(payload) }),
};

export function createLogsWebSocket(serviceId, onLines) {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const ws = new WebSocket(`${proto}//${window.location.host}/api/ws/logs/${serviceId}`);
  ws.onmessage = (evt) => {
    try {
      const payload = JSON.parse(evt.data);
      if (Array.isArray(payload.lines) && payload.lines.length > 0) {
        onLines(payload.lines);
      }
    } catch {
      // ignore malformed frames
    }
  };
  return ws;
}
