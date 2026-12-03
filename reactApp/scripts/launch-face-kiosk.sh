#!/usr/bin/env bash
# Launch Chromium in kiosk mode pointed at the BrainCharge face UI.
#
# Flow:
#   1. Wait for backend /api/health (so we never show a blank/error tab on boot)
#   2. Find a Chromium binary on the Jetson
#   3. Open the app URL fullscreen (kiosk), single instance
#
# Env overrides (optional):
#   BRAINCHARGE_APP_URL          default http://127.0.0.1:3001/
#   BRAINCHARGE_HEALTH_URL       default http://127.0.0.1:3001/api/health
#   BRAINCHARGE_HEALTH_TIMEOUT_S default 120
#   BRAINCHARGE_KIOSK_USER_DATA  Chromium profile dir (avoids "profile in use")
#
# This script is meant for graphical login autostart / user systemd — not for
# starting the Node backend (that is braincharge-web.service).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_URL="${BRAINCHARGE_APP_URL:-http://127.0.0.1:3001/}"
HEALTH_URL="${BRAINCHARGE_HEALTH_URL:-http://127.0.0.1:3001/api/health}"
TIMEOUT_S="${BRAINCHARGE_HEALTH_TIMEOUT_S:-120}"
USER_DATA_DIR="${BRAINCHARGE_KIOSK_USER_DATA:-${HOME}/.config/braincharge-kiosk}"

log() {
  echo "[launch-face-kiosk] $*"
}

# --- Wait until Express is healthy (and preferably serving frontend/dist) ---
if command -v node >/dev/null 2>&1; then
  node "${SCRIPT_DIR}/wait-for-health.mjs" --url "${HEALTH_URL}" --timeout "${TIMEOUT_S}"
else
  log "node not found; falling back to curl loop"
  deadline=$((SECONDS + TIMEOUT_S))
  until curl -fsS "${HEALTH_URL}" | grep -q '"ok"[[:space:]]*:[[:space:]]*true'; do
    if (( SECONDS >= deadline )); then
      log "Timed out waiting for ${HEALTH_URL}"
      exit 1
    fi
    sleep 1
  done
fi

# --- Resolve Chromium / Chrome binary (Jetson images vary) ---
resolve_browser() {
  local candidates=(
    "${BRAINCHARGE_BROWSER:-}"
    chromium-browser
    chromium
    google-chrome-stable
    google-chrome
    chrome
  )
  local c
  for c in "${candidates[@]}"; do
    [[ -z "${c}" ]] && continue
    if command -v "${c}" >/dev/null 2>&1; then
      command -v "${c}"
      return 0
    fi
    # Absolute path override
    if [[ -x "${c}" ]]; then
      echo "${c}"
      return 0
    fi
  done
  return 1
}

BROWSER="$(resolve_browser)" || {
  log "No Chromium/Chrome binary found. Install chromium-browser or set BRAINCHARGE_BROWSER."
  exit 1
}

mkdir -p "${USER_DATA_DIR}"

log "Opening ${APP_URL} with ${BROWSER}"

# Flags:
#   --kiosk              fullscreen, no chrome chrome UI
#   --noerrdialogs       suppress crash/restore dialogs after unclean reboot
#   --disable-session-crashed-bubble
#   --check-for-update-interval=31536000  reduce update nags on appliance images
#   --user-data-dir      dedicated profile so a desktop Chrome session cannot block us
exec "${BROWSER}" \
  --kiosk \
  --noerrdialogs \
  --disable-infobars \
  --disable-session-crashed-bubble \
  --check-for-update-interval=31536000 \
  --user-data-dir="${USER_DATA_DIR}" \
  "${APP_URL}"
