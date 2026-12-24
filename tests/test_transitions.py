"""Transitions: the library, drawing one, and the clip made from the two scenes beside a cut."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import skia

from project import projects
from project.media import _find_tool
from project.transitions import LIBRARY_DIR, TransitionError, draw, library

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
                    for progress in np.linspace(0.02, 0.98, 49):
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


if __name__ == "__main__":
    unittest.main()
