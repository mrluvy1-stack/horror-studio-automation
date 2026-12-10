from pathlib import Path
import pytest

from app.render import render_storyboard


def test_storyboard_requires_at_least_one_scene(tmp_path):
    with pytest.raises(ValueError, match="At least one scene"):
        render_storyboard([], tmp_path / "empty.mp4")


def test_storyboard_rejects_unknown_aspect(tmp_path):
    with pytest.raises(ValueError, match="aspect"):
        render_storyboard([{}], tmp_path / "bad.mp4", aspect="square")


def test_storyboard_requires_existing_assets(tmp_path):
    scene = {"image": str(tmp_path / "missing.png"), "audio": str(tmp_path / "missing.wav"), "duration": 5}
    with pytest.raises(FileNotFoundError):
        render_storyboard([scene], tmp_path / "missing.mp4")


def test_storyboard_requires_positive_duration(tmp_path):
    image = tmp_path / "scene.png"
    audio = tmp_path / "voice.wav"
    image.write_bytes(b"fake")
    audio.write_bytes(b"fake")
    with pytest.raises(ValueError, match="positive duration"):
        render_storyboard([{"image": str(image), "audio": str(audio), "duration": 0}], tmp_path / "bad.mp4")

def test_subtitle_only_render_preserves_audio_mapping(tmp_path, monkeypatch):
    from pathlib import Path
    import app.render as renderer
    image = tmp_path / "scene.jpg"
    audio = tmp_path / "voice.mp3"
    subtitle = tmp_path / "captions.srt"
    image.write_bytes(b"image")
    audio.write_bytes(b"audio")
    subtitle.write_text("1\\n00:00:00,000 --> 00:00:02,000\\nHello\\n")
    commands = []
    monkeypatch.setattr(renderer, "_run", lambda args: commands.append([str(x) for x in args]))
    monkeypatch.setattr(renderer, "validate_render", lambda *args, **kwargs: {"ok": True})
    renderer.render_storyboard(
        [{"image": str(image), "audio": str(audio), "duration": 2}],
        tmp_path / "out.mp4", subtitles=subtitle,
    )
    final_command = commands[-1]
    assert "0:a?" in final_command
    assert "[vout]" in final_command

def test_scene_render_pads_short_audio_instead_of_truncating_video(tmp_path, monkeypatch):
    import app.render as renderer
    image = tmp_path / "scene.jpg"
    audio = tmp_path / "voice.wav"
    image.write_bytes(b"image")
    audio.write_bytes(b"audio")
    commands = []
    monkeypatch.setattr(renderer, "_run", lambda args: commands.append([str(x) for x in args]))
    monkeypatch.setattr(renderer, "validate_render", lambda *args, **kwargs: {"ok": True})
    renderer.render_storyboard(
        [{"image": str(image), "audio": str(audio), "duration": 6}],
        tmp_path / "out.mp4",
    )
    scene_command = next(cmd for cmd in commands if any("scene-0000.mp4" in arg for arg in cmd))
    assert "-af" in scene_command
    assert "apad" in scene_command
    assert "-shortest" not in scene_command


def test_render_thumbnail_uses_title_file_and_landscape_dimensions(monkeypatch, tmp_path):
    import app.render as renderer
    image = tmp_path / "scene.jpg"
    image.write_bytes(b"image")
    captured = {}
    def fake_run(command):
        captured["command"] = [str(x) for x in command]
        Path(command[-1]).write_bytes(b"thumbnail")
    monkeypatch.setattr(renderer, "_run", fake_run)
    output = tmp_path / "thumbnail.jpg"
    assert renderer.render_thumbnail(image, "The Door Beneath", output) == str(output)
    assert output.read_bytes() == b"thumbnail"
    assert "1280:720" in " ".join(captured["command"])
    assert (tmp_path / "thumbnail.title.txt").read_text() == "The Door Beneath"
