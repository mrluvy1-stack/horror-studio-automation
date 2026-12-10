"""One-shot production job entry point for GitHub Actions runners."""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
from pathlib import Path
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.config import settings
from app.usage import DailyImageBudgetExceeded
from app.story import GeminiStoryProvider
from app.cloudflare_images import CloudflareFluxImageProvider
from app.piper_voice import PiperVoiceProvider
from app.production import ProductionPipeline
from app.youtube import build_authorized_client, upload_video

log = logging.getLogger("horror.run_job")


def _worker_request(path: str, method: str = "GET", payload: dict | None = None) -> dict:
    if not settings.worker_base_url or not settings.worker_action_secret:
        raise RuntimeError("WORKER_BASE_URL and WORKER_ACTION_SECRET are required.")
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        settings.worker_base_url.rstrip("/") + path,
        data=data,
        headers={
            "Authorization": f"Bearer {settings.worker_action_secret}",
            "Content-Type": "application/json",
        },
        method=method,
    )
    try:
        with urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"Cloudflare control plane returned HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError("Could not reach the Cloudflare control plane.") from exc


def report_progress(job_id: str, percent: int, message: str):
    try:
        return _worker_request(
            f"/internal/jobs/{job_id}/progress", "POST",
            {"percent": percent, "message": message},
        )
    except Exception:
        log.warning("Could not update progress for job %s", job_id[:8])
        return None


def fetch_youtube_credentials() -> Path:
    credentials = _worker_request("/internal/youtube-token")
    token_path = Path(settings.youtube_token_file)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(json.dumps(credentials), encoding="utf-8")
    token_path.chmod(0o600)
    return token_path


def mark_job_uploaded(job_id: str, video_id: str, publish_at: str, story: dict):
    return _worker_request(
        f"/internal/jobs/{job_id}/uploaded", "POST",
        {"youtube_video_id": video_id, "publish_at": publish_at, "story": story},
    )


def report_job(job_id: str, status: str, *, video_id: str | None = None,
               publish_at: str | None = None, warning: str | None = None,
               error: str | None = None, story: dict | None = None,
               retry_at: str | None = None):
    payload = {
        "status": status,
        "youtube_video_id": video_id,
        "publish_at": publish_at,
        "warning": warning,
        "error": error,
        "story": story,
        "retry_at": retry_at,
    }
    return _worker_request(f"/internal/jobs/{job_id}/complete", "POST", payload)


def _preview_story(kind: str) -> dict:
    """Deterministic preview storyboard so rendering can be tested before API/OAuth setup."""
    if kind == "short":
        beats = [
            ("At 3:17 every morning, the old house rang its doorbell.", "A deserted Victorian house at night, rain on the porch, one warm doorbell light"),
            ("Mara lived alone. She never answered.", "A frightened young woman watching the front door from a dark staircase"),
            ("Then one night, the bell rang from inside her bedroom.", "A vintage bedroom door with a glowing brass bell mounted beside it"),
            ("Her phone showed a visitor standing behind her.", "Phone screen reflected in a mirror, shadowy figure behind a woman"),
            ("She turned. The room was empty.", "Empty bedroom, curtains moving in a cold breeze, moonlight"),
            ("The bell rang again. This time, from the wardrobe.", "Tall antique wardrobe slightly open in a dark bedroom"),
            ("A whisper came through the wood: 'You can let me out now.'", "Close view of wardrobe wood grain, thin pale fingers beneath the door"),
            ("Mara ran downstairs and opened the front door.", "Woman fleeing down a staircase toward a rain-soaked front entrance"),
            ("Outside stood Mara, soaked, smiling, and holding the house key.", "Doppelganger woman on the porch in rain, unsettling calm smile"),
            ("Behind her, the bedroom bell began to ring again.", "Dark upstairs window with a tiny glowing bell, ominous night fog"),
        ]
        duration = 5
    else:
        beats = [
            (f"The night the town lost its shadows, scene {i} began.", f"Cinematic illustrated supernatural horror scene {i}, abandoned coastal town, storm clouds, consistent visual style")
            for i in range(1, 51)
        ]
        duration = 10
    return {
        "title": "The Bell Inside the House — Horror Studio Preview",
        "description": "A short illustrated horror preview created to test the Horror Studio production pipeline.",
        "tags": ["horror", "short horror", "supernatural", "Horror Studio"],
        "visual_style": "cinematic illustrated horror, painterly realism, deep shadows, restrained cold palette",
        "character_bible": "Mara is a young adult woman with shoulder-length dark hair and a faded blue sweater; keep her appearance consistent.",
        "setting_bible": "An old Victorian house during a rainy night; keep the layout and weather consistent.",
        "scenes": [
            {"narration": narration, "image_prompt": image_prompt, "duration": duration,
             "sound_effect_prompt": "rain on old windows, distant wind, low unsettling room tone"}
            for narration, image_prompt in beats
        ],
    }


def execute_job(job_id: str, kind: str, publish_at: str, prompt: str = "", test_only: bool = False) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", job_id):
        raise ValueError("Invalid job ID.")
    if kind not in {"short", "longform"}:
        raise ValueError("kind must be short or longform.")
    if not publish_at:
        raise ValueError("publish_at is required.")

    workspace_root = Path(os.getenv("JOB_WORKSPACE_ROOT", "/tmp/horror-studio"))
    workspace = (workspace_root / job_id).resolve()
    workspace_root = workspace_root.resolve()
    if workspace_root not in workspace.parents:
        raise ValueError("Job workspace escaped its root directory.")
    workspace.mkdir(parents=True, exist_ok=True)
    try:
        stored = _worker_request(f"/internal/jobs/{job_id}")
        if stored.get("story_json") and not (workspace / "story.json").is_file():
            (workspace / "story.json").write_text(stored["story_json"], encoding="utf-8")
    except Exception:
        # New jobs have no stored script yet; normal production can proceed.
        pass

    uploaded_video_id = None
    story = None
    try:
        if test_only:
            (workspace / "story.json").write_text(json.dumps(_preview_story(kind), ensure_ascii=False, indent=2), encoding="utf-8")
            token_path = None
        else:
            token_path = fetch_youtube_credentials()
            # Validate owner consent before spending image-generation budget.
            build_authorized_client(str(token_path))

        pipeline = ProductionPipeline(
            GeminiStoryProvider(),
            CloudflareFluxImageProvider(),
            PiperVoiceProvider(
                voice_id=settings.piper_voice_id,
                data_dir=settings.piper_data_dir,
                timeout=settings.piper_timeout_seconds,
            ),
            progress_callback=None if test_only else (lambda percent, message: report_progress(job_id, percent, message)),
        )
        video_path = Path(pipeline.produce(
            {"kind": kind, "payload": {"prompt": prompt}},
            workspace,
        ))
        story_path = workspace / "story.json"
        story = json.loads(story_path.read_text(encoding="utf-8"))
        if test_only:
            log.info("Preview video rendered successfully: %s", video_path)
            return {"job_id": job_id, "preview_video": str(video_path), "title": story["title"]}
        thumbnail = workspace / "thumbnail.jpg"
        youtube = build_authorized_client(str(token_path))
        result = upload_video(
            youtube,
            str(video_path),
            story["title"],
            story["description"],
            story.get("tags", []),
            publish_at=publish_at,
            thumbnail_path=str(thumbnail) if thumbnail.is_file() else None,
            workspace=str(workspace),
            cleanup=True,
            on_uploaded=lambda video_id: mark_job_uploaded(job_id, video_id, publish_at, story),
        )
        uploaded_video_id = result.get("id")
        if not uploaded_video_id:
            raise RuntimeError("YouTube did not return a video ID.")
        warnings = [
            f"{key[1:]}: {result[key]}"
            for key in ("_thumbnail_error", "_cleanup_error", "_recording_warning")
            if result.get(key)
        ]
        report_job(
            job_id, "scheduled", video_id=uploaded_video_id,
            publish_at=publish_at, warning="; ".join(warnings) if warnings else None,
            story=story,
        )
        log.info("Scheduled YouTube video %s for %s", uploaded_video_id, publish_at)
        return {"job_id": job_id, "youtube_video_id": uploaded_video_id, "publish_at": publish_at}
    except DailyImageBudgetExceeded as exc:
        retry_at = (
            datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            + timedelta(days=1)
        ).isoformat()
        try:
            if story is None and (workspace / "story.json").is_file():
                story = json.loads((workspace / "story.json").read_text(encoding="utf-8"))
            report_job(
                job_id, "deferred", retry_at=retry_at,
                error=str(exc)[:1800], story=story,
            )
        except Exception:
            log.exception("Could not defer quota-limited job %s", job_id)
            raise
        log.warning("Deferred job %s until %s", job_id, retry_at)
        return {"job_id": job_id, "deferred_until": retry_at}
    except Exception as exc:
        if uploaded_video_id:
            # The video already exists on YouTube. Never report it as retryable or re-upload it.
            log.exception("YouTube accepted video %s, but final callback failed", uploaded_video_id)
            raise
        try:
            if story is None and (workspace / "story.json").is_file():
                story = json.loads((workspace / "story.json").read_text(encoding="utf-8"))
            report_job(job_id, "failed", error=str(exc)[:1800], story=story)
        except Exception:
            log.exception("Could not report failed production job %s to Cloudflare", job_id)
        raise


def main():
    parser = argparse.ArgumentParser(description="Run one Horror Studio production job.")
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--kind", required=True, choices=("short", "longform"))
    parser.add_argument("--publish-at", required=True)
    parser.add_argument("--prompt", default="")
    parser.add_argument("--test-only", action="store_true", help="Render a preview without YouTube OAuth or upload")
    args = parser.parse_args()
    result = execute_job(args.job_id, args.kind, args.publish_at, args.prompt, test_only=args.test_only)
    print(json.dumps(result))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
