"""The position check: every card PicTex draws sits where it should.

The expected boxes are written from `hyperframes.card_html`'s CSS at 7957bdf, so no browser is needed: the anchor
edges (6% in from the sides, the top 4% down and the bottom 11% up; on a reel 15% and 37%, clear of what the apps
cover; side cards above the captions, 49% up a reel, 33% a square and 26% otherwise), the height of one line of text in its padding, and the width of the
text's advance (Arimo has Arial's measurements) in its padding.
"""
import unittest

ASPECTS = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080)}
PLACES = ("low", "top", "centre", "top_left", "top_right", "bottom_left", "bottom_right")
TOLERANCE = 3


def advance(text: str, px: int, weight: int) -> float:
    """The width a browser gives `text` in Arimo: its advances, kerned, at this weight."""
    import uharfbuzz as hb

    from project.type_library import LIBRARY_DIR

    face = hb.Face(hb.Blob.from_file_path(str(LIBRARY_DIR / "fonts" / "arimo" / "Arimo[wght].ttf")))
    font = hb.Font(face)
    font.set_variations({"wght": weight})
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf)
    return sum(p.x_advance for p in buf.glyph_positions) * px / face.upem


def expected(text, layout, place, size, w, h, subtitle=None):
    """The box card_html gives, as the measurements its CSS fixes."""
    unit = min(w, h) / 1080
    portrait = h > w
    side_in, top, bottom = round(w * 0.06), round(h * (0.15 if portrait else 0.04)), round(h * (0.37 if portrait else 0.11))
    if layout == "title":
        box = {"centre_x": w / 2, "centre_y": h / 2}
    elif layout in ("lower_third", "product"):
        box = {"left": side_in, "bottom": h - round(h * (0.49 if portrait else 0.33 if h == w else 0.26))}
    else:
        box = {
            "low": {"centre_x": w / 2, "bottom": h - bottom},
            "top": {"centre_x": w / 2, "top": top},
            "centre": {"centre_x": w / 2, "centre_y": h / 2},
            "top_left": {"left": side_in, "top": top},
            "top_right": {"right": w - side_in, "top": top},
            "bottom_left": {"left": side_in, "bottom": h - bottom},
            "bottom_right": {"right": w - side_in, "bottom": h - bottom},
        }[place]
    if size == "small":
        unit *= 0.7
    px = round({"title": 96, "lower": 72 if h >= w else 60}.get(layout, 60) * unit)
    box["height"] = 1.2 * px + 2 * round(26 * unit)
    width = advance(text, px, 700)
    if subtitle:
        box["height"] += 1.2 * round(38 * unit)
        width = max(width, advance(subtitle, round(38 * unit), 400))
    box["width"] = width + 2 * round(44 * unit) + (round(10 * unit) if layout == "lower_third" else 0)
    return box


def measured(image) -> dict:
    """The plate's box, from the alpha channel."""
    import numpy as np

    ys, xs = np.nonzero(image[..., 3])
    left, top, right, bottom = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    return {"left": left, "right": right, "top": top, "bottom": bottom, "centre_x": (left + right) / 2,
            "centre_y": (top + bottom) / 2, "height": bottom - top, "width": right - left}


class PositionTest(unittest.TestCase):
    worst: dict = {}

    @classmethod
    def setUpClass(cls):
        from project.type_library import styles

        cls.style = styles.resolve("frameflow", None, {})

    @classmethod
    def tearDownClass(cls):
        print("\nworst deviation, px:", {k: round(v, 2) for k, v in sorted(cls.worst.items())})

    def check(self, kind, setting, layout, place, size, w, h, subtitle=None):
        from project.type_library import draw

        got = measured(draw.card_image("TAG", setting, layout, w, h, subtitle=subtitle,
                                       place=place if layout == "lower" else None, size=size))
        for edge, want in expected("TAG", layout, place, size, w, h, subtitle).items():
            off = abs(got[edge] - want)
            self.worst[kind] = max(self.worst.get(kind, 0), off)
            self.assertLessEqual(off, TOLERANCE, f"{edge}: drawn {got[edge]}, card_html {want:.2f}")

    def test_every_card_sits_where_card_html_puts_it(self):
        for aspect, (w, h) in ASPECTS.items():
            for size in ("regular", "small"):
                for place in PLACES:
                    with self.subTest(aspect=aspect, place=place, size=size):
                        self.check("caption", self.style["caption"], "lower", place, size, w, h)
                with self.subTest(aspect=aspect, place="title", size=size):
                    self.check("title", self.style["title"], "title", "title", size, w, h)
                with self.subTest(aspect=aspect, place="lower_third", size=size):
                    self.check("lower_third", self.style["card"], "lower_third", "lower_third", size, w, h,
                               subtitle="Host and maker")
                with self.subTest(aspect=aspect, place="product", size=size):
                    self.check("product", self.style["card"], "product", "product", size, w, h)

    def test_words_sit_where_captions_page_put_them(self):
        """The line's middle is 84% down the frame, or `at`; on a reel its bottom is 63% down."""
        from itertools import islice

        import numpy as np

        from project.type_library import draw

        line = {"start": 0, "end": 30, "words": [(0, "SAY"), (0, "IT"), (0, "LOUD")]}
        for aspect, (w, h) in ASPECTS.items():
            for at in (None, 0.6):
                with self.subTest(aspect=aspect, at=at):
                    frame = next(islice(draw._words_frames([line], self.style["words"], w, h, 30, at), 10, None))
                    # the letters and their outline: the shadow and the shade under them are less opaque
                    ys, xs = np.nonzero(frame[..., 3] > 0.9 * 255)
                    off_x = abs((xs.min() + xs.max() + 1) / 2 - w / 2)
                    line_high = 1.2 * 84 * min(w, h) / 1080
                    middle = h * (at or 0.84) if at or h <= w else h * 0.63 - line_high / 2
                    off_y = abs((ys.min() + ys.max() + 1) / 2 - round(middle))
                    self.worst["words_x"] = max(self.worst.get("words_x", 0), off_x)
                    self.worst["words_y"] = max(self.worst.get("words_y", 0), off_y)
                    self.assertLessEqual(off_x, TOLERANCE)
                    self.assertLessEqual(off_y, round(6 * min(w, h) / 1080))


if __name__ == "__main__":
    unittest.main()
