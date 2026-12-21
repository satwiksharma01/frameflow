"""The test set: its file of prompts, the material it fetches, the counts and summary of a run, and a run itself."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project import testset

GOOD = {"id": "moon-steps", "prompt": "15 seconds that stop the scroll: the first steps on the Moon",
        "shape": "9:16", "mode": "stop", "format": "reel", "material": [
            {"role": "footage", "url": "https://images-assets.nasa.gov/video/x/x~small.mp4", "sha256": "a" * 64,
             "licence": "https://www.nasa.gov/nasa-brand-center/images-and-media/", "credit": "NASA"}]}


def covering() -> list[dict]:
    """A sound set: GOOD, then one prompt for each other mode, so every mode and every format is covered."""
    return [GOOD] + [dict(GOOD, id=f"p-{mode}", mode=mode, format=fmt) for mode, fmt in
                     zip(("show", "persuade", "teach", "tell"), ("youtube", "pitch", "product-ad", "reel"))]


class TestTheSet(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_a_sound_set_has_no_problems(self):
        self.assertEqual(testset.check_set(covering()), [])

    def test_a_broken_set_says_what_is_wrong(self):
        bad_file = dict(GOOD["material"][0], sha256="xyz", credit="", url="http://example.com/")
        problems = testset.check_set(covering() + [dict(GOOD), dict(GOOD, id="Bad Id", shape="4:3", material=[bad_file])])
        for words in ("moon-steps is used twice", "Bad Id", "4:3", "sha256", "credit", "https"):
            self.assertTrue(any(words in p for p in problems), (words, problems))

    def test_a_set_that_leaves_out_a_mode_or_a_format_says_which(self):
        self.assertIn("no prompt's mode is teach", testset.check_set([p for p in covering() if p["mode"] != "teach"]))
        self.assertIn("no prompt's format is pitch",
                      testset.check_set([p for p in covering() if p["format"] != "pitch"]))

    def test_material_is_fetched_once_and_checked(self):
        entry = GOOD["material"][0]

        def download(url, dest, sha256):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"video")
            return dest
        with mock.patch.object(testset, "MATERIAL", self.root), \
                mock.patch.object(testset, "_download", side_effect=download) as got:
            first, second = testset.fetch(entry), testset.fetch(entry)
        self.assertEqual(first, self.root / ("a" * 12) / "x~small.mp4")
        self.assertEqual(second, first)
        got.assert_called_once_with(entry["url"], first, entry["sha256"])


if __name__ == "__main__":
    unittest.main()
