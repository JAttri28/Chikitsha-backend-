import uuid
from typing import Literal
from pydantic import BaseModel, Field


class AgentChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    patient_id: uuid.UUID | None = None
    conversation_id: uuid.UUID | None = None
    language: Literal["en", "hi", "ta"] = "en"
    mode: Literal["chat", "analyze"] = "chat"


class AgentMessageResponse(BaseModel):
    id: uuid.UUID
    sender: str
    content: str
    created_at: object


class AgentConversationResponse(BaseModel):
    id: uuid.UUID
    patient_id: uuid.UUID | None
    role: str
    language: str
    mode: str
    title: str | None
    updated_at: object
