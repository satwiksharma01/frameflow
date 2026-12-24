"""Frameflow's own renderer: frames, video and sound drawn from the IR with FFmpeg."""
import json
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

from project import motion, render
from project.compile_mlt import sec_to_frames
from project.look import is_black
from project.media import MediaError, _find_tool


def _ffmpeg(*args: str) -> None:
    subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-y", *args], check=True)


def counted(path: Path, fps: float = 30, seconds: float = 2, size=(320, 180)) -> Path:
    """Each frame's brightness is 4 x its number from 0, so a drawn frame says which one it is."""
    _ffmpeg("-f", "lavfi", "-i", f"nullsrc=size={size[0]}x{size[1]}:rate={fps}:duration={seconds},"
            "geq=lum='N*4':cb=128:cr=128", "-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", str(path))
    return path


def bar(path: Path, x: int, width: int, size=(1280, 720), seconds: float = 1) -> Path:
    """A white bar, `width` wide from `x`, on black."""
    _ffmpeg("-f", "lavfi", "-i", f"color=black:s={size[0]}x{size[1]}:r=30:d={seconds},"
            f"drawbox=x={x}:y=0:w={width}:h={size[1]}:color=white:t=fill", "-pix_fmt", "yuv420p", str(path))
    return path


def plain(path: Path, colour: str, size=(320, 180), seconds: float = 2) -> Path:
    _ffmpeg("-f", "lavfi", "-i", f"color={colour}:s={size[0]}x{size[1]}:r=30:d={seconds}", "-pix_fmt", "yuv420p",
            str(path))
    return path


def card(path: Path, box: tuple[int, int, int, int], size=(320, 180), seconds: float = 2) -> Path:
    """A transparent ProRes 4444 .mov with a white box, as a rendered card is."""
    x, y, w, h = box
    _ffmpeg("-f", "lavfi", "-i", f"color=c=black@0.0:s={size[0]}x{size[1]}:r=30:d={seconds},format=rgba,"
            f"drawbox=x={x}:y={y}:w={w}:h={h}:color=white@1.0:t=fill:replace=1",
            "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", str(path))
    return path


def tone(path: Path, sound: str = "sin(2*PI*440*t)", seconds: float = 2) -> Path:
    """A sound (an aevalsrc expression in t) at 1/8 of full scale: a .wav alone, or a .mov with a gray picture."""
    audio = ["-f", "lavfi", "-i", f"aevalsrc='0.125*{sound}':s=48000:d={seconds}"]
    if path.suffix == ".wav":
        _ffmpeg(*audio, str(path))
    else:
        _ffmpeg("-f", "lavfi", "-i", f"color=gray:s=320x180:r=30:d={seconds}", *audio,
                "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", str(path))
    return path


def heard(path: Path, start: float, end: float):
    """The first channel's samples from start to end seconds, and the rate."""
    import numpy as np
    with wave.open(str(path)) as w:
        rate, channels = w.getframerate(), w.getnchannels()
        w.setpos(min(int(start * rate), w.getnframes()))
        data = w.readframes(max(0, int((end - start) * rate)))
    return np.frombuffer(data, dtype="<i2").astype(float)[::channels], rate


def rms(path: Path, at: float, window: float = 0.01) -> float:
    samples, _ = heard(path, at, at + window)
    return float((samples ** 2).mean() ** 0.5) if samples.size else 0.0


def pitch(path: Path, start: float, end: float) -> dict:
    """How strong each frequency is between start and end, by its FFT magnitude."""
    import numpy as np
    samples, rate = heard(path, start, end)
    magnitudes = np.abs(np.fft.rfft(samples))
    return lambda hz: float(magnitudes[round(hz * len(samples) / rate)])


# A tone's RMS in a stereo mix: a mono source is upmixed at -3 dB a channel, as media.loudness measures it.
FULL = 32767 * 0.125 / 2 ** 0.5 / 2 ** 0.5


def shown(frame, x: int, y: int) -> float:
    """Which frame of a `counted` clip a pixel shows: its video-range brightness over 4."""
    return (float(frame[y, x, 1]) * 219 / 255 + 16) / 4


def _ir(tracks: list[tuple[str, str, list[dict]]], width: int = 320, height: int = 180, fps: float = 30) -> dict:
    return {"schema_version": "0.3.0",
            "project": {"name": "p", "width": width, "height": height, "fps": fps, "source_frame_rate_mode": "cfr"},
            "tracks": [{"id": tid, "type": kind, "clips": clips} for tid, kind, clips in tracks]}


def _clip(clip_id: str, source: Path, source_in: float, timeline_start: float, duration: float, **extra) -> dict:
    return {"id": clip_id, "source": source.as_posix(), "source_in": source_in, "source_out": source_in + duration,
            "timeline_start": timeline_start, "timeline_duration": duration, **extra}


class RenderCase(unittest.TestCase):
    def setUp(self):
        try:
            _find_tool("ffmpeg")
        except MediaError:
            self.skipTest("FFmpeg not found")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def frame(self, ir: dict, n: int, tracks: list[str] | None = None):
        import cv2
        out = self.root / f"frame-{n}-{'-'.join(tracks or ['all'])}.png"
        render.frames(ir, [{"frame": n, "tracks": tracks, "out": out}])
        image = cv2.imread(str(out))
        self.assertIsNotNone(image, f"no frame {n} drawn")
        return image

    @staticmethod
    def lit(row) -> tuple[int, int]:
        """The first and last lit columns (or rows) of a line of pixels."""
        on = [i for i, px in enumerate(row) if px.max() > 128]
        return on[0], on[-1]


class TestPicture(RenderCase):
    def test_a_cut_shows_each_clip_s_frames_and_a_gap_is_black(self):
        src = counted(self.root / "c.mp4")
        ir = _ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 1.0), _clip("b", src, 0.5, 1.5, 0.5)])])
        self.assertAlmostEqual(shown(self.frame(ir, 16), 160, 90), 15, delta=1.5)
        self.assertTrue(is_black(self.frame(ir, 40)))
        self.assertAlmostEqual(shown(self.frame(ir, 46), 160, 90), 15, delta=1.5)
        self.assertAlmostEqual(shown(self.frame(ir, 51), 160, 90), 20, delta=1.5)

    def test_a_frame_is_drawn_from_only_the_clips_around_it(self):
        # So the picture check costs the frames it looks at, not the video's length: a clip far off is not read.
        ir = _ir([("V1", "video", [_clip("a", counted(self.root / "c.mp4"), 0.0, 0.0, 1.0),
                                   _clip("b", self.root / "gone.mp4", 0.0, 60.0, 1.0)])])
        self.assertAlmostEqual(shown(self.frame(ir, 16), 160, 90), 15, delta=1.5)

    def test_a_clip_that_plays_its_source_to_the_end_shows_its_last_frame(self):
        # Run 11's title, a HyperFrames .mov exactly the video's length, was gone from the video's last frame.
        ir = _ir([("V1", "video", [_clip("a", counted(self.root / "c.mp4", seconds=1), 0.0, 0.0, 1.0)])])
        self.assertAlmostEqual(shown(self.frame(ir, 30), 160, 90), 29, delta=1.5)

    def test_a_source_whose_clock_starts_late_is_drawn_and_heard(self):
        # A .ts or a camera's .MTS counts its time from where its clock was (here 1.4 s), not from 0.
        late = self.root / "cam.ts"
        _ffmpeg("-f", "lavfi", "-i", "nullsrc=size=320x180:rate=30:duration=2,geq=lum='N*4':cb=128:cr=128",
                "-f", "lavfi", "-i", "aevalsrc='0.125*sin(2*PI*440*t)':s=48000:d=2", "-c:v", "libx264", "-crf", "0",
                "-pix_fmt", "yuv420p", "-c:a", "aac", str(late))
        ir = _ir([("V1", "video", [_clip("a", late, 0.0, 0.0, 1.0)])])
        self.assertAlmostEqual(shown(self.frame(ir, 16), 160, 90), 15, delta=1.5)
        self.assertAlmostEqual(rms(render.sound(ir, self.root / "s.wav"), 0.5), FULL, delta=FULL * 0.1)

    def test_a_variable_rate_clip_holds_its_frame_across_a_gap(self):
        # A phone drops frames when it is busy: source frames 12-14 are missing, so 11 is held across them.
        gappy = self.root / "vfr.mp4"
        _ffmpeg("-f", "lavfi", "-i", "nullsrc=size=320x180:rate=30:duration=2,geq=lum='N*4':cb=128:cr=128,"
                "select='lt(mod(n,15),12)'", "-fps_mode", "vfr", "-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p",
                str(gappy))
        ir = _ir([("V1", "video", [_clip("a", gappy, 0.0, 0.0, 1.0)])])
        self.assertAlmostEqual(shown(self.frame(ir, 15), 160, 90), 11, delta=1.5)

    def test_a_sound_on_a_picture_track_draws_nothing(self):
        # A layer is a picture track unless the sidecar says otherwise, and an .m4a's cover is not a picture.
        wav = tone(self.root / "m.wav")
        covered = self.root / "m.m4a"
        _ffmpeg("-i", str(wav), "-f", "lavfi", "-i", "color=red:s=64x64:d=1", "-frames:v", "1", "-map", "0:a",
                "-map", "1:v", "-c:a", "aac", "-c:v", "png", "-disposition:v:0", "attached_pic", str(covered))
        for sound_file in (wav, covered):
            with self.subTest(sound_file.name):
                ir = _ir([("V1", "video", [_clip("a", plain(self.root / "g.mp4", "gray"), 0.0, 0.0, 1.0)]),
                          ("V2", "video", [_clip("m", sound_file, 0.0, 0.0, 1.0)])])
                self.assertAlmostEqual(float(self.frame(ir, 10)[90, 160].mean()), 128, delta=8)

    def test_tracks_stack_in_order_and_a_track_can_be_drawn_alone(self):
        ir = _ir([("V1", "video", [_clip("a", plain(self.root / "g.mp4", "gray"), 0.0, 0.0, 1.0)]),
                  ("Graphics", "graphics", [_clip("b", card(self.root / "k.mov", (100, 60, 120, 60)), 0.0, 0.0, 1.0)])])
        everything, picture, graphic = self.frame(ir, 10), self.frame(ir, 10, ["V1"]), self.frame(ir, 10, ["Graphics"])
        self.assertGreater(everything[90, 160].min(), 240)
        self.assertAlmostEqual(float(everything[10, 10].mean()), 128, delta=8)
        self.assertAlmostEqual(float(picture[90, 160].mean()), 128, delta=8)
        self.assertGreater(graphic[90, 160].min(), 240)
        self.assertTrue(graphic[10, 10].max() < 10)

    def test_fit_shows_the_tracks_below_and_fill_covers(self):
        below = _clip("g", plain(self.root / "g.mp4", "gray", (1080, 1920)), 0.0, 0.0, 1.0)
        src = bar(self.root / "b.mp4", 600, 80)
        for fill, expected in ((False, 128), (True, 0)):
            with self.subTest(fill=fill):
                ir = _ir([("V0", "video", [below]),
                          ("V1", "broll", [_clip("b", src, 0.0, 0.0, 1.0, transform={"fill": fill})])], 1080, 1920)
                self.assertAlmostEqual(float(self.frame(ir, 5)[100, 100].mean()), expected, delta=8)

    def test_a_quarter_size_picture_moved_into_a_corner(self):
        src = plain(self.root / "w.mp4", "white", (1920, 1080))
        ir = _ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 1.0,
                                         transform={"scale": 0.25, "position": {"x": 0.375, "y": 0.375}})])],
                 1920, 1080)
        image = self.frame(ir, 5)
        left, right = self.lit(image[945])
        top, bottom = self.lit(image[:, 1680])
        self.assertAlmostEqual((left + right) / 2, 1680, delta=2)
        self.assertAlmostEqual((top + bottom) / 2, 945, delta=2)
        self.assertAlmostEqual(right - left + 1, 480, delta=2)

    def test_opacity_half_shows_half(self):
        ir = _ir([("V1", "video", [_clip("a", plain(self.root / "w.mp4", "white"), 0.0, 0.0, 1.0, opacity=0.5)])])
        self.assertAlmostEqual(float(self.frame(ir, 5)[90, 160].mean()), 127.5, delta=3)

    def test_a_transparent_card_over_footage(self):
        ir = _ir([("V1", "video", [_clip("a", counted(self.root / "c.mp4"), 0.0, 0.0, 1.0)]),
                  ("Graphics", "graphics", [_clip("b", card(self.root / "k.mov", (100, 60, 120, 60)), 0.0, 0.0, 1.0)])])
        image = self.frame(ir, 21)
        self.assertGreater(image[90, 160].min(), 240)
        self.assertAlmostEqual(shown(image, 20, 20), 20, delta=1.5)

    def test_a_25_fps_source_plays_at_its_own_speed_in_a_30_fps_project(self):
        ir = _ir([("V1", "video", [_clip("a", counted(self.root / "c.mp4", fps=25), 0.0, 0.0, 1.5)])])
        self.assertAlmostEqual(shown(self.frame(ir, 31), 160, 90), 25, delta=1)

    def test_a_29_97_project_counts_frames_as_compile_osp_does(self):
        ir = _ir([("V1", "video", [_clip("a", counted(self.root / "c.mp4"), 0.0, 0.0, 1.5)])], fps=29.97)
        self.assertAlmostEqual(shown(self.frame(ir, sec_to_frames(1.0, 29.97) + 1), 160, 90), 30, delta=1)

    def test_a_clip_stored_on_its_side_is_drawn_upright(self):
        import cv2
        stored = self.root / "stored.mp4"
        _ffmpeg("-f", "lavfi", "-i", "color=black:s=320x180:r=30:d=1,drawbox=x=0:y=0:w=160:h=180:color=white:t=fill",
                "-pix_fmt", "yuv420p", str(stored))
        side = self.root / "side.mp4"
        _ffmpeg("-display_rotation:v:0", "90", "-i", str(stored), "-c", "copy", str(side))
        upright = self.root / "upright.png"     # what a player shows: FFmpeg's own decode turns it
        _ffmpeg("-i", str(side), "-vf", "scale=1080:1920", "-frames:v", "1", str(upright))
        ir = _ir([("V1", "video", [_clip("a", side, 0.0, 0.0, 1.0, transform={"fill": True})])], 1080, 1920)
        drawn, expected = self.frame(ir, 5).astype(int), cv2.imread(str(upright)).astype(int)
        self.assertLess(abs(drawn - expected).mean(), 8)

    def test_two_hundred_clips_render_a_few_clips_a_run(self):
        # Each clip open in a run holds a decoder (about 110 MiB): a long first cut must not open them all at once.
        import cv2
        src = counted(self.root / "c.mp4", seconds=1)
        tracks = [(f"T{t}", "video" if t == 0 else "graphics",
                   [_clip(f"t{t}c{n}", src, 0.3 + 0.3 * (n % 2), n * 0.1, 0.1) for n in range(50)]) for t in range(4)]
        scripts, real = [], render._run

        def spy(args, script=None):
            scripts.append(script or "")
            return real(args, script)
        with mock.patch.object(render, "_run", spy):
            out = render.video(_ir(tracks), self.root / "v.mp4")
        self.assertLessEqual(max(sum(line.startswith("movie=") for line in s.split("\n")) for s in scripts),
                             render.CLIPS_A_RUN)
        played, drawn = cv2.VideoCapture(str(out)), []
        while (got := played.read())[0]:
            drawn.append(shown(got[1], 160, 90))
        played.release()
        self.assertEqual(len(drawn), 150)
        for k, value in enumerate(drawn):     # clip k // 3 shows source frames 9-11 or 18-20 by turns
            self.assertAlmostEqual(value, 9 + 9 * (k // 3 % 2) + k % 3, delta=1.5, msg=k)

    def test_what_cannot_be_drawn_is_refused_by_name(self):
        src = plain(self.root / "g.mp4", "gray")
        cases = {"no source": {}, "blur": {"effects": [{"type": "blur", "params": {}}]},
                 "crop": {"transform": {"crop": {"x": 0, "y": 0, "width": 1, "height": 1}}},
                 "rotation": {"transform": {"rotation": 90}}, "zero frames": {"timeline_duration": 0.01}}
        for name, extra in cases.items():
            with self.subTest(name):
                clip = _clip("odd-one", src, 0.0, 0.0, 1.0, **extra)
                if name == "no source":
                    del clip["source"]
                with self.assertRaises(render.RenderError) as raised:
                    render.frames(_ir([("V1", "video", [clip])]), [{"frame": 1, "tracks": None,
                                                                  "out": self.root / "x.png"}])
                self.assertIn("odd-one", str(raised.exception))

    def test_video_writes_the_size_asked_whole_or_not_at_all(self):
        ir = _ir([("V1", "video", [_clip("a", counted(self.root / "c.mp4"), 0.0, 0.0, 1.0)])], 1080, 1920)
        out = render.video(ir, self.root / "v.mp4", (540, 960))
        probe = subprocess.run([_find_tool("ffprobe"), "-v", "error", "-count_frames", "-select_streams", "v:0",
                                "-show_entries", "stream=width,height,nb_read_frames", "-of", "csv=p=0", str(out)],
                               capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(probe, "540,960,30")
        gone = dict(ir["tracks"][0]["clips"][0], source=(self.root / "missing.mp4").as_posix())
        broken = _ir([("V1", "video", [gone])], 1080, 1920)
        with self.assertRaises(render.RenderError):
            render.video(broken, self.root / "w.mp4", (540, 960))
        self.assertEqual(sorted(p.name for p in self.root.iterdir() if p.name.startswith("w")), [])
        real = render._run

        def fails_writing(args, script=None):
            if str(args[-1]).endswith(".part.mp4"):
                Path(args[-1]).write_bytes(b"half a video")
                raise render.RenderError("the disk is full")
            return real(args, script)
        with mock.patch.object(render, "_run", fails_writing), self.assertRaises(render.RenderError):
            render.video(ir, self.root / "w.mp4", (540, 960))
        self.assertEqual(sorted(p.name for p in self.root.iterdir() if p.name.startswith("w")), [])

    def test_video_will_not_write_over_one_of_its_own_clips(self):
        src = counted(self.root / "talk.mp4")
        before = src.read_bytes()
        with self.assertRaises(render.RenderError) as raised:
            render.video(_ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 1.0)])]), self.root / "talk.mp4")
        self.assertIn("talk.mp4", str(raised.exception))
        self.assertEqual(src.read_bytes(), before)


class TestCurves(unittest.TestCase):
    def test_value_at_follows_each_curve(self):
        def keys(curve):
            return [{"at": 0.0, "value": 1.0}, {"at": 1.0, "value": 2.0, "curve": curve}]
        self.assertEqual(render._value_at(keys("hold"), 0.5), 1.0)
        self.assertEqual(render._value_at(keys("hold"), 1.0), 2.0)
        self.assertAlmostEqual(render._value_at(keys("linear"), 0.5), 1.5)
        self.assertAlmostEqual(render._value_at(keys("smooth"), 0.5), 1.5, places=6)
        self.assertLess(render._value_at(keys("smooth"), 0.25), 1.25)
        self.assertEqual(render._value_at(1.3, 0.5), 1.3)


class TestMotion(RenderCase):
    def width(self, ir: dict, n: int) -> int:
        left, right = self.lit(self.frame(ir, n)[960])
        return right - left + 1

    def test_a_punch_keeps_the_window_s_centre_where_the_reframe_put_it(self):
        # The window a 0.1 offset chooses is centred on source x 599.5; the bar spans 590-610.
        src = bar(self.root / "b.mp4", 590, 20)
        punch = [{"at": 0.5, "value": 1.0}, {"at": 0.5 + 1 / 30, "value": 1.3, "curve": "hold"}]
        ir = _ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 1.0, transform={
            "fill": True, "position": {"x": 0.1}, "scale": punch})])], 1080, 1920)
        widths = []
        for n in (8, 24):
            left, right = self.lit(self.frame(ir, n)[960])
            self.assertLess(abs((left + right) / 2 - 540), 1080 * 0.02, (n, left, right))
            widths.append(right - left + 1)
        self.assertGreater(widths[1], widths[0] * 1.2)

    def test_a_push_grows_smoothly(self):
        src = bar(self.root / "b.mp4", 600, 80, seconds=2)     # centred: 213 px wide filling 1080x1920
        push = [{"at": 0.0, "value": 1.0}, {"at": 1.0, "value": 2.0}]
        ir = _ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 1.5, transform={"fill": True, "scale": push})])],
                 1080, 1920)
        start, early, end = (self.width(ir, n) for n in (1, 8, 31))
        self.assertAlmostEqual(start, 213, delta=3)
        self.assertAlmostEqual(end, 427, delta=3)
        linear = 213 * 7 / 30
        self.assertGreater(early - start, linear * 0.2)
        self.assertLess(early - start, linear * 0.6)

    def test_a_ten_second_push_draws_to_its_end(self):
        # A push changes size every frame: 300 pieces, past what FFmpeg's parser takes as one flat sum.
        src = plain(self.root / "w.mp4", "white", seconds=10)
        push = [{"at": 0.0, "value": 1.0}, {"at": 10.0, "value": 1.1}]
        ir = _ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 10.0, transform={"fill": True, "scale": push})])],
                 1080, 1920)
        self.assertGreater(self.frame(ir, 300)[960, 540].min(), 240)

    def test_keyframed_position_moves_the_picture(self):
        src = plain(self.root / "w.mp4", "white", (1920, 1080))
        moves = [{"at": 0.0, "value": 0.0}, {"at": 1.0, "value": 0.25, "curve": "linear"}]
        ir = _ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 1.5,
                                         transform={"scale": 0.25, "position": {"x": moves}})])], 1920, 1080)
        for n, centre in ((16, 1920 * 0.625), (31, 1920 * 0.75)):
            left, right = self.lit(self.frame(ir, n)[540])
            self.assertAlmostEqual((left + right) / 2, centre, delta=2)

    def test_picture_fades_in_and_out_with_the_ease(self):
        white = plain(self.root / "w.mp4", "white")
        ir = _ir([("V1", "video", [_clip("a", white, 0.0, 0.0, 2.0,
                                         fade_in={"picture": 1.0}, fade_out={"picture": 1.0})])])
        self.assertTrue(is_black(self.frame(ir, 1)))
        self.assertLess(float(self.frame(ir, 9)[90, 160].mean()), 255 * 8 / 30 - 10)    # eased, below linear
        self.assertAlmostEqual(float(self.frame(ir, 16)[90, 160].mean()), 127.5, delta=12)
        self.assertGreater(self.frame(ir, 31)[90, 160].min(), 240)
        self.assertTrue(is_black(self.frame(ir, 60)))

    def test_fades_longer_than_the_clip_share_it(self):
        white = plain(self.root / "w.mp4", "white")
        ir = _ir([("V1", "video", [_clip("a", white, 0.0, 0.0, 1.0, opacity=0.8,
                                         fade_in={"picture": 1.0}, fade_out={"picture": 1.0})])])
        self.assertTrue(is_black(self.frame(ir, 1)))
        self.assertAlmostEqual(float(self.frame(ir, 16)[90, 160].mean()), 0.8 * 255, delta=4)


class TestSpeed(RenderCase):
    def test_a_2x_ramp_renders_the_frames_its_curve_names(self):
        ir = _ir([("V1", "video", [_clip("a", counted(self.root / "c.mp4"), 0.0, 0.0, 1.0, source_out=2.0,
                                         speed=[{"at": 0.0, "value": 2.0, "curve": "hold"}])])])
        for n in (5, 10, 20):
            self.assertAlmostEqual(shown(self.frame(ir, n), 160, 90), 2 * n - 2, delta=1.5)

    def test_a_smooth_ramp_follows_source_after(self):
        keys = motion.speed_keys({"speed": 2.0, "from": 0.3, "to": 0.8})
        length = motion.timeline_seconds(keys, 0.0, 2.0)
        ir = _ir([("V1", "video", [_clip("a", counted(self.root / "c.mp4"), 0.0, 0.0, length, source_out=2.0,
                                         speed=keys)])])
        for n in (10, 20, 30):
            expected = round(motion.source_after(keys, 0.0, (n - 1) / 30) * 30)
            self.assertAlmostEqual(shown(self.frame(ir, n), 160, 90), expected, delta=1)

    def test_a_quarter_speed_clip_holds_each_source_frame_four_times(self):
        # OpenShot shows round(source frame), halves up: the first frame twice, then each four times.
        ir = _ir([("V1", "video", [_clip("a", counted(self.root / "c.mp4"), 0.5, 0.0, 1.0, source_out=0.75,
                                         speed=[{"at": 0.5, "value": 0.25}])])])
        for n, expected in ((1, 15), (2, 15), (3, 16), (6, 16), (7, 17)):
            self.assertAlmostEqual(shown(self.frame(ir, n), 160, 90), expected, delta=0.4, msg=n)

    def test_a_punch_on_a_sped_clip_lands_on_its_source_moment(self):
        src = bar(self.root / "b.mp4", 600, 80, seconds=2)
        punch = [{"at": 1.0, "value": 1.0}, {"at": 1.0 + 1 / 30, "value": 1.3, "curve": "hold"}]
        ir = _ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 1.0, source_out=2.0,
                                         speed=[{"at": 0.0, "value": 2.0, "curve": "hold"}],
                                         transform={"fill": True, "scale": punch})])], 1080, 1920)
        before, after = (self.lit(self.frame(ir, n)[960]) for n in (14, 18))
        self.assertGreater(after[1] - after[0], (before[1] - before[0]) * 1.2)


class TestSound(RenderCase):
    def sound(self, ir: dict, **kwargs) -> Path:
        out = self.root / f"s{len(list(self.root.glob('s*.wav')))}.wav"
        render.sound(ir, out, **kwargs)
        return out

    def test_a_clip_s_sound_starts_where_it_is_placed(self):
        out = self.sound(_ir([("V1", "video", [_clip("a", tone(self.root / "t.mov"), 0.0, 1.0, 1.0)])]))
        self.assertLess(rms(out, 0.98), FULL * 0.01)
        self.assertAlmostEqual(rms(out, 1.01), FULL, delta=FULL * 0.05)

    def test_volume_db_turns_it_down(self):
        src = tone(self.root / "t.mov")
        loud, quiet = (self.sound(_ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 1.0, **extra)])]))
                       for extra in ({}, {"volume_db": -6.0}))
        self.assertAlmostEqual(rms(quiet, 0.5, 0.1) / rms(loud, 0.5, 0.1), 10 ** (-6 / 20), delta=0.025)

    def test_sound_fades_with_the_ease(self):
        out = self.sound(_ir([("V1", "video", [_clip("a", tone(self.root / "t.mov"), 0.0, 0.0, 1.0,
                                                     fade_in={"sound": 0.5})])]))
        self.assertLess(rms(out, 0.0), FULL * 0.05)
        self.assertAlmostEqual(rms(out, 0.245), FULL * 0.5, delta=FULL * 0.075)
        self.assertAlmostEqual(rms(out, 0.6), FULL, delta=FULL * 0.05)

    def test_one_track_alone_and_all_mixed(self):
        ir = _ir([("V1", "video", [_clip("a", tone(self.root / "t.mov"), 0.0, 0.0, 1.0)]),
                  ("Music", "audio", [_clip("m", tone(self.root / "m.wav", "sin(2*PI*1000*t)"), 0.0, 0.0, 1.0)])])
        alone, mixed = pitch(self.sound(ir, track="V1"), 0.2, 0.8), pitch(self.sound(ir), 0.2, 0.8)
        self.assertLess(alone(1000), alone(440) * 0.01)
        self.assertGreater(mixed(1000), mixed(440) * 0.5)
        self.assertGreater(mixed(440), mixed(1000) * 0.5)

    def test_a_2x_clip_s_sound_lasts_half_as_long(self):
        # 440 Hz for a second, then 880 Hz: at 2x the second half is heard from 0.5 s, at its own pitch.
        src = tone(self.root / "t.mov", "sin(2*PI*if(lt(t,1),440,880)*t)")
        ir = _ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 1.0, source_out=2.0,
                                         speed=[{"at": 0.0, "value": 2.0, "curve": "hold"}])]),
                  ("V2", "video", [_clip("b", counted(self.root / "c.mp4"), 0.0, 0.0, 2.0)])])
        out = self.sound(ir)
        self.assertGreater(rms(out, 0.97), FULL * 0.5)
        self.assertLess(rms(out, 1.02), FULL * 0.01)
        heard_late = pitch(out, 0.6, 0.9)
        self.assertGreater(heard_late(880), heard_late(440) * 10)

    def test_a_clip_with_no_sound_stream_is_silence(self):
        ir = _ir([("V1", "video", [_clip("a", counted(self.root / "c.mp4"), 0.0, 0.0, 1.0)]),
                  ("Music", "audio", [_clip("m", tone(self.root / "m.wav"), 0.0, 0.0, 1.0)])])
        self.assertAlmostEqual(rms(self.sound(ir), 0.5), FULL, delta=FULL * 0.05)
        self.assertLess(rms(self.sound(ir, track="V1"), 0.5, 0.4), 1.0)

    def test_the_video_carries_the_mix(self):
        ir = _ir([("V1", "video", [_clip("a", tone(self.root / "t.mov"), 0.0, 0.0, 1.0)]),
                  ("Music", "audio", [_clip("m", tone(self.root / "m.wav", "sin(2*PI*1000*t)"), 0.0, 0.0, 1.0)])])
        out = render.video(ir, self.root / "v.mp4")
        streams = subprocess.run([_find_tool("ffprobe"), "-v", "error", "-show_entries",
                                  "stream=codec_type,codec_name,duration", "-of", "csv=p=0", str(out)],
                                 capture_output=True, text=True, check=True).stdout.split()
        audio = next(line.split(",") for line in streams if ",audio," in f",{line},")
        self.assertEqual(audio[0], "aac")
        self.assertAlmostEqual(float(audio[-1]), 1.0, delta=0.05)

    def test_rate_and_mono_are_as_asked(self):
        out = self.sound(_ir([("V1", "video", [_clip("a", tone(self.root / "t.mov"), 0.0, 0.0, 1.0)])]),
                         rate=16000, mono=True)
        with wave.open(str(out)) as w:
            self.assertEqual((w.getframerate(), w.getnchannels()), (16000, 1))


class TestLooks(RenderCase):
    def graded(self, path: str, **params) -> float:
        src = plain(self.root / "g.mp4", "0x404040")
        ir = _ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 1.0,
                                         effects=[{"type": "lut", "params": {"path": path, **params}}])])])
        return float(self.frame(ir, 5)[90, 160].mean())

    def cube(self, folder: Path) -> str:
        """A 2-point look that inverts the picture."""
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "invert.cube"
        path.write_text("LUT_3D_SIZE 2\n" + "".join(f"{1 - r} {1 - g} {1 - b}\n" for b in (0, 1) for g in (0, 1)
                                                      for r in (0, 1)), encoding="utf-8")
        return str(path.resolve())

    def test_a_lut_grades_the_clip(self):
        self.assertAlmostEqual(self.graded(self.cube(self.root)), 191, delta=3)

    def test_a_lut_at_half_intensity_is_halfway(self):
        self.assertAlmostEqual(self.graded(self.cube(self.root), intensity=0.5), 127, delta=4)

    def test_a_look_at_part_strength_on_a_zoom_grades_every_size(self):
        # FFmpeg's blend crashes when its frames change size, so the look goes on before the zoom.
        src = plain(self.root / "g.mp4", "0x404040")
        effects = [{"type": "lut", "params": {"path": self.cube(self.root), "intensity": 0.5}}]
        for scale in ((1.0, 1.5), (1.5, 1.0)):
            with self.subTest(scale):
                zoom = {"scale": [{"at": 0.0, "value": scale[0]}, {"at": 1.0, "value": scale[1]}]}
                ir = _ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 1.0, effects=effects, transform=zoom)])])
                frames = np.fromfile(render.raw(ir, 1, 30, ["V1"], self.root / "z.rgba"), np.uint8).reshape(30, -1, 4)
                self.assertLess(np.abs(frames[..., :3].astype(int) - 127).max(), 5)

    def test_an_empty_lut_path_is_the_look_switched_off(self):
        self.assertAlmostEqual(self.graded(""), 64, delta=3)

    def test_a_lut_in_a_folder_with_a_space_and_a_drive_grades(self):
        path = self.cube(self.root / "my looks")
        self.assertIn(" ", path)
        self.assertAlmostEqual(self.graded(path), 191, delta=3)


class TestCommand(RenderCase):
    """python -m project.render: a project file as a full-size MP4 beside it."""

    def command(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-m", "project.render", *map(str, args)],
                              cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True)

    @staticmethod
    def size(path: Path) -> str:
        return subprocess.run([_find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
                               "stream=width,height", "-of", "csv=p=0", str(path)],
                              capture_output=True, text=True).stdout.strip()

    def test_the_command_renders_an_ir_file_at_full_size(self):
        ir = _ir([("v", "video", [_clip("c1", plain(self.root / "red.mp4", "red"), 0.0, 0.0, 1.0)])], 1080, 1920)
        (self.root / "p.ir.json").write_text(json.dumps(ir), encoding="utf-8")
        result = self.command(self.root / "p.ir.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.size(self.root / "p.mp4"), "1080,1920")

    def test_the_command_writes_over_a_file_only_when_told_to(self):
        # first_cut names its project after the recording, so talk.osp's default MP4 is the recording itself.
        ir = _ir([("v", "video", [_clip("c1", plain(self.root / "red.mp4", "red"), 0.0, 0.0, 1.0)])], 1080, 1920)
        (self.root / "p.ir.json").write_text(json.dumps(ir), encoding="utf-8")
        (self.root / "p.mp4").write_bytes(b"the creator's own export")
        refused = self.command(self.root / "p.ir.json")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("--out", refused.stderr)
        self.assertEqual((self.root / "p.mp4").read_bytes(), b"the creator's own export")
        replaced = self.command(self.root / "p.ir.json", "--out", self.root / "p.mp4")
        self.assertEqual(replaced.returncode, 0, replaced.stderr)
        self.assertEqual(self.size(self.root / "p.mp4"), "1080,1920")

    def test_the_command_reads_an_openshot_project_back_and_names_what_it_leaves_out(self):
        from project.compile_osp import compile_file
        from project.openshot_template import profile_dirs
        from project.parse_osp import unsupported_content
        if not profile_dirs():
            self.skipTest("OpenShot's profiles not found; is OpenShot installed?")
        ir = _ir([("v", "video", [_clip("c1", plain(self.root / "red.mp4", "red"), 0.0, 0.0, 1.0)])], 1920, 1080)
        (self.root / "p.ir.json").write_text(json.dumps(ir), encoding="utf-8")
        osp = compile_file(self.root / "p.ir.json", self.root / "p.osp")
        data = json.loads(osp.read_text(encoding="utf-8"))
        data["clips"][0].setdefault("effects", []).append({"id": "BLUR000001", "class_name": "Blur", "type": "Blur"})
        osp.write_text(json.dumps(data), encoding="utf-8")
        left_out = unsupported_content(osp)
        self.assertTrue(any("Blur" in item for item in left_out), left_out)
        result = self.command(osp)
        self.assertEqual(result.returncode, 0, result.stderr)
        for item in left_out:
            self.assertIn(f"! {item}", result.stdout)
        self.assertEqual(self.size(self.root / "p.mp4"), "1920,1080")


if __name__ == "__main__":
    unittest.main()
