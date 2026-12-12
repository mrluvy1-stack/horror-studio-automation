"""Gemini story generation and strict Horror Studio storyboard validation."""
from __future__ import annotations

import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from app.config import settings


class StoryGenerationError(RuntimeError):
    pass


def validate_storyboard(data: dict, kind: str) -> dict:
    if kind not in {"short", "longform"}:
        raise ValueError("kind must be short or longform")
    if not isinstance(data, dict):
        raise StoryGenerationError("Story response must be a JSON object.")
    for field, limit in (("title", 100), ("description", 5000)):
        value = data.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise StoryGenerationError(f"Story field '{field}' is missing or invalid.")
        data[field] = value.strip()
    visual_style = str(data.get("visual_style") or "cinematic illustrated horror, realistic painterly detail, restrained color palette, dramatic shadows").strip()
    character_bible = str(data.get("character_bible") or "Keep every recurring character's face, age, clothing and silhouette consistent.").strip()
    setting_bible = str(data.get("setting_bible") or "Keep architecture, geography, weather and key props consistent between adjacent scenes.").strip()
    data["visual_style"] = visual_style[:250]
    data["character_bible"] = character_bible[:300]
    data["setting_bible"] = setting_bible[:300]

    tags = data.get("tags")
    if not isinstance(tags, list) or not all(isinstance(x, str) and x.strip() for x in tags):
        raise StoryGenerationError("Story tags must be a list of non-empty strings.")
    data["tags"] = [x.strip().lstrip("#")[:50] for x in tags[:15]]
    scenes = data.get("scenes")
    minimum, maximum = (10, 15) if kind == "short" else (40, 60)
    if not isinstance(scenes, list) or not minimum <= len(scenes) <= maximum:
        raise StoryGenerationError(
            f"{kind} storyboard must contain {minimum} to {maximum} scenes."
        )
    normalized = []
    for index, scene in enumerate(scenes, start=1):
        if not isinstance(scene, dict):
            raise StoryGenerationError(f"Scene {index} must be an object.")
        narration = scene.get("narration")
        image_prompt = scene.get("image_prompt")
        duration = scene.get("duration")
        if not isinstance(narration, str) or not narration.strip():
            raise StoryGenerationError(f"Scene {index} has no narration.")
        if not isinstance(image_prompt, str) or not image_prompt.strip():
            raise StoryGenerationError(f"Scene {index} has no image prompt.")
        try:
            duration = float(duration)
        except (TypeError, ValueError):
            raise StoryGenerationError(f"Scene {index} duration must be numeric.")
        if not 1 <= duration <= 30:
            raise StoryGenerationError(f"Scene {index} duration must be between 1 and 30 seconds.")
        sound_effect_prompt = scene.get("sound_effect_prompt") or "subtle eerie wind with a distant low rumble"
        if not isinstance(sound_effect_prompt, str):
            raise StoryGenerationError(f"Scene {index} sound_effect_prompt must be text.")
        # Older Gemini outputs sometimes repeated the full style/character/setting
        # bible inside every scene prompt. Keep only the actual scene description,
        # otherwise the 2048-character FLUX limit truncates the visual action at the end.
        scene_visual = image_prompt.strip()
        if "Scene:" in scene_visual:
            scene_visual = scene_visual.rsplit("Scene:", 1)[-1].strip()
        scene_visual = re.sub(r"^(?:Visual style|Character continuity|Setting continuity):.*?(?=(?:Scene:)|$)", "", scene_visual, flags=re.I).strip()
        # Choose coverage from the actual beat, not a blind repeating shot cycle.
        # This makes movement, reactions, speakers and supernatural subjects visible.
        beat = f"{narration} {scene_visual}".lower()
        supplied_shot = str(scene.get("shot_type") or "").lower()
        if re.search(r"\\b(runn?ing|sprint|chasing|pursu(?:ed|ing)|flee(?:s|ing)?|raced|bolted|escaped)\\b", beat):
            shot_direction = "dynamic full-body tracking shot with clear running motion, stride, direction of travel and visible environment; show the route, not a static portrait"
        elif re.search(r"\\b(walk(?:s|ed|ing)?|stroll(?:s|ed|ing)?|approach(?:es|ed|ing)?|enter(?:s|ed|ing)?|leave(?:s|s|d|ing)?|cross(?:es|ed|ing)?)\\b", beat):
            shot_direction = "wide or medium side/rear tracking shot showing the character physically walking along the actual road, corridor or path, with clear footsteps, body movement and destination"
        elif re.search(r"\\b(ghost|spirit|phantom|apparition|demon)\\b", beat) and re.search(r"\\b(say|says|said|speak|speaks|spoke|whisper|whispers|whispered|talk|talks|shout|shouts)\\b", beat):
            shot_direction = "show the supernatural speaker clearly in-frame as the active subject, visibly communicating through posture and expression; include the listener only if the beat calls for it"
        elif re.search(r"\\b(shock(?:ed)?|stunned|gasp(?:s|ed)?|scream(?:s|ed|ing)?|terrifi(?:ed|es)|freez(?:es|ing)|recoil(?:s|ed)?)\\b", beat):
            shot_direction = "reaction shot showing the character's full visible shocked body language, face and what caused the reaction; do not substitute a generic portrait"
        elif re.search(r"\\b(grab(?:s|bed|bing)?|attack(?:s|ed|ing)?|strik(?:es|ing)|fall(?:s|en|ing)?|slam(?:s|med|ming)?|break(?:s|ing)|burst(?:s|ing)?|open(?:s|ed|ing) the door)\\b", beat):
            shot_direction = "clear medium-wide action frame capturing the physical action at its decisive moment, with readable movement, contact and surrounding space"
        elif re.search(r"\\b(point(?:s|ed|ing)?|hold(?:s|ing)? up|show(?:s|ed|ing)?|discover(?:s|ed|ing)?|find(?:s|ing)?|notice(?:s|d|ing)?)\\b", beat):
            shot_direction = "purposeful insert or over-the-shoulder shot clearly showing the discovered object, clue or evidence and the character interacting with it"
        else:
            shot_map = {
                "establishing_wide": "establishing wide shot showing the location and geography",
                "environment_cutaway": "environmental cutaway showing the relevant place, weather, road, doorway or object",
                "medium_action": "medium action shot showing the character physically doing the narrated action",
                "over_shoulder": "over-the-shoulder composition showing the subject or danger in front of the character",
                "point_of_view": "point-of-view shot from the character's position, showing what they see",
                "insert_detail": "insert detail shot of the clue, hands, prop, footprint or evidence",
                "side_medium": "side-on medium shot showing body language and surrounding space",
                "aftermath_wide": "wide aftermath shot showing the consequence and changed environment",
            }
            shot_direction = shot_map.get(supplied_shot, (
                "establishing wide shot showing the location and geography",
                "medium action shot showing the character interacting with the environment",
                "environmental cutaway showing the relevant place, road, doorway or important object",
                "over-the-shoulder composition showing what the character sees",
                "point-of-view shot showing the path or object ahead",
                "insert detail shot of the clue, hands or evidence",
                "side-on medium shot showing body language and surrounding space",
                "wide aftermath shot showing the consequence and changed environment",
            )[(index - 1) % 8])
        
        compact_prompt = (
            f"Style: {data['visual_style'][:140]}. "
            f"Recurring character reference: {data['character_bible'][:180]}. "
            f"Location continuity: {data['setting_bible'][:180]}. "
            f"Composition: {shot_direction}. "
            f"Depict this exact narrated beat, not a generic portrait: {scene_visual}"
        )
        normalized_scene = {
            "narration": narration.strip(),
            "sound_effect_prompt": sound_effect_prompt.strip()[:500],
            "image_prompt": compact_prompt[:2048],
            "duration": duration,
        }
        normalized.append(normalized_scene)
    # Fail closed on endings that are structurally incomplete or obviously cliff-hanging.
    ending = normalized[-1]["narration"].strip()
    ending_words = re.findall(r"\b[\w']+\b", ending)
    if len(ending_words) < 8:
        raise StoryGenerationError("Final scene must contain a complete, meaningful ending (at least 8 words).")
    if not re.search(r"[.!?][\"'’”)]?$", ending):
        raise StoryGenerationError("Final scene must end with a complete sentence.")
    if re.search(r"\b(?:to be continued|what happens next|before .* can|before .* could|and then|but then)\s*[.!?…]*$", ending, re.I):
        raise StoryGenerationError("Final scene ends on an unresolved cliffhanger.")
    total_duration = sum(scene["duration"] for scene in normalized)
    if kind == "short" and not 30 <= total_duration <= 60:
        raise StoryGenerationError("Short total scene duration must be between 30 and 60 seconds.")
    if kind == "longform" and not 480 <= total_duration <= 720:
        raise StoryGenerationError("Long-form total scene duration must be between 480 and 720 seconds.")
    data["scenes"] = normalized
    data["kind"] = kind
    return data


class GeminiStoryProvider:
    """Direct Gemini Developer API adapter; API key is never logged or returned."""

    def __init__(self, api_key: str | None = None, model: str | None = None,
                 max_output_tokens: int | None = None, timeout: int = 120):
        self.api_key = api_key if api_key is not None else settings.gemini_api_key
        self.model = model or settings.gemini_model
        self.max_output_tokens = max_output_tokens or settings.gemini_max_output_tokens
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(self.api_key)

    @staticmethod
    def _prompt(kind: str, brief: str) -> str:
        scene_count = "10 to 15" if kind == "short" else "40 to 60"
        target = "a YouTube Short under 60 seconds" if kind == "short" else "a coherent long-form horror film"
        return f"""Create an original, highly engaging horror story for {target}.
Before returning the JSON, act as a strict horror-story editor: internally analyse the draft for originality, an immediate first-second hook, logical cause and effect, escalating dread, continuity of characters and clues, a powerful climax, a fully resolved ending, and rewatch value. Rewrite any weak or confusing beats before producing the final JSON. Do not include your analysis or draft in the output.

OPENING STANDARD (mandatory): The very first spoken sentence must grab attention immediately with a disturbing event already happening, a terrifying discovery, a concrete impossible detail, or a high-stakes question grounded in the story. Start inside the incident. Do NOT begin with greetings, weather, scenery-only description, a character biography, "it was a dark night", "once upon a time", or a slow explanation of the setting. By the end of scene 2, the audience must understand the central danger or mystery and have a reason to keep watching. Make the opening image visually arresting and directly connected to the first spoken line.

ENDING STANDARD (mandatory): Do not confuse a twist with a resolution. The climax must confront the central danger; the final scenes must clearly show what happened, what the protagonist chose or lost, and what became of the central threat. Answer the main story question and close the character's immediate journey. The last spoken line must be short, memorable, emotionally or psychologically haunting, and feel like the story has deliberately ended. A final eerie sting is allowed only AFTER the main conflict is resolved. Never cut away during an action, stop at a vague ominous sentence, or tease a sequel instead of finishing this story.
Make the title compelling and searchable without clickbait. Write a YouTube description with a strong opening hook, a concise spoiler-free premise, and a natural invitation to subscribe. Create relevant, specific YouTube tags; do not use unrelated trending tags.
Return ONLY valid JSON, with exactly these top-level fields:
"title" (under 100 characters), "description" (YouTube description),
"tags" (array of up to 15 short tags), "visual_style" (one shared art direction),
"character_bible" (fixed appearance of recurring characters),
"setting_bible" (fixed setting details), and "scenes" (array).
Create {scene_count} scenes. For Shorts, use 3–4.5 seconds per scene and make total scene duration 30–60 seconds. For long-form, use 8–12 seconds per scene and make total scene duration 480–720 seconds (8–12 minutes). Every scene must have:
"narration" (the complete spoken words for that scene, in reading order),
"image_prompt" (one detailed cinematic image prompt for the exact action or visual beat in this scene; no text or lettering),
"shot_type" (choose a scene-appropriate framing: establishing_wide, environment_cutaway, medium_action, over_shoulder, point_of_view, insert_detail, side_medium, or aftermath_wide; vary framing across consecutive scenes and do not default to character face close-ups),
"duration" (number of seconds, between 1 and 30),
"sound_effect_prompt" (brief, specific sound cue such as wardrobe scratching, wet footsteps, demonic growl, breath, whisper, chain drag, impact or wind; no music),
Use ONE consistent narrator voice for all narration and all quoted character dialogue. Never request, label, or generate separate character voices. Dialogue remains part of the narrator's spoken narration. Add specific nonverbal horror sound effects when appropriate (for example: nonverbal growls, breath, whispers without intelligible words, scratching, wet footsteps, chain drag, impacts, bells, creaks, wind and rain). Sound effects must not speak words or replace narration. Preserve a continuous eerie music bed in the final mix. For every Short, tell one COMPLETE, self-contained story with a clear beginning, escalation, climax, and resolved ending; never end mid-action or leave the central danger unexplained. Plant one small, visually noticeable clue in the opening scenes, then reveal its meaning in the final scenes so the ending rewards an immediate rewatch. The twist must make earlier details click into place, not replace the actual resolution. Finish with a memorable final line and image. Keep Shorts narration tight enough to fit comfortably within 60 seconds; prefer short sentences and roughly 75–105 spoken words total. Use brisk but understandable scene pacing. For long-form, also provide a coherent resolution. Do not include camera instructions in narration. Avoid graphic gore. Keep character appearance consistent across scenes, but do not show a character in every image. Treat visuals as cinematic story coverage, not a slideshow of narrator portraits. ACTION-ACCURATE VISUAL RULES (mandatory): Match every image to the exact action happening in its narration. If a character runs, show a full-body running pose with visible stride and the route or danger they are running from/to; if they walk, show them physically walking along the road, hallway or path, not standing still. If someone is shocked, show a clear reaction with readable body language and the cause of the shock. If someone screams, falls, hides, opens a door, fights, grabs, points, discovers an object, looks behind them or escapes, depict that exact action at its decisive moment. If a ghost, spirit or demon is the one speaking, show that supernatural speaker clearly; if a human is speaking, show the human speaker; if one character listens, show the listener's reaction when that is the narrated beat. For dialogue between two characters, use a two-shot, speaker/listener coverage or over-the-shoulder composition as appropriate. When narration describes travel or walking, show the road, corridor, route, or landscape; when it describes a location, show the location; when it describes an object or clue, show that object. Do not turn action scenes into static character portraits. Use close-ups sparingly and only when the narrated beat is specifically about a face or tiny detail. Vary camera angle and shot size while preserving character and setting continuity.
Creator brand: HORROR STUDIO. Do not mention AI.
User brief: {brief.strip() or "Invent a fresh supernatural horror premise for a worldwide audience."}
"""

    @staticmethod
    def _extract_text(payload: dict) -> str:
        candidates = payload.get("candidates") or []
        if not candidates:
            feedback = payload.get("promptFeedback") or {}
            raise StoryGenerationError(
                f"Gemini returned no candidates (block reason: {feedback.get('blockReason', 'unknown')})."
            )
        candidate = candidates[0]
        if candidate.get("finishReason") == "SAFETY":
            raise StoryGenerationError("Gemini blocked the story request for safety.")
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
        if not text.strip():
            raise StoryGenerationError("Gemini returned an empty story.")
        return text.strip()

    def generate_script(self, prompt: str, kind: str = "short") -> dict:
        if not self.is_configured():
            raise StoryGenerationError("Set GEMINI_API_KEY in the private deployment environment.")
        if kind not in {"short", "longform"}:
            raise ValueError("kind must be short or longform")
        body = {
            "contents": [{"role": "user", "parts": [{"text": self._prompt(kind, prompt)}]}],
            "generationConfig": {
                "temperature": 0.85,
                "maxOutputTokens": self.max_output_tokens,
                "responseMimeType": "application/json",
            },
        }

        def request_model(model: str) -> dict:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{quote(model, safe='')}:generateContent"
            )
            request = Request(
                url, data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
                method="POST",
            )
            retry_delays = (20, 60, 120)
            for attempt in range(len(retry_delays) + 1):
                try:
                    with urlopen(request, timeout=self.timeout) as response:
                        return json.loads(response.read().decode("utf-8"))
                except HTTPError as exc:
                    detail = exc.read().decode("utf-8", errors="replace")[:800]
                    if exc.code in {429, 500, 502, 503, 504} and attempt < len(retry_delays):
                        retry_after = exc.headers.get("Retry-After") if exc.headers else None
                        try:
                            delay = min(180, max(1, int(retry_after))) if retry_after else retry_delays[attempt]
                        except (TypeError, ValueError):
                            delay = retry_delays[attempt]
                        time.sleep(delay)
                        continue
                    raise StoryGenerationError(f"Gemini API HTTP {exc.code}: {detail}") from exc
                except (URLError, TimeoutError, json.JSONDecodeError) as exc:
                    if attempt < len(retry_delays):
                        time.sleep(retry_delays[attempt])
                        continue
                    raise StoryGenerationError(f"Gemini story request failed after retries: {exc}") from exc
            raise StoryGenerationError("Gemini story request exhausted its retry attempts.")

        try:
            payload = request_model(self.model)
        except StoryGenerationError as primary_error:
            # Google's 503/504 responses are capacity/availability failures;
            # try the lighter supported Flash-Lite model before failing the job.
            if self.model == "gemini-3.5-flash-lite" or not any(
                marker in str(primary_error) for marker in ("Gemini API HTTP 503:", "Gemini API HTTP 504:")
            ):
                raise
            payload = request_model("gemini-3.5-flash-lite")

        raw = self._extract_text(payload)
        raw = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw, flags=re.I)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise StoryGenerationError(
                "Gemini story was not valid JSON; it will not enter production."
            ) from exc
        try:
            return validate_storyboard(data, kind)
        except StoryGenerationError as first_error:
            # A single constrained repair attempt prevents a minor scene-count
            # or formatting miss from failing an otherwise usable production.
            repair_prompt = (
                self._prompt(kind, prompt)
                + "\\n\\nIMPORTANT CORRECTION: Your previous response failed validation: "
                + str(first_error)
                + f" Return a completely corrected JSON storyboard with exactly {('10 to 15' if kind == 'short' else '40 to 60')} scenes. "
                + "Do not explain the correction. Ensure all required fields and total runtime rules are satisfied."
            )
            body["contents"] = [{"role": "user", "parts": [{"text": repair_prompt}]}]
            repaired_payload = request_model(self.model)
            repaired_raw = self._extract_text(repaired_payload)
            repaired_raw = re.sub(r"^\\s*```(?:json)?\\s*|\\s*```\\s*$", "", repaired_raw, flags=re.I)
            try:
                repaired_data = json.loads(repaired_raw)
            except json.JSONDecodeError as exc:
                raise StoryGenerationError(
                    "Gemini storyboard repair was not valid JSON; production stopped safely."
                ) from exc
            try:
                return validate_storyboard(repaired_data, kind)
            except StoryGenerationError as repair_error:
                raise StoryGenerationError(
                    f"Gemini storyboard failed validation after one repair attempt: {repair_error}"
                ) from repair_error
