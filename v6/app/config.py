from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    # Reasoning effort and output budgets scale with the planned depth of each
    # request (brief / standard / deep). The "deep" tier uses the original
    # settings below; brief and standard use the smaller tiers.
    groq_reasoning_effort: str = "high"
    groq_agent_max_completion_tokens: int = 16384
    groq_judge_max_completion_tokens: int = 8192
    groq_router_max_completion_tokens: int = 2048
    groq_agent_tokens_brief: int = 2048
    groq_agent_tokens_standard: int = 6144
    groq_judge_tokens_brief: int = 1536
    groq_judge_tokens_standard: int = 3072
    # Judge-feedback loop: how many times a rejected specialist answer is sent
    # back with the judge's issues before it is blocked. Each round costs one
    # specialist call and one judge call.
    max_revisions: int = 1
    # Per-request spend limits. A revision runs only if its estimated cost still
    # fits; otherwise the answer is returned as it stands (or blocked).
    max_model_calls_per_request: int = 8
    request_token_budget_brief: int = 6000
    request_token_budget_standard: int = 14000
    request_token_budget_deep: int = 28000
    # Sliding conversation window, in characters (~4 characters per token).
    history_char_budget: int = 6000
    router_history_char_budget: int = 2000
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
