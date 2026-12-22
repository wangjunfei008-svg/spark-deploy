#!/usr/bin/env bash
set -euo pipefail

APP_URL="${SPARK_DEPLOY_URL:-http://127.0.0.1:8888}"

# Try Chromium/Chrome app mode for native-like desktop window on DGX Spark
for browser in google-chrome chromium chromium-browser microsoft-edge brave-browser; do
  if command -v "$browser" >/dev/null 2>&1; then
    exec "$browser" --app="$APP_URL" --window-size=1440,920 >/dev/null 2>&1 &
    exit 0
  fi
done

if command -v xdg-open >/dev/null 2>&1; then
  exec xdg-open "$APP_URL" >/dev/null 2>&1 &
  exit 0
fi

echo "SparkDeploy is running at $APP_URL"
