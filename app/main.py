from fastapi import FastAPI

from app.api.routes import chat, expenses, health, summary
from app.core.config import settings


def create_app() -> FastAPI:
    app = FastAPI(title=settings.app_name)
    app.include_router(health.router)
    app.include_router(chat.router)
    app.include_router(expenses.router)
    app.include_router(summary.router)
    return app


app = create_app()
