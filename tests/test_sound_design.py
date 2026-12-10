from pathlib import Path
import pytest
from app.sound_design import generate_horror_ambience


def test_ambience_generates_original_audio_with_ffmpeg(monkeypatch, tmp_path):
    captured = {}
    def fake_run(command, **kwargs):
        captured["command"] = command
        Path(command[-1]).write_bytes(b"ambience")
    monkeypatch.setattr("app.sound_design.subprocess.run", fake_run)
    result = generate_horror_ambience(60, tmp_path / "bed.wav")
    assert Path(result).read_bytes() == b"ambience"
    assert "anoisesrc=color=pink" in " ".join(captured["command"])
    assert "-filter_complex" in captured["command"]


def test_ambience_duration_is_bounded(tmp_path):
    with pytest.raises(ValueError, match="between 30 and 720"):
        generate_horror_ambience(10, tmp_path / "bad.wav")
