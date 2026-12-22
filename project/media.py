#!/usr/bin/env python3
"""Media probing and constant-frame-rate normalization.

Phase 0 found that screen recordings (Windows Game DVR and similar) are
routinely variable frame rate, and that Shotcut itself considers VFR sources
unreliable for editing. Any timestamp Claude reasons over has to come from a
CFR source, or cut points drift. This module is the gate that enforces that.

Usage:
    python -m project.media <video>                    # report frame rate
    python -m project.media <video> --normalize <out>  # transcode to CFR
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

# Integer rates only. A normalized intermediate exists to make frame math
# trustworthy, so there is no reason to inherit NTSC fractional rates and
# their drop-frame complications.
STANDARD_RATES = [24, 25, 30, 50, 60]

# Relative gap between the container's declared rate and the measured average
# beyond which a file is treated as variable frame rate.
VFR_TOLERANCE = 0.02

# A measured average this close above a standard rate is that rate plus timing
# jitter, not a faster capture. Windows Camera recordings measure 30.0-30.3 fps
# for what is a 30 fps capture; without this they would round up to 50 fps and
# duplicate ~40% of their frames.
RATE_JITTER_TOLERANCE = 0.02

# Where YouTube, Instagram and TikTok play speech: about -14 LUFS, with true
# peaks kept under -1 dBTP so encoding for upload does not clip them.
TARGET_LUFS = -14.0
PEAK_CEILING_DBTP = -1.0

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


class MediaError(Exception):
    pass


@dataclass
class FrameRateInfo:
    nominal_fps: float
    measured_fps: float
    is_vfr: bool
    width: int
    height: int
    duration_seconds: float
    has_audio: bool
    rotation: int = 0       # degrees a player turns the picture (a phone clip stored on its side: -90)

    @property
    def mode(self) -> str:
        """The value to write into the IR's project.source_frame_rate_mode."""
        return "normalized_from_vfr" if self.is_vfr else "cfr"


def _find_tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidate = Path(local_app_data) / "Programs" / "ffmpeg" / "bin" / f"{name}.exe"
        if candidate.exists():
            return str(candidate)
    raise MediaError(f"{name} not found on PATH or in the local ffmpeg install")


def loudness(path: Path | str) -> tuple[float, float]:
    """A file's integrated loudness (LUFS) and true peak (dBTP) as it plays in a stereo project.

    OpenShot plays a mono file into both channels 3 dB down - as loud, with
    peaks 3 dB lower (measured on a rendered tone) - as ffmpeg's conversion to stereo does.
    """
    result = subprocess.run(
        [_find_tool("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path), "-vn",
         "-af", "aformat=channel_layouts=stereo,loudnorm=print_format=json", "-f", "null", "-"],
        capture_output=True, text=True, errors="replace", timeout=3600,
    )
    start, end = result.stderr.rfind("{"), result.stderr.rfind("}")
    if result.returncode != 0 or start < 0:
        raise MediaError(f"could not measure the loudness of {Path(path).name}: {result.stderr.strip()[-500:]}")
    measured = json.loads(result.stderr[start:end + 1])
    return float(measured["input_i"]), float(measured["input_tp"])


def level_db(lufs: float, peak_dbtp: float) -> float:
    """The gain that brings speech to the platforms' level, stopping where its peaks would clip."""
    gain = min(TARGET_LUFS - lufs, PEAK_CEILING_DBTP - peak_dbtp)
    return round(gain, 1) if gain != float("inf") else 0.0


def probe(video_path: Path | str) -> dict:
    result = subprocess.run(
        [_find_tool("ffprobe"), "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(video_path)],
        capture_output=True, text=True, timeout=120,
    )
    if result.returncode != 0:
        raise MediaError(f"ffprobe failed on {video_path}: {result.stderr.strip()}")
    return json.loads(result.stdout)


def _parse_rate(value: str | None) -> float:
    if not value or value in ("0/0", "N/A"):
        return 0.0
    return float(Fraction(value))


def analyze(video_path: Path | str) -> FrameRateInfo:
    data = probe(video_path)
    video = next((s for s in data["streams"] if s.get("codec_type") == "video"), None)
    if video is None:
        raise MediaError(f"no video stream found in {video_path}")

    duration = float(video.get("duration") or data["format"]["duration"])
    nominal = _parse_rate(video.get("r_frame_rate"))

    # Prefer an average derived from the real frame count; fall back to the
    # container's own avg_frame_rate when the count is unavailable, and to the
    # stated rate when both are (an Ogg film). ponytail: that last is taken as
    # constant; count its packets if a variable-rate Ogg turns up.
    nb_frames = video.get("nb_frames")
    if nb_frames and duration > 0:
        measured = int(nb_frames) / duration
    else:
        measured = _parse_rate(video.get("avg_frame_rate")) or nominal

    if measured <= 0:
        raise MediaError(f"could not determine a frame rate for {video_path}")

    is_vfr = nominal > 0 and abs(nominal - measured) / measured > VFR_TOLERANCE
    return FrameRateInfo(
        nominal_fps=nominal,
        measured_fps=measured,
        is_vfr=is_vfr,
        width=int(video["width"]),
        height=int(video["height"]),
        duration_seconds=duration,
        has_audio=any(s.get("codec_type") == "audio" for s in data["streams"]),
        rotation=int(next((d["rotation"] for d in video.get("side_data_list", []) if "rotation" in d),
                          video.get("tags", {}).get("rotate", 0))),
    )


def choose_cfr_rate(measured_fps: float) -> int:
    """Smallest standard rate at or above the measured average, allowing for jitter.

    Rounding up rather than to the nearest rate avoids discarding real frames
    during the transcode - but an average only fractionally above a standard
    rate is jitter, and rounding it up would duplicate frames instead.
    """
    for rate in STANDARD_RATES:
        if measured_fps <= rate * (1 + RATE_JITTER_TOLERANCE):
            return rate
    return STANDARD_RATES[-1]


def normalize_to_cfr(video_path: Path | str, output_path: Path | str, fps: int) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [_find_tool("ffmpeg"), "-y", "-i", str(video_path),
         "-fps_mode", "cfr", "-r", str(fps),
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k",
         str(output_path)],
        capture_output=True, text=True, timeout=1800,
    )
    if result.returncode != 0:
        raise MediaError(f"ffmpeg normalization failed: {result.stderr[-2000:]}")
    return output_path


def still_to_clip(image: Path | str, output_path: Path | str, width: int, height: int,
                  fps: int, seconds: float, zoom: bool = True) -> Path:
    """A still image as a clip that fills the frame, with a slow push in, or held still
    without `zoom` (for a push made as keyframes instead)."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    frames = max(1, round(seconds * fps))
    # Fill (crop, never letterbox) at twice the size first, so the zoom stays sharp.
    fill = (f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,"
            f"crop={width * 2}:{height * 2},setsar=1")
    pan = "z='1+0.08*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'".format(frames=frames) if zoom else "z=1"
    zoom = f"zoompan={pan}:d={frames}:s={width}x{height}:fps={fps}"
    result = subprocess.run(
        [_find_tool("ffmpeg"), "-y", "-v", "error", "-i", str(image), "-vf", f"{fill},{zoom}",
         "-frames:v", str(frames), "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-pix_fmt", "yuv420p", str(output_path)],
        capture_output=True, text=True, timeout=1800,
    )
    if result.returncode != 0:
        raise MediaError(f"could not turn {image} into a clip: {result.stderr[-2000:]}")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Probe or normalize a video's frame rate.")
    parser.add_argument("video")
    parser.add_argument("--normalize", metavar="OUTPUT", help="transcode to CFR at this path")
    args = parser.parse_args()

    info = analyze(args.video)
    print(f"resolution:  {info.width}x{info.height}")
    print(f"duration:    {info.duration_seconds:.4f}s")
    print(f"declared:    {info.nominal_fps:.4f} fps")
    print(f"measured:    {info.measured_fps:.4f} fps")
    print(f"frame rate:  {'VARIABLE' if info.is_vfr else 'constant'}")
    print(f"audio track: {'yes' if info.has_audio else 'NONE'}")

    if not args.normalize:
        if info.is_vfr:
            print(f"\nthis source needs normalizing to {choose_cfr_rate(info.measured_fps)} fps "
                  f"before its timestamps can be trusted")
        return

    if not info.is_vfr:
        print("\nsource is already constant frame rate; nothing to normalize")
        return

    target = choose_cfr_rate(info.measured_fps)
    print(f"\nnormalizing to {target} fps -> {args.normalize}")
    normalize_to_cfr(args.video, args.normalize, target)
    after = analyze(args.normalize)
    print(f"result:      {after.measured_fps:.4f} fps measured, "
          f"{'still VARIABLE' if after.is_vfr else 'constant'}")
    if after.is_vfr:
        sys.exit(1)


if __name__ == "__main__":
    main()
