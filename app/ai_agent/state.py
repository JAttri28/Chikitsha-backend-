from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    user_id: str
    role: str
    patient_id: str | None
    language: str
    mode: str
    user_message: str
    history: list[dict[str, str]]
    patient_context: dict[str, Any]
    safety_flags: list[str]
    safety_response: str | None
    response: str
