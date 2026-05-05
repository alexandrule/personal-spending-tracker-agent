from fastapi import APIRouter, Depends, status

from app.api.deps import get_chat_service, get_extraction_service
from app.schemas.chat import ChatExpenseRequest, ChatExpenseResponse, ChatRequest, ChatResponse
from app.services.chat_service import RuleBasedChatService
from app.services.extraction_service import ExtractionService

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    service: RuleBasedChatService = Depends(get_chat_service),
) -> ChatResponse:
    return await service.handle(payload)


@router.post(
    "/expenses",
    response_model=ChatExpenseResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_expense_from_chat(
    payload: ChatExpenseRequest,
    service: ExtractionService = Depends(get_extraction_service),
) -> ChatExpenseResponse:
    return await service.create_expense_from_text(payload)
