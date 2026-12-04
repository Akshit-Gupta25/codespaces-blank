from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_reasoning_effort: str = "high"
    groq_agent_max_completion_tokens: int = 16384
    groq_judge_max_completion_tokens: int = 8192
    groq_router_max_completion_tokens: int = 2048
    groq_timeout_seconds: float = 90.0
    database_url: str = ""
    tavily_api_key: str = ""
    max_input_chars: int = 12000
    max_upload_mb: int = 20
    model_max_concurrent: int = 4
    model_requests_per_minute: int = 60
    model_queue_wait_seconds: float = 8.0
    truststore_enabled: bool = True
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

settings = Settings()
