"""FFmpeg still-image plus narration assembly primitive."""
import subprocess
from pathlib import Path

def render_image_narration(image: Path, audio: Path, output: Path, seconds: int = 8) -> None:
    if not image.is_file() or not audio.is_file():
        raise FileNotFoundError("Scene image and narration audio are required")
    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg","-y","-loop","1","-i",str(image),"-i",str(audio),"-t",str(seconds),
           "-vf","scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,zoompan=z='min(zoom+0.0008,1.08)':d=1:s=1080x1920:fps=30,format=yuv420p",
           "-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac","-shortest",str(output)]
    subprocess.run(cmd, check=True)
