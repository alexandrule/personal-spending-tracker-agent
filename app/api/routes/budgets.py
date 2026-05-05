from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import get_budget_service
from app.schemas.budget import BudgetCreate, BudgetRead, BudgetUpdate
from app.services.budget_service import BudgetService, DuplicateBudgetError

router = APIRouter(prefix="/budgets", tags=["budgets"])


@router.post("", response_model=BudgetRead, status_code=status.HTTP_201_CREATED)
def create_budget(
    payload: BudgetCreate,
    service: BudgetService = Depends(get_budget_service),
) -> BudgetRead:
    try:
        return service.create_budget(payload)
    except DuplicateBudgetError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("", response_model=list[BudgetRead])
def list_budgets(service: BudgetService = Depends(get_budget_service)) -> list[BudgetRead]:
    return service.list_budgets()


@router.put("/{budget_id}", response_model=BudgetRead)
def update_budget(
    budget_id: UUID,
    payload: BudgetUpdate,
    service: BudgetService = Depends(get_budget_service),
) -> BudgetRead:
    try:
        budget = service.update_budget(budget_id, payload)
    except DuplicateBudgetError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    if budget is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget not found")
    return budget


@router.delete("/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_budget(
    budget_id: UUID,
    service: BudgetService = Depends(get_budget_service),
) -> None:
    deleted = service.delete_budget(budget_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget not found")

