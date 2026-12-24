"""Transitions: the library, drawing one, and the clip made from the two scenes beside a cut."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import skia

from project import projects
from project.transitions import LIBRARY_DIR, TransitionError, library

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


if __name__ == "__main__":
    unittest.main()
