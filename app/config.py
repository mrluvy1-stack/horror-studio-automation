from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_env: str = "development"
    app_timezone: str = "Africa/Lagos"
    database_url: str = "sqlite:///./horror_studio.db"
    telegram_bot_token: str = ""
    telegram_allowed_user_id: str = ""
    admin_api_token: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_max_output_tokens: int = 8192
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    cloudflare_image_model: str = "@cf/black-forest-labs/flux-1-schnell"
    cloudflare_image_steps: int = 4
    cloudflare_daily_image_limit: int = 80
    piper_voice_id: str = "en_US-john-medium"
    piper_data_dir: str = "/data/voices"
    piper_timeout_seconds: int = 180
    fish_api_key: str = ""
    fish_model: str = "s3-pro-free"
    fish_reference_id: str = ""
    fish_timeout_seconds: int = 180
    auto_queue_days: int = 2
    youtube_client_secrets_file: str = "/secrets/youtube-client-secret.json"
    youtube_token_file: str = "/data/youtube-token.json"
    youtube_oauth_redirect_uri: str = ""
    youtube_oauth_state_file: str = "/data/youtube-oauth-state.json"
    api_base_url: str = "http://api:8080"
    worker_base_url: str = ""
    worker_action_secret: str = ""
    shorts_per_day_weekdays: int = 2
    shorts_per_sunday: int = 3
    longform_weekday: int = 5
    shorts_publish_times: str = "10:00,18:00"
    sunday_shorts_publish_times: str = "09:00,14:00,19:00"
    longform_publish_time: str = "17:00"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
