"""Generate an original procedural horror ambience bed with FFmpeg.

No third-party music or copyrighted recordings are used.
"""
from pathlib import Path
import subprocess


class SoundDesignError(RuntimeError):
    pass


def _run(command, destination: Path, timeout=180):
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=timeout)
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise SoundDesignError(f"Could not generate original horror audio: {exc}") from exc
    if not destination.is_file() or destination.stat().st_size == 0:
        raise SoundDesignError("FFmpeg did not create the requested audio asset.")
    return str(destination)


def generate_horror_ambience(duration_seconds: float, destination: str | Path) -> str:
    """Create a layered, slowly evolving horror drone with audible opening/closing fades."""
    duration = float(duration_seconds)
    if not 30 <= duration <= 720:
        raise ValueError("Ambience duration must be between 30 and 720 seconds.")
    output = Path(destination)
    output.parent.mkdir(parents=True, exist_ok=True)
    fade_in = min(6.0, duration / 5)
    fade_out = min(8.0, duration / 4)
    fade_start = max(0.0, duration - fade_out)
    filter_graph = (
        "[0:a]lowpass=f=115,volume=0.48[a0];"
        "[1:a]bandpass=f=180:width_type=o:width=1.5,volume=0.34[a1];"
        "[2:a]bandpass=f=520:width_type=o:width=1.4,volume=0.20[a2];"
        "[3:a]highpass=f=700,lowpass=f=5200,volume=0.22[a3];"
        "[a0][a1][a2][a3]amix=inputs=4:duration=longest:normalize=0,"
        "aecho=0.8:0.72:420|760:0.20|0.12,"
        "tremolo=f=0.12:d=0.18,"
        f"afade=t=in:st=0:d={fade_in},"
        f"afade=t=out:st={fade_start}:d={fade_out},"
        "alimiter=limit=0.82[out]"
    )
    command = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"sine=frequency=58:sample_rate=44100:duration={duration}",
        "-f", "lavfi", "-i", f"sine=frequency=146:sample_rate=44100:duration={duration}",
        "-f", "lavfi", "-i", f"sine=frequency=233:sample_rate=44100:duration={duration}",
        "-f", "lavfi", "-i", f"anoisesrc=color=pink:sample_rate=44100:amplitude=0.12:duration={duration}",
        "-filter_complex", filter_graph, "-map", "[out]", "-t", str(duration),
        "-c:a", "pcm_s16le", "-ar", "44100", str(output),
    ]
    return _run(command, output)


def generate_scene_sfx(prompt: str, duration_seconds: float, destination: str | Path) -> str:
    """Render a restrained original effect bed selected from scene sound cues."""
    duration = float(duration_seconds)
    if not 1 <= duration <= 40:
        raise ValueError("Scene sound-effect duration must be between 1 and 40 seconds.")
    cue = (prompt or "").lower()
    output = Path(destination)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + ".partial.wav")
    temporary.unlink(missing_ok=True)
    if any(word in cue for word in ("glass", "mirror", "shatter", "shattered", "shards", "smash")):
        # Delay the impact slightly so it lands after the spoken word "smash".
        tail = max(0.35, duration - 1.0)
        filter_graph = (
            "[0:a]highpass=f=1500,lowpass=f=11000,afade=t=out:st=0.10:d=0.55,volume=1.8[crack];"
            "[1:a]bandpass=f=2600:width_type=o:width=2.2,tremolo=f=7:d=0.9,"
            "afade=t=out:st=0.30:d=1.25,volume=0.75[shards1];"
            "[2:a]bandpass=f=4300:width_type=o:width=2.0,tremolo=f=11:d=0.85,"
            "afade=t=out:st=0.18:d=1.55,volume=0.65[shards2];"
            "[3:a]lowpass=f=180,afade=t=out:st=0.03:d=0.35,volume=0.9[thump];"
            "[crack][shards1][shards2][thump]amix=inputs=4:duration=longest:normalize=0,"
            "aecho=0.8:0.42:90|210|380:0.30|0.18|0.10,adelay=850,alimiter=limit=0.92,"
            f"afade=t=out:st=1.25:d={tail}[out]"
        )
        command = [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"anoisesrc=color=white:sample_rate=44100:amplitude=0.65:duration={duration}",
            "-f", "lavfi", "-i", f"anoisesrc=color=white:sample_rate=44100:amplitude=0.38:duration={duration}",
            "-f", "lavfi", "-i", f"anoisesrc=color=pink:sample_rate=44100:amplitude=0.32:duration={duration}",
            "-f", "lavfi", "-i", f"sine=frequency=92:sample_rate=44100:duration={duration}",
            "-filter_complex", filter_graph, "-map", "[out]", "-t", str(duration),
            "-c:a", "pcm_s16le", "-ar", "44100", str(temporary),
        ]
    elif any(word in cue for word in ("demon", "growl", "monster", "creature", "roar")):
        source = f"anoisesrc=color=brown:sample_rate=44100:amplitude=0.16:duration={duration}"
        filters = "lowpass=f=240,highpass=f=35,tremolo=f=5:d=0.8,volume=0.38"
    elif any(word in cue for word in ("whisper", "breathing", "breath", "scratch", "scraping")):
        source = f"anoisesrc=color=pink:sample_rate=44100:amplitude=0.11:duration={duration}"
        filters = "highpass=f=180,lowpass=f=2400,tremolo=f=2.2:d=0.7,volume=0.28"
    elif any(word in cue for word in ("rain", "water", "dripping", "storm")):
        source = f"anoisesrc=color=pink:sample_rate=44100:amplitude=0.08:duration={duration}"
        filters = "highpass=f=500,lowpass=f=5000,volume=0.24"
    elif any(word in cue for word in ("heartbeat", "pulse", "throbbing")):
        source = f"sine=frequency=48:sample_rate=44100:duration={duration}"
        filters = "tremolo=f=1.1:d=0.8,volume=0.22"
    elif any(word in cue for word in ("impact", "knock", "footstep", "slam", "thud", "door")):
        source = f"anoisesrc=color=white:sample_rate=44100:amplitude=0.2:duration={duration}"
        filters = "lowpass=f=420,afade=t=out:st=0.15:d=0.8,volume=0.22"
    elif any(word in cue for word in ("metal", "creak", "chain", "scrape")):
        source = f"sine=frequency=310:sample_rate=44100:duration={duration}"
        filters = "tremolo=f=3.5:d=0.75,lowpass=f=1400,volume=0.09"
    else:
        source = f"anoisesrc=color=pink:sample_rate=44100:amplitude=0.04:duration={duration}"
        filters = "highpass=f=100,lowpass=f=900,tremolo=f=0.12:d=0.6,volume=0.18"
    if "command" not in locals():
        command = [
            "ffmpeg", "-y", "-f", "lavfi", "-i", source,
            "-af", filters, "-t", str(duration),
            "-c:a", "pcm_s16le", "-ar", "44100", str(temporary),
        ]
    _run(command, temporary)
    temporary.replace(output)
    return str(output)


def mix_narration_with_sfx(narration: str | Path, sfx: str | Path,
                            destination: str | Path) -> str:
    voice = Path(narration)
    effect = Path(sfx)
    output = Path(destination)
    if not voice.is_file() or not effect.is_file():
        raise FileNotFoundError("Narration and sound effect files are required for mixing.")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + ".partial.wav")
    temporary.unlink(missing_ok=True)
    command = [
        "ffmpeg", "-y", "-i", str(voice), "-i", str(effect),
        "-filter_complex",
        "[0:a]volume=1.0[voice];[1:a]volume=0.62[sfx];"
        "[voice][sfx]amix=inputs=2:duration=first:dropout_transition=1,alimiter=limit=0.95[out]",
        "-map", "[out]", "-c:a", "pcm_s16le", "-ar", "44100", str(temporary),
    ]
    _run(command, temporary)
    temporary.replace(output)
    return str(output)
