from pathlib import Path
import pytest
from app.piper_voice import PiperVoiceProvider, VoiceGenerationError


def test_rejects_voice_without_commercial_use_clearance(tmp_path):
    with pytest.raises(ValueError, match="commercial-use allowlist"):
        PiperVoiceProvider(voice_id="en_US-lessac-medium", data_dir=tmp_path)


def test_downloads_voice_once_and_synthesizes(monkeypatch, tmp_path):
    provider = PiperVoiceProvider(data_dir=tmp_path, timeout=10)
    model = tmp_path / "en" / "en_US" / "john" / "medium" / "en_US-john-medium.onnx"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"model")
    calls = []
    def fake_run(args, timeout):
        calls.append(args)
        Path(args[args.index("--output-file") + 1]).write_bytes(b"wav")
        class Result: returncode=0; stderr=""; stdout=""
        return Result()
    monkeypatch.setattr(provider, "_run", fake_run)
    output = provider.synthesize("The door opened.", str(tmp_path / "out.wav"))
    assert Path(output).read_bytes() == b"wav"
    assert len(calls) == 1
    assert "--model" in calls[0]
    assert "en_US-john-medium" in calls[0]


def test_empty_text_rejected(tmp_path):
    provider = PiperVoiceProvider(data_dir=tmp_path)
    with pytest.raises(ValueError, match="cannot be empty"):
        provider.synthesize("  ", str(tmp_path / "out.wav"))
