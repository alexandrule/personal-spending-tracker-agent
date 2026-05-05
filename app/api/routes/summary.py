from datetime import date

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_summary_service
from app.api.validation import validate_date_range
from app.schemas.summary import CategorySummaryResponse, MonthlySummaryResponse
from app.services.summary_service import SummaryService

router = APIRouter(prefix="/summary", tags=["summary"])


@router.get("/monthly", response_model=MonthlySummaryResponse)
def monthly_summary(
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    service: SummaryService = Depends(get_summary_service),
) -> MonthlySummaryResponse:
    return service.monthly_summary(year=year, month=month, currency=currency)


@router.get("/category", response_model=CategorySummaryResponse)
def category_summary(
    date_from: date,
    date_to: date,
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    service: SummaryService = Depends(get_summary_service),
) -> CategorySummaryResponse:
    validate_date_range(date_from, date_to)
    return service.category_summary(date_from=date_from, date_to=date_to, currency=currency)
