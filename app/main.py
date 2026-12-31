from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    budgets,
    chat,
    expenses,
    health,
    insights,
    pfa_telegram,
    summary,
    telegram,
    web,
)
from app.api.security import require_api_key
from app.core.config import settings
from app.core.exception_handlers import register_exception_handlers
from app.core.middleware import InMemoryRateLimitMiddleware


def create_app() -> FastAPI:
    app = FastAPI(title=settings.app_name)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    if settings.rate_limit_enabled:
        # Telegram delivers every user's updates from a few addresses (and a proxy hides
        # even those), so a per-address limit would throttle all users at once. The
        # webhooks are authenticated by their secret token and limited per chat instead.
        app.add_middleware(
            InMemoryRateLimitMiddleware,
            requests_per_minute=settings.rate_limit_per_minute,
            exempt_paths=("/telegram/webhook", "/pfa/telegram/webhook"),
        )
    register_exception_handlers(app)
    app.include_router(health.router)
    # Public landing pages of the freelancer bot: no API key.
    app.include_router(web.router)
    # /health stays open for the proxy healthcheck; the Telegram webhook is
    # authenticated by its own secret token and chat allowlist.
    protected = [Depends(require_api_key)]
    app.include_router(chat.router, dependencies=protected)
    app.include_router(expenses.router, dependencies=protected)
    app.include_router(budgets.router, dependencies=protected)
    app.include_router(summary.router, dependencies=protected)
    app.include_router(insights.router, dependencies=protected)
    app.include_router(telegram.router)
    # Public PFA bookkeeping bot: its own webhook secret; answers 404 while it has no token.
    app.include_router(pfa_telegram.router)
    return app


app = create_app()
