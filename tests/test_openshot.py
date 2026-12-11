#!/usr/bin/env python3
"""The OpenShot bridge: IR -> .osp -> IR, checked against a project OpenShot saved.

examples/openshot-saved.osp was made by hand in OpenShot 4.0.1: two clips with a
gap on Track 1, one clip on Track 2, and a transparent caption on Track 3. Tests
that compile need the media (not committed) and OpenShot's profile files, and
skip themselves without them.

Run with: python -m unittest discover tests
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from project.parse_mlt import quantize_ir
from project.media import _find_tool
from project.parse_osp import ParseError, parse_osp

REPO_ROOT = Path(__file__).resolve().parent.parent
OPENSHOT_SAVED = REPO_ROOT / "examples" / "openshot-saved.osp"
MEDIA = REPO_ROOT / "media"
NORMALIZED_MEDIA = MEDIA / "meet-recording-cfr30.mp4"
CAPTION_MEDIA = MEDIA / "caption.mov"
SECOND_MEDIA = MEDIA / "synthetic-talk.mp4"

# What OpenShot sets per clip; everything else on a clip is a default.
PER_CLIP = {"id", "layer", "position", "start", "end", "file_id", "title", "image",
            "reader", "duration"}


def _have_profiles() -> bool:
    from project.openshot_template import profile_dirs
    return bool(profile_dirs())


def _ir(tracks: list[dict]) -> dict:
    return {"schema_version": "0.2.0",
            "project": {"name": "p", "width": 1920, "height": 1080, "fps": 30,
                        "source_frame_rate_mode": "cfr"},
            "tracks": tracks}


def _clip(clip_id: str, source: Path, source_in: float, timeline_start: float,
          duration: float) -> dict:
    return {"id": clip_id, "source": source.as_posix(), "source_in": source_in,
            "source_out": source_in + duration, "timeline_start": timeline_start,
            "timeline_duration": duration}


class TestTemplateMatchesOpenShot(unittest.TestCase):
    """The conventions the compiler writes are the ones OpenShot wrote."""

    def setUp(self):
        self.saved = json.loads(OPENSHOT_SAVED.read_text(encoding="utf-8"))

    def test_clip_defaults_are_what_openshot_gives_an_untouched_clip(self):
        from project.openshot_template import CLIP_DEFAULTS
        for clip in self.saved["clips"]:
            defaults = {k: v for k, v in clip.items() if k not in PER_CLIP}
            self.assertEqual(defaults, CLIP_DEFAULTS, f"clip {clip['id']}")

    def test_declared_version_is_the_one_the_defaults_came_from(self):
        from project.openshot_template import OPENSHOT_VERSION
        self.assertEqual(self.saved["version"], OPENSHOT_VERSION)

    def test_layer_numbering(self):
        from project.openshot_template import layer
        self.assertEqual([l["number"] for l in self.saved["layers"]],
                         [layer(i, "")["number"] for i in range(5)])


class TestParseOpenShotSave(unittest.TestCase):
    def setUp(self):
        self.ir = parse_osp(OPENSHOT_SAVED)

    def timeline(self, track: dict) -> list[tuple]:
        return [(c["timeline_start"], c["source_in"], c["source_out"], Path(c["source"]).name)
                for c in track["clips"]]

    def test_profile(self):
        project = self.ir["project"]
        self.assertEqual((project["width"], project["height"], project["fps"]), (1920, 1080, 30))

    def test_every_layer_is_a_track_named_as_openshot_shows_it(self):
        self.assertEqual([t["id"] for t in self.ir["tracks"]],
                         ["Track 1", "Track 2", "Track 3", "Track 4", "Track 5"])

    def test_two_clips_with_a_gap_on_track_1(self):
        self.assertEqual(self.timeline(self.ir["tracks"][0]), [
            (0.0, 2.0, 6.0, "meet-recording-cfr30.mp4"),
            (8.0, 10.0, 14.0, "meet-recording-cfr30.mp4"),
        ])

    def test_upper_tracks(self):
        self.assertEqual(self.timeline(self.ir["tracks"][1]),
                         [(1.0, 16.0, 20.0, "meet-recording-cfr30.mp4")])
        self.assertEqual(self.timeline(self.ir["tracks"][2]), [(2.0, 0.0, 4.0, "caption.mov")])
        self.assertEqual(self.ir["tracks"][3]["clips"], [])

    def test_relative_media_paths_resolve_against_the_project_folder(self):
        source = Path(self.ir["tracks"][0]["clips"][0]["source"])
        self.assertTrue(source.is_absolute())
        self.assertEqual(source, NORMALIZED_MEDIA.resolve())

    def test_no_provenance_without_a_sidecar(self):
        self.assertEqual(self.ir["project"]["source_frame_rate_mode"], "cfr")

    def test_one_of_openshots_own_luts_is_read_from_its_colors_folder(self):
        """OpenShot saves the path of a LUT it ships with as @colors/..."""
        from project import openshot_build
        from project.openshot_template import COLOR_MAP
        if openshot_build.install_dir() is None:
            self.skipTest("OpenShot is not installed")
        data = json.loads(OPENSHOT_SAVED.read_text(encoding="utf-8"))
        data["clips"][0]["effects"].append(
            {**COLOR_MAP, "id": "E1", "lut_path": "@colors/cinematic_&_blockbuster/warm_cinema.cube"})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.osp"
            path.write_text(json.dumps(data), encoding="utf-8")
            graded = [c for t in parse_osp(path)["tracks"] for c in t["clips"] if "effects" in c]
        lut = Path(graded[0]["effects"][0]["params"]["path"])
        self.assertEqual(lut, openshot_build.install_dir() / "colors" / "cinematic_&_blockbuster" / "warm_cinema.cube")
        self.assertTrue(lut.is_file())

    def _broken(self, change) -> Path:
        data = json.loads(OPENSHOT_SAVED.read_text(encoding="utf-8"))
        change(data)
        path = Path(self.tmp.name) / "broken.osp"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_a_clip_on_an_undeclared_layer_is_an_error(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path = self._broken(lambda d: d["clips"][0].update(layer=9_000_000))
        with self.assertRaises(ParseError):
            parse_osp(path)

    def test_a_clip_with_no_media_path_is_an_error(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path = self._broken(lambda d: d["clips"][0]["reader"].pop("path"))
        with self.assertRaises(ParseError):
            parse_osp(path)


class TestRoundTrip(unittest.TestCase):
    def setUp(self):
        if not (NORMALIZED_MEDIA.exists() and CAPTION_MEDIA.exists()):
            self.skipTest("media not present")
        if not _have_profiles():
            self.skipTest("OpenShot's profiles not found; is OpenShot installed?")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def compile_and_parse(self, ir: dict, name: str = "p") -> dict:
        from project.compile_osp import compile_file
        ir_path = Path(self.tmp.name) / f"{name}.ir.json"
        ir_path.write_text(json.dumps(ir), encoding="utf-8")
        return parse_osp(compile_file(ir_path, Path(self.tmp.name) / f"{name}.osp"))

    def test_the_openshot_save_round_trips(self):
        """Read OpenShot's project, write it back out, read that: same timeline."""
        original = parse_osp(OPENSHOT_SAVED)
        self.assertEqual(quantize_ir(original), quantize_ir(self.compile_and_parse(original)))

    def test_two_sources_on_two_tracks_round_trip(self):
        if not SECOND_MEDIA.exists():
            self.skipTest("second media file not present")
        ir = _ir([
            {"id": "V1", "type": "video", "clips": [
                _clip("clip1", NORMALIZED_MEDIA, 0.0, 0.0, 4.0),
                _clip("clip2", NORMALIZED_MEDIA, 6.0, 6.0, 4.0)]},
            {"id": "V2", "type": "broll", "clips": [_clip("clip1", SECOND_MEDIA, 1.0, 2.0, 2.0)]},
        ])
        parsed = self.compile_and_parse(ir)
        self.assertEqual(quantize_ir(ir), quantize_ir(parsed))
        self.assertEqual([t["id"] for t in parsed["tracks"]], ["V1", "V2"])

    def test_fades_opacity_and_volume_round_trip(self):
        clip = _clip("clip1", NORMALIZED_MEDIA, 2.0, 0.0, 4.0)
        clip.update(opacity=0.5, volume_db=-6.0, fade_in={"picture": 1.0, "sound": 1.0},
                    fade_out={"sound": 3.0})
        parsed = self.compile_and_parse(_ir([{"id": "V1", "type": "video", "clips": [clip]}]))
        back = parsed["tracks"][0]["clips"][0]
        self.assertEqual({k: back.get(k) for k in ("opacity", "fade_in", "fade_out")},
                         {"opacity": 0.5, "fade_in": {"picture": 1.0, "sound": 1.0},
                          "fade_out": {"sound": 3.0}})
        self.assertAlmostEqual(back["volume_db"], -6.0, places=5)

    def test_a_crop_to_vertical_round_trips(self):
        """A landscape recording filling a 9:16 frame: held still, and panned over keyframes."""
        still = _clip("clip1", NORMALIZED_MEDIA, 0.0, 0.0, 2.0)
        still["transform"] = {"fill": True, "position": {"x": 0.1}}
        panned = _clip("clip2", NORMALIZED_MEDIA, 4.0, 2.0, 2.0)
        panned["transform"] = {"fill": True, "position": {"x": [
            {"at": 4.0, "value": 0.0}, {"at": 5.0, "value": -0.2, "curve": "linear"},
            {"at": 5.5, "value": 0.1, "curve": "hold"}]}}
        ir = _ir([{"id": "V1", "type": "video", "clips": [still, panned]}])
        ir["project"].update(width=1080, height=1920)
        parsed = self.compile_and_parse(ir)
        self.assertEqual([c["transform"] for c in parsed["tracks"][0]["clips"]],
                         [still["transform"], panned["transform"]])

    def test_a_face_in_the_corner_round_trips(self):
        """A recording made a quarter of its size and moved into the corner, as over a screen recording."""
        face = _clip("clip1", NORMALIZED_MEDIA, 0.0, 0.0, 2.0)
        face["transform"] = {"scale": 0.25, "position": {"x": 0.35, "y": 0.330556}}
        parsed = self.compile_and_parse(_ir([{"id": "V1", "type": "video", "clips": [face]}]))
        self.assertEqual(parsed["tracks"][0]["clips"][0]["transform"], face["transform"])

    def test_a_look_round_trips(self):
        """Graded through a LUT at 80%, and switched off on the second clip: OpenShot's None."""
        graded = _clip("clip1", NORMALIZED_MEDIA, 0.0, 0.0, 2.0)
        graded["effects"] = [{"type": "lut", "params": {
            "path": (Path(self.tmp.name).resolve() / "warm.cube").as_posix(), "intensity": 0.8}}]
        off = _clip("clip2", NORMALIZED_MEDIA, 4.0, 2.0, 2.0)
        off["effects"] = [{"type": "lut", "params": {"path": ""}}]
        parsed = self.compile_and_parse(_ir([{"id": "V1", "type": "video", "clips": [graded, off]}]))
        self.assertEqual([c["effects"] for c in parsed["tracks"][0]["clips"]],
                         [graded["effects"], off["effects"]])

    def test_the_sidecar_restores_what_openshot_cannot_hold(self):
        ir = _ir([{"id": "V1", "type": "broll",
                   "clips": [_clip("clip1", NORMALIZED_MEDIA, 0.0, 0.0, 2.0)]}])
        ir["project"]["source_frame_rate_mode"] = "normalized_from_vfr"
        parsed = self.compile_and_parse(ir)
        self.assertEqual(parsed["tracks"][0]["type"], "broll")
        self.assertEqual(parsed["project"]["source_frame_rate_mode"], "normalized_from_vfr")


class TestCompiledProject(unittest.TestCase):
    """What the compiler writes, beyond what the parser reads back."""

    def setUp(self):
        if not NORMALIZED_MEDIA.exists():
            self.skipTest("media not present")
        if not _have_profiles():
            self.skipTest("OpenShot's profiles not found; is OpenShot installed?")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def compile(self, ir: dict) -> dict:
        from project.compile_osp import build_osp
        return build_osp(ir, Path(self.tmp.name))

    def test_names_the_profile_openshot_has_for_these_settings(self):
        """An unknown name would open as HD 720p 30 fps."""
        osp = self.compile(_ir([{"id": "V1", "type": "video",
                                 "clips": [_clip("c1", NORMALIZED_MEDIA, 0.0, 0.0, 2.0)]}]))
        self.assertEqual(osp["profile"], "FHD 1080p 30 fps")

    def test_a_size_openshot_has_no_profile_for_is_refused(self):
        from project.openshot_template import ProfileError
        ir = _ir([{"id": "V1", "type": "video",
                   "clips": [_clip("c1", NORMALIZED_MEDIA, 0.0, 0.0, 2.0)]}])
        ir["project"].update(width=1366, height=768)
        with self.assertRaises(ProfileError):
            self.compile(ir)

    def test_clips_from_one_file_share_one_file_entry(self):
        osp = self.compile(_ir([{"id": "V1", "type": "video", "clips": [
            _clip("c1", NORMALIZED_MEDIA, 0.0, 0.0, 2.0),
            _clip("c2", NORMALIZED_MEDIA, 5.0, 2.0, 2.0)]}]))
        self.assertEqual(len(osp["files"]), 1)
        self.assertEqual({c["file_id"] for c in osp["clips"]}, {osp["files"][0]["id"]})

    def test_media_inside_the_project_folder_is_referenced_relatively(self):
        """As OpenShot writes it, so the folder can move."""
        root = Path(self.tmp.name)
        (root / "media").mkdir()
        shutil.copy(NORMALIZED_MEDIA, root / "media" / "clip.mp4")
        osp = self.compile(_ir([{"id": "V1", "type": "video",
                                 "clips": [_clip("c1", root / "media" / "clip.mp4", 0.0, 0.0, 2.0)]}]))
        self.assertEqual(osp["files"][0]["path"], "media/clip.mp4")
        self.assertEqual(osp["clips"][0]["reader"]["path"], "media/clip.mp4")

    def test_a_fade_in_is_written_as_openshots_fade_menu_writes_it(self):
        """Fade In (Fast) on a clip from 5s at 30 fps: source frames 151 to 181, Bezier."""
        from project.openshot_template import keyframe
        clip = _clip("c1", NORMALIZED_MEDIA, 5.0, 0.0, 2.0)
        clip["fade_in"] = {"picture": 1.0, "sound": 1.0}
        written = self.compile(_ir([{"id": "V1", "type": "video", "clips": [clip]}]))["clips"][0]
        fade = {"Points": keyframe(0.0, x=151.0)["Points"] + keyframe(1.0, x=181.0)["Points"]}
        self.assertEqual(written["alpha"], fade)
        self.assertEqual(written["volume"], fade)

    def test_a_look_is_openshots_color_map_effect(self):
        """With its LUT referenced relatively, as OpenShot saves it."""
        from project.openshot_template import COLOR_MAP, keyframe
        clip = _clip("c1", NORMALIZED_MEDIA, 0.0, 0.0, 2.0)
        clip["effects"] = [{"type": "lut", "params": {
            "path": (Path(self.tmp.name) / "looks" / "warm.cube").as_posix(), "intensity": 0.8}}]
        written = self.compile(_ir([{"id": "V1", "type": "video", "clips": [clip]}]))["clips"][0]
        self.assertEqual(written["effects"], [{**COLOR_MAP, "id": "FFCLIP0001E1",
                                               "lut_path": "looks/warm.cube", "intensity": keyframe(0.8)}])

    def test_a_clip_past_the_end_of_its_source_is_refused(self):
        with self.assertRaises(ValueError):
            self.compile(_ir([{"id": "V1", "type": "video",
                               "clips": [_clip("c1", NORMALIZED_MEDIA, 20.0, 0.0, 10.0)]}]))


class TestUnsupportedContent(unittest.TestCase):
    """What an edit that regenerates the project would lose. Each case starts
    from the project OpenShot saved and adds one thing a creator might."""

    def setUp(self):
        self.data = json.loads(OPENSHOT_SAVED.read_text(encoding="utf-8"))
        self.track1 = sorted((c for c in self.data["clips"] if c["layer"] == 1_000_000),
                             key=lambda c: c["position"])

    def found(self) -> list[str]:
        from project.parse_osp import unsupported_content
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.osp"
            path.write_text(json.dumps(self.data), encoding="utf-8")
            return unsupported_content(path)

    def test_a_real_save_loses_nothing(self):
        self.assertEqual(self.found(), [])

    def test_a_reverse_is_reported_not_dropped(self):
        from project.openshot_template import keyframe
        self.track1[0]["time"] = {"Points": [{**keyframe(91.0, x=1.0)["Points"][0], "interpolation": 1},
                                             {**keyframe(1.0, x=91.0)["Points"][0], "interpolation": 1}]}
        self.assertTrue(any("reverse or freeze" in f for f in self.found()), self.found())

    def test_a_freeze_is_reported_not_dropped(self):
        from project.openshot_template import keyframe
        self.track1[0]["time"] = {"Points": [{**keyframe(1.0, x=1.0)["Points"][0], "interpolation": 1},
                                             {**keyframe(31.0, x=31.0)["Points"][0], "interpolation": 1},
                                             {**keyframe(31.0, x=41.0)["Points"][0], "interpolation": 1},
                                             {**keyframe(81.0, x=91.0)["Points"][0], "interpolation": 1}]}
        self.assertTrue(any("reverse or freeze" in f for f in self.found()), self.found())

    def test_a_hand_drawn_speed_curve_is_reported(self):
        from project.openshot_template import keyframe
        self.track1[0]["time"] = {"Points": [keyframe(1.0, x=1.0)["Points"][0], keyframe(181.0, x=91.0)["Points"][0]]}
        self.assertTrue(any("hand-drawn speed curve" in f for f in self.found()), self.found())

    def test_openshots_fades_and_levels_are_carried_not_named(self):
        """Fade In and Out on clip 2 (source 10-14s), at half volume."""
        from project.openshot_template import keyframe
        self.track1[1]["alpha"] = {"Points": keyframe(0.0, x=301)["Points"] + keyframe(1.0, x=331)["Points"]
                                   + keyframe(1.0, x=391)["Points"] + keyframe(0.0, x=421)["Points"]}
        self.track1[1]["volume"] = keyframe(0.5)
        self.assertEqual(self.found(), [])

    def test_a_hand_drawn_curve_is_named_with_its_clip(self):
        """A dip in the middle of clip 2 is not a fade the IR can hold."""
        from project.openshot_template import keyframe
        self.track1[1]["alpha"] = {"Points": keyframe(1.0, x=301)["Points"] + keyframe(0.2, x=350)["Points"]
                                   + keyframe(1.0, x=400)["Points"]}
        self.assertEqual(self.found(), ["changed alpha on clip 2 on Track 1"])

    def test_a_speed_change_and_a_rotation_are_named_together(self):
        from project.openshot_template import keyframe
        self.track1[0]["time"] = {"Points": keyframe(1, x=1)["Points"] + keyframe(60, x=30)["Points"]}
        self.track1[0]["rotation"] = keyframe(15.0)
        self.assertEqual(self.found(), ["a hand-drawn speed curve on clip 1 on Track 1",
                                        "changed rotation on clip 1 on Track 1"])

    def test_a_picture_made_smaller_and_moved_by_hand_is_carried(self):
        """A face resized and dragged in OpenShot, keeping its shape."""
        from project.openshot_template import keyframe
        self.track1[0].update(scale_x=keyframe(0.3), scale_y=keyframe(0.3), location_x=keyframe(0.5),
                              location_y=keyframe(0.4))
        self.assertEqual(self.found(), [])

    def test_a_picture_stretched_out_of_shape_is_named(self):
        from project.openshot_template import keyframe
        self.track1[0].update(scale_x=keyframe(0.3), scale_y=keyframe(0.4))
        self.assertEqual(self.found(), ["changed scale x, scale y on clip 1 on Track 1"])

    def test_a_crop_moved_by_hand_is_carried(self):
        """Filling the frame, then moving it at frame 90: OpenShot adds a linear point there."""
        from project.openshot_template import keyframe
        self.track1[0]["scale"] = 0
        self.track1[0]["location_x"] = {"Points": keyframe(0.0)["Points"] + [
            {"co": {"X": 90, "Y": 0.05}, "interpolation": 1}]}
        self.assertEqual(self.found(), [])

    def test_a_crop_curve_shaped_by_hand_is_named(self):
        from project.openshot_template import keyframe
        self.track1[0]["scale"] = 0
        bent = keyframe(0.05, x=90)["Points"][0]
        bent["handle_left"] = {"X": 0.1, "Y": 0.9}
        self.track1[0]["location_x"] = {"Points": keyframe(0.0)["Points"] + [bent]}
        self.assertEqual(self.found(), ["changed location x, scale on clip 1 on Track 1"])

    def test_an_effect_on_a_clip(self):
        self.track1[0]["effects"].append({"class_name": "Brightness", "id": "E1"})
        self.assertEqual(self.found(), ["the Brightness effect on clip 1 on Track 1"])

    def test_a_look_is_carried_not_named(self):
        """Color Map / Lookup, its LUT and its intensity chosen: what Frameflow writes for a look."""
        from project.openshot_template import COLOR_MAP, keyframe
        self.track1[0]["effects"].append({**COLOR_MAP, "id": "E1", "lut_path": "looks/warm.cube",
                                          "intensity": keyframe(0.5)})
        self.assertEqual(self.found(), [])

    def test_a_look_changed_beyond_its_lut_and_intensity_is_named(self):
        """Its red turned down; and its intensity set at frame 90, where OpenShot adds a point."""
        from project.openshot_template import COLOR_MAP, keyframe
        self.track1[0]["effects"].append({**COLOR_MAP, "id": "E1", "intensity_r": keyframe(0.5)})
        self.track1[1]["effects"].append({**COLOR_MAP, "id": "E2", "intensity": {"Points": keyframe(1.0)["Points"] + [
            {"co": {"X": 90, "Y": 0.0}, "interpolation": 1}]}})
        self.assertEqual(self.found(), ["the ColorMap effect on clip 1 on Track 1",
                                        "the ColorMap effect on clip 2 on Track 1"])

    def test_a_title_or_image_clip(self):
        self.track1[0]["reader"]["type"] = "QtImageReader"
        self.assertEqual(self.found(), ["a clip of type QtImageReader, clip 1 on Track 1"])

    def test_a_transition(self):
        self.data["effects"].append({"class_name": "Mask", "layer": 2_000_000, "id": "T1"})
        self.assertEqual(self.found(), ["a Mask transition on Track 2"])

    def test_a_locked_track_and_a_marker(self):
        self.data["layers"][2]["lock"] = True
        self.data["markers"].append({"id": "M1", "position": 3.0})
        self.assertEqual(self.found(), ["track Track 3 is locked", "1 marker(s) on the timeline"])

    def test_a_file_in_project_files_that_is_not_on_the_timeline(self):
        self.data["files"].append({**self.data["files"][0], "id": "UNUSED0001"})
        self.assertEqual(self.found(), ["1 file(s) in Project Files that are not on the timeline"])


class TestHearingAnOpenShotProject(unittest.TestCase):
    """An OpenShot save, read back, heard through Frameflow's own renderer."""

    def setUp(self):
        if not (NORMALIZED_MEDIA.exists() and CAPTION_MEDIA.exists()):
            self.skipTest("media not present")

    def test_an_openshot_save_s_main_track_is_heard(self):
        """Track 1 is 0-4s and 8-12s: twelve seconds long, silent in between."""
        import subprocess
        from project import render
        from project.media import _find_tool
        from project.reconcile import main_track
        ir = parse_osp(OPENSHOT_SAVED)
        with tempfile.TemporaryDirectory() as tmp:
            wav = render.sound(ir, Path(tmp) / "main.wav", track=main_track(ir)["id"], rate=16000, mono=True)
            probe = subprocess.run(
                [_find_tool("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                 "-of", "csv=p=0", str(wav)], capture_output=True, text=True)
            gap = subprocess.run(
                [_find_tool("ffmpeg"), "-nostats", "-ss", "4.0", "-t", "4.0", "-i", str(wav),
                 "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
        self.assertAlmostEqual(float(probe.stdout), 12.0, places=2)
        loudest = float(gap.stderr.split("max_volume:")[1].split("dB")[0])
        self.assertLess(loudest, -80.0)


class TestEditors(unittest.TestCase):
    def test_openshot_is_the_default(self):
        from project.editors import DEFAULT, EDITORS
        self.assertEqual(EDITORS[DEFAULT].suffix, ".osp")

    def test_a_project_s_suffix_says_which_editor_it_belongs_to(self):
        from project.editors import editor_for
        self.assertEqual(editor_for("a/b.osp").name, "OpenShot")
        self.assertEqual(editor_for("a/b.MLT").name, "Shotcut")
        with self.assertRaises(ValueError):
            editor_for("a/b.kdenlive")


class TestCompilerRefusals(unittest.TestCase):
    """What the compiler will not guess at, and says so - before probing any media."""

    def test_a_caption_clip_with_no_source_is_refused_by_name(self):
        from project.compile_osp import build_osp
        ir = _ir([{"id": "C1", "type": "captions", "clips": [
            {"id": "caption7", "text": "hello", "timeline_start": 0.0, "timeline_duration": 1.0}]}])
        with self.assertRaises(NotImplementedError) as cm:
            build_osp(ir, Path("."))
        self.assertIn("caption7", str(cm.exception))

    def test_a_project_with_no_clips_anywhere_is_an_error(self):
        from project.compile_osp import build_osp
        with self.assertRaises(ValueError):
            build_osp(_ir([{"id": "V1", "type": "video", "clips": []}]), Path("."))


class TestAudioTrack(unittest.TestCase):
    """A voice on its own track, heard through OpenShot's own engine."""

    def setUp(self):
        if not NORMALIZED_MEDIA.exists():
            self.skipTest("media not present")
        if not _have_profiles():
            self.skipTest("OpenShot's profiles not found; is OpenShot installed?")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        # Two seconds of tone, standing in for a voiceover.
        self.voice = self.root / "voice.wav"
        subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=2", str(self.voice)], check=True)

    def project(self):
        video = _clip("clip1", NORMALIZED_MEDIA, 0.0, 0.0, 4.0)
        video["volume_db"] = -60.0
        voice = {"id": "clip1", "source": self.voice.as_posix(), "source_in": 0.0, "source_out": 2.0,
                 "timeline_start": 1.0, "timeline_duration": 2.0, "volume_db": -6.0}
        return _ir([{"id": "V1", "type": "video", "clips": [video]},
                    {"id": "Voice", "type": "audio", "clips": [voice]}])

    def test_an_audio_track_round_trips(self):
        from project.compile_osp import compile_file
        ir_path = self.root / "p.ir.json"
        ir_path.write_text(json.dumps(self.project()), encoding="utf-8")
        parsed = parse_osp(compile_file(ir_path, self.root / "p.osp"))
        self.assertEqual([(t["id"], t["type"]) for t in parsed["tracks"]], [("V1", "video"), ("Voice", "audio")])
        voice = parsed["tracks"][1]["clips"][0]
        self.assertEqual((voice["timeline_start"], voice["timeline_duration"]), (1.0, 2.0))
        self.assertAlmostEqual(voice["volume_db"], -6.0, places=4)
        osp = json.loads((self.root / "p.osp").read_text(encoding="utf-8"))
        self.assertEqual({f["media_type"] for f in osp["files"]}, {"video", "audio"})

    def test_a_sound_files_picture_is_not_drawn(self):
        """An MP3's cover art is a video stream to OpenShot, drawn over the video unless the clip's
        own video is off; the picture's clip stays automatic."""
        from project.compile_osp import build_osp
        from project.openshot_template import keyframe
        video, voice = build_osp(self.project(), self.root)["clips"]
        self.assertEqual(voice["has_video"], keyframe(0.0))
        self.assertEqual(video["has_video"], keyframe(-1.0))

    def test_a_sound_files_picture_turned_off_is_not_a_change_by_hand(self):
        from project.compile_osp import compile_file
        from project.parse_osp import unsupported_content
        ir_path = self.root / "p.ir.json"
        ir_path.write_text(json.dumps(self.project()), encoding="utf-8")
        self.assertEqual(unsupported_content(compile_file(ir_path, self.root / "p.osp")), [])

    def test_openshots_engine_plays_the_voice(self):
        from project import openshot_build
        from project.compile_osp import compile_file
        if openshot_build.install_dir() is None:
            self.skipTest("OpenShot is not installed")
        ir_path = self.root / "p.ir.json"
        ir_path.write_text(json.dumps(self.project()), encoding="utf-8")
        osp = compile_file(ir_path, self.root / "p.osp")
        wav = self.root / "all.wav"
        result = openshot_build.run_script(REPO_ROOT / "project" / "openshot_render.py",
                                           str(osp), str(wav), cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        # The tone plays from 1s to 3s and nowhere else. The footage is turned down
        # to -60 dB so its own sound cannot pass for the tone.
        def tone(start):
            r = subprocess.run([_find_tool("ffmpeg"), "-nostats", "-ss", str(start), "-t", "0.8", "-i", str(wav),
                                "-af", "bandpass=f=440:width_type=q:w=30,volumedetect", "-f", "null", "-"],
                               capture_output=True, text=True)
            return float(r.stderr.split("max_volume:")[1].split("dB")[0])
        self.assertGreater(tone(1.5), -35)
        self.assertLess(tone(3.2), -60)


class TestMovesCompiled(unittest.TestCase):
    """Punches, pushes and ramps as OpenShot's own keyframes, read from the project JSON."""

    def setUp(self):
        if not NORMALIZED_MEDIA.exists():
            self.skipTest("media not present")
        if not _have_profiles():
            self.skipTest("OpenShot's profiles not found; is OpenShot installed?")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def compiled(self, clip: dict, width: int = 1920, height: int = 1080) -> dict:
        from project.compile_osp import build_osp
        ir = _ir([{"id": "V1", "type": "video", "clips": [clip]}])
        ir["project"].update(width=width, height=height)
        return build_osp(ir, Path(self.tmp.name))["clips"][0]

    @staticmethod
    def points(curve: dict) -> list[tuple[float, float]]:
        return [(p["co"]["X"], p["co"]["Y"]) for p in curve["Points"]]

    def test_a_punch_is_a_held_size_cut(self):
        from project.openshot_template import SCALE_CROP
        clip = _clip("c1", NORMALIZED_MEDIA, 0.0, 0.0, 4.0)
        clip["transform"] = {"fill": True, "scale": [{"at": 1.0, "value": 1.0},
                                                     {"at": 1.0 + 1 / 30, "value": 1.15, "curve": "hold"}]}
        osp = self.compiled(clip)
        self.assertEqual(osp["scale"], SCALE_CROP)
        for axis in ("scale_x", "scale_y"):
            self.assertEqual([(x, round(y, 6)) for x, y in self.points(osp[axis])], [(31, 1.0), (32, 1.15)])

    def test_a_push_is_two_smooth_points(self):
        from project.openshot_template import CURVES
        clip = _clip("c1", NORMALIZED_MEDIA, 0.0, 0.0, 4.0)
        clip["transform"] = {"fill": True, "scale": [{"at": 0.0, "value": 1.0}, {"at": 4.0, "value": 1.1}]}
        osp = self.compiled(clip)
        self.assertEqual([(x, round(y, 6)) for x, y in self.points(osp["scale_x"])], [(1, 1.0), (121, 1.1)])
        self.assertEqual({p["interpolation"] for p in osp["scale_x"]["Points"]}, {CURVES["smooth"]})

    def test_a_punch_keeps_a_reframed_speaker_centred(self):
        from project.openshot_template import location_units
        clip = _clip("c1", NORMALIZED_MEDIA, 0.0, 0.0, 4.0)
        clip["transform"] = {"fill": True, "position": {"x": 0.1},
                             "scale": [{"at": 1.0, "value": 1.0}, {"at": 1.0 + 1 / 30, "value": 1.2, "curve": "hold"}]}
        osp = self.compiled(clip, 1080, 1920)
        before = 0.1 * location_units(1080, 1920, 1920, 1080, True, 1.0)[0]
        after = 0.1 * 1.2 * location_units(1080, 1920, 1920, 1080, True, 1.2)[0]
        self.assertEqual([(x, round(y, 6)) for x, y in self.points(osp["location_x"])],
                         [(31, round(before, 6)), (32, round(after, 6))])

    def test_a_reframe_s_keyframes_and_a_punch_share_their_points(self):
        clip = _clip("c1", NORMALIZED_MEDIA, 0.0, 0.0, 4.0)
        clip["transform"] = {"fill": True,
                             "position": {"x": [{"at": 0.0, "value": 0.0}, {"at": 3.0, "value": 0.2}]},
                             "scale": [{"at": 1.0, "value": 1.0}, {"at": 1.0 + 1 / 30, "value": 1.2, "curve": "hold"}]}
        osp = self.compiled(clip, 1080, 1920)
        self.assertEqual([x for x, _ in self.points(osp["location_x"])], [1, 31, 32, 91])

    def test_a_2x_clip_writes_openshot_s_time_curve(self):
        clip = {**_clip("c1", NORMALIZED_MEDIA, 2.0, 0.0, 2.0), "source_out": 6.0,
                "speed": [{"at": 0.0, "value": 2.0, "curve": "hold"}]}
        osp = self.compiled(clip)
        self.assertEqual((osp["start"], osp["end"]), (2.0, 4.0))
        self.assertEqual(self.points(osp["time"])[0], (61, 61))
        self.assertEqual(self.points(osp["time"])[-1], (121, 181))
        self.assertEqual({p["interpolation"] for p in osp["time"]["Points"]}, {1})       # linear

    def test_a_punch_cancelled_by_hand_reads_as_no_zoom(self):
        clip = _clip("clip1", NORMALIZED_MEDIA, 0.0, 0.0, 4.0)
        clip["transform"] = {"fill": True, "scale": [{"at": 1.0, "value": 1.0},
                                                     {"at": 1.0 + 1 / 30, "value": 1.15, "curve": "hold"}]}
        self.round_trip(clip)
        data = json.loads(self.osp.read_text(encoding="utf-8"))
        for axis in ("scale_x", "scale_y"):
            data["clips"][0][axis]["Points"][1]["co"]["Y"] = 1.0
        self.osp.write_text(json.dumps(data), encoding="utf-8")
        from project.parse_osp import unsupported_content
        self.assertEqual(unsupported_content(self.osp), [])
        back = parse_osp(self.osp, use_sidecar=False)["tracks"][0]["clips"][0]
        self.assertEqual(back["transform"], {"fill": True})

    def test_a_punch_changed_on_one_axis_only_is_reported_not_dropped(self):
        clip = _clip("clip1", NORMALIZED_MEDIA, 0.0, 0.0, 4.0)
        clip["transform"] = {"fill": True, "scale": [{"at": 1.0, "value": 1.0},
                                                     {"at": 1.0 + 1 / 30, "value": 1.15, "curve": "hold"}]}
        self.round_trip(clip)
        data = json.loads(self.osp.read_text(encoding="utf-8"))
        data["clips"][0]["scale_x"]["Points"][1]["co"]["Y"] = 1.3       # a stretch, out of shape
        self.osp.write_text(json.dumps(data), encoding="utf-8")
        from project.parse_osp import unsupported_content
        self.assertTrue(any("scale x" in f for f in unsupported_content(self.osp)))

    def test_a_ramp_s_time_curve_never_runs_faster_than_its_speed(self):
        """Found building the outfit clips: points rounded to whole frames both ways made a 2x ramp
        alternate 3x and 1.5x every tenth of a second, a stutter."""
        from project import motion
        keys = motion.speed_keys({"speed": 2.0, "from": 1.0, "to": 2.0})
        clip = {**_clip("c1", NORMALIZED_MEDIA, 0.5, 0.0, 1.0), "speed": keys,
                "source_out": round(motion.source_after(keys, 0.5, 3.0), 6)}
        clip["timeline_duration"] = round(motion.timeline_seconds(keys, 0.5, clip["source_out"]), 6)
        xy = self.points(self.compiled(clip)["time"])
        slopes = [(y1 - y0) / (x1 - x0) for (x0, y0), (x1, y1) in zip(xy, xy[1:])]
        self.assertLessEqual(max(slopes), 2.0 + 1e-3, slopes)
        self.assertGreaterEqual(min(slopes), 1.0 - 1e-3, slopes)

    def test_a_ramped_clip_s_other_keyframes_sit_in_its_own_span(self):
        clip = {**_clip("c1", NORMALIZED_MEDIA, 2.0, 0.0, 2.0), "source_out": 6.0,
                "speed": [{"at": 0.0, "value": 2.0, "curve": "hold"}],
                "fade_in": {"picture": 0.5},
                "transform": {"position": {"x": [{"at": 2.0, "value": 0.0}, {"at": 4.0, "value": 0.1}]}}}
        osp = self.compiled(clip)
        self.assertEqual([x for x, _ in self.points(osp["location_x"])], [61, 91])
        self.assertTrue(all(61 <= x <= 121 for x, _ in self.points(osp["alpha"])))

    def round_trip(self, clip: dict, width: int = 1920, height: int = 1080) -> dict:
        from project.compile_osp import compile_file
        ir = _ir([{"id": "V1", "type": "video", "clips": [clip]}])
        ir["project"].update(width=width, height=height)
        ir_path = Path(self.tmp.name) / "p.ir.json"
        ir_path.write_text(json.dumps(ir), encoding="utf-8")
        self.osp = compile_file(ir_path, Path(self.tmp.name) / "p.osp")
        return parse_osp(self.osp, use_sidecar=False)["tracks"][0]["clips"][0]

    def test_moves_round_trip(self):
        punch = [{"at": 1.0, "value": 1.0}, {"at": 1.0 + 1 / 30, "value": 1.15, "curve": "hold"}]
        clip = _clip("clip1", NORMALIZED_MEDIA, 0.0, 0.0, 4.0)
        clip["transform"] = {"fill": True, "position": {"x": 0.1}, "scale": punch}
        back = self.round_trip(clip, 1080, 1920)
        self.assertEqual(back["transform"]["position"], {"x": 0.1})
        self.assertEqual([(round(k["at"], 4), round(k["value"], 6), k.get("curve")) for k in back["transform"]["scale"]],
                         [(1.0, 1.0, None), (round(1 + 1 / 30, 4), 1.15, "hold")])
        ramped = {**_clip("clip1", NORMALIZED_MEDIA, 2.0, 0.0, 2.0), "source_out": 6.0,
                  "speed": [{"at": 2.0, "value": 2.0, "curve": "hold"}]}
        back = self.round_trip(ramped)
        self.assertEqual((back["source_in"], back["source_out"], back["timeline_duration"]), (2.0, 6.0, 2.0))
        self.assertEqual(back["speed"], [{"at": 2.0, "value": 2.0, "curve": "hold"}])

    def test_a_hand_changed_punch_size_survives_edit(self):
        clip = _clip("clip1", NORMALIZED_MEDIA, 0.0, 0.0, 4.0)
        clip["transform"] = {"fill": True, "scale": [{"at": 1.0, "value": 1.0},
                                                     {"at": 1.0 + 1 / 30, "value": 1.15, "curve": "hold"}]}
        self.round_trip(clip)
        data = json.loads(self.osp.read_text(encoding="utf-8"))
        for axis in ("scale_x", "scale_y"):
            data["clips"][0][axis]["Points"][1]["co"]["Y"] = 1.3
        self.osp.write_text(json.dumps(data), encoding="utf-8")
        back = parse_osp(self.osp, use_sidecar=False)["tracks"][0]["clips"][0]
        self.assertEqual(round(back["transform"]["scale"][1]["value"], 6), 1.3)


class TestFramingInTheEngine(unittest.TestCase):
    """Where OpenShot's own engine draws a filled, moved clip: a white bar down the
    middle of a 1280x720 recording, in a 1080x1920 frame."""

    # Renders one frame of a project to a PNG, inside OpenShot's Python.
    FRAME = ("import json, sys, openshot\n"
             "p = json.load(open(sys.argv[1], encoding='utf-8'))\n"
             "t = openshot.Timeline(p['width'], p['height'], openshot.Fraction(p['fps']['num'], p['fps']['den']),"
             " p['sample_rate'], p['channels'], p['channel_layout'])\n"
             "t.SetJson(json.dumps(p)); t.Open()\n"
             "t.GetFrame(int(sys.argv[3])).Save(sys.argv[2], 1.0, 'PNG', 100)\n"
             "t.Close()\n")

    def test_a_tenth_of_the_frame_moves_the_picture_108_pixels(self):
        from project import openshot_build
        from project.compile_osp import compile_file
        if not _have_profiles() or openshot_build.install_dir() is None:
            self.skipTest("OpenShot is not installed")
        from PIL import Image       # only for reading the engine's frame
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bar = root / "bar.mp4"
            subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                            "color=black:size=1280x720:rate=30:duration=1,"
                            "drawbox=x=640:y=0:w=20:h=720:color=white:t=fill",
                            "-pix_fmt", "yuv420p", str(bar)], check=True)
            (root / "frame.py").write_text(self.FRAME, encoding="utf-8")
            lefts = []
            for x in (0.0, 0.1):
                clip = _clip("clip1", bar, 0.0, 0.0, 1.0)
                clip["transform"] = {"fill": True, "position": {"x": x}}
                ir = _ir([{"id": "V1", "type": "video", "clips": [clip]}])
                ir["project"].update(width=1080, height=1920)
                (root / "p.ir.json").write_text(json.dumps(ir), encoding="utf-8")
                osp = compile_file(root / "p.ir.json", root / "p.osp")
                result = openshot_build.run_script(root / "frame.py", str(osp), str(root / "f.png"), "15", cwd=root)
                self.assertEqual(result.returncode, 0, result.stderr[-1500:])
                image = Image.open(root / "f.png").convert("L")
                lefts.append(next(x for x in range(image.width) if image.getpixel((x, 960)) > 128))
        # Centred, the bar's left edge is at the frame's middle; moved by 0.1, 108 px right.
        self.assertEqual(lefts, [540, 648])

    def _frames(self, clip: dict, frames: list[int], width: int, height: int):
        """The engine's rendering of a one-clip project at each frame, as greyscale images."""
        from project import openshot_build
        from project.compile_osp import compile_file
        from PIL import Image       # only for reading the engine's frame
        root = Path(self.tmp.name)
        (root / "frame.py").write_text(self.FRAME, encoding="utf-8")
        ir = _ir([{"id": "V1", "type": "video", "clips": [clip]}])
        ir["project"].update(width=width, height=height)
        (root / "p.ir.json").write_text(json.dumps(ir), encoding="utf-8")
        osp = compile_file(root / "p.ir.json", root / "p.osp")
        images = []
        for n in frames:
            result = openshot_build.run_script(root / "frame.py", str(osp), str(root / f"f{n}.png"), str(n), cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr[-1500:])
            images.append(Image.open(root / f"f{n}.png").convert("L"))
        return images

    def _openshot(self):
        from project import openshot_build
        if not _have_profiles() or openshot_build.install_dir() is None:
            self.skipTest("OpenShot is not installed")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_a_2x_ramp_renders_the_frames_its_curve_names(self):
        """Each source frame's brightness is 4 x its number, so a frame says which it is."""
        self._openshot()
        counted = Path(self.tmp.name) / "counted.mp4"
        subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        "nullsrc=size=320x180:rate=30:duration=2,geq=lum='N*4':cb=128:cr=128",
                        "-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", str(counted)], check=True)
        clip = {**_clip("clip1", counted, 0.0, 0.0, 1.0), "source_out": 2.0,
                "speed": [{"at": 0.0, "value": 2.0, "curve": "hold"}]}
        for n, image in zip((5, 10, 20), self._frames(clip, [5, 10, 20], 1920, 1080)):
            shown = (image.getpixel((960, 540)) * 219 / 255 + 16) / 4     # video range back from full
            self.assertAlmostEqual(shown, 2 * n - 2, delta=1.5, msg=f"timeline frame {n}")

    def test_a_punch_keeps_the_window_s_centre_where_the_reframe_put_it(self):
        """A white bar at the centre of the window a 0.1 offset chooses, punched in to 1.3 at 0.5 s."""
        self._openshot()
        bar = Path(self.tmp.name) / "bar.mp4"
        # The window's centre: 640 - 108 / (1920 / 720) = 599.5 source px; the bar spans 590-610.
        subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        "color=black:size=1280x720:rate=30:duration=1,"
                        "drawbox=x=590:y=0:w=20:h=720:color=white:t=fill",
                        "-pix_fmt", "yuv420p", str(bar)], check=True)
        clip = _clip("clip1", bar, 0.0, 0.0, 1.0)
        clip["transform"] = {"fill": True, "position": {"x": 0.1},
                             "scale": [{"at": 0.5, "value": 1.0}, {"at": 0.5 + 1 / 30, "value": 1.3, "curve": "hold"}]}
        for image in self._frames(clip, [8, 24], 1080, 1920):
            lit = [x for x in range(image.width) if image.getpixel((x, 960)) > 128]
            self.assertLess(abs((lit[0] + lit[-1]) / 2 - 540), 1080 * 0.02, msg=(lit[0], lit[-1]))

    def test_a_face_over_a_screen_recording_sits_48_pixels_in_from_the_corner(self):
        """A white 1280x720 picture laid out as the face is, in a 1920x1080 frame."""
        from project import openshot_build
        from project.compile_osp import compile_file
        from project.screen import face_transform
        if not _have_profiles() or openshot_build.install_dir() is None:
            self.skipTest("OpenShot is not installed")
        from PIL import Image       # only for reading the engine's frame
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            face = root / "face.mp4"
            subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                            "color=white:size=1280x720:rate=30:duration=1", "-pix_fmt", "yuv420p", str(face)],
                           check=True)
            (root / "frame.py").write_text(self.FRAME, encoding="utf-8")
            clip = _clip("clip1", face, 0.0, 0.0, 1.0)
            clip["transform"] = face_transform((1280, 720))
            (root / "p.ir.json").write_text(json.dumps(_ir([{"id": "V1", "type": "video", "clips": [clip]}])),
                                            encoding="utf-8")
            osp = compile_file(root / "p.ir.json", root / "p.osp")
            result = openshot_build.run_script(root / "frame.py", str(osp), str(root / "f.png"), "15", cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr[-1500:])
            box = Image.open(root / "f.png").convert("L").point(lambda v: 255 if v > 128 else 0).getbbox()
        # A quarter of the frame, 480x270, ending 48 px from its right and bottom edges.
        for got, want in zip(box, (1392, 762, 1872, 1032)):
            self.assertAlmostEqual(got, want, delta=1)


class TestLookInTheEngine(unittest.TestCase):
    """A look as OpenShot's own engine applies it."""

    def setUp(self):
        from project import openshot_build
        if not _have_profiles() or openshot_build.install_dir() is None:
            self.skipTest("OpenShot is not installed")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_the_effect_is_the_one_openshot_puts_on_a_clip(self):
        """OpenShot adds libopenshot's new effect, with an id of its own."""
        from project import openshot_build
        from project.openshot_template import COLOR_MAP
        root = Path(self.tmp.name)
        (root / "new.py").write_text("import json, sys, openshot\n"
                                     "e = json.loads(openshot.EffectInfo().CreateEffect('ColorMap').Json())\n"
                                     "e.pop('id')\n"
                                     "json.dump(e, open(sys.argv[1], 'w'))\n", encoding="utf-8")
        result = openshot_build.run_script(root / "new.py", str(root / "new.json"))
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        self.assertEqual(json.loads((root / "new.json").read_text()), COLOR_MAP)

    def test_a_lut_grades_the_picture_and_none_switches_it_off(self):
        """A LUT that swaps red and blue, on a red clip."""
        from PIL import Image
        from project import openshot_build
        from project.compile_osp import compile_file
        root = Path(self.tmp.name)
        red = root / "red.mp4"
        subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        "color=c=0xC83214:size=320x180:rate=30:duration=1", "-pix_fmt", "yuv420p", str(red)],
                       check=True)
        # One output colour per input corner, red changing fastest: (r, g, b) -> (b, g, r).
        (root / "swap.cube").write_text("LUT_3D_SIZE 2\n" + "".join(
            f"{b} {g} {r}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1)), encoding="utf-8")
        (root / "frame.py").write_text(TestFramingInTheEngine.FRAME, encoding="utf-8")
        pixels = []
        for lut in ((root / "swap.cube").as_posix(), ""):
            clip = _clip("clip1", red, 0.0, 0.0, 1.0)
            clip["effects"] = [{"type": "lut", "params": {"path": lut}}]
            (root / "p.ir.json").write_text(json.dumps(_ir([{"id": "V1", "type": "video", "clips": [clip]}])),
                                            encoding="utf-8")
            osp = compile_file(root / "p.ir.json", root / "p.osp")
            result = openshot_build.run_script(root / "frame.py", str(osp), str(root / "f.png"), "15", cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr[-1500:])
            pixels.append(Image.open(root / "f.png").convert("RGB").getpixel((960, 540)))
        graded, off = pixels
        self.assertGreater(off[0] - off[2], 150)        # without the look, still red
        for got, want in zip(graded, reversed(off)):
            self.assertAlmostEqual(got, want, delta=2)


if __name__ == "__main__":
    unittest.main()
