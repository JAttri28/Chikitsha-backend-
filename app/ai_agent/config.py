from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentSettings(BaseSettings):
    groq_api_key: str | None = None
    groq_model: str = "openai/gpt-oss-120b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    ai_agent_enabled: bool = False
    ai_agent_max_history: int = 12
    ai_agent_max_context_chars: int = 18000

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


agent_settings = AgentSettings()
