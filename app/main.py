from fastapi import FastAPI
from app.config import settings
from app.scheduler import build_weekly_plan

app = FastAPI(title="Horror Studio Automation", version="0.1.0")

@app.get("/health")
def health():
    return {"ok": True, "service": "horror-studio-automation", "timezone": settings.app_timezone}

@app.get("/schedule/preview")
def schedule_preview():
    return build_weekly_plan(settings)
