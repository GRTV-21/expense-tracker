#!/usr/bin/env bash
# Install a new version of the code on the VM.
#
# On your laptop, run  deploy\package.ps1  (it makes expense-tracker-app.tar.gz),
# upload that file to the VM's home folder, then:
#   sudo bash /opt/expense-tracker/deploy/update.sh ~/expense-tracker-app.tar.gz
#
# The archive never contains .env or .local/, and extracting it does not touch them,
# so your secrets and database stay as they are. A backup is taken first.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }
[ $# -eq 1 ] && [ -f "$1" ] || { echo "Usage: sudo bash $0 <expense-tracker-app.tar.gz>" >&2; exit 1; }

APP_DIR=/opt/expense-tracker

"$APP_DIR/deploy/backup.sh" || echo "Warning: backup failed; continuing." >&2

tar -xzf "$1" -C "$APP_DIR"
chown -R expense:expense "$APP_DIR"
sudo -u expense bash -c "cd '$APP_DIR' && .venv/bin/pip install --quiet -e ."
chmod +x "$APP_DIR"/deploy/*.sh
# Pick up changes to the unit files, if any.
install -m 644 "$APP_DIR/deploy/expense-tracker.service" /etc/systemd/system/expense-tracker.service
install -m 644 "$APP_DIR/deploy/expense-tracker-backup.service" /etc/systemd/system/expense-tracker-backup.service
install -m 644 "$APP_DIR/deploy/expense-tracker-backup.timer" /etc/systemd/system/expense-tracker-backup.timer
systemctl daemon-reload
systemctl restart expense-tracker
sleep 3
systemctl --no-pager --lines=5 status expense-tracker
