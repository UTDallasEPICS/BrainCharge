#!/usr/bin/env bash
# Install BrainCharge Jetson boot → web API → face kiosk autostart.
#
# What this does:
#   1. Builds frontend/dist (so Express can serve the SPA)
#   2. Installs system unit braincharge-web.service
#   3. Installs either user systemd kiosk OR desktop autostart .desktop
#   4. Makes launcher scripts executable
#
# Usage (on the Jetson, from the reactApp directory):
#   chmod +x scripts/install-jetson-autostart.sh
#   ./scripts/install-jetson-autostart.sh
#   ./scripts/install-jetson-autostart.sh --desktop-only   # skip user systemd kiosk
#   ./scripts/install-jetson-autostart.sh --dry-run
#
# You will be prompted (or must pass --user / --repo) for the Linux user and
# absolute path to the BrainCharge repo clone.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REACT_APP="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${REACT_APP}/.." && pwd)"

JETSON_USER="${SUDO_USER:-${USER}}"
REPO_PATH="${REPO_ROOT}"
DESKTOP_ONLY=0
DRY_RUN=0
SKIP_BUILD=0

usage() {
  cat <<EOF
Usage: $0 [options]

  --user NAME       Linux user that owns the graphical session (default: ${JETSON_USER})
  --repo PATH       Absolute path to BrainCharge repo root (default: ${REPO_PATH})
  --desktop-only    Install ~/.config/autostart .desktop instead of user systemd kiosk
  --skip-build      Do not run frontend npm run build
  --dry-run         Print actions without writing system files
  -h, --help        Show help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --user) JETSON_USER="$2"; shift 2 ;;
    --repo) REPO_PATH="$2"; shift 2 ;;
    --desktop-only) DESKTOP_ONLY=1; shift ;;
    --skip-build) SKIP_BUILD=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1"; usage; exit 2 ;;
  esac
done

run() {
  if (( DRY_RUN )); then
    echo "[dry-run] $*"
  else
    "$@"
  fi
}

HOME_DIR="$(getent passwd "${JETSON_USER}" | cut -d: -f6)"
if [[ -z "${HOME_DIR}" || ! -d "${HOME_DIR}" ]]; then
  echo "Cannot resolve home for user ${JETSON_USER}" >&2
  exit 1
fi

REACT_APP_ABS="${REPO_PATH}/reactApp"
BACKEND_ABS="${REACT_APP_ABS}/backend"
SCRIPTS_ABS="${REACT_APP_ABS}/scripts"
UNIT_SRC="${REACT_APP_ABS}/deploy/systemd/braincharge-web.service"
KIOSK_UNIT_SRC="${REACT_APP_ABS}/deploy/systemd/braincharge-face-kiosk.service"
DESKTOP_SRC="${REACT_APP_ABS}/deploy/autostart/braincharge-face-kiosk.desktop"

for p in "${BACKEND_ABS}" "${UNIT_SRC}" "${SCRIPTS_ABS}/launch-face-kiosk.sh"; do
  if [[ ! -e "${p}" ]]; then
    echo "Missing expected path: ${p}" >&2
    echo "Pass --repo /absolute/path/to/BrainCharge" >&2
    exit 1
  fi
done

echo "==> BrainCharge Jetson autostart"
echo "    user=${JETSON_USER}  home=${HOME_DIR}"
echo "    repo=${REPO_PATH}"

# --- Build SPA so Express can serve same-origin UI ---
if (( ! SKIP_BUILD )); then
  echo "==> Building frontend/dist"
  if (( DRY_RUN )); then
    echo "[dry-run] npm ci && npm run build (frontend)"
  else
    (cd "${REACT_APP_ABS}/frontend" && npm ci && npm run build)
  fi
else
  echo "==> Skipping frontend build (--skip-build)"
fi

# --- Executable bits ---
run chmod +x "${SCRIPTS_ABS}/launch-face-kiosk.sh" "${SCRIPTS_ABS}/wait-for-health.mjs" "${SCRIPTS_ABS}/install-jetson-autostart.sh"

# --- Patch and install system web unit ---
TMP_UNIT="$(mktemp)"
sed \
  -e "s|^User=.*|User=${JETSON_USER}|" \
  -e "s|^WorkingDirectory=.*|WorkingDirectory=${BACKEND_ABS}|" \
  -e "s|^ExecStart=.*|ExecStart=/usr/bin/env node ${BACKEND_ABS}/index.js|" \
  "${UNIT_SRC}" > "${TMP_UNIT}"

echo "==> Installing /etc/systemd/system/braincharge-web.service"
if (( DRY_RUN )); then
  echo "[dry-run] would install unit:"
  cat "${TMP_UNIT}"
else
  sudo cp "${TMP_UNIT}" /etc/systemd/system/braincharge-web.service
  sudo mkdir -p /etc/braincharge
  if [[ ! -f /etc/braincharge/web.env ]]; then
    # Point operators at backend/.env; copy if present.
    if [[ -f "${BACKEND_ABS}/.env" ]]; then
      sudo cp "${BACKEND_ABS}/.env" /etc/braincharge/web.env
      sudo chown root:"${JETSON_USER}" /etc/braincharge/web.env
      sudo chmod 640 /etc/braincharge/web.env
      echo "    seeded /etc/braincharge/web.env from backend/.env"
    else
      echo "    NOTE: create /etc/braincharge/web.env (copy from backend/.env.example)"
    fi
  fi
  sudo systemctl daemon-reload
  sudo systemctl enable braincharge-web.service
  sudo systemctl restart braincharge-web.service || true
fi
rm -f "${TMP_UNIT}"

# --- Kiosk: desktop autostart OR user systemd ---
LAUNCHER="${SCRIPTS_ABS}/launch-face-kiosk.sh"

if (( DESKTOP_ONLY )); then
  DEST_DIR="${HOME_DIR}/.config/autostart"
  DEST="${DEST_DIR}/braincharge-face-kiosk.desktop"
  echo "==> Installing desktop autostart ${DEST}"
  TMP_DESK="$(mktemp)"
  sed -e "s|^Exec=.*|Exec=${LAUNCHER}|" "${DESKTOP_SRC}" > "${TMP_DESK}"
  if (( DRY_RUN )); then
    cat "${TMP_DESK}"
  else
    mkdir -p "${DEST_DIR}"
    cp "${TMP_DESK}" "${DEST}"
    chown "${JETSON_USER}:${JETSON_USER}" "${DEST}" 2>/dev/null || true
  fi
  rm -f "${TMP_DESK}"
else
  DEST_DIR="${HOME_DIR}/.config/systemd/user"
  DEST="${DEST_DIR}/braincharge-face-kiosk.service"
  echo "==> Installing user systemd kiosk ${DEST}"
  TMP_KIOSK="$(mktemp)"
  sed -e "s|^ExecStart=.*|ExecStart=${LAUNCHER}|" "${KIOSK_UNIT_SRC}" > "${TMP_KIOSK}"
  if (( DRY_RUN )); then
    cat "${TMP_KIOSK}"
  else
    mkdir -p "${DEST_DIR}"
    cp "${TMP_KIOSK}" "${DEST}"
    chown -R "${JETSON_USER}:${JETSON_USER}" "${HOME_DIR}/.config/systemd" 2>/dev/null || true
    sudo -u "${JETSON_USER}" XDG_RUNTIME_DIR="/run/user/$(id -u "${JETSON_USER}")" \
      systemctl --user daemon-reload || true
    sudo -u "${JETSON_USER}" XDG_RUNTIME_DIR="/run/user/$(id -u "${JETSON_USER}")" \
      systemctl --user enable braincharge-face-kiosk.service || true
    # Allow user services at boot without interactive login (optional but useful on appliances).
    sudo loginctl enable-linger "${JETSON_USER}" || true
  fi
  rm -f "${TMP_KIOSK}"
fi

echo "==> Done"
echo "    Check API:   curl -s http://127.0.0.1:3001/api/health"
echo "    Check unit:  systemctl status braincharge-web.service"
echo "    Manual kiosk: ${LAUNCHER}"
