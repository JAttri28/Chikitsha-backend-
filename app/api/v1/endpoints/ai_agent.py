import uuid
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.ai_agent.schemas import AgentChatRequest
from app.ai_agent.service import HealthAgentService
from app.core.dependencies import get_current_user
from app.database.session import get_db
from app.models import AIConversation, AIMessage, User

router = APIRouter(prefix="/ai-agent", tags=["Health Agent"])
service = HealthAgentService()


@router.post("/chat")
def chat(request: AgentChatRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return service.chat(db, current_user, request)


@router.get("/conversations")
def conversations(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return service.conversations(db, current_user)


@router.get("/conversations/{conversation_id}/messages")
def messages(conversation_id: uuid.UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return service.messages(db, current_user, conversation_id)
