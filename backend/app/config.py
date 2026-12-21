"""Application settings. All secrets come from environment variables (never committed)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(BASE_DIR / ".env", BASE_DIR.parent / ".env"), extra="ignore")

    app_name: str = "Meeting-to-Execution Agent"
    environment: str = "development"  # development | test | production
    database_url: str = f"sqlite:///{BASE_DIR / 'data' / 'app.db'}"
    storage_dir: str = str(BASE_DIR / "storage")
    redis_url: str | None = None

    # Sessions / cookies
    session_ttl_minutes: int = 8 * 60
    cookie_secure: bool = False  # set true behind HTTPS
    cookie_samesite: str = "lax"
    # Demo login password for fictional seed users (not a real credential; override in .env)
    demo_password: str = "demo1234"

    # Rate limiting
    rate_limit_per_minute: int = 240
    login_rate_limit_per_minute: int = 10
    ai_rate_limit_per_minute: int = 30

    # Uploads
    max_upload_mb: int = 25

    # AI
    llm_provider: str = "auto"  # auto | ollama | external | rule_based
    ollama_base_url: str = "http://localhost:11434"
    ollama_small_model: str = "qwen2.5:3b"
    ollama_large_model: str = "qwen2.5:7b"
    llm_timeout_seconds: float = 120.0
    allow_external_llm: bool = False  # sensitive data never leaves unless explicitly enabled
    external_llm_base_url: str | None = None  # OpenAI-compatible endpoint (optional)
    external_llm_model: str | None = None
    external_llm_api_key: str | None = None
    # Shortcut that fills EXTERNAL_LLM_BASE_URL / EXTERNAL_LLM_MODEL when they are empty:
    # gemini | groq | openrouter | openai (see app/ai/providers.py PRESETS). The key is still yours, from env.
    external_llm_preset: str | None = None
    # Meeting content is treated as sensitive, so by default it never goes to an external provider. Set this
    # to true ONLY for a demo with fictional data (e.g. the seeded Nahda Logistics meetings).
    external_llm_allow_sensitive: bool = False
    # Model second opinion on prompt injection when an LLM is in use: off | grey | all (app/security/llm_guard.py)
    injection_guard: str = "grey"
    embedding_provider: str = "auto"  # auto | sentence_transformers | hashing
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    transcription_provider: str = "auto"  # auto | faster_whisper | disabled
    whisper_model: str = "small"

    # Semantic cache
    cache_similarity_threshold: float = 0.93
    cache_ttl_minutes: int = 60

    # Integrations (connected mode). Values are read from env only; never stored in DB.
    integration_mode: str = "demo"  # demo | connected
    jira_base_url: str | None = None
    jira_email: str | None = None
    jira_api_token: str | None = None
    jira_project_key: str = "OPS"
    slack_bot_token: str | None = None
    hr_api_base_url: str | None = None
    hr_api_token: str | None = None
    tool_timeout_seconds: float = 10.0

    # Scheduler
    scheduler_enabled: bool = True
    scheduler_interval_seconds: int = 300

    # Approvals
    approval_ttl_hours: int = 72

    # Observability
    otel_exporter_otlp_endpoint: str | None = None

    frontend_origin: str = "http://localhost:3000"

    @model_validator(mode="after")
    def _apply_preset(self) -> "Settings":
        if self.external_llm_preset:
            from app.ai.providers import PRESETS
            preset = PRESETS.get(self.external_llm_preset.strip().lower())
            if preset:
                self.external_llm_base_url = self.external_llm_base_url or preset["base_url"]
                self.external_llm_model = self.external_llm_model or preset["model"]
        return self

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
