"""Making a video from a prompt: storyboard checks and the project it builds."""
import contextlib
import dataclasses
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project import media as produce_media
from project import direction, produce, projects, run_record, storyboard_edit, vad, verify_cuts
from project.transitions import draw as transition_draw
from project.type_library import styles
from test_eyes import _Clips
from test_projects import CARE_LABEL
from project.media import _find_tool, level_db, loudness
from project.render import RenderError
from project import motion
from project.validate import ValidationError, validate

REPO_ROOT = Path(__file__).resolve().parent.parent
FOOTAGE = REPO_ROOT / "media" / "meet-recording-cfr30.mp4"

BRIEF = {"title": "Nomad reel", "format": "product reel", "aspect": "9:16", "target_seconds": 15,
         "audience": "travellers", "tone": "upbeat", "summary": "A launch reel."}


def _unrendered(*args, **kwargs):
    raise RenderError("not in a test")


def _undrawn_words(found, *args):
    """draw.words_movie without drawing: word captions are drawn in test_type_library."""
    return Path("words.mov"), [0] * len(found)


def _tone(path: Path, seconds: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"sine=frequency=330:duration={seconds}", str(path)], check=True)
    return path


class TestStoryboardChecks(unittest.TestCase):
    INPUTS = {"footage": [{"name": "talk.mp4", "source": "C:/x/talk.mp4", "duration": 20.0, "folder": "f"}],
              "assets": [{"path": "C:/x/shot.png", "kind": "image"},
                         {"path": "C:/x/broll.mp4", "kind": "clip", "duration": 5.0, "size": "1920x1080"}],
              "music": [{"path": "C:/x/song.mp3", "duration": 60.0}]}

    def board(self, *scenes, **extra):
        return {"script": "s", "scenes": list(scenes), **extra}

    def test_a_good_storyboard_passes(self):
        board = self.board(
            {"visual": {"type": "footage", "source": "talk.mp4", "start": 1, "end": 4}, "reason": "r"},
            {"visual": {"type": "asset", "path": "shot.png"}, "duration": 2, "reason": "r"},
            {"visual": {"type": "title", "text": "Hi"}, "narration": "Hello", "reason": "r"},
            music={"path": "song.mp3"})
        validate(board, "storyboard")
        self.assertEqual(produce.check_storyboard(board, self.INPUTS), [])

    def test_an_unknown_type_is_refused_naming_the_styles(self):
        board = self.board({"visual": {"type": "title", "text": "Hi"}, "duration": 2, "reason": "r"}, type="nope")
        validate(board, "storyboard")
        found = produce.check_storyboard(board, self.INPUTS)
        self.assertEqual(len(found), 1)
        self.assertIn("nope", found[0])
        self.assertIn("frameflow", found[0])

    def test_a_label_with_scenes_out_of_range_or_reversed_is_refused(self):
        scene = {"visual": {"type": "title", "text": "Hi"}, "duration": 2, "reason": "r"}
        for scenes in ([1, 3], [2, 1], [0, 1]):
            board = self.board(scene, scene, labels=[{"text": "100% cotton", "scenes": scenes}])
            if scenes[0] >= 1:
                validate(board, "storyboard")
                found = produce.check_storyboard(board, self.INPUTS)
                self.assertEqual(len(found), 1, scenes)
                self.assertIn("label 1", found[0])
            else:
                with self.assertRaises(ValidationError):
                    validate(board, "storyboard")
        ok = self.board(scene, scene, labels=[{"text": "henley", "scenes": [1, 2]}, {"text": "all of it"}])
        validate(ok, "storyboard")
        self.assertEqual(produce.check_storyboard(ok, self.INPUTS), [])

    def test_unknown_inputs_and_spans_past_the_end_are_named(self):
        board = self.board(
            {"visual": {"type": "footage", "source": "other.mp4", "start": 0, "end": 1}, "reason": "r"},
            {"visual": {"type": "footage", "source": "talk.mp4", "start": 18, "end": 25}, "reason": "r"},
            {"visual": {"type": "asset", "path": "nope.png"}, "duration": 1, "reason": "r"},
            {"visual": {"type": "asset", "path": "broll.mp4", "start": 6}, "reason": "r"},
            music={"path": "other.mp3"})
        problems = produce.check_storyboard(board, self.INPUTS)
        self.assertEqual(len(problems), 5, problems)

    def test_a_title_needs_a_duration_or_narration(self):
        board = self.board({"visual": {"type": "title", "text": "Hi"}, "reason": "r"})
        self.assertIn("duration", produce.check_storyboard(board, self.INPUTS)[0])

    def test_the_schema_rejects_an_unknown_visual(self):
        with self.assertRaises(ValidationError):
            validate(self.board({"visual": {"type": "stock", "query": "rain"}, "reason": "r"}), "storyboard")

    def test_b_roll_goes_over_footage_and_comes_from_the_assets(self):
        board = self.board(
            {"visual": {"type": "footage", "source": "talk.mp4", "start": 1, "end": 4}, "reason": "r",
             "broll": [{"path": "broll.mp4", "when": "this jacket", "start": 1.0}, {"path": "other.mp4"}]},
            {"visual": {"type": "title", "text": "Hi"}, "duration": 2, "reason": "r",
             "broll": [{"path": "shot.png"}]})
        validate(board, "storyboard")
        problems = produce.check_storyboard(board, self.INPUTS)
        self.assertEqual(len(problems), 2, problems)
        self.assertIn("'other.mp4' is not one of the creator's assets", problems[0])
        self.assertIn("scene 2 (title): B-roll goes over footage", problems[1])

    def test_a_look_is_one_of_the_creator_s_luts_or_openshot_s(self):
        scene = {"visual": {"type": "footage", "source": "talk.mp4", "start": 1, "end": 4}, "reason": "r"}
        with tempfile.TemporaryDirectory() as tmp:
            install = Path(tmp)
            (install / "colors" / "film").mkdir(parents=True)
            (install / "colors" / "film" / "warm_film.cube").write_text("LUT_3D_SIZE 2\n")
            (install / "mine.cube").write_text("LUT_3D_SIZE 2\n")
            inputs = dict(self.INPUTS, looks=[{"path": (install / "mine.cube").as_posix()},
                                              {"path": (install / "gone.cube").as_posix()}])
            with mock.patch.object(produce.openshot_build, "install_dir", lambda: install):
                found = {name: produce.check_storyboard(self.board(scene, look={"path": name}), inputs)
                         for name in ("mine.cube", "warm_film.cube", "teal.cube", "gone.cube")}
        validate(self.board(scene, look={"path": "mine.cube", "intensity": 0.7}), "storyboard")
        self.assertEqual((found["mine.cube"], found["warm_film.cube"]), ([], []))
        self.assertEqual(found["teal.cube"], ["look 'teal.cube' is not one of the creator's LUTs or OpenShot's own"])
        self.assertIn("is not there any more", found["gone.cube"][0])

    def test_an_overlay_needs_its_page(self):
        board = self.board({"visual": {"type": "title", "text": "Hi"}, "duration": 2, "reason": "r"},
                           overlay={"path": "C:/nowhere/board"})
        validate(board, "storyboard")
        self.assertEqual(produce.check_storyboard(board, self.INPUTS), ["overlay C:/nowhere/board has no index.html"])

    def test_sections_start_at_scene_one_and_rise(self):
        title = {"visual": {"type": "title", "text": "Hi"}, "duration": 2, "reason": "r"}

        def problems(sections):
            board = self.board(title, title, title, sections=sections)
            validate(board, "storyboard")
            return produce.check_storyboard(board, self.INPUTS)
        self.assertEqual(problems([{"title": "Problem", "from": 1}, {"title": "Answer", "from": 3}]), [])
        self.assertIn("sections: the first starts at scene 1", problems([{"title": "Problem", "from": 2}]))
        self.assertIn("sections: each starts after the one before",
                      problems([{"title": "A", "from": 1}, {"title": "B", "from": 1}]))
        self.assertIn("sections: B starts at scene 9, but there are 3",
                      problems([{"title": "A", "from": 1}, {"title": "B", "from": 9}]))

    def test_only_a_product_card_has_a_price(self):
        def scene(card):
            return self.board({"visual": {"type": "asset", "path": "shot.png"}, "duration": 2, "reason": "r",
                               "cards": [card]})
        validate(scene({"kind": "product", "text": "Nomad", "price": "$129", "when": "Nomad"}), "storyboard")
        validate(scene({"kind": "lower_third", "text": "Satwik", "subtitle": "Founder"}), "storyboard")
        with self.assertRaises(ValidationError):
            validate(scene({"kind": "lower_third", "text": "Satwik", "price": "$129"}), "storyboard")


class TestMoveChecks(unittest.TestCase):
    """What the storyboard's moves may be, before anything is built."""
    INPUTS = TestStoryboardChecks.INPUTS
    TALK = {"type": "footage", "source": "talk.mp4", "start": 1, "end": 6}
    CLIP = {"type": "asset", "path": "broll.mp4"}

    def problems(self, *scenes, **extra):
        board = {"script": "s", "scenes": list(scenes), **extra}
        validate(board, "storyboard")
        return produce.check_storyboard(board, self.INPUTS)

    def test_moves_that_follow_the_rules_pass(self):
        self.assertEqual(self.problems(
            {"visual": self.TALK, "reason": "r", "moves": [{"move": "punch", "at": 2.0}]},
            {"visual": self.CLIP, "duration": 3, "reason": "r",
             "moves": [{"move": "ramp", "speed": 2, "from": 1, "to": 2}, {"move": "push", "zoom": 1.2}]},
            caption_style={"place": "top_left", "size": "small"}), [])

    def test_a_move_on_a_title_is_refused(self):
        found = self.problems({"visual": {"type": "title", "text": "Hi"}, "duration": 2, "reason": "r",
                               "moves": [{"move": "push"}]})
        self.assertEqual(found, ["scene 1 (title): moves go on footage or a clip, not a title"])

    def test_a_ramp_on_footage_is_refused(self):
        found = self.problems({"visual": self.TALK, "reason": "r",
                               "moves": [{"move": "ramp", "speed": 2, "from": 2, "to": 3}]})
        self.assertEqual(found, ["scene 1 (footage): a ramp would change the voice; ramp a clip nobody talks in"])

    def test_overlapping_zooms_are_refused(self):
        found = self.problems({"visual": self.TALK, "reason": "r", "moves": [
            {"move": "punch", "at": 1.5, "until": 3}, {"move": "push", "from": 2, "to": 4}]})
        self.assertEqual(found, ["scene 1 (footage): its punch and push overlap; one zoom at a time"])

    def test_a_ramp_that_ends_before_it_starts_is_refused(self):
        found = self.problems({"visual": self.CLIP, "duration": 3, "reason": "r",
                               "moves": [{"move": "ramp", "speed": 2, "from": 2, "to": 1}]})
        self.assertEqual(found, ["scene 1 (asset): its ramp ends before it starts"])

    def test_a_zoom_or_speed_out_of_range_is_refused_by_the_schema(self):
        for move in ({"move": "punch", "at": 1, "zoom": 2.0}, {"move": "ramp", "speed": 8, "from": 0, "to": 1}):
            with self.subTest(move=move), self.assertRaises(ValidationError):
                validate({"script": "s", "scenes": [{"visual": self.CLIP, "duration": 2, "reason": "r",
                                                     "moves": [move]}]}, "storyboard")


class TestBuildingTheProject(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        # Every narration line is read as one second of tone.
        speak = mock.patch.object(produce.voiceover, "speak", lambda text, out, voice=None: _tone(out, 1.0))
        speak.start()
        self.addCleanup(speak.stop)

    def test_scenes_become_tracks_in_playing_order(self):
        image = self.folder / "shot.png"
        subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=800x600",
                        "-frames:v", "1", str(image)], check=True)
        music = _tone(self.folder / "song.wav", 30.0)
        inputs = {"footage": [], "assets": [{"path": image.as_posix(), "kind": "image"}],
                  "music": [{"path": music.as_posix(), "duration": 30.0}]}
        board = {"script": "s", "music": {"path": "song.wav"}, "scenes": [
            {"visual": {"type": "title", "text": "Hook"}, "duration": 2.0, "reason": "r"},
            {"visual": {"type": "asset", "path": "shot.png"}, "narration": "Meet it", "caption": "Meet it",
             "reason": "r"},
        ]}
        ir = produce.build_ir(self.folder, board, BRIEF, inputs)
        validate(ir, "ir")
        tracks = {t["id"]: t for t in ir["tracks"]}
        self.assertEqual([t["id"] for t in ir["tracks"]], ["V1", "Titles", "Captions", "Voice", "Music"])
        self.assertEqual((ir["project"]["width"], ir["project"]["height"]), (1080, 1920))

        still = tracks["V1"]["clips"][0]
        self.assertEqual(still["timeline_start"], 2.0)                 # after the 2s title
        self.assertAlmostEqual(still["timeline_duration"], 1.5, places=1)  # 1s voice + lead and tail
        self.assertEqual(still["volume_db"], produce.UNDER_NARRATION_DB)
        self.assertEqual(still["transform"], {"fill": True})                # a 9:16 reel is filled
        self.assertTrue(Path(still["source"]).exists())

        title = tracks["Titles"]["clips"][0]
        self.assertEqual((title["text"], title["generator_params"]), ("Hook", {"layout": "title"}))
        self.assertEqual(tracks["Captions"]["clips"][0]["timeline_start"], 2.0)
        voice = tracks["Voice"]["clips"][0]
        self.assertAlmostEqual(voice["timeline_start"], 2.0 + produce.VOICE_LEAD_SECONDS)
        # The 330 Hz tone reads -21.9 LUFS: raised 7.9 dB to the platforms' -14, its peaks still under -1 dBTP.
        self.assertAlmostEqual(voice["volume_db"], 7.9, delta=0.3)
        song = tracks["Music"]["clips"][0]
        self.assertAlmostEqual(song["timeline_duration"], 3.5, places=1)   # cut to the video's length
        self.assertEqual(song["volume_db"], -18.0)                          # under a voice

    def test_spoken_captions_follow_the_narration(self):
        def speak(text, out, voice=None):
            out.with_suffix(".json").parent.mkdir(parents=True, exist_ok=True)
            out.with_suffix(".json").write_text(json.dumps(
                [{"start": 0.1, "end": 0.5, "text": text.split()[0]}, {"start": 0.5, "end": 1.0, "text": text.split()[1]}]))
            return _tone(out, 1.0)

        board = {"script": "s", "spoken_captions": True, "scenes": [
            {"visual": {"type": "title", "text": "Hook"}, "narration": "Meet Nomad", "reason": "r"},
            {"visual": {"type": "title", "text": "Price"}, "narration": "Only today", "caption": "Sale",
             "reason": "r"}]}
        with mock.patch.object(produce.voiceover, "speak", speak), \
                mock.patch.object(produce.captions.draw, "words_movie", side_effect=_undrawn_words):
            ir = produce.build_ir(self.folder, board, BRIEF, {"footage": [], "assets": [], "music": []})
        validate(ir, "ir")
        self.assertEqual([t["id"] for t in ir["tracks"]], ["V1", "Titles", "Captions", "Voice"])
        spoken, fixed = ir["tracks"][2]["clips"]
        self.assertEqual(spoken["text"], "Meet Nomad")                  # the second scene shows its own caption
        self.assertAlmostEqual(spoken["timeline_start"], produce.VOICE_LEAD_SECONDS + 0.1, places=1)
        self.assertEqual((fixed["text"], "source" in fixed), ("Sale", False))

    def _said(self, text, out, voice=None):
        """A narration line whose words come 0.25 s apart, from 0.1 s."""
        out.parent.mkdir(parents=True, exist_ok=True)
        out.with_suffix(".json").write_text(json.dumps(
            [{"start": 0.1 + 0.25 * i, "end": 0.35 + 0.25 * i, "text": w} for i, w in enumerate(text.split())]))
        return _tone(out, 1.0)

    def _walk(self, seconds: float = 3.0, speech: float = 0.0) -> dict:
        """A clip of the creator's, studied: `speech` seconds of talking heard in it."""
        clip = self.folder / "walk.mp4"
        subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        f"testsrc2=size=1920x1080:rate=30:duration={seconds}", "-pix_fmt", "yuv420p", str(clip)],
                       check=True)
        (self.folder / "eyes" / "walk").mkdir(parents=True)
        (self.folder / "eyes" / "walk" / "study.json").write_text(json.dumps({"speech_seconds": speech}))
        return {"footage": [], "music": [], "assets": [{"path": clip.as_posix(), "kind": "clip", "duration": seconds,
                                                        "size": "1920x1080", "eyes": "eyes/walk"}]}

    def _move_problems(self, inputs: dict, scene: dict, brief: dict = BRIEF, **extra) -> list[str]:
        board = {"script": "s", "scenes": [{"reason": "r", **scene}], **extra}
        validate(board, "storyboard")
        return produce.check_buildable(self.folder, board, brief, inputs)

    def test_a_ramp_on_a_clip_with_talking_is_refused(self):
        found = self._move_problems(self._walk(3.0, speech=5.0), {
            "visual": {"type": "asset", "path": "walk.mp4"}, "duration": 2.0,
            "moves": [{"move": "ramp", "speed": 2, "from": 0.5, "to": 1.0}]})
        self.assertEqual(found, ["scene 1: a ramp would change the voice; walk.mp4 has 5.0s of talking"])

    def test_a_ramp_short_of_clip_says_how_much_is_missing(self):
        found = self._move_problems(self._walk(3.0), {
            "visual": {"type": "asset", "path": "walk.mp4"}, "duration": 4.0,
            "moves": [{"move": "ramp", "speed": 2, "from": 0.0, "to": 3.0}]})
        self.assertEqual(len(found), 1, found)
        self.assertRegex(found[0], r"^scene 1: the ramp needs \d+\.\ds of the clip from 0\.0s, and it has 3\.0s$")

    def test_a_clip_scene_is_as_long_as_its_narration_needs(self):
        # The test set's station-tour stopped here: a clip scene kept its asked length, and its narration ran into
        # the next scene's.
        board = {"script": "s", "scenes": [
            {"visual": {"type": "asset", "path": "walk.mp4"}, "duration": 0.5, "narration": "Look up", "reason": "r"},
            {"visual": {"type": "asset", "path": "walk.mp4", "start": 2.0}, "duration": 0.5,
             "narration": "Look down", "reason": "r"}]}
        ir = produce.build_ir(self.folder, board, BRIEF, self._walk(5.0))
        first = {t["id"]: t for t in ir["tracks"]}["V1"]["clips"][0]
        self.assertAlmostEqual(first["timeline_duration"], 1.5, places=1)   # 1s voice + lead and tail
        validate(ir, "ir")      # so no voice line runs into the next

    def test_a_clip_too_short_for_its_narration_is_refused(self):
        found = self._move_problems(self._walk(1.2), {
            "visual": {"type": "asset", "path": "walk.mp4"}, "duration": 1.0, "narration": "Look up"})
        self.assertEqual(found, ["scene 1: the clip has 1.2s from 0.0s, but the scene needs 1.5s"])

    def test_a_punch_at_words_not_said_is_refused(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        (self.folder / "f").mkdir()
        (self.folder / "f" / "timing.json").write_text(json.dumps({"words": [
            {"start": 2.0, "end": 2.3, "text": " the"}, {"start": 2.3, "end": 2.6, "text": " turn"}]}))
        inputs = {"footage": [{"name": FOOTAGE.name, "source": FOOTAGE.as_posix(), "duration": 25.7,
                               "folder": "f"}], "assets": [], "music": []}
        found = self._move_problems(inputs, {
            "visual": {"type": "footage", "source": FOOTAGE.name, "start": 1.0, "end": 4.0},
            "moves": [{"move": "punch", "at": "the spin"}]}, dict(BRIEF, aspect="16:9"))
        self.assertEqual(found, ["scene 1: its punch is at 'the spin', which is not said in it"])

    def test_bottom_right_is_refused_in_a_reel(self):
        found = self._move_problems({"footage": [], "assets": [], "music": []}, {
            "visual": {"type": "title", "text": "Hi"}, "duration": 2.0, "caption": "TAG"},
            caption_style={"place": "bottom_right"})
        self.assertEqual(found, ["caption_style: bottom_right is where the platform's buttons sit in a "
                                 "9:16 video; put the captions in another place"])

    def test_a_label_in_the_bottom_right_of_a_reel_is_refused(self):
        found = self._move_problems({"footage": [], "assets": [], "music": []}, {
            "visual": {"type": "title", "text": "Hi"}, "duration": 2.0},
            labels=[{"text": "TAG", "place": "bottom_right"}])
        self.assertEqual(found, ["label 1: bottom_right is where the platform's buttons sit in a "
                                 "9:16 video; put it in another place"])

    def test_labels_become_type_clips_across_their_scenes(self):
        board = {"script": "s", "type": "frameflow",
                 "labels": [{"text": "100% cotton", "place": "top_left", "size": "small", "scenes": [2, 3]},
                            {"text": "henley"}],
                 "scenes": [{"visual": {"type": "title", "text": "A"}, "duration": 2.0, "reason": "r"},
                            {"visual": {"type": "title", "text": "B"}, "duration": 3.0, "reason": "r"},
                            {"visual": {"type": "title", "text": "C"}, "duration": 1.0, "reason": "r"}]}
        ir = produce.build_ir(self.folder, board, BRIEF, {"footage": [], "assets": [], "music": []})
        validate(ir, "ir")
        self.assertEqual([t["id"] for t in ir["tracks"]], ["V1", "Titles", "Label 1", "Label 2"])
        first, second = (next(t for t in ir["tracks"] if t["id"] == f"Label {n}")["clips"][0] for n in (1, 2))
        self.assertEqual((first["timeline_start"], first["timeline_duration"]), (2.0, 4.0))
        self.assertEqual((first["generator"], first["style"], first["text"]), ("type", "frameflow", "100% cotton"))
        self.assertEqual(first["generator_params"], {"layout": "lower", "place": "top_left", "size": "small"})
        self.assertEqual((second["timeline_start"], second["timeline_duration"]), (0.0, 6.0))
        self.assertEqual(second["generator_params"], {"layout": "lower"})

    def _turning(self, pauses=()) -> dict:
        (self.folder / "f").mkdir()
        (self.folder / "f" / "timing.json").write_text(json.dumps({"words": [
            {"start": 2.0, "end": 2.3, "text": " the"}, {"start": 2.3, "end": 2.6, "text": " turn"}],
            "pauses": list(pauses)}))
        return {"footage": [{"name": FOOTAGE.name, "source": FOOTAGE.as_posix(), "duration": 25.7,
                             "folder": "f"}], "assets": [], "music": []}

    def test_a_punch_at_words_lands_on_them(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        board = {"script": "s", "scenes": [
            {"visual": {"type": "footage", "source": FOOTAGE.name, "start": 1.0, "end": 4.0}, "reason": "r",
             "moves": [{"move": "punch", "at": "the turn", "until": 3.5}]}]}
        ir = produce.build_ir(self.folder, board, dict(BRIEF, aspect="16:9"), self._turning())
        validate(ir, "ir")
        self.assertEqual(ir["tracks"][0]["clips"][0]["transform"]["scale"], [
            {"at": 2.0, "value": 1.0}, {"at": round(2.0 + 1 / 30, 6), "value": 1.15, "curve": "hold"},
            {"at": 3.5, "value": 1.15}, {"at": round(3.5 + 1 / 30, 6), "value": 1.0, "curve": "hold"}])

    def test_a_punch_holds_across_the_pauses_cut_inside_its_scene(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        board = {"script": "s", "scenes": [
            {"visual": {"type": "footage", "source": FOOTAGE.name, "start": 1.0, "end": 6.0}, "reason": "r",
             "moves": [{"move": "punch", "at": 2.0, "zoom": 1.2}]}]}
        ir = produce.build_ir(self.folder, board, dict(BRIEF, aspect="16:9"),
                              self._turning([{"start": 3.0, "end": 5.0}]))
        clips = ir["tracks"][0]["clips"]
        self.assertGreater(len(clips), 1)
        self.assertTrue(all(c["transform"]["scale"] == clips[0]["transform"]["scale"] for c in clips))
        self.assertEqual(clips[0]["transform"]["scale"][1]["value"], 1.2)

    def test_a_ramped_clip_keeps_the_scene_s_timeline_length(self):
        inputs = {"footage": [], "music": [],
                  "assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 10.0, "size": "1920x1080"}]}
        ramp = {"move": "ramp", "speed": 2, "from": 1.0, "to": 2.0}
        board = {"script": "s", "scenes": [{"visual": {"type": "asset", "path": "walk.mp4"}, "duration": 4.0,
                                            "reason": "r", "moves": [ramp]}]}
        ir = produce.build_ir(self.folder, board, dict(BRIEF, aspect="16:9"), inputs)
        validate(ir, "ir")
        clip = ir["tracks"][0]["clips"][0]
        self.assertEqual(clip["speed"], motion.speed_keys(ramp))
        self.assertAlmostEqual(clip["timeline_duration"], 4.0, places=4)
        self.assertAlmostEqual(clip["source_out"], motion.source_after(motion.speed_keys(ramp), 0.0, 4.0), places=5)
        self.assertEqual(clip["volume_db"], produce.UNDER_NARRATION_DB)

    def test_an_image_with_a_push_is_made_still_and_pushed_by_keyframes(self):
        board = {"script": "s", "scenes": [{"visual": {"type": "asset", "path": "shot.png"}, "duration": 2.0,
                                            "reason": "r", "moves": [{"move": "push"}]}]}
        inputs = self._image()
        with mock.patch.object(produce, "still_to_clip") as still:
            ir = produce.build_ir(self.folder, board, BRIEF, inputs)
        self.assertEqual(still.call_args.kwargs, {"zoom": False})
        self.assertEqual(ir["tracks"][0]["clips"][0]["transform"],
                         {"fill": True, "scale": [{"at": 0.0, "value": 1.0}, {"at": 2.0, "value": 1.1}]})
        with mock.patch.object(produce, "still_to_clip") as still:
            board["scenes"][0].pop("moves")
            produce.build_ir(self.folder, board, BRIEF, inputs)
        self.assertEqual(still.call_args.kwargs, {})         # its baked push, as before

    def test_caption_style_reaches_the_scene_captions_only(self):
        board = {"script": "s", "spoken_captions": True, "caption_style": {"place": "top_left", "size": "small"},
                 "scenes": [{"visual": {"type": "title", "text": "Hook"}, "narration": "Meet Nomad",
                             "caption": "GREY HENLEY", "reason": "r"},
                            {"visual": {"type": "title", "text": "Next"}, "narration": "Only today", "reason": "r"}]}
        with mock.patch.object(produce.voiceover, "speak", self._said), \
                mock.patch.object(produce.captions.draw, "words_movie", side_effect=_undrawn_words):
            ir = produce.build_ir(self.folder, board, BRIEF, {"footage": [], "assets": [], "music": []})
        captions = next(t for t in ir["tracks"] if t["id"] == "Captions")["clips"]
        fixed = [c for c in captions if c.get("text") == "GREY HENLEY"]
        self.assertEqual([c["generator_params"] for c in fixed], [{"place": "top_left", "size": "small"}])
        self.assertTrue(all("generator_params" not in c for c in captions if c.get("text") != "GREY HENLEY"))

    def _image(self):
        image = self.folder / "shot.png"
        subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=800x600",
                        "-frames:v", "1", str(image)], check=True)
        return {"footage": [], "assets": [{"path": image.as_posix(), "kind": "image"}], "music": []}

    def test_a_product_card_comes_up_when_the_product_is_named(self):
        board = {"script": "s", "scenes": [
            {"visual": {"type": "title", "text": "Hook"}, "duration": 2.0, "reason": "r"},
            {"visual": {"type": "asset", "path": "shot.png"}, "narration": "Meet the Nomad, only $129.",
             "duration": 4.0, "reason": "r",
             "cards": [{"kind": "product", "text": "Nomad jacket", "subtitle": "Packs into its own pocket",
                        "price": "$129", "when": "the nomad"}]}]}
        with mock.patch.object(produce.voiceover, "speak", self._said):
            ir = produce.build_ir(self.folder, board, BRIEF, self._image())
        validate(ir, "ir")
        [card] = next(t for t in ir["tracks"] if t["id"] == "Graphics")["clips"]
        # "the" is the second word, said 0.35 s into the line, which starts after the 2 s title and the lead.
        self.assertAlmostEqual(card["timeline_start"], 2.0 + produce.VOICE_LEAD_SECONDS + 0.35, delta=1 / 30)
        self.assertEqual(card["timeline_duration"], produce.CARD_SECONDS)
        self.assertEqual((card["text"], card["generator_params"]), (
            "Nomad jacket", {"layout": "product", "subtitle": "Packs into its own pocket", "price": "$129"}))

    def test_build_ir_gives_type_clips_in_the_storyboards_style(self):
        board = {"script": "s", "type": "mono", "spoken_captions": True, "scenes": [
            {"visual": {"type": "title", "text": "Hook"}, "duration": 2.0, "reason": "r"},
            {"visual": {"type": "asset", "path": "shot.png"}, "narration": "Meet the Nomad", "caption": "Sale",
             "cards": [{"kind": "product", "text": "Nomad", "price": "$129"}], "reason": "r"},
            {"visual": {"type": "asset", "path": "shot.png"}, "narration": "Only today", "reason": "r"}]}
        with mock.patch.object(produce.voiceover, "speak", self._said), \
                mock.patch.object(produce.captions, "add", return_value=0) as spoken:
            ir = produce.build_ir(self.folder, board, BRIEF, self._image())
        validate(ir, "ir")
        tracks = {t["id"]: t["clips"] for t in ir["tracks"]}
        self.assertEqual([(c["text"], c["generator"], c["style"]) for c in tracks["Titles"] + tracks["Graphics"] + tracks["Captions"]],
                         [("Hook", "type", "mono"), ("Nomad", "type", "mono"), ("Sale", "type", "mono")])
        self.assertEqual(tracks["Graphics"][0]["generator_params"], {"layout": "product", "price": "$129"})
        self.assertEqual(spoken.call_args.kwargs["style"], "mono")

    def test_over_footage_a_card_comes_up_when_the_recording_says_it(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        (self.folder / "f").mkdir()
        (self.folder / "f" / "timing.json").write_text(json.dumps({"words": [
            {"start": 0.2, "end": 0.5, "text": " Hello"}, {"start": 0.5, "end": 0.8, "text": " there"},
            {"start": 2.0, "end": 2.3, "text": " Hello"}, {"start": 2.3, "end": 2.6, "text": " there."}]}))
        inputs = {"footage": [{"name": FOOTAGE.name, "source": FOOTAGE.as_posix(), "duration": 25.7,
                               "folder": "f"}], "assets": [], "music": []}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "footage", "source": FOOTAGE.name, "start": 1.0, "end": 4.0}, "reason": "r",
             "cards": [{"kind": "lower_third", "text": "Satwik Sharma", "when": "Hello, there!"}]}]}
        ir = produce.build_ir(self.folder, board, dict(BRIEF, aspect="16:9"), inputs)
        self.assertEqual(ir["tracks"][1]["clips"][0]["timeline_start"], 1.0)   # said at 2.0 s, inside the span

    def test_b_roll_cuts_away_when_the_recording_says_its_words(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        (self.folder / "f").mkdir()
        (self.folder / "f" / "timing.json").write_text(json.dumps({"words": [
            {"start": 2.0, "end": 2.3, "text": " this"}, {"start": 2.3, "end": 2.6, "text": " jacket"}]}))
        inputs = dict(self._image(), footage=[{"name": FOOTAGE.name, "source": FOOTAGE.as_posix(),
                                               "duration": 25.7, "folder": "f"}])
        board = {"script": "s", "scenes": [
            {"visual": {"type": "footage", "source": FOOTAGE.name, "start": 1.0, "end": 4.0}, "reason": "r",
             "broll": [{"path": "shot.png", "when": "jacket", "duration": 5.0}]}]}
        with mock.patch.object(produce.broll, "still_to_clip", lambda image, out, *a: _tone(out, 1.0)):
            ir = produce.build_ir(self.folder, board, dict(BRIEF, aspect="16:9"), inputs)
        validate(ir, "ir")
        self.assertEqual([t["id"] for t in ir["tracks"]], ["V1", "B-roll"])
        cutaway = ir["tracks"][1]["clips"][0]
        # "jacket" is said 1.3 s into the span; the cutaway stops with the scene, 1.7 s later.
        self.assertEqual((cutaway["timeline_start"], cutaway["timeline_duration"]), (1.3, 1.7))
        self.assertEqual(ir["tracks"][0]["clips"][0]["source_out"], 4.0)    # the recording plays on beneath

    def test_a_look_grades_the_picture_and_not_the_graphics(self):
        lut = self.folder / "warm.cube"
        lut.write_text("LUT_3D_SIZE 2\n")
        inputs = dict(self._image(), looks=[{"path": lut.as_posix()}])
        board = {"script": "s", "look": {"path": "warm.cube", "intensity": 0.7}, "scenes": [
            {"visual": {"type": "title", "text": "Hook"}, "duration": 2.0, "reason": "r"},
            {"visual": {"type": "asset", "path": "shot.png"}, "duration": 2.0, "reason": "r"}]}
        ir = produce.build_ir(self.folder, board, BRIEF, inputs)
        validate(ir, "ir")
        picture, title = ir["tracks"][0]["clips"][0], ir["tracks"][1]["clips"][0]
        self.assertEqual(picture["effects"], [{"type": "lut", "params": {"path": lut.as_posix(), "intensity": 0.7}}])
        self.assertNotIn("effects", title)
        board.pop("look")           # without a look, nothing is graded
        plain = produce.build_ir(self.folder, board, BRIEF, inputs)
        self.assertFalse(any("effects" in c for t in plain["tracks"] for c in t["clips"]))

    def test_a_card_stops_at_the_end_of_its_scene(self):
        board = {"script": "s", "scenes": [
            {"visual": {"type": "asset", "path": "shot.png"}, "duration": 2.0, "reason": "r",
             "cards": [{"kind": "lower_third", "text": "Satwik Sharma", "duration": 5.0}]}]}
        ir = produce.build_ir(self.folder, board, BRIEF, self._image())
        card = ir["tracks"][1]["clips"][0]
        self.assertEqual((card["timeline_start"], card["timeline_duration"]), (0.0, 2.0))   # from the scene's start
        self.assertEqual(card["generator_params"], {"layout": "lower_third"})

    def test_cards_without_their_moment_or_on_top_of_another_graphic_are_reported(self):
        board = {"script": "s", "scenes": [
            {"visual": {"type": "asset", "path": "shot.png"}, "narration": "Meet the Nomad", "reason": "r",
             "cards": [{"kind": "product", "text": "Nomad", "when": "passport"}]},
            {"visual": {"type": "title", "text": "Hook"}, "duration": 2.0, "reason": "r",
             "cards": [{"kind": "lower_third", "text": "Satwik Sharma"}]}]}
        with mock.patch.object(produce.voiceover, "speak", self._said), \
                self.assertRaises(produce.ProduceError) as cm:
            produce.build_ir(self.folder, board, BRIEF, self._image())
        self.assertIn("'passport' is not said in scene 1", str(cm.exception))
        self.assertIn("scene 2: the 'Satwik Sharma' card would be on screen with another graphic",
                      str(cm.exception))

    def test_narration_longer_than_its_footage_is_reported(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        inputs = {"footage": [{"name": FOOTAGE.name, "source": FOOTAGE.as_posix(), "duration": 25.7,
                               "folder": "f"}], "assets": [], "music": []}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "footage", "source": FOOTAGE.name, "start": 2.0, "end": 2.5},
             "narration": "This is far too long to say in half a second", "reason": "r"}]}
        with self.assertRaises(produce.ProduceError) as cm:
            produce.build_ir(self.folder, board, dict(BRIEF, aspect="16:9"), inputs)
        self.assertIn("lengthen the span", str(cm.exception))

    def test_footage_in_a_reel_keeps_the_face_in_frame(self):
        """A 1920x1080 recording in a 9:16 reel, the speaker standing right of centre at x=1500."""
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        (self.folder / "f").mkdir()
        (self.folder / "f" / "timing.json").write_text(json.dumps({"words": [], "pauses": []}))
        inputs = {"footage": [{"name": FOOTAGE.name, "source": FOOTAGE.as_posix(), "duration": 25.7,
                               "folder": "f"}], "assets": [], "music": []}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "footage", "source": FOOTAGE.name, "start": 1.0, "end": 4.0}, "reason": "r"}]}
        with mock.patch.object(produce.reframe, "face_centres", lambda video: [(t / 4, 1500.0) for t in range(40)]), \
                mock.patch.object(produce.reframe, "picture_area", lambda video: (0, 1920)):
            ir = produce.build_ir(self.folder, board, BRIEF, inputs)
        # The window (607.5 source px wide) centres on 1500: the picture moves left by 540 px of 1080.
        self.assertEqual(ir["tracks"][0]["clips"][0]["transform"], {"fill": True, "position": {"x": -0.888889}})
        self.assertTrue((self.folder / "f" / "framing-1080x1920.json").exists())

    def _spans(self, pauses, *spans):
        """The main track's (in, out) for footage scenes of the given spans, the recording's pauses as given.
        The IR built is kept as self.ir."""
        (self.folder / "f").mkdir()
        (self.folder / "f" / "timing.json").write_text(json.dumps({"words": [], "pauses": pauses}))
        inputs = {"footage": [{"name": FOOTAGE.name, "source": FOOTAGE.as_posix(), "duration": 25.7,
                               "folder": "f"}], "assets": [], "music": []}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "footage", "source": FOOTAGE.name, "start": a, "end": b}, "reason": "r"}
            for a, b in spans]}
        self.ir = ir = produce.build_ir(self.folder, board, dict(BRIEF, aspect="16:9"), inputs)
        return [(round(c["source_in"], 6), round(c["source_out"], 6)) for c in ir["tracks"][0]["clips"]]

    def test_a_heard_cut_leaves_the_last_word_room_in_its_pause(self):
        # On the test recording a span ending 0.12 s into a pause clipped "work": the cut goes where first-cut
        # puts one, a quarter of a second into the pause, here the one running 1.55-2.4 s.
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        self.assertEqual(self._spans([{"start": 1.55, "end": 2.4}], (1.0, 1.6), (6.0, 7.0)),
                         [(1.0, 1.8), (6.0, 7.0)])

    def test_a_cut_the_next_scene_carries_on_from_stays(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        # Split at 1.6 s in a pause under LONG_PAUSE_SECONDS, the recording plays straight on: there is no cut to move.
        self.assertEqual(self._spans([{"start": 1.55, "end": 2.2}], (1.0, 1.6), (1.6, 3.0)),
                         [(1.0, 1.6), (1.6, 3.0)])

    def test_a_cut_never_plays_its_pause_backwards(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        # In a 0.2 s pause the next scene starts at 1.7 s, before where the cut would go: it plays straight on.
        self.assertEqual(self._spans([{"start": 1.55, "end": 1.75}], (1.0, 1.6), (1.7, 3.0)),
                         [(1.0, 1.7), (1.7, 3.0)])

    def test_a_long_pause_inside_a_heard_scene_is_cut(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        pieces = self._spans([{"start": 3.0, "end": 5.0}], (1.0, 7.0))
        self.assertEqual(len(pieces), 2, pieces)
        (in1, out1), (in2, out2) = pieces
        # Cut down to a quarter second of breath either side, as first-cut leaves.
        self.assertEqual(in1, 1.0)
        self.assertAlmostEqual(out1, 3.25, delta=1 / 30)
        self.assertAlmostEqual(in2, 4.75, delta=1 / 30)
        self.assertEqual(out2, 7.0)
        first, second = self.ir["tracks"][0]["clips"]
        self.assertAlmostEqual(second["timeline_start"], first["timeline_start"] + first["timeline_duration"],
                               places=6)

    def test_two_heard_scenes_meeting_in_a_long_pause_leave_half_a_second_of_it(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        # The scenes meet at 5.0 s in a 2 s pause: each keeps a quarter second of it, as a cut inside one would.
        (in1, out1), (in2, out2) = self._spans([{"start": 4.0, "end": 6.0}], (1.0, 5.0), (5.0, 9.0))
        self.assertEqual((in1, out2), (1.0, 9.0))
        self.assertAlmostEqual(out1, 4.25, delta=1 / 30)
        self.assertAlmostEqual(in2, 5.75, delta=1 / 30)

    def test_a_trimmed_scene_keeps_one_span_and_its_words_on_the_new_timeline(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        (self.folder / "f").mkdir()
        (self.folder / "f" / "timing.json").write_text(json.dumps({"words": [
            {"start": 1.2, "end": 1.6, "text": " one"}, {"start": 5.2, "end": 5.6, "text": " two"}],
            "pauses": [{"start": 3.0, "end": 5.0}]}))
        inputs = {"footage": [{"name": FOOTAGE.name, "source": FOOTAGE.as_posix(), "duration": 25.7,
                               "folder": "f"}], "assets": [], "music": []}
        board = {"script": "s", "spoken_captions": True, "scenes": [
            {"visual": {"type": "footage", "source": FOOTAGE.name, "start": 1.0, "end": 7.0}, "reason": "r",
             "cards": [{"kind": "lower_third", "text": "Two", "when": "two"}]}]}
        spans = []
        with mock.patch.object(produce.captions, "add", return_value=0) as add, \
                contextlib.redirect_stdout(io.StringIO()):
            ir = produce.build_ir(self.folder, board, dict(BRIEF, aspect="16:9"), inputs, spans)
        clips = ir["tracks"][0]["clips"]
        self.assertEqual(len(clips), 2, clips)
        first, second = clips
        cut = second["source_in"] - first["source_out"]
        self.assertEqual(len(spans), 1)
        self.assertAlmostEqual(spans[0]["end"] - spans[0]["start"],     # each clip's length is rounded on its own
                               first["timeline_duration"] + second["timeline_duration"], places=5)
        card = next(t for t in ir["tracks"] if t["id"] == "Graphics")["clips"][0]
        self.assertAlmostEqual(card["timeline_start"], 5.2 - cut - 1.0, delta=1 / 30)     # "two", heard sooner
        runs = add.call_args.args[1]
        self.assertEqual([[w["text"] for w in r["words"]] for r in runs], [[" one"], [" two"]])    # a run per piece
        self.assertEqual([r["start"] for r in runs], [c["timeline_start"] for c in clips])

    def _overlay(self, **extra):
        page = self.folder / "board"
        page.mkdir()
        (page / "index.html").write_text('<div data-composition-id="main" data-duration="1"></div>', encoding="utf-8")
        return {"path": page.as_posix(), **extra}

    def test_an_overlay_covers_the_video_told_where_its_scenes_and_moments_fall(self):
        board = {"script": "s", "spoken_captions": True,
                 "overlay": self._overlay(split=0.6, moments={"named": "the nomad"}), "scenes": [
                     {"visual": {"type": "title", "text": "Hook"}, "duration": 2.0, "reason": "r"},
                     {"visual": {"type": "asset", "path": "shot.png"}, "narration": "Meet the Nomad", "reason": "r"}]}
        with mock.patch.object(produce.voiceover, "speak", self._said), \
                mock.patch.object(produce.captions.draw, "words_movie", side_effect=_undrawn_words) as drawn:
            ir = produce.build_ir(self.folder, board, BRIEF, self._image())
        validate(ir, "ir")
        self.assertEqual([t["id"] for t in ir["tracks"]][:3], ["V1", "Overlay", "Graphics"])   # over the picture only
        clip = ir["tracks"][1]["clips"][0]
        total = clip["timeline_duration"]
        self.assertEqual(clip["timeline_start"], 0.0)
        self.assertAlmostEqual(total, 3.5, places=1)        # the 2 s title, then 1 s of voice with its lead and tail
        page = Path(clip["generator_params"]["composition"])
        self.assertIn(f'data-duration="{total}"', (page / "index.html").read_text(encoding="utf-8"))
        told = json.loads((page / "frameflow.js").read_text(encoding="utf-8")
                          .removeprefix("window.FRAMEFLOW = ").rstrip().removesuffix(";"))
        self.assertEqual(told["scenes"], [{"start": 0.0, "end": 2.0}, {"start": 2.0, "end": total}])
        # "the" is the second word, said 0.35 s into the line, which starts after the 2 s title and the lead.
        self.assertAlmostEqual(told["moments"]["named"], 2.0 + produce.VOICE_LEAD_SECONDS + 0.35)
        self.assertEqual(told["split"], 0.6)
        self.assertEqual(drawn.call_args.args[6], 0.6)     # the spoken captions sit on the split

    def test_an_overlay_moment_that_is_not_said_is_reported(self):
        board = {"script": "s", "overlay": self._overlay(moments={"trip": "passport"}), "scenes": [
            {"visual": {"type": "asset", "path": "shot.png"}, "narration": "Meet the Nomad", "reason": "r"}]}
        with mock.patch.object(produce.voiceover, "speak", self._said), \
                self.assertRaises(produce.ProduceError) as cm:
            produce.build_ir(self.folder, board, BRIEF, self._image())
        self.assertIn("'passport' is not said in the video, so the overlay's moment 'trip' has no time",
                      str(cm.exception))

    def test_an_overlay_moves_the_recordings_picture_up_clear_of_its_panel(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        (self.folder / "f").mkdir()
        (self.folder / "f" / "timing.json").write_text(json.dumps({"words": [], "pauses": []}))
        inputs = {"footage": [{"name": FOOTAGE.name, "source": FOOTAGE.as_posix(), "duration": 25.7,
                               "folder": "f"}], "assets": [], "music": []}
        board = {"script": "s", "overlay": self._overlay(footage_y=-0.05), "scenes": [
            {"visual": {"type": "footage", "source": FOOTAGE.name, "start": 1.0, "end": 4.0}, "reason": "r"}]}
        with mock.patch.object(produce.reframe, "face_centres", lambda video: [(t / 4, 1500.0) for t in range(40)]), \
                mock.patch.object(produce.reframe, "picture_area", lambda video: (0, 1920)):
            ir = produce.build_ir(self.folder, board, BRIEF, inputs)
        self.assertEqual(ir["tracks"][0]["clips"][0]["transform"],
                         {"fill": True, "position": {"x": -0.888889, "y": -0.05}})

    def test_footage_keeps_its_own_sound_without_narration(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        (self.folder / "f").mkdir()
        (self.folder / "f" / "timing.json").write_text(json.dumps({"words": [], "pauses": []}))
        inputs = {"footage": [{"name": FOOTAGE.name, "source": FOOTAGE.as_posix(), "duration": 25.7,
                               "folder": "f"}], "assets": [], "music": []}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "footage", "source": FOOTAGE.name, "start": 1.0, "end": 4.0}, "reason": "r"}]}
        ir = produce.build_ir(self.folder, board, dict(BRIEF, aspect="16:9"), inputs)
        clip = ir["tracks"][0]["clips"][0]
        self.assertEqual((clip["source_in"], clip["source_out"]), (1.0, 4.0))
        self.assertEqual(clip["volume_db"], level_db(*loudness(FOOTAGE)))   # levelled for the platform, not muted
        self.assertNotIn("transform", clip)                              # 16:9 footage fits as it is
        self.assertEqual(ir["project"]["fps"], 30)                       # the footage's own rate

    def test_a_build_listens_to_the_joins_of_footage_that_is_heard(self):
        """Each join is heard for the words of its own clips' recordings. Footage under narration, turned right
        down, says none, and nor does a clip of the creator's: a join between those two is not listened to."""
        said = {"talk": [(1.1, 1.4, " Hello"), (2.5, 2.9, " work."), (5.1, 5.4, " hidden"), (8.1, 8.4, " back")],
                "demo": [(1.1, 1.4, " Next"), (2.5, 2.9, " done.")]}
        footage = []
        for name, words in said.items():
            (self.folder / name).mkdir()
            (self.folder / name / "timing.json").write_text(json.dumps(
                {"words": [{"start": a, "end": b, "text": t} for a, b, t in words], "pauses": []}))
            source = _tone(self.folder / f"{name}.wav", 12.0)
            footage.append({"name": source.name, "source": source.as_posix(), "duration": 12.0, "folder": name})
        inputs = {"footage": footage, "music": [],
                  "assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 5.0, "size": "1920x1080"}]}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "footage", "source": "talk.wav", "start": 1.0, "end": 3.0}, "reason": "r"},
            {"visual": {"type": "footage", "source": "demo.wav", "start": 1.0, "end": 3.0}, "reason": "r"},
            {"visual": {"type": "asset", "path": "walk.mp4"}, "duration": 1.0, "reason": "r"},
            {"visual": {"type": "footage", "source": "talk.wav", "start": 5.0, "end": 7.0}, "narration": "Meet it",
             "reason": "r"},
            {"visual": {"type": "footage", "source": "talk.wav", "start": 8.0, "end": 10.0}, "reason": "r"}]}
        # The join at 4 s lost "done".
        out = self._built(inputs, board, {2.0: "the work next one", 4.0: "it is all", 7.0: "back again"})
        self.assertIn("==> Listening to every cut\n"
                      "    2 of 3 joins sound clean\n"
                      "    ! join 2 at 0:04.00: expected ...' done.' | ''... but heard 'it is all'\n", out)
        report = json.loads((self.folder / produce.REPORT_FILE).read_text())
        self.assertEqual(report["joins"], {"checked": 3, "suspect": [
            {"at": 4.0, "before": " done.", "after": "", "heard": "it is all"}]})
        self.assertEqual(len(report["scenes"]), 5)
        self.assertEqual(report["scenes"][1], {"start": 2.0, "end": 4.0})
        self.assertEqual((report["seconds"], report["target_seconds"]), (9.0, 15))
        self.assertEqual(report["picture"], {"skipped": "Frameflow could not draw the frames: not in a test"})
        self.assertEqual(report["of"], produce.source_digest(self.folder))

    def test_a_build_that_fails_while_writing_the_project_leaves_no_older_report(self):
        inputs = {"footage": [], "music": [],
                  "assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 5.0, "size": "1920x1080"}]}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "asset", "path": "walk.mp4"}, "narration": "Meet it", "reason": "r"}]}
        self._built(inputs, board)
        self.assertTrue((self.folder / produce.REPORT_FILE).exists())

        def fails(ir, out):
            raise RuntimeError("the editor could not write the project")
        editor = dataclasses.replace(produce.EDITORS[produce.DEFAULT], compile_file=fails)
        with mock.patch.dict(produce.EDITORS, {produce.DEFAULT: editor}), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
            produce.build(self.folder)
        self.assertFalse((self.folder / produce.REPORT_FILE).exists())     # it described the project now half replaced

    def test_a_build_with_no_recording_heard_does_not_listen(self):
        inputs = {"footage": [], "music": [],
                  "assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 5.0, "size": "1920x1080"}]}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "asset", "path": "walk.mp4"}, "narration": "Meet it", "reason": "r"}]}
        self.assertNotIn("Listening", self._built(inputs, board))
        self.assertIsNone(json.loads((self.folder / produce.REPORT_FILE).read_text())["joins"])

    def test_a_build_records_its_checks(self):
        inputs = {"footage": [], "music": [],
                  "assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 5.0, "size": "1920x1080"}]}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "asset", "path": "walk.mp4"}, "narration": "Meet it", "reason": "r"}]}
        with run_record.job(self.folder, "produce --build"):
            self._built(inputs, board)
        report = json.loads((self.folder / produce.REPORT_FILE).read_text())
        lines = run_record.read(self.folder)
        [checks] = [l for l in lines if l["event"] == "checks"]
        keys = ("seconds", "target_seconds", "picture", "joins")
        self.assertEqual({k: checks[k] for k in keys}, {k: report[k] for k in keys})
        self.assertIn("Building the project", [l["name"] for l in lines if l["event"] == "step"])

    def test_a_build_records_its_preview(self):
        inputs = {"footage": [], "music": [],
                  "assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 5.0, "size": "1920x1080"}]}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "asset", "path": "walk.mp4"}, "narration": "Meet it", "reason": "r"}]}
        sizes = []

        def render(ir, out, width, height):
            sizes.append((ir["project"]["width"], ir["project"]["height"], width, height))
            out.write_bytes(b"mp4")
            return out
        with mock.patch.object(produce.preview, "render", render):
            out = self._built(inputs, board)
        self.assertIn("==> Making a preview to watch in the app\n", out)
        self.assertEqual(sizes, [(1920, 1080, 960, 540)])     # the build's IR, at 540 on its shorter side
        self.assertEqual(json.loads((self.folder / produce.REPORT_FILE).read_text())["preview"],
                         "Nomad-reel-preview.mp4")

    def test_a_preview_that_cannot_render_says_it_was_skipped(self):
        inputs = {"footage": [], "music": [],
                  "assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 5.0, "size": "1920x1080"}]}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "asset", "path": "walk.mp4"}, "narration": "Meet it", "reason": "r"}]}
        self.assertIn("==> Making a preview to watch in the app\n"
                      "    skipped: Frameflow could not render the preview: not in a test\n",
                      self._built(inputs, board))
        self.assertEqual(json.loads((self.folder / produce.REPORT_FILE).read_text())["preview"],
                         {"skipped": "Frameflow could not render the preview: not in a test"})

    def test_the_report_is_written_before_the_preview_is_made(self):
        inputs = {"footage": [], "music": [],
                  "assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 5.0, "size": "1920x1080"}]}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "asset", "path": "walk.mp4"}, "narration": "Meet it", "reason": "r"}]}
        seen = []

        def render(ir, out, width, height):
            seen.append(json.loads((self.folder / produce.REPORT_FILE).read_text()))
            out.write_bytes(b"mp4")
            return out
        with mock.patch.object(produce.preview, "render", render):
            self._built(inputs, board)
        self.assertIn("joins", seen[0])
        self.assertEqual(seen[0]["picture"], {"skipped": "Frameflow could not draw the frames: not in a test"})
        self.assertNotIn("preview", seen[0])
        report = json.loads((self.folder / produce.REPORT_FILE).read_text())
        self.assertEqual(report, dict(seen[0], preview="Nomad-reel-preview.mp4"))

    def test_a_preview_that_fails_leaves_the_report_and_says_it_was_skipped(self):
        inputs = {"footage": [], "music": [],
                  "assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 5.0, "size": "1920x1080"}]}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "asset", "path": "walk.mp4"}, "narration": "Meet it", "reason": "r"}]}
        seen = []

        def render(ir, out, width, height):
            seen.append(json.loads((self.folder / produce.REPORT_FILE).read_text()))
            raise produce.preview.PreviewError("Frameflow could not render the preview: out of memory")
        with mock.patch.object(produce.preview, "render", render):
            out = self._built(inputs, board)
        self.assertIn("==> Making a preview to watch in the app\n"
                      "    skipped: Frameflow could not render the preview: out of memory\n", out)
        report = json.loads((self.folder / produce.REPORT_FILE).read_text())
        self.assertEqual(report, dict(seen[0], preview={
            "skipped": "Frameflow could not render the preview: out of memory"}))

    def test_a_new_build_removes_the_old_preview_first(self):
        inputs = {"footage": [], "music": [],
                  "assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 5.0, "size": "1920x1080"}]}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "asset", "path": "walk.mp4"}, "narration": "Meet it", "reason": "r"}]}
        self._built(inputs, board)
        old = produce.preview_path(self.folder, BRIEF)
        old.write_bytes(b"an older video's preview")

        def fails(ir, out):
            raise RuntimeError("the editor could not write the project")
        editor = dataclasses.replace(produce.EDITORS[produce.DEFAULT], compile_file=fails)
        with mock.patch.dict(produce.EDITORS, {produce.DEFAULT: editor}), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
            produce.build(self.folder)
        self.assertEqual(old, self.folder / "Nomad-reel-preview.mp4")
        self.assertFalse(old.exists())

    def test_a_new_build_removes_the_old_look_first(self):
        inputs = {"footage": [], "music": [],
                  "assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 5.0, "size": "1920x1080"}]}
        board = {"script": "s", "scenes": [
            {"visual": {"type": "asset", "path": "walk.mp4"}, "narration": "Meet it", "reason": "r"}]}
        self._built(inputs, board)
        old = self.folder / produce.LOOK_DIR / "look.json"
        old.parent.mkdir()
        old.write_text('{"verdict": "fix", "findings": []}', encoding="utf-8")  # the older video's verdict
        self._built(inputs, board)
        self.assertFalse(old.exists())          # so --look-at looks at the new video, not the old verdict

    def test_build_ir_fills_each_scenes_span(self):
        board = {"script": "s", "scenes": [
            {"visual": {"type": "title", "text": "Hook"}, "duration": 2.0, "reason": "r"},
            {"visual": {"type": "title", "text": "Next"}, "narration": "Meet it", "reason": "r"}]}
        spans = []
        ir = produce.build_ir(self.folder, board, BRIEF, {"footage": [], "assets": [], "music": []}, spans)
        self.assertEqual([s["start"] for s in spans], [0, 2.0])
        self.assertEqual(spans[0]["end"], 2.0)
        # The second scene lasts as long as its narration and the breath after it: to the end of the video.
        self.assertEqual(spans[1]["end"], max(c["timeline_start"] + c["timeline_duration"]
                                              for t in ir["tracks"] for c in t["clips"]))

    def test_a_picture_problem_in_the_report_has_its_second(self):
        self.assertEqual(produce._picture_problem('0:07.00: the graphic "Tip 1" covers 30% of a face'),
                         {"at": 7.0, "what": 'the graphic "Tip 1" covers 30% of a face'})
        self.assertEqual(produce._picture_problem("1:02.50: black"), {"at": 62.5, "what": "black"})
        self.assertEqual(produce._picture_problem("something without a clock"),
                         {"at": None, "what": "something without a clock"})

    def test_check_buildable_gives_the_builds_refusals_and_renders_nothing(self):
        scene = {"visual": {"type": "asset", "path": "shot.png"}, "narration": "Meet the Nomad", "reason": "r"}
        page = self.folder / "board"            # an overlay whose files are not written yet
        good = {"script": "s", "spoken_captions": True, "overlay": {"path": page.as_posix()}, "scenes": [
            scene, {"visual": {"type": "generated", "kind": "picture", "prompt": "a pack"}, "duration": 2.0,
                    "reason": "r"}]}
        bad = {"script": "s", "scenes": [
            dict(scene, cards=[{"kind": "product", "text": "Nomad", "when": "passport"}])]}
        inputs = self._image()
        with mock.patch.object(produce.voiceover, "speak", self._said), \
                mock.patch.object(produce, "still_to_clip") as still, \
                mock.patch.object(produce.hyperframes, "render") as render:
            self.assertEqual(produce.check_buildable(self.folder, good, BRIEF, inputs), [])
            problems = produce.check_buildable(self.folder, bad, BRIEF, inputs)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("'passport' is not said in scene 1"), problems)
        still.assert_not_called()
        render.assert_not_called()
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["shot.png", "voice"])    # the voice is kept

    def test_check_buildable_keeps_a_refusal_of_one_line(self):
        with mock.patch.object(produce, "build_ir", side_effect=produce.ProduceError("The music file is gone.")):
            self.assertEqual(produce.check_buildable(self.folder, {}, BRIEF, {}), ["The music file is gone."])

    def _built(self, inputs: dict, board: dict, heard: dict | None = None) -> str:
        """What a build prints, OpenShot and Whisper stood in for: the project is not written, and what is
        heard around each join is `heard`'s, by where the join is on the timeline."""
        for name, document in (("inputs.json", inputs), ("brief.json", dict(BRIEF, aspect="16:9", fps=30)),
                               ("storyboard.json", board)):
            (self.folder / name).write_text(json.dumps(document))
        editor = dataclasses.replace(produce.EDITORS[produce.DEFAULT], compile_file=lambda ir, out: Path(out))
        out = io.StringIO()
        with mock.patch.dict(produce.EDITORS, {produce.DEFAULT: editor}), \
                mock.patch.object(produce.openshot_build, "install_dir", lambda: None), \
                mock.patch.object(produce.look.render, "frames", _unrendered), \
                mock.patch.object(produce.preview, "video", _unrendered), \
                mock.patch.object(verify_cuts.render, "sound", lambda ir, out, **how: Path(out)), \
                mock.patch.object(verify_cuts, "find_whisper_cli", lambda: Path("whisper-cli")), \
                mock.patch.object(verify_cuts, "find_model", lambda model: Path("model.bin")), \
                mock.patch.object(verify_cuts, "_hear",
                                  lambda wav, start, end, model, tmp: heard[round((start + end) / 2, 2)]), \
                contextlib.redirect_stdout(out):
            produce.build(self.folder)
        return out.getvalue()


class TestTransitions(unittest.TestCase):
    """What the storyboard's transitions become: clips over the cuts, which move nothing."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for target, name, value in ((produce.voiceover, "speak", lambda text, out, voice=None: _tone(out, 1.0)),
                                    (transition_draw, "_child", lambda *_: transition_draw.NO_CARD),
                                    (transition_draw, "_no_card", False)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.inputs = TestBuildingTheProject._image(self)

    @staticmethod
    def scene(style: str | None = None, duration: float = 2.0, visual: dict | None = None, **extra) -> dict:
        return {"visual": visual or {"type": "asset", "path": "shot.png"}, "duration": duration, "reason": "r",
                **({"transition": {"style": style}} if style else {}), **extra}

    def ir(self, *scenes: dict, inputs: dict | None = None, **extra) -> dict:
        board = {"script": "s", "scenes": list(scenes), **extra}
        validate(board, "storyboard")
        self.assertEqual(produce.check_storyboard(board, inputs or self.inputs), [])
        self.printed = io.StringIO()
        with mock.patch.object(produce, "still_to_clip"), contextlib.redirect_stdout(self.printed):
            ir = produce.build_ir(self.folder, board, dict(BRIEF, aspect="16:9", fps=30), inputs or self.inputs)
        validate(ir, "ir")
        return ir

    @staticmethod
    def over(ir: dict) -> list[tuple[str, int]]:
        """Each transition's style and its frames."""
        return [(c["generator_params"]["style"], round(c["timeline_duration"] * 30))
                for t in ir["tracks"] if t["type"] == "transitions" for c in t["clips"]]

    def refused(self, *scenes: dict, inputs: dict | None = None, **extra) -> str:
        """The one thing a dry run says of a storyboard that a build makes with a plain cut."""
        board = {"script": "s", "scenes": list(scenes), **extra}
        found = produce.check_buildable(self.folder, board, dict(BRIEF, aspect="16:9", fps=30), inputs or self.inputs)
        self.assertEqual(len(found), 1, found)
        self.assertEqual(self.over(self.ir(*scenes, inputs=inputs, **extra)), [])
        self.assertIn(f"    ! {found[0]}; a plain cut instead\n", self.printed.getvalue())
        return found[0]

    def test_an_unknown_transition_is_a_plain_cut_and_refused_from_a_thinker(self):
        self.assertEqual(self.refused(self.scene(), self.scene("whoosh"), self.scene("cut")),
                         "scene 2: 'whoosh' is not a transition")
        board = {"script": "s", "scenes": [self.scene(moves=[]), self.scene("whoosh", moves=[])]}
        self.assertEqual(produce.check_choices(board, None), [])        # said once, by the build

    def test_a_creators_file_that_takes_a_name_is_named_once_and_only_when_it_matters(self):
        with mock.patch.object(projects, "PROJECTS_DIR", self.folder):
            (self.folder / "mine" / "transitions").mkdir(parents=True)
            (self.folder / "mine" / "transitions" / "vhs.glsl").write_text("x")
            inputs = dict(self.inputs, project="mine")
            said = self.refused(self.scene(), self.scene("crossfade", moves=[]), self.scene("vhs"), inputs=inputs)
            self.assertIn("'vhs'", said)
            self.assertEqual(self.over(self.ir(self.scene(), self.scene("cut"), inputs=inputs)), [])
            self.assertEqual(self.printed.getvalue(), "")
            board = {"script": "s", "scenes": [self.scene(moves=[]), self.scene("vhs", moves=[])]}
            self.assertEqual(produce.check_choices(board, "mine"), [])

    def test_a_transition_sits_over_its_cut_and_moves_nothing(self):
        plain = self.ir(self.scene(), self.scene(), self.scene())
        ir = self.ir(self.scene(), self.scene("whip-left"), self.scene("cut"))
        self.assertEqual([t["id"] for t in ir["tracks"]], ["V1", "Transitions"])
        [clip] = ir["tracks"][1]["clips"]
        self.assertAlmostEqual(clip["timeline_start"] + clip["timeline_duration"] / 2, 2.0, places=5)
        self.assertEqual(self.over(ir), [("whip-left", 10)])
        self.assertEqual(ir["tracks"][:1], plain["tracks"])

    def test_a_storyboard_from_before_builds_with_plain_cuts(self):
        self.assertEqual([t["id"] for t in self.ir(self.scene(), self.scene())["tracks"]], ["V1"])

    def test_a_transition_into_the_first_scene_is_nothing(self):
        self.assertEqual(self.over(self.ir(self.scene("crossfade"), self.scene())), [])

    def test_a_short_scene_gets_a_short_one_and_a_very_short_one_a_cut(self):
        self.assertEqual(self.over(self.ir(self.scene(), self.scene("crossfade", 0.6), self.scene())), [("crossfade", 6)])
        self.assertEqual(self.over(self.ir(self.scene(), self.scene("crossfade", 0.3), self.scene())), [])
        self.assertEqual(self.printed.getvalue(), "")
        asked = self.scene()
        asked["transition"] = {"style": "crossfade", "seconds": 0.2}
        self.assertEqual(self.over(self.ir(self.scene(), asked)), [("crossfade", 6)])

    def talking(self, *words: tuple[float, float, str]) -> dict:
        """The inputs with a recording that says these words."""
        (self.folder / "f").mkdir()
        (self.folder / "f" / "timing.json").write_text(json.dumps(
            {"words": [{"start": a, "end": b, "text": t} for a, b, t in words], "pauses": []}))
        source = _tone(self.folder / "talk.wav", 12.0)
        return dict(self.inputs, footage=[{"name": "talk.wav", "source": source.as_posix(), "duration": 12.0,
                                           "folder": "f"}])

    def test_b_roll_across_the_cut_leaves_it_plain(self):
        talk = {"type": "footage", "source": "talk.wav", "start": 1.0, "end": 4.0}
        inputs = self.talking((2.0, 2.3, " this"))
        with mock.patch.object(produce.broll, "still_to_clip", lambda image, out, *a: _tone(out, 1.0)):
            scenes = (self.scene(visual=talk, broll=[{"path": "shot.png", "when": "this", "duration": 5.0}]),
                      self.scene("whip-left"))
            for scene in scenes[:1]:
                del scene["duration"]
            self.assertEqual(self.refused(*scenes, inputs=inputs),
                             "scene 2: B-roll plays across its cut, so it cannot open with whip-left")

    def test_a_word_said_across_the_cut_leaves_it_plain(self):
        inputs = self.talking((3.8, 4.4, " outstanding"))
        def talk(start, end, style=None):
            scene = self.scene(style, visual={"type": "footage", "source": "talk.wav", "start": start, "end": end})
            del scene["duration"]
            return scene
        why = "scene 2: a word is said across its cut, so it cannot open with crossfade"
        self.assertEqual(self.refused(talk(1.0, 4.0), self.scene("crossfade"), inputs=inputs), why)
        self.assertEqual(self.refused(self.scene(), talk(4.1, 7.0, "crossfade"), inputs=inputs), why)
        self.assertEqual(self.over(self.ir(talk(1.0, 3.5), self.scene("crossfade"), inputs=inputs)), [("crossfade", 16)])

    def test_a_title_over_an_overlay_leaves_its_cuts_plain(self):
        overlay = TestBuildingTheProject._overlay(self)
        title = self.scene("crossfade", visual={"type": "title", "text": "Hook"})
        self.assertEqual(self.refused(self.scene(), title, overlay=overlay),
                         "scene 2: a title or composition beside its cut is over the overlay, so it cannot open with "
                         "crossfade")
        ids = [t["id"] for t in self.ir(self.scene(), title, self.scene(), overlay=overlay)["tracks"]]
        self.assertEqual(ids, ["V1", "Overlay", "Graphics"])

    def test_the_video_can_have_simple_ones_only_or_none(self):
        scenes = (self.scene(), self.scene("whip-left"), self.scene("crossfade"))
        self.assertEqual([s for s, _ in self.over(self.ir(*scenes, transitions="all"))], ["whip-left", "crossfade"])
        self.assertEqual([s for s, _ in self.over(self.ir(*scenes, transitions="simple"))], ["crossfade"])
        self.assertEqual([t["id"] for t in self.ir(*scenes, transitions="none")["tracks"]], ["V1"])

    def test_a_title_scene_is_under_the_transition_and_a_card_over_it(self):
        ir = self.ir(self.scene(visual={"type": "title", "text": "Hook"}),
                     self.scene("crossfade", cards=[{"kind": "product", "text": "Nomad"}]))
        self.assertEqual([t["id"] for t in ir["tracks"]], ["V1", "Titles", "Transitions", "Graphics"])

    def test_an_image_told_to_hold_still_does(self):
        for moves, how in (({"moves": []}, {"zoom": False}), ({}, {})):
            board = {"script": "s", "scenes": [self.scene(duration=2.0, **moves)]}
            validate(board, "storyboard")
            with self.subTest(moves), mock.patch.object(produce, "still_to_clip") as still:
                produce.build_ir(self.folder, board, BRIEF, self.inputs)
                self.assertEqual(still.call_args.kwargs, how)

    def test_the_build_says_what_it_drew(self):
        board = {"script": "s", "scenes": [self.scene(moves=[{"move": "push"}]), self.scene("whip-left", moves=[]),
                                           self.scene("crossfade")]}
        with run_record.job(self.folder, "produce --build"):
            out = TestBuildingTheProject._built(self, self.inputs, board)
        self.assertIn("==> Making the transitions\n", out)
        self.assertEqual(out.count("no graphics card"), 1)
        report = json.loads((self.folder / produce.REPORT_FILE).read_text())
        self.assertEqual(report["transitions"], [
            {"scene": 2, "at": 2.0, "seconds": 0.333333, "style": "whip-left", "why": "no graphics card"},
            {"scene": 3, "at": 4.0, "seconds": 0.533333, "style": "crossfade", "why": "no graphics card"}])
        [checks] = [line for line in run_record.read(self.folder) if line["event"] == "checks"]
        self.assertEqual(checks["transitions"], {"styled": 1, "simple": 1, "moves": 1, "fallbacks": 2})
        ir = json.loads((self.folder / produce.IR_FILE).read_text())
        self.assertTrue(all(Path(c["source"]).is_file() for c in ir["tracks"][1]["clips"]))

    def test_a_shot_cut_the_eyes_found_reaches_the_transition(self):
        clip = self.folder / "walk.mp4"
        subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=4",
                        "-pix_fmt", "yuv420p", str(clip)], check=True)
        (self.folder / "eyes" / "walk").mkdir(parents=True)
        (self.folder / "eyes" / "walk" / "study.json").write_text(json.dumps({"speech_seconds": 0.0, "cuts": [2.1]}))
        inputs = dict(self.inputs, assets=self.inputs["assets"] + [
            {"path": clip.as_posix(), "kind": "clip", "duration": 4.0, "size": "320x180", "eyes": "eyes/walk"}])
        board = {"script": "s", "scenes": [self.scene(visual={"type": "asset", "path": "walk.mp4"}), self.scene("crossfade")]}
        with mock.patch.object(produce.transition_clips, "render_generated", return_value=[]) as made:
            TestBuildingTheProject._built(self, inputs, board)
        self.assertEqual(made.call_args.args[3], {clip.as_posix(): [2.1]})

    def test_a_storyboard_changed_in_the_app_still_builds(self):         # Review Focus 2
        for name, document in (("inputs.json", self.inputs), ("brief.json", dict(BRIEF, aspect="16:9", fps=30)),
                               ("storyboard.json", {"script": "s", "scenes": [
                                   self.scene(), self.scene("whip-left"), self.scene("crossfade", 0.5), self.scene("vhs")]})):
            (self.folder / name).write_text(json.dumps(document))
        for op in ({"op": "move", "from": 2, "to": 1}, {"op": "delete", "number": 3},
                   {"op": "add", "after": 1, "scene": {"kind": "title", "text": "New"}}):
            storyboard_edit.apply(self.folder, op)
        board = json.loads((self.folder / "storyboard.json").read_text(encoding="utf-8"))
        self.assertEqual([s.get("transition", {}).get("style") for s in board["scenes"]], ["whip-left", None, None, "vhs"])
        self.assertEqual(self.over(self.ir(*board["scenes"])), [("vhs", 16)])

    def changed(self, inputs: dict, scene: dict, op: dict) -> tuple[list[str], dict]:
        """The app's notes for a change to a one-scene storyboard, and the scene after it, which still builds."""
        for name, document in (("inputs.json", inputs), ("brief.json", dict(BRIEF, aspect="16:9", fps=30)),
                               ("storyboard.json", {"script": "s", "scenes": [scene]})):
            (self.folder / name).write_text(json.dumps(document))
        notes = storyboard_edit.apply(self.folder, {"number": 1, **op})
        [scene] = json.loads((self.folder / "storyboard.json").read_text(encoding="utf-8"))["scenes"]
        self.ir(scene, inputs=inputs)
        return notes, scene

    def test_a_move_on_words_changed_away_in_the_app_goes_with_a_note(self):         # Review Focus 2
        inputs = self.talking((1.0, 1.4, " hello"), (1.5, 1.9, " brave"), (4.0, 4.4, " new"), (4.5, 4.9, " world"))
        scene = {"visual": {"type": "footage", "source": "talk.wav", "start": 0.8, "end": 2.2}, "reason": "r",
                 "moves": [{"move": "punch", "at": "brave"}, {"move": "push"}]}
        notes, scene = self.changed(inputs, scene, {"op": "words", "words": "new world"})
        self.assertEqual(notes, ["Its punch is gone: “brave” is not said in the scene any more."])
        self.assertEqual(scene["moves"], [{"move": "push"}])

    def test_moves_the_picture_put_in_cannot_carry_go_with_a_note(self):
        walk, run = ({"path": f"C:/x/{name}.mp4", "kind": "clip", "duration": 9.0, "size": "1920x1080"}
                     for name in ("walk", "run"))
        inputs = dict(self.inputs, assets=self.inputs["assets"] + [walk, run])
        walking = {"type": "asset", "path": walk["path"]}
        notes, scene = self.changed(inputs, self.scene(visual=walking, moves=[{"move": "punch", "at": 0.5}]),
                                    {"op": "picture", "path": self.inputs["assets"][0]["path"]})
        self.assertEqual((notes, scene["moves"]), (["Its punch is gone: an image takes a push or a pull only."], []))
        ramp = {"move": "ramp", "speed": 2, "from": 0.5, "to": 1.0}
        notes, scene = self.changed(inputs, self.scene(visual=walking, moves=[ramp]), {"op": "picture", "path": run["path"]})
        self.assertEqual((notes, scene["moves"]), (["Its ramp is gone: it was timed to the clip before."], []))


class TestChoices(unittest.TestCase):
    """What a storyboard has to say of every cut and every picture scene, and how much of it may be styled."""

    @staticmethod
    def board(*styles: str | None) -> dict:
        """A held picture scene, then one for each style."""
        scene = {"visual": {"type": "asset", "path": "shot.png"}, "duration": 2.0, "reason": "r", "moves": []}
        return {"script": "s", "scenes": [scene] + [
            dict(scene, **({"transition": {"style": style}} if style else {})) for style in styles]}

    def test_every_cut_and_every_picture_scene_answered_is_nothing_wrong(self):
        board = self.board("cut", "crossfade", "whip-left", "cut")
        board["scenes"].append({"visual": {"type": "title", "text": "Shop now"}, "duration": 2.0, "reason": "r",
                                "transition": {"style": "dip-to-black"}})       # a title does not say its moves
        validate(board, "storyboard")
        self.assertEqual(produce.check_choices(board, None), [])

    def test_a_cut_not_answered(self):
        self.assertEqual(produce.check_choices(self.board("cut", None), None),
                         ['scene 3: say how it is cut to: "cut", or a transition'])

    def test_a_transition_into_the_first_scene(self):
        board = self.board("cut")
        board["scenes"][0]["transition"] = {"style": "cut"}
        self.assertEqual(produce.check_choices(board, None),
                         ["scene 1: nothing comes before it, so it has no transition"])

    def test_a_picture_scene_that_does_not_say_its_moves(self):
        for visual in ({"type": "asset", "path": "shot.png"},
                       {"type": "footage", "source": "talk.mp4", "start": 1.0, "end": 3.0}):
            board = self.board("cut", "cut")
            board["scenes"][2]["visual"] = visual
            del board["scenes"][2]["moves"]
            with self.subTest(visual["type"]):
                self.assertEqual(produce.check_choices(board, None),
                                 ["scene 3: say how its camera moves; an empty list holds it still"])

    def test_too_many_styled_ones(self):
        self.assertEqual(produce.check_choices(self.board(*["whip-left"] * 5, "cut", "crossfade", "cut"), None),
                         ['5 styled transitions in 8 cuts; at most 2, so make the others "cut" or a simple one'])
        self.assertEqual(produce.check_choices(self.board("whip-left"), None), [])      # one is always allowed

    def test_a_third_kind(self):
        self.assertEqual(produce.check_choices(self.board("whip-left", "vhs", "bloom", *["cut"] * 9), None),
                         ["3 kinds of styled transition (whip-left, vhs, bloom); at most 2 in a video"])

    def test_the_directions_signature_move_may_repeat(self):
        board = self.board(*["whip-left"] * 5, "cut", "cut", "cut")
        self.assertEqual(produce.check_choices(board, None, "A whip left on every outfit change"), [])
        ink = self.board(*["ink"] * 5, "cut", "cut", "cut")
        self.assertEqual(len(produce.check_choices(ink, None, "A long drink, sinking")), 1)    # a word, not letters

    def test_a_build_says_what_is_not_answered_once_any_cut_is(self):
        TestTransitions.setUp(self)
        board = self.board("cut", None)
        self.assertIn("    ! scene 3: say how it is cut to", TestBuildingTheProject._built(self, self.inputs, board))
        self.assertNotIn("say how", TestBuildingTheProject._built(self, self.inputs, self.board(None, None)))

    def test_a_generated_scene_is_not_asked_for_moves_it_cannot_have(self):
        TestTransitions.setUp(self)
        board = self.board("cut")
        board["scenes"][1]["visual"] = {"type": "generated", "kind": "picture", "prompt": "a pack"}
        del board["scenes"][1]["moves"]

        def made(folder, board, inputs, aspect, budget):
            return {**board, "scenes": [{**s, "visual": {"type": "asset", "path": "shot.png"}} for s in board["scenes"]]}, inputs, 0
        with mock.patch.object(produce.generate, "make_all", made):
            self.assertNotIn("say how", TestBuildingTheProject._built(self, self.inputs, board))


class TestCuttingToTheBeat(unittest.TestCase):
    GRID = [round(0.1 + 0.5 * k, 6) for k in range(60)]     # 120 BPM from 0.1 s, every beat on a frame

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        speak = mock.patch.object(produce.voiceover, "speak", lambda text, out, voice=None: _tone(out, 1.0))
        speak.start()
        self.addCleanup(speak.stop)

    def _build(self, scenes: list[dict], grid: list[float], inputs: dict | None = None) -> dict:
        board = {"script": "s", "music": {"path": "song.mp3", "cut_to_beat": True}, "scenes": scenes}
        validate(board, "storyboard")
        inputs = {"footage": [], "assets": [], "music": [{"path": "C:/x/song.mp3", "duration": 60.0}], **(inputs or {})}
        with mock.patch.object(produce.beats, "beats", lambda path: grid):
            return produce.build_ir(self.folder, board, dict(BRIEF, aspect="16:9"), inputs)

    def test_each_cut_moves_to_the_nearest_beat(self):
        ir = self._build([{"visual": {"type": "title", "text": "One"}, "duration": 2.0, "reason": "r"},
                          {"visual": {"type": "title", "text": "Two"}, "duration": 1.3, "reason": "r"}], self.GRID)
        titles = next(t for t in ir["tracks"] if t["id"] == "Titles")["clips"]
        # 2.0 s ends nearest the beat at 2.1 s; then 2.1 + 1.3 = 3.4 s, nearest the beat at 3.6 s.
        self.assertEqual([(c["timeline_start"], c["timeline_duration"]) for c in titles], [(0.0, 2.1), (2.1, 1.5)])

    def test_a_cut_never_shortens_the_narration(self):
        # One second of voice needs 1.5 s; the nearer beat, at 1.4 s, would cut off its tail.
        grid = [round(0.2 + 0.6 * k, 6) for k in range(60)]
        ir = self._build([{"visual": {"type": "title", "text": "Meet it"}, "narration": "Meet it", "reason": "r"}], grid)
        self.assertEqual(next(t for t in ir["tracks"] if t["id"] == "Titles")["clips"][0]["timeline_duration"], 2.0)

    def test_the_beat_moves_only_the_part_after_a_ramp(self):
        clip = {"assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 20.0, "size": "1920x1080"}]}
        ramp = {"move": "ramp", "speed": 2, "from": 0.5, "to": 1.0}
        ir = self._build([{"visual": {"type": "asset", "path": "walk.mp4"}, "duration": 1.9, "reason": "r",
                           "moves": [ramp]}], self.GRID, clip)
        walk = ir["tracks"][0]["clips"][0]
        self.assertEqual((walk["timeline_duration"], walk["speed"]), (2.1, motion.speed_keys(ramp)))

    def test_a_ramp_reaching_the_scene_s_end_leaves_the_cut_where_it_was(self):
        clip = {"assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 20.0, "size": "1920x1080"}]}
        ir = self._build([{"visual": {"type": "asset", "path": "walk.mp4"}, "duration": 1.9, "reason": "r",
                           "moves": [{"move": "ramp", "speed": 2, "from": 0.5, "to": 9.0}]}], self.GRID, clip)
        self.assertAlmostEqual(ir["tracks"][0]["clips"][0]["timeline_duration"], 1.9, places=4)

    def test_a_cut_never_runs_past_the_end_of_a_clip(self):
        clip = {"assets": [{"path": "C:/x/walk.mp4", "kind": "clip", "duration": 2.0, "size": "1920x1080"}]}
        ir = self._build([{"visual": {"type": "asset", "path": "walk.mp4"}, "reason": "r"}], self.GRID, clip)
        # The nearer beat, at 2.1 s, needs more of the 2 s clip than there is.
        self.assertEqual(ir["tracks"][0]["clips"][0]["source_out"], 1.6)

    def test_a_cut_in_footage_that_is_heard_does_not_move_into_a_word(self):
        if not FOOTAGE.exists():
            self.skipTest("media not present")
        (self.folder / "f").mkdir()
        (self.folder / "f" / "timing.json").write_text(json.dumps({"words": [
            {"start": 1.0, "end": 1.5, "text": " Hello"}, {"start": 1.5, "end": 2.0, "text": " there."},
            {"start": 2.2, "end": 2.6, "text": " Again"}]}))
        footage = {"footage": [{"name": FOOTAGE.name, "source": FOOTAGE.as_posix(), "duration": 25.7, "folder": "f"}]}

        def cut(grid):
            ir = self._build([{"visual": {"type": "footage", "source": FOOTAGE.name, "start": 1.0, "end": 2.1},
                               "reason": "r"}], grid, footage)
            return ir["tracks"][0]["clips"][0]["source_out"]

        # The pause after "there." runs 2.0-2.2 s: the cut moves to a beat inside it...
        self.assertEqual(cut([round(0.5 * k, 6) for k in range(60)]), 2.0)
        # ...but not to the nearest beats when they are over "Again" or "there."
        self.assertEqual(cut([round(0.25 + 0.5 * k, 6) for k in range(60)]), 2.1)


class TestRequests(unittest.TestCase):
    def test_the_storyboard_request_gives_the_music_s_tempo(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / produce.INPUTS_FILE).write_text(json.dumps(
                {"prompt": "p", "script": None, "footage": [], "assets": [],
                 "music": [{"path": "C:/x/song.mp3", "duration": 60.0}]}), encoding="utf-8")
            (folder / produce.BRIEF_FILE).write_text(json.dumps(BRIEF), encoding="utf-8")
            with mock.patch.object(produce.beats, "beats", lambda path: [0.1 + 0.5 * k for k in range(100)]):
                request = produce.storyboard_request(folder).read_text(encoding="utf-8")
        self.assertIn("`song.mp3` is at 120 BPM, a beat every 0.50 s", request)
        self.assertIn("`cut_to_beat`", request)

    def test_the_storyboard_request_offers_the_creator_s_looks_and_openshot_s(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "colors" / "film_&_vintage").mkdir(parents=True)
            (folder / "colors" / "film_&_vintage" / "warm_film.cube").write_text("LUT_3D_SIZE 2\n")
            (folder / produce.BRIEF_FILE).write_text(json.dumps(BRIEF), encoding="utf-8")
            requests = []
            for looks, install in (([{"path": "C:/x/mine.cube"}], folder), ([], None)):
                (folder / produce.INPUTS_FILE).write_text(json.dumps(
                    {"prompt": "p", "script": None, "footage": [], "assets": [], "music": [], "looks": looks}),
                    encoding="utf-8")
                with mock.patch.object(produce.openshot_build, "install_dir", lambda: install):
                    requests.append(produce.storyboard_request(folder).read_text(encoding="utf-8"))
        offered, plain = requests
        self.assertIn("give it a `look`", offered)
        self.assertIn("one of the creator's own LUTs (`mine.cube`), or one of OpenShot's "
                      "(film & vintage: `warm_film.cube`)", offered)
        self.assertNotIn("give it a `look`", plain)     # no LUT of the creator's, and no OpenShot

    def test_a_look_given_at_prepare_must_be_a_lut(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "notes.cube").write_text("a colour I like")
            (folder / "warm.cube").write_text('TITLE "warm"\nLUT_1D_SIZE 2\n0 0 0\n1 1 1\n')
            with self.assertRaises(produce.ProduceError):
                produce.prepare(folder / "out", "p", None, [], [], [], looks=[folder / "notes.cube"])
            produce.prepare(folder / "out", "p", None, [], [], [], looks=[folder / "warm.cube"])
            inputs = json.loads((folder / "out" / produce.INPUTS_FILE).read_text(encoding="utf-8"))
        self.assertEqual(inputs["looks"], [{"path": (folder / "warm.cube").resolve().as_posix()}])

    def test_a_needed_fact_in_the_open_questions_is_marked(self):
        inputs = {"prompt": "p", "script": None, "footage": [], "assets": [], "music": []}
        cannot, can = (produce.brief_request(Path("C:/v"), inputs, can_search=search) for search in (False, True))
        self.assertIn("put each needed fact in `open_questions` instead, as an entry that begins `Needed fact: `",
                      cannot)
        for request in (cannot, can):       # any thinker may not find one
            self.assertIn("a fact you cannot find stays out, or goes in `open_questions` as an entry that begins "
                          "`Needed fact: `", request)

    def test_open_questions_stop_the_storyboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / produce.INPUTS_FILE).write_text('{"prompt": "p", "script": null, "footage": [], '
                                                      '"assets": [], "music": []}', encoding="utf-8")
            (folder / produce.BRIEF_FILE).write_text(json.dumps(dict(BRIEF, open_questions=["Price?"])),
                                                     encoding="utf-8")
            with self.assertRaises(produce.ProduceError) as cm:
                produce.storyboard_request(folder)
        self.assertIn("Price?", str(cm.exception))

    def test_the_storyboard_request_passes_on_the_brand_kit(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / produce.INPUTS_FILE).write_text('{"prompt": "p", "script": null, "footage": [], '
                                                      '"assets": [], "music": []}', encoding="utf-8")
            (folder / produce.BRIEF_FILE).write_text(json.dumps(BRIEF), encoding="utf-8")
            (folder / "brand.json").write_text('{"accent": "#FF3366"}', encoding="utf-8")
            with mock.patch.object(produce.hyperframes, "BRAND_FILE", folder / "brand.json"):
                request = produce.storyboard_request(folder).read_text(encoding="utf-8")
            (folder / "brand.json").unlink()
            with mock.patch.object(produce.hyperframes, "BRAND_FILE", folder / "brand.json"):
                plain = produce.storyboard_request(folder).read_text(encoding="utf-8")
        self.assertIn("#FF3366", request)
        self.assertNotIn("the creator's brand kit", plain)

    def _request_for(self, target_seconds):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / produce.INPUTS_FILE).write_text('{"prompt": "p", "script": null, "footage": [], '
                                                      '"assets": [], "music": []}', encoding="utf-8")
            (folder / produce.BRIEF_FILE).write_text(json.dumps(dict(BRIEF, target_seconds=target_seconds)),
                                                     encoding="utf-8")
            return produce.storyboard_request(folder).read_text(encoding="utf-8")

    def test_a_long_video_asks_for_about_30_longer_scenes(self):
        self.assertIn("about 30 scenes at most, about 30s each", self._request_for(900))

    def test_a_five_minute_video_asks_for_ten_second_scenes(self):
        self.assertIn("about 10s each", self._request_for(300))

    def test_a_short_video_keeps_its_quick_cuts(self):
        for seconds in (20, 90):
            self.assertNotIn("scenes at most", self._request_for(seconds))

    def test_scene_seconds(self):
        self.assertEqual([produce.scene_seconds(t) for t in (20, 90, 300, 900)], [None, None, 10.0, 30.0])


class TestDirectionInProduce(unittest.TestCase):
    """The taste engine in produce: a video's project, the brief's mode, the storyboard's Direction, the stages."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patcher = mock.patch.object(projects, "PROJECTS_DIR", self.root / "projects")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.video = self.root / "v"
        self.video.mkdir()
        self._inputs()
        (self.video / produce.BRIEF_FILE).write_text(json.dumps(BRIEF), encoding="utf-8")

    def _inputs(self, **extra):
        (self.video / produce.INPUTS_FILE).write_text(json.dumps(
            {"prompt": "p", "script": None, "footage": [], "assets": [], "music": [], **extra}), encoding="utf-8")

    def _main(self, *args):
        out = io.StringIO()
        with mock.patch("sys.argv", ["produce", str(self.video), *args]), contextlib.redirect_stdout(out):
            produce.main()
        return out.getvalue()

    def test_an_unknown_project_is_refused_at_prepare(self):
        with self.assertRaises(projects.ProjectError):
            produce.prepare(self.root / "new", "p", None, [], [], [], project="nobody")
        self.assertFalse((self.root / "new").exists())          # refused before anything was made

    def test_a_known_project_is_recorded(self):
        projects.new("p", "P")
        produce.prepare(self.root / "new", "p", None, [], [], [], project="p")
        inputs = json.loads((self.root / "new" / produce.INPUTS_FILE).read_text(encoding="utf-8"))
        self.assertEqual(inputs["project"], "p")

    def test_the_brief_request_asks_for_a_mode(self):
        inputs = {"prompt": "p", "script": None, "footage": [], "assets": [], "music": []}
        self.assertIn("creative/modes.md", produce.brief_request(Path("C:/v"), inputs))

    def test_the_storyboard_request_carries_a_chosen_direction_and_nothing_without_one(self):
        plain = produce.storyboard_request(self.video).read_text(encoding="utf-8")
        self.assertNotIn("## Direction", plain)
        (self.video / "direction.json").write_text(json.dumps({
            "name": "Care label", "thesis": "The reel reads like its own label.", "own_world": "True colour.",
            "story": "Detail, then the fit.", "first_two_seconds": "The collar.", "signature_move": "Label lines change.",
            "source": {"kind": "pin"}, "seed": None, "pinned": True}), encoding="utf-8")
        directed = produce.storyboard_request(self.video).read_text(encoding="utf-8")
        self.assertIn("## Direction", directed)
        self.assertIn("The reel reads like its own label.", directed)
        self.assertLess(directed.index("## Direction"), directed.index("## How"))
        self.assertEqual(directed.replace(produce.direction.storyboard_section(self.video) + "\n", ""), plain)

    def test_the_request_lists_every_style_with_its_description(self):
        request = produce.storyboard_request(self.video).read_text(encoding="utf-8")
        self.assertIn("## Type", request)
        for name, style in styles.load(None).items():
            self.assertIn(f"- `{name}`: {style['description']} ({', '.join(style['tags'])})", request)
        self.assertIn("Put a world's held title in `labels`", request)

    def test_the_request_asks_for_a_transition_at_every_cut_and_a_move_in_every_scene(self):
        request = produce.storyboard_request(self.video).read_text(encoding="utf-8")
        self.assertNotIn("no moves unless the brief asks", request)
        self.assertLess(request.index("## Type"), request.index("## Transitions"))
        self.assertLess(request.index("## Transitions"), request.index("## How"))
        for name, entry in produce.transitions.load().items():
            self.assertIn(f"- `{name}` ({entry['group']}, {entry['seconds']:g} s): {entry['description']} "
                          f"({', '.join(entry['tags'])})\n", request)
        self.assertIn("- `whip-left` (whip, 0.35 s): ", request)
        self.assertIn('Every scene after the first says how it is cut to, in `transition`: `{"style": "cut"}`', request)
        self.assertIn("says its `moves`; an empty list holds it still.", request)

    def test_a_world_type_reaches_the_direction_and_the_request(self):
        projects.new("p", "P")
        (self.root / "projects" / "p" / "worlds" / "care-label.md").write_text(
            CARE_LABEL.replace('"source": "proposed"', '"source": "proposed", "type": "frameflow"'), encoding="utf-8")
        self._inputs(project="p")
        rolled = {"seed": "0" * 16, "round": 0, "register": "plain",
                  "worlds": {"care-label": (self.root / "projects" / "p" / "worlds" / "care-label.md").as_posix()},
                  "lead": {"kind": "world", "id": "care-label"}, "challengers": []}
        work = self.video / "direction"
        work.mkdir()
        (work / "roll.json").write_text(json.dumps(rolled), encoding="utf-8")
        cards = [{"id": "lead", "kind": "lead", "source": "care-label", "name": "Care label",
                  **{f: "x" for f in ("thesis", "own_world", "story", "first_two_seconds", "signature_move",
                                      "honest_risk")}},
                 {"id": "standard", "kind": "standard", "source": "standard", "name": "standard",
                  **{f: "x" for f in ("thesis", "own_world", "story", "first_two_seconds", "signature_move",
                                      "honest_risk")}}]
        (work / "hand.json").write_text(json.dumps({"cards": cards}), encoding="utf-8")
        direction.choose(self.video, "lead")
        self.assertEqual(json.loads((self.video / "direction.json").read_text(encoding="utf-8"))["type"], "frameflow")
        request = produce.storyboard_request(self.video).read_text(encoding="utf-8")
        self.assertIn("Set the storyboard's `type` to `frameflow`, the style its world names.", request)

    def test_the_request_offers_moves_with_restraint(self):
        request = produce.storyboard_request(self.video).read_text(encoding="utf-8")
        for word in ("`punch`", "`push`", "`pull`", "`ramp`", "`caption_style`"):
            self.assertIn(word, request)
        self.assertIn("never the same move on every cut", request)
        self.assertIn("where the direction's Camera or Signature move asks", request)
        self.assertIn("or where a moment earns it.", request)

    def test_direction_is_refused_before_the_brief_is_confirmed(self):              # Review Focus 2
        (self.video / produce.BRIEF_FILE).write_text(json.dumps(dict(BRIEF, open_questions=["Price?"])),
                                                     encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            self._main("--direction")
        self.assertIn("Price?", str(cm.exception.code))

    def test_a_deleted_project_is_named_not_a_traceback(self):                       # Review Focus 4
        self._inputs(project="gone")
        with self.assertRaises(produce.ProduceError) as cm:
            produce.storyboard_request(self.video)
        self.assertIn("project gone is not in projects/", str(cm.exception))
        with self.assertRaises(SystemExit) as cm:
            self._main("--direction")
        self.assertIn("project gone is not in projects/", str(cm.exception.code))

    def test_the_project_s_brand_kit_is_used(self):
        projects.new("p", "P")
        (self.root / "projects" / "p" / "brand.json").write_text('{"accent": "#FF3366"}', encoding="utf-8")
        self._inputs(project="p")
        self.assertIn("#FF3366", produce.storyboard_request(self.video).read_text(encoding="utf-8"))

    def test_repeated_file_flags_add_up(self):
        a, b = self.root / "a.png", self.root / "b.png"
        a.write_bytes(b""), b.write_bytes(b"")
        with mock.patch.object(produce, "prepare", return_value=self.video / "brief_request.md") as made:
            self._main("--prepare", "p", "--asset", str(a), "--asset", str(b))
        self.assertEqual(made.call_args.args[4], [a, b])

    def test_a_file_flag_needs_a_file(self):                                         # Review Focus 3
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self._main("--prepare", "p", "--asset")

    def test_a_reroll_names_its_register(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self._main("--reroll")
        with mock.patch.object(produce.direction, "reroll", return_value=self.video / "direction" / "request.md") as rolled:
            self._main("--reroll", "safer")
        self.assertEqual(rolled.call_args.args[1], "safer")

    def test_a_speech_model_error_ends_as_a_message(self):
        with mock.patch.object(produce, "prepare", side_effect=vad.VadError("ffmpeg could not read the audio of x.mp4")):
            with self.assertRaises(SystemExit) as cm:
                self._main("--prepare", "p")
        self.assertIn("could not read the audio", str(cm.exception.code))

    def test_the_direction_stage_runs_from_the_command_line(self):
        out = self._main("--direction")
        self.assertIn("Next: read", out)
        self.assertTrue((self.video / "direction" / "request.md").is_file())

    def test_a_direction_in_any_script_prints_from_a_real_process(self):
        name = "लेबल · ₹999"           # what a hand or a world can hold, beyond Windows' code page
        (self.video / "direction.json").write_text(json.dumps({
            "name": name, "thesis": "t", "own_world": "o", "story": "s", "first_two_seconds": "f",
            "signature_move": "m", "source": {"kind": "pin"}, "seed": None, "pinned": True}), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONIOENCODING"}
        done = subprocess.run([sys.executable, "-m", "project.produce", str(self.video), "--direction"],
                              cwd=Path(produce.__file__).parent.parent, capture_output=True, env=env)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
        self.assertIn(name, done.stdout.decode("utf-8"))


class TestRotation(unittest.TestCase):
    PROBED = {"streams": [{"codec_type": "video", "width": 1280, "height": 720, "r_frame_rate": "30/1",
                           "avg_frame_rate": "30/1", "duration": "13.7", "side_data_list": [{"rotation": -90}]}],
              "format": {"duration": "13.7"}}

    def test_analyze_reads_the_display_rotation(self):
        with mock.patch.object(produce_media, "probe", return_value=self.PROBED):
            self.assertEqual(produce_media.analyze("x.mp4").rotation, -90)

    def test_a_clip_on_its_side_is_listed_upright_and_upside_down_is_not(self):    # Review Focus 4
        for rotation, size in ((-90, "720x1280"), (90, "720x1280"), (180, "1280x720"), (0, "1280x720")):
            info = produce_media.FrameRateInfo(30.0, 30.0, False, 1280, 720, 13.7, True, rotation=rotation)
            with mock.patch.object(produce, "analyze", return_value=info):
                self.assertEqual(produce.asset_entry(Path("WA0025.mp4"))["size"], size)


class TestFrameRate(unittest.TestCase):
    @staticmethod
    def _probed(r_frame_rate: str) -> dict:   # how ffprobe gives an Ogg Theora film: no frame count, no average
        return {"streams": [{"codec_type": "video", "width": 400, "height": 300, "r_frame_rate": r_frame_rate,
                             "avg_frame_rate": "0/0", "duration": "31.964927"}], "format": {"duration": "31.964927"}}

    def test_a_film_with_no_count_or_average_is_taken_at_its_stated_rate(self):
        # the test set's 1909 Wright film stopped its prompt here
        with mock.patch.object(produce_media, "probe", return_value=self._probed("287400/19139")):
            info = produce_media.analyze("film.ogv")
        self.assertEqual((round(info.measured_fps, 3), info.is_vfr), (15.016, False))

    def test_a_film_with_no_rate_at_all_is_refused(self):
        with mock.patch.object(produce_media, "probe", return_value=self._probed("0/0")), \
                self.assertRaisesRegex(produce_media.MediaError, "could not determine a frame rate"):
            produce_media.analyze("film.ogv")


class TestEyesInProduce(_Clips):
    def setUp(self):
        super().setUp()
        self.video = self.dir / "video"
        self.red_blue = self.clip("red-blue.mp4", ["color=red:s=180x320:d=2", "color=blue:s=180x320:d=2"])
        self.red = self.clip("red.mp4", ["color=red:s=180x320:d=1"])

    def _transcribed(self, calls):
        """first_cut.prepare stood in for: it writes the transcript and timing files and counts its calls."""
        def prepare(video, out, language):
            calls.append(video)
            out.mkdir(parents=True, exist_ok=True)
            (out / produce.first_cut.TRANSCRIPT_FILE).write_text("{}", encoding="utf-8")
            (out / produce.first_cut.TIMING_FILE).write_text("{}", encoding="utf-8")
            return {"source": Path(video).as_posix()}
        return prepare

    def test_an_unchanged_recording_keeps_its_transcript(self):
        talk, calls = self.clip("talk.mp4", ["color=red:s=180x320:d=1"]), []
        with mock.patch.object(produce.first_cut, "prepare", side_effect=self._transcribed(calls)):
            produce.prepare(self.video, "a reel", None, [talk], [], [])
            produce.prepare(self.video, "a reel", None, [talk], [self.red], [])     # a clip added, the recording kept
        self.assertEqual(len(calls), 1)

    def test_a_changed_recording_is_transcribed_again(self):
        talk, calls = self.clip("talk.mp4", ["color=red:s=180x320:d=1"]), []
        with mock.patch.object(produce.first_cut, "prepare", side_effect=self._transcribed(calls)):
            produce.prepare(self.video, "a reel", None, [talk], [], [])
            self.clip("talk.mp4", ["color=blue:s=180x320:d=2"])                   # the creator replaced it
            produce.prepare(self.video, "a reel", None, [talk], [], [])
        self.assertEqual(len(calls), 2)

    def test_a_recordings_speech_is_measured_once(self):
        talk = self.clip("talk.mp4", ["color=red:s=180x320:d=1"])
        transcript = {"source": talk.as_posix(), "speech": [{"start": 0.1, "end": 0.8}]}
        with mock.patch.object(produce.first_cut, "prepare", return_value=transcript), \
             mock.patch.object(produce.eyes.vad, "installed", return_value=True), \
             mock.patch.object(produce.eyes.vad, "speech") as heard:
            produce.prepare(self.video, "a reel", None, [talk], [], [])
        heard.assert_not_called()
        study = json.loads((self.video / "eyes" / "talk" / "study.json").read_text(encoding="utf-8"))
        self.assertEqual(study["speech"], transcript["speech"])

    def test_a_recording_prepared_without_the_speech_model_still_studies(self):     # Review Focus 1
        talk = self.clip("talk.mp4", ["color=red:s=180x320:d=1"])
        with mock.patch.object(produce.first_cut, "prepare", return_value={"source": talk.as_posix()}), \
             mock.patch.object(produce.eyes.vad, "installed", return_value=False):
            produce.prepare(self.video, "a reel", None, [talk], [], [])
        study = json.loads((self.video / "eyes" / "talk" / "study.json").read_text(encoding="utf-8"))
        self.assertEqual((study["speech"], study["speech_measured"]), ([], False))

    def test_prepare_studies_clips_and_asks_for_moments(self):
        path = produce.prepare(self.video, "a reel", None, [], [self.red_blue, self.red], [])
        self.assertEqual(path, self.video / "eyes" / "shots_request.md")
        request = path.read_text(encoding="utf-8")
        self.assertIn("red-blue.mp4", request)
        self.assertIn("--shots", request)
        self.assertIn("python -m project.eyes sheet", request)
        inputs = json.loads((self.video / produce.INPUTS_FILE).read_text(encoding="utf-8"))
        self.assertEqual(inputs["assets"][0]["eyes"], "eyes/red-blue")
        self.assertTrue((self.video / "eyes" / "red-blue" / "sheet.jpg").exists())

    def test_a_clip_changed_since_its_moments_is_described_again(self):
        produce.prepare(self.video, "a reel", None, [], [self.red], [])
        moments = self.video / "eyes" / "red" / produce.MOMENTS_FILE
        moments.write_text(json.dumps({"moments": [
            {"start": 0, "end": 1, "what": "red", "framing": "wide", "subject": "red"}]}), encoding="utf-8")
        self.clip("red.mp4", ["color=green:s=180x320:d=2"])     # the creator replaced the clip
        request = produce.prepare(self.video, "a reel", None, [], [self.red], []).read_text(encoding="utf-8")
        self.assertFalse(moments.exists())
        self.assertNotIn("Already described", request)

    def test_a_clip_without_cuts_says_so(self):
        request = produce.prepare(self.video, "a reel", None, [], [self.red_blue, self.red], []).read_text(encoding="utf-8")
        self.assertIn("cuts at 2.0 s;", request)
        self.assertIn("1.0 s; no cuts;", request)

    def test_shots_store_moments_and_write_the_brief_request_with_shot_lines(self):
        produce.prepare(self.video, "a reel", None, [], [self.red_blue, self.red], [])
        (self.video / "eyes" / "moments.json").write_text(json.dumps({"clips": [{"clip": "red-blue.mp4", "moments": [
            {"start": 0, "end": 2, "what": "red", "framing": "wide", "subject": "red"},
            {"start": 2, "end": 4, "what": "blue", "framing": "wide", "subject": "blue"}]}]}), encoding="utf-8")
        brief = produce.shots(self.video).read_text(encoding="utf-8")
        self.assertIn("- red-blue.mp4 2.0–4.0 s · wide · blue", brief)
        self.assertIn("- red.mp4, 1.0 s", brief)              # no moments: its study line
        self.assertNotIn("sheet.jpg", brief)
        self.assertTrue((self.video / "eyes" / "red-blue" / "moments.json").exists())

    def test_moments_for_a_clip_the_video_does_not_have_are_refused(self):
        produce.prepare(self.video, "a reel", None, [], [self.red], [])
        (self.video / "eyes" / "moments.json").write_text(json.dumps({"clips": [{"clip": "nope.mp4", "moments": []}]}),
                                                          encoding="utf-8")
        with self.assertRaises(produce.ProduceError):
            produce.shots(self.video)

    def test_moments_past_a_clips_end_are_refused(self):
        produce.prepare(self.video, "a reel", None, [], [self.red], [])
        (self.video / "eyes" / "moments.json").write_text(json.dumps({"clips": [{"clip": "red.mp4", "moments": [
            {"start": 0, "end": 5, "what": "red", "framing": "wide", "subject": "red"}]}]}), encoding="utf-8")
        with self.assertRaises(produce.ProduceError) as cm:
            produce.shots(self.video)
        self.assertIn("red.mp4, moment 1", str(cm.exception))

    def test_a_video_with_only_music_goes_straight_to_the_brief(self):
        path = produce.prepare(self.video, "p", None, [], [], [_tone(self.dir / "m.wav", 2.0)])
        self.assertEqual(path.name, produce.BRIEF_REQUEST)


DIRECTION = {"thesis": "The reel reads like the garment's own label, not a caption over a bedroom."}


class TestLook(unittest.TestCase):
    """The look step: a sheet of the built preview, judged by the agent against the plan."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.video = Path(tmp.name)
        (self.video / produce.BRIEF_FILE).write_text(json.dumps(BRIEF), encoding="utf-8")
        (self.video / produce.STORYBOARD_FILE).write_text(json.dumps({"script": "s", "scenes": [
            {"visual": {"type": "title", "text": "PERFECT GREY HENLEY"}, "duration": 1.4, "reason": "the hook"},
            {"visual": {"type": "asset", "path": "C:/x/WA0021.mp4", "start": 11.9}, "duration": 1.3, "reason": "r"},
            {"visual": {"type": "asset", "path": "C:/x/WA0020.mp4", "start": 4.4}, "duration": 6.3, "reason": "r"}]}),
            encoding="utf-8")
        subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=180x320:d=9",
                        "-pix_fmt", "yuv420p", str(self.video / "Nomad-reel-preview.mp4")], check=True)
        (self.video / produce.REPORT_FILE).write_text(json.dumps({
            "seconds": 9.0, "target_seconds": 15, "joins": None, "preview": "Nomad-reel-preview.mp4",
            "scenes": [{"start": 0.0, "end": 1.4}, {"start": 1.4, "end": 2.73}, {"start": 2.73, "end": 9.0}],
            "picture": {"looked": 9, "problems": []}}), encoding="utf-8")

    def test_the_hook_and_every_scene_start_are_on_the_sheet(self):
        times = produce.look_times(9.0, [0.0, 1.4, 2.73])
        for t in (0.0, 0.5, 1.0, 1.5, 2.0, 1.45, 2.78):
            self.assertTrue(any(abs(t - x) < 0.051 for x in times), t)
        self.assertLessEqual(len(times), 9.0 / 0.5 + 8)

    def test_no_two_frames_on_the_sheet_are_nearly_the_same(self):
        times = produce.look_times(9.17, [0.0, 1.4, 2.73, 4.0])
        self.assertGreaterEqual(min(b - a for a, b in zip(times, times[1:])), 0.25, times)
        self.assertIn(4.05, times)                  # a scene's first frame wins over the steady one beside it
        self.assertIn(0.05, times)

    def test_a_looks_findings_are_checked_in_one_place(self):
        self.assertEqual(produce.check_look({"verdict": "good", "findings": []}, 9.0, 3), [])
        finding = {"at": 30.0, "scene": 4, "what": "x", "fix": "y"}
        self.assertEqual(produce.check_look({"verdict": "fix", "findings": [finding]}, 9.0, 3),
                         ["finding 1: at 30.0 s is outside the video, which is 9.00 s long",
                          "finding 1: there is no scene 4; the video has 3"])

    def test_the_sheets_labels_can_be_drawn(self):
        with mock.patch.object(produce.eyes, "draw_sheet", wraps=produce.eyes.draw_sheet) as draw:
            produce.look_at(self.video)
        labels = draw.call_args.args[1]
        self.assertTrue(all(label.isascii() for label in labels), labels)   # OpenCV's font draws ASCII only
        self.assertIn("scene 2", labels[3] + labels[4])

    def test_the_request_carries_the_scenes_the_direction_and_the_safe_area(self):
        (self.video / "direction.json").write_text(json.dumps(DIRECTION), encoding="utf-8")
        _, request = produce.look_at(self.video)
        text = request.read_text(encoding="utf-8")
        self.assertIn("scene 2", text)
        self.assertIn("PERFECT GREY HENLEY", text)
        self.assertIn(DIRECTION["thesis"], text)
        self.assertIn("14%", text)
        self.assertTrue((self.video / "look" / "sheet.jpg").exists())

    def test_a_scene_is_shown_after_its_transition_which_is_named(self):
        report = json.loads((self.video / produce.REPORT_FILE).read_text(encoding="utf-8"))
        report["transitions"] = [{"scene": 3, "at": 2.73, "seconds": 0.8, "style": "ink", "why": None}]
        (self.video / produce.REPORT_FILE).write_text(json.dumps(report), encoding="utf-8")
        with mock.patch.object(produce.eyes, "frames_at", wraps=produce.eyes.frames_at) as taken:
            _, request = produce.look_at(self.video)
        times = taken.call_args.args[1]
        self.assertIn(3.18, times)
        self.assertEqual([t for t in times if 2.33 < t < 3.13], [])
        self.assertIn("- scene 3, 2.73-9.00 s: WA0020.mp4 from 4.4 s; opens with ink, 0.8 s\n",
                      request.read_text(encoding="utf-8"))

    def test_the_builds_own_picture_problems_reach_the_request(self):
        report = json.loads((self.video / produce.REPORT_FILE).read_text(encoding="utf-8"))
        report["picture"] = {"looked": 9, "problems": [{"at": 7.0, "what": "black"}, {"at": None, "what": "odd"}]}
        (self.video / produce.REPORT_FILE).write_text(json.dumps(report), encoding="utf-8")
        _, request = produce.look_at(self.video)
        text = request.read_text(encoding="utf-8")
        self.assertIn("- 7.0 s: black", text)
        self.assertIn("- odd", text)

    def test_findings_are_checked_and_read_back(self):
        produce.look_at(self.video)
        answer = self.video / "look" / "look.json"
        answer.write_text(json.dumps({"verdict": "fix", "findings": [{"at": 30.0, "what": "x", "fix": "y"}]}),
                          encoding="utf-8")
        with self.assertRaises(produce.ProduceError):
            produce.look_at(self.video)
        answer.write_text(json.dumps({"verdict": "fix", "findings": [
            {"at": 0.5, "scene": 1, "what": "the title covers his face", "fix": "move it to the top"}]}),
            encoding="utf-8")
        said, path = produce.look_at(self.video)
        self.assertIsNone(path)
        self.assertIn("0.5s (scene 1): the title covers his face. Fix: move it to the top", said)

    def test_look_before_a_build_says_to_build(self):                              # Review Focus 5
        (self.video / produce.REPORT_FILE).unlink()
        with self.assertRaises(produce.ProduceError) as cm:
            produce.look_at(self.video)
        self.assertIn("build the video first", str(cm.exception))


class TestRenderingTheVideo(unittest.TestCase):
    """--render: the built project, as the creator left it, as a full-size MP4 beside it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.video = Path(tmp.name)
        (self.video / produce.BRIEF_FILE).write_text(json.dumps(BRIEF), encoding="utf-8")

    def test_produce_render_needs_a_build(self):
        with self.assertRaisesRegex(produce.ProduceError, "^build the video first: --render renders its project$"):
            produce.render_video(self.video)

    def test_produce_render_writes_the_mp4_beside_the_project(self):
        from project.parse_osp import parse_osp
        project = produce.project_path(self.video, BRIEF)
        project.write_bytes((Path(__file__).resolve().parent.parent / "examples" / "openshot-saved.osp").read_bytes())
        project.with_suffix(".mp4").write_bytes(b"the last --render")     # a second --render replaces its own
        rendered = []

        def video(ir, out, size=None):
            rendered.append((ir, out))
            return Path(out)
        with mock.patch.object(produce.render, "video", video), contextlib.redirect_stdout(io.StringIO()):
            out = produce.render_video(self.video)
        self.assertEqual(rendered, [(parse_osp(project), project.with_suffix(".mp4"))])
        self.assertEqual(out, project.with_suffix(".mp4"))

    def test_produce_render_of_an_unreadable_project_is_a_render_error(self):
        project = produce.project_path(self.video, BRIEF)
        project.write_text("{ half a project", encoding="utf-8")
        with self.assertRaisesRegex(RenderError, "^cannot read "):
            produce.render_video(self.video)


if __name__ == "__main__":
    unittest.main()
