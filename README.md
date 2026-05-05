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

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# Edit .env and replace all placeholder values before starting services.
docker compose up -d postgres
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
```

API docs are available at `http://localhost:8000/docs`.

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

## Privacy and Local Deployment

This project is designed for private, local-first spending data. Do not commit `.env`, API keys, database passwords, exported bank data, or production connection strings. The committed `.env.example` uses placeholders only; copy it to `.env` and fill in local values on your machine.

Recommended local deployment:

- Run PostgreSQL locally through Docker Compose or a private PostgreSQL instance.
- Keep `LLM_PROVIDER=fake` unless you intentionally configure a hosted LLM adapter.
- Restrict browser access with `CORS_ORIGINS`, for example `http://localhost:3000,http://localhost:5173`.
- Leave `RATE_LIMIT_ENABLED=false` for local development, or enable it with `RATE_LIMIT_PER_MINUTE` when exposing the API on a network.
- Run migrations with `python -m alembic upgrade head`.

The API validates request bodies and query parameters with Pydantic and FastAPI. Database exceptions are converted to generic API responses so connection strings, SQL details, and credentials are not returned to clients.

## Main Flow

`POST /chat/expenses` accepts natural language spending text, extracts a structured expense through the configured extractor, validates the result, and stores it.

The initial `fake` extractor is deterministic and local. It keeps development unblocked while preserving the interface needed for a future hosted LLM adapter or voice transcription pipeline.

## Example

```bash
curl -X POST http://localhost:8000/chat/expenses \
  -H "Content-Type: application/json" \
  -d '{"text":"Am cheltuit 45 lei pe mancare la pranz","language_hint":"ro"}'
```
