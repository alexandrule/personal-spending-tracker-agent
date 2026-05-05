from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import budgets, chat, expenses, health, insights, summary, telegram
from app.core.exception_handlers import register_exception_handlers
from app.core.config import settings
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
        app.add_middleware(
            InMemoryRateLimitMiddleware,
            requests_per_minute=settings.rate_limit_per_minute,
        )
    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(chat.router)
    app.include_router(expenses.router)
    app.include_router(budgets.router)
    app.include_router(summary.router)
    app.include_router(insights.router)
    app.include_router(telegram.router)
    return app


app = create_app()
