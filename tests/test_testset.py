"""The test set: its file of prompts, the material it fetches, the counts and summary of a run, and a run itself."""
import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import test_produce
from project import media, produce, run_record, testset
from project.thinkers import StandInThinker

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

    def test_the_committed_set_is_sound(self):
        self.assertEqual(testset.check_set(testset.load()), [])
        self.assertEqual(len(testset.load()), 10)

    def test_an_excerpt_is_two_times_in_order(self):
        def cut(excerpt):
            return [dict(GOOD, material=[dict(GOOD["material"][0], excerpt=excerpt)])] + covering()[1:]
        self.assertEqual(testset.check_set(cut([434, 610])), [])
        for bad in ([610, 434], [5], "7:14", [-1, 3]):
            self.assertTrue(any("excerpt" in p for p in testset.check_set(cut(bad))), bad)

    def test_an_excerpt_is_cut_once_from_the_checked_download(self):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self.skipTest("FFmpeg not found")
        entry = dict(GOOD["material"][0], url="https://example.invalid/talk.mp4", excerpt=[1, 3])

        def download(url, dest, sha256):
            dest.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=10:duration=5",
                            "-g", "1", "-pix_fmt", "yuv420p", str(dest)], check=True)
            return dest
        with mock.patch.object(testset, "MATERIAL", self.root), \
                mock.patch.object(testset, "_download", side_effect=download) as got:
            first = testset.fetch(entry)
            made = first.stat().st_mtime_ns
            second = testset.fetch(entry)
        self.assertEqual(first, self.root / ("a" * 12) / "talk-1-3s.mp4")
        self.assertEqual((second, second.stat().st_mtime_ns), (first, made))
        got.assert_called_once()
        self.assertAlmostEqual(float(media.probe(first)["format"]["duration"]), 2, delta=0.2)


START = datetime(2026, 12, 22, 10, 0, 0)


def _record(folder: Path, *lines: dict) -> None:
    """Write a run record afresh, each line's `t` becoming its `at`: the start time plus `t` seconds."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / run_record.RECORD_FILE).write_text("".join(json.dumps(
        {"at": (START + timedelta(seconds=line["t"])).isoformat(timespec="milliseconds"),
         **{k: v for k, v in line.items() if k != "t"}}, ensure_ascii=False) + "\n" for line in lines), encoding="utf-8")


class TestCounts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.video = Path(tmp.name) / "moon-steps"

    def test_a_finished_video_is_counted(self):
        _record(self.video,
                {"t": 0, "event": "begin", "job": "testset start"}, {"t": 0, "event": "step", "name": "Writing the plan"},
                {"t": 50, "event": "answer", "ok": True, "attempts": [{"seconds": 30.0, "problems": ["x"]},
                                                                     {"seconds": 20.0, "problems": []}]},
                {"t": 50, "event": "questions", "removed": ["Q1", "Q2"]}, {"t": 51, "event": "end", "ok": True},
                {"t": 60, "event": "begin", "job": "testset build"}, {"t": 60, "event": "step", "name": "Building the project"},
                {"t": 80, "event": "checks", "seconds": 14.5, "target_seconds": 15,
                 "picture": {"looked": 5, "problems": [{"at": 2.0, "what": "black"}]},
                 "joins": {"checked": 2, "suspect": [{"at": 4.0}]}},
                {"t": 90, "event": "end", "ok": True})
        (self.video / "brief.json").write_text(json.dumps({"mode": "stop"}), encoding="utf-8")
        (self.video / "look").mkdir()
        (self.video / "look" / "look.json").write_text(json.dumps({"verdict": "fix", "findings": []}), encoding="utf-8")
        c = testset.counts(self.video)
        self.assertEqual({k: c[k] for k in ("requests", "fix_rounds", "out_of_rounds", "questions", "picture_problems",
                                            "suspect_joins", "seconds", "target_seconds", "verdict", "mode", "stopped")},
                         {"requests": 1, "fix_rounds": 1, "out_of_rounds": 0, "questions": 2, "picture_problems": 1,
                          "suspect_joins": 1, "seconds": 14.5, "target_seconds": 15, "verdict": "fix", "mode": "stop",
                          "stopped": None})
        self.assertEqual((c["thinking"], c["building"], c["total"]), (50.0, 30.0, 90.0))
        self.assertEqual(c["steps"], {"Writing the plan": [50.0], "Building the project": [20.0]})

    def test_a_failed_job_is_where_it_stopped(self):
        _record(self.video, {"t": 0, "event": "begin", "job": "testset approve"},
                {"t": 5, "event": "end", "ok": False, "error": "The plan's facts need fixing"})
        self.assertEqual(testset.counts(self.video)["stopped"], "The plan's facts need fixing")

    def test_a_job_killed_from_outside_does_not_run_on_into_the_next(self):              # Review Focus 1
        _record(self.video, {"t": 0, "event": "begin", "job": "app_think start"}, {"t": 0, "event": "step", "name": "A"},
                {"t": 100, "event": "begin", "job": "app_think start"}, {"t": 100, "event": "step", "name": "B"},
                {"t": 110, "event": "end", "ok": True})
        c = testset.counts(self.video)
        self.assertEqual((c["steps"], c["stopped"]), ({"B": [10.0]}, None))
        _record(self.video, {"t": 0, "event": "begin", "job": "testset build"}, {"t": 0, "event": "step", "name": "A"})
        self.assertEqual(testset.counts(self.video)["stopped"], "it stopped before its job ended")

    def test_lines_from_later_parts_are_left_alone(self):                                # Review Focus 3
        _record(self.video, {"t": 0, "event": "begin", "job": "testset build"},
                {"t": 1, "event": "fix", "what": "moved the title"}, {"t": 2, "event": "end", "ok": True})
        self.assertEqual(testset.counts(self.video)["requests"], 0)

    def test_the_set_is_added_up(self):
        each = {"a": {"requests": 2, "fix_rounds": 1, "out_of_rounds": 0, "questions": 1, "picture_problems": None,
                      "suspect_joins": 0, "seconds": 14.0, "target_seconds": 15, "verdict": "good", "stopped": None,
                      "total": 60.0, "steps": {"Building the project": [10.0, 30.0]},
                      "styled": 1, "simple": 0, "moves": 3, "fallbacks": 0},
                "b": {"requests": 3, "fix_rounds": 0, "out_of_rounds": 1, "questions": 0, "picture_problems": 2,
                      "suspect_joins": None, "seconds": None, "target_seconds": 20, "verdict": None,
                      "stopped": "it broke", "total": 120.0, "steps": {"Building the project": [20.0]},
                      "styled": 0, "simple": 0, "moves": 0, "fallbacks": 0}}
        t = testset.totals(each, {"a": 4, "b": 2, "z": 5})
        keys = ("requests", "fix_rounds", "out_of_rounds", "questions", "picture_problems", "suspect_joins",
                "seconds", "target_seconds", "stopped", "good", "fix")
        self.assertEqual({k: t[k] for k in keys},
                         {"requests": 5, "fix_rounds": 1, "out_of_rounds": 1, "questions": 1, "picture_problems": 2,
                          "suspect_joins": 0, "seconds": 14.0, "target_seconds": 15, "stopped": 1, "good": 1, "fix": 0})
        self.assertEqual((t["median_total"], t["rating"]), (90.0, 3.0))
        self.assertEqual(t["steps"], {"Building the project": {"median": 20.0, "longest": 30.0}})


def _video(run_dir: Path, id: str, commit: str | None) -> None:
    """A finished video's record, whose first begin names the commit it ran at, or None without git."""
    _record(run_dir / id, {"t": 0, "event": "begin", "job": "testset fetch",
                           "frameflow": {"commit": commit, "changed": False} if commit else None},
            {"t": 1, "event": "end", "ok": True})


class TestSummary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runs = Path(tmp.name)
        loaded = mock.patch.object(testset, "load", return_value=[dict(GOOD, id=id) for id in "abc"])
        loaded.start()
        self.addCleanup(loaded.stop)

    def test_a_summary_compares_with_the_last_run_and_keeps_ratings(self):
        old, new = self.runs / "2026-12-20-100000-aaaaaaa", self.runs / "2026-12-21-100000-bbbbbbb"
        for run, ids in ((old, "ab"), (new, "ac")):
            for id in ids:
                _video(run, id, run.name[-7:])
        rated = testset.summary(old)
        rated.write_text(rated.read_text(encoding="utf-8").replace("- a: _", "- a: 4").replace("- b: _", "- b: 2"),
                         encoding="utf-8")
        old_ratings = testset.ratings(rated.read_text(encoding="utf-8"))
        self.assertEqual(testset.totals({"a": testset.counts(old / "a")}, old_ratings)["rating"], 4.0)
        with mock.patch.object(testset.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="")):
            text = testset.summary(new).read_text(encoding="utf-8")
            self.assertIn("2026-12-20-100000-aaaaaaa", text)
            self.assertIn("Left out of this comparison, not in both runs: 2 (b, c).", text)
            self.assertIn("| Average rating | 4.0 | – |", text)        # the last run's, read from its summary
            self.assertIn("- a: _", text)
            path = new / "summary.md"
            path.write_text(text.replace("- a: _", "- a: 5").replace("- c: _", "- c: six"), encoding="utf-8")
            again = testset.summary(new).read_text(encoding="utf-8")
        self.assertIn("| Average rating | 4.0 | 5.0 |", again)
        self.assertIn("- a: 5", again)
        self.assertIn("- c: six", again)                                                   # Review Focus 5
        self.assertEqual(testset.ratings(again), {"a": 5})

    def test_the_transitions_and_moves_of_a_run_are_in_its_summary(self):
        old, new = self.runs / "2026-12-22-100000-old", self.runs / "2026-12-24-100000-new"
        for run, more in ((old, {}), (new, {"transitions": {"styled": 2, "simple": 3, "moves": 4, "fallbacks": 1}})):
            for id in "ab":
                _record(run / id, {"t": 0, "event": "begin", "job": "testset build"},
                        {"t": 1, "event": "checks", "seconds": 14.0, "target_seconds": 15, "picture": {"problems": []},
                         "joins": None, **more}, {"t": 2, "event": "end", "ok": True})
        testset.summary(old)            # a run from before transitions were counted
        self.assertIn("| Looks that asked for a fix | 0 | 0 |\n| Styled transitions | 0 | 4 |\n"
                      "| Simple transitions | 0 | 6 |\n| Scenes with a move | 0 | 8 |\n"
                      "| Transitions drawn simply | 0 | 2 |\n| Built against asked |",
                      testset.summary(new).read_text(encoding="utf-8"))

    def test_any_script_in_a_record_reaches_the_summary(self):                             # Review Focus 2
        _record(self.runs / "r" / "a", {"t": 0, "event": "begin", "job": "testset start"},
                {"t": 0, "event": "step", "name": "Writing “Café” — naïve"}, {"t": 3, "event": "end", "ok": True})
        self.assertIn("Writing “Café” — naïve", testset.summary(self.runs / "r").read_text(encoding="utf-8"))

    def test_without_git_the_summary_leaves_out_the_changed_files(self):                   # Review Focus 4
        for run in ("2026-12-20-100000-no-git", "2026-12-21-100000-no-git"):
            _video(self.runs / run, "a", None)
        testset.summary(self.runs / "2026-12-20-100000-no-git")
        with mock.patch.object(testset.subprocess, "run") as git:
            testset.summary(self.runs / "2026-12-21-100000-no-git")
        git.assert_not_called()


PLAN = {"title": "Notes ad", "format": "product ad", "aspect": "9:16", "target_seconds": 4, "audience": "students",
        "tone": "bright", "summary": "A type-only ad.", "mode": "show", "open_questions": ["What is the app called?"]}
TITLES = {"script": "s", "scenes": [{"visual": {"type": "title", "text": "Notes, fast"}, "duration": 2.0, "reason": "r"},
                                    {"visual": {"type": "title", "text": "Try it today"}, "duration": 2.0, "reason": "r",
                                     "transition": {"style": "cut"}}]}
NOTE_APP = dict(GOOD, id="note-app", prompt="A 4-second ad for a note-taking app, in type only", mode="show",
                format="product-ad", material=[])


@unittest.skipUnless(shutil.which("ffmpeg"), "needs FFmpeg")
class TestARun(unittest.TestCase):
    def setUp(self):
        test_produce.TestLook.setUp(self)       # self.video: a built video, made as the look step's tests make one
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runs = Path(tmp.name)

    def test_one_prompt_runs_the_apps_way(self):
        from project.openshot_template import profile_dirs
        if not profile_dirs():      # the build writes the OpenShot project too
            self.skipTest("OpenShot's profiles not found; is OpenShot installed?")
        folder = self.runs / "r" / "note-app"
        with contextlib.redirect_stdout(io.StringIO()):
            testset.run_one(folder, NOTE_APP, StandInThinker([PLAN, TITLES]), "Stand-in thinker")
        self.assertEqual([l["job"] for l in run_record.read(folder) if l["event"] == "begin"],
                         ["testset fetch", "testset start", "testset approve", "testset build", "testset render"])
        c = testset.counts(folder)
        self.assertEqual((c["requests"], c["questions"], c["stopped"], c["mode"]), (2, 1, None, "show"))
        brief = json.loads((folder / "brief.json").read_text(encoding="utf-8"))
        self.assertTrue(produce.project_path(folder, brief).with_suffix(".mp4").is_file())
        with mock.patch.object(testset, "load", return_value=[NOTE_APP]):
            self.assertIn("note-app", testset.summary(folder.parent).read_text(encoding="utf-8"))

    def test_the_look_judge_answers_as_json_and_is_checked(self):
        late = {"verdict": "fix", "findings": [{"at": 30.0, "what": "x", "fix": "y"}]}
        thinker = StandInThinker([late, {"verdict": "good", "findings": []}], can_see=True)
        self.assertEqual(testset.look(self.video, thinker)["verdict"], "good")
        self.assertTrue(thinker.asked[0][1].endswith(testset.LOOK_LAST_STEP))
        self.assertEqual(thinker.material, [[self.video / "look"]])          # the sheet's folder, for its eyes
        self.assertIn("outside the video", thinker.asked[1][1])
        self.assertEqual(json.loads((self.video / "look" / "look.json").read_text(encoding="utf-8"))["verdict"], "good")


class TestTheCommandLine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runs = Path(tmp.name)

    def test_an_unknown_prompt_is_refused_before_any_thinking(self):
        err = io.StringIO()
        with mock.patch.object(testset, "load", return_value=covering()), \
                mock.patch.object(testset, "thinker_from_env") as chosen, contextlib.redirect_stderr(err):
            self.assertEqual(testset.main(["run", "--only", "nope"]), 1)
        self.assertIn("nope", err.getvalue())
        chosen.assert_not_called()

    def test_a_prompt_that_stops_does_not_stop_the_set(self):
        calls = []

        def run_one(folder, prompt, thinker, label, secret=None):
            calls.append(prompt["id"])
            if len(calls) == 1:
                raise RuntimeError("it broke")
        out = io.StringIO()
        with mock.patch.object(testset, "load", return_value=covering()), mock.patch.object(testset, "RUNS", self.runs), \
                mock.patch.object(testset, "thinker_from_env", return_value=StandInThinker([])), \
                mock.patch.object(testset, "run_one", side_effect=run_one), \
                mock.patch.object(testset, "summary", return_value=self.runs / "summary.md"), \
                mock.patch.object(testset.run_record, "frameflow", return_value=None), contextlib.redirect_stdout(out):
            made = testset.run()
        self.assertEqual(len(calls), len(covering()))
        self.assertIn("it broke", out.getvalue())
        self.assertTrue(made.name.endswith("-no-git"))                                     # Review Focus 4


if __name__ == "__main__":
    unittest.main()
