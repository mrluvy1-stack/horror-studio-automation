from pathlib import Path
import pytest
from app.sound_design import (
    generate_horror_ambience, generate_scene_sfx, mix_narration_with_sfx,
)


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


def test_scene_sfx_selects_rain_texture_and_writes_atomically(monkeypatch, tmp_path):
    captured = {}
    def fake_run(command, destination, timeout=180):
        captured["command"] = command
        Path(destination).write_bytes(b"sfx")
        return str(destination)
    monkeypatch.setattr("app.sound_design._run", fake_run)
    output = tmp_path / "rain.wav"
    assert generate_scene_sfx("distant rain and dripping water", 5, output) == str(output)
    assert output.read_bytes() == b"sfx"
    assert "anoisesrc=color=pink" in " ".join(captured["command"])
    assert "highpass=f=500" in " ".join(captured["command"])


def test_mix_narration_with_sfx(monkeypatch, tmp_path):
    voice = tmp_path / "voice.wav"
    sfx = tmp_path / "sfx.wav"
    voice.write_bytes(b"voice")
    sfx.write_bytes(b"sfx")
    captured = {}
    def fake_run(command, destination, timeout=180):
        captured["command"] = command
        Path(destination).write_bytes(b"mixed")
        return str(destination)
    monkeypatch.setattr("app.sound_design._run", fake_run)
    output = tmp_path / "mixed.wav"
    assert mix_narration_with_sfx(voice, sfx, output) == str(output)
    assert output.read_bytes() == b"mixed"
    assert "amix=inputs=2" in " ".join(captured["command"])


def test_scene_sfx_rejects_invalid_duration(tmp_path):
    with pytest.raises(ValueError, match="between 1 and 40"):
        generate_scene_sfx("wind", 45, tmp_path / "bad.wav")
