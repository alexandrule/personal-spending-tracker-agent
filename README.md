# Personal Spending Tracker Agent

Private FastAPI backend for tracking personal expenses from chat-style input in Romanian and English.

## Stack

- FastAPI
- PostgreSQL
- SQLAlchemy 2.0
- Alembic
- Pydantic v2
- LLM extraction behind a provider interface

## Setup

Create a virtual environment, install dependencies, and prepare local environment variables:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

Edit `.env` and replace all placeholder values before starting services.

Start PostgreSQL, apply migrations, and run the API:

```bash
docker compose up -d postgres
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
```

API docs are available at `http://localhost:8000/docs`.

## Migrations

Apply all migrations:

```bash
python -m alembic upgrade head
```

Create a new migration after changing SQLAlchemy models:

```bash
python -m alembic revision --autogenerate -m "describe change"
```

Render migration SQL without applying it:

```bash
python -m alembic upgrade head --sql
```

## Tests and Linting

Run the full validation suite:

```bash
python -m pytest
python -m ruff check .
```

## Docker

Run the API and PostgreSQL together:

```bash
docker compose up --build
```

Apply migrations from your local environment:

```bash
source .venv/bin/activate
python -m alembic upgrade head
```

Health check:

```bash
curl http://localhost:8000/health
```

## VPS Deployment with Kamal

Kamal deploys the FastAPI container to a VPS, runs PostgreSQL as a managed accessory container, and routes HTTPS traffic through Kamal Proxy. The committed `config/deploy.yml` is a production template; replace the placeholder registry, host, and domain values before deploying.

Prerequisites:

- A VPS with SSH access, ideally Ubuntu 22.04 or 24.04.
- DNS pointing your API hostname, for example `api.yourdomain.com`, to the VPS IP.
- Ports `80` and `443` open on the VPS.
- A container registry account, such as Docker Hub or GHCR.
- Kamal installed locally:

```bash
gem install kamal
```

Edit `config/deploy.yml`:

- Replace `YOUR_VPS_IP` with your server IP.
- Replace `api.yourdomain.com` with your production API hostname.
- Replace `your-registry-user/personal-spending-tracker-agent` with your image name.
- Replace `your-registry-user` with your registry username.

Create production secrets:

```bash
cp .kamal/secrets.example .kamal/secrets
```

Then edit `.kamal/secrets` and set real values. Keep `.kamal/secrets` private; it is ignored by git.

If you use 1Password, install and sign in to the `op` CLI first:

```bash
op signin
```

Then `.kamal/secrets` can read secrets directly from 1Password:

```bash
KAMAL_REGISTRY_PASSWORD=$(op read "op://Private/Docker Hub/token")
POSTGRES_PASSWORD=$(op read "op://Private/Spending Tracker/Postgres password")
DATABASE_URL=$(op read "op://Private/Spending Tracker/Database URL")
API_KEY=$(op read "op://Private/Spending Tracker/API key")
OPENROUTER_API_KEY=$(op read "op://Private/OpenRouter/API key")
TELEGRAM_BOT_TOKEN=$(op read "op://Private/Telegram Spending Bot/token")
TELEGRAM_WEBHOOK_SECRET=$(op read "op://Private/Telegram Spending Bot/webhook secret")
TELEGRAM_ALLOWED_CHAT_IDS=$(op read "op://Private/Telegram Spending Bot/chat id")
```

With `APP_ENV=production` the app refuses to start unless `API_KEY` is set, and, when a Telegram bot token is configured, unless `TELEGRAM_WEBHOOK_SECRET` and `TELEGRAM_ALLOWED_CHAT_IDS` are set too. See [Authentication](#authentication).

Adjust the vault, item, and field names to match your 1Password setup. Kamal evaluates these commands when it needs the secrets, and only the secret names are referenced from `config/deploy.yml`.

Deploy to a fresh VPS:

```bash
kamal setup
```

Deploy later changes:

```bash
kamal deploy
```

Run database migrations after the first deploy and whenever new migrations are added:

```bash
kamal app exec 'python -m alembic upgrade head'
```

Check production health:

```bash
curl https://api.yourdomain.com/health
```

Register the Telegram webhook against the production URL:

```bash
kamal app exec 'python scripts/set_telegram_webhook.py'
```

Useful production commands:

```bash
kamal app logs
kamal accessory logs postgres
kamal accessory exec postgres 'pg_dump -U spending_user spending_tracker' > backup.sql
```

Back up PostgreSQL before major changes. The accessory keeps data in a persistent `postgres-data` directory on the VPS, but that is not a substitute for off-server backups.

## Authentication

Every route except `/health` and `/telegram/webhook` requires the API key when `API_KEY` is set. Send it as a bearer token or as an `X-API-Key` header:

```bash
curl -H "Authorization: Bearer $API_KEY" "https://api.yourdomain.com/expenses"
```

Generate a key with `openssl rand -hex 32`. Leaving `API_KEY` empty keeps the API open, which is only allowed outside production.

The Telegram webhook is protected separately:

- `TELEGRAM_WEBHOOK_SECRET` must match the secret token Telegram sends with each update.
- `TELEGRAM_ALLOWED_CHAT_IDS` is a comma-separated list of chat ids that may use the bot. Messages from any other chat are ignored without a reply. To find your chat id, message the bot once and look for `Ignored Telegram message from non-allowed chat <id>` in `kamal app logs`, or ask a bot such as `@userinfobot`.

## Privacy and Local Deployment

This project is designed for private, local-first spending data. Do not commit `.env`, API keys, database passwords, exported bank data, or production connection strings. The committed `.env.example` uses placeholders only; copy it to `.env` and fill in local values on your machine.

Recommended local deployment:

- Run PostgreSQL locally through Docker Compose or a private PostgreSQL instance.
- Keep `LLM_PROVIDER=fake` unless you intentionally configure a hosted LLM adapter.
- Restrict browser access with `CORS_ORIGINS`, for example `http://localhost:3000,http://localhost:5173`.
- Leave `RATE_LIMIT_ENABLED=false` for local development, or enable it with `RATE_LIMIT_PER_MINUTE` when exposing the API on a network.
- Set `TELEGRAM_BOT_TOKEN` only in `.env` or your deployment secret store.
- Set `TELEGRAM_WEBHOOK_SECRET` and configure the same secret when registering the Telegram webhook.
- Set `TELEGRAM_ALLOWED_CHAT_IDS` to your own chat id so nobody else can use the bot.
- Set `API_KEY` whenever the API is reachable from outside your machine.
- Run migrations with `python -m alembic upgrade head`.

The API validates request bodies and query parameters with Pydantic and FastAPI. Database exceptions are converted to generic API responses so connection strings, SQL details, and credentials are not returned to clients.

## Main Flow

`POST /chat` accepts natural-language messages, routes them to expense capture, summaries, insights, or a helpful fallback. When an expense is saved the reply states the amount, currency, category, merchant, and date, and sending `undo` (or `anulează`) removes the most recent expense saved through chat. The routing is deterministic today and isolated so an LLM router can replace it later.

`POST /expenses/parse` parses natural-language spending text without saving it.

`POST /expenses` parses natural-language spending text and stores a valid expense.

The initial `fake` extractor is deterministic and local. It keeps development unblocked while preserving the interface needed for a future hosted LLM adapter or voice transcription pipeline.

## API Examples

Parse an expense without saving:

```bash
curl -X POST http://localhost:8000/expenses/parse \
  -H "Content-Type: application/json" \
  -d '{"raw_text":"Am cheltuit 25 lei pe taxi ieri","current_date":"2026-05-05"}'
```

Create an expense:

```bash
curl -X POST http://localhost:8000/expenses \
  -H "Content-Type: application/json" \
  -d '{"raw_text":"10 euro pe cafea","source":"cash","current_date":"2026-05-05"}'
```

List expenses with filters:

```bash
curl "http://localhost:8000/expenses?date_from=2026-05-01&date_to=2026-05-31&category=food&limit=20&offset=0"
```

Create a monthly budget:

```bash
curl -X POST http://localhost:8000/budgets \
  -H "Content-Type: application/json" \
  -d '{"category":"food","monthly_limit":"300.00","currency":"EUR"}'
```

Get a monthly summary:

```bash
curl "http://localhost:8000/summary/monthly?year=2026&month=5&currency=EUR"
```

Get category totals:

```bash
curl "http://localhost:8000/summary/category?date_from=2026-05-01&date_to=2026-05-31&currency=EUR"
```

Get deterministic insights:

```bash
curl "http://localhost:8000/insights?date_from=2026-05-01&date_to=2026-05-31&currency=EUR"
```

Use the chat endpoint:

```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"rezumat mai 2026"}'
```

Handle a Telegram webhook update locally:

```bash
curl -X POST http://localhost:8000/telegram/webhook \
  -H "Content-Type: application/json" \
  -H "X-Telegram-Bot-Api-Secret-Token: your-webhook-secret" \
  -d '{"update_id":1,"message":{"message_id":10,"chat":{"id":12345},"text":"Am cheltuit 25 lei pe taxi"}}'
```

## Telegram Bot Setup

Create a bot with BotFather, then set local secrets in `.env`:

```bash
TELEGRAM_BOT_TOKEN=<telegram_bot_token>
TELEGRAM_WEBHOOK_SECRET=<telegram_webhook_secret>
TELEGRAM_ALLOWED_CHAT_IDS=<your_telegram_chat_id>
PUBLIC_BASE_URL=https://your-public-api-url
```

Telegram requires a public HTTPS URL for webhooks. For local development, you can expose the running API with a free Cloudflare Quick Tunnel:

```bash
cloudflared tunnel --url http://localhost:8000
```

Copy the generated `https://...trycloudflare.com` URL into `.env`:

```bash
PUBLIC_BASE_URL=https://your-generated-url.trycloudflare.com
```

Quick Tunnel URLs are temporary. If the tunnel restarts and the URL changes, update `PUBLIC_BASE_URL` and register the webhook again.

If the app is running with Docker, rebuild after changing `.env` so the API container sees the latest values:

```bash
docker compose down
docker compose up --build
```

Keep the API and `cloudflared` running. In a second terminal, register the webhook with Telegram using your public API URL and the same secret token:

```bash
docker compose run --rm api python scripts/set_telegram_webhook.py
```

Run the command exactly once as shown. The final argument must be `scripts/set_telegram_webhook.py`.

If you are running the API outside Docker, use:

```bash
python scripts/set_telegram_webhook.py
```

The API ignores non-text Telegram updates for now. Text messages are routed through the same chat service as `POST /chat`, and the bot replies with the chat service response via Telegram `sendMessage`. The bot token is read from the environment and is never included in application responses.

Telegram webhook updates are processed idempotently by `update_id`. If Telegram retries the same update, the API returns success but skips the duplicate so the same message does not create another expense. If handling a message fails before anything is saved, the update is released so Telegram's retry is processed instead of being dropped.

After pulling changes that add database tables, apply migrations before using the bot:

```bash
docker compose run --rm api python -m alembic upgrade head
```

## Public freelancer bot

A second, separate Telegram bot lives in this repository beside the private tracker: a public bookkeeping bot for freelancers. A freelancer texts or photographs an expense or an income and the bot files it in their books (for Romania: *Registrul-jurnal de încasări și plăți* and *Registrul de evidență fiscală*), exports them as Excel and PDF, and estimates tax and social contributions. It has its own bot token, webhook (`/pfa/telegram/webhook`), tables (`pfa_*`) and file storage, and never reads or writes the private tracker's data. It answers `404` until it has a token. The landing pages under `/` (`app/web/`) are public and need no API key.

Layout:

- `app/pfa/` is the bookkeeping core in plain Python: reading messages and receipts, exchange rates, the tax rules as data (`app/pfa/rules/2026.json`, rendered to [docs/pfa-tax-rules.md](docs/pfa-tax-rules.md)), the registers and the exports.
- `app/pfa/countries.py` is the registry of countries. Each country object carries its book currency, what the bare word "lei" means, its tax regimes and the functions for classifying, the registers, the tax estimate and the exports. The bot always calls through the user's own country. Romania and the Republic of Moldova are registered, so the bot asks for the country first at sign-up.
- `app/pfa/md/` is the Republic of Moldova: its rules as data for 2026 and 2027 (`app/pfa/md/rules/*.json`, rendered to [docs/md-tax-rules.md](docs/md-tax-rules.md)), the six regimes (antreprenor independent, activitate independentă, patentă, întreprinzător individual, a person with no registered form declaring through CET18, and a resident of Moldova IT Park), a dated journal of receipts and payments in MDL, the estimate, the payment and filing dates and the exports. Amounts in other currencies are converted at the National Bank of Moldova's official rate (`app/pfa/fx.py`).
- `app/services/pfa/` is the conversation, billing and storage; `app/api/routes/pfa_telegram.py` is the webhook.

### Setting it up

1. Create a new bot with [@BotFather](https://t.me/BotFather) (`/newbot`) and copy its token. Use a different bot from the private tracker.
2. Set the environment variables (see `.env.example`; in production the two secrets go in `.kamal/secrets`):

   | Variable | Meaning |
   | --- | --- |
   | `PFA_TELEGRAM_BOT_TOKEN` | Token from BotFather. Empty switches the public bot off. |
   | `PFA_TELEGRAM_WEBHOOK_SECRET` | Long random value Telegram sends with every update. Required in production. |
   | `PFA_STORAGE_DIR` | Folder for receipt photos and PDFs. Mount a persistent volume there. |
   | `PFA_MAX_FILE_MB` | Largest photo or PDF accepted (default 10). |
   | `PFA_TRIAL_DAYS` | Free trial length (default 14). |
   | `PFA_PRICE_STARS` | Monthly price in Telegram Stars (default 600). |
   | `PFA_PAYMENT_LINK_URL` | Optional second "pay" button. Payments made there are not credited automatically. |
   | `PFA_RATE_LIMIT_PER_MINUTE` | Updates one chat may send per minute (default 30). |
   | `PFA_BOT_USERNAME` | Bot username without `@`, for the "open in Telegram" link on the landing pages. |
   | `PFA_VISION_BASE_URL`, `PFA_VISION_API_KEY`, `PFA_VISION_MODEL` | Optional OpenAI-compatible vision model for receipt photos Tesseract cannot read. Off unless all three are set; when on, those photos are sent to that provider. |
   | `PFA_PDF_FONT_DIR` | Optional folder with `DejaVuSans.ttf` and `DejaVuSans-Bold.ttf` for the PDF export. |
   | `PUBLIC_BASE_URL` | Public HTTPS address of the API, used when registering the webhook. |

3. Apply the migrations (`python -m alembic upgrade head`), then register the webhook once:

   ```bash
   python scripts/set_pfa_webhook.py                    # local
   kamal app exec 'python scripts/set_pfa_webhook.py'   # production
   ```

   This points Telegram at `<PUBLIC_BASE_URL>/pfa/telegram/webhook` with the secret. The webhook is checked by its secret token and limited per chat; it is exempt from the per-address rate limit (`RATE_LIMIT_ENABLED`), because Telegram delivers every user's updates from the same few addresses.

### Tesseract and fonts

Receipt photos are read locally with Tesseract and the Romanian language data; PDF invoices with `pdftotext`; the PDF export needs the DejaVu fonts for Romanian diacritics. The Docker image installs all of them. Outside Docker:

```bash
sudo apt-get install tesseract-ocr tesseract-ocr-ron poppler-utils fonts-dejavu-core
```

Without Tesseract the bot still works for text messages and asks the user to type what a photo says.

### Payments in Telegram Stars

After the free trial the bot stops filing new entries and offers a monthly plan paid in Telegram Stars (currency `XTR`), Telegram's own payment unit for digital services, so no payment provider or card data is handled here. `/abonament` shows a button that opens a 30-day Stars subscription; if that link cannot be created the bot sends a plain 30-day invoice instead. Telegram asks the bot to confirm each checkout (`pre_checkout_query`), then sends `successful_payment`, which extends `paid_until` and is recorded once per charge id in `pfa_payments`. The user's data stays readable and exportable (`/registru`, `/export`, `/datele_mele`) when the plan has lapsed.

### Commands

`/start`, `/ajutor`, `/registru [an]`, `/export [an]`, `/anuleaza`, `/sterge N`, `/plata [N] numerar|bancă`, `/nume Prenume Nume`, `/scadente` (the next payment and filing dates for the user's regime), `/regim` (choose the tax regime again), `/abonament`, `/datele_mele` (everything stored about the user, as a file), `/sterge_cont` (deletes the account, records and files), `/limba`.

### Tests

```bash
.venv/bin/python -m pytest tests/pfa tests/pfa_md tests/pfa_platform tests/pfa_e2e tests/test_web.py -q
```

`tests/pfa` covers the core, `tests/pfa_platform` the conversation with a fake Telegram and scripted core, and `tests/pfa_e2e` runs a whole conversation from `/start` to the exported registers with the real core (and the real Tesseract when it is installed). `tests/pfa_md` covers Moldova: each regime's arithmetic around every threshold (for the IT Park resident: the monthly minimum at several headcounts, a whole uneven year, dividends, the double-count question), the National Bank of Moldova feed from a saved document, Moldovan wording in messages and receipts, and a Romanian and a Moldovan user side by side. `docs/pfa-tax-rules.md` is generated; after changing rule data run `python -m app.pfa.rules.doc 2026`. `docs/md-tax-rules.md` likewise: `python -m app.pfa.md.rules.doc > docs/md-tax-rules.md`.

### Honest limits

- **It is not tax advice.** The figures are estimates to check before filing.
- The tax rules were compiled from secondary sources, not from the official law texts. Every rule carries its legal reference and a confidence mark, and many are marked "de verificat" (to be checked) until an accountant or the law texts confirm them. The bot shows the reference and the mark with each filed expense; the full list is in [docs/pfa-tax-rules.md](docs/pfa-tax-rules.md).
- The books are built for Romanian PFAs taxed on real income (*sistem real*). Users on the income norm can file entries, but their tax is not computed by these rules.
- The caps set in euro deduct nothing until an annual average EUR rate is supplied to the register.
- When a message does not say how something was paid, "bank" is assumed, said in the reply and counted in `/registru` until the user confirms or corrects it.
- Exchange rates come from the National Bank of Romania for Romanian users and the National Bank of Moldova for Moldovan users; when a rate cannot be fetched the bot asks for the amount in lei instead of guessing.
- **Moldova.** The rules were compiled from search extracts, not from the Fiscal Code itself. Where the sources gave no figure the data holds `null`, the bot computes nothing for it and says so: the health-insurance top-up for the single-tax regime, the patent fee table, the medical premium of an unregistered person with no other insurance, most 2027 amounts (the 2027 package was a draft when researched) and the deductibility limits for an *întreprinzător individual*, whose documented expenses are deducted at face value and flagged. A total that leaves a figure out is labelled partial and names what is missing on the same line. The personal exemption is not applied from a taxable income of 360,000 lei. Founders of individual enterprises, patent holders and retail traders are shown the reduced medical premium (if paid by 31 March) beside the full one; these, the fixed social contribution of retail traders and its monthly due date rest on one source each and are marked "de verificat". Which day's exchange rate the law requires is not confirmed; the bot uses the rate of the day of the operation and marks it. The journal is a working record, not an official form. A receipt that says "RON" or "lei românești" stays in RON and is converted, whether it was typed, read by Tesseract or read by the optional vision model. Messages in Cyrillic are not read: nothing is filed and the bot asks for Romanian or English. `/scadente` lists the dates on request; the bot does not send reminders on its own.
- **Moldova IT Park resident** (`rezident_it_park`, `app/pfa/md/itpark.py`). For the owner of a resident company. Each month the bot compares 7% of the month's sales revenue with the minimum (30% of the forecast average salary for each employee who worked at least one day that month: 5,220 lei in 2026, 5,640 lei in 2027), says which one applies, the amount and the date (the 25th of the following month; where that is a Saturday or Sunday the next working day is shown too, public holidays are not in the data). Sign-up asks how many employees worked this month under an employment contract; `/angajati 2` changes it from the current month on and `/angajati 2026-03 2` for one month. Revenue is entered at the invoice date ("am facturat 5000 EUR către Acme", "invoice #14 to Initech 2500 EUR"), foreign currency at the National Bank of Moldova's rate of that day (flagged: the rule is inferred). Money received ("am primit …") asks one tap, a new invoice or the payment of an invoice already recorded, so revenue is never counted twice. A payment that names an invoice number already in the journal is filed without a question; loans, the owner's own money, refunds and interest are noted as "not sales revenue" without a question; a move between the company's own accounts is not filed. Salaries and other payments are notes that do not change the tax. Dividends are kept apart with the withholding of the year (6% in 2026; in 2027 6% or 8% by the year of the profit) and are never added to the single tax. Revenue marked "altă activitate" is followed against the 70% condition. `/export` also sends a CSV with the month-by-month table. The company still keeps its own accounting and files the IU17 itself: the bot gives a working record and an estimate. Not computed, because the sources give no figure: the park's resident fee, fines, late-payment interest, VAT, and the minimum for months where the headcount was never stated.

## TODO

- Add voice input with local or configurable transcription.
- Add bank/card import workflows with duplicate detection.
- Replace the deterministic parser/router with an LLM-backed parser behind the existing interfaces.
