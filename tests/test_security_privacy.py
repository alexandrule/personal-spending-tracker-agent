from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.exception_handlers import register_exception_handlers
from app.core.middleware import InMemoryRateLimitMiddleware


def test_env_example_uses_placeholders() -> None:
    env_example = Path(".env.example").read_text()

    assert "<db_password>" in env_example
    assert "postgres:postgres" not in env_example
    assert "alexandru.leasenco" not in env_example


def test_cors_origins_parse_from_comma_separated_env_value() -> None:
    settings = Settings(cors_origins="http://localhost:3000, http://localhost:5173")

    assert settings.cors_origins == ["http://localhost:3000", "http://localhost:5173"]


def test_rate_limit_middleware_returns_generic_429() -> None:
    app = FastAPI()
    app.add_middleware(InMemoryRateLimitMiddleware, requests_per_minute=1)

    @app.get("/ping")
    def ping() -> dict[str, str]:
        return {"status": "ok"}

    client = TestClient(app)

    assert client.get("/ping").status_code == 200
    response = client.get("/ping")

    assert response.status_code == 429
    assert response.json() == {"detail": "Rate limit exceeded"}


def test_rate_limit_middleware_never_counts_exempt_paths() -> None:
    app = FastAPI()
    app.add_middleware(
        InMemoryRateLimitMiddleware, requests_per_minute=1, exempt_paths=("/hook",)
    )

    @app.post("/hook")
    def hook() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ping")
    def ping() -> dict[str, str]:
        return {"status": "ok"}

    client = TestClient(app)

    # Telegram sends every user's updates from the same address: none may be throttled.
    assert [client.post("/hook").status_code for _ in range(5)] == [200] * 5
    assert client.get("/ping").status_code == 200
    assert client.get("/ping").status_code == 429


def test_the_app_exempts_both_telegram_webhooks_from_the_address_limit() -> None:
    from app.core.config import settings
    from app.main import create_app

    original = (settings.rate_limit_enabled, settings.rate_limit_per_minute)
    settings.rate_limit_enabled, settings.rate_limit_per_minute = True, 1
    try:
        limited = create_app()
    finally:
        settings.rate_limit_enabled, settings.rate_limit_per_minute = original
    (middleware,) = [m for m in limited.user_middleware if m.cls is InMemoryRateLimitMiddleware]
    assert set(middleware.kwargs["exempt_paths"]) == {
        "/telegram/webhook",
        "/pfa/telegram/webhook",
    }


def test_database_errors_do_not_leak_details() -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    def boom() -> None:
        raise SQLAlchemyError("postgresql+psycopg://user:super-secret@localhost/db failed")

    response = TestClient(app, raise_server_exceptions=False).get("/boom")

    assert response.status_code == 500
    assert response.json() == {"detail": "Database operation failed"}
    assert "super-secret" not in response.text

