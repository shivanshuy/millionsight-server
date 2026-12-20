from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    admin_user: str = "admin"
    admin_password: str = "admin123"
    admin_email: str = "admin@millionsight.local"
    session_pepper: str = "millionsight-dev-pepper"
    session_hours: int = 12
    lockout_failures: int = 5
    lockout_minutes: int = 15
    auth_rate_limit: int = 20
    auth_rate_window_seconds: int = 60
    public_base_url: str = "http://127.0.0.1:8080"
    app_origin: str = "http://127.0.0.1:5173"
    reset_minutes: int = 30
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "Millionsight <noreply@millionsight.local>"
    smtp_starttls: bool = True
    database_url: str = "sqlite:///./millionsight.db"
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"


settings = Settings()