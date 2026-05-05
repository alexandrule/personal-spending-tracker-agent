# AGENTS.md

Guidance for coding agents working in this repository.

## Project

This is a private personal spending tracker agent. The backend is a Python FastAPI service with PostgreSQL persistence, SQLAlchemy or SQLModel ORM models, and Alembic migrations. The app accepts chat-style expense input now and should be designed so voice input can be added later.

## Stack

- Python
- FastAPI
- PostgreSQL
- SQLAlchemy or SQLModel
- Alembic
- Pydantic
- Pytest

## Architecture Principles

- Keep code modular, explicit, and testable.
- Prefer small, focused changes over broad refactors.
- Keep API routes thin; place business logic in services.
- Keep persistence logic isolated in repositories or database-focused modules.
- Keep LLM and future voice integrations behind interfaces/adapters.
- Do not hardcode secrets, API keys, credentials, or private paths.
- Use environment variables for configuration.
- Keep `.env.example` safe and illustrative only.

## Expense Domain Rules

- The app must support Romanian and English expense input.
- Internally normalize categories to English.
- Supported internal categories are:
  - `food`
  - `transport`
  - `housing`
  - `entertainment`
  - `shopping`
  - `health`
  - `other`
- Preserve the original user input where useful, but store normalized structured fields for querying and analytics.

## Database and Migrations

- Use Alembic for every schema change.
- Keep migrations deterministic and reviewable.
- Do not mutate database schema from application startup code.
- Prefer PostgreSQL-compatible types and behavior.

## Testing and Validation

- Add or update tests for every feature or behavioral change.
- Include tests for Romanian and English input when changing extraction behavior.
- Validate changes with linting and tests before finishing.
- Preferred checks:

```bash
.venv/bin/ruff check .
.venv/bin/python -m pytest
```

## Change Style

- Follow existing project structure and naming.
- Avoid unrelated cleanup in feature changes.
- Keep public schemas and API responses stable unless the task explicitly changes them.
- When adding dependencies, update `pyproject.toml` and document setup changes if needed.

