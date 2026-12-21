"""The run record: one line in a video's run.jsonl for each job, step, answer and check, written by Frameflow."""
import contextlib
import io
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import test_app_think
from project import produce, run_record, thinkers
from project.thinkers import MAX_FIX_ROUNDS, Agent, AgentThinker, KeyThinker, StandInThinker, ThinkError
from test_app_think import DRAFT, PROMPT, _main
from test_thinkers import KEY, SCHEMA, _FakeClaude, refuse_zero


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


class TestAnswersInTheRecord(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def answered(self, thinker):
        with run_record.job(self.folder, "j"), contextlib.suppress(ThinkError):
            thinker.answer("system", "request", SCHEMA, refuse_zero)
        return [l for l in run_record.read(self.folder) if l["event"] == "answer"]

    def test_every_try_is_counted_with_its_problems(self):
        [line] = self.answered(StandInThinker(["no json here", {"a": "one"}, {"a": 0}, {"a": 1}]))
        problems = [t["problems"] for t in line["attempts"]]
        self.assertEqual(len(problems), 4)
        self.assertIn("json block", problems[0][0])
        self.assertIn("is not of type 'integer'", problems[1][0])
        self.assertEqual(problems[2:], [["a must not be 0"], []])
        self.assertTrue(line["ok"])
        self.assertTrue(all(t["seconds"] >= 0 for t in line["attempts"]))

    def test_an_answer_out_of_fix_rounds_is_not_ok(self):
        [line] = self.answered(StandInThinker([{"a": 0}] * (MAX_FIX_ROUNDS + 1)))
        self.assertEqual((len(line["attempts"]), line["ok"]), (MAX_FIX_ROUNDS + 1, False))

    def test_a_try_that_stops_is_recorded_with_its_line(self):
        [line] = self.answered(StandInThinker([]))
        self.assertEqual(line["attempts"][0]["problems"], ["The stand-in thinker has no answers left."])
        self.assertFalse(line["ok"])

    def test_a_key_thinkers_tries_are_counted(self):
        with mock.patch("anthropic.Anthropic", return_value=_FakeClaude({"a": 0}, {"a": 1})):
            thinker = KeyThinker("anthropic", KEY)
        [line] = self.answered(thinker)
        self.assertEqual([t["problems"] for t in line["attempts"]], [["a must not be 0"], []])

    def test_a_thinker_is_named_with_its_version(self):
        self.assertEqual(thinkers.label(StandInThinker([])), "Stand-in thinker")
        agent = AgentThinker(Agent("fake", "Fake agent", "fake"))
        with mock.patch.object(thinkers, "_version", return_value="2.1.0"):
            self.assertEqual(thinkers.label(agent), "Fake agent 2.1.0")
        with mock.patch.object(thinkers, "_version", return_value=None):
            self.assertEqual(thinkers.label(agent), "Fake agent")


class TestJobsInTheRecord(test_app_think._Plan):
    def test_an_app_job_is_recorded(self):
        code, _, _ = _main(self.root, "start", self.folder, "--prompt", PROMPT, answers=[DRAFT])
        self.assertEqual(code, 0)
        lines = run_record.read(self.folder)
        self.assertEqual((lines[0]["event"], lines[0]["job"], lines[0]["thinker"]),
                         ("begin", "app_think start", "Stand-in thinker"))
        steps = [l["name"] for l in lines if l["event"] == "step"]
        self.assertEqual(steps[:2], ["Preparing the material", "Writing the plan with Stand-in thinker"])
        self.assertEqual([l["ok"] for l in lines if l["event"] == "answer"], [True])
        self.assertEqual((lines[-1]["event"], lines[-1]["ok"]), ("end", True))

    def test_no_line_holds_the_key(self):
        client = _FakeClaude(RuntimeError(f"401 for {KEY}: invalid x-api-key ...{KEY[8:]}"))
        with mock.patch("anthropic.Anthropic", return_value=client):
            code, _, _ = _main(self.root, "start", self.folder, "--prompt", PROMPT,
                               FRAMEFLOW_THINKER="key", FRAMEFLOW_SERVICE="anthropic", FRAMEFLOW_KEY=KEY)
        self.assertEqual(code, 1)
        text = (self.folder / run_record.RECORD_FILE).read_text(encoding="utf-8")
        self.assertNotIn(KEY, text)
        self.assertNotIn("0123456789", text)

    def test_a_produce_stage_is_recorded_by_its_name(self):
        self.folder.mkdir()
        for args, name in ((["--render"], "produce --render"), (["--choose", "c2"], "produce --choose c2")):
            with mock.patch("sys.argv", ["produce", str(self.folder), *args]), self.assertRaises(SystemExit), \
                    contextlib.redirect_stdout(io.StringIO()):
                produce.main()
            begin, end = [l for l in run_record.read(self.folder) if l["event"] in ("begin", "end")][-2:]
            self.assertEqual((begin["job"], end["ok"]), (name, False))


if __name__ == "__main__":
    unittest.main()
