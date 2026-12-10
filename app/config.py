from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_env: str = "development"
    app_timezone: str = "Africa/Lagos"
    database_url: str = "sqlite:///./horror_studio.db"
    telegram_bot_token: str = ""
    telegram_allowed_user_id: str = ""
    admin_api_token: str = ""
    gemini_api_key: str = ""
    youtube_client_secrets_file: str = "/secrets/youtube-client-secret.json"
    youtube_token_file: str = "/data/youtube-token.json"
    shorts_per_day_weekdays: int = 2
    shorts_per_sunday: int = 3
    longform_weekday: int = 5
    shorts_publish_times: str = "10:00,18:00"
    sunday_shorts_publish_times: str = "09:00,14:00,19:00"
    longform_publish_time: str = "17:00"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
