from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import get_expense_parser, get_expense_service
from app.api.validation import validate_date_range
from app.domain.categories import ExpenseCategory
from app.domain.source import ExpenseSource
from app.schemas.expense import ExpenseIngestRequest, ExpenseListResponse, ExpenseParseRequest, ExpenseRead
from app.schemas.parser import ExpenseParseResult
from app.services.expense_service import ExpenseService
from app.services.expense_parser import AsyncExpenseParser

router = APIRouter(prefix="/expenses", tags=["expenses"])


@router.post("/parse", response_model=ExpenseParseResult)
async def parse_expense(
    payload: ExpenseParseRequest,
    service: ExpenseService = Depends(get_expense_service),
    parser: AsyncExpenseParser = Depends(get_expense_parser),
) -> ExpenseParseResult:
    return await service.parse_expense(
        raw_text=payload.raw_text,
        parser=parser,
        current_date=payload.current_date,
    )


@router.get("", response_model=ExpenseListResponse)
def list_expenses(
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    category: ExpenseCategory | None = Query(default=None),
    source: ExpenseSource | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    service: ExpenseService = Depends(get_expense_service),
) -> ExpenseListResponse:
    validate_date_range(date_from, date_to)
    items = service.list_expenses(
        date_from=date_from,
        date_to=date_to,
        category=category,
        source=source,
        limit=limit,
        offset=offset,
    )
    total = service.count_expenses(
        date_from=date_from,
        date_to=date_to,
        category=category,
        source=source,
    )
    return ExpenseListResponse(items=items, total=total, limit=limit, offset=offset)


@router.post("", response_model=ExpenseRead, status_code=status.HTTP_201_CREATED)
async def create_expense(
    payload: ExpenseIngestRequest,
    service: ExpenseService = Depends(get_expense_service),
    parser: AsyncExpenseParser = Depends(get_expense_parser),
) -> ExpenseRead:
    try:
        return await service.create_expense_from_raw_text(
            raw_text=payload.raw_text,
            source=payload.source,
            parser=parser,
            current_date=payload.current_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/{expense_id}", response_model=ExpenseRead)
def get_expense(
    expense_id: UUID,
    service: ExpenseService = Depends(get_expense_service),
) -> ExpenseRead:
    expense = service.get_expense(expense_id)
    if expense is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Expense not found")
    return expense


@router.delete("/{expense_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_expense(
    expense_id: UUID,
    service: ExpenseService = Depends(get_expense_service),
) -> None:
    deleted = service.delete_expense(expense_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Expense not found")
