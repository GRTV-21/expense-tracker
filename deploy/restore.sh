#!/usr/bin/env bash
# Restore the database from an encrypted backup made by backup.sh.
#
#   sudo /opt/expense-tracker/deploy/restore.sh /var/backups/expense-tracker/expense-tracker-XXXX.tar.gz.enc
#
# On a brand-new VM, first copy /etc/expense-tracker/backup.pass from your password
# manager (the file is created by setup_vm.sh; replace its contents with the saved one).
# The current database is kept next to it as expense_tracker.db.before-restore.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }
[ $# -eq 1 ] || { echo "Usage: $0 <backup.tar.gz.enc>" >&2; exit 1; }

APP_DIR=/opt/expense-tracker
LOCAL="$APP_DIR/.local"
PASS_FILE=/etc/expense-tracker/backup.pass
backup="$1"

[ -f "$backup" ] || { echo "No such file: $backup" >&2; exit 1; }
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

openssl enc -d -aes-256-cbc -pbkdf2 -pass "file:$PASS_FILE" -in "$backup" -out "$work/data.tar.gz" \
  || { echo "Could not decrypt: wrong passphrase in $PASS_FILE?" >&2; exit 1; }
tar -C "$work" -xzf "$work/data.tar.gz"
[ "$(sqlite3 "$work/expense_tracker.db" 'PRAGMA integrity_check;')" = "ok" ] \
  || { echo "The backup failed its integrity check; nothing was changed." >&2; exit 1; }

systemctl stop expense-tracker || true
mkdir -p "$LOCAL"
[ -f "$LOCAL/expense_tracker.db" ] && cp -p "$LOCAL/expense_tracker.db" "$LOCAL/expense_tracker.db.before-restore"
cp "$work/expense_tracker.db" "$LOCAL/expense_tracker.db"
[ -f "$work/session_secret" ] && [ ! -f "$LOCAL/session_secret" ] && cp "$work/session_secret" "$LOCAL/session_secret"
chown -R expense:expense "$LOCAL"
chmod 600 "$LOCAL"/*
systemctl start expense-tracker
echo "Restored from $backup. Check: systemctl status expense-tracker"
