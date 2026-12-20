#!/usr/bin/env bash
# Encrypted backup of the SQLite database.
#
#   1. Takes a consistent snapshot with sqlite3's .backup (safe while the app runs).
#   2. Encrypts it with AES-256 (openssl) using /etc/expense-tracker/backup.pass.
#   3. Keeps the last KEEP_DAYS days in /var/backups/expense-tracker.
#   4. Uploads it to a Cloud Storage bucket if BACKUP_BUCKET is set in
#      /etc/expense-tracker/backup.env (for example: BACKUP_BUCKET=gs://my-bucket).
#
# The database holds parsed transactions only (no email bodies), but it is still
# financial data: it never leaves the VM unencrypted. Run by the systemd timer;
# you can also run it by hand:  sudo /opt/expense-tracker/deploy/backup.sh
set -euo pipefail

APP_DIR=/opt/expense-tracker
DB="$APP_DIR/.local/expense_tracker.db"
SESSION_KEY="$APP_DIR/.local/session_secret"
BACKUP_DIR=/var/backups/expense-tracker
PASS_FILE=/etc/expense-tracker/backup.pass
ENV_FILE=/etc/expense-tracker/backup.env
KEEP_DAYS=14

BACKUP_BUCKET=""
# shellcheck disable=SC1090
[ -f "$ENV_FILE" ] && . "$ENV_FILE"

[ -f "$DB" ] || { echo "No database at $DB" >&2; exit 1; }
[ -f "$PASS_FILE" ] || { echo "Missing $PASS_FILE (run deploy/setup_vm.sh)" >&2; exit 1; }

umask 077
mkdir -p "$BACKUP_DIR"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

stamp="$(date -u +%Y%m%d-%H%M%S)"
sqlite3 "$DB" ".backup '$work/expense_tracker.db'"
# Sanity check before we trust this copy.
[ "$(sqlite3 "$work/expense_tracker.db" 'PRAGMA integrity_check;')" = "ok" ] \
  || { echo "Integrity check failed; backup discarded" >&2; exit 1; }

# One archive: the database plus the session key (so phones stay signed in after a restore).
cp "$SESSION_KEY" "$work/session_secret" 2>/dev/null || true
tar -C "$work" -czf "$work/data.tar.gz" expense_tracker.db $( [ -f "$work/session_secret" ] && echo session_secret )

out="$BACKUP_DIR/expense-tracker-$stamp.tar.gz.enc"
openssl enc -aes-256-cbc -pbkdf2 -salt -pass "file:$PASS_FILE" -in "$work/data.tar.gz" -out "$out"
echo "Backup written: $out ($(du -h "$out" | cut -f1))"

# Keep only recent local copies.
find "$BACKUP_DIR" -name 'expense-tracker-*.tar.gz.enc' -mtime +"$KEEP_DAYS" -delete

if [ -n "$BACKUP_BUCKET" ]; then
  if command -v gcloud >/dev/null 2>&1; then
    gcloud storage cp --quiet "$out" "${BACKUP_BUCKET%/}/"
    echo "Uploaded to ${BACKUP_BUCKET%/}/"
  else
    echo "BACKUP_BUCKET is set but gcloud is not installed; only the local copy exists." >&2
    exit 1
  fi
fi
