import json
import pytest
from app.story import GeminiStoryProvider, StoryGenerationError, validate_storyboard


def sample(count=10):
    return {
        "title": "The Door Beneath",
        "description": "A chilling mystery.",
        "tags": ["horror", "#mystery"],
        "scenes": [
            {"narration": ("At last, the locked door opened, and the missing child came home." if i == count - 1 else f"Scene {i} unfolds in the dark."), "image_prompt": f"Dark hallway, frame {i}.", "duration": 5}
            for i in range(count)
        ],
    }


def test_validate_short_story_normalizes_fields():
    result = validate_storyboard(sample(), "short")
    assert result["kind"] == "short"
    assert result["tags"] == ["horror", "mystery"]
    assert len(result["scenes"]) == 10
    assert "Style:" in result["scenes"][0]["image_prompt"]
    assert "Recurring character reference:" in result["scenes"][0]["image_prompt"]


def test_short_requires_minimum_scene_count():
    with pytest.raises(StoryGenerationError, match="10 to 15"):
        validate_storyboard(sample(9), "short")


def test_longform_requires_40_to_60_scenes():
    with pytest.raises(StoryGenerationError, match="40 to 60"):
        validate_storyboard(sample(15), "longform")


def test_longform_runtime_must_be_8_to_12_minutes():
    data = sample(50)
    for scene in data["scenes"]:
        scene["duration"] = 10
    result = validate_storyboard(data, "longform")
    assert sum(scene["duration"] for scene in result["scenes"]) == 500
    for scene in data["scenes"]:
        scene["duration"] = 9
    with pytest.raises(StoryGenerationError, match="480 and 720"):
        validate_storyboard(data, "longform")


def test_rejects_empty_narration_and_invalid_duration():
    data = sample()
    data["scenes"][0]["narration"] = " "
    with pytest.raises(StoryGenerationError, match="no narration"):
        validate_storyboard(data, "short")
    data = sample()
    data["scenes"][0]["duration"] = 90
    with pytest.raises(StoryGenerationError, match="duration"):
        validate_storyboard(data, "short")


def test_generate_script_calls_gemini_and_validates(monkeypatch):
    data = sample()
    response = {"candidates": [{"content": {"parts": [{"text": json.dumps(data)}]}}]}
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return json.dumps(response).encode()
    def fake_urlopen(request, timeout):
        assert request.get_header("X-goog-api-key") == "secret"
        body = json.loads(request.data)
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        assert "10 to 15" in body["contents"][0]["parts"][0]["text"]
        return FakeResponse()
    monkeypatch.setattr("app.story.urlopen", fake_urlopen)
    result = GeminiStoryProvider(api_key="secret").generate_script("haunted house")
    assert result["title"] == "The Door Beneath"


def test_missing_key_fails_closed():
    with pytest.raises(StoryGenerationError, match="GEMINI_API_KEY"):
        GeminiStoryProvider(api_key="").generate_script("idea")


def test_malformed_model_output_is_rejected(monkeypatch):
    response = {"candidates": [{"content": {"parts": [{"text": "not json"}]}}]}
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return json.dumps(response).encode()
    monkeypatch.setattr("app.story.urlopen", lambda *a, **k: FakeResponse())
    with pytest.raises(StoryGenerationError, match="valid JSON"):
        GeminiStoryProvider(api_key="secret").generate_script("idea")



def test_legacy_character_voice_segments_are_ignored():
    data = sample()
    data["scenes"][0]["voice_segments"] = [
        {"text": "Scene 0.", "voice": "creature"}
    ]
    result = validate_storyboard(data, "short")
    assert result["scenes"][0]["narration"] == "Scene 0 unfolds in the dark."
    assert "voice_segments" not in result["scenes"][0]


def test_rejects_short_or_unresolved_final_scene():
    data = sample()
    data["scenes"][-1]["narration"] = "And then it happened."
    with pytest.raises(StoryGenerationError, match="at least 8 words"):
        validate_storyboard(data, "short")
    data = sample()
    data["scenes"][-1]["narration"] = "She escaped the house and ran toward the road, but then..."
    with pytest.raises(StoryGenerationError, match="unresolved cliffhanger"):
        validate_storyboard(data, "short")


def test_rejects_final_scene_without_sentence_ending():
    data = sample()
    data["scenes"][-1]["narration"] = "At last the locked door opened and the missing child came home"
    with pytest.raises(StoryGenerationError, match="complete sentence"):
        validate_storyboard(data, "short")


def test_image_prompt_keeps_scene_action_and_varies_composition():
    data = sample()
    data["scenes"][0]["image_prompt"] = (
        "Visual style: old style. Character continuity: old bible. "
        "Setting continuity: old place. Scene: Wide view of a winding road "
        "through the storm toward the abandoned monastery."
    )
    result = validate_storyboard(data, "short")
    prompt = result["scenes"][0]["image_prompt"]
    assert "winding road" in prompt
    assert "establishing wide shot" in prompt
    assert len(prompt) < 2048
    assert "old bible" not in prompt
    assert "environmental cutaway" in result["scenes"][2]["image_prompt"]

def test_story_prompt_requires_immediate_hook_and_resolved_ending():
    prompt = GeminiStoryProvider._prompt("short", "haunted lighthouse")
    assert "first spoken sentence must grab attention immediately" in prompt
    assert "Start inside the incident" in prompt
    assert "By the end of scene 2" in prompt
    assert "Answer the main story question" in prompt
    assert "Never cut away during an action" in prompt
    assert "last spoken line must be short, memorable" in prompt

