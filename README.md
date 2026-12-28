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

## TODO

- Add voice input with local or configurable transcription.
- Add bank/card import workflows with duplicate detection.
- Replace the deterministic parser/router with an LLM-backed parser behind the existing interfaces.
