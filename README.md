# Expense Tracker (from bank emails)

[![tests](https://github.com/GRTV-21/expense-tracker/actions/workflows/tests.yml/badge.svg)](https://github.com/GRTV-21/expense-tracker/actions/workflows/tests.yml)

Nobody keeps up with logging expenses by hand, but Peruvian banks already send an email for every card purchase and transfer. This app reads those alerts from Gmail or Outlook (read-only, through OAuth), turns them into transactions, and shows spending per day, week and month, with a monthly budget and a forecast of whether you'll go over it. It's a phone app (PWA) in Spanish, running on a small cloud server, used every day by me and a few invited people.

| Home | Movements | Budget | Add expense | Dark mode |
|---|---|---|---|---|
| ![Home](docs/screenshots/home.png) | ![Movements](docs/screenshots/movements.png) | ![Budget](docs/screenshots/budget.png) | ![Add](docs/screenshots/add.png) | ![Dark](docs/screenshots/home-dark.png) |

*Screenshots use the synthetic test people (`app/testing/personas.py`), not real data. Remake them with `python scripts/take_screenshots.py`.*

**Highlights**

- **Email parsing that never guesses.** One parser per bank template (BCP, Interbank, Plin), written test-first from real emails with personal data masked. Spanish dates in several formats, `S/ 1,234.50` vs `1.234,50`, USD vs PEN. An email a parser can't read is flagged for review, never saved with a guessed amount.
- **Money done carefully.** Integer cents, never floats. USD is converted with the official daily rate from the Peruvian central bank (BCRP), stored once per purchase. Transfers between your own accounts, refunds and money received are kept out of spending.
- **Several people, several mailboxes.** Sign in with Google or Microsoft (personal accounts only, to avoid the "nOAuth" email-claim issue), an invite list, per-user data checks on every route, refresh tokens encrypted at rest, duplicate alerts merged per person.
- **Budget and forecast.** Pace, projected month-end total, the date you'll hit your limit, a safe amount per day, and per-category limits. Pure functions with unit tests.
- **Quick entry.** Type or say "ayer gasté 25 soles en menú, pagué con yape" and the form fills itself. Plain rules in Python, no AI service.
- **Tested like a product.** About 480 pytest tests, plus Playwright browser tests run as desktop Chrome, an Android phone and an iPhone (WebKit) against a world of five synthetic people with a fake mailbox that serves real bank layouts through the real sync. CI on GitHub Actions.
- **Runs on a free cloud VM.** Google Cloud e2-micro, systemd, Tailscale Funnel for HTTPS with no open ports, and encrypted daily backups ([DEPLOY.md](DEPLOY.md)).

**Stack:** Python 3.12, FastAPI, SQLModel/SQLite, Jinja2 with plain HTML and CSS (no frontend build), Gmail API, Microsoft Graph (MSAL), pytest, Playwright.

**How it was built:** I designed and directed it, and wrote it together with [Claude Code](https://claude.com/claude-code) as a pair programmer. [CLAUDE.md](CLAUDE.md) is the project brief and the log of every decision along the way.

## Status: Phase 1 + installable phone app (PWA) + budget (Phase 2)

What works:

- **Web app at `localhost:8000`** (Spanish UI): **several Gmail and Outlook/Hotmail mailboxes** feeding one dashboard.
- **Sign-in with Google or Microsoft for several people.** Only emails in `ALLOWED_EMAILS` get in, and each person sees only their own mailboxes and spending. The first email in the list is the owner. Microsoft sign-in takes personal accounts only (Hotmail, Outlook.com, Live), not work or school ones.
- **Phone app (PWA)**: installable from Chrome (Android) or Safari (iPhone), with a bottom menu and a quick "Agregar" page for cash expenses. Phones reach the laptop through a free HTTPS tunnel (section 4). Pages with data are never cached on the phone.
- **Budget and forecast** (card on Inicio; tab Presupuesto = the month in detail; "Configurar" = the form): a monthly total in soles plus optional limits per category ("sobres"), with a configurable start day (default the 1st). The Inicio card shows what's spent, the day of the period, the projected end total and, if the pace will reach the limit, the date and how many days before the period ends; it also says how much can be spent per day. Limits per category show progress (amber from 80%, red when over). It counts what the dashboard counts; a USD purchase waiting for its rate is left out and mentioned. The first 3 days of a period have no projection yet. Presupuesto shows the detail: a chart of the running total against the budget (with the even pace and the projection), six coloured tiles (spent, left, ahead/behind the even pace, average, close, limit date), a bar per day, and every limit either as a **panel** (ring + its own chart) or as a plain **list** (choose in Configurar → "Cómo ver los límites"), each with an X to remove it; categories without a limit are folded under "Sin límite". Inicio shows the two limits closest to their cap and the rest as one "Otras N categorías" row. Limits can be removed one by one ("Quitar") or the whole budget deleted from Configurar. The math lives in `app/budget/forecast.py` (pure functions, tests in `tests/test_forecast.py`); the screen's logic in `app/budget/service.py`.
- **Onboarding** per account: choose banks, see a real recent email next to what the app read from it, confirm, and import 30–90 days of history.
- **Dashboard**: today / this week / this month, spending per day (last 14 days, with the average), by category and the latest movements. Totals are in soles.
- **Dollars → soles**: each USD purchase is converted with the BCRP's interbank rate for its day, saved once, and shown as "S/ 1,412.69 (US$ 409.00)". If the BCRP can't be reached, the purchase waits ("sin TC") and is converted on the next sync.
- **Look**: follows the "Gastos UI móvil" design (green on light grey-green, rounded cards, bottom menu on phones, the same style with a top menu on computers). **Dark mode** follows the phone, or is forced per device in Ajustes → Apariencia.
- **Movements**: list per month grouped by day, a month switcher (‹ Oct · Noviembre · Dic ›), one button per bank or payment method (round icon from `app/web/static/banks/`, else a monogram) that filters the list, and a card above the list with what's selected: spending, number of movements, share of the month, the cards used (per bank) and how many movements don't count. Search, filters (purchases, to people, excluded), detail screen to change the category (and "always categorize <merchant> as…"), exclude from totals and add notes, plus an **Agregar** screen for cash and other manual entries (soles or dollars). Saving with a field missing lists what's missing and marks it in red, keeping what was typed.
- **Quick entry** (a mic button and a "?" next to the amount on **Agregar**; the "?" explains it in one line, on hover or tap): tap the mic, then type or say one phrase, like "Ayer gasté 25 soles en menú, pagué en efectivo", and the form fills itself: amount and currency, what, category, how you paid, date and time. Four chips (Cuándo, Monto, En qué, Pago) fill in as you write; a missing one is dashed and offers tappable options (Hoy / Ayer…, Efectivo / Yape…), which add words to the phrase. You always review and tap **Guardar gasto**; nothing saves by itself, and a field you edit by hand isn't overwritten unless you change what you said about it. It understands "25 soles", "S/ 25.50", "veinticinco", "20 lucas" (a luca is a sol), "2 gambas" (a gamba is S/ 100), "10 dólares", "ayer", "anteayer", "el sábado", "el 15 de noviembre", "hace 3 días", "a las 8 de la noche", "hoy a las 2"; a category you saved with "Siempre categorizar" wins over the built-in words. The rules are plain Python (`app/normalize/quick_entry.py`, tests in `tests/test_quick_entry.py`); no AI service, nothing leaves the laptop except the phrase to your own app. **Voice**: the mic button appears in Chrome (Android, computer). On iPhone, and in an app added to the iPhone home screen, Safari doesn't offer speech recognition to web apps: use the **microphone on the keyboard** (dictation works in any text field, including this one).
- **Income** (Agregar → Ingreso, or say "me pagaron 200 soles de mi tío"): money received is listed with a green "+", has an "Ingresos" filter and is never counted as spending or in the budget. An income can be **linked to an expense it pays back** (a friend's share of a dinner you paid): under "¿Es una devolución?" when adding it, or later from the income's or the expense's detail. The income stays listed as "+ S/ 100" with "Devolución de <gasto>" under it; the expense shows "Te devolvieron S/ 100" and counts only your share in totals, charts and the budget, on its own day. The form order is: two tabs at the top (GASTO | INGRESO, the chosen one underlined), the amount with an S/ / US$ button (plus a "Cambiar a dólares" link), date and time (chips Hoy / Ayer / Anteayer / Otra fecha plus a time box), category (a grid of tiles with an icon each), payment method, and an optional detail.
- **Your data** (Ajustes): download every movement as CSV (Excel-friendly), or **delete my account**: revokes Google access and deletes the person's movements, Gmail accounts, rules and names, after typing ELIMINAR.
- **Background sync** every 20 minutes plus a "Sincronizar ahora" button. The same alert in two inboxes of one person is saved once; two people who share a card each keep their copy. Emails that can't be read are listed under "Revisar".
- An expired Google sign-in (every ~7 days in Testing mode) shows a "Reconectar" button. **Volver a buscar** (Ajustes, in each account's block) reads the last 7, 30 or 90 days of that mailbox again, for anything missing after an outage; nothing is saved twice. "Desconectar" deletes the stored access (and optionally the data).
- Parsers: **BCP debit card purchases** (including Plin charged to the card), **Interbank card purchases** (credit and debit, PEN and USD) and **Interbank Plin receipts**. Transfers to your own accounts aren't counted as spending (each person sets their names on the Accounts page; `OWN_ACCOUNT_NAMES` in `.env` seeds the owner's).

Not yet: the daily summary at 23:59 (rest of Phase 2), and installments per cuota (purchases in cuotas count in full on the purchase day).

## 1. Install

Needs Python 3.12+. From this folder, in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
```

## 2. Google Cloud setup (one time)

Do these in the browser while signed in with your Gmail account.

1. **Create a project.** Go to <https://console.cloud.google.com/projectcreate>, name it e.g. `expense-tracker`, and create it. Make sure it's selected in the top bar.
2. **Enable the Gmail API.** Go to <https://console.cloud.google.com/apis/library/gmail.googleapis.com> and click **Enable**.
3. **Set up the consent screen.** Go to <https://console.cloud.google.com/auth/overview> and click **Get started**.
   - App name: `Expense Tracker`. Support email: your Gmail.
   - Audience: **External**.
   - Contact email: your Gmail. Accept the policy and **Create**.
4. **Add test users.** In **Audience**, leave publishing status as **Testing** and, under **Test users**, add every Gmail address that will sign in or be connected (yours and the people you invite).
5. **Create the OAuth client.** In **Clients**, click **Create client**:
   - Application type: **Web application**.
   - Authorized redirect URIs:
     - `http://localhost:8080/` (Phase 0 script)
     - `http://localhost:8000/auth/google/callback` (web app on the laptop)
     - `<PUBLIC_URL>/auth/google/callback` (web app from phones; see section 4)
   - Create, then copy the **Client ID** and **Client secret**.
6. **Fill in `.env`.** Paste them into `.env` (already created next to this README, with `TOKEN_ENCRYPTION_KEY` generated):
   ```
   GOOGLE_CLIENT_ID=...apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=...
   ALLOWED_EMAILS=you@gmail.com, partner@gmail.com
   ```
   If `.env` is missing, copy `.env.example` and generate a key with
   `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.

Notes:

- The first sign-in shows "Google hasn't verified this app". That's expected for a personal app in Testing mode: click **Continue**.
- In Testing mode Google expires the sign-in after about **7 days**. The script notices and opens the browser again.
- The app only asks for `gmail.readonly`. It can't send, delete or change emails.

## 2b. Microsoft setup for Hotmail / Outlook (one time, optional)

Only needed if someone signs in or reads alerts with Hotmail, Outlook.com or Live. Google keeps working without it.

1. **Open the app registrations.** Go to <https://entra.microsoft.com> and sign in with your personal Microsoft account (Hotmail/Outlook). Open **App registrations** (under Applications).
   - If it says you have no directory or no access, create a free Azure account at <https://azure.microsoft.com/free> with the same Microsoft account (it asks for a card; registering an app is free), then come back.
2. **New registration:**
   - Name: `Mis gastos`.
   - Supported account types: **Personal Microsoft accounts only**.
   - Redirect URI: platform **Web**, `http://localhost:8000/auth/microsoft/callback`.
   - **Register**. Copy the **Application (client) ID**.
3. **Phone address.** In **Authentication**, under Web, **Add URI**: `<PUBLIC_URL>/auth/microsoft/callback`. Save.
4. **Secret.** In **Certificates & secrets → Client secrets → New client secret** (24 months). Copy the **Value** right away (not the Secret ID; the value is shown only once). Put a reminder before it expires.
5. **Permissions.** In **API permissions → Add a permission → Microsoft Graph → Delegated permissions**, add `Mail.Read`, `email`, `offline_access`, `openid` and `profile`. No admin consent is needed for personal accounts.
6. **Fill in `.env`** and restart the app:
   ```
   MICROSOFT_CLIENT_ID=...
   MICROSOFT_CLIENT_SECRET=...
   ALLOWED_EMAILS=you@gmail.com, partner@hotmail.com
   ```

Notes:

- There's no "test users" list on Microsoft's side: `ALLOWED_EMAILS` decides who gets in.
- Microsoft may show the app as unverified on its permission screen. That's expected for a personal app.
- The app only asks for `Mail.Read`: it can't send, delete or change emails. Access lasts while the app is used at least every ~90 days; changing the Microsoft password also ends it ("Reconectar" fixes both).
- Microsoft has no way for the app to give the permission back. After **Desconectar**, remove it at <https://account.live.com/consent/Manage>.

## 3. Run the web app

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

(Calling the venv's `python.exe` directly avoids `Activate.ps1`, which Windows blocks by default with "running scripts is disabled on this system".)

Open <http://localhost:8000>, sign in with **Entrar con Google** (only your email is asked for), then click **Conectar con Google**, pick your Gmail account, choose your banks and confirm the sample emails. The first import takes a few seconds; refresh the page. Use **Cuentas → Conectar otra cuenta de Gmail** for more accounts.

It must run on port **8000**: that's the redirect URI registered in Google Cloud. Data is stored in `.local/expense_tracker.db` (git-ignored). Settings in `.env`: `SYNC_INTERVAL_MINUTES` (default 20, `0` turns it off), `DATABASE_URL` (optional).

## 4. Use it from phones

The laptop is the server. A tunnel gives it a public HTTPS address so phones can reach it from anywhere; the app itself still listens only on `127.0.0.1:8000`.

1. **Tunnel** (pick one, both free):
   - **Tailscale Funnel** (recommended): install Tailscale on the laptop only, enable HTTPS and Funnel in the admin console, then run `tailscale funnel --bg 8000`. It runs as a Windows service, so it comes back after a restart. Address: `https://<laptop>.<tailnet>.ts.net`.
   - **ngrok**: free account, `ngrok config add-authtoken <token>`, then `ngrok http 8000 --url=<your free dev domain>`. Free domains show a one-time warning page to each visitor.
2. Put the address in `.env` as `PUBLIC_URL` and add `<PUBLIC_URL>/auth/google/callback` to the OAuth client's redirect URIs.
3. Install on the phone: **Android**, open the address in Chrome, menu, **Instalar app**. **iPhone**, open it in Safari, Share, **Agregar a inicio**.
4. Keep the laptop available: no sleep while plugged in, and start the app at sign-in with `scripts\start_server.cmd` (Task Scheduler). Logs go to `.local\server.log`.

**Laptop off?** The same app can run 24/7 on a free Google Cloud VM, with encrypted daily backups: see [DEPLOY.md](DEPLOY.md) (scripts in `deploy/`).

Icons are drawn by `scripts/make_icons.py` (standard library only).

## 5. Tests

```powershell
pytest                       # unit and server tests (fast)
```

**Browser tests (Playwright).** One time:

```powershell
pip install -e ".[dev,e2e]"
```

```powershell
python -m playwright install chromium webkit
```

Then:

```powershell
pytest -m e2e
```

```powershell
pytest -m e2e --device "Pixel 7"
```

```powershell
pytest -m e2e --browser webkit --device "iPhone 14"
```

Add `--headed` to watch the browser. They run against `app/testing/server.py`: its own throwaway database, **five synthetic people** (`app/testing/personas.py`: ana, bruno, carla, diego, elena, each covering different cases) and a **fake mailbox** that serves bank alerts in the real layouts (`app/testing/fake_mail.py`), imported by the real sync and parsers. No Google, no Microsoft, no real accounts, no secrets. A test-only sign-in (`/__e2e__/login/<name>`) exists only in that server and only answers this machine; the real app (`app.main`) never loads it (`tests/test_e2e_isolation.py` checks that). To click around the synthetic world yourself:

```powershell
uvicorn app.testing.server:app --port 8765
```

then open `http://localhost:8765/__e2e__/login/ana`.

**CI:** `.github/workflows/tests.yml` runs the unit tests and the browser tests (desktop, Android, iPhone) on every push once the project is on GitHub.

## 6. Phase 0 script (still works)

```powershell
python -m scripts.prototype_fetch
```

Prints a table and writes `transactions.csv` without the database. Options: `--days 90`, `--reauth`, `--save-raw` (keep raw emails in `fixtures/private/`, git-ignored, for building new parsers), `--query "from:notificacionesbcp.com.pe"` to look for other templates.

## Privacy

- Secrets live in `.env`. Google and Microsoft tokens are encrypted (Fernet, key in `.env`) in `.local/` and the database. All are git-ignored.
- The database keeps only parsed fields, sender and subject: no email bodies.
- Only the last 4 digits of cards and accounts are kept.
- Signing in to the app only reads your email address from Google or Microsoft; no token is kept for it. The session cookie is signed with a key in `.local/session_secret` and lasts 90 days.
- Only invited emails (`ALLOWED_EMAILS`) can sign in. Removing an email locks that person out on their next request.
- Anyone can delete their account and data from Ajustes. It doesn't take them off `ALLOWED_EMAILS`: signing in again starts from zero.
- Email bodies are not stored or printed unless you use `--save-raw` / `DEBUG_KEEP_RAW=true`.
- Quick entry sends the typed phrase only to your own app (POST, so it isn't in access-log URLs) and doesn't store it. The mic button uses the browser's speech recognition; in Chrome that audio is processed by Google. Dictating with the iPhone keyboard goes through Apple instead. Typing sends nothing to third parties.

## Layout

```
app/
  main.py                FastAPI app + background sync loop
  config.py              settings from .env, Lima timezone
  db.py, models.py       SQLite tables (money in cents, datetimes stored as UTC)
  banks.py               bank email templates offered in onboarding
  categorize.py          categories and "always categorize" merchant rules
  reports.py             dashboard totals (Lima days, in soles), movements grouped by day
  users.py               download someone's data (CSV) or delete all of it
  fx.py                  USD -> PEN with the BCRP daily rate
  auth/google.py         Google OAuth (script and web flows, app sign-in), encrypted tokens
  auth/microsoft.py      Microsoft sign-in (personal accounts) and Outlook access (MSAL, encrypted cache)
  ingest/                gmail_client.py, outlook_client.py (Microsoft Graph), sync.py, runner.py
  parsers/               base.py (helpers), bcp.py, interbank.py, plin.py, registry.py
  normalize/             dates.py, money.py, merchants.py, categories.py, transfers.py, quick_entry.py (Spanish phrase -> expense)
  web/                   routes.py, auth.py (sign-in, invite list), strings.py (all UI text),
                         templates/, static/ (style, PWA manifest, service worker, icons)
scripts/prototype_fetch.py   Phase 0 script
scripts/start_server.cmd     start the app (for Windows auto-start)
deploy/                      cloud VM setup: systemd units, backup/restore, packaging (see DEPLOY.md)
scripts/make_icons.py        draw the app icons
scripts/make_bank_icons.py   round bank icons from the logos in static/banks/originales/
scripts/take_screenshots.py   README screenshots from the synthetic test people
docs/screenshots/            those screenshots
app/testing/              end-to-end test server, five synthetic people, fake mailbox (never used by app.main)
tests/                   parsers, dates, money, merchants, sync, reports, exchange rates, web pages, sign-in
tests/e2e/               browser tests (Playwright), `pytest -m e2e`
.github/workflows/       CI: unit + browser tests
```

## License and trademarks

Copyright (c) 2026 GRTV-21. All rights reserved. The code is public so it can be read and reviewed; it is not licensed for reuse.

Bank names and logos (BCP, Interbank, BBVA, Scotiabank, BanBif, Yape, Plin) are trademarks of their owners and appear only to label the user's own transactions. This project is not affiliated with any bank.
