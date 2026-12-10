"""YouTube upload adapter with optional scheduling, thumbnail, and safe cleanup.

OAuth must be completed by the channel owner. Never commit OAuth credentials.
"""
from pathlib import Path
from datetime import datetime, timedelta, timezone
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from app.storage import cleanup_after_verified_upload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def build_authorized_client(token_file: str):
    """Load and refresh an existing owner-authorized token; never opens an interactive prompt."""
    token = Path(token_file)
    if not token.is_file():
        raise RuntimeError("YouTube OAuth token is missing; complete owner authorization first.")
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request as GoogleAuthRequest
    creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(GoogleAuthRequest())
        token.write_text(creds.to_json())
        token.chmod(0o600)
    if not creds.valid:
        raise RuntimeError("YouTube OAuth token is invalid or expired; reauthorize the channel.")
    return build("youtube", "v3", credentials=creds)


def authorize(client_secrets: str, token_file: str):
    token = Path(token_file)
    if token.exists():
        try:
            return build_authorized_client(str(token))
        except Exception:
            pass
    flow = InstalledAppFlow.from_client_secrets_file(client_secrets, SCOPES)
    creds = flow.run_console()
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text(creds.to_json())
    token.chmod(0o600)
    return build("youtube", "v3", credentials=creds)


def upload_video(
    youtube,
    video_path: str,
    title: str,
    description: str,
    tags: list[str],
    privacy: str = "private",
    *,
    publish_at: str | None = None,
    thumbnail_path: str | None = None,
    workspace: str | None = None,
    cleanup: bool = False,
):
    """Upload a finished video and optionally clean its workspace after success.

    Scheduled publication uses YouTube's required private + publishAt combination.
    Cleanup is opt-in and happens only after upload and optional thumbnail setting
    have both succeeded. The caller should retain the workspace on any exception.
    """
    if publish_at:
        if privacy != "private":
            raise ValueError("Scheduled YouTube uploads must initially be private.")
        scheduled = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
        if scheduled.tzinfo is None or scheduled.utcoffset() is None:
            raise ValueError("Scheduled publication time must include a timezone.")
        if scheduled <= datetime.now(timezone.utc) + timedelta(minutes=15):
            raise ValueError("Our safety policy requires at least 15 minutes before the scheduled release to avoid an accidental immediate-public upload.")
        publish_at = scheduled.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        status = {
            "privacyStatus": "private",
            "publishAt": publish_at,
            "selfDeclaredMadeForKids": False,
        }
    else:
        status = {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        }

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": "24",
        },
        "status": status,
    }
    media = MediaFileUpload(video_path, chunksize=8 * 1024 * 1024, resumable=True)
    result = youtube.videos().insert(
        part="snippet,status", body=body, media_body=media
    ).execute()

    video_id = result.get("id") if isinstance(result, dict) else None
    if not video_id:
        raise RuntimeError("YouTube did not return a video ID; keeping production files.")

    if thumbnail_path:
        youtube.thumbnails().set(
            videoId=video_id,
            media_body=MediaFileUpload(thumbnail_path),
        ).execute()

    if cleanup:
        if not workspace:
            raise ValueError("workspace is required when cleanup=True.")
        cleanup_after_verified_upload(workspace, result, keep=("story.json",))

    return result
