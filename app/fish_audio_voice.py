"""Fish Audio neural narration provider using its REST TTS API."""
from __future__ import annotations

import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class FishAudioError(RuntimeError):
    pass


class FishAudioVoiceProvider:
    """Single consistent narrator; uses Fish Audio's S3 model and a selectable reference voice."""

    def __init__(self, api_key: str, model: str = "s3-pro-free",
                 reference_id: str = "", timeout: int = 180):
        self.api_key = (api_key or "").strip()
        self.model = (model or "s3-pro-free").strip()
        self.reference_id = (reference_id or "").strip()
        self.timeout = int(timeout)
        if not self.api_key:
            raise ValueError("FISH_API_KEY is required for Fish Audio narration.")
        if self.model not in {"s3-pro-free", "s3-pro"}:
            raise ValueError("FISH_MODEL must be s3-pro-free or s3-pro.")

    def synthesize(self, text: str, destination: str, voice: str = "narrator") -> str:
        text = (text or "").strip()
        if not text:
            raise ValueError("Narration text cannot be empty.")
        if len(text) > 12000:
            raise ValueError("Narration chunk is too long for one Fish Audio request.")
        if voice != "narrator":
            raise ValueError("Horror Studio uses one narrator voice for all spoken lines.")
        payload = {"text": text, "format": "wav"}
        if self.reference_id:
            payload["reference_id"] = self.reference_id
        request = Request(
            "https://api.fish.audio/v1/tts",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "model": self.model,
                "User-Agent": "HorrorStudioAutomation/1.0",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                audio = response.read()
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1000]
            raise FishAudioError(f"Fish Audio returned HTTP {exc.code}: {detail}") from exc
        except URLError as exc:
            raise FishAudioError(f"Could not reach Fish Audio: {exc.reason}") from exc
        if not audio or audio[:4] != b"RIFF":
            raise FishAudioError("Fish Audio did not return a valid WAV audio response.")
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.stem + ".partial.wav")
        temporary.write_bytes(audio)
        temporary.replace(target)
        return str(target)
