"""Graphics rendered by HyperFrames."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project import hyperframes
from project.media import _find_tool

# A yellow box for a second, seekable as HyperFrames needs without GSAP: it seeks any object in window.__timelines.
_BOX = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>box</title>
<style>*{margin:0}html,body{width:640px;height:360px;overflow:hidden;background:transparent}
#root{width:640px;height:360px;position:relative}
#box{position:absolute;left:220px;top:130px;width:200px;height:100px;background:#FFE14D}</style></head>
<body><div id="root" data-composition-id="main" data-start="0" data-duration="1" data-width="640" data-height="360" data-fps="30">
<div id="box" class="clip" data-start="0" data-duration="1" data-track-index="0"></div></div>
<script>
let now = 0;
const timeline = {
  seek(t) { now = t; return timeline; }, time() { return now; }, duration() { return 1; },
  totalDuration() { return 1; }, progress() { return now; }, pause() { return timeline; },
  play() { return timeline; }, paused() { return true; }, isActive() { return false; },
};
window.__timelines = { main: timeline };
</script></body></html>
"""


def _project(width=1920, height=1080):
    return {"name": "p", "width": width, "height": height, "fps": 30.0, "source_frame_rate_mode": "cfr"}


def _composition(folder: Path, page: str = '<div data-composition-id="main" data-duration="1"></div>') -> dict:
    """A clip of a composition folder holding `page` as its index.html."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(page, encoding="utf-8")
    return {"id": "clip1", "timeline_start": 0, "timeline_duration": 1.0, "generator": "hyperframes",
            "generator_params": {"composition": str(folder)}}


def _written(composition, out, fps):
    """hyperframes.render without HyperFrames."""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b"mov")
    return out


class TestCompositions(unittest.TestCase):
    def test_frame_rates_are_written_as_hyperframes_accepts_them(self):
        self.assertEqual(hyperframes._rate(30.0), "30")
        self.assertEqual(hyperframes._rate(29.97), "30000/1001")

    def test_a_render_is_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = _composition(Path(tmp) / "board")
            with mock.patch.object(hyperframes, "render", wraps=_written) as render:
                first = hyperframes.render_clip(clip, _project(), Path(tmp))
                second = hyperframes.render_clip(clip, _project(), Path(tmp))
                _composition(Path(tmp) / "board", "<p>Other</p>")
                hyperframes.render_clip(clip, _project(), Path(tmp))
        self.assertEqual(first, second)
        self.assertEqual(render.call_count, 2)

    def test_render_generated_gives_the_clip_its_file(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(hyperframes, "render", _written):
            clip = dict(_composition(Path(tmp) / "board"), timeline_start=3.0, timeline_duration=2.0)
            ir = {"project": _project(), "tracks": [{"id": "Graphics", "type": "graphics", "clips": [clip]}]}
            hyperframes.render_generated(ir, Path(tmp))
        self.assertTrue(clip["source"].endswith(".mov"))
        self.assertEqual((clip["source_in"], clip["source_out"]), (0.0, 2.0))

    def test_hyperframes_refuses_a_text_clip(self):
        clip = {"id": "clip1", "timeline_start": 0, "timeline_duration": 2.0, "generator": "hyperframes",
                "text": "Hello", "generator_params": {"layout": "title"}}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(hyperframes, "render") as render, \
                self.assertRaises(hyperframes.HyperFramesError) as cm:
            hyperframes.render_clip(clip, _project(), Path(tmp))
        self.assertIn("'clip1'", str(cm.exception))
        self.assertIn("composition", str(cm.exception))
        render.assert_not_called()


class TestOverlay(unittest.TestCase):
    def test_an_overlay_is_copied_with_the_videos_length_and_its_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "board"
            source.mkdir()
            (source / "index.html").write_text('<div id="root" data-composition-id="main" data-duration="1">'
                                               '<div class="clip" data-duration="5"></div></div>', encoding="utf-8")
            (source / "face.png").write_bytes(b"png")
            data = {"split": 0.6, "moments": {"turn": 8.7}}
            copy = hyperframes.overlay(source, Path(tmp), 21.6, data)
            page = (copy / "index.html").read_text(encoding="utf-8")
            self.assertEqual(page.count('data-duration="21.6"'), 2)      # every layer lasts the whole video
            self.assertEqual((copy / "face.png").read_bytes(), b"png")    # its own files go with it
            script = (copy / "frameflow.js").read_text(encoding="utf-8")
            self.assertEqual(json.loads(script.removeprefix("window.FRAMEFLOW = ").rstrip().removesuffix(";")),
                             {"duration": 21.6, "split": 0.6, "moments": {"turn": 8.7}})
            self.assertEqual(hyperframes.overlay(source, Path(tmp), 21.6, data), copy)    # made once
            self.assertNotEqual(hyperframes.overlay(source, Path(tmp), 20.0, data), copy)


class TestBrandKit(unittest.TestCase):
    def kit(self, folder: Path, **fields):
        (folder / "brand.json").write_text(json.dumps(fields), encoding="utf-8")
        return mock.patch.object(hyperframes, "BRAND_FILE", folder / "brand.json")

    def test_without_a_kit_the_brand_is_frameflows_own(self):
        with mock.patch.object(hyperframes, "BRAND_FILE", Path("no/such/brand.json")):
            self.assertEqual(hyperframes.brand(), hyperframes.BRAND)

    def test_a_kit_that_needs_fixing_says_where(self):
        for fields, expected in [({"text": "white"}, "does not match"),
                                 ({"colour": "#FFFFFF"}, "colour"),
                                 ({"font": 'Arial"}body{color:red'}, "does not match"),
                                 ({"font": "missing.ttf"}, "missing.ttf"),
                                 ({"logo": "missing.png"}, "missing.png")]:
            with self.subTest(fields=fields), tempfile.TemporaryDirectory() as tmp, self.kit(Path(tmp), **fields):
                with self.assertRaises(hyperframes.HyperFramesError) as cm:
                    hyperframes.brand()
                self.assertIn("brand", str(cm.exception))
                self.assertIn(expected, str(cm.exception))


class TestRealRender(unittest.TestCase):
    def test_a_composition_renders_with_a_transparent_background(self):
        if shutil.which("npx") is None:
            self.skipTest("Node.js is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            clip = _composition(Path(tmp) / "board", _BOX)
            mov = hyperframes.render_clip(clip, _project(640, 360), Path(tmp))
            probe = subprocess.run([_find_tool("ffprobe"), "-v", "error", "-show_entries",
                                    "stream=pix_fmt,width,height", "-of", "csv=p=0", str(mov)],
                                   capture_output=True, text=True)
            corner = subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-ss", "0.5", "-i", str(mov),
                                     "-frames:v", "1", "-vf", "alphaextract,crop=40:40:0:0",
                                     "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True)
        self.assertEqual(probe.stdout.strip(), "640,360,yuva444p12le")
        self.assertEqual(max(corner.stdout), 0)          # nothing drawn in the corner


if __name__ == "__main__":
    unittest.main()
