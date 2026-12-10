"""Scheduled YouTube uploader with duplicate-safe recovery."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.config import settings
from app.publish_queue import (
    initialize_publish_queue, claim_next_publication,
    complete_publication, fail_publication, mark_publication_uploaded,
    recover_interrupted_publications,
)
from app.youtube import build_authorized_client, upload_video
from app.storage import cleanup_after_verified_upload
from app.notifications import send_telegram_message

log = logging.getLogger("horror.publisher")
UPLOAD_SAFETY_BUFFER = timedelta(minutes=15)


def process_next_publication() -> bool:
    # Authorize before claiming so missing credentials never consume queue attempts.
    youtube = build_authorized_client(settings.youtube_token_file)
    item = claim_next_publication()
    if item is None:
        return False
    try:
        already_uploaded = bool(item.get("already_uploaded") and item.get("youtube_video_id"))
        publish_at = datetime.fromisoformat(item["publish_at"].replace("Z", "+00:00"))
        if not already_uploaded and publish_at <= datetime.now(timezone.utc) + UPLOAD_SAFETY_BUFFER:
            raise RuntimeError(
                "Scheduled release is too close or already missed; refusing an immediate public upload."
            )

        video_path = Path(item["video_path"]).resolve()
        workspace = video_path.parent
        story_path = workspace / "story.json"
        thumbnail = workspace / "thumbnail.jpg"
        warnings = []

        if already_uploaded:
            # A previous run already received a YouTube ID. Never upload the file again.
            video_id = item["youtube_video_id"]
            if thumbnail.is_file():
                try:
                    from googleapiclient.http import MediaFileUpload
                    youtube.thumbnails().set(
                        videoId=video_id, media_body=MediaFileUpload(str(thumbnail))
                    ).execute()
                except Exception as exc:
                    warnings.append(f"thumbnail: {exc}")
            try:
                cleanup_after_verified_upload(workspace, {"id": video_id}, keep=("story.json",))
            except Exception as exc:
                warnings.append(f"cleanup: {exc}")
            result = {"id": video_id}
        else:
            if not video_path.is_file() or not story_path.is_file():
                raise RuntimeError("Ready video or retained story metadata is missing.")
            story = json.loads(story_path.read_text(encoding="utf-8"))
            title = str(story.get("title", "")).strip()
            description = str(story.get("description", "")).strip()
            tags = story.get("tags") or []
            if not title or not description or not isinstance(tags, list):
                raise RuntimeError("Story metadata is incomplete; refusing upload.")

            def record_uploaded(video_id):
                mark_publication_uploaded(item["id"], video_id)

            result = upload_video(
                youtube, str(video_path), title, description, tags,
                publish_at=item["publish_at"],
                thumbnail_path=str(thumbnail) if thumbnail.is_file() else None,
                workspace=str(workspace), cleanup=True,
                on_uploaded=record_uploaded,
            )

        for key in ("_recording_warning", "_thumbnail_error", "_cleanup_error"):
            if result.get(key):
                warnings.append(f"{key[1:]}: {result[key]}")
        complete_publication(
            item["id"], result["id"],
            warning="; ".join(warnings) if warnings else None,
        )
        log.info("YouTube accepted scheduled video %s for %s", result["id"], item["publish_at"])
        message = (
            f"Horror Studio video scheduled on YouTube: https://youtu.be/{result['id']}\n"
            f"Release time: {item['publish_at']}"
        )
        if warnings:
            message += "\nNote: " + "; ".join(warnings)[:1000]
        send_telegram_message(message)
        return True
    except Exception as exc:
        status = fail_publication(item["id"], str(exc))
        if status == "failed":
            send_telegram_message(
                f"Horror Studio YouTube upload failed after its retries. Publication: {item['id']}\n{str(exc)[:1200]}"
            )
        raise


async def run_publisher():
    initialize_publish_queue()
    recovered = recover_interrupted_publications()
    if recovered:
        log.warning("Recovered %s interrupted publication(s)", recovered)
    while True:
        if not Path(settings.youtube_token_file).is_file():
            await asyncio.sleep(60)
            continue
        try:
            worked = await asyncio.to_thread(process_next_publication)
        except Exception:
            log.exception("Scheduled YouTube upload failed")
            await asyncio.sleep(30)
            continue
        if not worked:
            await asyncio.sleep(15)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_publisher())
