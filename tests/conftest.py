from collections.abc import Generator
from datetime import date
from decimal import Decimal
from typing import Protocol

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db
from app.db import Base
from app.main import app
from app.models import Budget, CategoryRule, Expense  # noqa: F401


class AddExpense(Protocol):
    def __call__(
        self,
        amount: str,
        category: str,
        spent_on: date,
        merchant: str | None = None,
        currency: str = "EUR",
    ) -> Expense:
        pass


class AddBudget(Protocol):
    def __call__(self, category: str, monthly_limit: str, currency: str = "EUR") -> Budget:
        pass


class CreateExpense(Protocol):
    def __call__(self, raw_text: str, source: str = "card") -> dict:
        pass


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def add_expense(db_session: Session) -> AddExpense:
    def _add_expense(
        amount: str,
        category: str,
        spent_on: date,
        merchant: str | None = None,
        currency: str = "EUR",
    ) -> Expense:
        expense = Expense(
            amount=Decimal(amount),
            currency=currency,
            category=category,
            merchant=merchant,
            date=spent_on,
            description=f"{category} expense",
            source="card",
        )
        db_session.add(expense)
        db_session.commit()
        db_session.refresh(expense)
        return expense

    return _add_expense


@pytest.fixture()
def add_budget(db_session: Session) -> AddBudget:
    def _add_budget(category: str, monthly_limit: str, currency: str = "EUR") -> Budget:
        budget = Budget(
            category=category,
            monthly_limit=Decimal(monthly_limit),
            currency=currency,
        )
        db_session.add(budget)
        db_session.commit()
        db_session.refresh(budget)
        return budget

    return _add_budget


@pytest.fixture()
def create_expense(client: TestClient) -> CreateExpense:
    def _create_expense(raw_text: str, source: str = "card") -> dict:
        response = client.post("/expenses", json={"raw_text": raw_text, "source": source})
        assert response.status_code == 201
        return response.json()

    return _create_expense
