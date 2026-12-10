"""FastAPI control plane, including owner-authorized YouTube OAuth callback."""
import hmac
import json
import time
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from google_auth_oauthlib.flow import Flow

from app.config import settings
from app.scheduler import build_weekly_plan
from app.schedule import upcoming_slots
from app.queue import initialize, enqueue, list_jobs
from app.youtube import SCOPES
from app.usage import image_usage_snapshot

@asynccontextmanager
async def lifespan(app):
    initialize()
    yield


app = FastAPI(title="Horror Studio Automation", version="0.3.0", lifespan=lifespan)


@app.get("/health")
def health():
    return {"ok": True, "service": "horror-studio-automation", "timezone": settings.app_timezone}


@app.get("/usage")
def usage(authorization: str | None = Header(default=None)):
    _authorize(authorization.removeprefix("Bearer ") if authorization else None)
    return image_usage_snapshot(settings.cloudflare_daily_image_limit)


@app.get("/schedule/preview")
def schedule_preview():
    return {"weekly_template": build_weekly_plan(settings), "upcoming_slots": upcoming_slots(14)}


class JobRequest(BaseModel):
    kind: str
    payload: dict = Field(default_factory=dict)
    scheduled_at: str | None = None


def _authorize(token: str | None):
    expected = getattr(settings, "admin_api_token", "")
    if not expected or token != expected:
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.post("/jobs")
def create_job(req: JobRequest, authorization: str | None = Header(default=None)):
    _authorize(authorization.removeprefix("Bearer ") if authorization else None)
    try:
        return enqueue(req.kind, req.payload, req.scheduled_at)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/jobs")
def jobs(authorization: str | None = Header(default=None)):
    _authorize(authorization.removeprefix("Bearer ") if authorization else None)
    return {"jobs": list_jobs()}


def _oauth_state_path() -> Path:
    return Path(settings.youtube_oauth_state_file)


def _store_oauth_state(state: str, code_verifier: str | None = None):
    path = _oauth_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "state": state,
        "code_verifier": code_verifier,
        "created_at": time.time(),
    }), encoding="utf-8")
    path.chmod(0o600)


def _valid_oauth_state(state: str) -> dict | None:
    path = _oauth_state_path()
    if not path.is_file():
        return None
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        age = time.time() - float(saved.get("created_at", 0))
        if age < 0 or age > 900:
            path.unlink(missing_ok=True)
            return None
        if not hmac.compare_digest(str(saved.get("state", "")), str(state)):
            return None
        return saved
    except (ValueError, OSError, json.JSONDecodeError):
        return None


@app.get("/oauth/youtube/start")
def youtube_oauth_start(authorization: str | None = Header(default=None)):
    _authorize(authorization.removeprefix("Bearer ") if authorization else None)
    client_file = Path(settings.youtube_client_secrets_file)
    if not client_file.is_file():
        raise HTTPException(status_code=503, detail="YouTube OAuth client JSON is missing from /secrets.")
    if not settings.youtube_oauth_redirect_uri:
        raise HTTPException(status_code=503, detail="Set YOUTUBE_OAUTH_REDIRECT_URI to the public callback URL.")
    if not (
        settings.youtube_oauth_redirect_uri.startswith("https://")
        or settings.youtube_oauth_redirect_uri.startswith("http://localhost")
    ):
        raise HTTPException(status_code=503, detail="YouTube OAuth callback must use HTTPS (localhost is allowed for development).")
    try:
        flow = Flow.from_client_secrets_file(str(client_file), scopes=SCOPES)
        flow.redirect_uri = settings.youtube_oauth_redirect_uri
        url, state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not start YouTube OAuth: {exc}")
    _store_oauth_state(state, getattr(flow, "code_verifier", None))
    return {"authorization_url": url, "expires_in_seconds": 900}


@app.get("/oauth/youtube/callback", response_class=HTMLResponse)
def youtube_oauth_callback(code: str | None = None, state: str | None = None,
                           error: str | None = None):
    if error:
        raise HTTPException(status_code=400, detail=f"Google authorization was declined: {error}")
    if not code or not state:
        raise HTTPException(status_code=400, detail="OAuth code or state is missing.")
    saved = _valid_oauth_state(state)
    if not saved:
        raise HTTPException(status_code=400, detail="OAuth state is invalid or expired. Start again with Telegram /auth.")
    try:
        flow = Flow.from_client_secrets_file(
            settings.youtube_client_secrets_file, scopes=SCOPES
        )
        flow.redirect_uri = settings.youtube_oauth_redirect_uri
        if saved.get("code_verifier"):
            flow.code_verifier = saved["code_verifier"]
        flow.fetch_token(code=code)
        credentials = flow.credentials
        token_path = Path(settings.youtube_token_file)
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(credentials.to_json(), encoding="utf-8")
        token_path.chmod(0o600)
        _oauth_state_path().unlink(missing_ok=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"YouTube authorization could not be saved: {exc}")
    return """<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"></head>
    <body style="font-family:Arial,sans-serif;padding:32px"><h2>Horror Studio connected</h2>
    <p>YouTube authorization was saved. You can return to Telegram; scheduled uploads can now be processed.</p></body></html>"""
