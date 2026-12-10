import base64
import json

import pytest

from app.cloudflare_images import CloudflareFluxImageProvider, CloudflareImageError


JPEG = b"\xff\xd8\xff" + b"test-image"


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


def test_decodes_cloudflare_base64_result():
    payload = json.dumps({
        "success": True,
        "result": {"image": base64.b64encode(JPEG).decode("ascii")},
        "errors": [],
    }).encode()
    assert CloudflareFluxImageProvider._decode_image_response(payload) == JPEG


def test_rejects_empty_prompt():
    provider = CloudflareFluxImageProvider(account_id="a", api_token="b")
    with pytest.raises(ValueError, match="cannot be empty"):
        provider.generate_scene(" ", "/tmp/unused.jpg")


def test_requires_credentials():
    provider = CloudflareFluxImageProvider(account_id="", api_token="")
    with pytest.raises(CloudflareImageError, match="not configured"):
        provider.generate_scene("A haunted house", "/tmp/unused.jpg")


def test_rejects_error_envelope():
    payload = json.dumps({
        "success": False,
        "errors": [{"message": "daily quota reached"}],
    }).encode()
    with pytest.raises(CloudflareImageError, match="daily quota reached"):
        CloudflareFluxImageProvider._decode_image_response(payload)


def test_generates_and_writes_image(monkeypatch, tmp_path):
    import app.cloudflare_images as module

    payload = json.dumps({
        "success": True,
        "result": {"image": base64.b64encode(JPEG).decode("ascii")},
    }).encode()
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        captured["body"] = json.loads(request.data.decode())
        captured["authorization"] = request.get_header("Authorization")
        return FakeResponse(payload)

    reserved = []
    monkeypatch.setattr(module, "reserve_image_slot", lambda limit: reserved.append(limit))
    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    output = tmp_path / "scene-01.jpg"
    provider = CloudflareFluxImageProvider(
        account_id="account", api_token="secret", steps=4
    )
    assert provider.generate_scene("A cinematic haunted mansion", str(output)) == str(output)
    assert output.read_bytes() == JPEG
    assert captured["url"].endswith("/ai/run/@cf/black-forest-labs/flux-1-schnell")
    assert captured["body"] == {"prompt": "A cinematic haunted mansion", "steps": 4}
    assert captured["authorization"] == "Bearer secret"
    assert reserved == [module.settings.cloudflare_daily_image_limit]


def test_uses_configured_step_count(monkeypatch):
    import app.cloudflare_images as module

    monkeypatch.setattr(module.settings, "cloudflare_image_steps", 6)
    provider = CloudflareFluxImageProvider(account_id="a", api_token="b")
    assert provider.steps == 6



def test_daily_budget_blocks_request_before_cloudflare(monkeypatch, tmp_path):
    import app.cloudflare_images as module
    from app.usage import DailyImageBudgetExceeded

    monkeypatch.setattr(module, "reserve_image_slot",
                        lambda limit: (_ for _ in ()).throw(DailyImageBudgetExceeded("cap reached")))
    monkeypatch.setattr(module, "urlopen",
                        lambda *a, **k: pytest.fail("Cloudflare must not be called over budget"))
    provider = CloudflareFluxImageProvider(account_id="a", api_token="b")
    with pytest.raises(DailyImageBudgetExceeded, match="cap reached"):
        provider.generate_scene("A haunted house", str(tmp_path / "unused.jpg"))


def test_cloudflare_daily_quota_error_is_deferred(monkeypatch, tmp_path):
    import io
    import urllib.error
    import app.cloudflare_images as module
    from app.usage import DailyImageBudgetExceeded

    monkeypatch.setattr(module, "reserve_image_slot", lambda limit: None)
    error = urllib.error.HTTPError(
        "https://api.cloudflare.com", 429, "quota", {}, io.BytesIO(
            b'{"errors":[{"message":"daily free allocation of 10,000 neurons exhausted"}]}'
        )
    )
    monkeypatch.setattr(module, "urlopen", lambda *a, **k: (_ for _ in ()).throw(error))
    provider = CloudflareFluxImageProvider(account_id="a", api_token="b")
    with pytest.raises(DailyImageBudgetExceeded, match="daily free neuron allocation"):
        provider.generate_scene("A haunted house", str(tmp_path / "unused.jpg"))



def test_prompt_variants_keep_safe_scene_context():
    variants = CloudflareFluxImageProvider._prompt_variants(
        "Demonic figure in a bloody hallway beside a brass key"
    )
    assert len(variants) >= 2
    assert all(len(item) <= 2048 for item in variants)
    assert "brass key" in variants[0]
    assert "bloody" not in variants[0].lower()
    assert "demonic" not in variants[0].lower()


def test_detects_cloudflare_safety_filter_rejection():
    assert CloudflareFluxImageProvider._is_prompt_rejection(
        '{"errors":[{"code":8007,"message":"NSFW prompt"}]}'
    )


def test_error_envelope_classifies_safety_rejection():
    from app.cloudflare_images import CloudflarePromptRejected

    payload = json.dumps({
        "success": False,
        "errors": [{"code": 8007, "message": "NSFW prompt"}],
    }).encode()
    with pytest.raises(CloudflarePromptRejected):
        CloudflareFluxImageProvider._decode_image_response(payload)
