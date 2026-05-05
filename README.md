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

## Main Flow

`POST /chat/expenses` accepts natural language spending text, extracts a structured expense through the configured extractor, validates the result, and stores it.

The initial `fake` extractor is deterministic and local. It keeps development unblocked while preserving the interface needed for a future hosted LLM adapter or voice transcription pipeline.

## Example

```bash
curl -X POST http://localhost:8000/chat/expenses \
  -H "Content-Type: application/json" \
  -d '{"text":"Am cheltuit 45 lei pe mancare la pranz","language_hint":"ro"}'
```
