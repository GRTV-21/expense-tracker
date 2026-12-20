# Project Context: Automatic Expense Tracker from Bank Emails

> **For Claude Code:** This is the full context for a new project. Read all of it before writing code. Save it in the repo root as `CLAUDE.md` so it stays loaded across sessions. Start with **Phase 0** (section 12). Ask before making major architecture changes. Anything marked **TBD** is still undecided. Ask the owner or leave a clear placeholder. Don't guess.

---

## 1. Owner and setting

- **Owner:** Gustavo, based in **Lima, Peru**. He's building this personal side project to learn and to use himself, and may turn it into a product later.
- **Working language:** code, comments, commits and docs in **English**. The bank emails being parsed are in **Spanish**.
- **Timezone:** `America/Lima` (UTC−5, no daylight saving). Every "per day" calculation uses Lima time.
- **Currencies:** mainly **PEN (S/)**, sometimes **USD (US$ / $)**. Never add PEN and USD together without converting first.
- **Email provider:** **Gmail** (one or more accounts). Outlook is a later phase.
- **Development machine:** Gustavo's laptop. The app runs locally first.

---

## 2. The problem and the idea

Nobody keeps up with logging expenses by hand. Peruvian banks already send an email for each card purchase or transfer. The app:

1. Connects to the user's Gmail account(s) with **"Sign in with Google"** (OAuth, **read-only**). It never asks for an email password.
2. Lets the user pick their banks and **confirm a real sample email** from each one, so the app learns exactly which emails to track.
3. Reads those notification emails automatically, pulling out amount, currency, merchant, date/time, card or account, and operation number.
4. Shows **spending per day, week and month**, by card and by category, with no manual input.
5. Lets the user set a **budget** and **forecasts** whether they'll go over it at their current pace ("At this pace you'll hit your limit on the 24th" / "You're on track, you'll end the month around S/ 1,850 of S/ 2,500").
6. Later: categorization with AI/ML, smarter forecasts, Telegram or WhatsApp alerts, a mobile app.

---

## 3. Main user flow (onboarding)

1. **Sign in with Google.** The user picks a Gmail account and grants read-only access (`gmail.readonly`).
2. **Add more accounts (optional).** "Connect another Gmail." Each account is linked separately and everything feeds into one dashboard. People often get alerts for different cards at different email addresses.
3. **Choose banks.** A list of Peruvian banks and wallets: BCP, Interbank, BBVA, Scotiabank, Plin, Yape, etc. There's also a "Scan all" option that looks for any known bank sender.
4. **Confirm sample emails.** For each bank chosen, the app searches the inbox and shows **a real recent email** it found, with the parsed result next to it: "We found this. Is it your purchase notification? Amount S/ 4.00 at Tambo on Nov 18." The user confirms or rejects it.
   - Why: the same bank can send different templates (debit vs credit, purchase vs transfer), and formats can vary between users.
   - A confirmed email saves a **tracking rule**: sender address, subject pattern and parser ID.
5. **Set a budget (optional).** Monthly amount in PEN, start day of the period (default: the 1st), optionally per category.
6. **Backfill.** Import the last 30–90 days so the dashboard has history from day one.
7. **Ongoing.** Check for new emails every 15–30 minutes. Send a **daily summary at 23:59 Lima time**.

---

## 4. Real sample emails (confirmed by the owner)

These come from screenshots of real emails. Use them as **test fixtures**. The raw HTML may differ from the visible text below. Once Gmail access works, save the real raw emails as fixtures (with personal data masked) and update the tests.

### 4.1 BCP: debit card purchase

- **Sender display name:** "BCP Notificaciones" (truncated as "BCP Not…" in the screenshot)
- **Sender address:** `notificaciones@notificacionesbcp.com.pe` (confirmed 2026-11-23).
- **Subject:** `Realizaste un consumo con tu Tarjeta de Débito BCP`.
- **Visible body (transcribed):**

```
Hola Juan Prueba,

Realizaste un consumo de S/ 4.00 con tu Tarjeta de Débito BCP en IZI*TAMBO DELCA*0010392.

Por tu seguridad, te enviamos los datos de tu operación.

Monto
Total del consumo                S/ 4.00

Datos de la operación
Operación realizada              Consumo Tarjeta de Débito
Fecha y hora                     18 de noviembre de 2026 - 08:16 PM
Número de Tarjeta de Débito      ************4321
Empresa                          IZI*TAMBO DELCA*0010392
Número de operación              111222

[Banner: "¡Tú decides qué te avisa!" — BCP lets users set the minimum amount that triggers an alert]
```

- **Expected parsed result:**

```json
{
  "source": "BCP",
  "type": "debit_card_purchase",
  "amount": 4.00,
  "currency": "PEN",
  "merchant_raw": "IZI*TAMBO DELCA*0010392",
  "merchant": "Tambo",
  "payment_processor": "Izipay",
  "occurred_at": "2026-11-18T20:16:00-05:00",
  "instrument": "Debit card ****4321",
  "operation_id": "111222",
  "category": "Convenience store"
}
```

- **Notes:**
  - Date format: `DD de <full Spanish month> de YYYY - hh:mm AM/PM`.
  - The `IZI*` prefix means Izipay (payment processor). Strip it, along with store codes like `*0010392`, to get a clean merchant name.
  - Other likely BCP templates (unconfirmed, expect them): credit card purchase, online purchase, transfer, Yape (Yape belongs to BCP), cash withdrawal.

### 4.2 Plin: payment (Interbank)

- **Header:** "Constancia de Pago Plin"
- **Sender address:** `servicioalcliente@netinterbank.com.pe`. **Subject:** `Constancia de Pago Plin`.
- **Bank:** Interbank (confirmed 2026-11-23). Real emails show the account as just "Cuenta Simple", with no digits.
- `Destino` is `Plin` or `Yape`. The owner sends Plin → his own Yape; those receipts name him as `Destinatario`.
- **Visible body (transcribed, account number masked):**

```
Constancia de Pago Plin
Te enviamos el detalle de tu operación

Código de operación     00112233
Fecha y hora            16 Nov 2026 01:41 AM
Cuenta cargo            Cuenta Simple Soles ***8765
Destinatario            MARIA FICTICIA LOPEZ
Destino                 Plin
Monto y moneda          S/ 23.90
```

- **Expected parsed result:**

```json
{
  "source": "Plin (Interbank?)",
  "type": "p2p_transfer_out",
  "amount": 23.90,
  "currency": "PEN",
  "merchant": "MARIA FICTICIA LOPEZ",
  "counterparty_type": "person",
  "occurred_at": "2026-11-16T01:41:00-05:00",
  "instrument": "Cuenta Simple Soles ****8765",
  "operation_id": "00112233",
  "category": "Transfers / Plin"
}
```

- **Notes:**
  - Date format: `DD <abbreviated month, 3 letters> YYYY hh:mm AM/PM`. This is a **different format from BCP**, so date parsing must handle both (Spanish full and abbreviated month names, with or without "de" and "-").
  - The layout is label-on-one-line, value-on-the-next. BCP uses label and value in two columns. Parse the HTML (or text with label anchors), not fixed positions.
  - Payments to people are their own kind of transaction. Show them separately from purchases at businesses.

### 4.3 Interbank: card purchase (confirmed from real emails, 2026-11-23)

- **Sender:** `servicioalcliente@netinterbank.com.pe`. **Subject:** `<First name>, realizaste un consumo con tu Tarjeta Interbank`.
- **Visible body:**

```
Juan, realizaste un consumo con tu Tarjeta Interbank Visa Clásica
Conoce el detalle:
Tarjeta: ****2468
Comercio: DBS CC PLAZA NORTE
Monto: S/. 35.70
Fecha: 21/11/2026
Hora: 06:09 PM
```

- Amount can be `S/. 35.70` or `$ 409.00` (USD). Date is numeric `DD/MM/YYYY`, time on its own line. **No operation number.**
- The product after "Tarjeta Interbank" tells the card type: `Visa Débito Clásica` is debit; `Visa Clásica` is treated as credit.
- Masked fixture: `tests/fixtures/interbank_card_purchase.html`.

### 4.4 BCP: Plin paid with the debit card

- Same template as 4.1, but `Empresa` reads `PLIN-<RECIPIENT NAME>`. It's a payment to a person, not a purchase.

### 4.5 Masking rules for fixtures

- Only the **last 4 digits** of any card or account number may be stored or committed.
- Replace real names with fake ones in committed fixtures. Keep real raw emails only in a git-ignored `fixtures/private/` folder.

---

## 5. Proposed tech stack (open to change; confirm with the owner)

Goal: simple, local-first, easy for one person to maintain, and a path to a hosted product later.

| Layer | Proposal | Why |
|---|---|---|
| Language | **Python 3.12+** | Best Gmail API libraries; easy to parse and script |
| Gmail | `google-api-python-client`, `google-auth`, `google-auth-oauthlib` | Official libraries |
| Web backend | **FastAPI** | Lightweight; easy to add OAuth callback routes |
| Database | **SQLite** via **SQLModel** (or SQLAlchemy) | Zero setup; switch to Postgres later if needed |
| HTML parsing | `beautifulsoup4` + `lxml` | Bank emails are HTML |
| Dates | `zoneinfo` + custom Spanish month mapping (or `dateparser`) | Lima timezone and Spanish dates |
| Scheduler | `APScheduler` inside the app, or cron | Checking for emails and the daily summary |
| Frontend (Phase 1) | Server-rendered Jinja2 + **HTMX** + **Chart.js** | No separate frontend build at first |
| Frontend (later) | React/Next.js or a PWA | When moving to mobile |
| Secrets | `.env` + `python-dotenv`; tokens encrypted with `cryptography` (Fernet) | Never store plaintext tokens |
| Tests | `pytest` with email fixtures | Each parser must pass its fixtures |
| Optional AI fallback | Claude API, for emails no parser recognizes | Pulls out fields as JSON; the result is checked before saving |

---

## 6. Architecture

```
┌──────────────┐   OAuth (read-only)   ┌─────────────┐
│  Browser UI  │ ───────────────────▶ │   Google    │
│ (dashboard)  │ ◀─── tokens ──────── │   OAuth     │
└──────┬───────┘                       └─────────────┘
       │
┌──────▼──────────────────────────────────────────────┐
│ FastAPI app                                         │
│  ├─ auth/       Google OAuth, multiple accounts     │
│  ├─ ingest/     Gmail fetcher (query + history API) │
│  ├─ parsers/    one parser per bank/template        │
│  │    ├─ base.py      (interface, shared helpers)   │
│  │    ├─ bcp.py                                     │
│  │    ├─ plin.py                                    │
│  │    └─ llm_fallback.py (optional)                 │
│  ├─ normalize/  merchant cleanup, categories        │
│  ├─ budget/     budgets + forecast                  │
│  ├─ notify/     daily summary (email/Telegram later)│
│  └─ web/        routes + templates                  │
└──────┬──────────────────────────────────────────────┘
       │
┌──────▼──────┐
│   SQLite    │
└─────────────┘
```

**Parser interface (proposal):**

```python
class BankParser(Protocol):
    id: str                      # "bcp_debit_purchase"
    source: str                  # "BCP"
    def matches(self, msg: RawEmail) -> bool: ...     # sender/subject/body check
    def parse(self, msg: RawEmail) -> ParsedTransaction | None: ...
```

- Parsers are registered in a registry. For each email, run the first parser that matches.
- If no parser matches an email from a known bank sender, save it as `unparsed` so a new parser can be written (and optionally try the AI fallback).
- A parser must **never silently guess an amount**. If parsing fails, flag the email for review.

---

## 7. Data model (first draft)

```
User                (id, display_name, timezone='America/Lima', created_at)
EmailAccount        (id, user_id, email, provider='gmail', encrypted_refresh_token,
                     last_history_id, last_synced_at, status)
TrackingRule        (id, user_id, email_account_id, source, sender_address,
                     subject_pattern, parser_id, confirmed_at, enabled)
RawEmail            (id, email_account_id, gmail_message_id UNIQUE, sender, subject,
                     received_at, parse_status[parsed|unparsed|ignored|error], parser_id)
Transaction         (id, user_id, raw_email_id NULL, source, type, amount (Decimal),
                     currency, merchant_raw, merchant, category_id, instrument_label,
                     instrument_last4, operation_id, occurred_at (tz-aware),
                     is_manual, is_excluded, notes, created_at)
                     UNIQUE(source, operation_id, amount, occurred_at)  -- avoids duplicates
Category            (id, user_id NULL for defaults, name, icon, parent_id)
MerchantRule        (id, user_id, pattern, merchant_clean, category_id)  -- "IZI*TAMBO%" → Tambo / Convenience store
Budget              (id, user_id, period='monthly', amount, currency, start_day, category_id NULL)
DailySummary        (id, user_id, date, total_pen, total_usd, tx_count, sent_at)
```

- Store money as `Decimal` (or integer cents). **Never as float.**
- `type` values: `card_purchase`, `debit_card_purchase`, `credit_card_purchase`, `online_purchase`, `p2p_transfer_out`, `p2p_transfer_in`, `own_account_transfer`, `cash_withdrawal`, `refund`, `reversal`, `fee`, `manual`.
- Exclude **transfers between the user's own accounts** from spending totals, or they get counted twice.

---

## 8. Gmail integration details

- **Scope:** only `https://www.googleapis.com/auth/gmail.readonly`. Never request send or modify scopes.
- **Google Cloud setup (one time, owner does it with Claude Code's help):**
  1. Create a Google Cloud project.
  2. Enable the Gmail API.
  3. Set up the OAuth consent screen: **External** user type, **Testing** publishing status, and add the owner's Gmail address(es) as **test users**.
  4. Create an OAuth Client ID (type "Web application" for FastAPI, redirect URI `http://localhost:8000/auth/google/callback`).
  5. Put the client ID and secret in `.env`. Never commit them.
- **Testing mode limits:** up to 100 test users. **Refresh tokens expire after about 7 days** for External apps in Testing status. The app must catch an expired token, mark the account `needs_reauth`, and show a "Reconnect" button. Publishing for real users later needs Google verification, and `gmail.readonly` is a **restricted scope**, so that requires a security assessment. That's fine for now: this is a personal/local app.
- **Fetching strategy:**
  - **Backfill:** `users.messages.list` with a query built from the tracking rules, e.g. `from:(<sender1> OR <sender2>) after:<epoch>`, then `users.messages.get(format='full')` for each message.
  - **Incremental:** save `historyId` and use `users.history.list` (fall back to a query by date if the history is too old). Check every 15–30 minutes.
  - **Push (later):** Gmail `watch` + Google Pub/Sub for close to real-time updates.
- **Decoding:** handle multipart MIME and base64url. Prefer `text/html` and parse with BeautifulSoup, using `text/plain` as a fallback. Normalize whitespace and non-breaking spaces.
- **Duplicate protection:** `gmail_message_id` is unique per account, and `(source, operation_id, amount, occurred_at)` is unique per transaction. The same alert can reach two connected inboxes.

---

## 9. Parsing and normalization rules

- **Amounts:** handle `S/ 4.00`, `S/4.00`, `S/ 1,234.50`, `US$ 12.00`, `$ 12.00`. Peruvian banks usually use comma thousands and dot decimals. Write tests for both styles in case a template uses `1.234,50`.
- **Currency:** `S/` → PEN; `US$` / `$` / `USD` → USD.
- **Spanish months:** enero, febrero, marzo, abril, mayo, junio, julio, agosto, septiembre/setiembre (Peru often uses **"setiembre"**), octubre, noviembre, diciembre, plus 3-letter abbreviations (`Ene, Feb, Mar, Abr, May, Jun, Jul, Ago, Set/Sep, Oct, Nov, Dic`), any capitalization.
- **Times:** `08:16 PM`, `01:41 AM`, possibly `p. m.` / `a. m.` / 24h. Times are in Lima local time.
- **Merchant cleanup (MerchantRule table plus defaults):**
  - Strip processor prefixes: `IZI*` (Izipay), `NIUBIZ*`, `CULQI*`, `MP*` (Mercado Pago), `PAYU*`, `DLC*` etc.
  - Strip trailing store codes or IDs (`*0010392`, long digit runs).
  - Map known brands: TAMBO → Tambo, OXXO → Oxxo, RAPPI → Rappi, PEDIDOSYA → PedidosYa, UBER / UBER EATS, CABIFY, NETFLIX, SPOTIFY, WONG, PLAZA VEA, TOTTUS, METRO, INKAFARMA, MIFARMA, etc.
- **Default categories:** Food & groceries, Restaurants & delivery, Convenience stores, Transport (taxi/apps/fuel), Shopping & clothing, Subscriptions, Health & pharmacy, Entertainment, Bills & services, Transfers to people (Plin/Yape), Cash withdrawals, Other.
- **Categorization order:** user MerchantRule → default rules → (later) AI suggestion → "Other". If the user recategorizes a transaction, offer "Always categorize <merchant> as <category>?" and save a MerchantRule.

---

## 10. Budget and forecast logic

Start simple. ML comes later.

- **Period:** monthly by default, starting on a set day (salary day might be the 15th, for example).
- **Values:**
  - `spent` = total eligible spending in the period so far (PEN; convert USD at a stored rate, with the rate source **TBD**).
  - `days_elapsed`, `days_total`, `days_left`.
  - `daily_avg = spent / days_elapsed`.
  - `projected_total = spent + daily_avg * days_left`.
  - `safe_daily_spend = (budget − spent) / days_left`.
  - `limit_date` = the date when `spent + daily_avg * n ≥ budget` (if it falls inside the period).
- **Messages:**
  - On track: "At this pace you'll end the month at ~S/ X of S/ Y. You can spend ~S/ Z per day."
  - Over pace: "At this pace you'll reach your limit on <date>, <n> days before the period ends."
  - Over budget: "You've gone over your budget by S/ X."
- **Later improvements:** weight by day of week (weekends cost more), exclude one-time big purchases from the pace, a rolling 7-day average, then an ML model once there are several months of data.

---

## 11. Edge cases to handle

- Refunds and reversals (amounts subtracted; link to the original if possible).
- Declined or failed transactions (don't count them).
- USD purchases on PEN cards, and foreign merchants.
- Credit card **installments (cuotas)**: count the full purchase on the purchase date (default) or per installment (setting, **TBD**).
- Credit card **bill payments**: not new spending. Exclude them, or the purchases get counted twice.
- Transfers between the user's own accounts: exclude.
- Incoming transfers or Plin/Yape received: income, not spending.
- The same alert arriving in two connected inboxes: avoid duplicates.
- Banks changing their email templates: a parser fails → the email is flagged `unparsed` → the dashboard shows "1 email couldn't be read" with a link to review.
- Spending the app can't see: **cash**, Yape payments with no email, banks without email alerts. Add a quick **manual entry** form.
- Users must turn on email alerts for **every** card, with the minimum alert amount as low as possible (BCP lets users choose the minimum alert amount). Show this tip during onboarding.

---

## 12. Development phases and acceptance criteria

### Phase 0: Prototype (start here)

- Project skeleton, `.env.example`, `.gitignore` (excludes `.env`, `*.db`, `token*.json`, `fixtures/private/`).
- Google OAuth for **one** Gmail account (a local script flow is fine at this stage).
- Fetch the last 30 days of emails matching BCP and Plin senders (sender addresses TBD; until they're known, search by `"Realizaste un consumo"` and `"Constancia de Pago Plin"`).
- BCP debit purchase parser and Plin payment parser, with pytest fixtures from section 4.
- Print a table and export `transactions.csv`.
- ✅ **Done when:** running one command shows Gustavo's real transactions from the last 30 days with the correct amounts, dates, merchants, and no duplicates. Parser tests pass.

### Phase 1: Local web dashboard

- FastAPI app + SQLite + "Sign in with Google" button + **multiple Gmail accounts**.
- Onboarding: choose banks → confirm a sample email (show the email next to the parsed result) → save the TrackingRule.
- Background check every 15–30 minutes, plus a "Sync now" button.
- Dashboard: today's total, this week, this month; list of transactions; spending by day (bar chart), by category, by card; recategorize; manual entry; exclude a transaction.
- ✅ **Done when:** Gustavo can open `localhost:8000`, connect 2 Gmail accounts, confirm his banks, and see a daily spending chart with no manual work.

### Phase 2: Budget and forecast

- Budget setup, forecast calculations and messages from section 10, progress bar, safe daily spend.
- Daily summary at **23:59 Lima time** (shown in the dashboard first; delivery channel in Phase 3).
- ✅ **Done when:** the dashboard correctly shows the projected end-of-period total and the limit date, with unit tests for the forecast math.

### Phase 3: Smart features and reach

- AI fallback parser and AI-suggested categories (Claude API), with user confirmation.
- Daily summary sent by Telegram bot (simplest), email or WhatsApp.
- Gmail push notifications (Pub/Sub) for close to real-time updates.
- Outlook / Microsoft sign-in.
- More banks: BBVA, Interbank (cards), Scotiabank, Yape, etc.
- PWA / mobile app. Hosting. Google verification if it becomes a public product.

---

## 13. Security and privacy (do not compromise)

- **Never** ask for or store email passwords. OAuth only.
- Read-only Gmail scope only.
- Encrypt refresh tokens at rest. Keep the key in `.env`.
- Store only what's needed: parsed fields + message ID + sender + subject. Don't keep full email bodies after parsing unless `DEBUG_KEEP_RAW=true`, and only locally.
- Never store more than the last 4 digits of any card or account number.
- Never commit secrets, tokens, the database, or real emails. Check `.gitignore` before the first commit.
- Provide a "Disconnect account" action that removes its tokens and, optionally, its data.
- Logs must not contain email bodies, tokens or full account numbers.

---

## 14. Suggested repo structure

```
expense-tracker/
├─ CLAUDE.md                  ← this file
├─ README.md
├─ .env.example
├─ .gitignore
├─ pyproject.toml
├─ app/
│  ├─ main.py
│  ├─ config.py
│  ├─ db.py / models.py
│  ├─ auth/google.py
│  ├─ ingest/gmail_client.py, sync.py
│  ├─ parsers/base.py, registry.py, bcp.py, plin.py, llm_fallback.py
│  ├─ normalize/merchants.py, categories.py, dates.py, money.py
│  ├─ budget/forecast.py
│  ├─ notify/daily_summary.py
│  └─ web/routes.py, templates/, static/
├─ scripts/
│  └─ prototype_fetch.py      ← Phase 0 entry point
└─ tests/
   ├─ fixtures/ (masked)
   ├─ test_parsers_bcp.py
   ├─ test_parsers_plin.py
   ├─ test_dates_money.py
   └─ test_forecast.py
```

---

## 15. Open questions (ask Gustavo when relevant)

1. ~~Exact sender addresses and subject lines~~ Answered 2026-11-23, see section 4.
2. ~~Which bank sent the Plin email~~ Interbank.
3. Other banks or cards he uses. Known so far (real digits in CLAUDE.local.md): a BCP debit card, an Interbank credit and debit card, Plin (Interbank), Yape (own transfers from Plin). Does Yape send emails for payments made from Yape?
4. UI language: Spanish, English, or both? (Default to Spanish UI strings in one file so they can be translated later, unless he says otherwise.)
5. Budget period start day, and whether to count installments in full or per installment.
6. ~~USD → PEN conversion~~ Answered 2026-11-24: automatic daily rate from the BCRP (see decisions log).
7. Preferred channel for the daily summary (Telegram, email, WhatsApp).
8. Whether he's comfortable with Python + FastAPI, or prefers a JavaScript/TypeScript stack.

---

## 16. How Claude Code should work on this

- Work in small, testable steps. Get Phase 0 running against real data before building UI.
- Write the parser tests **first**, using the fixtures in section 4.
- Explain Google Cloud setup steps clearly, one at a time. The owner will do them in the browser.
- When a real email doesn't match the expected format, show the owner the masked text and ask before changing the parser.
- Keep dependencies minimal. Prefer readable code over clever code.
- After each phase, update `README.md` with how to run it and what works.

---

## 17. Decisions log

- **2026-11-21, Phase 0 skeleton built.** Python 3.12 + the proposed stack (no FastAPI/SQLite yet; they come in Phase 1).
- One Google OAuth client of type **Web application** serves both phases, with two redirect URIs: `http://localhost:8080/` (Phase 0 script, `InstalledAppFlow.run_local_server`) and `http://localhost:8000/auth/google/callback` (Phase 1).
- The Phase 0 token is Fernet-encrypted at `.local/gmail_token.enc`.
- Committed fixtures use fake names, fake operation numbers and fake last-4 digits.
- Category name is "Convenience stores" (the default category list), not "Convenience store" as in the 4.1 example JSON.
- ~~Plin `source` is "Plin" until the bank is confirmed~~ (superseded 2026-11-23: it's "Interbank"). Plin recipients are treated as people for now; Plin QR payments to businesses are unhandled until we see one.
- The BCP parser takes the amount from the "Total del consumo" row and requires the intro sentence's amount to match it; a mismatch is flagged as an error.
- Money: a lone `1.234` (one dot, three decimals) is rejected as ambiguous; `1,234` is read as thousands (Peruvian style).
- **2026-11-23, first run on real Gmail data.** 47 alerts in 30 days, all parsed after adding the Interbank card parser.
- Plin `source` is now "Interbank". The Gmail query is `from:(<BCP sender> OR <Interbank sender>) subject:("realizaste un consumo" OR "Constancia de Pago Plin")`; use `--query` to look for new templates.
- Own-account transfers: `OWN_ACCOUNT_NAMES` in `.env` (comma-separated, as banks print the name). A person-to-person transfer whose recipient matches exactly (ignoring case, accents, dots, spaces) becomes `own_account_transfer`, category "Own account transfers", `counterparty_type="self"`, and is left out of spending totals. Kept in `.env`, not the repo, because it's personal data.
- Merchant cleanup also strips leading store codes (`SB118 - `, `MFA465 `, `798 `) and `_`. Generic words (PANADERIA, POLLERIA, CHIFA, FARMACIA…) set a category but keep the merchant's own name.
- "Mediterraneo" is a restaurant and Betano goes under Entertainment (owner, 2026-11-23). "Benavides S" (BCP via Izipay) is unknown, so it stays "Other".
- **2026-11-23, owner feedback.** Card/account labels are just bank + last 4 (`BCP ****4321`, `Interbank ****2468`). Debit vs credit stays in `type` and is shown only in the details view. Don't ask the owner which card is which or whose it is.
- "Other" is the bucket for merchants the rules don't know. The owner will recategorize them in the app (Phase 1 recategorize + MerchantRule). Don't ask him about unknown merchants.
- **2026-11-23, Phase 1 built.** FastAPI + SQLModel/SQLite (`.local/expense_tracker.db`) + Jinja2 + Chart.js (CDN). Plain HTML forms instead of HTMX, to keep it simple. Spanish UI, all text in `app/web/strings.py`; data (categories, types) stays in English.
- Single local user (`DEFAULT_USER_ID = 1`) for now; tables already have `user_id`.
- Money is stored as integer cents (`amount_cents`); datetimes are stored as UTC and read back in Lima time (`UTCDateTime`).
- Sync uses a date query per TrackingRule (each rule has its own `last_synced_at`, 2-day overlap, already-seen message IDs skipped). Gmail's history API is left for later.
- Duplicates: `Transaction.dedupe_key` = source, operation number, amount, currency, minute (UTC), last 4 digits and raw merchant. The last three cover Interbank card alerts, which have no operation number.
- Spending totals include purchases and payments to people; they leave out excluded transactions, own-account transfers, money received, refunds and reversals. Weeks start on Monday.
- ~~The OAuth session cookie key is random per app start~~ (superseded 2026-11-24: it's kept in `.local/session_secret` so phones stay signed in for 90 days).
- **2026-11-24, phone app (PWA) + several people.** Goal: the owner and a few invited people (Android and iPhone) use it on their phones, for free, with the laptop as the server. A phone-only version was rejected because the owner may turn this into a product.
- App sign-in is Google with only `openid` + `userinfo.email` (no token kept), separate from connecting Gmail. Both use the same callback URL; the session remembers which flow started.
- Invite list: `ALLOWED_EMAILS` in `.env`. The first email is the owner and takes over user 1 (the data from before sign-in). Others get their own user. Every route checks that the signed-in user owns what it touches (404 otherwise).
- Own-account names moved from `.env` to `User.own_names` (edited on the Accounts page). `OWN_ACCOUNT_NAMES` only seeds the owner's once.
- `init_db` adds new nullable columns to existing tables (tiny migration, no Alembic yet).
- Phones reach the laptop through a tunnel set in `PUBLIC_URL` (Tailscale Funnel recommended: no warning page, starts with Windows; ngrok as backup). The OAuth redirect URI is chosen per request: localhost on the laptop, `PUBLIC_URL` through the tunnel.
- The service worker never caches pages with data, only CSS/icons and an offline page, and always tries the network first.
- **2026-11-24, USD → PEN.** Owner chose an automatic daily rate. Source: BCRP API, series PD04638PD (interbank, sell), free and official with history. A purchase uses the latest rate published on or before its date (weekends and holidays have none). Each USD transaction stores `fx_rate` and `pen_cents` once and is never recalculated. If the BCRP is down, the purchase stays unconverted (shown as "sin TC", kept out of the soles total and listed apart) and is retried after each sync, at most every 10 minutes.
- Totals are in soles (USD converted). A USD purchase shows soles first and the dollars in parentheses: "S/ 1,412.69 (US$ 409.00)", plus "TC 3.454" in the list.
- **2026-11-24, UI follows the owner's design** "Gastos UI móvil" (claude.ai artifact, 10 screens): Inter + Space Grotesk, green #0F6E5C on #F6F7F5, white rounded cards, bottom menu Inicio / Movimientos / + / Presupuesto / Ajustes on phones, the same look with a top menu on wide screens. ~~Light theme only, like the design.~~ (dark mode added 2026-11-25.) Not built yet from the design: ~~the budget card and Presupuesto screen~~ (built 2026-11-26), fixing an unreadable email in "Revisar", and ~~Outlook~~ (built 2026-11-28).
- The home chart is plain HTML/CSS bars for the last 14 days (no Chart.js). Category changes happen on the detail screen (chips), followed by "¿Siempre categorizar…?".
- App sign-in also asks for `userinfo.profile`, only to greet the person by first name.
- ~~**2026-11-24, filter by card.** Movimientos has a sideways-scrolling row of tiles, "Todas" plus one per card or account (`instrument_label`, or the payment method for manual entries): the month's spending, number of movements and share. Tapping a tile filters the list (`?card=`), and it combines with the type chips and the search. Not in the original design.~~ (superseded 2026-11-25)
- **2026-11-25, Movimientos redesign (owner feedback).**
  - Header: today's date above the title, like Inicio.
  - Month switcher: `‹ Oct · Noviembre · Dic ›`; no going into future months.
  - Card filter: compact buttons with a bank monogram in the bank's colors (not the real logos, which are trademarks) or an icon for manual payment methods. "Interbank ••2468" only when a bank has more than one card. Still `?card=`.
  - Summary card for what's selected: spending, movements, share of the month (a bar split by bank for "Todas"), and "N movimientos no suman al gasto" linking to Excluidos. This replaces "Total del mes (sin excluidos)".
- **2026-11-25, dark mode.** Replaces "light theme only". It follows the system unless Ajustes → Apariencia forces light or dark, saved per device in localStorage. All colors are tokens on `:root` in style.css; dark values live under `prefers-color-scheme` and `[data-theme="dark"]`. Text on accent buttons is dark in the dark theme (`--on-accent`).
- **2026-11-25, Agregar gasto errors.** The form validates in the browser (summary banner + red fields + message under each), and the server checks the same rules and re-renders with what was typed (status 400) instead of a redirect.
- **2026-11-25, delete my account.** In Ajustes, with a page that says what is and isn't deleted, a CSV download offered first, and typing ELIMINAR. It revokes each Google token, then deletes the person's transactions, email metadata, Gmail accounts, tracking rules, merchant rules and own categories (`app/users.py`). User 1 (owner) is emptied, not deleted. It refuses while a sync is running (`runner.paused()`). It doesn't touch `ALLOWED_EMAILS`. The CSV export prefixes cells starting with `= + - @` so spreadsheets don't run them as formulas.

- **2026-11-25, bank logos.** Replaces monograms where a file exists: `app/web/static/banks/<bank, lowercase letters and digits>.svg|png|webp|jpg` (bcp, interbank, bbva, scotiabank, banbif, yape, efectivo). Logos are from Wikimedia Commons and are trademarks of the banks; fine for a personal app, replace them if this becomes a product. A missing file falls back to the monogram/icon, so the owner can swap or add images without touching code (see `LEEME.txt` there). Logo badges are wide rounded pads (wordmarks are unreadable in a circle).
- **2026-11-25, owner feedback on Movimientos.**
  - One button per bank (round icon + bank name), not per card. A bank's cards (last 4, amount, movements) are listed inside the detail card when that bank is chosen. The URL param is now `?bank=`.
  - Removed today's date above the title and "Gastado en <mes>": both repeated what's already on screen.
  - Icons are circles. `scripts/make_bank_icons.py` builds them from the wordmarks in `static/banks/originales/`: the bank's color with its mark in white. Owner images must be square.
  - Idea for later: long-press a bank to pick one of its cards.
- **2026-11-26, Phase 2: budget and forecast (budget styles 1 + 2).** `Budget` table (user, category NULL = the monthly total, `amount_cents` in PEN, `start_day`); math in `app/budget/forecast.py` (pure), data in `app/budget/service.py`; screen `/budget`, card on Inicio. Decisions:
  - **Two styles together:** one monthly total with pace and forecast, plus optional per-category limits ("sobres"). The total may be left empty (then Inicio only invites to add one). Category limits do **not** have to add up to the total; if they exceed it the screen says so, as a note, not an error.
  - **Period:** starts on `start_day` (1-31, default 1; set on the Presupuesto screen) and is shared by the total and all limits. A start day past a short month's end means that month's last day (30 in February -> the 28th). Only the current period is shown; there's no budget history yet.
  - **What counts:** exactly `counts_as_spending` (same as the dashboard): purchases and payments to people count; excluded, own-account transfers, money received, refunds and reversals don't. Always in soles.
  - **USD without a rate yet:** left out of the numbers (same as the dashboard) and mentioned under the card ("Faltan convertir US$ X"). It's added once the rate arrives, so a projection can only be low, never inflated.
  - **Days:** `days_elapsed` counts today (a partial day whose spending is already counted); `days_left` is the days after today, so elapsed + left = the period's length ("Día 21 de 30", "Quedan 9 días"). Lima time everywhere.
  - **First days:** no projection while `days_elapsed < 3` (`MIN_DAYS_FOR_PACE`): one big purchase on day 1 would predict an absurd month. The card then shows "Recién empieza", the safe daily amount, and no marker. Already over the budget wins at any day.
  - **Statuses:** `early`, `on_track` (projected <= budget), `high_pace` (projected > budget: shows the limit date, rounded up to the day, and the days before the period ends), `at_limit` (spent == budget), `over`. `safe_daily` = (budget − spent) / days_left; on the last day it's the whole remainder.
  - **Category limits** turn amber from 80% and red when over; no per-category forecast yet.
  - **Installments (cuotas):** counted in full on the purchase day (the default in section 11). Emails don't say when a purchase is in cuotas, so there's no switch yet; the design's "Compra completa / Cada cuota" selector was left out on purpose.
  - **Screens (owner feedback, same day):** `/budget` is the month **in detail** (the same card as Inicio, a list with period/spent/left/average/projection/limit date, a bar per day of the period with a dashed line at the safe daily amount, every category limit with what's left, and the categories with spending but no limit). The form moved to `/budget/settings` ("Configurar", top right of Presupuesto; with no budget yet, Presupuesto invites to create one). Saving goes back to the detail. Category limits also appear on the Inicio card (the three closest to their limit) and, with no total, as their own card there.
  - **Removing:** each limit has a "Quitar" button in Configurar (`POST /budget/limits/<category_id>/remove`), and "Borrar todo el presupuesto" (`POST /budget/remove`, asks first). An emptied limit box still removes it on save.
  - **Presupuesto, round two (owner feedback):** the "Este periodo" list looked flat, so it became "Cómo va el mes": a running-total chart (`app/budget/charts.py`, pure, inline SVG: spent, even pace to the limit, dashed projection, limit line) over six tiles with coloured icons (green/amber/red by status): spent, left (or "te pasaste"), **ahead/behind the even pace** (`Forecast.ideal_spent` = budget × elapsed / total, `pace_diff`), average, close (margin or excess against the limit) and the limit date. The daily bars stay below.
  - **Category limits as a panel or a list:** a per-person setting, `User.budget_limits_view` ("panel" default, "list"), chosen in Configurar → "Cómo ver los límites". Panel = a card per limit with a ring (%), amounts, and its own little chart against its limit; list = the plain bars. The **sum of the limits is no longer shown** (it read as a total); the note in Configurar about limits adding up to more than the total stays. "Sin límite" is a collapsed block (categories with spending but no limit, plus "Poner un límite" → Configurar).
  - **The X:** each limit on Presupuesto has an X (removes the limit and stays there; flash says to go to Configurar to put it back). Same endpoint as "Quitar" in Configurar, with `next=budget`.
  - **Inicio:** with more than 3 limits it shows the two closest to their cap plus one "Otras N categorías" row (their spent and limits added up); with 3 or fewer it shows them all. The spending-by-category card on Inicio is unchanged.
  - Deleting an account also deletes its budget. New colors are tokens `--bar-warn` / `--bar-over` (light and dark).
- **2026-11-26, quick entry on Agregar ("Dilo con tus palabras").** The owner's two ideas (guided chips vs. free speech) are one feature: a single free field, typed or spoken, read live, with four chips (Cuándo, Monto, En qué, Pago) that fill as you write; a missing chip is dashed and offers tappable options. Tapping an option adds words to the phrase ("ayer", "pagué con yape"), so the phrase stays the only source of truth. It never saves: the person reviews the form and taps "Guardar gasto"; Enter only closes the keyboard.
  - **Rules, not AI.** `app/normalize/quick_entry.py` (pure, `parse_quick_entry(text, now)`), tests in `tests/test_quick_entry.py` + `tests/test_quick_entry_web.py`. The browser asks `POST /transactions/quick-parse` (JSON, `Cache-Control: no-store`, 250 ms debounce, stale answers ignored). The rules live in Python so there's one copy and pytest covers them; POST keeps the phrase out of access-log URLs, and it isn't stored. Reuses `money.parse_number`, `dates.MONTHS`, `merchants.clean_merchant`.
  - **Understood words:** amounts ("25 soles", "S/ 25.50", "25 con 50", "veinticinco", "dos mil quinientos", "$/US$/USD/dólares"); in Peru a **luca is S/ 1** (so "20 lucas" = S/ 20; La República) and a **gamba is S/ 100**; days (hoy, ayer, anteayer, anoche, hace N días/semanas/horas, weekdays with "pasado", "el 15", "15 de noviembre", 15/11); times ("a las 8 de la noche", "8 pm", "14:30", "y media", "mediodía", parts of the day); methods (efectivo, yape/plin → "Yape / Plin", tarjeta/débito/crédito/visa, transferencia → "Otro").
  - **Defaults, visible in the chips and editable:** only a day said → 12:00 (now if it's today); "anoche" 21:00; an hour with no am/pm on a past day: 1–6 means afternoon, 7–11 morning; for today the latest reading that has already passed. The date is never in the future ("el viernes" said on a Thursday is last Friday).
  - **Never guesses silently:** an ambiguous number (`1.234`) or two bare numbers give no amount; several amounts keep the first and show a warning. A lone number without a currency leaves the form's current currency.
  - **Category:** a MerchantRule the person saved ("Siempre categorizar") wins, then brand rules (`merchants.py`), then everyday words (menú, taxi, bodega, pan…); unknown stays "Otros", edited in the app like any merchant (don't ask the owner).
  - **Field policy:** the phrase rewrites a field only when what it says about that field changes, so a hand edit survives; removing a piece from the phrase puts the field back to the form's default.
  - **Voice:** the Web Speech API (`es-PE`, then `es-419`) only where it is reliable: Chrome on Android and computers. Chrome sends the audio to Google (a line under the field says so). iPhone Safari has the API in a browser tab but Apple's forums and WebKit's bug tracker report it failing in home-screen web apps, so on iOS the button is hidden and the field says to use the keyboard's own dictation mic, which works in any text field and in the installed app. Not tested on real phones yet (only in a desktop browser, light and dark).
  - **Claude API fallback: not built.** The rules cover the common phrasings and the form is the review step; the phrase would leave the laptop, against local-first; it needs an API key in `.env` and the `anthropic` dependency. Cost isn't the blocker (a phrase is a few hundred tokens: with Haiku 5.5 at $0.10 / $0.50 per million tokens, a small fraction of a cent). Revisit if the owner keeps seeing "Todavía no entendí nada". If added (Phase 3's "AI fallback with user confirmation"): off by default (`QUICK_ENTRY_LLM=true` plus `ANTHROPIC_API_KEY`), run only when the rules find no amount, ask for JSON, check it with the same rules (amount > 0, date not in the future, category from the list) and fill the same chips.
- **2026-11-26, owner feedback on Agregar (second round).**
  - **Order of the form:** Gasto / Ingreso and Soles / Dólares with the amount on top, then Fecha y hora, Categoría, Forma de pago (was "¿Cómo pagaste?") and last "Detalles (opcional)" (was "¿En qué?", still with the "menú, taxi, bodega" hint). The detail is optional now: empty, the list shows the category name ("Transporte") or "Ingreso" as the merchant.
  - **Money received:** a Gasto / Ingreso switch (and phrases like "me pagaron 200", "recibí 50 dólares", "cobré 80", "me yapearon 30"). An income is saved as type `p2p_transfer_in` (existing type, "Dinero recibido"), `is_manual`, category Other; it shows as "+ S/ 200.00" in green with an "Ingreso" tag, has an "Ingresos" filter in Movimientos, and is **not** counted as spending or in the budget (as before for received money). No negative amounts: the sign comes from the kind. Refunds that should lower spending are still not modeled.
  - **Category picker (to choose):** the default is a drop-down (a real `<select name="category_id">`). Three other ways to try sit behind a temporary "Probar:" row (Lista · Fila · Cuadrícula · Hoja; choice kept per device in localStorage); they all set the same `<select>`. Emoji icons in `strings.CATEGORY_ICONS` are only for the trial. Once the owner picks one, delete the others and the "Probar" row.
  - **Voice/phrase fixes:** hours said as "8 y 13", "8 13", "ocho y trece", days in words ("veintidós de noviembre", "primero de…"), and "el domingo 22 de noviembre" (the weekday is dropped). The owner found the voice input unreliable; it stays Chrome-only and optional, typing is the main way. An hour with no am/pm on a past day is still read as morning for 7–11 (shown in the chip, editable).
- **2026-11-26, owner feedback on Agregar (third round; "10 de 10" on the previous one).**
  - **Gasto / Ingreso and currency:** the two stacked switches felt doubled. Now the page title is the switch (a `<select name="kind">` styled as "Agregar gasto ▾" / "Agregar ingreso"), and the currency is one button next to the amount ("S/ ▾", tap for "US$") plus a "Cambiar a dólares / soles" link under it. The two radios `name="currency"` stay in the form (visually hidden) so the server and the phrase code didn't change.
  - **Date and time:** the browser's `datetime-local` looked odd on computers. The real field is still `when` (a hidden `datetime-local`); the UI is chips Hoy / Ayer / Anteayer / Otra fecha, a time box, and a date box that shows only for "Otra fecha" (or when a phrase sets another day). Days are counted from the server's Lima "today" (`data-today`), not the phone's clock. The pickers themselves are still the browser's native ones, so on a computer the calendar popup is still the browser's.
  - **Category picker, round two:** the owner liked Hoja and Cuadrícula but found Hoja too tall. "Cuadrícula" is unchanged; a new trial mode "Cuadrícula 2" has 4 smaller tiles per row with one-word names (`strings.CATEGORY_SHORT`: Súper, Restaurantes, Tiendas, Transporte, Compras, Suscripciones, Salud, Ocio, Servicios, Personas, Retiros, Otros, Mis cuentas). Still to decide: delete the losing modes and the "Probar" row.
- **2026-11-26, cloud hosting (laptop off).** The owner wants the laptop out of the loop. Researched free options: **Google Cloud Compute Engine e2-micro** (Always Free: 1 VM, 30 GB standard disk, only us-west1 / us-central1 / us-east1; card required) is the pick. Rejected: Oracle Always Free (2026 cut to 2 OCPU/12 GB, idle reclaim, disabled instances), AWS Free Plan (closes after 6 months), Render/Railway free (sleep or ~$1/month), Fly.io (new $5/month plan with card, little track record; plan B).
  - Same app, no architecture change: systemd service on Ubuntu 24.04, uvicorn on 127.0.0.1:8000, **Tailscale Funnel on the VM with the same hostname the laptop had** so `PUBLIC_URL`, the OAuth redirect URI, the installed phone apps and the session cookies (same `session_secret`) keep working. No inbound ports.
  - Files in `deploy/`: `package.ps1` (code-only archive; `-WithData` adds `.env` + a SQLite backup-API snapshot + session key, deleted after upload), `setup_vm.sh` (packages, 2 GB swap, user `expense`, venv, units, backup passphrase), `update.sh`, `backup.sh` / `restore.sh`, systemd units (hardened, `MemoryMax=600M`). Guide: `DEPLOY.md`.
  - **Backups:** daily 03:00 Lima, SQLite `.backup` + integrity check, AES-256 (`openssl`, passphrase in `/etc/expense-tracker/backup.pass`, saved by the owner in a password manager), 14 days local, optional upload to a free-tier Cloud Storage bucket (`BACKUP_BUCKET` in `/etc/expense-tracker/backup.env`, VM needs the Storage Read/Write scope).
  - New setting `SESSION_HTTPS_ONLY` (default false) adds the Secure flag to the session cookie; the VM sets it to true.
  - The code is moved by archive (the project isn't a git repository yet); not verified on a real VM yet. Costs to watch: US$1 budget alert, one e2-micro only, no static IP or extra disk.
- **2026-11-28, Hotmail / Outlook.com (owner: many invitees only have Hotmail or Outlook).** Same app, a second provider next to Gmail.
  - **Sign-in:** "Entrar con Microsoft" next to "Entrar con Google" (`/login/microsoft`). Same invite list and same user for the same email, whichever button.
  - **Personal Microsoft accounts only** (authority `consumers`, registration "Personal Microsoft accounts only"). The id token must have the personal-account tenant (`9188040d-…`) and an email. Work/school accounts are refused on purpose: their organization sets the `email` claim, so it isn't proof of owning the address ("nOAuth"), and `ALLOWED_EMAILS` trusts it.
  - **Mailbox:** "Conectar Outlook o Hotmail" (`/auth/microsoft/start`), scope `Mail.Read` (read-only) + `email` (MSAL adds openid/profile/offline_access). `EmailAccount.provider = "outlook"`; the MSAL token cache (it holds the refresh token) is Fernet-encrypted in `encrypted_token`, and saved again when Microsoft rotates the refresh token. A Microsoft account without an Outlook mailbox (one made with a Gmail address) is refused at connect time; an address already connected as the other provider isn't overwritten.
  - **Library:** `msal` (official), code in `app/auth/microsoft.py`; Graph calls with `requests` in `app/ingest/outlook_client.py`. Callback `/auth/microsoft/callback`, chosen per request like Google's (localhost or `PUBLIC_URL`). The flow (state, PKCE verifier, nonce; ~300 bytes) waits in the session cookie. The code comes back in the query string, not `form_post`: the cookie is SameSite=Lax and a cross-site POST would arrive without it.
  - **Reading:** Graph can't filter by sender + subject words + date at once, so it filters sender and date (`receivedDateTime ge … and from/emailAddress/address eq …`) and the subject phrase is matched here, ignoring case and accents. HTML bodies and immutable IDs (`Prefer` header), so a message moved to another folder isn't read twice. Sync, onboarding samples, parsers and duplicates are the same as Gmail (`sync.mail_query` builds the provider's query; `open_mailbox` picks the client).
  - **Expiry and disconnect:** personal Microsoft refresh tokens last ~90 days of inactivity (no 7-day Testing limit); an expired one marks the account `needs_reauth` and "Reconectar" goes to Microsoft. Microsoft has no revoke call for these tokens, so Desconectar / Eliminar mi cuenta delete them here and tell the person to remove the permission at account.live.com/consent/Manage.
  - **Setup:** Azure app registration (README section 2b). Microsoft may ask for a free Azure account (card) to create the directory where the app is registered. Not tried against a real Hotmail mailbox yet; the Graph filter and the bank emails' sender in Outlook still need a real run.
- **2026-12-07, Gasto / Ingreso as tabs (owner sent a reference screenshot of another money app).** The title select was replaced by two full-width tabs under the header, "GASTO | INGRESO", the chosen one in the accent color with an underline (same palette, order and the rest of the form unchanged). They are two radios `name="kind"` (hidden) with labels styled as tabs; the page title still switches to "Agregar ingreso" and the save button to "Guardar ingreso". Not checked on a real phone.
- **2026-12-07, Agregar: title removed; next task prepared (not built).** The visible "Agregar gasto / ingreso" title is gone (the tabs say it; an `sr-only` h1 stays for screen readers). **Next task, owner's idea:** drop the "Dilo con tus palabras" card and its explanatory text. Under the Gasto/Ingreso tabs the amount row becomes `[S/ ▾] 0.00 [🎤] [?]`: the mic sits to the right of the amount, and a small "?" next to it explains the feature in one or two lines (hover on a computer, tap on a phone). Decision to settle before building: iPhone has no Web Speech mic, and typing a phrase is also a way in, so the mic/"?" should open a small phrase field with the Cuándo / Monto / Pago / Detalle chips (shown only when used) instead of vanishing on iOS, where the keyboard's dictation mic does the talking. Parser, endpoint and field policy don't change; only the UI around them.
- **2026-12-07, refunds ("devoluciones", owner request).** Someone pays a S/ 400 dinner and friends pay back their share: the app counted S/ 400. Now an income can be linked to the expense it pays back.
  - **Model:** `Transaction.refund_for_id` on the income (FK to the expense) and `Transaction.refunded_cents` on the expense (soles paid back, a saved sum kept in step by `app/refunds.refresh()` on link, unlink, an income's exclusion and deletion). `Transaction.spent_pen` = soles − refunded, never below 0; `Totals.add` and the budget use it, so every total, chart and limit counts the net.
  - **Where it counts:** on the **expense's day and category** (the dinner's day drops to S/ 100). The income is **not** moved or hidden: it stays "+ S/ 100" on the day it arrived, in Ingresos, because the owner likes seeing who paid back.
  - **Marks in lists:** a small green line under the row (link icon): "Devolución de Cusco Imperial" on the income, "Te devolvieron S/ 100.00" on the expense. A linked income no longer counts in "N movimientos no suman al gasto" and isn't under Excluidos (unlinked incomes still are, as before).
  - **Three ways to link, all optional:** (1) Agregar → Ingreso → "¿Es una devolución?": a day (‹ date ›, starts on the income's date) and that day's expenses as radios, loaded from `GET /transactions/linkable?day=`; checked before anything is saved (400 with the form kept on error). (2) The income's detail: same day picker, server-rendered (`?day=`), `POST /transactions/{id}/link`. (3) The expense's detail: "Unir un ingreso" with checkboxes of the 30 newest loose incomes, `POST /transactions/{id}/refunds`, all or nothing. Undo with "Quitar unión" / "Quitar" (`POST /transactions/{income}/unlink`). The detail shows "Pagaste − Te devolvieron = Tu parte".
  - **Rules:** only money received (`p2p_transfer_in`) links, only to something that counts as spending, both with a soles amount (a USD income waits for its rate); what's paid back can't exceed the expense. One income → one expense; an expense can have many. Deleting either side unlinks first. The CSV export has `devuelto_en_soles` and `devolucion_de`.
  - Not done: showing how many people paid out of how many (owner: "tal vez por ahora no"), refunds from bank emails of type `refund`/`reversal` (still not parsed), and the income line in the Movimientos summary card (proposed, not decided).
- **2026-12-07, quick entry UI moved next to the amount (built).** The "Dilo con tus palabras" card and its help text are gone. The amount row is `[S/ ▾] amount [mic] [?]`. The "?" shows one line of help (hover on computers, tap on phones; Esc or a click elsewhere closes it). The mic is always there: with the Web Speech API (Chrome, not iOS) it opens a small phrase box under the amount and starts listening; without it (iPhone, or a browser lacking the API) it opens the same box and the keyboard, with the hint "Toca el micrófono del teclado y habla." (the keyboard's dictation does the talking). The box holds the textarea, the four chips (Cuándo / Monto / Pago / Detalle) and the suggestions; it stays closed until the mic is used. Parser, endpoint and field policy are unchanged. Server-side speech-to-text (record in the app, transcribe on the laptop or a cloud service) was discussed as a later option for iPhone and not built. Not tried on a real iPhone or Android yet.
- **2026-12-07, Agregar: picker chosen, mic toggle, stale-CSS fix.**
  - **Category:** the owner picked the first grid ("Cuadrícula", big tiles). The "Probar" row and the other modes (list as the visible control, row, small grid with short names, sheet) were deleted along with `CATEGORY_SHORT`. The `<select name="category_id">` stays in the page as the real field and as the no-JavaScript fallback; the tiles set it.
  - **Mic:** first tap opens the phrase box (and listens where the Web Speech API works). Tapping again with nothing in the box (or while listening with nothing said) closes it and discards the audio; with text in it the box stays and the mic adds more.
  - **"?" looked square on the owner's computer:** it is a circle in the code and in a desktop Edge render. Most likely cause: the browser kept an old `style.css` (the link had a hand-bumped `?v=8`, easy to forget). The link now carries the file's modification time (`static_v('style.css')` in `routes.py`), so any change to the CSS busts the cache by itself.
  - **Open question, not built (owner asked for an opinion):** an income that isn't linked to an expense ("¿Es una devolución?" left empty) counts for nothing today (it is money received: not spending, and it lowers nothing). The owner finds it odd that a refund the person can't or won't link to an expense gets ignored. Proposal pending his OK: in the Ingreso form, choose between "Ingreso" (salary, a loan paid back: doesn't touch spending) and "Devolución"; a Devolución may name an expense, and without one it lowers the spending of the month (and the category, if one is chosen) it was received in.
- **2026-12-09, Phase 3 started: quality and testing (owner: "Playwright + IA").**
  - **Tools:** pytest stays for unit/server tests (it plays JUnit's role in Python). Browser tests use **Playwright** (`pytest-playwright`, Python, same runner): Chromium desktop, Chromium as a Pixel 7, WebKit as an iPhone 14. Selenium was passed over (slower, flakier, weaker phone emulation); Postman adds little while almost every page is HTML forms (revisit if a JSON API appears for a native app). AI is used to write and repair tests and for occasional exploratory sessions on the synthetic world; it never decides pass/fail in CI.
  - **No real accounts in automated tests.** Google blocks scripted logins and Testing-mode tokens expire every 7 days, and the owner must never hand over passwords. Instead `app/testing/server.py` (its own temp SQLite, `.env` overridden, BCRP offline) with a test-only sign-in `/__e2e__/login/<name>` (loopback only; `app.main` never imports `app/testing`) and a fake mailbox (`app/testing/fake_mail.py`) that builds alerts in the real BCP / Interbank / Plin layouts; the real sync and parsers import them. `sync.MAIL_OPENERS` (provider -> opener) is the seam.
  - **Five synthetic people** (`app/testing/personas.py`, domain `e2e.test`): ana (BCP debit, the same alert in two inboxes, a Plin via debit card, an unreadable email), bruno (Interbank card + Plin, one to his own Yape), carla (USD with today's rate and one waiting "sin TC"), diego (over budget and over a category limit), elena (new: onboarding, plus an expired inbox). Assertions use only today's alerts, so they don't depend on the day of the month. `POST /__e2e__/reset` rebuilds them before each test.
  - **Run:** `pytest` (unit, default `-m 'not e2e'`), `pytest -m e2e [--device "Pixel 7" | --browser webkit --device "iPhone 14"]`. CI in `.github/workflows/tests.yml` (unit + 3 browser legs, traces kept on failure). 11 browser tests pass on all three locally.
  - **Repository:** the project is now a git repository (branch `main`, first commit 2026-12-09). `.gitattributes` keeps LF (the deploy `*.sh` run on Linux). Not on GitHub yet: the owner decides where (private repo) before the first push.
  - The real third-party name in the Plin example (section 4.2) was replaced with a fake one before the first commit. Three budget tests hard-coded "noviembre" and failed in December; they now compute the month or pin the date.
  - **Still to do in Phase 3:** more flows (refunds, budget settings, delete account, quick entry, dark mode), accessibility (axe), screenshot comparison, coverage report, a weekly check against one dedicated test Gmail and one test Hotmail (owner creates them), an AI exploratory session with a bug report, and a test plan / traceability matrix if this becomes a thesis deliverable.
- **2026-12-19, duplicates are per person (shared-card bug).** `Transaction.dedupe_key` was global, so when two people shared a card the second one's copy of the alert was dropped as a duplicate. The key now starts with `user:<id>|` (`sync.dedupe_key(tx, user_id)`); the same alert in two inboxes of **one** person is still saved once. `db.scope_dedupe_keys` (run by `init_db` on every start, idempotent) adds the prefix to older keys; tried on a copy of the owner's database: 163 keys moved, none lost. Alerts dropped before the fix don't come back by themselves (their emails are marked seen); none expected, nobody shared a card yet. Tests: `test_two_people_sharing_a_card_each_keep_the_alert`, `test_old_global_keys_get_their_owner_once`, and the browser test where bruno and carla share Interbank ****8888.
- **2026-12-19, GitHub.** ~~Private repository `GRTV-21/expense-tracker`~~ (2026-12-20: now **public** `GRTV-21/expense-tracker`, starting from one clean commit; the old private one was renamed `GRTV-21/expense-tracker-private`, kept as an archive, git remote `private-archive`; never push to it). Branch `main`. CI runs from `.github/workflows/tests.yml`; the first run on GitHub passed (unit + desktop, Android and iPhone browser tests).
- **Persona redesign proposed, not built (waiting for the owner's OK):** each synthetic person a path that excludes the others, compatible cases grouped. Ana = owner veteran (two Gmail, unreadable email, over budget and limit, refund, "siempre categorizar", card shared with Bruno); Bruno = invited, Hotmail only via Microsoft (own Yape, USD with and without rate, budget from the 15th); Carla = brand new (onboarding, "Buscar todos", a bank with no emails, an unreadable sample, budget invitation); Diego = every inbox expired (reconnect, old data still shown, disconnect deleting data, 404 on someone else's data); Elena = leaves (CSV with a `=1+1` cell, ELIMINAR, starts from zero). Plus: a non-invited email is refused. Real accounts: owner's suggestion of 5 accounts fed by forwarding was declined (forwards change the sender and subject, so they don't match the tracking rules; sending "as the bank" is spoofing); instead 2 test Gmail + 1 test Hotmail for a weekly check, seeded with Gmail's insert permission (Hotmail method still to check), plus optional auto-forwarding of real alerts to one of them as an early warning of template changes. Owner never shares passwords; he signs in himself.
- **2026-12-19, owner tried the app on his real phone:** looks good; the mic "is a bit odd" (details not given yet).
- **2026-12-19, "Volver a buscar" (owner: alerts from an outage didn't come back after reconnecting).** The owner's Gmail access expired on a Thursday ~15:00 and was reconnected the next day; the alerts in between didn't show up. The live app runs on the VM (the laptop database is frozen at 2026-12-07), so its data couldn't be checked from here. A reproduction (sync, expiry, alerts during the outage, reconnect, sync) imports them correctly: the rule's `last_synced_at` stays at the last good sync and the next sync goes back from there minus the 2-day overlap. Likely causes still open: the missing alerts are a template the app doesn't track yet, the VM runs older code, or a sync error after reconnecting. Built anyway, as the way to recover and to tell these apart: Ajustes → the account's block → "Volver a buscar" in the last 7 / 30 / 90 days (`POST /accounts/{id}/rescan`). It moves the account's rules back to N days ago (never forward), refuses while a sync runs (`runner.paused()`), only for active accounts, then starts a sync. Already-read emails are skipped and duplicates aren't saved twice. Tests: `tests/test_rescan.py` and a browser test. If a rescan still doesn't bring them, the alert is of a type the app doesn't read (or under "Revisar").
- First sync of a newly confirmed bank goes back 90 days by default (onboarding offers 30 / 60 / 90).

- **2026-12-20, public repository for job applications (owner request).** The code goes public as a portfolio. Before that: the owner's real last-4 digits, operation numbers, full name and notes about the people using the app were replaced with fake values (BCP ****4321, Plin account ***8765, Interbank ****2468 / ****9876, "Juan Prueba"); the real details moved to the git-ignored `CLAUDE.local.md`. `AGENTS.md` (an old copy of this file) was deleted. The public repository starts from a single clean commit, because the old history still has the real digits; the private repository is kept only as an archive. README opens with a recruiter-facing summary and phone screenshots taken from the synthetic people (`scripts/take_screenshots.py` → `docs/screenshots/`). No open-source license on purpose (the owner may turn this into a product): "All rights reserved", plus a trademarks note for the bank logos. Built with Claude Code, said openly in the README.
