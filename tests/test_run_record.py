"""The run record: one line in a video's run.jsonl for each job, step, answer and check, written by Frameflow."""
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from project import run_record

KEY = "sk-test-0123456789abcdef"


class TestTheRecord(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_nothing_is_written_without_a_job(self):
        run_record.mark("Preparing the material")
        run_record.event("answer", attempts=[], ok=True)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_a_job_writes_its_begin_its_steps_and_its_end(self):
        with run_record.job(self.folder, "app_think start", thinker="Stand-in thinker"):
            run_record.mark("Preparing the material")
        lines = run_record.read(self.folder)
        self.assertEqual([l["event"] for l in lines], ["begin", "step", "end"])
        self.assertEqual((lines[0]["job"], lines[0]["thinker"]), ("app_think start", "Stand-in thinker"))
        self.assertIn("frameflow", lines[0])
        self.assertEqual(lines[1]["name"], "Preparing the material")
        self.assertEqual(lines[2], {"at": lines[2]["at"], "event": "end", "ok": True})
        self.assertTrue(all(datetime.fromisoformat(l["at"]).tzinfo for l in lines))

    def test_a_failing_job_ends_with_its_line_and_still_fails(self):
        with self.assertRaises(ValueError), run_record.job(self.folder, "produce --build"):
            raise ValueError("the storyboard\nneeds fixing")
        end = run_record.read(self.folder)[-1]
        self.assertEqual((end["event"], end["ok"], end["error"]), ("end", False, "the storyboard needs fixing"))

    def test_the_end_never_holds_the_key(self):
        with self.assertRaises(RuntimeError), run_record.job(self.folder, "app_think start", secret=KEY):
            raise RuntimeError(f"401 for {KEY}: invalid x-api-key ...{KEY[8:]}")
        text = (self.folder / run_record.RECORD_FILE).read_text(encoding="utf-8")
        self.assertNotIn(KEY, text)
        self.assertNotIn("0123456789", text)

    def test_lines_wait_until_the_folder_exists(self):
        later = self.folder / "video"
        with run_record.job(later, "produce --prepare"):
            run_record.mark("Preparing the material")
            self.assertFalse(later.exists())
            later.mkdir()
            run_record.mark("Transcribing")
        self.assertEqual([l["event"] for l in run_record.read(later)], ["begin", "step", "step", "end"])

    def test_a_job_whose_folder_never_appears_makes_nothing(self):
        never = self.folder / "refused"
        with self.assertRaises(ValueError), run_record.job(never, "produce --prepare"):
            raise ValueError("no such project")
        self.assertFalse(never.exists())

    def test_any_script_is_kept_as_written(self):                                      # Review Focus 2
        with run_record.job(self.folder, "j"):
            run_record.mark("Writing “Café — naïve” ✓")
        self.assertEqual(run_record.read(self.folder)[1]["name"], "Writing “Café — naïve” ✓")

    def test_a_half_written_line_is_skipped(self):                                     # Review Focus 3
        with run_record.job(self.folder, "j"):
            pass
        with open(self.folder / run_record.RECORD_FILE, "a", encoding="utf-8") as f:
            f.write('{"at": "2026-12-2')
        self.assertEqual(len(run_record.read(self.folder)), 2)

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_frameflow_is_the_commit(self):
        found = run_record.frameflow()
        self.assertRegex(found["commit"], "^[0-9a-f]{7,}$")
        self.assertIsInstance(found["changed"], bool)

    def test_without_git_frameflow_is_nothing(self):                                   # Review Focus 4
        with mock.patch.object(run_record.subprocess, "run", side_effect=FileNotFoundError):
            self.assertIsNone(run_record.frameflow())


if __name__ == "__main__":
    unittest.main()
