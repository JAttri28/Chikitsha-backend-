import json
from urllib.parse import urlsplit

from langgraph.graph import END, START, StateGraph
from openai import OpenAI, OpenAIError

from app.ai_agent.config import agent_settings
from app.ai_agent.prompts import ANALYSIS_PROMPT, CHAT_PROMPT, SYSTEM_PROMPT
from app.ai_agent.safety import detect_emergency, emergency_response
from app.ai_agent.state import AgentState


class AgentUnavailable(RuntimeError):
    pass


def _safety(state: AgentState) -> AgentState:
    flags = detect_emergency(state["user_message"])
    state["safety_flags"] = flags
    state["safety_response"] = emergency_response(state["language"]) if flags else None
    return state


def _retrieve(state: AgentState) -> AgentState:
    return state


def _generate(state: AgentState) -> AgentState:
    if state.get("safety_response"):
        state["response"] = state["safety_response"]
        return state
    api_key = agent_settings.groq_api_key
    base_url = agent_settings.groq_base_url.strip()
    if not api_key or not api_key.strip() or not agent_settings.groq_model.strip():
        raise AgentUnavailable("The Health Agent provider is not configured.")
    try:
        parsed_base_url = urlsplit(base_url)
        _ = parsed_base_url.port
    except ValueError as error:
        raise AgentUnavailable(
            "The Health Agent provider configuration is invalid."
        ) from error
    if (
        parsed_base_url.scheme != "https"
        or not parsed_base_url.hostname
        or parsed_base_url.username
        or parsed_base_url.password
        or parsed_base_url.query
        or parsed_base_url.fragment
    ):
        raise AgentUnavailable(
            "The Health Agent provider configuration is invalid."
        )

    instruction = ANALYSIS_PROMPT if state.get("mode") == "analyze" else CHAT_PROMPT
    context = json.dumps(state.get("patient_context", {}), ensure_ascii=False, default=str)
    context = context[:agent_settings.ai_agent_max_context_chars]
    messages = [{"role": "system", "content": SYSTEM_PROMPT + "\n\n" + instruction}]
    for item in state.get("history", [])[-agent_settings.ai_agent_max_history:]:
        messages.append({"role": item["role"], "content": item["content"]})
    messages.append({"role": "user", "content": f"Authorized context:\n{context}\n\nUser request:\n{state['user_message']}"})
    try:
        client = OpenAI(api_key=api_key, base_url=base_url)
        completion = client.chat.completions.create(
            model=agent_settings.groq_model,
            messages=messages,
            temperature=0.2,
            max_tokens=1200,
        )
    except OpenAIError as error:
        raise AgentUnavailable("The Health Agent provider is temporarily unavailable.") from error
    choices = getattr(completion, "choices", None)
    message = getattr(choices[0], "message", None) if choices else None
    response = getattr(message, "content", None)
    if not isinstance(response, str) or not response.strip():
        raise AgentUnavailable(
            "The Health Agent provider returned no usable response."
        )
    state["response"] = response.strip()
    return state


def build_graph():
    graph = StateGraph(AgentState)
    graph.add_node("safety", _safety)
    graph.add_node("retrieve", _retrieve)
    graph.add_node("generate", _generate)
    graph.add_edge(START, "safety")
    graph.add_edge("safety", "retrieve")
    graph.add_edge("retrieve", "generate")
    graph.add_edge("generate", END)
    return graph.compile()


health_agent_graph = build_graph()
