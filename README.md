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
alembic upgrade head
uvicorn app.main:app --reload
```

API docs are available at `http://localhost:8000/docs`.

## Main Flow

`POST /chat/expenses` accepts natural language spending text, extracts a structured expense through the configured extractor, validates the result, and stores it.

The initial `fake` extractor is deterministic and local. It keeps development unblocked while preserving the interface needed for a future hosted LLM adapter or voice transcription pipeline.

## Example

```bash
curl -X POST http://localhost:8000/chat/expenses \
  -H "Content-Type: application/json" \
  -d '{"text":"Am cheltuit 45 lei pe mancare la pranz","language_hint":"ro"}'
```

