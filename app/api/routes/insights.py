from datetime import date

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_insights_service
from app.api.validation import validate_date_range
from app.schemas.insights import InsightsResponse
from app.services.insights_service import InsightsService

router = APIRouter(prefix="/insights", tags=["insights"])


@router.get("", response_model=InsightsResponse)
def get_insights(
    date_from: date,
    date_to: date,
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    service: InsightsService = Depends(get_insights_service),
) -> InsightsResponse:
    validate_date_range(date_from, date_to)
    return service.get_insights(date_from=date_from, date_to=date_to, currency=currency)
