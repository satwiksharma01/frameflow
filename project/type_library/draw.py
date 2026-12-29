"""Titles, scene captions, side cards and word captions drawn with PicTex into transparent ProRes 4444 .mov files.

The layout is `hyperframes.card_html`'s (at 7957bdf), with the places, least sizes, line breaks and shade of
docs/superpowers/specs/2026-12-29-readable-captions-design.md. A card is drawn once at rest, and each
frame of its entrance and exit moves, scales and fades that one image with skia. Type-on is the
exception: it is drawn again for each step. Word captions are laid out as `captions.page` laid them
out, and drawn again whenever the word being said or a popping word's size changes.
"""
import hashlib
import json
import math
import subprocess
import tempfile
import unicodedata
import warnings
from pathlib import Path

import cv2
import numpy as np
import pictex
import skia
from bidi import get_base_level
from pictex.exceptions import FontNotFoundWarning

from ..compile_mlt import fps_to_fraction
from ..media import _find_tool
from . import TypeLibraryError, faces

TYPE_DIR = Path("graphics") / "type"
_HIDDEN = "#00000000"
SMALL = 0.7             # a small card or caption, against a regular one
SHADE = 0.6             # how dark the soft shade behind letters with no plate is at its middle
# The least size of a style's text, in 1080ths of the frame's short side, so it reads on a phone.
CAPTION_LEAST, CAPTION_LEAST_WIDE = 72, 56      # a scene's caption on a reel or a square, and on a wide frame
WORDS_LEAST = {"portrait": 84, "landscape": 64}
_widths: dict[tuple[str, str], int] = {}        # each line measured, by its text and its look: type-on asks every step


def contrast(colour: str) -> str:
    """Black on or around a light colour, white on or around a dark one, so text on it reads."""
    r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return "#000000" if 0.2126 * r + 0.7152 * g + 0.0722 * b > 128 else "#FFFFFF"


def _rgba(colour: str, opacity: float) -> str:
    return f"{colour}{round(opacity * 255):02X}"


def _case(text: str | None, setting: dict) -> str | None:
    return text and {"upper": text.upper(), "lower": text.lower()}.get(setting["case"], text)


def _steps(text: str) -> list[str]:
    """Type-on's steps: each character with the marks (category M) after it."""
    steps: list[str] = []
    for ch in text:
        if steps and unicodedata.category(ch).startswith("M"):
            steps[-1] += ch
        else:
            steps.append(ch)
    return steps


def _text(text: str, setting: dict, face: dict, px: int, unit: float, shown: str | None = None) -> pictex.Text:
    """A run of text in the setting's letters, in its face and the fallbacks the text needs."""
    found = faces.chain(text, faces.resolve_face(face))
    text, shown = (s and faces.drawable(s, found) for s in (text, shown))
    if shown is None:
        node = pictex.Text(text)
    else:   # the rest is laid out but not drawn, so nothing moves as the text types on
        node = pictex.Text(pictex.Span(shown),
                           pictex.Span(text[len(shown):]).color(_HIDDEN).text_shadows().text_stroke(0, _HIDDEN))
    # a kit's own font has no weight in its face; card_html drew it at 700
    node = (node.font_family(found[0]).font_fallbacks(*found[1:]).font_size(px).font_weight(face.get("weight", 700))
            .line_height(setting["line_height"]).color(setting["colour"]))
    if face.get("italic"):
        node = node.font_style("italic")
    if setting["letter_spacing"]:
        node = node.letter_spacing(setting["letter_spacing"] * px)
    if outline := setting.get("outline"):   # captions.page's paint-order: stroke fill, its outer half showing
        colour = contrast(setting["colour"]) if outline["colour"] == "contrast" else outline["colour"]
        node = node.text_stroke(outline["width"] * unit / 2, colour, mode="outline")
    if shadow := setting.get("shadow"):     # CSS's blur radius is twice the sigma skia takes
        node = node.text_shadows(pictex.Shadow(offset=(shadow["x"] * unit, shadow["y"] * unit),
                                               blur_radius=shadow["blur"] * unit / 2,
                                               color=_rgba(shadow["colour"], shadow["opacity"])))
    return node


def _logo(path: Path, most_high: int, most_wide: int, scratch: Path) -> pictex.Image:
    """The logo fitted inside these bounds, as a browser fits an <img>. PicTex opens only rasters, so skia
    draws an SVG into a PNG in `scratch` first."""
    path = Path(path)
    if path.suffix.lower() == ".svg":
        stream = skia.Stream.MakeFromFile(str(path))
        svg = skia.SVGDOM.MakeFromStream(stream) if stream is not None else None
        if svg is None:
            raise TypeLibraryError(f"the logo {path} could not be read as an SVG")
        if svg.containerSize().isEmpty():   # no width and height on its root: a browser's default object size
            svg.setContainerSize(skia.Size(300, 150))
        w, h = svg.containerSize().width(), svg.containerSize().height()
        scale = min(1, most_high / h, most_wide / w)
        surface = skia.Surface(round(w * scale), round(h * scale))
        surface.getCanvas().scale(scale, scale)
        svg.render(surface.getCanvas())
        path = scratch / "logo.png"
        surface.makeImageSnapshot().save(str(path), skia.kPNG)
        return pictex.Image(str(path))
    try:
        found = skia.Image.open(str(path))
    except RuntimeError as e:
        raise TypeLibraryError(f"the logo {path} could not be read ({e}); use a PNG, JPEG, WebP or SVG") from e
    return pictex.Image(str(path)).resize(min(1, most_high / found.height(), most_wide / found.width()))


def _size(setting: dict, width: int, height: int) -> int:
    """A scene caption's size, no smaller than reads on a phone."""
    return max(setting["size"], CAPTION_LEAST if height >= width else CAPTION_LEAST_WIDE)


def words_fit(setting: dict, width: int, height: int) -> tuple[int, int]:
    """The size of a style's word captions, no smaller than reads on a phone, and how many characters then fit on
    a line: fewer, by as much as it was made bigger."""
    way = "portrait" if height > width else "landscape"
    drawn = setting["lines"][way]["size"]
    size = max(drawn, WORDS_LEAST[way])
    return size, setting["lines"]["portrait" if width <= height else "landscape"]["chars"] * drawn // size


def _even_lines(text: str, wide, most: float) -> str:
    """The text broken into as few lines as fit in `most`, as `wide` measures them, and those as alike as they
    come, so no word is left alone. A word wider than `most` has a line of its own."""
    def fill(words, limit):
        found = []
        for word in words:
            if found and wide(f"{found[-1]} {word}") <= limit:
                found[-1] += f" {word}"
            else:
                found.append(word)
        return found
    out = []
    for part in text.split("\n"):
        words = part.split(" ")
        best = fill(words, most)
        low, high = 0, most
        for _ in range(8 if len(best) > 1 else 0):      # the narrowest limit that needs no more lines
            limit = (low + high) / 2
            lines = fill(words, limit)
            low, high, best = (low, limit, lines) if len(lines) == len(best) else (limit, high, best)
        out += best
    return "\n".join(out)


def _shaded(layer: skia.Image, setting: dict, unit: float) -> skia.Image:
    """The letters over a soft shade of their own shape, so ones with no plate read on any picture."""
    width, height = layer.width(), layer.height()
    alpha = np.empty((height, width), np.uint8)
    layer.readPixels(skia.ImageInfo.MakeA8(width, height), alpha, width)
    rows = np.flatnonzero(alpha.any(axis=1))
    if setting["plate"]["shape"] != "none" or not len(rows):
        return layer
    grow, blur = 17 * unit, max(34 * unit, 1)
    reach = round(grow + 3 * blur)      # past this the shade is nothing, so only these rows are drawn
    top, bottom = max(0, int(rows[0]) - reach), min(height, int(rows[-1]) + 1 + reach)
    grown = cv2.dilate(alpha[top:bottom], np.ones((2 * round(grow) + 1,) * 2, np.uint8))
    # Blurred an eighth of the size, by OpenCV: skia took seconds a frame, and a blur this wide looks the same.
    small = cv2.resize(grown, (max(1, width // 8), max(1, (bottom - top) // 8)), interpolation=cv2.INTER_AREA)
    shade = np.full((bottom - top, width, 4), int(contrast(setting["colour"])[1:3], 16), np.uint8)   # black, or white
    shade[..., 3] = cv2.resize(cv2.GaussianBlur(small, (0, 0), blur / 8), (width, bottom - top)) * SHADE
    surface = skia.Surface(width, height)
    canvas = surface.getCanvas()
    canvas.clear(skia.ColorTRANSPARENT)
    canvas.drawImage(skia.Image.fromarray(shade, colorType=skia.kRGBA_8888_ColorType), 0, top)
    canvas.drawImage(layer, 0, 0)
    return surface.makeImageSnapshot()


def _place(spot: str, width: int, height: int) -> tuple[dict, tuple]:
    """Where one of the seven places puts a card or a line: its anchor's insets, and the shift onto the anchor. On a
    reel all of them are clear of the top 14% and the bottom 35%, which the apps cover."""
    portrait = height > width
    side_in = round(width * 0.06)
    top, bottom = round(height * (0.15 if portrait else 0.04)), round(height * (0.37 if portrait else 0.11))
    return {
        "low": ({"left": "50%", "bottom": bottom}, ("-50%", 0)),
        "top": ({"left": "50%", "top": top}, ("-50%", 0)),
        "centre": ({"left": "50%", "top": "50%"}, ("-50%", "-50%")),
        "top_left": ({"left": side_in, "top": top}, (0, 0)),
        "top_right": ({"right": side_in, "top": top}, (0, 0)),
        "bottom_left": ({"left": side_in, "bottom": bottom}, (0, 0)),
        "bottom_right": ({"right": side_in, "bottom": bottom}, (0, 0)),
    }[spot]


def _card(text, setting, layout, width, height, scratch, subtitle=None, price=None, place=None, size="regular",
          shown=None) -> pictex.Element:
    """The card as card_html lays it out, placed on the frame."""
    unit = min(width, height) / 1080
    portrait = height > width
    side = layout in ("lower_third", "product")
    spot = place or setting.get("place") or "low"
    if layout == "title":
        at, shift = {"left": "50%", "top": "50%"}, ("-50%", "-50%")
    elif side:      # just above two lines of captions
        at, shift = {"left": round(width * 0.06),
                     "bottom": round(height * (0.49 if portrait else 0.33 if height == width else 0.26))}, (0, 0)
    else:
        at, shift = _place(spot, width, height)
    if size == "small":
        unit *= SMALL
    align = "left" if side or spot.endswith("_left") else "right" if spot.endswith("_right") else "center"
    face, plate = setting["face"], setting["plate"]
    px = round((_size(setting, width, height) if layout == "lower" else setting["size"]) * unit)
    pad_y, pad_x = (round(p * unit) for p in plate["padding"])
    most_wide = round(width * (0.45 if side and not portrait else 0.84))
    lines = []
    if layout == "title" and setting.get("logo"):
        lines.append(_logo(setting["logo"], round(240 * unit), most_wide - 2 * pad_x, scratch).margin_bottom(pad_y))
    look = json.dumps([setting, px], sort_keys=True, default=str)

    def wide(line: str) -> int:
        if (line, look) not in _widths:
            _widths[line, look] = _render(pictex.Canvas(), _text(line, setting, face, px, unit),
                                          crop_mode=pictex.CropMode.CONTENT_BOX).width
        return _widths[line, look]
    # Broken here, not by PicTex, whose own wrapping leaves out the space between letters.
    room = most_wide - 2 * pad_x - (round(10 * unit) if layout == "lower_third" else 0)
    text = _even_lines(_case(text, setting), wide, room)
    shown = text[:len(_case(shown, setting))] if shown is not None else None
    lines.append(_text(text, setting, face, px, unit, shown).text_align(align))
    if subtitle:
        lines.append(_text(_case(subtitle, setting), setting, {**face, "weight": 400},
                           round(setting["sub_size"] * unit), unit).text_align(align))
    if price and layout == "product":
        gap = round(12 * unit)
        lines.append(_text(_case(price, setting), setting, face, px, unit).color(contrast(setting["accent"]))
                     .background_color(setting["accent"]).padding(gap, round(26 * unit)).border_radius(gap)
                     .margin_top(gap))
    card = pictex.Column(*lines).align_items({"left": "start", "center": "center", "right": "end"}[align])
    card = card.padding(pad_y, pad_x)
    if layout == "lower_third":     # the accent bar down its left
        card = pictex.Row(pictex.Column().width(round(10 * unit)).background_color(setting["accent"]), card)
        card = card.align_items("stretch")
    # CSS's width:max-content under max-width: a card that wraps is as wide as it may be, not its longest line
    if _render(pictex.Canvas(), card, crop_mode=pictex.CropMode.CONTENT_BOX).width > most_wide:
        card = card.width(most_wide)
    card = card.max_width(most_wide)
    card, at, shift = _plated(card, plate, unit, width, at, shift)
    return card.absolute_position(**at).translate(x=shift[0], y=shift[1])


def _plated(card, plate, unit, width, at, shift):
    """The card on its plate: a box or pill behind it, or a bar across the frame's width. Returns it with the
    anchor's insets and shift it is then placed by."""
    if plate["shape"] in ("box", "pill"):    # a pill's radius is half its height; skia scales one too big down to that
        card = (card.background_color(_rgba(plate["colour"], plate["opacity"])).overflow("hidden")
                .border_radius(round(plate["radius"] * unit) if plate["shape"] == "box" else 1e6))
    elif plate["shape"] == "bar":   # the plate across the frame's width, the card where it was on it
        x = "left" if "left" in at else "right"
        inset = at.pop(x)
        card = (pictex.Row(card).width(width).background_color(_rgba(plate["colour"], plate["opacity"]))
                .justify_content("center" if inset == "50%" else "start" if x == "left" else "end"))
        if inset != "50%":
            card = card.padding_left(inset) if x == "left" else card.padding_right(inset)
        at, shift = {"left": 0, **at}, (0, shift[1])
    return card, at, shift


def _render(canvas: pictex.Canvas, node, **options) -> pictex.BitmapImage:
    with warnings.catch_warnings():     # without this, PicTex quietly draws in its own Inter
        warnings.simplefilter("error", FontNotFoundWarning)
        try:
            return canvas.render(node, **options)
        except FontNotFoundWarning as e:
            raise TypeLibraryError(str(e)) from e


def _layer(text, setting, layout, width, height, **keywords) -> skia.Image:
    """The card at rest on a transparent frame (the title's screen is not on it)."""
    with tempfile.TemporaryDirectory() as scratch:     # for an SVG logo, drawn into a PNG for PicTex
        node = _card(text, setting, layout, width, height, Path(scratch), **keywords)
        layer = _render(pictex.Canvas().size(width, height), node).skia_image
    return _shaded(layer, setting, min(width, height) / 1080) if layout == "lower" else layer


def _frame(layer, width, height, screen=None, dx=0.0, dy=0.0, scale=1.0, centre=(0, 0), alpha=1.0) -> np.ndarray:
    """The card moved, scaled about its centre and faded, over the title's screen, which stays put."""
    surface = skia.Surface(width, height)
    canvas = surface.getCanvas()
    canvas.clear(int(screen[1:], 16) | 0xFF000000 if screen else skia.ColorTRANSPARENT)
    canvas.translate(dx + centre[0], dy + centre[1])
    canvas.scale(scale, scale)
    canvas.translate(-centre[0], -centre[1])
    paint = skia.Paint()
    paint.setAlphaf(alpha)
    canvas.drawImage(layer, 0, 0, skia.SamplingOptions(skia.FilterMode.kLinear), paint)
    return surface.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType)


def card_image(text: str, setting: dict, layout: str, width: int, height: int, *, subtitle: str | None = None,
               price: str | None = None, place: str | None = None, size: str = "regular",
               shown: str | None = None) -> np.ndarray:
    """One RGBA frame of the card at rest. `shown` is the text typed on so far."""
    layer = _layer(text, setting, layout, width, height, subtitle=subtitle, price=price, place=place, size=size,
                   shown=shown)
    return _frame(layer, width, height, setting.get("screen") if layout == "title" else None)


def _motion(entrance, leave, t, duration, unit):
    """How far into its entrance a card is at second t of `duration` (k), and the _frame arguments that move,
    scale and fade it as its entrance and exit do."""
    k = min(1, t / entrance["seconds"]) if entrance["kind"] != "none" and entrance["seconds"] else 1
    k_out = min(1, (duration - t) / leave["seconds"]) if leave["kind"] != "none" and leave["seconds"] else 1
    if leave["kind"] == "reverse":
        k, k_out = min(k, k_out), 1
    ease = 1 - (1 - max(k, 0)) ** 3
    distance = round(entrance.get("distance", 0) * unit)
    return k, {"alpha": (1 - (1 - max(k_out, 0)) ** 3) * (ease if entrance["kind"] in ("fade", "rise", "slide", "pop") else 1),
               "dx": -(1 - ease) * distance if entrance["kind"] == "slide" else 0,
               "dy": (1 - ease) * distance if entrance["kind"] == "rise" else 0,
               "scale": 0.7 + 0.3 * ease if entrance["kind"] == "pop" else 1}


def _frames(text, setting, layout, width, height, fps, duration, **keywords):
    layer = _layer(text, setting, layout, width, height, **keywords)
    ys, xs = np.nonzero(layer.toarray()[..., 3])
    centre = ((xs.min() + xs.max() + 1) / 2, (ys.min() + ys.max() + 1) / 2)
    unit = min(width, height) / 1080 * (SMALL if keywords.get("size") == "small" else 1)
    entrance, leave = setting["entrance"], setting["exit"]
    steps = _steps(text)
    drawn = {len(steps): layer}     # type-on's layers, by the steps they show
    screen = setting.get("screen") if layout == "title" else None
    shown = moved = frame = None
    for i in range(round(duration * fps)):
        k, move = _motion(entrance, leave, i / fps, duration, unit)
        image = layer
        if entrance["kind"] == "type_on":
            n = math.ceil(max(k, 0) * len(steps))
            if n not in drawn:
                drawn[n] = _layer(text, setting, layout, width, height, **{**keywords, "shown": "".join(steps[:n])})
            image = drawn[n]
        if image is not shown or move != moved:     # a frame showing what the one before it did is that same array
            frame, shown, moved = _frame(image, width, height, screen, centre=centre, **move), image, move
        yield frame


def write_mov(frames, out: Path, width: int, height: int, fps: float) -> Path:
    """RGBA frames, piped to FFmpeg, as transparent ProRes 4444. Written aside and renamed when whole, so a
    half-written file is never taken as cached."""
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    num, den = fps_to_fraction(fps)
    ffmpeg = subprocess.Popen(
        [_find_tool("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{width}x{height}",
         "-framerate", f"{num}/{den}", "-i", "-", "-c:v", "prores_ks", "-profile:v", "4444",
         "-pix_fmt", "yuva444p10le", "-f", "mov", str(part)],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        with ffmpeg.stdin:
            for frame in frames:
                ffmpeg.stdin.write(frame.tobytes())
    except BrokenPipeError:
        pass    # FFmpeg stopped; what it said is read below
    except BaseException:
        ffmpeg.kill()
        ffmpeg.communicate()
        part.unlink(missing_ok=True)
        raise
    error = ffmpeg.communicate()[1].decode(errors="replace")
    if ffmpeg.returncode != 0:
        part.unlink(missing_ok=True)
        raise TypeLibraryError(f"FFmpeg could not write {out.name}: {error[-2000:]}")
    part.replace(out)
    return out


def card_movie(text: str, setting: dict, layout: str, width: int, height: int, fps: float, duration: float,
               folder: Path, **keywords) -> Path:
    """The card's .mov in the video's graphics/type/, drawn unless a card just like it already is.

    Its name hashes everything that shapes it, the font files' contents among them."""
    face = setting["face"]
    files = faces.chain(_case(text + (keywords.get("price") or ""), setting), faces.resolve_face(face))
    if keywords.get("subtitle"):
        files += faces.chain(_case(keywords["subtitle"], setting), faces.resolve_face({**face, "weight": 400}))
    if layout == "title" and setting.get("logo"):
        files.append(Path(setting["logo"]))
    key = {"version": "type-2", "setting": setting, "text": text, "keywords": keywords, "layout": layout,
           "width": width, "height": height, "fps": fps, "duration": duration,
           "files": [faces.file_digest(f) if isinstance(f, Path) else f for f in files]}
    name = hashlib.sha256(json.dumps(key, sort_keys=True, default=str).encode()).hexdigest()[:16]
    out = Path(folder) / TYPE_DIR / f"{name}.mov"
    if out.exists():
        return out
    return write_mov(_frames(text, setting, layout, width, height, fps, duration, **keywords), out, width, height, fps)


def _line(words, boxes, said, scales, setting, width, height, at) -> pictex.Element:
    """One line of words as captions.page laid it out: the first `said` shown and the last of them marked, each
    at its scale inside a slot of its full size, so a word pops as CSS's transform: scale does, moving no other."""
    unit = min(width, height) / 1080
    px = round(words_fit(setting, width, height)[0] * unit)
    mark, accent = setting["word"]["mark"], setting["accent"]
    slots = []
    for i, (word, box) in enumerate(zip(words, boxes)):
        inside, scale = [], scales.get(i, 1)
        if i < said and scale:     # an unsaid word is not drawn, and keeps its room
            boxed = i == said - 1 and mark == "box"    # no outline: on the accent it would be a dark smudge
            text = _text(word, {**setting, "outline": None} if boxed else setting, setting["face"], px * scale,
                         unit * scale)
            if i == said - 1 and mark == "colour":
                text = text.color(accent)
            elif boxed:     # the box grows outward from the word, which the slot keeps where it was
                text = (text.color(contrast(accent)).background_color(accent)
                        .padding(round(0.06 * px * scale), round(0.12 * px * scale))
                        .border_radius(round(0.08 * px * scale)))
            inside.append(text)
        # captions.page's margin: 0 gap/2 on each word; Row.gap would also part wrapped rows
        slots.append(pictex.Row(*inside).size(box.width, box.height).justify_content("center")
                     .align_items("center").margin(0, setting["gap"] * unit / 2))
    # ponytail: reversing the words is right for one row; a right-to-left line that wraps reads its rows bottom up
    if get_base_level(" ".join(words)) == 1:
        slots.reverse()
    spot = "low" if at is not None else setting["place"]
    if spot == "low" and (at is not None or height <= width):   # the line's middle; on a reel, _place's low
        middle = at if at is not None else 0.84
        anchor, shift = {"left": "50%", "top": round(height * middle)}, ("-50%", "-50%")
    else:
        anchor, shift = _place(spot, width, height)
    justify = "start" if spot.endswith("_left") else "end" if spot.endswith("_right") else "center"
    line = pictex.Row(*slots).flex_wrap("wrap").max_width(round(width * 0.86)).justify_content(justify)
    plate = setting["plate"]
    if plate["shape"] != "none":
        line = line.padding(*(round(p * unit) for p in plate["padding"]))
    line, anchor, shift = _plated(line, plate, unit, width, anchor, shift)
    return line.absolute_position(**anchor).translate(x=shift[0], y=shift[1])


def _boxes(words, setting, px, unit):
    return [_render(pictex.Canvas(), _text(word, setting, setting["face"], px, unit),
                    crop_mode=pictex.CropMode.CONTENT_BOX).content_box for word in words]


def words_image(text: str, setting: dict, width: int, height: int, said: int) -> np.ndarray:
    """One RGBA frame of a line of words at rest, the first `said` + 1 shown and word number `said` marked."""
    unit = min(width, height) / 1080
    px = round(words_fit(setting, width, height)[0] * unit)
    words = [_case(word, setting) for word in text.split()]
    said = min(said, len(words) - 1)    # past the last word, the last is the one marked
    node = _line(words, _boxes(words, setting, px, unit), said + 1, {}, setting, width, height, None)
    layer = _shaded(_render(pictex.Canvas().size(width, height), node).skia_image, setting, unit)
    return layer.toarray(colorType=skia.kRGBA_8888_ColorType)


def _words_frames(found, setting, width, height, fps, at=None):
    """Every line back to back, a frame at a time: the words said so far, the last marked, each popping in.
    A frame showing what the one before it did is that same array, not drawn again."""
    unit = min(width, height) / 1080
    px = round(words_fit(setting, width, height)[0] * unit)
    pop = setting["word"]["pop"]
    last = layer = frame = moved = composed = None
    for n, line in enumerate(found):
        words = [_case(text, setting) for _, text in line["words"]]
        boxes = _boxes(words, setting, px, unit)
        seconds = (line["end"] - line["start"]) / fps
        entrance, leave = setting["entrance"], setting["exit"]
        if (both := entrance["seconds"] + leave["seconds"]) > seconds:     # a short line shrinks both alike
            entrance, leave = ({**m, "seconds": m["seconds"] * seconds / both} for m in (entrance, leave))
        centre = (width / 2, height / 2)
        if entrance["kind"] == "pop":   # about the whole line, so it does not wander as its words appear
            whole = _render(pictex.Canvas().size(width, height),
                            _line(words, boxes, len(words), {}, setting, width, height, at)).skia_image
            ys, xs = np.nonzero(whole.toarray()[..., 3])
            centre = ((xs.min() + xs.max() + 1) / 2, (ys.min() + ys.max() + 1) / 2) if len(xs) else centre
        for f in range(line["start"], line["end"]):
            said = sum(start <= f for start, _ in line["words"])
            scales = {}
            for i, (start, _) in enumerate(line["words"][:said]):
                k = (f - start) / fps / pop["seconds"] if pop and pop["seconds"] else 1
                if k < 1:
                    scales[i] = round(pop["from"] + (1 - pop["from"]) * (1 - (1 - k) ** 3), 2)
            if (n, said, scales) != last:
                node = _line(words, boxes, said, scales, setting, width, height, at)
                layer = _shaded(_render(pictex.Canvas().size(width, height), node).skia_image, setting, unit)
                frame = layer.toarray(colorType=skia.kRGBA_8888_ColorType)
                last = (n, said, scales)
            if entrance["kind"] == "none" and leave["kind"] == "none":
                yield frame
            else:
                move = _motion(entrance, leave, (f - line["start"]) / fps, seconds, unit)[1]
                if (last, move, centre) != moved:
                    composed, moved = _frame(layer, width, height, centre=centre, **move), (last, move, centre)
                yield composed


def words_movie(found: list[dict], setting: dict, width: int, height: int, fps: float, folder: Path,
                at: float | None = None) -> tuple[Path, list[int]]:
    """Every line of word captions back to back in one .mov in the video's graphics/type/, and the frame each line
    starts at in it. Drawn unless a movie just like it already is; its name hashes everything that shapes it."""
    offsets, total = [], 0
    for line in found:
        offsets.append(total)
        total += line["end"] - line["start"]
    text = _case(" ".join(word for line in found for _, word in line["words"]), setting)
    files = faces.chain(text, faces.resolve_face(setting["face"]))
    key = {"version": "words-3", "setting": setting, "found": found, "width": width, "height": height, "fps": fps,
           "at": at, "files": [faces.file_digest(f) if isinstance(f, Path) else f for f in files]}
    name = hashlib.sha256(json.dumps(key, sort_keys=True, default=str).encode()).hexdigest()[:16]
    out = Path(folder) / TYPE_DIR / f"{name}.mov"
    if not out.exists():
        write_mov(_words_frames(found, setting, width, height, fps, at), out, width, height, fps)
    return out, offsets
