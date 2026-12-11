"""YouTube upload adapter with optional scheduling, thumbnail, and safe cleanup.

OAuth must be completed by the channel owner. Never commit OAuth credentials.
"""
from pathlib import Path
from datetime import datetime, timedelta, timezone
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
    on_uploaded=None,
):
    """Upload a finished video and optionally clean its workspace after success.

    Scheduled publication uses YouTube's required private + publishAt combination.
    Cleanup is opt-in and happens only after YouTube returns a video ID. Thumbnail
    and cleanup errors are returned as warnings so the accepted upload is never
    accidentally uploaded a second time by a retry.
    """
    if publish_at:
        scheduled = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
        if scheduled.tzinfo is None or scheduled.utcoffset() is None:
            raise ValueError("Scheduled publication time must include a timezone.")
        scheduled = scheduled.astimezone(timezone.utc)
        if scheduled <= datetime.now(timezone.utc) + timedelta(minutes=15):
            # The release target has passed or is too close: publish now, but only
            # after the owner has approved the finished video in Telegram.
            status = {
                "privacyStatus": "public",
                "selfDeclaredMadeForKids": False,
            }
            publish_at = None
        else:
            if privacy != "private":
                raise ValueError("Scheduled YouTube uploads must initially be private.")
            publish_at = scheduled.isoformat().replace("+00:00", "Z")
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

    if on_uploaded:
        try:
            on_uploaded(video_id)
        except Exception as exc:
            result["_recording_warning"] = str(exc)[:500]

    if thumbnail_path:
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(thumbnail_path),
            ).execute()
        except Exception as exc:
            # The video already exists and may be scheduled; never retry the whole upload.
            result["_thumbnail_error"] = str(exc)[:500]

    if cleanup:
        if not workspace:
            result["_cleanup_error"] = "workspace is required when cleanup=True."
        else:
            try:
                cleanup_after_verified_upload(workspace, result, keep=("story.json",))
            except Exception as exc:
                # Preserve the accepted YouTube upload state even if local cleanup fails.
                result["_cleanup_error"] = str(exc)[:500]

    return result
