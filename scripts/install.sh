#!/usr/bin/env bash
set -euo pipefail

INSTALL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CURRENT_USER="$(whoami)"
PORT="${SPARK_DEPLOY_PORT:-8888}"

echo "==> Installing SparkDeploy from ${INSTALL_DIR} for user ${CURRENT_USER}"

# 1. Python venv & editable package
if [ ! -d "${INSTALL_DIR}/.venv" ]; then
  python3 -m venv "${INSTALL_DIR}/.venv"
fi
"${INSTALL_DIR}/.venv/bin/pip" install --upgrade pip
"${INSTALL_DIR}/.venv/bin/pip" install -e "${INSTALL_DIR}"

# 2. Build frontend if dist not present and npm is available
if [ ! -f "${INSTALL_DIR}/frontend/dist/index.html" ] && command -v npm >/dev/null 2>&1; then
  echo "==> Building Web UI frontend..."
  (cd "${INSTALL_DIR}/frontend" && npm install && npm run build)
fi

# 3. Symlink sparkctl into user PATH
mkdir -p "${HOME}/.local/bin"
ln -sf "${INSTALL_DIR}/.venv/bin/sparkctl" "${HOME}/.local/bin/sparkctl"
chmod +x "${INSTALL_DIR}/scripts/spark-launch-app.sh"

# 4. Install desktop shortcut for local DGX Spark GUI
mkdir -p "${HOME}/.local/share/applications"
sed "s|__INSTALL_DIR__|${INSTALL_DIR}|g" "${INSTALL_DIR}/scripts/spark-deploy.desktop" \
  > "${HOME}/.local/share/applications/spark-deploy.desktop"
chmod +x "${HOME}/.local/share/applications/spark-deploy.desktop"

if [ -d "${HOME}/Desktop" ]; then
  cp "${HOME}/.local/share/applications/spark-deploy.desktop" "${HOME}/Desktop/spark-deploy.desktop"
  chmod +x "${HOME}/Desktop/spark-deploy.desktop"
fi

# 5. Optional systemd service registration (requires sudo)
if command -v systemctl >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
  echo "==> Registering systemd service spark-deploy.service..."
  sed -e "s|__INSTALL_DIR__|${INSTALL_DIR}|g" -e "s|__USER__|${CURRENT_USER}|g" \
    "${INSTALL_DIR}/scripts/spark-deploy.service" | sudo tee /etc/systemd/system/spark-deploy.service >/dev/null
  sudo systemctl daemon-reload
  sudo systemctl enable --now spark-deploy.service

  # Narrow passwordless sudo rule ONLY for drop_caches (UMA memory pool cleanup)
  echo "${CURRENT_USER} ALL=(root) NOPASSWD: /usr/bin/tee /proc/sys/vm/drop_caches, /bin/sh -c echo 3 > /proc/sys/vm/drop_caches" \
    | sudo tee /etc/sudoers.d/spark-deploy-uma >/dev/null
  sudo chmod 440 /etc/sudoers.d/spark-deploy-uma
else
  echo "==> Skipping systemd registration (no passwordless sudo). You can run manually:"
  echo "    sparkctl serve --host 0.0.0.0 --port ${PORT}"
fi

LAN_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || echo '127.0.0.1')"
echo ""
echo "SparkDeploy installation complete!"
echo "  Local GUI : Double-click 'SparkDeploy' on Desktop or run ${INSTALL_DIR}/scripts/spark-launch-app.sh"
echo "  LAN Web UI: http://${LAN_IP}:${PORT}"
echo "  SSH CLI   : sparkctl inspect | sparkctl deploy vllm | sparkctl doctor"
