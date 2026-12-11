"""Multi-scene cinematic still-image renderer with audio and output QA.

This creates illustrated motion sequences (pan/zoom), not generated live-action footage.
"""
import json
import subprocess
import tempfile
import textwrap
from pathlib import Path


def _run(args):
    subprocess.run([str(x) for x in args], check=True, capture_output=True, text=True)


def probe_media(path: Path) -> dict:
    if not path.is_file() or path.stat().st_size == 0:
        raise FileNotFoundError(f"Media file missing or empty: {path}")
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    )
    return json.loads(result.stdout)


def validate_render(path: Path, width: int, height: int, min_duration: float = 1.0) -> dict:
    info = probe_media(path)
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float(info.get("format", {}).get("duration", 0))
    if not video or not audio:
        raise ValueError("Rendered video must contain both video and audio streams")
    if (int(video.get("width", 0)), int(video.get("height", 0))) != (width, height):
        raise ValueError("Rendered video has incorrect dimensions")
    if duration < min_duration:
        raise ValueError("Rendered video is shorter than the minimum duration")
    return {"duration": duration, "width": width, "height": height, "size_bytes": path.stat().st_size}


def render_storyboard(scenes: list[dict], output: Path, aspect: str = "vertical",
                      music: Path | None = None, subtitles: Path | None = None) -> dict:
    """Render scenes; each scene has image, audio and optional duration seconds."""
    if not scenes:
        raise ValueError("At least one scene is required")
    if aspect not in {"vertical", "horizontal"}:
        raise ValueError("aspect must be vertical or horizontal")
    width, height = (1080, 1920) if aspect == "vertical" else (1920, 1080)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    for scene in scenes:
        image, audio = Path(scene["image"]), Path(scene["audio"])
        if not image.is_file() or not audio.is_file():
            raise FileNotFoundError("Every scene requires an existing image and narration audio")
        if float(scene.get("duration", 0)) <= 0:
            raise ValueError("Every scene requires a positive duration in seconds")
    if music is not None and not Path(music).is_file():
        raise FileNotFoundError("Background music file does not exist")
    if subtitles is not None and not Path(subtitles).is_file():
        raise FileNotFoundError("Subtitle file does not exist")

    with tempfile.TemporaryDirectory(prefix="horror-render-", dir=output.parent) as temp:
        tempdir = Path(temp)
        clips = []
        for index, scene in enumerate(scenes):
            clip = tempdir / f"scene-{index:04d}.mp4"
            seconds = float(scene["duration"])
            # Alternating subtle zoom direction avoids a static slideshow feel.
            zoom = "min(zoom+0.0007,1.07)" if index % 2 == 0 else "if(lte(zoom,1.0),1.07,max(1.0,zoom-0.0007))"
            vf = (f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                  f"crop={width}:{height},zoompan=z='{zoom}':d=1:s={width}x{height}:fps=30,"
                  "setsar=1,format=yuv420p")
            _run(["ffmpeg", "-y", "-loop", "1", "-i", scene["image"], "-i", scene["audio"],
                  "-t", seconds, "-vf", vf, "-c:v", "libx264", "-preset", "veryfast",
                  "-r", "30", "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
                  "-af", "apad", "-movflags", "+faststart", clip])
            clips.append(clip)

        concat = tempdir / "concat.txt"
        concat.write_text("".join(f"file '{p.as_posix()}'\n" for p in clips), encoding="utf-8")
        joined = tempdir / "joined.mp4"
        _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat, "-c", "copy", joined])

        current = joined
        if music is not None or subtitles is not None:
            final_args = ["ffmpeg", "-y", "-i", current]
            if music is not None:
                final_args += ["-stream_loop", "-1", "-i", music]
            filters = []
            if music is not None:
                filters.append("[0:a]volume=1.0,asplit=2[voice_sc][voice_mix];[1:a]volume=0.30[music];[music][voice_sc]sidechaincompress=threshold=0.025:ratio=5:attack=25:release=650[ducked];[voice_mix][ducked]amix=inputs=2:duration=first:dropout_transition=3,alimiter=limit=0.95[aout]")
            if subtitles is not None:
                subpath = str(Path(subtitles).resolve()).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
                filters.append(f"[0:v]subtitles='{subpath}'[vout]")
            if filters:
                final_args += ["-filter_complex", ";".join(filters)]
            if music is not None:
                final_args += ["-map", "[aout]"]
            elif subtitles is not None:
                # Explicit video mapping disables FFmpeg's automatic audio selection.
                final_args += ["-map", "0:a?"]
            if subtitles is not None:
                final_args += ["-map", "[vout]"]
            final_args += ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", output]
            _run(final_args)
        else:
            _run(["ffmpeg", "-y", "-i", current, "-c", "copy", "-movflags", "+faststart", output])

    return validate_render(output, width, height, min_duration=1.0)


# Backwards-compatible single-scene helper.
def render_image_narration(image: Path, audio: Path, output: Path, seconds: int = 8) -> None:
    render_storyboard([{"image": str(image), "audio": str(audio), "duration": seconds}], output)


def render_thumbnail(image: str | Path, title: str, output: str | Path,
                    brand: str = "HORROR STUDIO") -> str:
    """Create a branded, high-contrast 1280x720 long-form YouTube thumbnail."""
    image_path = Path(image)
    output_path = Path(output)
    if not image_path.is_file():
        raise FileNotFoundError("Thumbnail source image does not exist.")
    if not title or not title.strip():
        raise ValueError("Thumbnail title cannot be empty.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    title_file = output_path.with_suffix(".title.txt")
    brand_file = output_path.with_suffix(".brand.txt")
    title_file.write_text(textwrap.fill(title.strip()[:72], width=23), encoding="utf-8")
    brand_file.write_text((brand or "HORROR STUDIO")[:32], encoding="utf-8")
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    def escaped(path):
        return str(path.resolve()).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    title_text = escaped(title_file)
    brand_text = escaped(brand_file)
    vf = (
        "scale=1280:720:force_original_aspect_ratio=increase,"
        "crop=1280:720,eq=contrast=1.22:brightness=-0.08:saturation=1.12,"
        f"drawtext=fontfile={font}:textfile='{brand_text}':"
        "fontcolor=white:fontsize=25:expansion=none:"
        "box=1:boxcolor=red@0.88:boxborderw=12:x=62:y=54,"
        f"drawtext=fontfile={font}:textfile='{title_text}':"
        "fontcolor=white:fontsize=58:line_spacing=8:expansion=none:"
        "box=1:boxcolor=black@0.68:boxborderw=22:"
        "x=62:y=h-text_h-58"
    )
    _run([
        "ffmpeg", "-y", "-i", image_path,
        "-vf", vf, "-frames:v", "1", "-q:v", "2", output_path,
    ])
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise ValueError("FFmpeg did not create the thumbnail.")
    return str(output_path)
