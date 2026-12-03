# Jetson: boot → screen → BrainCharge face UI

On power-up the Jetson should:

1. Start the Express API (`braincharge-web.service`)
2. Wait until `GET /api/health` returns `{ "ok": true }`
3. Open Chromium in kiosk mode to `http://127.0.0.1:3001/` (face UI)

This is **OS autostart** (systemd + graphical session). It is not a function inside Nano `WebAppEvents` — that client only POSTs face events once the web API exists.

## Prerequisites

- Node.js 18+ on the Jetson (`node` on PATH for the service user)
- Chromium (`chromium-browser` or `chromium`)
- Repo cloned (example: `/home/jetson/BrainCharge`)
- `reactApp/backend/.env` configured (`NANO_TOKEN`, calendar, auth secrets)
- Graphical desktop that reaches a login / auto-login session (DISPLAY=:0)

## One-command install

From the Jetson:

```bash
cd /home/jetson/BrainCharge/reactApp
chmod +x scripts/install-jetson-autostart.sh
./scripts/install-jetson-autostart.sh --user jetson --repo /home/jetson/BrainCharge
```

What it does:

| Step | Result |
|------|--------|
| `npm ci && npm run build` in `frontend/` | Creates `frontend/dist` |
| Installs `braincharge-web.service` | API (+ SPA) on boot at `:3001` |
| Installs user kiosk unit (default) | Chromium after health check |
| Seeds `/etc/braincharge/web.env` | From `backend/.env` if present |

Desktop-autostart instead of user systemd:

```bash
./scripts/install-jetson-autostart.sh --user jetson --repo /home/jetson/BrainCharge --desktop-only
```

Dry run (no writes):

```bash
./scripts/install-jetson-autostart.sh --dry-run --skip-build
```

## Manual pieces (if you skip the installer)

### 1. Build + same-origin serve

```bash
cd reactApp/frontend && npm ci && npm run build
cd ../backend && npm ci
```

With `frontend/dist/index.html` present, `backend/index.js` serves the SPA at `/` and keeps `/api/*` as the API. Set Jetson env:

```env
HOST=127.0.0.1
PORT=3001
CLIENT_ORIGIN=http://127.0.0.1:3001
BETTER_AUTH_URL=http://127.0.0.1:3001
```

### 2. Systemd web unit

Template: `deploy/systemd/braincharge-web.service`  
Edit `User=` and `WorkingDirectory=`, then:

```bash
sudo cp deploy/systemd/braincharge-web.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now braincharge-web.service
curl -s http://127.0.0.1:3001/api/health
```

### 3. Kiosk launcher

```bash
chmod +x scripts/launch-face-kiosk.sh scripts/wait-for-health.mjs
./scripts/launch-face-kiosk.sh
```

The launcher:

1. Runs `wait-for-health.mjs` (retries until timeout)
2. Resolves Chromium / Chrome
3. Starts kiosk with a dedicated `--user-data-dir`

### 4. Autostart Chromium

**Option A — user systemd** (`deploy/systemd/braincharge-face-kiosk.service`):

```bash
mkdir -p ~/.config/systemd/user
cp deploy/systemd/braincharge-face-kiosk.service ~/.config/systemd/user/
# edit ExecStart= to your launch-face-kiosk.sh path
systemctl --user daemon-reload
systemctl --user enable --now braincharge-face-kiosk.service
sudo loginctl enable-linger "$USER"
```

**Option B — desktop file** (`deploy/autostart/braincharge-face-kiosk.desktop`):

```bash
mkdir -p ~/.config/autostart
cp deploy/autostart/braincharge-face-kiosk.desktop ~/.config/autostart/
# edit Exec= path
```

## Verify

```bash
systemctl status braincharge-web.service
curl -s http://127.0.0.1:3001/api/health
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:3001/
node scripts/wait-for-health.mjs --timeout 10
```

## Tests (launcher logic)

```bash
cd reactApp
node scripts/wait-for-health.test.mjs
```

Covers: immediate ready, retry-then-ready, timeout, invalid URL fail-fast, bad args, non-JSON, HTTP errors, `ok:false`.

## Troubleshooting

| Symptom | Check |
|---------|--------|
| Blank browser on boot | Health wait timed out — `journalctl -u braincharge-web -b` |
| API up, no UI | Rebuild frontend; confirm `frontend/dist/index.html` exists |
| Kiosk never opens | DISPLAY=:0 / auto-login; `BRAINCHARGE_BROWSER` path |
| CORS / auth cookie issues | `CLIENT_ORIGIN` and `BETTER_AUTH_URL` must be `http://127.0.0.1:3001` in kiosk mode |
| Profile lock | Dedicated dir via `BRAINCHARGE_KIOSK_USER_DATA` (default `~/.config/braincharge-kiosk`) |

## Relation to Nano

Keep Nano’s own systemd (or however you start `main.py`) separate. Face traffic:

```
Nano WebAppEvents  --POST /api/nano/event-->  Express  --SSE-->  Chromium face UI
```
