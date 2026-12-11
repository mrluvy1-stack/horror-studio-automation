"""End-to-end storyboard production orchestration."""
from __future__ import annotations

import json
from pathlib import Path

from app.render import probe_media, render_storyboard, render_thumbnail
from app.story import validate_storyboard
from app.sound_design import (
    generate_horror_ambience, generate_scene_sfx, mix_narration_with_sfx,
)


class ProductionError(RuntimeError):
    pass


class ProductionPipeline:
    def __init__(self, story_provider, image_provider, voice_provider, renderer=None,
                 progress_callback=None):
        self.story_provider = story_provider
        self.image_provider = image_provider
        self.voice_provider = voice_provider
        self.renderer = renderer or render_storyboard
        self.progress_callback = progress_callback

    def _progress(self, percent: int, message: str):
        if self.progress_callback:
            try:
                self.progress_callback(max(0, min(100, int(percent))), str(message)[:180])
            except Exception:
                pass

    def _synthesize_scene_voice(self, scene: dict, destination: Path):
        # One narrator performs every spoken line; character identity is conveyed
        # by the writing, while separate nonverbal SFX provide the horror texture.
        self.voice_provider.synthesize(scene["narration"], str(destination))

    def produce(self, job: dict, workspace: str | Path) -> str:
        kind = job.get("kind")
        if kind not in {"short", "longform"}:
            raise ProductionError("Production job kind must be short or longform.")
        workspace = Path(workspace).resolve()
        workspace.mkdir(parents=True, exist_ok=True)
        self._progress(3, "Preparing horror storyboard")
        prompt = str((job.get("payload") or {}).get("prompt", "")).strip()
        story_file = workspace / "story.json"
        if story_file.is_file():
            try:
                story = json.loads(story_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ProductionError("Saved storyboard is unreadable; refusing to overwrite it.") from exc
        else:
            story = self.story_provider.generate_script(prompt, kind=kind)
        story = validate_storyboard(story, kind)
        self._progress(10, "Storyboard ready; generating scenes")
        if not story_file.is_file():
            temporary_story = story_file.with_suffix(".json.tmp")
            temporary_story.write_text(json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary_story.replace(story_file)

        scenes = []
        subtitle_entries = []
        elapsed = 0.0
        for index, scene in enumerate(story["scenes"], start=1):
            image_path = workspace / f"scene-{index:03d}.jpg"
            audio_path = workspace / f"scene-{index:03d}.wav"
            sfx_path = workspace / f"scene-{index:03d}-sfx.wav"
            mixed_audio_path = workspace / f"scene-{index:03d}-mix.wav"
            if not image_path.is_file() or image_path.stat().st_size == 0:
                self.image_provider.generate_scene(scene["image_prompt"], str(image_path))
            if not audio_path.is_file() or audio_path.stat().st_size == 0:
                self._synthesize_scene_voice(scene, audio_path)
            if not image_path.is_file() or image_path.stat().st_size == 0:
                raise ProductionError(f"Image provider did not create scene {index}.")
            if not audio_path.is_file() or audio_path.stat().st_size == 0:
                raise ProductionError(f"Voice provider did not create scene {index} audio.")
            audio_info = probe_media(audio_path)
            audio_duration = float(audio_info.get("format", {}).get("duration", 0))
            if audio_duration <= 0:
                raise ProductionError(f"Scene {index} audio has no valid duration.")
            duration = max(float(scene["duration"]), audio_duration + 0.15)
            if not sfx_path.is_file() or sfx_path.stat().st_size == 0:
                generate_scene_sfx(scene["sound_effect_prompt"], duration, sfx_path)
            if not mixed_audio_path.is_file() or mixed_audio_path.stat().st_size == 0:
                mix_narration_with_sfx(audio_path, sfx_path, mixed_audio_path)
            scenes.append({"image": str(image_path), "audio": str(mixed_audio_path), "duration": duration})
            subtitle_entries.append((elapsed, elapsed + duration, scene["narration"]))
            elapsed += duration
            self._progress(10 + int(index / len(story["scenes"]) * 75),
                           f"Scene {index}/{len(story['scenes'])} complete")

        if kind == "short" and elapsed > 60:
            raise ProductionError("Narration makes this Short exceed 60 seconds.")
        if kind == "longform" and elapsed > 720:
            raise ProductionError("Narration makes this long-form video exceed 12 minutes.")

        subtitle_path = workspace / "captions.srt"
        subtitle_path.write_text(self._make_srt(subtitle_entries), encoding="utf-8")
        output_path = workspace / "final.mp4"
        aspect = "vertical" if kind == "short" else "horizontal"
        ambience_path = workspace / "horror-ambience.wav"
        generate_horror_ambience(elapsed, ambience_path)
        self._progress(88, "Rendering video and captions")
        self.renderer(scenes, output_path, aspect=aspect, music=ambience_path, subtitles=subtitle_path)
        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise ProductionError("Renderer did not produce a non-empty final video.")
        if kind == "longform":
            self._progress(96, "Designing cinematic long-form thumbnail")
            thumbnail_art = workspace / "thumbnail-art.jpg"
            # Create a dedicated wide thumbnail image from the film's opening
            # visual, rather than reusing a random video frame.
            opening_visual = story["scenes"][0]["image_prompt"]
            thumbnail_prompt = (
                "Create a striking 16:9 YouTube horror movie thumbnail image, "
                "cinematic photorealistic illustrated horror poster, one instantly "
                "readable central mystery, dramatic face or ominous silhouette, "
                "strong foreground/background separation, deep shadows, controlled "
                "crimson accents, high contrast, crisp focal subject, atmospheric "
                "fog and cinematic lighting. Compose the subject on the right half "
                "and leave uncluttered darker negative space on the left for large "
                "title lettering. No words, no letters, no logos, no watermark. "
                f"Film title: {story['title'][:90]}. Visual concept: {opening_visual[:900]}"
            )
            try:
                self.image_provider.generate_scene(thumbnail_prompt[:2048], str(thumbnail_art))
                thumbnail_source = thumbnail_art
            except Exception:
                # Preserve delivery if a separate thumbnail image call is unavailable.
                thumbnail_source = workspace / "scene-001.jpg"
                self._progress(97, "Using opening scene as thumbnail fallback")
            render_thumbnail(thumbnail_source, story["title"], workspace / "thumbnail.jpg",
                             brand="HORROR STUDIO")
        self._progress(100, "Video passed media checks")
        return str(output_path)

    @staticmethod
    def _make_srt(entries):
        def stamp(seconds):
            millis = int(round(seconds * 1000))
            hours, millis = divmod(millis, 3_600_000)
            minutes, millis = divmod(millis, 60_000)
            secs, millis = divmod(millis, 1000)
            return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"
        blocks = []
        for index, (start, end, text) in enumerate(entries, start=1):
            safe_text = str(text).replace("-->", "→")
            blocks.append(f"{index}\n{stamp(start)} --> {stamp(end)}\n{safe_text}")
        return "\n\n".join(blocks) + "\n"
