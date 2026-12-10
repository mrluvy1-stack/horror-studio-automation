import shutil
import subprocess
from pathlib import Path
import pytest

from app.render import render_storyboard, render_thumbnail, probe_media
from app.sound_design import (
    generate_horror_ambience, generate_scene_sfx, mix_narration_with_sfx,
)

pytestmark = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="FFmpeg integration tools are not installed",
)


def test_real_ffmpeg_render_includes_video_voice_subtitles_and_ambience(tmp_path):
    image = tmp_path / "still.png"
    voice = tmp_path / "voice.wav"
    ambience = tmp_path / "ambience.wav"
    sfx = tmp_path / "scene-sfx.wav"
    mixed_voice = tmp_path / "mixed-voice.wav"
    captions = tmp_path / "captions.srt"
    output = tmp_path / "final.mp4"

    subprocess.run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x180:d=1",
        "-frames:v", "1", str(image),
    ], check=True, capture_output=True)
    subprocess.run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
        "-c:a", "pcm_s16le", str(voice),
    ], check=True, capture_output=True)
    captions.write_text("1\n00:00:00,000 --> 00:00:02,000\nDo not look behind you.\n")
    generate_horror_ambience(30, ambience)
    generate_scene_sfx("distant rain and dripping water", 2, sfx)
    mix_narration_with_sfx(voice, sfx, mixed_voice)
    thumbnail = tmp_path / "thumbnail.jpg"
    render_thumbnail(image, "The Door Beneath", thumbnail)
    thumbnail_info = probe_media(thumbnail)
    thumb_stream = next(s for s in thumbnail_info["streams"] if s.get("codec_type") == "video")
    assert (thumb_stream["width"], thumb_stream["height"]) == (1280, 720)
    result = render_storyboard(
        [{"image": str(image), "audio": str(mixed_voice), "duration": 2}],
        output, aspect="vertical", music=ambience, subtitles=captions,
    )
    assert output.is_file() and output.stat().st_size > 1000
    assert result["width"] == 1080
    assert result["height"] == 1920
    assert result["duration"] >= 1.8
