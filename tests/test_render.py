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
