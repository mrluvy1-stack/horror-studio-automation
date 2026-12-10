"""Cloudflare Workers AI FLUX image provider.

Uses the Workers AI REST API. Credentials are read from environment-backed
Settings and must never be committed to the repository.
"""
from __future__ import annotations

import base64
import json
import logging
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.config import settings
from app.usage import reserve_image_slot

log = logging.getLogger("horror.images")


class CloudflareImageError(RuntimeError):
    """Raised when Cloudflare image generation fails."""


class CloudflarePromptRejected(CloudflareImageError):
    """Raised when Cloudflare safety filters reject an image prompt."""


class CloudflareFluxImageProvider:
    def __init__(
        self,
        account_id: str | None = None,
        api_token: str | None = None,
        model: str | None = None,
        steps: int | None = None,
        timeout: int = 180,
    ):
        self.account_id = account_id or settings.cloudflare_account_id
        self.api_token = api_token or settings.cloudflare_api_token
        self.model = model or settings.cloudflare_image_model
        self.steps = settings.cloudflare_image_steps if steps is None else steps
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(self.account_id and self.api_token)

    def generate_scene(self, prompt: str, destination: str) -> str:
        if not self.is_configured():
            raise CloudflareImageError(
                "Cloudflare Workers AI is not configured. Set CLOUDFLARE_ACCOUNT_ID "
                "and CLOUDFLARE_API_TOKEN in the private deployment environment."
            )
        prompt = (prompt or "").strip()
        if not prompt:
            raise ValueError("Image prompt cannot be empty.")
        if len(prompt) > 2048:
            raise ValueError("FLUX.1 schnell prompts must be 2048 characters or fewer.")
        if not 1 <= self.steps <= 8:
            raise ValueError("FLUX.1 schnell steps must be between 1 and 8.")

        url = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{self.account_id}/ai/run/{self.model}"
        )
        # Retry safety-filter rejections with progressively simpler, safer wording.
        variants = self._prompt_variants(prompt)
        last_rejection = None
        image_bytes = None
        for attempt, candidate in enumerate(variants, start=1):
            body = json.dumps({"prompt": candidate, "steps": self.steps}).encode("utf-8")
            reserve_image_slot(settings.cloudflare_daily_image_limit)
            request = Request(url, data=body, headers={
                "Authorization": f"Bearer {self.api_token}",
                "Content-Type": "application/json", "Accept": "application/json",
                "User-Agent": "HorrorStudioAutomation/0.1",
            }, method="POST")
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    payload = response.read()
                image_bytes = self._decode_image_response(payload)
                if attempt > 1:
                    log.warning("Scene prompt accepted after safe rewrite attempt %s", attempt)
                break
            except HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:1000]
                if exc.code == 429 and ("daily free allocation" in detail.lower() or "10,000 neurons" in detail.lower()):
                    from app.usage import DailyImageBudgetExceeded
                    raise DailyImageBudgetExceeded("Cloudflare account daily free neuron allocation is exhausted; pause until UTC reset.") from exc
                if self._is_prompt_rejection(detail):
                    last_rejection = detail
                    log.warning("Cloudflare rejected scene prompt (attempt %s/%s); trying safer wording", attempt, len(variants))
                    continue
                raise CloudflareImageError(f"Cloudflare Workers AI returned HTTP {exc.code}: {detail}") from exc
            except CloudflarePromptRejected as exc:
                last_rejection = str(exc)
                log.warning("Cloudflare rejected scene prompt (attempt %s/%s); trying safer wording", attempt, len(variants))
                continue
            except (URLError, TimeoutError) as exc:
                raise CloudflareImageError(f"Cloudflare image request failed: {exc}") from exc
        if image_bytes is None:
            raise CloudflarePromptRejected("Cloudflare safety filter rejected all safe prompt alternatives. Last response: " + str(last_rejection or "prompt rejected"))

        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary_target = target.with_name(target.name + ".partial")
        temporary_target.write_bytes(image_bytes)
        temporary_target.replace(target)
        log.info("Generated image saved to %s (%s bytes)", target, len(image_bytes))
        return str(target)

    @staticmethod
    def _prompt_variants(prompt: str) -> list[str]:
        """Create bounded, safer rewrites while preserving the scene setting."""
        import re
        cleaned = re.sub(r"\b(demonic|demon|blood|bloody|gore|gory|murder|dead body|corpse|torture|weapon|stab|wound|scream)\b", "mysterious", prompt, flags=re.IGNORECASE)
        cleaned = re.sub(r"\b(terrified|horrified|screaming|screamed)\b", "uneasy", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;")
        return list(dict.fromkeys(v[:2048] for v in [cleaned, "Cinematic atmospheric horror illustration: " + cleaned + ". Empty fictional setting, dramatic shadows, no text.", "Cinematic illustrated eerie Victorian hallway at night, antique brass key hook, thin red thread, rain-lit window, deep shadows, atmospheric mystery, painterly realism, no people, no text, no injury."] if v))

    @staticmethod
    def _is_prompt_rejection(detail: str) -> bool:
        value = (detail or "").lower().replace(" ", "")
        return '"code":8007' in value or "nsfw" in value or "safetyfilter" in value or "contentmoderation" in value or "promptrejected" in value

    @staticmethod
    def _decode_image_response(payload: bytes) -> bytes:
        if not payload:
            raise CloudflareImageError("Cloudflare returned an empty image response.")
        try:
            data = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            if payload.startswith(b"\xff\xd8\xff") or payload.startswith(b"\x89PNG\r\n\x1a\n"):
                return payload
            raise CloudflareImageError("Cloudflare returned an unrecognized response.")

        if data.get("success") is False:
            errors = data.get("errors") or []
            message = "; ".join(str(item.get("message", item)) for item in errors)
            if CloudflareFluxImageProvider._is_prompt_rejection(json.dumps(errors)):
                raise CloudflarePromptRejected(message or "Cloudflare safety filter rejected the image prompt.")
            raise CloudflareImageError(message or "Cloudflare reported image generation failure.")

        result = data.get("result", data)
        encoded = result.get("image") if isinstance(result, dict) else None
        if not encoded:
            raise CloudflareImageError("Cloudflare response did not contain an image.")
        try:
            image_bytes = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError) as exc:
            raise CloudflareImageError("Cloudflare returned invalid base64 image data.") from exc
        if not (image_bytes.startswith(b"\xff\xd8\xff") or image_bytes.startswith(b"\x89PNG\r\n\x1a\n")):
            raise CloudflareImageError("Cloudflare response was not a recognized JPEG or PNG image.")
        return image_bytes
