import json
from pathlib import Path
import pytest
from app.production import ProductionPipeline, ProductionError


class FakeStory:
    def generate_script(self, prompt, kind="short"):
        return {
            "title": "The Whisper",
            "description": "A horror tale.",
            "tags": ["horror"],
            "scenes": [
                {"narration": ("The whisper faded as the locked school doors finally opened." if i == (14 if kind == "short" else 39) else f"Whisper {i}"), "image_prompt": f"Scene {i}, cinematic horror", "duration": 5}
                for i in range(10 if kind == "short" else 40)
            ],
        }


class FakeImage:
    def generate_scene(self, prompt, destination):
        Path(destination).write_bytes(b"fake-image")


class FakeVoice:
    def synthesize(self, text, destination, voice="narrator"):
        Path(destination).write_bytes(b"fake-audio")


def test_pipeline_builds_assets_and_storyboard(tmp_path, monkeypatch):
    def fake_probe(path):
        return {"format": {"duration": 2.5}}
    calls = {}
    def fake_ambience(duration, output):
        Path(output).write_bytes(b"ambient-audio")
        calls["ambience_duration"] = duration
        return str(output)
    def fake_render(scenes, output, aspect="vertical", music=None, subtitles=None):
        calls["scenes"] = scenes
        calls["aspect"] = aspect
        calls["music"] = music
        calls["subtitles"] = Path(subtitles).read_text()
        Path(output).write_bytes(b"rendered-video")
        return {"duration": 25, "width": 1080, "height": 1920}
    monkeypatch.setattr("app.production.probe_media", fake_probe)
    monkeypatch.setattr("app.production.generate_horror_ambience", fake_ambience)
    monkeypatch.setattr("app.production.generate_scene_sfx",
                        lambda prompt, duration, output: (Path(output).write_bytes(b"sfx") or str(output)))
    monkeypatch.setattr("app.production.mix_narration_with_sfx",
                        lambda voice, sfx, output: (Path(output).write_bytes(b"mixed") or str(output)))
    progress = []
    pipeline = ProductionPipeline(
        FakeStory(), FakeImage(), FakeVoice(), renderer=fake_render,
        progress_callback=lambda percent, message: progress.append((percent, message)),
    )
    output = pipeline.produce({"kind": "short", "payload": {"prompt": "haunted school"}}, tmp_path)
    assert Path(output).read_bytes() == b"rendered-video"
    assert len(calls["scenes"]) == 10
    assert calls["aspect"] == "vertical"
    assert Path(calls["music"]) == tmp_path / "horror-ambience.wav"
    assert calls["ambience_duration"] > 0
    assert calls["scenes"][0]["duration"] == 5.0
    assert "Whisper 0" in calls["subtitles"]
    assert json.loads((tmp_path / "story.json").read_text())["title"] == "The Whisper"
    assert progress[0][0] == 3
    assert progress[-1][0] == 100
    assert any("Scene 10/10" in message for _, message in progress)


def test_pipeline_rejects_missing_voice_assets(tmp_path, monkeypatch):
    class BrokenVoice:
        def synthesize(self, *args, **kwargs):
            return None
    monkeypatch.setattr("app.production.probe_media", lambda p: {"format": {"duration": 2}})
    pipeline = ProductionPipeline(FakeStory(), FakeImage(), BrokenVoice(), renderer=lambda *a, **k: None)
    with pytest.raises(ProductionError, match="audio"):
        pipeline.produce({"kind": "short", "payload": {}}, tmp_path)


def test_srt_timestamps_and_arrow_sanitization():
    value = ProductionPipeline._make_srt([(0, 3.25, "Wait --> there")])
    assert "00:00:00,000 --> 00:00:03,250" in value
    assert "Wait → there" in value

def test_pipeline_resumes_existing_story_images_and_audio(tmp_path, monkeypatch):
    story = FakeStory().generate_script("old story", kind="short")
    (tmp_path / "story.json").write_text(json.dumps(story), encoding="utf-8")
    for i in range(1, 11):
        (tmp_path / f"scene-{i:03d}.jpg").write_bytes(b"image")
        (tmp_path / f"scene-{i:03d}.wav").write_bytes(b"audio")
    class NoRegenerationStory:
        def generate_script(self, *args, **kwargs):
            raise AssertionError("saved story should be reused")
    class NoRegenerationImage:
        def generate_scene(self, *args, **kwargs):
            raise AssertionError("saved images should be reused")
    class NoRegenerationVoice:
        def synthesize(self, *args, **kwargs):
            raise AssertionError("saved narration should be reused")
    monkeypatch.setattr("app.production.probe_media", lambda p: {"format": {"duration": 2.5}})
    monkeypatch.setattr("app.production.generate_horror_ambience",
                        lambda duration, output: (Path(output).write_bytes(b"ambience") or str(output)))
    monkeypatch.setattr("app.production.generate_scene_sfx",
                        lambda prompt, duration, output: (Path(output).write_bytes(b"sfx") or str(output)))
    monkeypatch.setattr("app.production.mix_narration_with_sfx",
                        lambda voice, sfx, output: (Path(output).write_bytes(b"mixed") or str(output)))
    def fake_render(scenes, output, **kwargs):
        Path(output).write_bytes(b"rendered")
    pipeline = ProductionPipeline(NoRegenerationStory(), NoRegenerationImage(),
                                   NoRegenerationVoice(), renderer=fake_render)
    result = pipeline.produce({"kind": "short", "payload": {}}, tmp_path)
    assert Path(result).read_bytes() == b"rendered"



def test_pipeline_uses_one_narrator_even_for_legacy_voice_segments(tmp_path, monkeypatch):
    story = FakeStory().generate_script("old story", kind="short")
    story["scenes"][0]["voice_segments"] = [
        {"text": "Whisper 0", "voice": "creature"}
    ]
    (tmp_path / "story.json").write_text(json.dumps(story), encoding="utf-8")

    class RecordingVoice:
        def __init__(self):
            self.calls = []
        def synthesize(self, text, destination, **kwargs):
            self.calls.append((text, kwargs))
            Path(destination).write_bytes(b"fake-audio")

    voice = RecordingVoice()
    monkeypatch.setattr("app.production.probe_media", lambda p: {"format": {"duration": 2.5}})
    monkeypatch.setattr("app.production.generate_scene_sfx",
                        lambda prompt, duration, output: (Path(output).write_bytes(b"sfx") or str(output)))
    monkeypatch.setattr("app.production.mix_narration_with_sfx",
                        lambda narration, sfx, output: (Path(output).write_bytes(b"mixed") or str(output)))
    monkeypatch.setattr("app.production.generate_horror_ambience",
                        lambda duration, output: (Path(output).write_bytes(b"ambience") or str(output)))
    def render(scenes, output, **kwargs):
        Path(output).write_bytes(b"video")
    pipeline = ProductionPipeline(FakeStory(), FakeImage(), voice, renderer=render)
    pipeline.produce({"kind": "short", "payload": {}}, tmp_path)
    assert len(voice.calls) == 10
    assert voice.calls[0] == ("Whisper 0", {})
