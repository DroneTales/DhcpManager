#!/usr/bin/env bash
# Install or update DHCP Manager on the DHCP server itself.
# Run as root from a checkout/copy of this repository:
#     sudo ./deploy/install.sh
set -euo pipefail

if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
    echo "Run this script as root (sudo)." >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_DIR=/opt/dhcp-manager
DATA_DIR=/var/lib/dhcp-manager
ENV_DIR=/etc/dhcp-manager
SERVICE=dhcp-manager
SERVICE_USER=dhcp-manager
PYTHON="${PYTHON:-python3}"

for required in systemctl visudo; do
    command -v "$required" >/dev/null 2>&1 || {
        echo "Required command not found: $required" >&2
        exit 1
    }
done

if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
    useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
fi

if [[ "$SOURCE_DIR" != "$APP_DIR" ]]; then
    install -d -m 0755 "$APP_DIR"
    tar -C "$SOURCE_DIR" \
        --exclude=.git --exclude=.venv --exclude=.tools --exclude=data \
        --exclude=__pycache__ --exclude=.pytest_cache --exclude=.ruff_cache \
        --exclude='*.egg-info' --exclude=.DS_Store -cf - . \
        | tar -C "$APP_DIR" -xf -
fi

# Code executed by the privileged helper must not be writable by the web user
# (or by any other unprivileged account).
chown -R root:root "$APP_DIR"
chmod -R go-w "$APP_DIR"

if [[ ! -x "$APP_DIR/.venv/bin/python" ]]; then
    "$PYTHON" -m venv "$APP_DIR/.venv"
fi
"$APP_DIR/.venv/bin/python" -m pip install --quiet --no-cache-dir --upgrade pip
"$APP_DIR/.venv/bin/python" -m pip install --quiet --no-cache-dir \
    "$APP_DIR" "$APP_DIR/plugins/isc_dhcp"
chown -R root:root "$APP_DIR"
chmod -R go-w "$APP_DIR"

HELPER="$APP_DIR/.venv/bin/dhcp-manager-isc-ctl"
if [[ ! -x "$HELPER" ]]; then
    echo "ISC helper was not installed: $HELPER" >&2
    exit 1
fi

install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0750 "$DATA_DIR"
install -d -o root -g root -m 0750 "$DATA_DIR/backups"
install -d -o root -g "$SERVICE_USER" -m 0750 "$ENV_DIR"

ENV_FILE="$ENV_DIR/dhcp-manager.env"
if [[ ! -f "$ENV_FILE" ]]; then
    cat >"$ENV_FILE" <<EOF
DHCPM_DATA_DIR=$DATA_DIR
DHCPM_BACKEND=isc_dhcp
DHCPM_HOST=127.0.0.1
DHCPM_PORT=8440
DHCPM_COOKIE_SECURE=true
DHCPM_SESSION_TIMEOUT=7200
EOF
    chown root:"$SERVICE_USER" "$ENV_FILE"
    chmod 0640 "$ENV_FILE"
fi

SUDOERS_TMP="$(mktemp)"
trap 'rm -f "$SUDOERS_TMP"' EXIT
cat >"$SUDOERS_TMP" <<EOF
Defaults:$SERVICE_USER !requiretty
$SERVICE_USER ALL=(root) NOPASSWD: $HELPER
EOF
install -o root -g root -m 0440 "$SUDOERS_TMP" /etc/sudoers.d/dhcp-manager
visudo -cf /etc/sudoers.d/dhcp-manager >/dev/null

install -o root -g root -m 0644 "$SCRIPT_DIR/dhcp-manager.service" \
    /etc/systemd/system/dhcp-manager.service
systemctl daemon-reload
systemctl enable "$SERVICE" >/dev/null
systemctl restart "$SERVICE"

sleep 1
if ! systemctl is-active --quiet "$SERVICE"; then
    echo "Service failed to start. Recent log:" >&2
    journalctl -u "$SERVICE" -n 30 --no-pager >&2 || true
    exit 1
fi

echo
echo "DHCP Manager installed and running on 127.0.0.1:8440."
echo "The application listens on loopback only; publish it through an HTTPS reverse proxy or SSH tunnel."
echo "First-run administrator: Admin. Temporary password:"
echo "    sudo cat $DATA_DIR/initial_admin_password.txt"
echo "After the first login you will be required to change it."
echo
echo "Service status: systemctl status $SERVICE"
echo "Logs:           journalctl -u $SERVICE -f"

