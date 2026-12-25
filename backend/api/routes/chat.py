"""Settlement copilot endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from backend.agents.copilot import CopilotSession
from backend.api.chat_limits import limit_questions
from backend.api.dependencies import get_copilot
from backend.api.schemas import ChatRequest, ChatResponse

router = APIRouter(prefix="/api", tags=["copilot"])


@router.post(
    "/chat", response_model=ChatResponse, dependencies=[Depends(limit_questions)]
)
def chat(body: ChatRequest, copilot: Annotated[CopilotSession, Depends(get_copilot)]):
    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="message must not be empty")
    return ChatResponse(reply=copilot.ask(message, session_id=body.session_id))
