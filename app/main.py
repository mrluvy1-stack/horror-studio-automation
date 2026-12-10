from fastapi import FastAPI, HTTPException, Header
from pydantic import BaseModel, Field
from app.config import settings
from app.scheduler import build_weekly_plan
from app.schedule import upcoming_slots
from app.queue import initialize, enqueue, list_jobs

app = FastAPI(title="Horror Studio Automation", version="0.2.0")

@app.on_event("startup")
def startup():
    initialize()

@app.get("/health")
def health():
    return {"ok": True, "service": "horror-studio-automation", "timezone": settings.app_timezone}

@app.get("/schedule/preview")
def schedule_preview():
    return {"weekly_template":build_weekly_plan(settings),"upcoming_slots":upcoming_slots(14)}

class JobRequest(BaseModel):
    kind: str
    payload: dict = Field(default_factory=dict)
    scheduled_at: str | None = None

def _authorize(token: str | None):
    expected=getattr(settings,"admin_api_token","")
    if not expected or token != expected:
        raise HTTPException(status_code=401,detail="Unauthorized")

@app.post("/jobs")
def create_job(req: JobRequest, authorization: str | None=Header(default=None)):
    _authorize(authorization.removeprefix("Bearer ") if authorization else None)
    try: return enqueue(req.kind,req.payload,req.scheduled_at)
    except ValueError as exc: raise HTTPException(status_code=400,detail=str(exc))

@app.get("/jobs")
def jobs(authorization: str | None=Header(default=None)):
    _authorize(authorization.removeprefix("Bearer ") if authorization else None)
    return {"jobs":list_jobs()}
