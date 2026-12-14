# R2: The type library

**Date:** 2026-12-12 · **Status:** draft, for Satwik's approval · **Master plan:** step R2 of `docs/superpowers/plans/2026-11-27-remaining-work.md` · **Parent design:** the R2 section of `docs/superpowers/specs/2026-12-07-own-engine-and-exports-design.md` · **Builds on:** R1, `docs/superpowers/specs/2026-12-07-renderer-design.md`, merged in `7957bdf`

## Intent

Every piece of text in a Frameflow video is HTML that HyperFrames renders. HyperFrames runs through `npx` and a headless browser, takes about 25 s to start each render, and writes transparent `.mov` files set in Arial and Arial Black. Neither of those faces can ship with Frameflow, and they aren't on every PC. Text reaches a video six ways:

- **Title scenes:** `visual.type: "title"`, drawn by `hyperframes.card_html` with layout `"title"`.
- **Scene captions:** `scene.caption`, a `"lower"` card. The storyboard's `caption_style` gives its place (seven) and size (two).
- **Side cards:** `scene.cards`, product cards and lower thirds.
- **Word captions:** `spoken_captions`, drawn by `captions.page`. One render holds every line back to back, and each caption clip plays its own span of it.
- **Composition scenes:** `visual.type: "composition"`, HyperFrames folders the agent writes.
- **The overlay:** HTML drawn over the whole video. Some overlays are real layouts (run `reference-swap`'s tier list). Others are only type: run `perfect-grey-henley`'s overlay is one centred title held over the reel.

A world's Type section ("a small condensed sans, upper case, set in a corner") is prose with nothing behind it. Direction rule 4 (`project/direction.py`) lets a direction's own face in only through an overlay composition, with its font file copied beside it.

R2 gives Frameflow its own type: a large library of open-licence faces and named styles, drawn by Frameflow itself. Worlds and directions can then choose real type from a real range ("i need a large library", Satwik, 2026-12-12), and HyperFrames is left with the layouts it's actually for.

## Goals

- **A large library of faces:** every family under the OFL or Apache licence in [google/fonts](https://github.com/google/fonts), about 1,700, listed in a catalog. A few ship in the repository and the rest download the first time a video needs them, each with its licence file.
- **Named styles.** About 40 to start. Each sets all of a video's text at once ("one name for the whole video", Satwik, 2026-12-12).
- **A video names its style** in the storyboard. A world names its own, the direction carries it into the storyboard, and the brand kit's font and colours still win.
- **Frameflow draws text from a style:** every title, scene caption, side card, held line and word caption.
  - The default style, `frameflow`, is today's look set in open faces.
  - Text sits where it sits today.
- **Text in any language is drawn correctly.** HarfBuzz shaping and right-to-left lines are included, and characters a face lacks come from Noto.
- **HyperFrames only for composition scenes and layout overlays** ("A, keep HyperFrames for compositions only", Satwik, 2026-12-12). A video without those builds without `npx`.
- **The agent can find faces and see them:** a find command and a preview command.

## Non-goals

- **Composition scenes and layout overlays.** They stay HyperFrames.
- **Editable text in other editors' exports** (R3). Text reaches every export as the `.mov` it reaches the renderer as.
- **The sound library** (R4), beyond leaving room beside `library/type/`.
- **Faces from outside google/fonts.** Fonts from The League of Moveable Type, Velvetyne or Fontsource's extras can come later in the same catalog format.
- **Choosing a style in the app** (phase 6).
- **Changing how word captions are grouped into lines or timed** (`captions.lines`, `follow_cut`).

## Anti-goals

- **A face in the library without a licence that allows commercial use and redistribution, or a face that travels without its licence file.** (The parent design's anti-goal.)
- **A video that draws differently on another PC.**
  - Faces come only from the repository and the catalog, never from fonts installed on the machine.
  - A face that isn't downloaded, with no network to fetch it, is refused with the face named, never swapped.
- **Text that draws wrong without saying so:** boxes for missing characters, or broken Hindi. A character no face in the chain covers is refused, with the text and face named.
- **A style that overrides the brand.** The kit's font and its colours always win.
- **A test that needs the network.**

## Constraints

- **The repository is public and GPLv3.**
  - Each new dependency's licence must allow that: PicTex (MIT), skia-python (BSD-3), stretchable (MIT), uharfbuzz (Apache-2.0), python-bidi (LGPL-3.0), fontTools (MIT).
  - Faces are OFL or Apache only. The `ufl/` and `cc-by-sa/` folders of google/fonts are left out.
- **CI** (`.github/workflows/ci.yml`) runs Ubuntu and Windows on Python 3.13 with `pip install -r requirements.txt`.
  - PicTex goes into `requirements.txt`, so its tests run on CI.
  - Every dependency named above has Windows and Linux wheels for Python 3.13.
- **Downloads follow `project/transcribe.py`'s pattern** (`_download(url, dest, sha256)`). They come from one pinned google/fonts commit, and each file is checked against its hash.
- **No personal paths, and each file keeps its own line endings.**

## Approaches

**Where the faces live.** Satwik picked B ("B with PicTex", 2026-12-12).
- **A. Every face in the repository:** gigabytes, with CJK at about 18 MB a face. Rejected.
- **B. A catalog in the repository**, a few faces shipped, and the rest downloaded on first use, hash-checked and with their licences. Picked.
- **C. 30 to 50 hand-picked faces in the repository:** small, but not a large library.

**What draws the text.**
- **[PicTex](https://github.com/francozanardi/pictex)** (MIT), picked. It draws styled text to images with CSS-like boxes on skia-python, HarfBuzz and Taffy layout.
  - It covers padding, plates with rounded corners, rows, shadows, outlines and gradients.
  - It handles right-to-left text and returns NumPy arrays.
  - Today's cards are CSS, so they carry over nearly line for line.
  - Risk: one maintainer, and 2.0 changed its API. It is pinned, and skia-python sits underneath if it stalls.
- **skia-python directly:** fewer packages, but box layout, fallback and right-to-left would be ours to write.
- **Pillow:** its Windows wheels have no raqm, so Hindi and Arabic shape wrong. Rejected.
- **libass,** through FFmpeg: good for karaoke captions, awkward for plates sized to the text. Rejected.

**What a style covers.**
- **One name for the whole video** (Satwik, picked): it keeps title, captions and cards matched, and the agent makes one choice.
- **One name per kind of text:** more range, more choices to get wrong.

**Prior art.** [pycaps](https://github.com/francozanardi/pycaps) (MIT, by PicTex's author) is a model for the vocabulary of entrances and word highlights, not a dependency. It brings its own Whisper and pipeline.

## The design

### The library folder

```
library/type/
  catalog.json        every OFL and Apache family in google/fonts at one commit
  styles.json         the named styles
  fonts/<family>/     the faces that ship, each with its licence file
```

`library/` leaves room for the sound library beside it.

### The catalog

- **Built by a command**, `python -m project.type_library catalog <google/fonts checkout>`, from:
  - each family's `METADATA.pb`;
  - `tags/all/families.csv`;
  - the folder its licence puts it in.
- **For each family it records:**
  - name and kind (sans, serif, display, handwriting, mono);
  - Google's weighted tags (`/Expressive/Calm`, 91.6);
  - the scripts it covers (its `subsets`);
  - its weights, styles and variable axes;
  - its licence;
  - each font file and its licence file, with a download address at the pinned commit and a sha256.
- **The pinned commit** is written in the catalog.

### Faces in the repository

So a build works offline and tests never download, these ship in `library/type/fonts/`, each with its `OFL.txt`:

- **Arimo** (0.5 MB). It is drawn to Arial's measurements, so titles, captions and cards keep today's widths and line breaks.
- **Archivo Black** (0.1 MB), the heavy face in place of Arial Black for word captions.
- **Noto Sans** (2 MB), for Latin, Greek and Cyrillic.
- **Noto Sans Devanagari** (0.6 MB), so Hindi works offline and is tested on CI.

That's about 3 MB in all.

### Faces on first use

- **Where they go:** any other face goes into `~/.cache/frameflow/fonts/<family>/` the first time a video needs it, with its licence file. That includes the Noto faces for other scripts and Noto Color Emoji.
- **Checks:** each file is checked against the catalog's hash, and a mismatch is refused.
- **Offline:** a face that isn't there, with no network, is refused with the face and the style named.
- **Copies:** wherever Frameflow copies a face, its licence file goes with it.

### Styles

`styles.json` holds named styles, checked against `project/schema/type-styles.schema.json`. Each style has a one-line description and tags in Frameflow's words; the storyboard request lists them so the agent can choose. A style has one setting for each kind of text:

- `title`: title scenes;
- `caption`: scene captions and held lines;
- `card`: product cards and lower thirds;
- `words`: word captions.

Each setting holds:

- **face:** a catalog family, plus weight;
- **size:** a share of the frame's short side, as today's `unit` is `min(w, h) / 1080`;
- **case, letter spacing and line height;**
- **colour and accent;**
- **plate:** none, box, pill or bar, with colour, opacity, corner radius and padding;
- **outline and shadow;**
- **place:** today's seven for scene captions, held lines and word captions. Titles stay centred, and cards stay at today's spot on the left;
- **entrance and exit:**
  - entrances are none, fade, rise, slide, pop or type-on;
  - exits are none, fade, or the entrance in reverse;
  - each has its length.

`words` also sets:

- the longest line, in characters, for portrait and for landscape;
- how the word being said shows: accent colour, a pop, or a box behind it.

**`frameflow`** is today's look set in Arimo and Archivo Black, with every number taken from `hyperframes.card_html` and `captions.page` at `7957bdf`:

- sizes 96, 60 and 38 at 1080;
- the plate `rgba(16,24,39,.78)`, and the accent bar and price tag;
- the rise of 90 over 0.4 s and the 0.3 s exit;
- the word pop of 0.12 s from 0.7;
- the 14 and 28 character lines.

It is the default, and the style the position check compares against.

**The other styles,** about 40, are written with impeccable's `typeset`. They range across editorial serif, condensed label, bold creator captions, clean tech, handwritten, mono and others. Satwik sees them all on one contact sheet and confirms them before they're committed.

**A project's own styles** go in `projects/<slug>/type.json`, in the same format and built from catalog faces. A project style that reuses a library style's name is refused, so a name always means one thing.

### How a video gets its style

- **The storyboard** gains `type: "<style name>"`, and leaving it out means `frameflow`.
  - `caption_style` still sets a scene caption's place and size, over the style's.
  - The 9:16 rule against the bottom-right quarter stays.
- **Held lines.** The storyboard gains `labels`: text held across scenes, drawn in the style's `caption` setting. Each is `{text, place, size, scenes: [first, last]}`, with scenes counted from 1, and without `scenes` it covers the whole video.
  - It enters once and leaves once.
  - It takes over from type-only overlays like henley's. An overlay stays for layouts.
- **A world** names its style in its front matter (`"type": "care-label"`), so its Type section has a real setting behind it. The direction carries the name into the storyboard. `creative/world-format.md` says so.
- **Direction rule 4** becomes: the kit's font and colours bind titles, cards and captions. When the kit names no font, the direction's face comes from its style.
- **The brand kit.**
  - Its font replaces the face in every setting. Its `font` can be a font file, a catalog family, or, as today, the name of a font installed on this PC. That's the creator's own choice, so the rule against installed fonts covers fallback only.
  - Only the colours a kit actually sets replace the style's.
  - `uppercase_captions`, the background behind titles and cards, and the logo on titles work as they do now.
- **`edit`'s added text cards** (`operations.add_graphics`) use the style the video's text clips already carry, or `frameflow` if they carry none.

### Drawing

- **PicTex is pinned** to one release (2.3.x), with skia-python 138.
- **Titles, scene captions, side cards and held lines.**
  - The card is drawn once.
  - Its entrance and exit are made frame by frame by moving, scaling and fading that one image. Type-on is the exception and is drawn again for each step.
  - The entrance is drawn into the file, not written as moves on the clip, so the renderer, the checks and the exports stay as they are.
- **Word captions.**
  - They are drawn again each time the word being said changes, keeping today's pop and accent colour.
  - As now, one file holds every line back to back, and each caption clip plays its own span of it.
- **The file.** FFmpeg writes the frames into a transparent ProRes 4444 `.mov` in `graphics/`, the kind HyperFrames writes today.
  - Its name is a hash of everything that shapes it: style, text, frame size, rate, length and the font files' hashes. A card that hasn't changed is never drawn again.
- **Characters a face lacks.**
  - Before drawing, fontTools checks that the face has every character in the text.
  - Missing ones come from the Noto face for their script, downloaded if needed.
  - A character no face covers is refused, with the text named.

### The IR and the build

- **IR 0.4.0.**
  - Text clips get the new generator value `type` and name their style in the clip's `style` field, which exists today and nothing uses.
  - `validate.py` moves older projects up on load, and their text clips become `type` clips in `frameflow`.
- **`render_generated` splits.**
  - `type` clips go to the type library.
  - Composition clips (`generator_params.composition`) go to HyperFrames.
  - The build calls `npx` only when a video has a composition.
- **A new error type** joins `HyperFramesError` in the catch lists of `produce`, `first_cut`, `edit` and `shorts`.
- **Unchanged:** `render.py`, `look.py`, `compile_osp.py` and `compile_mlt.py`. They see a `.mov` source, as now.
- **Updated to name styles in place of HyperFrames for text:**
  - the produce skill, its lines on titles and on reference overlays;
  - the edit skill;
  - `README.md`, its lines on graphics, Node.js and the file table;
  - `docs/ENGINEERING.md`;
  - the storyboard request in `produce.py`;
  - the storyboard schema's descriptions.

### Commands for the agent

- **Find:** `python -m project.type_library find [--tag …] [--kind …] [--script …]` lists faces, best tag match first.
- **Preview:** `python -m project.type_library preview <style or face> [--text …] [--size 9:16]` draws a PNG of each kind of text.
  - With `--all` it draws the contact sheet of every style.
  - The agent can look before it chooses, and Satwik can confirm the styles from the sheet.

### How we know it works

1. **On CI, with the faces in the repository only:**
   - the catalog builder, on a small copy of google/fonts' layout;
   - the styles schema;
   - choosing a style from the library, the project and the brand kit;
   - fallback to Noto, and refusals for a missing character and a missing face;
   - the cache name;
   - a hash mismatch refused, from a local file with no network.
2. **The position check, on CI.**
   - It covers each kind of text, the seven places and two sizes, and the title and both side cards, at 16:9, 9:16 and 1:1.
   - The text's box must sit where `card_html` and `captions.page` put it at `7957bdf`, within a few pixels.
   - The expected boxes are measurements written from that HTML, so no browser is needed.
3. **Drawing, on CI.**
   - A card's `.mov` has transparency and the right length and rate.
   - Its entrance frames rise and fade as today's do.
   - The word highlight changes on today's times.
   - A Hindi line draws in Devanagari.
4. **The existing tests pass:** `test_captions`, `test_hyperframes` for compositions, `test_render` and the look tests.
5. **A real build on this PC:** a scratch copy of a past run with a title, scene captions, cards and word captions.
   - It builds with no `npx`, its preview plays, and the picture check passes.
   - It is timed against the same build today.
6. **The contact sheet** of every style, for Satwik.

### Done when

- Every title, scene caption, card, held line and word caption is drawn from a style.
- The position check passes.
- A video without compositions or layout overlays builds without HyperFrames.
- Hindi captions draw correctly.
- Satwik has confirmed the styles.

## Left to the builder

- **Module names and layout:** `project/type_library.py` is a working name.
- **Catalog format:** its exact fields, and whether it is stored compressed if it is large.
- **Reading `METADATA.pb`:** a small reader of its text format, with no protobuf dependency.
- **Weights:** choosing a weight through variable axes, or making static instances with fontTools.
- **A kit's `.woff` or `.woff2` font:** read through fontTools if skia can't load it.
- **Fallback inside PicTex:** our coverage check runs first, so no character reaches PicTex's own fallback to the machine's fonts. Check it holds.
- **Drawing details:** the ease curves (match today's), and the ProRes settings (match HyperFrames').
- **The position check's tolerance.**
- **CI packages:** whether skia-python on Ubuntu CI needs a system package (OpenGL, EGL or fontconfig). Add it to `ci.yml` if so.
- **The order of the work:** a likely order is `frameflow` with the position check first, then the catalog and downloads, then the other styles.

## Frameflow's calls, for Satwik to check

- **The folder** is `library/type/`.
- **`frameflow` is set in Arimo** (Arial's measurements) and Archivo Black (for Arial Black). If Archivo Black doesn't hold up on the contact sheet, another heavy face takes its place.
- **Noto Sans and Noto Sans Devanagari ship in the repository,** so Hindi works offline and on CI.
- **Fallback is only to Noto,** never to installed fonts. A face that can't be fetched is refused.
- **Entrances are drawn into the `.mov`,** not written as moves on the clip.
- **The IR moves to 0.4.0,** with generator `type` and the style in `style`.
- **`labels` hold text across scenes** and take over from type-only overlays.
- **A project style can't reuse a library style's name.**
- **`frameflow`'s word-caption lines keep today's 14 and 28 characters.** Other styles set their own.
- **A kit can still name an installed font,** as today. The rule against installed fonts covers fallback, not the creator's own choice.
- **Each style carries a description and tags,** which the storyboard request lists for the agent.
- **The find and preview commands,** and the contact sheet as the way the styles are confirmed.
