"""Provider interfaces; connect only after verifying quotas and commercial terms."""
class StoryProvider:
    def generate_script(self, prompt: str) -> dict:
        raise NotImplementedError("Text-generation provider is not configured.")

class ImageProvider:
    def generate_scene(self, prompt: str, destination: str) -> str:
        raise NotImplementedError("Image-generation provider is not configured.")

class VoiceProvider:
    def synthesize(self, text: str, destination: str, voice: str = "narrator") -> str:
        raise NotImplementedError("Text-to-speech provider is not configured.")
