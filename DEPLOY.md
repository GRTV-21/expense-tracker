# Moving the app to Google Cloud (free VM)

Goal: the app runs 24/7 on a small free Google Cloud VM, so the laptop can be off.
Same app, same database, same phone address. Nothing about how you use it changes.

```
phones ──HTTPS──▶ Tailscale Funnel ──▶ app (127.0.0.1:8000) ──▶ SQLite (.local/)
                  (same address as now)      systemd, on the VM        │
                                                                       └─▶ encrypted daily backup ──▶ Cloud Storage
```

No ports are opened to the internet: Tailscale Funnel connects outward, like it does on the laptop.

Time: about 45 minutes. Do the steps in order; each one says how to check it worked.

## What it costs (and what to watch)

- **Compute Engine Always Free**: 1 `e2-micro` VM, 30 GB standard disk, 1 GB/month of outbound traffic, **only in `us-west1`, `us-central1` or `us-east1`**. Check the live limits on <https://docs.cloud.google.com/free> before you start; Google can change them with 30 days' notice.
- **Cloud Storage** (backups): 5 GB-months free in the same three regions. The backups are a few MB.
- A card is required to open the billing account. Staying inside the limits means $0.
- **Things that DO cost money, avoid them**: a second VM, a bigger machine type, another region, an extra disk, a reserved ("static") IP, and the SSD disk type.
- Set a **budget alert of US$1** (step 1) and look at **Billing → Reports** after the first day.

## 1. Project, billing and a budget alert

In <https://console.cloud.google.com>:

1. Create a project (or use the one you already have for the Gmail API; a separate one such as `expense-tracker-vm` keeps things tidy).
2. **Billing**: link a billing account (this is where the card goes). If it's your first time, the $300 trial credit also appears: ignore it, it expires and isn't needed.
3. **Billing → Budgets & alerts → Create budget**: amount `US$1`, alert at 50 % and 100 %, send emails to you.
4. **APIs & Services → Library → Compute Engine API → Enable.**

Check: Compute Engine shows the "VM instances" page without errors.

## 2. Create the VM

**Compute Engine → VM instances → Create instance**:

| Field | Value |
|---|---|
| Name | `expense-tracker` |
| Region / zone | `us-central1` (any zone; `us-east1` or `us-west1` also qualify) |
| Machine configuration | **E2** → machine type **e2-micro** |
| Boot disk → Change | Operating system **Ubuntu**, version **Ubuntu 24.04 LTS** (x86/64), boot disk type **Standard persistent disk**, size **30 GB** |
| Identity and API access | Service account: *Compute Engine default*. Access scopes: **Set access for each API**, then **Storage → Read Write**. Leave the rest as is. (This lets the VM upload backups, step 8.) |
| Firewall | Leave **HTTP** and **HTTPS** both **unchecked** |
| Advanced options → Networking | leave the defaults (ephemeral external IP) |

Look at the cost estimate box on the right: it may show a monthly figure; the free-tier credit is applied on the bill, not in that estimate. Click **Create**.

Check: after a minute the instance has a green tick. Click **SSH** in its row: a browser terminal opens (the first time it takes a minute to set up keys). All the VM commands below are typed there.

> If the e2-micro isn't offered in the region you picked, pick another of the three free regions.

## 3. Stop the laptop's copy and build the packages

The database is copied once, so the laptop's app must be stopped first or newer expenses would be left behind.

On the laptop (PowerShell, in the project folder):

1. Stop the app: end the `python.exe` running uvicorn (Task Manager, or stop the scheduled task that runs `scripts\start_server.cmd`). Confirm <http://localhost:8000> no longer answers.
2. Note the Tailscale address you use today: `tailscale status` shows the laptop's name, and the address is `https://<name>.<tailnet>.ts.net` (it's also your `PUBLIC_URL`).
3. Build the packages:

   ```powershell
   powershell -ExecutionPolicy Bypass -File deploy\package.ps1 -WithData
   ```

   This creates two files in `deploy\out\`:
   - `expense-tracker-app.tar.gz`: code only.
   - `expense-tracker-data.tar.gz`: **secret** (your `.env`, the database, the session key). Delete it as soon as it's uploaded (step 4).

Check: both files exist and the data one is a few hundred KB.

## 4. Upload the files

In the browser SSH window: gear icon (top right) → **Upload file** → pick `expense-tracker-app.tar.gz`, then again for `expense-tracker-data.tar.gz`. They land in your home folder on the VM.

Then, on the laptop, delete the secret package:

```powershell
Remove-Item -Recurse -Force deploy\out
```

## 5. Install on the VM

In the VM terminal:

```bash
sudo mkdir -p /opt/expense-tracker
sudo tar -xzf ~/expense-tracker-app.tar.gz -C /opt/expense-tracker
sudo tar -xzf ~/expense-tracker-data.tar.gz -C /opt/expense-tracker
rm ~/expense-tracker-data.tar.gz
```

Edit the settings for the server:

```bash
sudo nano /opt/expense-tracker/.env
```

- Keep `PUBLIC_URL` exactly as it is (same address as today).
- Add a line `SESSION_HTTPS_ONLY=true` (the server is only reached through HTTPS).
- Make sure `DEBUG_KEEP_RAW=false`.

Save with Ctrl+O, Enter, Ctrl+X. Then run the installer:

```bash
sudo bash /opt/expense-tracker/deploy/setup_vm.sh
```

It installs the packages, adds swap, creates the service user, installs the Python dependencies and starts the app. At the end it prints the **backup passphrase**: **save it in your password manager now**. Without it the encrypted backups can't be opened if the VM is ever lost.

Check:

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/login   # 200
sudo journalctl -u expense-tracker -n 30 --no-pager                      # no errors; "Application startup complete"
```

## 6. Tailscale on the VM, with the same address

The phones have the app installed from your current address and are signed in with a cookie from it. If the VM takes over **the same address**, nothing changes for anyone: no reinstall, no new sign-in, no change in the Google OAuth redirect URIs.

1. **On the laptop** (PowerShell): `tailscale funnel reset` (stops publishing the laptop).
2. In the Tailscale admin console (<https://login.tailscale.com/admin/machines>): **rename the laptop** (for example `laptop-old`) or remove it, so its name becomes free. If you keep the laptop in your tailnet, renaming is enough.
3. **On the VM**:

   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up --hostname=<the same name the laptop had>
   ```

   Open the login link it prints, in your browser, to add the VM to your tailnet.
4. Publish the app (the same command you used on the laptop):

   ```bash
   sudo tailscale funnel --bg 8000
   tailscale funnel status
   ```

Check: `tailscale funnel status` shows `https://<name>.<tailnet>.ts.net` pointing to `http://127.0.0.1:8000`, and that is the same address as your `PUBLIC_URL`. Open it on a phone: the app loads, you are still signed in, and **Sync now** works.

> If the name can't be reused (the VM comes up as `<name>-1`), use the new address instead: change `PUBLIC_URL` in `/opt/expense-tracker/.env`, add `<new address>/auth/google/callback` to the OAuth client's redirect URIs in Google Cloud, `sudo systemctl restart expense-tracker`, and reinstall the app on the phones. The old address stops working.

## 7. Check everything end to end

- Phone: open the app, sign in if asked, tap **Sync now**: new emails show up.
- `sudo journalctl -u expense-tracker -f` shows the sync every 20 minutes (`SYNC_INTERVAL_MINUTES`).
- Restart test: `sudo reboot`, wait a minute, open the app again. It must come back by itself (the service and Funnel both start at boot).
- Gmail: connected accounts keep working because their encrypted tokens travelled in the database and the key is in `.env`. While the Google app is in **Testing**, refresh tokens expire about every 7 days; the app marks the account "Reconnect" as before. That has nothing to do with the move.

## 8. Backups (do not skip)

A single VM disk can fail or you can delete the VM by mistake. The app already makes an **encrypted** copy of the database every day at 03:00 (Lima) and keeps 14 days on the VM; this step also sends it to Cloud Storage.

1. **Cloud Storage → Buckets → Create**: any unique name (for example `expense-tracker-backups-<random>`), location type **Region**, region **us-central1** (a free region), storage class **Standard**, **Enforce public access prevention** on, access control **Uniform**. Under *Data protection* leave soft delete as is. After it's created, open **Lifecycle → Add a rule → Delete object → Age 30 days**.
2. On the VM:

   ```bash
   sudo nano /etc/expense-tracker/backup.env      # replace the comment with: BACKUP_BUCKET=gs://<your bucket name>
   gcloud --version                               # if "command not found": sudo snap install google-cloud-cli --classic
   sudo systemctl start expense-tracker-backup.service
   sudo journalctl -u expense-tracker-backup -n 20 --no-pager
   gcloud storage ls gs://<your bucket name>/
   systemctl list-timers expense-tracker-backup.timer
   ```

Check: the log says "Backup written" and "Uploaded to gs://…", the bucket lists a `.tar.gz.enc` file, and the timer shows a next run. If the upload says permission denied, the VM was created without the **Storage → Read Write** scope: stop the VM, **Edit → Access scopes**, fix it, start it again.

**Restoring** (on a new VM, or after a mistake):

```bash
# new VM only: put the saved passphrase back
echo '<passphrase from your password manager>' | sudo tee /etc/expense-tracker/backup.pass >/dev/null
sudo chmod 600 /etc/expense-tracker/backup.pass
gcloud storage cp gs://<bucket>/<file>.tar.gz.enc /tmp/
sudo /opt/expense-tracker/deploy/restore.sh /tmp/<file>.tar.gz.enc
```

Try a restore once on purpose while nothing depends on it, so you know it works.

## 9. Retire the laptop

Keep the laptop's copy of the project and `.local\expense_tracker.db` for a week or two as an emergency copy (it is frozen at the day you moved). Then:

- Disable the Windows scheduled task that starts `scripts\start_server.cmd`, so it doesn't start a second, stale copy.
- Optional: leave the laptop in the tailnet (renamed) or remove it.

## Updating the app later

On the laptop: `powershell -ExecutionPolicy Bypass -File deploy\package.ps1` (code only: never touches secrets or data). Upload `expense-tracker-app.tar.gz` through the browser SSH window, then:

```bash
sudo bash /opt/expense-tracker/deploy/update.sh ~/expense-tracker-app.tar.gz
```

It takes a backup first, installs the code and restarts the app. The database is migrated by the app itself on start (`init_db`).

## Everyday commands (on the VM)

```bash
sudo systemctl status expense-tracker          # is it running
sudo journalctl -u expense-tracker -f          # live log (no email bodies or tokens)
sudo systemctl restart expense-tracker
tailscale funnel status                        # is the public address up
sudo /opt/expense-tracker/deploy/backup.sh     # backup right now
```

## Security notes

- Nothing is exposed except through Tailscale Funnel (HTTPS). The app listens on `127.0.0.1` only.
- The service runs as an unprivileged user and can write only to `.local/`. `.env` is `chmod 600`.
- Gmail tokens are Fernet-encrypted in the database; the key is in `.env` on the VM. Backups are AES-256 encrypted before they leave the VM.
- Google encrypts the VM disk at rest by default. Ubuntu installs security updates by itself (`unattended-upgrades`).
- The default Google network allows SSH (port 22) from anywhere; login is by key only. Optional hardening once Tailscale works: `sudo tailscale set --ssh`, then delete the `default-allow-ssh` firewall rule (VPC network → Firewall) and connect with `tailscale ssh`. Skip this if you prefer the browser SSH button.
- If you ever stop trusting the VM: delete it, then revoke the app's access at <https://myaccount.google.com/permissions> for each Gmail account.

## Going back to the laptop

Run `sudo /opt/expense-tracker/deploy/backup.sh` on the VM, download the newest file from the bucket (or use the laptop's old copy if nothing important happened since), restore it on the laptop, `sudo tailscale funnel reset` on the VM, and publish the laptop again (README section 4). Anything entered on the VM after your backup is lost.
