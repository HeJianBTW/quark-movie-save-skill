#!/usr/bin/env bash
set -euo pipefail

PREFIX="${PREFIX:-/opt/quark-workflow}"
SKILL_HOME="${HERMES_SKILL_HOME:-$HOME/.hermes/skills/media/quark-movie-save}"
ENV_FILE="${QUARK_WORKFLOW_ENV:-/etc/quark-workflow.env}"
PORT="${PORT:-9012}"

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run as root or with sudo so systemd and /etc can be configured." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

install -d -m 755 "$PREFIX"
install -m 755 "$SCRIPT_DIR/quark_workflow.py" "$PREFIX/quark_workflow.py"
install -m 755 "$SCRIPT_DIR/set_quark_cookie.py" "$PREFIX/set_quark_cookie.py"
install -m 755 "$SCRIPT_DIR/find_quark_folder.py" "$PREFIX/find_quark_folder.py"
install -m 755 "$SCRIPT_DIR/quark_movie_save.py" /usr/local/bin/quark-movie-save

if [[ ! -f "$ENV_FILE" ]]; then
  umask 077
  cat > "$ENV_FILE" <<EOF
QUARK_WORKFLOW_TOKEN="$(python3 - <<'PY'
import secrets
print(secrets.token_urlsafe(32))
PY
)"
QUARK_COOKIE=""
QUARK_MOVIES_FID=""
QUARK_MOVIES_NAME="movies"
QUARK_SAVE_DIR_FID=""
PORT="$PORT"
EOF
fi
chmod 600 "$ENV_FILE"

cat > /etc/systemd/system/quark-workflow.service <<EOF
[Unit]
Description=Quark media search and save workflow
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
Group=root
EnvironmentFile=$ENV_FILE
ExecStart=/usr/bin/python3 $PREFIX/quark_workflow.py serve --host 127.0.0.1 --port $PORT
Restart=always
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF

install -d -m 755 "$SKILL_HOME"
cp -R "$SKILL_DIR"/. "$SKILL_HOME"/

systemctl daemon-reload
systemctl enable --now quark-workflow.service
systemctl restart quark-workflow.service

echo "Installed quark-workflow service and quark-movie-save skill."
echo "Next:"
echo "  1. Run: $PREFIX/set_quark_cookie.py"
echo "  2. Run: $PREFIX/find_quark_folder.py movies"
echo "  3. Put the returned fid into $ENV_FILE as QUARK_MOVIES_FID"
echo "  4. Restart: systemctl restart quark-workflow.service"
