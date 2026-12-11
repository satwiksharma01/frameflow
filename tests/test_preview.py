"""A small preview of every build, drawn by Frameflow's own renderer for the app to play."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project import media, preview
from project.media import MediaError, _find_tool


def _ir(source: Path) -> dict:
    return {"schema_version": "0.3.0",
            "project": {"name": "p", "width": 1080, "height": 1920, "fps": 30, "source_frame_rate_mode": "cfr"},
            "tracks": [{"id": "V1", "type": "video", "clips": [
                {"id": "clip1", "source": source.as_posix(), "source_in": 0.0, "source_out": 2.0,
                 "timeline_start": 0.0, "timeline_duration": 2.0}]}]}


class TestPreview(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_a_preview_is_540_on_its_shorter_side(self):
        self.assertEqual(preview.size(1080, 1920), (540, 960))
        self.assertEqual(preview.size(1920, 1080), (960, 540))
        self.assertEqual(preview.size(1080, 1080), (540, 540))

    def test_a_failed_render_leaves_nothing(self):
        with self.assertRaises(preview.PreviewError) as raised:
            preview.render(_ir(self.root / "gone.mp4"), self.root / "v-preview.mp4", 540, 960)
        self.assertTrue(str(raised.exception).startswith("Frameflow could not render the preview: "))
        self.assertIn("gone.mp4", str(raised.exception))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_a_preview_the_app_has_open_is_a_preview_error(self):
        # Windows will not replace a file a player has open.
        with mock.patch.object(preview, "video", side_effect=PermissionError("v-preview.mp4 is in use")), \
                self.assertRaises(preview.PreviewError) as raised:
            preview.render(_ir(self.root / "clip.mp4"), self.root / "v-preview.mp4", 540, 960)
        self.assertIn("in use", str(raised.exception))

    def test_without_ffmpeg_there_is_no_preview(self):
        def missing(name):
            raise MediaError(f"{name} not found")
        with mock.patch.object(media, "_find_tool", missing), self.assertRaises(preview.PreviewError) as raised:
            preview.render(_ir(self.root / "clip.mp4"), self.root / "v-preview.mp4", 540, 960)
        self.assertTrue(str(raised.exception).startswith("Frameflow could not render the preview: "))
        self.assertIn("ffprobe not found", str(raised.exception))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_a_real_project_previews_with_its_length_picture_and_sound(self):
        try:
            ffprobe, ffmpeg = _find_tool("ffprobe"), _find_tool("ffmpeg")
        except MediaError:
            self.skipTest("FFmpeg is not installed")
        clip = self.root / "clip.mp4"
        subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:d=2",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-pix_fmt", "yuv420p", "-shortest",
                        str(clip)], check=True)

        out = preview.render(_ir(clip), self.root / "p-preview.mp4", *preview.size(1080, 1920))
        found = json.loads(subprocess.run(
            [ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(out)],
            capture_output=True, text=True, check=True).stdout)
        streams = {s["codec_type"]: s for s in found["streams"]}
        self.assertEqual((streams["video"]["codec_name"], streams["video"]["width"], streams["video"]["height"]),
                         ("h264", 540, 960))
        self.assertEqual(streams["audio"]["codec_name"], "aac")
        self.assertAlmostEqual(float(found["format"]["duration"]), 2.0, delta=0.1)


if __name__ == "__main__":
    unittest.main()
