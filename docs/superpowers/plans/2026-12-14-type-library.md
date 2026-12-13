# R2, the type library: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Frameflow draws every title, scene caption, side card, held line and word caption itself, from a named style set in open-licence faces, so HyperFrames is needed only for composition scenes and layout overlays.

**Architecture:** A new package, `project/type_library/`:
- **`catalog.py`** builds `library/type/catalog.json` from a google/fonts checkout and finds faces in it.
- **`faces.py`** turns a family into a font file (shipped, cached or downloaded) and gives the chain of faces a text needs, with Noto for what the face lacks.
- **`styles.py`** loads the named styles and applies the brand kit.
- **`draw.py`** draws text with PicTex and writes transparent ProRes 4444 `.mov` files.
- **`clips.py`** gives the IR's `type` clips their files.
- **`__main__.py`** holds the `catalog`, `find` and `preview` commands.

The IR moves to 0.4.0 with generator `type`. `produce`, `operations`, `edit` and `captions` make `type` clips, and `hyperframes.py` keeps compositions and overlays only.

**Tech Stack:** Python 3.13, unittest, PicTex 2.3.0 on skia-python 138.0 (with uharfbuzz, python-bidi and stretchable as PicTex's own dependencies), fontTools, FFmpeg through `media._find_tool`, NumPy and OpenCV (already installed) for frames and PNGs.

**Spec:** `docs/superpowers/specs/2026-12-12-type-library-design.md` (parent: the R2 section of `docs/superpowers/specs/2026-12-07-own-engine-and-exports-design.md`)

## Global Constraints

- **Licences:**
  - Faces are OFL or Apache only. google/fonts' `ufl/` and `cc-by-sa/` folders are skipped.
  - A face never sits anywhere without its licence file beside it: in the repository, in the cache, or in a copy.
- **Dependencies:**
  - `pictex==2.3.0`, `skia-python==138.0` and `fonttools>=4.60` go into `requirements.txt`.
  - No Pillow: CI has none. Write PNGs with `cv2.imwrite`, converting RGBA to BGRA.
- **No machine fonts in fallback.**
  - Every character is covered by a face in Frameflow's chain before PicTex sees the text, so PicTex never searches the system.
  - PicTex's `FontNotFoundWarning` is turned into an error wherever text is drawn. Without that, PicTex quietly draws in its own Inter.
- **Refusals** are `TypeLibraryError`, naming the style, the face and the text where they apply:
  - a face that isn't downloaded, with no network to fetch it;
  - a download whose sha256 doesn't match the catalog;
  - a character no face in the chain covers;
  - an unknown style;
  - a project style that reuses a library style's name;
  - a kit font that is not a file, not a catalog family, and not installed.
- **The `frameflow` numbers** are fixed by `hyperframes.card_html` and `captions.page` at `7957bdf`. Task 2 writes them all down. Nothing else changes them.
- **Units:** sizes, paddings, radii, distances, outlines and shadows in a style are pixels at 1080 on the frame's short side. They are multiplied by `unit = min(w, h) / 1080`, and halved again for `size: "small"`, as `card_html` does.
- **Ease:** every entrance, exit and pop uses today's cubic out, `1 - (1 - k) ** 3`.
- **The file:**
  - Every frame of a type clip is drawn at full frame size, with the text where it sits on screen.
  - FFmpeg writes it as `-c:v prores_ks -profile:v 4444 -pix_fmt yuva444p10le`, the codec and profile HyperFrames' files have, into `graphics/type/<16 hex>.mov`.
- **Downloads:** reuse `transcribe._download(url, dest, sha256)`. Its `TranscriptionError` and `OSError` (which covers `URLError`) become `TypeLibraryError`. Tests never touch the network: they use `file://` URLs or patch `faces._download`.
- **The cache** is `faces.CACHE_DIR = Path.home() / ".cache" / "frameflow" / "fonts"`. Tests patch it to a temporary folder.
- **Names:** style names match `^[a-z0-9][a-z0-9-]{0,62}$`, the world id pattern.
- **No commits during the tasks:**
  - One commit at the end, at Satwik's word, by path, with no co-author line.
  - Each file keeps its own line endings (check with Python's byte counts, because Git Bash grep can't see CR).
  - No personal paths in code, tests or fixtures.
- **Running one test:** `python -m unittest discover -s tests -p test_type_library.py -k <name>`. The tests don't import as `tests.test_x`.

## Review Focus

1. **A kit naming an installed font this PC doesn't have** (`"font": "Gill Sans"`): refused, naming the font. Not drawn in PicTex's Inter. → Task 4's `test_a_kit_font_that_is_not_installed_is_refused`.
2. **A catalog file name with brackets** (`Arimo[wght].ttf`): its URL is percent-quoted and its download is found in the cache. → Task 3's `test_file_names_with_brackets_are_quoted` and Task 4's `test_a_bracketed_file_downloads_and_is_found_again`.
3. **An Arabic or Hebrew word caption:** the line's first word sits at the right. → Task 6's `test_a_right_to_left_line_starts_at_the_right`.
4. **An emoji, or a script with no shipped face, offline:** refused, naming the Noto face it needs (`Noto Color Emoji`). Never a box. → Task 4's `test_an_emoji_offline_is_refused_naming_its_face`.
5. **Long text and corner places:** a 200-character card wraps inside its maximum width, and a small label in the top-right of a 9:16 frame stays inside the frame. → Task 5's `test_long_text_wraps_inside_the_frame`.

---

### Task 1: The pinned faces, the dependencies, and today's build time

**Files:**
- Modify: `requirements.txt`, `.github/workflows/ci.yml`
- Create: `library/type/fonts/<dir>/…` for Arimo, Archivo Black, Noto Sans and Noto Sans Devanagari, each with its licence file; `project/type_library/__init__.py`; `tests/test_type_library.py`

**Interfaces:**
- Produces:
  - `project.type_library.LIBRARY_DIR = REPO_ROOT / "library" / "type"`;
  - `class TypeLibraryError(Exception)`;
  - the shipped folders `library/type/fonts/<google/fonts folder name>/` (for example `arimo`, `notosansdevanagari`), holding the files exactly as google/fonts has them.

- [ ] **Step 1: Time today's build.** Copy `output/cards-reel` (it has a title, side cards and word captions) to a scratch folder outside the repository. Give one scene a `caption` in its `storyboard.json`, so all four kinds of text are in it. Then run `python -m project.produce <copy> --build`. Record the seconds and the clip counts it prints for the progress note. Keep the copy for Task 11.
- [ ] **Step 2: Clone google/fonts and pin its commit.** Shallow-clone it into a folder on E: outside the repository (`git clone --depth 1 https://github.com/google/fonts`) and note `git rev-parse HEAD`. This one checkout is used for the shipped faces here and for the catalog in Task 3.
- [ ] **Step 3: Copy the four families' folders' font files and licence files.** Copy them (`OFL.txt` or `LICENSE.txt`, whichever the folder has) into `library/type/fonts/<folder name>/`. Copy no `METADATA.pb` and no other files. Check the total is about 3 MB.
- [ ] **Step 4: Write the failing test** `test_shipped_faces_draw_and_carry_their_licence`. For each of the four folders, it asserts:
  - a licence file is beside the font;
  - `skia.Typeface.MakeFromFile` loads each font file;
  - `pictex.Canvas().font_family(path).font_size(40).render("Aa")` (with `"नमस्ते"` for Noto Sans Devanagari) has ink: some alpha above 0 in `to_numpy("RGBA")`.

  Run it: it fails, because PicTex isn't installed.
- [ ] **Step 5: Add the dependencies.** Add `pictex==2.3.0`, `skia-python==138.0` and `fonttools>=4.60` to `requirements.txt`, install them, and add `TypeLibraryError` and `LIBRARY_DIR` to `project/type_library/__init__.py`.
  - In `ci.yml`, the Linux FFmpeg step becomes `sudo apt-get install -y ffmpeg libgl1 libegl1`. skia-python's Linux wheel loads libGL.
- [ ] **Step 6: Run the test:** it passes.

---

### Task 2: Styles, `frameflow`, and the brand kit

**Files:**
- Create: `project/schema/type-styles.schema.json`, `library/type/styles.json` (only `frameflow` for now), `project/type_library/styles.py`
- Modify: `project/validate.py` (`SCHEMA_FILES["type_styles"]`), `project/hyperframes.py` (`brand_set`)
- Test: `tests/test_type_library.py`

**Interfaces:**
- Consumes: `TypeLibraryError`, `LIBRARY_DIR`.
- Produces:
  - `styles.DEFAULT = "frameflow"`;
  - `styles.load(slug: str | None) -> dict[str, dict]`: the library's styles, plus `projects/<slug>/type.json` when there is one. Both are validated as `"type_styles"`, and a clash of names is refused;
  - `styles.resolve(name: str, slug: str | None, kit: dict) -> dict`: the style with the kit applied. Its title setting gains `screen` (a colour or None) and `logo` (a Path or None);
  - `styles.video_slug(folder: Path) -> str | None`: the `"project"` in a video folder's `inputs.json`, when that file exists. A comment names produce's `INPUTS_FILE`; importing it would be circular. Captions (Task 6) and clips (Task 7) both use it to find a project's own styles;
  - `hyperframes.brand_set() -> dict`: only what the kit file sets, with its font and logo paths resolved, so `brand()` becomes `{**BRAND, **brand_set()}`.

**The setting, per kind** (`title`, `caption`, `card`, `words`), as the schema states it:
- **`face`:** `{"family": str, "weight": 100–900, "italic": bool (optional)}`.
- **`size`:** a number. `card` also has `sub_size`. `words` has no `size`; it has `lines: {"portrait": {"size", "chars"}, "landscape": {"size", "chars"}}`.
- **Letters:** `case` (`"as_written" | "upper" | "lower"`), `letter_spacing` (em) and `line_height`.
- **Colours:** `colour` and `accent`, as `#RRGGBB`.
- **`plate`:** `{"shape": "none" | "box" | "pill" | "bar", "colour", "opacity", "radius", "padding": [y, x]}`.
  - A `pill`'s radius is half its height.
  - A `bar` is the plate stretched to the frame's full width.
- **`outline`:** `{"colour": "#RRGGBB" | "contrast", "width"}`. `contrast` is black around light text and white around dark text, as `hyperframes.contrast` decides.
- **`shadow`:** `{"x", "y", "blur", "colour", "opacity"}`.
- **`place`:** one of the seven places, on `caption` and `words` only.
- **`entrance`:** `{"kind": "none" | "fade" | "rise" | "slide" | "pop" | "type_on", "seconds", "distance" (for rise and slide)}`.
- **`exit`:** `{"kind": "none" | "fade" | "reverse", "seconds"}`.
- **`words` only:**
  - `gap`, the space between words;
  - `word: {"pop": {"seconds", "from"} | null, "mark": "colour" | "box" | "none"}`.
- **Every style** also has `description` (one line) and `tags` (at least 3).

**`frameflow`**, with every value taken from `7957bdf`:
- **`title`:**
  - Arimo 700, size 96, `as_written`, letter spacing 0, line height 1.2, colour `#FFFFFF`, accent `#FFE14D`;
  - the plate: `{"shape": "box", "colour": "#101827", "opacity": 0.78, "radius": 22, "padding": [26, 44]}`;
  - entrance `{"kind": "rise", "seconds": 0.4, "distance": 90}`, exit `{"kind": "reverse", "seconds": 0.3}`.
- **`caption`:** the title's setting with size 60 and place `low`.
- **`card`:** the title's setting with size 60 and `sub_size` 38.
- **`words`:**
  - Archivo Black 400, `upper`, line height 1.15, colour `#FFFFFF`, accent `#FFE14D`, no plate, place `low`;
  - outline `{"colour": "contrast", "width": 10}`;
  - shadow `{"x": 0, "y": 6, "blur": 14, "colour": "#000000", "opacity": 0.55}`;
  - lines `{"portrait": {"size": 84, "chars": 14}, "landscape": {"size": 72, "chars": 28}}`, gap 16;
  - word `{"pop": {"seconds": 0.12, "from": 0.7}, "mark": "colour"}`;
  - entrance and exit `none`.

**The kit, in `resolve`:**
- **Its `font`** replaces every setting's face. A resolved face is `{"file": Path}` for a font file, `{"family": str, "weight", "italic"}` for a catalog family, or `{"installed": str}` for anything else. Task 4 checks that an installed name is real.
- **`text`** replaces every `colour`, and **`accent`** every `accent`.
- **`background`** replaces every plate's colour, keeping the style's opacity, and becomes the title's `screen`.
- **`logo`** becomes the title's `logo`.
- **`uppercase_captions`** sets `words.case` to `upper` when true and `as_written` when false.
- What the kit leaves out keeps the style's value.

- [ ] **Step 1: Write the failing tests:**
  - `test_the_library_styles_validate`: `styles.load(None)` holds `frameflow`, with the values above.
  - `test_a_project_style_that_reuses_a_library_name_is_refused`: a temporary `projects/<slug>/type.json` defines `frameflow`; patch `projects.PROJECTS_DIR`. The `TypeLibraryError` names the style and the file.
  - `test_an_unknown_style_is_refused_naming_the_known_ones`.
  - `test_the_kit_font_replaces_every_face`: a font file, a catalog family, an installed name.
  - `test_only_the_colours_a_kit_sets_replace_the_styles`: a kit with `accent` only keeps the style's `colour` and plate colour.
  - `test_a_kit_background_colours_the_plates_and_the_title_screen`.
  - `test_uppercase_captions_false_keeps_words_as_written`.
- [ ] **Step 2: Run them:** they fail, because there is no module.
- [ ] **Step 3: Write the schema, `styles.json` and `styles.py`, and split `brand()` into `brand_set()`.** `brand()`'s behaviour and its errors stay as they are.
- [ ] **Step 4: Run the new tests and `tests/test_hyperframes.py`:** they pass.

---

### Task 3: The catalog, and `find`

**Files:**
- Create: `project/type_library/catalog.py`, `project/type_library/__main__.py` (`catalog` and `find`), `library/type/catalog.json`
- Test: `tests/test_type_library.py`

**Interfaces:**
- Produces:
  - `catalog.read_metadata(text: str) -> dict[str, list]`. Every key maps to the list of its values, because any key may repeat. Values are `str`, `int`, `float`, or nested `dict[str, list]` for `{ … }` blocks;
  - `catalog.build(checkout: Path, commit: str) -> dict`;
  - `catalog.load() -> dict`: `catalog.json`, read once per process;
  - `catalog.find(cat: dict, tags: list[str] = (), kind: str | None = None, script: str | None = None) -> list[str]`: family names, best first.
- **The catalog's shape:** `{"commit": str, "families": {name: family}}`, written with one family per line so diffs read. Each family is:

```json
{"path": "apache/arimo", "kind": "sans", "licence": "Apache-2.0",
 "tags": {"/Expressive/Calm": 91.6}, "scripts": ["cyrillic", "latin"], "axes": {"wght": [400, 700]},
 "files": [{"name": "Arimo[wght].ttf", "style": "normal", "weight": 400, "url": "...", "sha256": "..."}],
 "licence_file": {"name": "LICENSE.txt", "url": "...", "sha256": "..."}}
```

- **Kinds:** `category` maps `SANS_SERIF`, `SERIF`, `DISPLAY`, `HANDWRITING` and `MONOSPACE` to `sans`, `serif`, `display`, `handwriting` and `mono`. Take the first when it repeats.
- **Licences:** the top folder gives them: `ofl` is `OFL-1.1` and `apache` is `Apache-2.0`.
- **URLs:** `https://raw.githubusercontent.com/google/fonts/<commit>/<path>/<quote(name)>`.
- **`tags/all/families.csv`:** read it with `csv`. The family is the first column, the tag is the column starting with `/`, and the weight is the last column.
- **`find`'s score:** the sum of a family's tag weights whose tag path contains any asked tag, case ignored. `kind` and `script` filter the list. Ties sort by name.
- **The commands:**
  - `python -m project.type_library catalog <checkout> [--commit SHA]` writes `library/type/catalog.json`. The commit defaults to `git -C <checkout> rev-parse HEAD`.
  - `python -m project.type_library find [--tag …] [--kind …] [--script …] [--limit 20]` prints one line per face: name, kind, its three heaviest tags, and how many scripts it covers.

- [ ] **Step 1: Write the failing tests:**
  - `test_read_metadata_reads_blocks_repeats_and_escaped_quotes`, with a sample that has two `fonts { }` blocks, repeated `subsets`, `axes { tag: "wght" min_value: 400.0 max_value: 700.0 }`, and `copyright: "Copyright 2020 The \"Arimo\" Project"`.
  - `test_build_reads_ofl_and_apache_and_skips_ufl_and_cc_by_sa`, on a temporary tree that copies google/fonts' layout with small fake font files. It asserts `kind`, `licence`, `scripts`, `axes`, the tags from the csv, each file's sha256 and the licence file.
  - `test_file_names_with_brackets_are_quoted`: the url ends `Arimo%5Bwght%5D.ttf`.
  - `test_find_ranks_by_tag_weight_and_filters_kind_and_script`.
- [ ] **Step 2: Run them:** they fail.
- [ ] **Step 3: Implement `catalog.py` and the two commands.**
- [ ] **Step 4: Run the tests:** they pass.
- [ ] **Step 5: Build the real catalog** from Task 1's checkout. Check that:
  - it has about 1,700 families;
  - `Arimo`, `Archivo Black`, `Noto Sans`, `Noto Sans Devanagari` and `Noto Color Emoji` are in it;
  - its size is a few MB.
- [ ] **Step 6: Check the shipped faces against the catalog.** Write `test_shipped_faces_match_the_catalog`, which asserts that every file in `library/type/fonts/` has its catalog sha256, and run it: it passes.

---

### Task 4: Faces: shipped, cached or downloaded, and the fallback chain

**Files:**
- Create: `project/type_library/faces.py`
- Test: `tests/test_type_library.py`

**Interfaces:**
- Consumes: `catalog.load()`, `transcribe._download`.
- Produces:
  - `faces.CACHE_DIR`;
  - `faces.face_file(family: str, weight: int = 400, italic: bool = False) -> Path`;
  - `faces.resolve_face(face: dict) -> Path | str`: a file path, or an installed family's name;
  - `faces.chain(text: str, face: Path | str) -> list[Path | str]`: the face first, then each Noto face the text needs;
  - `faces.file_digest(path: Path) -> str`: memoised on the path and its mtime.

**Picking a file:** take the file with the asked style (`italic` or `normal`). If it is variable with a `wght` axis that covers the weight, PicTex applies the weight. Otherwise take the static file of the nearest weight.

**Where it comes from:** `LIBRARY_DIR / "fonts" / <folder>` first, then `CACHE_DIR / <folder>`. Otherwise download the font file and its licence file into the cache, each hash-checked.

**Coverage:** check every character except whitespace and category `Cf` (ZWJ, variation selectors) with skia: `Typeface.unicharsToGlyphs`, where 0 is missing.
- This uses skia's own lookup rather than fontTools' cmap, so one code path serves files and installed fonts. fontTools stays for script names and `.woff` files.

**Fallback,** for each character the faces so far lack, in this order, taking only families in the catalog, and the first that covers it:
1. `Noto Sans`;
2. the Noto face for its script: `{"Hani": "Noto Sans SC", "Hira": "Noto Sans JP", "Kana": "Noto Sans JP", "Hang": "Noto Sans KR"}`, or else `f"Noto Sans {fontTools.unicodedata.script_name(script)}"`;
3. `Noto Sans Symbols`, `Noto Sans Symbols 2`, `Noto Sans Math`, `Noto Color Emoji`.

A character none covers is refused, with the character, the text and the faces tried named.

**A kit's font:**
- **A `.woff` or `.woff2` file** that skia can't load is converted with `fontTools.ttLib.TTFont` (flavor set to None) to `CACHE_DIR / "kit" / <digest>.ttf`. A fontTools failure, such as woff2 without brotli, is refused, asking for a `.ttf` or `.otf`.
- **An installed name** must come back from `skia.FontMgr().matchFamilyStyle(name, skia.FontStyle())` with the same family name, case ignored.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_shipped_face_is_used_without_the_network`: `_download` patched to fail.
  - `test_a_bracketed_file_downloads_and_is_found_again`: a temporary catalog whose urls are `file://` paths to copies of a shipped face. The second call doesn't download.
  - `test_a_hash_mismatch_is_refused_and_nothing_is_kept`.
  - `test_an_offline_face_is_refused_naming_it`.
  - `test_a_licence_file_arrives_with_every_download`.
  - `test_devanagari_falls_back_to_noto_sans_devanagari`: Archivo Black and `"नमस्ते"` give `[archivo, notosansdevanagari file]`.
  - `test_an_emoji_offline_is_refused_naming_its_face`: `"Hi 😀"`, with an empty cache and `_download` failing. The error names `Noto Color Emoji`.
  - `test_a_character_no_face_covers_is_refused`: a private-use character, U+E000.
  - `test_the_nearest_static_weight_is_chosen`.
  - `test_a_family_not_in_the_catalog_is_refused_naming_it`: a project style may name any face, and only catalog families are drawn.
  - `test_a_kit_font_that_is_not_installed_is_refused`.
- [ ] **Step 2: Run them:** they fail.
- [ ] **Step 3: Implement `faces.py`.**
- [ ] **Step 4: Run them:** they pass.

---

### Task 5: Drawing cards, and the position check

**Files:**
- Create: `project/type_library/draw.py`, `tests/test_type_positions.py`
- Test: `tests/test_type_library.py`

**Interfaces:**
- Consumes: a resolved setting from Task 2 and `faces.chain` from Task 4.
- Produces:
  - `draw.card_image(text: str, setting: dict, layout: str, width: int, height: int, *, subtitle: str | None = None, price: str | None = None, place: str | None = None, size: str = "regular", shown: str | None = None) -> np.ndarray`. It returns one RGBA frame at rest. `layout` is `"title" | "lower" | "lower_third" | "product"`, and `shown` is the text so far, for type-on. A `place` given here (a scene caption's `caption_style`, or a label's own) wins over the setting's `place`, which wins over `low`;
  - `draw.card_movie(text, setting, layout, width, height, fps, duration, folder, **same keywords) -> Path`;
  - `draw.write_mov(frames: Iterable[np.ndarray], out: Path, width: int, height: int, fps: float) -> Path`;
  - `draw.contrast(colour: str) -> str`, moved from `hyperframes.py`.

**Layout,** copied from `card_html` at `7957bdf`, through PicTex's `absolute_position` and `translate("-50%")`:
- **Insets:** 6% of the width in from the sides. The top is at 12% of the height in a reel and 4% otherwise. The bottom is at 11%.
- **`title`:** centred.
- **Side cards:** at the left, 6% in, with their bottom 39% (reel) or 26% (otherwise) up the frame.
- **Alignment:** left for `*_left` and side cards, right for `*_right`, centre otherwise.
- **Maximum width:** 84% of the width, or 45% for side cards in a frame that isn't a reel.
- **`lower_third`:** a left bar of `10u` in the accent colour.
- **`product`'s price:** a tag `12u` below the text, with padding `12u`/`26u`, radius `12u`, the accent as its background and `contrast(accent)` as its colour.
- **`.sub`:** at `sub_size`, weight 400.
- **`title`'s logo:** above the text, at most `240u` high, with the plate's top padding below it.
- **`title`'s `screen`:** fills the frame under the card and doesn't move with it.

**Entrances and exits** move the drawn card. Draw it once, then place it per frame with skia: translate, scale about the card's centre, and multiply its alpha. `k` runs from 0 to 1 over the entrance's seconds, and back down over the exit's.
- **`fade`:** alpha only.
- **`rise`:** alpha, and `(1 - ease) * distance * unit` down.
- **`slide`:** alpha, and that far from the left.
- **`pop`:** alpha, and scale `0.7 + 0.3 * ease`.
- **`type_on`:** draws the text again with `ceil(k * steps)` steps shown. A step is one character together with the category-`M` marks after it.
- **`reverse`:** plays the entrance backwards over the exit's seconds.

**The cache name:** the first 16 hex characters of the sha256 of this JSON, with sorted keys:
- `"type-1"`;
- the setting;
- the text, the keywords, the layout, the width, height, fps and duration;
- `file_digest` of every file in the chain (or the installed name).

Wrap PicTex calls in `warnings.catch_warnings()` with `simplefilter("error", FontNotFoundWarning)`.

- [ ] **Step 1: Write the failing position check in `tests/test_type_positions.py`.**
  - For each aspect (16:9 at 1920×1080, 9:16 at 1080×1920, 1:1 at 1080×1080), draw `card_image("TAG", frameflow.caption, "lower", …)` for each of the seven places and both sizes. Draw also the title and both side cards (a `lower_third` with a subtitle, and a `product` without a price).
  - Find the plate's box from the alpha channel and compare it with the box `card_html` gives, within 3 px.
  - **The expected box** comes from today's CSS: the anchor edges above, and the height `1.2 * round(S * u) + 2 * round(26 * u)` for one line at size S (`+ 1.2 * round(38 * u)` with a subtitle). Halve `u` for `small`.
  - Name the test per case, through `subTest(aspect=…, place=…, size=…)`.
- [ ] **Step 2: Write the failing drawing tests:**
  - `test_a_card_movie_is_transparent_prores_of_the_right_length`: ffprobe gives `prores`, profile `4444`, a `yuva` pixel format, `round(d * fps)` frames, and the rate.
  - `test_a_card_rises_and_fades_in_as_today`: at t = 0.2 s at 30 fps, `ease = 0.875`. The plate's top is `round(0.125 * 90 * u)` px below its resting place (±1), and its alpha is `0.875 * 0.78 * 255` (±3). At `d - 0.15` it is the same.
  - `test_the_same_card_is_not_drawn_twice`.
  - `test_a_variable_face_draws_bold_at_700`: Arimo at 700 has more ink than at 400.
  - `test_long_text_wraps_inside_the_frame`: 200 characters at 9:16, and a small `top_right` label. All ink is inside the frame and inside the maximum width.
  - `test_type_on_shows_more_text_each_step`.
  - `test_a_title_screen_stays_put_while_the_card_rises`.
- [ ] **Step 3: Run them:** they fail.
- [ ] **Step 4: Implement `draw.py`'s card half, and move `contrast` into it.**
- [ ] **Step 5: Run both files:** they pass.

---

### Task 6: Drawing word captions

**Files:**
- Modify: `project/type_library/draw.py`, `project/captions.py`
- Test: `tests/test_type_library.py`, `tests/test_type_positions.py`, `tests/test_captions.py`

**Interfaces:**
- Consumes: `captions.lines` (unchanged) and Task 5's `write_mov`.
- Produces:
  - `draw.words_movie(found: list[dict], setting: dict, width: int, height: int, fps: float, folder: Path, at: float | None = None) -> tuple[Path, list[int]]`: one file with every line back to back, and each line's frame offset in it, as `captions.page` gave;
  - `captions.add(ir, runs, folder, at=None, style="frameflow") -> int`. It draws with `styles.resolve(style, styles.video_slug(folder), hyperframes.brand_set())`. Its clips are `{"generator": "type", "style": style, "text": …}` with their source set;
  - `follow_cut` keeps the style its caption clips carry.

**Drawing a line:**
- **Direction:** a line is right to left when `bidi.get_base_level(text) == 1` (python-bidi). Its words are then laid out in reverse order.
- **Slots:** each word has a slot the size of its full-size content box. Measure it once with PicTex's `CropMode.CONTENT_BOX`.
- **The line** is a `Row` of slots with `gap * u` between them, wrapped at 86% of the width and centred.
- **A slot** holds its word centred, at `font size * scale`. That is how CSS's `transform: scale` pops a word without moving the others.
- **Unsaid words** are drawn transparent, so they keep their room.
- **The said word:**
  - with `mark: "colour"`, it is in the accent;
  - with `"box"`, it sits on an accent plate, with `contrast(accent)` text;
  - with `"none"`, it is unmarked.
- **The pop** scales a word from `from` to 1 over its `seconds`, eased.
- **Reuse:** renders are memoised by (line, words said, each popping word's scale rounded to 0.01). Unchanged frames reuse the last array.
- **Place:** `low` keeps `captions.page`'s line middle, 68% down a reel and 84% otherwise. `at` overrides it, as `overlay.split` does today. The other six places use Task 5's insets.

**Clean-up:** `captions._PAGE` and `captions.page` are deleted, with their tests in `test_captions.py`. Those tests become Task 6's.

- [ ] **Step 1: Write the failing tests:**
  - `test_words_sit_where_captions_page_put_them`, in the position file: a line of capitals at 16:9, 9:16 and 1:1. The ink's horizontal centre is within 3 px of `w / 2`, and its vertical centre within `round(6 * u)` of `round(h * 0.84)`, or `0.68` for a reel.
  - `test_the_said_word_changes_on_its_frame`: two words at frames 0 and 15 at 30 fps. Frame 14 shows word 1 in the accent and word 2 not at all. Frame 15 shows word 2 in the accent and word 1 in the text colour.
  - `test_a_word_pops_from_seven_tenths`: on its first frame, the word's ink is 0.7 × as wide as at rest (±4%).
  - `test_a_hindi_line_draws_in_devanagari`: the frame's ink width matches the same text drawn directly in Noto Sans Devanagari by PicTex (±2 px). It runs with `pictex.text.typeface_loader.TypefaceLoader.load_for_grapheme` patched to raise, which proves PicTex never searched the system's fonts.
  - `test_a_right_to_left_line_starts_at_the_right`: `"שלום עולם"`, with the words face set to Arimo, which covers Hebrew. The first word's ink, alone on its first frame, is right of centre.
  - `test_captions_add_makes_type_clips_in_the_style`.
  - `test_follow_cut_keeps_the_captions_style`.
- [ ] **Step 2: Run them:** they fail.
- [ ] **Step 3: Implement the words half of `draw.py` and switch `captions.add` and `follow_cut` over.**
  - `lines` takes its `chars` from `setting["lines"]["portrait" if w <= h else "landscape"]`.
  - `captions` no longer imports `hyperframes`, except for `brand_set()`.
- [ ] **Step 4: Run `test_type_library.py`, `test_type_positions.py` and `test_captions.py`:** they pass.

---

### Task 7: IR 0.4.0, `type` clips, and HyperFrames for compositions only

**Files:**
- Create: `project/type_library/clips.py`
- Modify:
  - `project/schema/ir.schema.json`: the `generator` enum gains `type`, `schema_version` is `0.4.0`, and the `generator` and `style` descriptions are updated;
  - `project/validate.py`: `IR_SCHEMA_VERSION = "0.4.0"` and the migration;
  - `project/hyperframes.py`: delete `card_html`, `_CARD`, `brand_css` and `brand_files`. `render_clip` refuses a clip without a composition;
  - `project/produce.py`, `project/operations.py`, `project/edit.py`, `project/first_cut.py`, `project/shorts.py`.
- Test: `tests/test_validate.py`, `tests/test_type_library.py`, `tests/test_operations.py`, `tests/test_hyperframes.py`, `tests/test_produce.py`

**Interfaces:**
- Consumes: `styles.resolve`, `draw.card_movie`, `hyperframes.brand_set`.
- Produces: `clips.render_generated(ir: dict, folder: Path) -> dict`, which gives every `generator: "type"` clip without a source its file and changes `ir` in place, as `hyperframes.render_generated` does.
  - **The project** is `styles.video_slug(folder)`.
  - **The style** comes from the clip's `style`. Without one, it is `frameflow`.
  - **`generator_params`** `place`, `size`, `subtitle` and `price` pass to `draw.card_movie` as its keywords.
  - **The kit** is `hyperframes.brand_set()`, so produce's `kit_file` block still applies.
  - **The layout** is `generator_params.layout`: `"title"`, `"lower"` (scene captions and labels), `"lower_third"` or `"product"`.

**The migration,** in `_check_ir_version`:
- A document at `0.2.0` or `0.3.0` becomes `0.4.0`.
- Every clip with `generator: "hyperframes"` and no `generator_params.composition` becomes `generator: "type"` with `style: "frameflow"` (unless it has a style). Its source, if it has one, is kept.

**Callers:**
- **`produce.build_ir`:**
  - Titles, scene captions and cards become `{"generator": "type", "style": board.get("type", "frameflow"), …}` with today's `generator_params`.
  - Compositions and the overlay stay `hyperframes`.
  - `captions.add` gets `style=board.get("type", "frameflow")`.
- **`produce._build`:**
  - It calls `clips.render_generated` when there is any `type` clip without a source, under the step `"Drawing titles, cards and captions"`.
  - It calls `hyperframes.render_generated` only when there is a `hyperframes` clip without a source, under the step `"Rendering compositions with HyperFrames"`.
  - The step at line 934 becomes `"Drawing word-by-word captions"`. Grep `app/src` for the old step texts first, and change any match with them.
- **`operations.add_graphics`:** a text graphic is `generator: "type"`, with the style of the first `type` clip in the IR, or `frameflow` if there is none. A composition stays `hyperframes`.
- **`edit.apply_change`:** it calls both renderers, the way `_build` does.
- **The catch lists:** `TypeLibraryError` joins `HyperFramesError` in those of `produce`, `first_cut`, `edit` and `shorts`.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_0_3_0_project_moves_up_and_its_text_clips_become_type`: a text clip, a composition clip and a caption clip with a source. The composition is unchanged, and the caption keeps its source.
  - Update `test_validate.py`'s three `"0.3.0"` assertions to the new version, keeping what they check.
  - `test_render_generated_draws_type_clips_and_leaves_compositions`.
  - `test_a_video_without_compositions_needs_no_npx`: `hyperframes._npx` patched to raise, and both renderers run over an IR of titles, captions and cards.
  - `test_hyperframes_refuses_a_text_clip`.
  - `test_add_graphics_takes_the_videos_style`, in `test_operations.py`. Its fixtures with `"hyperframes"` text clips become `"type"`.
  - In `test_produce.py`: `build_ir` gives `type` clips in the storyboard's style.
- [ ] **Step 2: Run them:** they fail.
- [ ] **Step 3: Implement it.** Delete `test_hyperframes.py`'s `card_html` tests; their cases live in `test_type_positions.py` now.
- [ ] **Step 4: Run the whole suite** (`python -m unittest discover -s tests`): it passes. Only the usual tests skip for OpenShot, Piper and whisper.

---

### Task 8: The storyboard's `type` and `labels`, worlds, and the direction

**Files:**
- Modify:
  - `project/schema/storyboard.schema.json`: `type`, `labels`, and the descriptions that name HyperFrames for text;
  - `project/schema/world.schema.json` and `project/schema/direction.schema.json`: an optional `type` with the style-name pattern;
  - `project/schema/brand.schema.json`: the `font` description;
  - `project/produce.py`: `check_storyboard`, `build_ir` and `_storyboard_request`;
  - `project/direction.py`: `choose` and `storyboard_section`;
  - `project/projects.py`: `check`;
  - `creative/world-format.md`.
- Test: `tests/test_produce.py`, `tests/test_direction.py`, `tests/test_projects.py`

**Interfaces:**
- Consumes: `styles.load(slug)`.
- **The storyboard:**
  - `type: str`.
  - `labels: [{"text", "place"?, "size"?, "scenes"?: [first, last]}]`. `place` and `size` take the enums `caption_style` has. `scenes` counts from 1, and covers the whole video when absent.
- **Labels in the IR:** each label is a clip on its own track, `{"id": f"Label {n}", "type": "graphics"}`, placed after `Graphics` and before `Captions`. Its generator is `type`, its layout `lower` with its `place` and `size`, and it runs from the start of scene `first` to the end of scene `last`, using `spans`.
- **The direction:** `choose()` copies a world's front-matter `type` into `direction.json`. When there is one, `storyboard_section` adds the line "Set the storyboard's `type` to `<name>`, the style its world names."
- **Rule 4 becomes:** "The brand kit's font and colours bind titles, cards and captions, and the direction works within them: placement, size, case, behaviour. When the kit names no font, the direction's face comes from its style."
- **The request** gains a `## Type` section:
  - one line per style from `styles.load(slug)`: `` `name`: description (tags) ``;
  - then: leave `type` out for `frameflow`; put a world's held title in `labels`; an overlay is for layouts.
  - The brand note keeps its wording about compositions.

- [ ] **Step 1: Write the failing tests:**
  - `test_an_unknown_type_is_refused_naming_the_styles`.
  - `test_a_label_with_scenes_out_of_range_or_reversed_is_refused`.
  - `test_a_label_in_the_bottom_right_of_a_reel_is_refused`, like `caption_style`'s rule.
  - `test_labels_become_type_clips_across_their_scenes`: two labels at once get two tracks.
  - `test_the_request_lists_every_style_with_its_description`.
  - `test_a_world_type_reaches_the_direction_and_the_request`.
  - `test_a_world_naming_an_unknown_style_is_a_problem`, in `projects.check`.
- [ ] **Step 2: Run them:** they fail.
- [ ] **Step 3: Implement it, and update `world-format.md`.** In `world-format.md`, the Type section says the front matter's `type` names the style behind it.
- [ ] **Step 4: Run the whole suite:** it passes.

---

### Task 9: `preview` and the contact sheet

**Files:**
- Modify: `project/type_library/__main__.py`
- Test: `tests/test_type_library.py`

**Interfaces:**
- Consumes: `draw.card_image` and the words drawing from Task 6, through a `draw.words_image(text: str, setting: dict, width: int, height: int, said: int) -> np.ndarray` that this task adds.
- **`python -m project.type_library preview <style or family> [--text …] [--size 16:9|9:16|1:1]`**
  - It writes `output/type-preview/<name>-<kind>.png` for `title`, `caption`, `card` and `words`.
  - A family name is drawn as `frameflow` with that face in every setting.
- **`preview --all`** writes `output/type-preview/contact-sheet.png`:
  - every style as one 16:9 tile, with the title, a caption, a lower third and a word line (its second word said) in its four quarters;
  - each tile scaled to 480×270, with the style's name under it, four tiles to a row.

- [ ] **Step 1: Write the failing tests:**
  - `test_preview_writes_one_png_per_kind`.
  - `test_preview_of_a_family_uses_that_face`.
  - `test_the_contact_sheet_has_a_tile_per_style`: the image height is `ceil(n / 4)` rows.
- [ ] **Step 2: Run them:** they fail.
- [ ] **Step 3: Implement it.**
- [ ] **Step 4: Run them:** they pass.

---

### Task 10: The other styles, confirmed by Satwik

**Files:**
- Modify: `library/type/styles.json`
- Possibly add: shipped faces, only if a style is to be tested on CI. Otherwise styles use catalog faces that download on first use.

- [ ] **Step 1: Write about 40 styles with impeccable's `typeset`.** They range across editorial serif, condensed label, bold creator captions, clean tech, handwritten, mono, broadcast lower thirds, magazine, quiet luxury, loud sports, and a Devanagari-first style.
  - Each has a one-line description and at least three tags in Frameflow's words.
  - Every face is a catalog family. Choose with `find`, and check each with `preview` before writing it.
  - Word-caption lines set their own `chars` per orientation, fitted to their face and size.
- [ ] **Step 2: Run `test_the_library_styles_validate`** and a check that every style's faces are in the catalog: `test_every_style_face_is_in_the_catalog`.
- [ ] **Step 3: Draw the contact sheet** with `preview --all`. Send it to Satwik with `SendUserFile` and wait.
  - Change what he asks for. If Archivo Black doesn't hold up, replace it in `frameflow`'s `words` with the heavy face he picks, and run Task 6's position test again.
  - Nothing in this task is final until he confirms.

---

### Task 11: Docs, the real build, and the record

**Files:**
- Modify:
  - `.claude/skills/produce/SKILL.md` and `.claude/skills/edit/SKILL.md`: their lines on titles, reference overlays and HyperFrames;
  - `README.md`: graphics, Node.js ("only for composition scenes and layout overlays") and the file table, which gains `project/type_library/` and `library/type/`;
  - `docs/ENGINEERING.md`;
  - the docstrings of `hyperframes.py` and `captions.py`.

- [ ] **Step 1: Update the docs.** Text is named as drawn from a style; HyperFrames as compositions and layout overlays only.
- [ ] **Step 2: The real build.** Build Task 1's scratch copy again with `--build`, with `npx` hidden from `PATH` for the run. Check:
  - it builds;
  - `python -m project.produce <copy> --render` writes a preview that plays;
  - the picture check (`--look-at`) passes;
  - every caption, title and card clip is a `type` clip.

  Record the seconds against Task 1's.
- [ ] **Step 3: Run the whole suite one last time:** it passes.
- [ ] **Step 4: Update the vault** (`D:\obsidian\frameflow`, by `D:\obsidian\AGENTS.md`):
  - `4 progress/status.md`, and the milestone note for R2;
  - a decision note for Satwik's style confirmation;
  - the two build times.
- [ ] **Step 5: Ask Satwik to commit.** The commit is by path: everything this plan created or changed, and nothing else (`docs/superpowers/specs/2026-12-03-easy-flow-quality-design.md` stays out). It has no co-author line. Push only if he asks, then look at the CI run once.
