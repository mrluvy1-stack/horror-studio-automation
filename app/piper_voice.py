"""Local Piper neural TTS adapter with distinct performed character voices."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from app.config import settings


class VoiceGenerationError(RuntimeError):
    pass


class PiperVoiceProvider:
    # Only ship voices whose current Piper commercial-use list marks as public domain.
    APPROVED_VOICES = {"en_US-john-medium", "en_US-kristin-medium", "en_US-ljspeech-medium"}
    ROLE_VOICES = {
        "narrator": "en_US-john-medium",
        "female": "en_US-kristin-medium",
        "creature": "en_US-john-medium",
    }

    def __init__(self, voice_id: str | None = None, data_dir: str | None = None,
                 timeout: int | None = None):
        self.voice_id = voice_id or settings.piper_voice_id
        self.data_dir = Path(data_dir or settings.piper_data_dir)
        self.timeout = timeout or settings.piper_timeout_seconds
        if self.voice_id not in self.APPROVED_VOICES:
            raise ValueError("Selected Piper voice is not in the project's commercial-use allowlist.")

    def _run(self, args: list[str], timeout: int):
        try:
            result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        except FileNotFoundError as exc:
            raise VoiceGenerationError("Piper TTS or FFmpeg is not installed in the worker image.") from exc
        except subprocess.TimeoutExpired as exc:
            raise VoiceGenerationError("Piper TTS exceeded its configured timeout.") from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "no diagnostic output")[-1200:]
            raise VoiceGenerationError(f"Voice processing failed: {detail}")
        return result

    def ensure_voice(self, voice_id: str | None = None):
        selected = voice_id or self.voice_id
        if selected not in self.APPROVED_VOICES:
            raise ValueError("Selected Piper voice is not in the project's commercial-use allowlist.")
        model_files = list(self.data_dir.rglob(f"{selected}.onnx")) if self.data_dir.exists() else []
        if model_files:
            return model_files[0]
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._run([
            sys.executable, "-m", "piper_tts.download_voices",
            selected, "--data-dir", str(self.data_dir),
        ], timeout=600)
        model_files = list(self.data_dir.rglob(f"{selected}.onnx"))
        if not model_files:
            raise VoiceGenerationError("Piper voice download finished but the model file is missing.")
        return model_files[0]

    def synthesize(self, text: str, destination: str, voice: str = "narrator") -> str:
        text = (text or "").strip()
        if not text:
            raise ValueError("Narration text cannot be empty.")
        if len(text) > 12000:
            raise ValueError("Narration chunk is too long for one Piper synthesis request.")
        if voice not in self.ROLE_VOICES:
            raise ValueError("Voice role must be narrator, female, or creature.")
        selected_voice = self.ROLE_VOICES[voice]
        self.ensure_voice(selected_voice)
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary_target = target.with_name(target.stem + ".partial.wav")
        temporary_target.unlink(missing_ok=True)
        self._run([
            sys.executable, "-m", "piper_tts",
            "-m", selected_voice,
            "--data-dir", str(self.data_dir),
            "-f", str(temporary_target),
            "--", text,
        ], timeout=self.timeout)
        if not temporary_target.is_file() or temporary_target.stat().st_size == 0:
            raise VoiceGenerationError("Piper completed without producing an audio file.")
        if voice == "creature":
            # Lower the pitch while compensating tempo, creating a darker performed voice.
            lowered = target.with_name(target.stem + ".lowered.wav")
            self._run([
                "ffmpeg", "-y", "-i", str(temporary_target),
                "-af", "asetrate=44100*0.78,aresample=44100,atempo=1.282",
                "-c:a", "pcm_s16le", "-ar", "44100", str(lowered),
            ], timeout=self.timeout)
            temporary_target.unlink(missing_ok=True)
            lowered.replace(target)
        else:
            temporary_target.replace(target)
        return str(target)
