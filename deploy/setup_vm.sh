#!/usr/bin/env bash
# One-time (and safe to re-run) setup of the Expense Tracker on an Ubuntu 24.04 VM.
#
# Before running it, the code must already be in /opt/expense-tracker
# (see DEPLOY.md, step 4):
#   sudo bash /opt/expense-tracker/deploy/setup_vm.sh
#
# What it does:
#   - installs system packages (python venv, sqlite3, openssl)
#   - adds a 2 GB swap file (the free VM has only 1 GB of RAM)
#   - creates the unprivileged user "expense" that runs the app
#   - creates the Python virtualenv and installs the dependencies
#   - installs the systemd service and the daily backup timer
#   - creates the backup passphrase (once)
set -euo pipefail

APP_DIR=/opt/expense-tracker
APP_USER=expense

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }
[ -f "$APP_DIR/pyproject.toml" ] || { echo "Code not found in $APP_DIR (see DEPLOY.md step 4)." >&2; exit 1; }

echo "==> System packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y python3 python3-venv python3-pip sqlite3 openssl ca-certificates curl

python3 - <<'PY'
import sys
if sys.version_info < (3, 12):
    sys.exit(f"Python 3.12+ is required (found {sys.version.split()[0]}). Use Ubuntu 24.04.")
PY

echo "==> Swap (2 GB)"
if ! swapon --show | grep -q .; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
else
  echo "Swap already configured."
fi

echo "==> User and folders"
id "$APP_USER" >/dev/null 2>&1 || useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
mkdir -p "$APP_DIR/.local"
chown -R "$APP_USER:$APP_USER" "$APP_DIR"
chmod 700 "$APP_DIR/.local"
[ -f "$APP_DIR/.env" ] && chmod 600 "$APP_DIR/.env"

echo "==> Python environment"
sudo -u "$APP_USER" python3 -m venv "$APP_DIR/.venv"
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/pip" install --quiet --upgrade pip
sudo -u "$APP_USER" bash -c "cd '$APP_DIR' && .venv/bin/pip install --quiet -e ."

echo "==> Backup passphrase"
mkdir -p /etc/expense-tracker
chmod 700 /etc/expense-tracker
if [ ! -f /etc/expense-tracker/backup.pass ]; then
  umask 077
  openssl rand -base64 32 > /etc/expense-tracker/backup.pass
  NEW_PASS=1
fi
[ -f /etc/expense-tracker/backup.env ] || printf '# BACKUP_BUCKET=gs://your-bucket-name\n' > /etc/expense-tracker/backup.env
chmod +x "$APP_DIR"/deploy/*.sh

echo "==> systemd"
install -m 644 "$APP_DIR/deploy/expense-tracker.service" /etc/systemd/system/expense-tracker.service
install -m 644 "$APP_DIR/deploy/expense-tracker-backup.service" /etc/systemd/system/expense-tracker-backup.service
install -m 644 "$APP_DIR/deploy/expense-tracker-backup.timer" /etc/systemd/system/expense-tracker-backup.timer
systemctl daemon-reload
systemctl enable expense-tracker.service expense-tracker-backup.timer >/dev/null

if [ -f "$APP_DIR/.env" ]; then
  systemctl restart expense-tracker.service
  systemctl start expense-tracker-backup.timer
  sleep 3
  systemctl --no-pager --lines=5 status expense-tracker.service || true
else
  echo
  echo "NOTE: $APP_DIR/.env is not there yet, so the app was not started."
  echo "      Upload it (DEPLOY.md step 5), then:  sudo systemctl restart expense-tracker"
fi

if [ "${NEW_PASS:-0}" = "1" ]; then
  echo
  echo "=================================================================="
  echo " SAVE THIS BACKUP PASSPHRASE IN YOUR PASSWORD MANAGER NOW."
  echo " Without it the encrypted backups cannot be opened if the VM is lost."
  echo
  echo "   $(cat /etc/expense-tracker/backup.pass)"
  echo "=================================================================="
fi
echo
echo "Done."
