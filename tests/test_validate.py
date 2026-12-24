#!/usr/bin/env python3
"""Validation tests. Run with: python -m unittest discover tests"""
import copy
import unittest

from project.validate import ValidationError, validate

VALID_IR = {
    "schema_version": "0.2.0",
    "project": {
        "name": "test",
        "width": 1920,
        "height": 1080,
        "fps": 30,
        "source_frame_rate_mode": "cfr",
    },
    "tracks": [
        {
            "id": "video-main",
            "type": "video",
            "clips": [
                {
                    "id": "clip1",
                    "source": "C:/media/example.mp4",
                    "source_in": 0.0,
                    "source_out": 4.5,
                    "timeline_start": 0.0,
                    "timeline_duration": 4.5,
                },
                {
                    "id": "clip2",
                    "source": "C:/media/example.mp4",
                    "source_in": 7.0,
                    "source_out": 18.0,
                    "timeline_start": 4.5,
                    "timeline_duration": 11.0,
                },
            ],
        }
    ],
}

VALID_EDIT_PLAN = {
    "source_duration_seconds": 25.7,
    "decisions": [
        {"action": "keep", "start": 0.0, "end": 4.5, "reason": "hook"},
        {"action": "remove", "start": 4.5, "end": 7.0, "reason": "dead air"},
        {"action": "keep", "start": 7.0, "end": 25.7, "reason": "main content"},
    ],
}


class TestIRSchema(unittest.TestCase):
    def test_valid_ir_passes(self):
        validate(VALID_IR, "ir")

    def test_missing_required_field_fails(self):
        ir = copy.deepcopy(VALID_IR)
        del ir["project"]["fps"]
        with self.assertRaises(ValidationError) as ctx:
            validate(ir, "ir")
        self.assertIn("fps", str(ctx.exception))

    def test_invalid_track_type_enum_fails(self):
        ir = copy.deepcopy(VALID_IR)
        ir["tracks"][0]["type"] = "subtitles"
        with self.assertRaises(ValidationError):
            validate(ir, "ir")

    def test_missing_frame_rate_mode_fails(self):
        """The whole point of the VFR finding: silence about provenance is an error."""
        ir = copy.deepcopy(VALID_IR)
        del ir["project"]["source_frame_rate_mode"]
        with self.assertRaises(ValidationError):
            validate(ir, "ir")

    def test_phase0_field_names_are_rejected(self):
        """Migration guard: the old in/out pair must fail loudly, not be ignored."""
        ir = copy.deepcopy(VALID_IR)
        clip = ir["tracks"][0]["clips"][0]
        for field in ("source_in", "source_out", "timeline_start", "timeline_duration"):
            del clip[field]
        clip["in"] = 0.0
        clip["out"] = 4.5
        with self.assertRaises(ValidationError):
            validate(ir, "ir")

    def test_source_in_without_source_out_fails(self):
        ir = copy.deepcopy(VALID_IR)
        del ir["tracks"][0]["clips"][0]["source_out"]
        with self.assertRaises(ValidationError):
            validate(ir, "ir")


class TestIRSemantics(unittest.TestCase):
    def test_inverted_source_range_fails(self):
        ir = copy.deepcopy(VALID_IR)
        clip = ir["tracks"][0]["clips"][0]
        clip["source_in"], clip["source_out"] = 4.5, 1.0
        clip["timeline_duration"] = 3.5
        with self.assertRaises(ValidationError) as ctx:
            validate(ir, "ir")
        self.assertIn("greater than", str(ctx.exception))

    def test_timeline_duration_mismatch_fails(self):
        ir = copy.deepcopy(VALID_IR)
        ir["tracks"][0]["clips"][0]["timeline_duration"] = 9.0
        with self.assertRaises(ValidationError) as ctx:
            validate(ir, "ir")
        self.assertIn("its speed", str(ctx.exception))

    def test_overlapping_clips_fail(self):
        ir = copy.deepcopy(VALID_IR)
        ir["tracks"][0]["clips"][1]["timeline_start"] = 2.0
        with self.assertRaises(ValidationError) as ctx:
            validate(ir, "ir")
        self.assertIn("may not overlap", str(ctx.exception))

    def test_gap_between_clips_is_allowed(self):
        ir = copy.deepcopy(VALID_IR)
        ir["tracks"][0]["clips"][1]["timeline_start"] = 10.0
        validate(ir, "ir")


class TestIRVersion(unittest.TestCase):
    """Door 2. A project on disk outlives the build that wrote it."""

    def test_the_current_version_passes(self):
        validate(VALID_IR, "ir")

    def test_an_older_project_says_so_and_what_to_do(self):
        ir = copy.deepcopy(VALID_IR)
        ir["schema_version"] = "0.1.0"
        with self.assertRaises(ValidationError) as cm:
            validate(ir, "ir")
        message = str(cm.exception)
        self.assertIn("0.1.0", message)
        self.assertIn("0.5.0", message)
        self.assertIn("Rebuild", message)

    def test_a_newer_project_says_to_update_frameflow(self):
        ir = copy.deepcopy(VALID_IR)
        ir["schema_version"] = "0.6.0"
        with self.assertRaises(ValidationError) as cm:
            validate(ir, "ir")
        self.assertIn("newer", str(cm.exception))
        self.assertIn("Update Frameflow", str(cm.exception))

    def test_a_version_that_is_not_a_number_is_reported_plainly(self):
        ir = copy.deepcopy(VALID_IR)
        ir["schema_version"] = "banana"
        with self.assertRaises(ValidationError) as cm:
            validate(ir, "ir")
        self.assertIn("not a version number", str(cm.exception))

    def test_a_missing_version_is_still_a_schema_error(self):
        """Absence is the schema's job to report, not the version check's."""
        ir = copy.deepcopy(VALID_IR)
        del ir["schema_version"]
        with self.assertRaises(ValidationError) as cm:
            validate(ir, "ir")
        self.assertIn("schema_version", str(cm.exception))

    def test_a_0_3_0_project_moves_up_and_its_text_clips_become_type(self):
        ir = copy.deepcopy(VALID_IR)
        ir["schema_version"] = "0.3.0"
        composition = {"id": "clip1", "timeline_start": 0.0, "timeline_duration": 2.0, "generator": "hyperframes",
                       "generator_params": {"composition": "C:/boards/tier"}}
        ir["tracks"] += [
            {"id": "Overlay", "type": "graphics", "clips": [copy.deepcopy(composition)]},
            {"id": "Graphics", "type": "graphics", "clips": [
                {"id": "clip1", "timeline_start": 0.0, "timeline_duration": 2.0, "generator": "hyperframes",
                 "text": "Hook", "generator_params": {"layout": "title"}}]},
            {"id": "Captions", "type": "captions", "clips": [
                {"id": "clip1", "source": "C:/graphics/words.mov", "source_in": 0.0, "source_out": 1.0,
                 "timeline_start": 0.0, "timeline_duration": 1.0, "generator": "hyperframes", "text": "MEET IT"}]}]
        validate(ir, "ir")
        self.assertEqual(ir["schema_version"], "0.5.0")
        overlay, title, caption = (t["clips"][0] for t in ir["tracks"][1:])
        self.assertEqual(overlay, composition)
        self.assertEqual(title, {"id": "clip1", "timeline_start": 0.0, "timeline_duration": 2.0, "generator": "type",
                                 "style": "frameflow", "text": "Hook", "generator_params": {"layout": "title"}})
        self.assertEqual((caption["generator"], caption["style"], caption["source"]),
                         ("type", "frameflow", "C:/graphics/words.mov"))

    def test_a_0_4_0_project_moves_up_unchanged(self):
        ir = copy.deepcopy(VALID_IR)
        ir["schema_version"] = "0.4.0"
        ir["tracks"].append({"id": "Overlay", "type": "graphics", "clips": [
            {"id": "clip1", "timeline_start": 0.0, "timeline_duration": 2.0, "generator": "hyperframes",
             "generator_params": {}}]})
        before = copy.deepcopy(ir)
        validate(ir, "ir")
        self.assertEqual(ir, {**before, "schema_version": "0.5.0"})

    def test_a_transition_over_a_cut_is_valid(self):
        ir = copy.deepcopy(VALID_IR)
        ir["schema_version"] = "0.5.0"
        ir["tracks"].append({"id": "Transitions", "type": "transitions", "clips": [
            {"id": "clip1", "timeline_start": 1.0, "timeline_duration": 0.4, "generator": "transition",
             "generator_params": {"style": "whip-left"}}]})
        validate(ir, "ir")


class TestMoves(unittest.TestCase):
    """Keyframed size and speed, in source seconds like every IR keyframe."""

    def ramped(self, duration: float) -> dict:
        ir = copy.deepcopy(VALID_IR)
        ir["tracks"][0]["clips"] = [{
            "id": "clip1", "source": "C:/media/example.mp4", "source_in": 0.0, "source_out": 4.0,
            "timeline_start": 0.0, "timeline_duration": duration,
            "transform": {"fill": True, "scale": [{"at": 1.0, "value": 1.0},
                                                  {"at": 1.04, "value": 1.15, "curve": "hold"}]},
            "speed": [{"at": 0.0, "value": 2.0, "curve": "hold"}]}]
        return ir

    def test_keyframed_scale_and_speed_validate(self):
        validate(self.ramped(2.0), "ir")

    def test_a_ramped_clip_whose_length_disagrees_with_its_speed_is_refused(self):
        with self.assertRaises(ValidationError) as cm:
            validate(self.ramped(4.0), "ir")
        self.assertIn("clip1", str(cm.exception))
        self.assertIn("its speed", str(cm.exception))

    def test_a_speed_outside_a_quarter_to_four_times_is_refused(self):
        ir = self.ramped(0.5)
        ir["tracks"][0]["clips"][0]["speed"][0]["value"] = 8.0
        with self.assertRaises(ValidationError):
            validate(ir, "ir")

    def test_a_0_2_0_ir_migrates_to_0_5_0(self):
        ir = copy.deepcopy(VALID_IR)
        ir["schema_version"] = "0.2.0"
        validate(ir, "ir")
        self.assertEqual(ir["schema_version"], "0.5.0")

    def test_a_0_2_0_sidecar_migrates_and_edit_still_reads_it(self):
        import json
        import shutil
        import tempfile
        from pathlib import Path
        from project.parse_osp import parse_osp
        from project.sidecar import write_sidecar
        saved = Path(__file__).resolve().parent.parent / "examples" / "openshot-saved.osp"
        with tempfile.TemporaryDirectory() as tmp:
            osp = Path(tmp) / "p.osp"
            shutil.copy(saved, osp)
            before = parse_osp(osp)
            old = json.loads(json.dumps(before))
            old["schema_version"] = "0.2.0"
            write_sidecar(osp, old)
            after = parse_osp(osp)
        self.assertEqual(after["schema_version"], "0.5.0")
        self.assertEqual({**after, "project": {**after["project"], "name": None}},
                         {**before, "project": {**before["project"], "name": None}})


class TestEditPlanSchema(unittest.TestCase):
    def test_valid_edit_plan_passes(self):
        validate(VALID_EDIT_PLAN, "edit_plan")

    def test_decision_without_reason_fails(self):
        plan = copy.deepcopy(VALID_EDIT_PLAN)
        del plan["decisions"][0]["reason"]
        with self.assertRaises(ValidationError):
            validate(plan, "edit_plan")

    def test_invalid_action_fails(self):
        plan = copy.deepcopy(VALID_EDIT_PLAN)
        plan["decisions"][0]["action"] = "trim"
        with self.assertRaises(ValidationError):
            validate(plan, "edit_plan")

    def test_confidence_is_optional(self):
        """Absent means high, so every plan written before the field existed stays valid."""
        self.assertNotIn("confidence", VALID_EDIT_PLAN["decisions"][0])
        validate(VALID_EDIT_PLAN, "edit_plan")

    def test_a_decision_can_be_marked_low_confidence(self):
        plan = copy.deepcopy(VALID_EDIT_PLAN)
        plan["decisions"][0]["confidence"] = "low"
        validate(plan, "edit_plan")

    def test_an_uncertain_removal_is_expressible(self):
        """The case a third `uncertain` action could not represent: a cut the
        editor doubted. It is the one the creator most needs flagged, because
        the material is gone from the timeline and cannot be noticed."""
        plan = copy.deepcopy(VALID_EDIT_PLAN)
        removal = next(d for d in plan["decisions"] if d["action"] == "remove")
        removal["confidence"] = "low"
        validate(plan, "edit_plan")

    def test_invalid_confidence_fails(self):
        plan = copy.deepcopy(VALID_EDIT_PLAN)
        plan["decisions"][0]["confidence"] = "maybe"
        with self.assertRaises(ValidationError):
            validate(plan, "edit_plan")


class TestTranscriptSchema(unittest.TestCase):
    def test_extra_whisper_fields_are_allowed(self):
        """Transcripts come from third-party ASR; unknown fields must not be fatal."""
        transcript = {
            "source": "C:/media/example.mp4",
            "duration_seconds": 25.7,
            "language": "en",
            "segments": [
                {"id": 0, "start": 0.0, "end": 4.5, "text": "hello", "tokens": [1, 2, 3]}
            ],
        }
        validate(transcript, "transcript")

    def test_segment_missing_text_fails(self):
        transcript = {
            "source": "C:/media/example.mp4",
            "duration_seconds": 25.7,
            "segments": [{"start": 0.0, "end": 4.5}],
        }
        with self.assertRaises(ValidationError):
            validate(transcript, "transcript")


if __name__ == "__main__":
    unittest.main()
