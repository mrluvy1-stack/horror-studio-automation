"""One-shot production job entry point for GitHub Actions runners."""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import time
import uuid
from pathlib import Path
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.config import settings
from app.usage import DailyImageBudgetExceeded
from app.story import GeminiStoryProvider
from app.cloudflare_images import CloudflareFluxImageProvider
from app.piper_voice import PiperVoiceProvider
from app.fish_audio_voice import FishAudioVoiceProvider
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
            "User-Agent": "HorrorStudioAutomation/1.0 (+https://github.com/mrluvy1-stack/horror-studio-automation)",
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


def compress_for_telegram(video_path: Path) -> Path:
    """Create a mobile-friendly review copy below Telegram's hosted bot upload cap."""
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
        check=True, capture_output=True, text=True,
    )
    duration = float(probe.stdout.strip())
    if duration <= 0:
        raise RuntimeError("Cannot determine video duration for Telegram review.")
    audio_bitrate = 96_000
    target_total = 43 * 1024 * 1024 * 8
    video_bitrate = max(180_000, int(target_total / duration - audio_bitrate))
    review_path = video_path.with_name("telegram-review.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(video_path),
         "-vf", "scale=1280:1280:force_original_aspect_ratio=decrease",
         "-c:v", "libx264", "-preset", "veryfast", "-b:v", str(video_bitrate),
         "-maxrate", str(video_bitrate), "-bufsize", str(video_bitrate * 2),
         "-c:a", "aac", "-b:a", str(audio_bitrate), "-movflags", "+faststart",
         str(review_path)],
        check=True, capture_output=True, text=True,
    )
    if not review_path.is_file() or review_path.stat().st_size > 49 * 1024 * 1024:
        raise RuntimeError("Could not compress the review copy below Telegram's 50 MB upload limit.")
    return review_path


def send_review_video(job_id: str, video_path: Path, story: dict) -> None:
    """Deliver the completed MP4 to the owner; Telegram approval is required before upload."""
    boundary = "----HorrorStudio" + uuid.uuid4().hex
    title = str(story.get("title", "Horror Studio video"))[:180]
    description = str(story.get("description", ""))[:450]
    hashtags = " ".join("#" + str(tag).strip().lstrip("#").replace(" ", "") for tag in story.get("tags", [])[:8])
    caption = f"🎬 HORROR STUDIO — READY FOR REVIEW\n{title}\n\n{description}\n\n{hashtags}\n\nWatch the video, then choose Approve & schedule or Reject below."
    fields = [
        ("caption", caption),
        ("story_json", json.dumps(story, ensure_ascii=False)),
    ]
    chunks = []
    for name, value in fields:
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    delivery_path = compress_for_telegram(video_path) if video_path.stat().st_size > 49 * 1024 * 1024 else video_path
    chunks.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"video\"; filename=\"{delivery_path.name}\"\r\nContent-Type: video/mp4\r\n\r\n".encode()
    )
    with delivery_path.open("rb") as handle:
        video_bytes = handle.read()
    chunks.extend([video_bytes, f"\r\n--{boundary}--\r\n".encode()])
    payload = b"".join(chunks)
    request = Request(
        settings.worker_base_url.rstrip("/") + f"/internal/jobs/{job_id}/review-video",
        data=payload,
        headers={
            "Authorization": f"Bearer {settings.worker_action_secret}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": "HorrorStudioAutomation/1.0",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=180) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Telegram review delivery failed: {detail}") from exc
    if not result.get("ok"):
        raise RuntimeError(f"Telegram review delivery failed: {result.get('error', 'unknown error')}")


def wait_for_review(job_id: str, timeout_seconds: int = 4 * 60 * 60) -> str:
    """Wait for the owner to approve or reject the video in Telegram."""
    deadline = time.monotonic() + timeout_seconds
    last_notice = 0
    while time.monotonic() < deadline:
        job = _worker_request(f"/internal/jobs/{job_id}")
        status = job.get("status")
        if status in {"approved", "rejected"}:
            return status
        if status != "review_pending":
            raise RuntimeError(f"Unexpected review state: {status or 'missing'}")
        elapsed = int((4 * 60 * 60 - max(0, deadline - time.monotonic())) // 60)
        if elapsed >= last_notice + 15:
            report_progress(job_id, 100, "Waiting for your Telegram approval")
            last_notice = elapsed
        time.sleep(10)
    raise TimeoutError("Telegram review timed out after four hours. The video was not uploaded.")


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
            ("Mara's reflection was screaming for help—while Mara stood behind it.", "Terrifying antique mirror: the reflection of a young woman screams with both palms pressed against the inside of the glass, while the real woman stands behind her, mouth closed, cinematic wide composition"),
            ("The trapped reflection pointed at the bedroom door, then vanished.", "Over-the-shoulder view as the reflection points urgently toward a closed bedroom door before disappearing from the mirror"),
            ("Mara ran down the hallway as wet footprints appeared ahead of her.", "Dynamic full-body tracking shot of Mara sprinting down a narrow Victorian hallway, wet footprints appearing one by one ahead of her"),
            ("She froze, stunned: the footprints were coming out of her locked bedroom.", "Clear shocked reaction shot of Mara recoiling from wet footprints emerging beneath her locked bedroom door"),
            ("A pale woman behind the door whispered, 'You left me in the mirror.'", "Visible pale supernatural woman speaking through the narrow gap beneath the bedroom door, ghostly face and mouth clearly communicating, Mara listening in the foreground"),
            ("Mara walked closer, gripping the brass key she found beneath the mirror.", "Side/rear tracking shot showing Mara cautiously walking toward the mirror with a small brass key in her hand, full body and hallway visible"),
            ("Inside the glass, the ghost reached toward the key and begged to be freed.", "Point-of-view from Mara: trapped ghost inside mirror reaching toward the brass key, hands pressed to glass, clear supernatural subject"),
            ("Mara opened the mirror's hidden door, and the ghost stepped into the room.", "Medium-wide decisive action frame: Mara opens a concealed door in the antique mirror as a pale ghost steps out into the room"),
            ("The mirror shattered; the ghost dissolved peacefully into the dawn light.", "Wide aftermath shot of the mirror shattered on the floor, ghost dissolving peacefully into warm dawn light, Mara safe and visibly relieved"),
            ("Mara was free; the ghost had crossed over, and the mirror stayed dark.", "Final wide shot of Mara alone in the quiet room at sunrise, broken mirror completely dark and empty, peaceful resolved atmosphere"),
        ]
        duration = 4.5
    else:
        beats = [
            (f"The night the town lost its shadows, scene {i} began.", f"Cinematic illustrated supernatural horror scene {i}, abandoned coastal town, storm clouds, consistent visual style")
            for i in range(1, 51)
        ]
        duration = 10
    return {
        "title": "The Key That Rang at 3:17 — Horror Studio Preview",
        "description": "A complete short horror story with a hidden clue that changes what you notice on a second watch.",
        "tags": ["horror", "short horror", "supernatural", "Horror Studio"],
        "visual_style": "cinematic illustrated horror, painterly realism, deep shadows, restrained cold palette",
        "character_bible": "Mara is a young adult woman with shoulder-length dark hair and a faded blue sweater; keep her appearance consistent.",
        "setting_bible": "An old Victorian house during a rainy night; keep the layout and weather consistent.",
        "scenes": [
            {
                "narration": narration,
                "image_prompt": image_prompt,
                "duration": duration,
                "sound_effect_prompt": (
                    "demonic whisper and deep creature growl from behind the bedroom door"
                    if index == 4 else
                    "sharp mirror glass shatter, explosive crack, low impact thump, hundreds of bright glass shards scattering and tinkling across a wooden floor, short eerie room echo"
                    if index == 8 else
                    "metallic bell ring and wardrobe-like wood creak, distant rain and wind"
                    if index in {0, 3, 5, 7} else
                    "rain on old windows, distant wind, low unsettling room tone"
                ),
            }
            for index, (narration, image_prompt) in enumerate(beats)
        ],
    }


def apply_verified_longform_thumbnail(youtube, thumbnail_path: Path, video_id: str, publish_at: str) -> None:
    """Repair/verify a long-form JPEG, set it, then release the private video."""
    if not thumbnail_path.is_file() or thumbnail_path.stat().st_size < 4:
        raise RuntimeError("Required long-form thumbnail is missing or empty.")
    normalized = thumbnail_path.with_name("thumbnail-youtube.jpg")
    last_error = None
    for quality in (3, 6):
        subprocess.run([
            "ffmpeg", "-y", "-v", "error", "-i", str(thumbnail_path),
            "-frames:v", "1", "-vf",
            "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,setsar=1",
            "-q:v", str(quality), "-f", "image2", str(normalized),
        ], check=True, capture_output=True, text=True)
        if not normalized.is_file() or not (4 <= normalized.stat().st_size <= 50 * 1024 * 1024):
            raise RuntimeError("Repaired thumbnail is empty or exceeds YouTube's 50 MiB limit.")
        probe = subprocess.run([
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,width,height", "-of", "json", str(normalized),
        ], check=True, capture_output=True, text=True)
        info = json.loads(probe.stdout).get("streams", [])
        if not info or info[0].get("codec_name") != "mjpeg" or (info[0].get("width"), info[0].get("height")) != (1280, 720):
            raise RuntimeError("Thumbnail failed JPEG/1280x720 verification.")
        try:
            from googleapiclient.http import MediaFileUpload
            youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(normalized), mimetype="image/jpeg")).execute()
            last_error = None
            break
        except Exception as exc:
            last_error = exc
            detail = str(exc) + " " + str(getattr(exc, "content", b""))
            if quality == 3 and ("invalidImage" in detail or "mediaBodyRequired" in detail):
                continue
            if any(code in detail for code in ("uploadRateLimitExceeded", "backendError", "429", "503")):
                for delay in (2, 5):
                    time.sleep(delay)
                    try:
                        youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(normalized), mimetype="image/jpeg")).execute()
                        last_error = None
                        break
                    except Exception as retry_exc:
                        last_error = retry_exc
                if last_error is None:
                    break
            else:
                break
    if last_error is not None:
        raise RuntimeError("YouTube rejected the repaired thumbnail: " + str(last_error))
    scheduled = datetime.fromisoformat(publish_at.replace("Z", "+00:00")).astimezone(timezone.utc)
    if scheduled > datetime.now(timezone.utc) + timedelta(minutes=15):
        status = {"privacyStatus": "private", "publishAt": scheduled.isoformat().replace("+00:00", "Z"), "selfDeclaredMadeForKids": False}
    else:
        status = {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
    youtube.videos().update(part="status", body={"id": video_id, "status": status}).execute()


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
    if not test_only:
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
            # Do not access YouTube or upload anything before Telegram approval.
            token_path = None

        voice_provider = (
            FishAudioVoiceProvider(
                api_key=settings.fish_api_key,
                model=settings.fish_model,
                reference_id=settings.fish_reference_id,
                timeout=settings.fish_timeout_seconds,
            )
            if settings.fish_api_key else
            PiperVoiceProvider(
                voice_id=settings.piper_voice_id,
                data_dir=settings.piper_data_dir,
                timeout=settings.piper_timeout_seconds,
            )
        )
        pipeline = ProductionPipeline(
            GeminiStoryProvider(),
            CloudflareFluxImageProvider(),
            voice_provider,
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
        # The finished MP4 is sent to Telegram first. The runner waits here;
        # YouTube credentials are not fetched and no upload happens until approval.
        settings_state = _worker_request("/internal/settings")
        if not settings_state.get("auto_publish", False):
            send_review_video(job_id, video_path, story)
            review = wait_for_review(job_id)
            if review == "rejected":
                report_job(job_id, "rejected", story=story)
                return {"job_id": job_id, "status": "rejected", "uploaded": False}
        else:
            log.info("Auto-publish is enabled by the channel owner; proceeding to YouTube scheduling.")
        token_path = fetch_youtube_credentials()
        youtube = build_authorized_client(str(token_path))
        thumbnail = workspace / "thumbnail.jpg"
        result = upload_video(
            youtube,
            str(video_path),
            story["title"],
            story["description"],
            story.get("tags", []),
            publish_at=None if kind == "longform" else publish_at,
            thumbnail_path=None if kind == "longform" else (str(thumbnail) if thumbnail.is_file() else None),
            workspace=str(workspace),
            cleanup=False if kind == "longform" else True,
            on_uploaded=None if kind == "longform" else (lambda video_id: mark_job_uploaded(job_id, video_id, publish_at, story)),
        )
        uploaded_video_id = result.get("id")
        if not uploaded_video_id:
            raise RuntimeError("YouTube did not return a video ID.")
        if kind == "longform":
            apply_verified_longform_thumbnail(youtube, thumbnail, uploaded_video_id, publish_at)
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
            # The video exists but remains private until thumbnail verification succeeds.
            try:
                report_job(job_id, "failed", video_id=uploaded_video_id, error=str(exc)[:1800], story=story)
            except Exception:
                log.exception("Could not report post-upload failure for video %s", uploaded_video_id)
            log.exception("YouTube accepted video %s, but post-upload verification failed", uploaded_video_id)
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
