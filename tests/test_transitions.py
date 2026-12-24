"""Transitions: the library, drawing one, and the clip made from the two scenes beside a cut."""
import copy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import skia

from project import projects, render
from project.media import _find_tool
from project.transitions import LIBRARY_DIR, TransitionError, clips, draw, library
from test_render import RenderCase, _clip, _ffmpeg, _ir, bar, card, counted, plain

CHILD = draw._child         # tests put a stand-in in its place
TAGS = {"calm", "energetic", "playful", "tech", "cinematic"}
# `ffmpeg -h filter=xfade`, all but `custom`
XFADES = set((
    "fade wipeleft wiperight wipeup wipedown slideleft slideright slideup slidedown circlecrop rectcrop distance "
    "fadeblack fadewhite radial smoothleft smoothright smoothup smoothdown circleopen circleclose vertopen "
    "vertclose horzopen horzclose dissolve pixelize diagtl diagtr diagbl diagbr hlslice hrslice vuslice vdslice "
    "hblur fadegrays wipetl wipetr wipebl wipebr squeezeh squeezev zoomin fadefast fadeslow hlwind hrwind vuwind "
    "vdwind coverleft coverright coverup coverdown revealleft revealright revealup revealdown "
).split())
SIZE = (96, 54)


def ramp(low, high) -> np.ndarray:
    """RGBA, going from one colour at the left to another at the right."""
    across = np.linspace(low, high, SIZE[0]).astype(np.uint8)
    return np.dstack([np.broadcast_to(across, (SIZE[1], SIZE[0], 3)), np.full((SIZE[1], SIZE[0]), 255, np.uint8)]).copy()


BEFORE, AFTER = ramp((255, 0, 0), (0, 0, 0)), ramp((0, 0, 255), (255, 255, 255))
FROM, TO = BEFORE[..., :3].astype(int), AFTER[..., :3].astype(int)


def drawn(entry: dict, progress: float) -> np.ndarray:
    """One frame of a transition from BEFORE to AFTER, drawn by the processor, as RGB numbers."""
    smooth = skia.SamplingOptions(skia.FilterMode.kLinear)
    builder = skia.RuntimeEffectBuilder(skia.RuntimeEffect.MakeForShader(library.convert(entry["glsl"], entry.get("params"))))
    builder.setUniform("progress", progress)
    builder.setUniform("ratio", SIZE[0] / SIZE[1])
    builder.setUniform("_size", [float(n) for n in SIZE])
    for name, picture in (("_from", BEFORE), ("_to", AFTER)):
        builder.setChild(name, skia.Image.fromarray(picture, colorType=skia.kRGBA_8888_ColorType).makeShader(
            skia.TileMode.kClamp, skia.TileMode.kClamp, smooth))
    surface = skia.Surface(*SIZE)
    surface.getCanvas().drawPaint(skia.Paint(Shader=builder.makeShader()))
    return surface.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType)[..., :3].astype(int)


class TestTheLibrary(unittest.TestCase):
    def test_every_shipped_shader_converts(self):
        shaders = sorted((LIBRARY_DIR / "shaders").glob("*.glsl"))
        self.assertGreater(len(shaders), 400)
        for path in shaders:
            with self.subTest(path.stem):
                skia.RuntimeEffect.MakeForShader(library.convert(path.read_text(encoding="utf-8")))

    def test_every_checked_style_starts_and_ends_on_the_scenes_themselves(self):
        self.assertGreater(len(library.load()), 20)
        for name in library.load():
            with self.subTest(name):
                self.assertLess(abs(drawn(library.find(name), 0.0) - FROM).mean(), 1.5)
                self.assertLess(abs(drawn(library.find(name), 1.0) - TO).mean(), 1.5)

    def test_every_checked_style_is_complete(self):
        for name, e in library.load().items():
            with self.subTest(name):
                self.assertIn(e["group"], {"simple", "whip", "zoom", "slide", "light", "texture"})
                self.assertTrue(e["description"] and e["tags"] and set(e["tags"]) <= TAGS)
                self.assertIn(e["fallback"], XFADES)
                self.assertIn(e["sound"], {"whoosh", "hit", "riser", "click", "texture", "none"})
                self.assertTrue(0.3 <= e["seconds"] <= 0.8)

    def test_a_parameter_replaces_the_default(self):
        self.assertGreater(drawn(library.find("dip-to-white"), 0.5).mean(), 200)
        self.assertLess(drawn(library.find("dip-to-black"), 0.5).mean(), 55)

    def test_a_push_goes_the_way_it_is_named(self):
        """The picture coming in is seen first at the side it comes from: at the right, when everything moves left."""
        sides = {"left": np.s_[:, -12:], "right": np.s_[:, :12], "up": np.s_[-9:, :], "down": np.s_[:9, :]}
        opposite = {"left": "right", "right": "left", "up": "down", "down": "up"}
        for kind, ways in (("push", sides), ("whip", sides), ("lens-push", ("left", "right"))):
            for way in ways:
                with self.subTest(f"{kind}-{way}"):
                    # The first moment blue is well in: how far it has come at the near side against the far one.
                    for progress in np.linspace(0.04, 0.96, 13):
                        blue = drawn(library.find(f"{kind}-{way}"), progress)[..., 2]
                        near, far = blue[sides[way]].mean(), blue[sides[opposite[way]]].mean()
                        if max(near, far) > 90:
                            break
                    self.assertGreater(near, far)

    def test_any_file_of_the_collection_goes_by_its_name_and_no_path_does(self):
        self.assertEqual(library.find("Kaleidoscope")["group"], "collection")
        self.assertIn("transition", library.find("Kaleidoscope")["glsl"])
        for name in ("NoSuchOne", "kaleidoscope", "../catalog", "shaders/Fade", ""):
            self.assertIsNone(library.find(name))

    def test_a_creators_own_file_joins_the_set_and_may_not_take_a_name(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(projects, "PROJECTS_DIR", Path(tmp)):
            own = Path(tmp) / "mine" / "transitions"
            own.mkdir(parents=True)
            fade = library.find("crossfade")["glsl"]
            (own / "my-wipe.glsl").write_text(fade, encoding="utf-8")
            self.assertEqual(library.load("mine")["my-wipe"]["group"], "own")
            self.assertEqual(library.find("my-wipe", "mine")["glsl"], fade)
            self.assertIsNone(library.find("my-wipe"))
            (own / "crossfade.glsl").write_text(fade, encoding="utf-8")
            with self.assertRaisesRegex(TransitionError, "crossfade"):
                library.load("mine")

    def test_only_a_simple_one_is_not_styled(self):
        self.assertFalse(library.styled(library.find("crossfade")))
        self.assertTrue(library.styled(library.find("whip-left")))
        self.assertTrue(library.styled(library.find("Kaleidoscope")))


RED, BLUE = np.array([200, 30, 30]), np.array([30, 30, 200])


def frames_of(movie: Path) -> np.ndarray:
    """Every frame of a small clip, as RGB numbers."""
    data = subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-i", str(movie), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          capture_output=True, check=True).stdout
    return np.frombuffer(data, np.uint8).reshape(-1, SIZE[1], SIZE[0], 3).astype(int)


class TestDrawing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out.mp4"
        self.addCleanup(setattr, draw, "_no_card", draw._no_card)
        self.addCleanup(draw._slow.clear)
        draw._no_card = False

    def movie(self, entry: dict, count: int = 12) -> str | None:
        """A clip from plain red to plain blue."""
        for name, colour in (("red", RED), ("blue", BLUE)):
            np.broadcast_to(np.append(colour, 255).astype(np.uint8), (count, SIZE[1], SIZE[0], 4)).tofile(self.root / name)
        return draw.movie(self.root / "red", self.root / "blue", entry, SIZE, 30, count, self.out)

    def assertWhole(self, count: int = 12):
        shown = frames_of(self.out)
        self.assertEqual(len(shown), count)
        self.assertLess(abs(shown[0] - RED).mean(), 4)
        self.assertLess(abs(shown[-1] - BLUE).mean(), 4)

    def test_the_fallback_makes_the_whole_clip(self):
        with mock.patch.object(draw, "_child", return_value=draw.NO_CARD):
            self.assertEqual(self.movie(library.find("crossfade")), "no graphics card")
        self.assertWhole()

    def test_no_graphics_card_is_asked_for_once(self):
        with mock.patch.object(draw, "_child", return_value=draw.NO_CARD) as child:
            self.movie(library.find("crossfade"))
            self.assertEqual(self.movie(library.find("blur")), draw.NO_CARD)
        self.assertEqual(child.call_count, 1)

    def test_a_child_that_never_finishes_is_stopped(self):
        with mock.patch.object(draw, "SECONDS_ALLOWED", 0.01):
            self.assertIn("took longer", self.movie(library.find("crossfade")))
        self.assertWhole()

    def test_a_creators_broken_file_falls_back(self):
        broken = dict(library.find("crossfade"), glsl="vec4 transition(vec2 uv) { return nonsense; }")
        why = self.movie(broken)
        if why == draw.NO_CARD:
            self.skipTest("needs a graphics card")
        self.assertIn("nonsense", why)
        self.assertWhole()

    def test_the_card_draws_the_style(self):
        # A dip to white by its shader alone: its fallback here is a plain fade, which never gets near white.
        why = self.movie(dict(library.find("dip-to-white"), fallback="fade"), 13)
        if why == draw.NO_CARD:
            self.skipTest("needs a graphics card")
        self.assertIsNone(why)
        self.assertWhole(13)
        self.assertGreater(frames_of(self.out)[6].mean(), 200)

    def test_a_long_rate_is_kept(self):
        with mock.patch.object(draw, "_child", return_value=draw.NO_CARD):
            for name in ("red", "blue"):
                np.zeros((12, SIZE[1], SIZE[0], 4), np.uint8).tofile(self.root / name)
            draw.movie(self.root / "red", self.root / "blue", library.find("crossfade"), SIZE, 30000 / 1001, 12, self.out)
        rate = subprocess.run([_find_tool("ffprobe"), "-v", "error", "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0",
                               str(self.out)], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(rate, "30000/1001")


FPS, WIDE, HIGH = 30, 320, 180


class TestTheSidesOfACut(RenderCase):
    """A 10-frame transition over the cut at 1 s: frames 26 to 35."""

    def setUp(self):
        super().setUp()
        for name in ("_no_card", "_child"):
            self.addCleanup(setattr, draw, name, getattr(draw, name))
        draw._no_card, draw._child = False, lambda *_: draw.NO_CARD
        self.blue = _clip("b", plain(self.root / "blue.mp4", "blue"), 0.0, 1.0, 1.0)

    def cut(self, *main: dict, titles: tuple = (), style: str = "crossfade", at: float = 1.0) -> dict:
        over = {"id": "clip1", "timeline_start": at - 5 / FPS, "timeline_duration": 10 / FPS, "generator": "transition",
                "generator_params": {"style": style}}
        return _ir([("V1", "video", list(main)), ("Titles", "graphics", list(titles)), ("Transitions", "transitions", [over])])

    def drawn(self, ir: dict, side: int, shots: dict | None = None) -> np.ndarray:
        """One side's ten frames: 0 is the scene before, 1 the scene after."""
        out = self.root / "side.rgba"
        clips._draw(clips._sides(ir, ir["tracks"][-1]["clips"][0], shots or {})[side], out)
        return np.fromfile(out, np.uint8).reshape(-1, HIGH, WIDE, 4)

    def numbers(self, ir: dict, side: int = 0, shots: dict | None = None) -> list[int]:
        """Which frames of a `counted` source a side shows."""
        return [round((float(f[90, 160, 1]) * 219 / 255 + 16) / 4) for f in self.drawn(ir, side, shots)]

    def made(self, ir: dict) -> dict:
        """What render_generated says of the one transition."""
        return clips.render_generated(ir, self.root, None, {})[0]

    def test_the_scenes_play_on_past_the_cut(self):
        long = counted(self.root / "c.mp4")
        self.assertEqual(self.numbers(self.cut(_clip("a", long, 0.0, 0.0, 1.0), self.blue)), list(range(25, 35)))
        self.assertEqual(self.numbers(self.cut(self.blue | {"timeline_start": 0.0}, _clip("b", long, 1.0, 1.0, 1.0)), 1),
                         list(range(25, 35)))

    def test_a_source_that_ends_at_the_cut_holds_its_last_frame(self):
        short = counted(self.root / "c.mp4", seconds=1)
        self.assertEqual(self.numbers(self.cut(_clip("a", short, 0.0, 0.0, 1.0), self.blue)),
                         [25, 26, 27, 28, 29, 29, 29, 29, 29, 29])

    def test_a_source_that_starts_at_the_cut_holds_its_first_frame(self):
        late = counted(self.root / "c.mp4")
        ir = self.cut(self.blue | {"timeline_start": 0.0}, _clip("b", late, 5 / 30, 1.0, 1.0), at=1.0)
        ir["tracks"][0]["clips"][1]["source_in"] = 0.2         # six frames in, and a transition of twenty
        ir["tracks"][-1]["clips"][0].update(timeline_start=20 / FPS, timeline_duration=20 / FPS)
        self.assertEqual(self.numbers(ir, 1)[-10:], list(range(6, 16)))
        self.assertEqual(len(set(self.numbers(ir, 1)[:5])), 1)

    def test_a_sound_longer_than_its_picture_shows_no_black(self):
        # A .webm says only how long the whole file is, not its picture.
        webm = self.root / "c.webm"
        _ffmpeg("-f", "lavfi", "-i", "color=white:s=320x180:r=30:d=1", "-f", "lavfi", "-i", "sine=duration=3",
                "-c:v", "libvpx-vp9", "-deadline", "realtime", "-c:a", "libopus", str(webm))
        self.assertGreater(self.drawn(self.cut(_clip("a", webm, 0.0, 0.0, 1.0), self.blue), 0)[-1][..., :3].mean(), 200)

    def test_a_shot_cut_past_the_scene_is_never_shown(self):
        source = counted(self.root / "c.mp4")
        ir = self.cut(_clip("a", source, 0.0, 0.0, 1.0), self.blue)
        # The new shot starts at frame 33; one frame of margin is kept.
        self.assertEqual(max(self.numbers(ir, 0, {source.as_posix(): [0.5, 1.1]})), 31)
        ir = self.cut(self.blue | {"timeline_start": 0.0}, _clip("b", source, 1.0, 1.0, 1.0))
        self.assertEqual(min(self.numbers(ir, 1, {source.as_posix(): [0.9, 1.5]})), 28)

    def test_the_first_and_last_frames_are_the_scenes_themselves(self):
        ir = self.cut(_clip("a", counted(self.root / "c.mp4"), 0.0, 0.0, 1.0), self.blue)
        self.assertEqual(self.made(ir), {"at": 1.0, "style": "crossfade", "why": draw.NO_CARD})
        clip = ir["tracks"][-1]["clips"][0]
        self.assertEqual((clip["source_in"], clip["source_out"]), (0.0, clip["timeline_duration"]))
        for n in (26, 35):
            with_it, without = self.frame(ir, n).astype(int), self.frame(ir, n, ["V1"]).astype(int)
            self.assertLess(abs(with_it - without).mean(), 2)
        self.assertGreater(abs(self.frame(ir, 30).astype(int) - self.frame(ir, 30, ["V1"]).astype(int)).mean(), 20)

    def test_a_title_scene_is_a_side_too(self):
        title = _clip("t", card(self.root / "t.mov", (0, 0, WIDE, HIGH), seconds=1), 0.0, 0.0, 1.0)
        self.assertGreater(self.drawn(self.cut(self.blue, titles=(title,)), 0)[..., :3].mean(), 240)

    def test_a_ramped_clip_goes_on_as_fast_as_it_was(self):
        source, twice = counted(self.root / "c.mp4"), [{"at": 0.0, "value": 2.0, "curve": "hold"}]
        fast = {"speed": twice, "timeline_duration": 0.5}
        before = self.cut(_clip("a", source, 0.0, 0.0, 1.0) | fast, self.blue | {"timeline_start": 0.5}, at=0.5)
        self.assertEqual(self.numbers(before), list(range(20, 40, 2)))
        after = self.cut(self.blue | {"timeline_start": 0.0}, _clip("b", source, 1.0, 1.0, 1.0) | fast)
        self.assertEqual(self.numbers(after, 1), list(range(20, 40, 2)))

    def test_a_push_goes_on_as_it_was(self):
        push = {"transform": {"scale": [{"at": 0.0, "value": 1.0}, {"at": 1.5, "value": 1.5, "curve": "linear"}]}}
        source = bar(self.root / "bar.mp4", 60, 100, (WIDE, HIGH), seconds=2)
        side = self.drawn(self.cut(_clip("a", source, 0.0, 0.0, 1.0, **push), self.blue), 0)
        longer = self.frame(_ir([("V1", "video", [_clip("a", source, 0.0, 0.0, 2.0, **push)])]), 35)
        self.assertLess(abs(side[-1][..., 2::-1].astype(int) - longer).mean(), 2)

    def test_a_clip_is_kept_and_a_replaced_source_makes_a_new_one(self):
        source = counted(self.root / "c.mp4")
        ir = self.cut(_clip("a", source, 0.0, 0.0, 1.0), self.blue)
        with mock.patch.object(draw, "movie", side_effect=lambda *a: a[-1].write_bytes(b"x") and None) as movie:
            first, again = copy.deepcopy(ir), copy.deepcopy(ir)
            self.made(first)
            self.assertIsNone(self.made(again)["why"])
            self.assertEqual(movie.call_count, 1)
            self.assertEqual(first, again)
            plain(source, "red")
            self.made(ir)
        self.assertEqual(movie.call_count, 2)
        self.assertNotEqual(ir["tracks"][-1], first["tracks"][-1])

    def test_a_kept_simple_one_is_drawn_properly_once_there_is_a_card(self):
        ir = self.cut(_clip("a", counted(self.root / "c.mp4"), 0.0, 0.0, 1.0), self.blue)
        simple, proper = copy.deepcopy(ir), copy.deepcopy(ir)
        whys = [draw.NO_CARD, None]
        with mock.patch.object(draw, "movie", side_effect=lambda *a: a[-1].write_bytes(b"x") and whys.pop(0)):
            self.assertEqual(self.made(simple)["why"], draw.NO_CARD)
            draw._no_card = True            # still none: the kept one will do
            self.assertEqual(self.made(copy.deepcopy(ir))["why"], draw.NO_CARD)
            draw._no_card = False
            self.assertIsNone(self.made(proper)["why"])
        names = [Path(x["tracks"][-1]["clips"][0]["source"]).name for x in (simple, proper)]
        self.assertEqual(names[0], names[1].replace(".mp4", "-simple.mp4"))

    def test_a_replaced_look_makes_a_new_one(self):                                      # Review Focus 5
        lut, source = self.root / "warm.cube", plain(self.root / "red.mp4", "red")
        def made(top: str) -> str:
            lut.write_text("LUT_3D_SIZE 2\n" + f"{top}\n" * 8)
            red = _clip("a", source, 0.0, 0.0, 1.0)
            red["effects"] = [{"type": "lut", "params": {"path": lut.as_posix(), "intensity": 1.0}}]
            ir = self.cut(red, self.blue)
            self.made(ir)
            return ir["tracks"][-1]["clips"][0]["source"]
        self.assertNotEqual(made("1 1 1"), made("0.25 0.25 0.25"))

    def test_a_style_that_ran_out_of_time_is_not_tried_again_in_that_build(self):
        tried = []
        ir = self.cut(self.blue | {"timeline_start": 0.0}, self.blue, self.blue | {"timeline_start": 2.0},
                      self.blue | {"timeline_start": 3.0})
        first = ir["tracks"][-1]["clips"][0]
        ir["tracks"][-1]["clips"] = [first, {**first, "timeline_start": 2 - 5 / FPS},
                                     {**first, "timeline_start": 3 - 5 / FPS, "generator_params": {"style": "blur"}}]
        again = copy.deepcopy(ir)
        draw._child = CHILD
        with mock.patch.object(draw.subprocess, "run", side_effect=self.slow(tried)):
            rows = clips.render_generated(ir, self.root, None, {})
            self.assertEqual([r["why"] for r in rows], ["it took longer than 60 s to draw"] * 3)
            self.assertEqual(len(tried), 2)         # crossfade once, and blur
            clips.render_generated(again, self.root, None, {})
            self.assertEqual(len(tried), 4)         # the next build looks again

    @staticmethod
    def slow(tried: list):
        """subprocess.run, but the drawing child never finishes."""
        run = subprocess.run
        def one(command, *args, **kwargs):
            if "project.transitions" not in command:
                return run(command, *args, **kwargs)
            tried.append(command)
            raise subprocess.TimeoutExpired(command, 60)
        return one

    def test_when_nothing_can_draw_it_the_cut_is_plain(self):
        for style, problem in (("crossfade", render.RenderError("no FFmpeg")), ("gone", None)):
            with self.subTest(style), mock.patch.object(draw, "movie", side_effect=problem):
                ir = self.cut(_clip("a", counted(self.root / "c.mp4"), 0.0, 0.0, 1.0), self.blue, style=style)
                self.assertTrue(self.made(ir)["why"].startswith("left as a plain cut: "))
                self.assertNotIn("Transitions", [t["id"] for t in ir["tracks"]])


if __name__ == "__main__":
    unittest.main()
