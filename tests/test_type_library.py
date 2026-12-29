"""The type library: the faces it ships, and (later) its styles, catalog and renderer."""
import shutil
import unittest

FAMILIES = {"arimo": "Aa", "archivoblack": "Aa", "notosans": "Aa", "notosansdevanagari": "नमस्ते"}


class ShippedFacesTest(unittest.TestCase):
    def test_shipped_faces_draw_and_carry_their_licence(self):
        import pictex
        import skia
        from project.type_library import LIBRARY_DIR

        for folder, text in FAMILIES.items():
            with self.subTest(folder=folder):
                found = LIBRARY_DIR / "fonts" / folder
                fonts = sorted(found.glob("*.ttf"))
                self.assertTrue(fonts, f"{folder} has no font files")
                self.assertTrue(any((found / n).is_file() for n in ("OFL.txt", "LICENSE.txt")),
                                f"{folder} has no licence file")
                for font in fonts:
                    self.assertIsNotNone(skia.Typeface.MakeFromFile(str(font)), font.name)
                    image = pictex.Canvas().font_family(str(font)).font_size(40).render(text)
                    self.assertGreater(image.to_numpy("RGBA")[..., 3].max(), 0, font.name)


SAMPLE = r'''name: "Arimo"
category: "SANS_SERIF"
fonts {
  name: "Arimo"
  style: "normal"
  weight: 400
  filename: "Arimo[wght].ttf"
  copyright: "Copyright 2020 The \"Arimo\" Project"
}
fonts {
  name: "Arimo"
  style: "italic"
  weight: 400
  filename: "Arimo-Italic[wght].ttf"
}
subsets: "cyrillic"
subsets: "latin"
subsets: "menu"
axes {
  tag: "wght"
  min_value: 400.0
  max_value: 700.0
}
'''


def make_tree(root):
    import hashlib  # noqa: F401
    rows = ["Arimo,,/Expressive/Calm,91.6", "Arimo,,/Quality/Drawing,70", 'Arimo,"wght@400",/Expressive/Calm,50',
            "Lobster,,/Expressive/Loud,90", "Lobster,,/Expressive/Calm,10", "Ubuntu,,/Expressive/Calm,40"]
    (root / "tags" / "all").mkdir(parents=True)
    (root / "tags" / "all" / "families.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")

    def family(top, folder, meta, licence_name, files):
        d = root / top / folder
        d.mkdir(parents=True)
        (d / "METADATA.pb").write_text(meta, encoding="utf-8")
        (d / licence_name).write_text("licence " + folder, encoding="utf-8")
        for f in files:
            (d / f).write_bytes(b"font " + f.encode())

    family("ofl", "arimo", SAMPLE, "OFL.txt", ["Arimo[wght].ttf", "Arimo-Italic[wght].ttf"])
    family("apache", "lobster", 'name: "Lobster"\ncategory: "DISPLAY"\nfonts {\n  style: "normal"\n  weight: 400\n'
           '  filename: "Lobster-Regular.ttf"\n}\nsubsets: "latin"\n', "LICENSE.txt", ["Lobster-Regular.ttf"])
    family("ofl", "ubuntu", 'name: "Ubuntu"\ncategory: "SERIF"\nfonts {\n  style: "normal"\n  weight: 400\n'
           '  filename: "Ubuntu-Regular.ttf"\n}\nsubsets: "greek"\n', "OFL.txt", ["Ubuntu-Regular.ttf"])
    family("ufl", "ubuntu2", 'name: "Skipped"\ncategory: "SERIF"\n', "UFL.txt", [])
    family("cc-by-sa", "x", 'name: "Skipped2"\ncategory: "SERIF"\n', "LICENSE.txt", [])


class CatalogTest(unittest.TestCase):
    def build(self):
        import tempfile
        from pathlib import Path
        from project.type_library import catalog
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        make_tree(Path(tmp.name))
        return catalog.build(Path(tmp.name), "abc123")

    def test_read_metadata_reads_blocks_repeats_and_escaped_quotes(self):
        from project.type_library import catalog
        data = catalog.read_metadata(SAMPLE)
        self.assertEqual(len(data["fonts"]), 2)
        self.assertEqual(data["fonts"][0]["filename"], ["Arimo[wght].ttf"])
        self.assertEqual(data["fonts"][0]["weight"], [400])
        self.assertEqual(data["subsets"], ["cyrillic", "latin", "menu"])
        self.assertEqual(data["axes"][0]["tag"], ["wght"])
        self.assertEqual(data["axes"][0]["min_value"], [400.0])
        self.assertEqual(data["fonts"][0]["copyright"], ['Copyright 2020 The "Arimo" Project'])

    def test_build_reads_ofl_and_apache_and_skips_ufl_and_cc_by_sa(self):
        import hashlib
        cat = self.build()
        self.assertEqual(cat["commit"], "abc123")
        self.assertEqual(sorted(cat["families"]), ["Arimo", "Lobster", "Ubuntu"])
        arimo = cat["families"]["Arimo"]
        self.assertEqual((arimo["kind"], arimo["licence"], arimo["path"]), ("sans", "OFL-1.1", "ofl/arimo"))
        self.assertEqual(arimo["scripts"], ["cyrillic", "latin"])
        self.assertEqual(arimo["axes"], {"wght": [400, 700]})
        self.assertEqual(arimo["tags"], {"/Expressive/Calm": 91.6, "/Quality/Drawing": 70})
        face = arimo["files"][0]
        self.assertEqual(face["sha256"], hashlib.sha256(b"font Arimo[wght].ttf").hexdigest())
        self.assertEqual(arimo["licence_file"]["name"], "OFL.txt")
        self.assertEqual(arimo["licence_file"]["sha256"], hashlib.sha256(b"licence arimo").hexdigest())
        lobster = cat["families"]["Lobster"]
        self.assertEqual((lobster["kind"], lobster["licence"]), ("display", "Apache-2.0"))
        self.assertEqual(lobster["licence_file"]["name"], "LICENSE.txt")

    def test_file_names_with_brackets_are_quoted(self):
        url = self.build()["families"]["Arimo"]["files"][0]["url"]
        self.assertEqual(url, "https://raw.githubusercontent.com/google/fonts/abc123/ofl/arimo/Arimo%5Bwght%5D.ttf")

    def test_find_ranks_by_tag_weight_and_filters_kind_and_script(self):
        from project.type_library import catalog
        cat = self.build()
        self.assertEqual(catalog.find(cat, ["calm"]), ["Arimo", "Ubuntu", "Lobster"])
        self.assertEqual(catalog.find(cat, ["LOUD"]), ["Lobster", "Arimo", "Ubuntu"])
        self.assertEqual(catalog.find(cat, ["calm"], kind="serif"), ["Ubuntu"])
        self.assertEqual(catalog.find(cat, ["calm"], script="latin"), ["Arimo", "Lobster"])

    def test_written_catalog_has_one_family_per_line_and_loads(self):
        import json
        import tempfile
        from pathlib import Path
        from project.type_library import catalog
        cat = self.build()
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "catalog.json"
            catalog.write(cat, dest)
            self.assertEqual(json.loads(dest.read_text(encoding="utf-8")), cat)
            self.assertEqual(len(dest.read_text(encoding="utf-8").splitlines()), len(cat["families"]) + 2)

    def test_shipped_faces_match_the_catalog(self):
        import hashlib
        from project.type_library import LIBRARY_DIR, catalog
        fams = catalog.load()["families"]
        for folder in FAMILIES:
            files = list((LIBRARY_DIR / "fonts" / folder).iterdir())
            fam = next(f for f in fams.values() if f["path"].endswith("/" + folder))
            expected = {f["name"]: f["sha256"] for f in fam["files"]}
            expected[fam["licence_file"]["name"]] = fam["licence_file"]["sha256"]
            for path in files:
                with self.subTest(file=f"{folder}/{path.name}"):
                    self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), expected[path.name])


    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_catalog_refuses_a_checkout_with_crlf_where_the_index_has_lf(self):
        import subprocess
        import tempfile
        from pathlib import Path
        from project.type_library import TypeLibraryError, __main__ as cli
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            for args in (["init", "-q"], ["config", "core.autocrlf", "false"]):
                subprocess.run(["git", "-C", tmp, *args], check=True)
            (repo / "OFL.txt").write_bytes(b"licence\n")
            subprocess.run(["git", "-C", tmp, "add", "."], check=True)
            (repo / "OFL.txt").write_bytes(b"licence\r\n")
            with self.assertRaisesRegex(TypeLibraryError, "core.autocrlf=false"):
                cli.main(["catalog", tmp])


class StylesTest(unittest.TestCase):
    def test_the_library_styles_validate(self):
        from project.type_library import styles

        flow = styles.load(None)[styles.DEFAULT]
        self.assertEqual(flow["title"]["face"], {"family": "Arimo", "weight": 700})
        self.assertEqual(flow["title"]["plate"]["padding"], [26, 44])
        self.assertEqual(flow["caption"]["size"], 60)
        self.assertEqual(flow["card"]["sub_size"], 38)
        self.assertEqual(flow["words"]["lines"]["portrait"], {"size": 84, "chars": 14})
        self.assertEqual(flow["words"]["outline"], {"colour": "contrast", "width": 10})

    def test_every_style_face_is_in_the_catalog(self):
        from project.type_library import catalog, styles

        families = catalog.load()["families"]
        for name, style in styles.load(None).items():
            for kind in styles.KINDS:
                with self.subTest(style=name, kind=kind):
                    self.assertIn(style[kind]["face"]["family"], families)

    def test_a_project_style_that_reuses_a_library_name_is_refused(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest import mock

        from project import projects
        from project.type_library import TypeLibraryError, styles

        flow = styles.load(None)["frameflow"]
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "mine").mkdir()
            (Path(tmp) / "mine" / "type.json").write_text(json.dumps({"frameflow": flow}), encoding="utf-8")
            with mock.patch.object(projects, "PROJECTS_DIR", Path(tmp)):
                with self.assertRaises(TypeLibraryError) as caught:
                    styles.load("mine")
        self.assertIn("frameflow", str(caught.exception))
        self.assertIn("type.json", str(caught.exception))

    def test_an_unknown_style_is_refused_naming_the_known_ones(self):
        from project.type_library import TypeLibraryError, styles

        with self.assertRaises(TypeLibraryError) as caught:
            styles.resolve("nope", None, {})
        self.assertIn("nope", str(caught.exception))
        self.assertIn("frameflow", str(caught.exception))

    def test_the_kit_font_replaces_every_face(self):
        from pathlib import Path

        from project.type_library import styles

        font = Path("brand.ttf")
        for kit_font, words, title in (
                (font, {"file": font}, {"file": font}),
                ("Arimo", {"family": "Arimo", "weight": 400, "italic": False},
                 {"family": "Arimo", "weight": 700, "italic": False}),
                ("arimo", {"family": "Arimo", "weight": 400, "italic": False},
                 {"family": "Arimo", "weight": 700, "italic": False}),
                ("Some Installed Font", {"installed": "Some Installed Font"}, {"installed": "Some Installed Font"})):
            with self.subTest(font=kit_font):
                style = styles.resolve("frameflow", None, {"font": kit_font})
                self.assertEqual(style["words"]["face"], words)
                self.assertEqual(style["title"]["face"], title)
                self.assertEqual(style["card"]["face"], title)
        self.assertEqual(styles.load(None)["frameflow"]["words"]["face"]["family"], "Archivo Black")

    def test_only_the_colours_a_kit_sets_replace_the_styles(self):
        from project.type_library import styles

        style = styles.resolve("frameflow", None, {"accent": "#FF0000"})
        for kind in styles.KINDS:
            self.assertEqual(style[kind]["accent"], "#FF0000")
            self.assertEqual(style[kind]["colour"], "#FFFFFF")
        self.assertEqual(style["title"]["plate"]["colour"], "#101827")
        self.assertEqual(style["words"]["case"], "upper")
        self.assertIsNone(style["title"]["screen"])
        self.assertIsNone(style["title"]["logo"])

    def test_a_kit_background_colours_the_plates_and_the_title_screen(self):
        from pathlib import Path

        from project.type_library import styles

        style = styles.resolve("frameflow", None, {"background": "#112233", "logo": Path("logo.png")})
        for kind in styles.KINDS:
            self.assertEqual(style[kind]["plate"]["colour"], "#112233")
        self.assertEqual(style["title"]["plate"]["opacity"], 0.78)
        self.assertEqual(style["title"]["screen"], "#112233")
        self.assertEqual(style["title"]["logo"], Path("logo.png"))

    def test_uppercase_captions_false_keeps_words_as_written(self):
        from project.type_library import styles

        self.assertEqual(styles.resolve("frameflow", None, {"uppercase_captions": False})["words"]["case"], "as_written")
        self.assertEqual(styles.resolve("frameflow", None, {"uppercase_captions": True})["words"]["case"], "upper")

    def test_resolve_leaves_the_loaded_styles_alone(self):
        from project.type_library import styles

        styles.resolve("frameflow", None, {"background": "#112233", "text": "#000000"})
        self.assertEqual(styles.load(None)["frameflow"]["title"]["colour"], "#FFFFFF")

    def test_video_slug_reads_the_project_from_inputs_json(self):
        import tempfile
        from pathlib import Path

        from project.type_library import styles

        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(styles.video_slug(Path(tmp)))
            (Path(tmp) / "inputs.json").write_text('{"project": "mine"}', encoding="utf-8")
            self.assertEqual(styles.video_slug(Path(tmp)), "mine")


class FacesTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        from project.type_library import faces

        self.faces = faces
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patch = mock.patch.object(faces, "CACHE_DIR", self.tmp / "cache")
        patch.start()
        self.addCleanup(patch.stop)

    def offline(self, *_):
        raise OSError("no network")

    def catalog_with(self, **families):
        from unittest import mock

        patch = mock.patch.object(self.faces.catalog, "load", return_value={"commit": "x", "families": families})
        patch.start()
        self.addCleanup(patch.stop)

    def served(self, name, text="licence", source=None):
        """A file:// entry for a copy of a shipped font (or of text)."""
        import hashlib

        path = self.tmp / "served" / name
        path.parent.mkdir(exist_ok=True)
        if source:
            path.write_bytes(source.read_bytes())
        else:
            path.write_text(text)
        return {"name": name, "url": path.as_uri(), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def bracketed_family(self, sha=None):
        from project.type_library import LIBRARY_DIR

        font = self.served("Odd[wght].ttf", source=LIBRARY_DIR / "fonts" / "arimo" / "Arimo[wght].ttf")
        if sha:
            font["sha256"] = sha
        return {"path": "ofl/odd", "axes": {"wght": [400, 700]}, "licence_file": self.served("OFL.txt"),
                "files": [{**font, "style": "normal", "weight": 400}]}

    def test_a_shipped_face_is_used_without_the_network(self):
        from unittest import mock

        with mock.patch.object(self.faces, "_download", side_effect=self.offline):
            path = self.faces.face_file("Arimo")
        self.assertEqual(path.name, "Arimo[wght].ttf")
        self.assertFalse((self.tmp / "cache").exists())

    def test_a_file_a_shipped_family_does_not_ship_downloads_with_its_licence(self):
        """Arimo ships upright only: its italic comes into the cache, its licence beside it."""
        from unittest import mock

        from project.type_library import LIBRARY_DIR

        def fetched(url, dest, sha256):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"x")
            return dest
        with mock.patch.object(self.faces, "_download", side_effect=fetched):
            path = self.faces.face_file("Arimo", 400, italic=True)
        self.assertEqual(path, self.tmp / "cache" / "arimo" / "Arimo-Italic[wght].ttf")
        self.assertTrue((path.parent / "OFL.txt").is_file())
        self.assertEqual(self.faces.face_file("Arimo").parent, LIBRARY_DIR / "fonts" / "arimo")

    def test_a_bracketed_file_downloads_and_is_found_again(self):
        from unittest import mock

        self.catalog_with(Odd=self.bracketed_family())
        path = self.faces.face_file("Odd")
        self.assertEqual(path, self.tmp / "cache" / "odd" / "Odd[wght].ttf")
        self.assertTrue(path.is_file())
        with mock.patch.object(self.faces, "_download", side_effect=self.offline):
            self.assertEqual(self.faces.face_file("Odd"), path)

    def test_a_hash_mismatch_is_refused_and_nothing_is_kept(self):
        from project.type_library import TypeLibraryError

        self.catalog_with(Odd=self.bracketed_family(sha="0" * 64))
        with self.assertRaisesRegex(TypeLibraryError, "Odd"):
            self.faces.face_file("Odd")
        self.assertEqual([p for p in (self.tmp / "cache").rglob("*") if p.name.startswith("Odd")], [])

    def test_an_offline_face_is_refused_naming_it(self):
        from unittest import mock

        from project.type_library import TypeLibraryError

        self.catalog_with(Odd=self.bracketed_family())
        with mock.patch.object(self.faces, "_download", side_effect=self.offline):
            with self.assertRaisesRegex(TypeLibraryError, "Odd"):
                self.faces.face_file("Odd")

    def test_a_licence_file_arrives_with_every_download(self):
        self.catalog_with(Odd=self.bracketed_family())
        path = self.faces.face_file("Odd")
        self.assertEqual((path.parent / "OFL.txt").read_text(), "licence")

    def test_devanagari_falls_back_to_noto_sans_devanagari(self):
        from project.type_library import LIBRARY_DIR

        archivo = self.faces.face_file("Archivo Black")
        found = self.faces.chain("\u0928\u092e\u0938\u094d\u0924\u0947", archivo)
        self.assertEqual(found, [archivo, LIBRARY_DIR / "fonts" / "notosansdevanagari"
                                 / "NotoSansDevanagari[wdth,wght].ttf"])

    def test_a_latin_character_the_face_lacks_falls_back_to_noto_sans(self):
        from project.type_library import LIBRARY_DIR

        archivo = self.faces.face_file("Archivo Black")
        found = self.faces.chain("\u01c6", archivo)  # no "Noto Sans Latin" family exists
        self.assertEqual(found, [archivo, LIBRARY_DIR / "fonts" / "notosans" / "NotoSans[wdth,wght].ttf"])

    def test_an_emoji_offline_is_refused_naming_its_face(self):
        from unittest import mock

        from project.type_library import TypeLibraryError

        archivo = self.faces.face_file("Archivo Black")
        with mock.patch.object(self.faces, "_download", side_effect=self.offline):
            with self.assertRaisesRegex(TypeLibraryError, "Noto Color Emoji"):
                self.faces.chain("Hi \U0001F600", archivo)

    def cached(self, family, char=None):
        """A stand-in for a catalog family, already in the cache: Archivo Black, drawing `char` as its A."""
        from fontTools.ttLib import TTFont

        from project.type_library import LIBRARY_DIR

        found = self.faces.catalog.load()["families"][family]
        path = self.tmp / "cache" / found["path"].rsplit("/", 1)[-1] / self.faces._pick(found, 400, False)["name"]
        path.parent.mkdir(parents=True)
        font = TTFont(LIBRARY_DIR / "fonts" / "archivoblack" / "ArchivoBlack-Regular.ttf")
        for table in font["cmap"].tables:
            if char and table.isUnicode():
                table.cmap[ord(char)] = table.cmap[ord("A")]
        font.save(path)
        return path

    def test_an_emoji_with_its_selector_offline_is_refused_naming_noto_color_emoji(self):
        from unittest import mock

        from project.type_library import TypeLibraryError

        archivo = self.faces.face_file("Archivo Black")
        with mock.patch.object(self.faces, "_download", side_effect=self.offline):
            with self.assertRaisesRegex(TypeLibraryError, "Noto Color Emoji") as caught:
                self.faces.chain("I ❤️ this", archivo)
        self.assertNotIn("FE0F", str(caught.exception))

    def test_an_emoji_with_its_selector_draws_from_the_emoji_face_and_no_machine_font(self):
        from unittest import mock

        from pictex.text.typeface_loader import TypefaceLoader

        from project.type_library import draw, styles

        emoji = self.cached("Noto Color Emoji", "❤")
        archivo = self.faces.face_file("Archivo Black")
        with mock.patch.object(self.faces, "_download", side_effect=self.offline):
            self.assertEqual(self.faces.chain("I ❤️ this", archivo), [archivo, emoji])
            with mock.patch.object(TypefaceLoader, "load_for_grapheme", side_effect=AssertionError("a machine font")):
                draw.card_image("I ❤️ this", styles.resolve("frameflow", None, {})["caption"], "lower",
                                192, 108)

    def test_a_heart_without_the_selector_still_comes_from_the_symbol_faces(self):
        from unittest import mock

        self.cached("Noto Sans Symbols")
        symbols = self.cached("Noto Sans Symbols 2", "❤")
        archivo = self.faces.face_file("Archivo Black")
        with mock.patch.object(self.faces, "_download", side_effect=self.offline):
            self.assertEqual(self.faces.chain("I ❤ this", archivo), [archivo, symbols])

    def test_a_character_no_face_covers_is_refused(self):
        from unittest import mock

        from project.type_library import LIBRARY_DIR, TypeLibraryError

        font = LIBRARY_DIR / "fonts" / "arimo" / "Arimo[wght].ttf"

        def copy(url, dest, sha256):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(font.read_bytes())
            return dest

        archivo = self.faces.face_file("Archivo Black")
        with mock.patch.object(self.faces, "_download", side_effect=copy):
            with self.assertRaisesRegex(TypeLibraryError, r"U\+E000.*'a\\ue000b'|U\+E000.*a\ue000b"):
                self.faces.chain("a\ue000b", archivo)

    def test_the_nearest_static_weight_is_chosen(self):
        files = [{**self.served(f"S-{w}.ttf"), "style": "normal", "weight": w} for w in (300, 400, 700)]
        self.catalog_with(Static={"path": "ofl/static", "axes": {}, "licence_file": self.served("OFL.txt"),
                                  "files": files})
        from unittest import mock

        with mock.patch.object(self.faces, "_download", side_effect=lambda u, d, s: d):
            self.assertEqual(self.faces.face_file("Static", 600).name, "S-700.ttf")
            self.assertEqual(self.faces.face_file("Static", 350).name, "S-300.ttf")

    def test_an_offline_second_weight_keeps_the_licence_beside_the_first(self):
        from unittest import mock

        from project.type_library import TypeLibraryError

        fam = self.bracketed_family()
        fam["files"].append({**self.served("Odd-Bold.ttf", text="bold"), "style": "normal", "weight": 700})
        fam["axes"] = {}
        self.catalog_with(Odd=fam)
        first = self.faces.face_file("Odd", 400)
        with mock.patch.object(self.faces, "_download", side_effect=self.offline):
            with self.assertRaises(TypeLibraryError):
                self.faces.face_file("Odd", 700)
        self.assertTrue(first.is_file())
        self.assertTrue((first.parent / "OFL.txt").is_file())

    def test_a_kit_ttf_resolves_to_its_own_path(self):
        from project.type_library import LIBRARY_DIR

        font = LIBRARY_DIR / "fonts" / "archivoblack" / "ArchivoBlack-Regular.ttf"
        self.assertEqual(self.faces.resolve_face({"file": font}), font)

    def test_a_kit_woff_or_woff2_converts_into_the_cache(self):
        import importlib.util

        import skia
        from fontTools.ttLib import TTFont

        from project.type_library import LIBRARY_DIR

        for flavor in ("woff", "woff2"):
            with self.subTest(flavor=flavor):
                if flavor == "woff2" and not importlib.util.find_spec("brotli"):
                    self.skipTest("woff2 needs brotli; pip install -r requirements.txt")
                woff = self.tmp / f"kit.{flavor}"
                font = TTFont(LIBRARY_DIR / "fonts" / "archivoblack" / "ArchivoBlack-Regular.ttf")
                font.flavor = flavor
                font.save(woff)
                out = self.faces.resolve_face({"file": woff})
                if skia.Typeface.MakeFromFile(str(woff)) is None:
                    self.assertEqual(out, self.tmp / "cache" / "kit" / f"{self.faces.file_digest(woff)}.ttf")
                else:  # skia on Linux reads .woff itself, so the file is used as it is
                    self.assertEqual(out, woff)
                self.assertIsNotNone(skia.Typeface.MakeFromFile(str(out)))

    def test_file_digest_is_the_sha256_and_follows_the_file(self):
        import hashlib
        import os

        path = self.tmp / "d.bin"
        path.write_bytes(b"one")
        self.assertEqual(self.faces.file_digest(path), hashlib.sha256(b"one").hexdigest())
        path.write_bytes(b"two")
        os.utime(path, ns=(1, 1))
        self.assertEqual(self.faces.file_digest(path), hashlib.sha256(b"two").hexdigest())

    def test_a_family_not_in_the_catalog_is_refused_naming_it(self):
        from project.type_library import TypeLibraryError

        with self.assertRaisesRegex(TypeLibraryError, "Nonesuch"):
            self.faces.resolve_face({"family": "Nonesuch", "weight": 400, "italic": False})

    def test_a_kit_font_that_is_not_installed_is_refused(self):
        from project.type_library import TypeLibraryError

        with self.assertRaisesRegex(TypeLibraryError, "No Such Face Anywhere"):
            self.faces.resolve_face({"installed": "No Such Face Anywhere"})


def decoded(path, w, h):
    """Every frame of a movie, as RGBA."""
    import subprocess

    import numpy as np

    from project.media import _find_tool

    raw = subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-i", str(path), "-f", "rawvideo",
                          "-pix_fmt", "rgba", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 4)


def box(alpha):
    """(left, top, right, bottom) of what is not transparent."""
    import numpy as np

    ys, xs = np.nonzero(alpha)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


class DrawTest(unittest.TestCase):
    """Cards drawn small (at most 384x216, 1 s): C: has little room, and the temporary folder is there."""

    def setUp(self):
        import copy
        import tempfile
        from pathlib import Path

        from project.type_library import draw, styles

        self.draw = draw
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.style = copy.deepcopy(styles.resolve("frameflow", None, {}))

    def test_a_card_movie_is_transparent_prores_of_the_right_length(self):
        import re

        from project.media import probe

        out = self.draw.card_movie("TAG", self.style["caption"], "lower", 384, 216, 30, 1.0, self.folder)
        self.assertEqual(out.parent, self.folder / "graphics" / "type")
        self.assertRegex(out.name, r"^[0-9a-f]{16}\.mov$")
        stream = probe(out)["streams"][0]
        self.assertEqual(stream["codec_name"], "prores")
        self.assertEqual(stream["profile"], "4444")
        self.assertTrue(stream["pix_fmt"].startswith("yuva"), stream["pix_fmt"])
        self.assertEqual(int(stream["nb_frames"]), 30)
        self.assertEqual(stream["r_frame_rate"], "30/1")
        self.assertFalse([p for p in out.parent.iterdir() if not re.fullmatch(r"[0-9a-f]{16}\.mov", p.name)])

    def test_a_card_rises_and_fades_in_as_today(self):
        w, h, fps, d = 384, 216, 30, 0.85
        unit = min(w, h) / 1080
        setting = self.style["caption"]
        out = self.draw.card_movie("TAG", setting, "lower", w, h, fps, d, self.folder)
        rest = box(self.draw.card_image("TAG", setting, "lower", w, h)[..., 3])
        frames = decoded(out, w, h)
        self.assertEqual(box(frames[15][..., 3]), rest)
        for t in (0.2, d - 0.15):      # ease = 1 - (1 - 0.5) ** 3 = 0.875, both in and out
            with self.subTest(t=t):
                frame = frames[round(t * fps)]
                left, top, _, bottom = box(frame[..., 3])
                self.assertAlmostEqual(top - rest[1], round(0.125 * 90 * unit), delta=1)
                plate = frame[(top + bottom) // 2, left + round(44 * unit) // 2, 3]
                self.assertAlmostEqual(int(plate), 0.875 * 0.78 * 255, delta=3)

    def test_a_card_at_rest_is_composed_once(self):
        """With no entrance and no exit, every frame is the card at rest: one array, yielded again."""
        import numpy as np

        still = {"kind": "none", "seconds": 0}
        setting = {**self.style["caption"], "entrance": still, "exit": still}
        frames = list(self.draw._frames("TAG", setting, "lower", 192, 108, 10, 1.0))
        self.assertEqual(len(frames), 10)
        self.assertTrue(all(frame is frames[0] for frame in frames[1:]))
        self.assertTrue(np.array_equal(frames[0], self.draw.card_image("TAG", setting, "lower", 192, 108)))

    def test_the_same_card_is_not_drawn_twice(self):
        from unittest import mock

        args = (self.style["caption"], "lower", 192, 108, 30, 0.2, self.folder)
        with mock.patch.object(self.draw, "write_mov", wraps=self.draw.write_mov) as written:
            first = self.draw.card_movie("TAG", *args)
            again = self.draw.card_movie("TAG", *args)
            other = self.draw.card_movie("TAG", *args, size="small")
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)
        self.assertEqual(written.call_count, 2)

    def test_a_movie_that_fails_half_way_leaves_nothing_to_take_as_cached(self):
        import numpy as np

        def frames():
            yield np.zeros((108, 192, 4), np.uint8)
            raise RuntimeError("drawing stopped")

        out = self.folder / "graphics" / "type" / "0123456789abcdef.mov"
        with self.assertRaises(RuntimeError):
            self.draw.write_mov(frames(), out, 192, 108, 30)
        self.assertEqual(list(out.parent.iterdir()), [])

    def test_a_variable_face_draws_bold_at_700(self):
        setting = self.style["caption"]
        setting["plate"]["shape"] = "none"
        ink = {}
        for weight in (400, 700):
            setting["face"] = {"family": "Arimo", "weight": weight}
            ink[weight] = int(self.draw.card_image("Bold", setting, "lower", 384, 216)[..., 3].sum())
        self.assertGreater(ink[700], ink[400] * 1.15)

    def test_long_text_wraps_inside_the_frame(self):
        w, h = 1080, 1920
        text = ("Every word of this caption has to wrap " * 6)[:200]
        for place, size in (("low", "regular"), ("top_right", "small")):
            with self.subTest(place=place, size=size):
                image = self.draw.card_image(text, self.style["caption"], "lower", w, h, place=place, size=size)
                left, top, right, bottom = box(image[..., 3])
                self.assertTrue(0 < left and right < w and 0 < top and bottom < h, (left, top, right, bottom))
                self.assertLessEqual(right - left, round(w * 0.84))
                self.assertGreater(bottom - top, 2 * 1.2 * round(72 * (0.7 if size == "small" else 1)))

    def test_lines_come_out_alike_and_no_word_is_left_alone(self):
        broken = self.draw._even_lines("COME IN AND TRY ONE", len, 16)
        self.assertEqual(broken, "COME IN AND\nTRY ONE")
        self.assertEqual(self.draw._even_lines("Look closer.", len, 16), "Look closer.")
        self.assertEqual(self.draw._even_lines("a\nline of its own", len, 40), "a\nline of its own")
        self.assertEqual(self.draw._even_lines("Donaudampfschifffahrt is long", len, 10), "Donaudampfschifffahrt\nis long")

    def test_widely_spaced_letters_stay_inside_the_frame(self):
        from project.type_library import styles

        setting = styles.resolve("quiet-luxury", None, {})["caption"]
        for width, height in ((1080, 1080), (1080, 1920)):
            image = self.draw.card_image("Some tools are worth holding.", setting, "lower", width, height)
            left, _, right, _ = box(image[..., 3] > 0.9 * 255)
            self.assertTrue(0.08 * width - 2 <= left and right <= 0.92 * width + 2, (left, right))

    def test_every_style_is_big_enough_and_clear_of_what_the_apps_cover(self):
        from project.type_library import styles

        for name in styles.load(None):
            style = styles.resolve(name, None, {})
            low = self.draw.card_image("Make it move today", style["caption"], "lower", 540, 960, place="low")
            top = self.draw.card_image("Make it move today", style["caption"], "lower", 540, 960, place="top")
            said = self.draw.words_image("MEET THE EDITOR", style["words"], 540, 960, 2)
            with self.subTest(name):
                for image in (low, top, said):
                    solid = image[..., 3] > 0.9 * 255       # the letters, or their plate, without the shade
                    _, first, _, last = box(solid if solid.any() else image[..., 3])
                    self.assertTrue(0.14 * 960 <= first and last <= 0.65 * 960, (first / 960, last / 960))
                self.assertGreaterEqual(self.draw._size(style["caption"], 540, 960), 72)
                self.assertGreaterEqual(self.draw.words_fit(style["words"], 540, 960)[0], 84)

    def test_a_caption_with_no_plate_gets_a_soft_shade(self):
        import numpy as np

        from project.type_library import styles

        def around(style, layout="caption"):
            """How dark the picture is made just above the letters."""
            image = self.draw.card_image("HHHH", styles.resolve(style, None, {})[layout], "lower", 1080, 1080,
                                         place="centre")
            top = box(image[..., 3] > 0.9 * 255)[1]
            self.assertTrue((image[top - 14, 540, :3] < 40).all())
            return image[top - 14, 540, 3] / 255
        self.assertGreater(around("editorial"), 0.3)
        plain = self.draw.card_image("HHHH", self.style["caption"], "lower", 1080, 1080, place="centre")
        rows = np.nonzero(plain[..., 3].any(1))[0]
        self.assertAlmostEqual(rows[-1] - rows[0] + 1, 1.2 * 72 + 2 * 26, delta=3)      # its plate, and nothing round it

    def test_fewer_words_a_line_when_a_style_is_made_bigger(self):
        from project.type_library import styles

        self.assertEqual(self.draw.words_fit(self.style["words"], 1080, 1920), (84, 14))
        self.assertEqual(self.draw.words_fit(styles.resolve("documentary", None, {})["words"], 1080, 1920), (84, 16))

    def test_a_pill_rounds_its_ends_and_a_bar_spans_the_frame(self):
        setting = self.style["caption"]
        corner = {}
        for shape in ("box", "pill", "bar"):
            setting["plate"]["shape"] = shape
            image = self.draw.card_image("TAG", setting, "lower", 1920, 1080)
            left, top, right, _ = box(image[..., 3])
            corner[shape] = int(image[top + 3, left + 25, 3])
            if shape == "bar":
                self.assertEqual((left, right), (0, 1920))
        self.assertGreater(corner["box"], 0)    # a radius of 22 has curved away by 25 px in
        self.assertEqual(corner["pill"], 0)     # a radius of 62, half the plate's height, has not

    def test_a_title_draws_an_svg_logo_above_its_text(self):
        import numpy as np

        logo = self.folder / "logo.svg"
        logo.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100">'
                        '<rect width="200" height="100" fill="#FF0000"/></svg>', encoding="utf-8")
        setting = self.style["title"]
        setting["logo"] = logo
        image = self.draw.card_image("Title", setting, "title", 384, 216)
        red = np.nonzero(((image[..., 0] > 200) & (image[..., 1] < 60) & (image[..., 3] > 0)).any(axis=1))[0]
        white = np.nonzero((image[..., :3].min(axis=2) > 200).any(axis=1))[0]
        self.assertEqual(red[-1] - red[0] + 1, round(240 * 0.2))     # fitted to 240u high, as a raster logo is
        self.assertLess(red[-1], white[0])

    def test_a_logo_that_cannot_be_read_is_refused_naming_it(self):
        from project.type_library import TypeLibraryError

        setting = self.style["title"]
        for name in ("broken.svg", "broken.png"):
            with self.subTest(name=name):
                setting["logo"] = self.folder / name
                setting["logo"].write_text("not a picture", encoding="utf-8")
                with self.assertRaisesRegex(TypeLibraryError, name):
                    self.draw.card_image("Title", setting, "title", 384, 216)

    def test_type_on_shows_more_text_each_step(self):
        setting = self.style["caption"]
        setting["entrance"] = {"kind": "type_on", "seconds": 0.4}
        w, h = 384, 216
        # four steps: the acute is a mark, and goes with its E
        frames = decoded(self.draw.card_movie("TYPE\u0301", setting, "lower", w, h, 30, 1.0, self.folder), w, h)
        plates = {box(f[..., 3]) for f in frames[:13]}
        self.assertEqual(len(plates), 1, "the plate stays still while the text types on")
        ink = [int((f[..., 0] > 160).sum()) for f in frames[:13]]
        self.assertEqual(ink, sorted(ink))
        self.assertEqual(ink[0], 0)
        self.assertEqual(len(set(ink)), 5, ink)

    def test_a_title_screen_stays_put_while_the_card_rises(self):
        import numpy as np

        setting = self.style["title"]
        setting["screen"] = "#204060"
        w, h = 384, 216
        frames = decoded(self.draw.card_movie("Title", setting, "title", w, h, 30, 1.0, self.folder), w, h)
        self.assertEqual(int(frames[..., 3].min()), 255, "the screen covers every frame")
        corner = frames[:, 0, 0, :3].astype(int)
        self.assertLessEqual(int(np.abs(corner - [0x20, 0x40, 0x60]).max()), 4)
        text_top = [int(np.nonzero((f[..., 0] > 160).any(axis=1))[0][0]) for f in (frames[6], frames[15])]
        self.assertGreater(text_top[0], text_top[1], "the card rises while the screen stays")


class WordsTest(unittest.TestCase):
    """Word captions. Movies are drawn small (at most 384x216, 1 s); frames looked at in memory are full size."""

    def setUp(self):
        import copy
        import tempfile
        from pathlib import Path

        from project.type_library import draw, styles

        self.draw = draw
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.setting = copy.deepcopy(styles.resolve("frameflow", None, {})["words"])

    def frame(self, words, n):
        """Frame n of one line of (frame, word) pairs at 30 fps, drawn in memory at 1920x1080."""
        from itertools import islice

        line = {"start": 0, "end": 30, "words": words}
        return next(islice(self.draw._words_frames([line], self.setting, 1920, 1080, 30), n, None))

    def test_the_said_word_changes_on_its_frame(self):
        from unittest import mock

        w, h = 384, 216
        found = [{"start": 0, "end": 30, "words": [(0, "GO"), (15, "GO")]}]
        out, offsets = self.draw.words_movie(found, self.setting, w, h, 30, self.folder)
        self.assertEqual((out.parent, offsets), (self.folder / "graphics" / "type", [0]))
        frames = decoded(out, w, h)
        self.assertEqual(len(frames), 30)

        def colours(half):
            """How many of the half's bright pixels are the accent (#FFE14D), and how many the text's white."""
            r, b = half[..., 0].astype(int), half[..., 2].astype(int)
            bright = (r > 150) & (half[..., 3] > 200)
            return int((bright & (b < 0.6 * r)).sum()), int((bright & (b > 0.8 * r)).sum())

        halves = lambda f: (colours(f[:, :w // 2]), colours(f[:, w // 2:]))  # noqa: E731
        (accent, white), second = halves(frames[14])
        self.assertTrue(accent > 0 and white == 0, (accent, white))
        self.assertEqual(second, (0, 0))
        (accent, white), (accent2, white2) = halves(frames[15])
        self.assertTrue(accent == 0 and white > 0, (accent, white))
        self.assertTrue(accent2 > 0 and white2 == 0, (accent2, white2))
        with mock.patch.object(self.draw, "write_mov") as written:
            self.assertEqual(self.draw.words_movie(found, self.setting, w, h, 30, self.folder), (out, [0]))
        written.assert_not_called()

    def test_a_word_pops_from_seven_tenths(self):
        first, rest = (box(self.frame([(0, "POP")], n)[..., 3] > 0.9 * 255) for n in (0, 10))
        self.assertAlmostEqual((first[2] - first[0]) / (rest[2] - rest[0]), 0.7, delta=0.7 * 0.04)

    def test_a_hindi_line_draws_in_devanagari(self):
        from unittest import mock

        import pictex

        from project.type_library import faces

        word = "नमस्ते"
        self.setting["outline"] = self.setting["shadow"] = None
        with mock.patch("pictex.text.typeface_loader.TypefaceLoader.load_for_grapheme",
                        side_effect=AssertionError("PicTex searched the system's fonts")):
            drawn = box(self.frame([(0, word)], 10)[..., 3] > 0.75 * 255)      # less the shade round it
            alone = pictex.Canvas().render(pictex.Text(word).font_family(str(faces.face_file("Noto Sans Devanagari")))
                                           .font_size(72).font_weight(400))
        alone = box(alone.to_numpy("RGBA")[..., 3] > 0.75 * 255)
        self.assertAlmostEqual(drawn[2] - drawn[0], alone[2] - alone[0], delta=2)

    def test_a_right_to_left_line_starts_at_the_right(self):
        self.setting["face"] = {"family": "Arimo", "weight": 700}
        left, _, right, _ = box(self.frame([(0, "שלום"), (15, "עולם")], 0)[..., 3])
        self.assertGreater((left + right) / 2, 1920 / 2)

    def small(self, n, words=((0, "GO"),), end=30):
        """Frame n of a line at 384x216 and 30 fps, in a word size the pixels can show."""
        from itertools import islice

        self.setting["lines"]["landscape"]["size"] = 200
        line = {"start": 0, "end": end, "words": list(words)}
        return next(islice(self.draw._words_frames([line], self.setting, 384, 216, 30), n, None))

    def test_a_boxed_word_sits_in_an_accent_box_with_no_outline(self):
        self.setting["word"]["mark"] = "box"
        self.setting["outline"] = {"colour": "#FF0000", "width": 10}
        self.setting["shadow"] = None
        frame = self.small(10).astype(int)
        r, g, b, a = (frame[..., i] for i in range(4))
        ink = box(((r < 80) & (g < 80) & (b < 80) & (a > 200)).astype(int))
        accent = box(((r > 200) & (g > 180) & (b < 140) & (a > 200)).astype(int))
        self.assertTrue(accent[0] < ink[0] and accent[1] < ink[1] and accent[2] > ink[2] and accent[3] > ink[3],
                        (accent, ink))
        self.assertFalse(((r > 200) & (g < 60) & (b < 60) & (a > 200)).any())    # the outline's colour
        self.setting["word"]["mark"] = "colour"
        r, g, b, a = (self.small(10).astype(int)[..., i] for i in range(4))
        self.assertTrue(((r > 200) & (g < 60) & (b < 60) & (a > 200)).any())    # it does show on a coloured word

    def test_a_words_plate_sits_behind_the_line(self):
        def red(frame):
            r, g, b, a = (frame.astype(int)[..., i] for i in range(4))
            return bool(((r > 200) & (g < 60) & (b < 60) & (a > 200)).any())

        self.assertFalse(red(self.small(10)))
        self.setting["plate"] = {"shape": "box", "colour": "#FF0000", "opacity": 1, "radius": 4, "padding": [8, 12]}
        self.assertTrue(red(self.small(10)))

    def test_a_fade_entrance_and_exit_fade_the_line(self):
        self.setting["entrance"] = {"kind": "fade", "seconds": 0.3}
        self.assertLess(self.small(0)[..., 3].max(), self.small(10)[..., 3].max())
        self.setting["entrance"] = {"kind": "none", "seconds": 0}
        self.setting["exit"] = {"kind": "fade", "seconds": 0.3}
        self.assertLess(self.small(29)[..., 3].max(), self.small(10)[..., 3].max())

    def test_the_schema_refuses_type_on_for_words_and_keeps_it_for_a_title(self):
        import copy

        from project.type_library import styles
        from project.validate import ValidationError, validate

        found = copy.deepcopy(styles.load(None))
        found["frameflow"]["title"]["entrance"] = {"kind": "type_on", "seconds": 0.5}
        validate(found, "type_styles")
        found["frameflow"]["words"]["entrance"] = {"kind": "type_on", "seconds": 0.5}
        with self.assertRaises(ValidationError):
            validate(found, "type_styles")


class ClipsTest(unittest.TestCase):
    """`type` clips in an IR, drawn small (192x108, 0.2 s)."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        from project import hyperframes

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        no_kit = mock.patch.object(hyperframes, "BRAND_FILE", self.folder / "no-kit.json")
        no_kit.start()
        self.addCleanup(no_kit.stop)

    def ir(self, *clips):
        return {"schema_version": "0.5.0",
                "project": {"name": "t", "width": 192, "height": 108, "fps": 30, "source_frame_rate_mode": "cfr"},
                "tracks": [{"id": "Graphics", "type": "graphics", "clips": list(clips)}]}

    def test_render_generated_draws_type_clips_and_leaves_compositions(self):
        from pathlib import Path
        from unittest import mock

        from project.type_library import clips, draw, styles

        card = {"id": "clip1", "timeline_start": 0.0, "timeline_duration": 0.2, "generator": "type", "text": "Nomad",
                "generator_params": {"layout": "product", "price": "$129", "size": "small"}}
        board = {"id": "clip2", "timeline_start": 1.0, "timeline_duration": 0.2, "generator": "hyperframes",
                 "generator_params": {"composition": "C:/boards/tier"}}
        ir = self.ir(card, board)
        with mock.patch.object(draw, "card_movie", wraps=draw.card_movie) as drawn:
            self.assertIs(clips.render_generated(ir, self.folder), ir)
        self.assertEqual(Path(card["source"]).parent, (self.folder / "graphics" / "type").resolve())
        self.assertTrue(Path(card["source"]).is_file())
        self.assertEqual((card["source_in"], card["source_out"]), (0.0, 0.2))
        self.assertNotIn("source", board)
        # no style: frameflow's card setting; the params that shape a card pass on as keywords
        self.assertEqual(drawn.call_args.args, ("Nomad", styles.resolve("frameflow", None, {})["card"], "product",
                                                192, 108, 30, 0.2, self.folder))
        self.assertEqual(drawn.call_args.kwargs, {"price": "$129", "size": "small"})

    def test_a_face_refusal_names_the_style_and_the_text(self):
        from unittest import mock

        from project.type_library import TypeLibraryError, clips, faces

        card = {"id": "clip1", "timeline_start": 0.0, "timeline_duration": 0.2, "generator": "type",
                "style": "terminal", "text": "Nomad"}
        with mock.patch.object(faces, "CACHE_DIR", self.folder / "cache"), \
                mock.patch.object(faces, "_download", side_effect=OSError("no network")):
            with self.assertRaisesRegex(TypeLibraryError, r"^style 'terminal', 'Nomad': face 'JetBrains Mono'"):
                clips.render_generated(self.ir(card), self.folder)

    def test_a_video_without_compositions_needs_no_npx(self):
        from pathlib import Path
        from unittest import mock

        from project import hyperframes
        from project.type_library import clips

        title = {"id": "clip1", "timeline_start": 0.0, "timeline_duration": 0.2, "generator": "type",
                 "style": "frameflow", "text": "Hook", "generator_params": {"layout": "title"}}
        caption = {"id": "clip2", "timeline_start": 0.2, "timeline_duration": 0.2, "generator": "type",
                   "style": "frameflow", "text": "Sale"}
        card = {"id": "clip3", "timeline_start": 0.4, "timeline_duration": 0.2, "generator": "type",
                "style": "frameflow", "text": "Satwik", "generator_params": {"layout": "lower_third"}}
        words = {"id": "clip4", "source": "C:/graphics/words.mov", "source_in": 0.0, "source_out": 0.2,
                 "timeline_start": 0.6, "timeline_duration": 0.2, "generator": "type", "style": "frameflow",
                 "text": "MEET IT"}
        ir = self.ir(title, caption, card, words)
        with mock.patch.object(hyperframes, "_npx", side_effect=AssertionError("npx was called")):
            clips.render_generated(ir, self.folder)
            hyperframes.render_generated(ir, self.folder)
        self.assertTrue(all(Path(c["source"]).is_file() for c in (title, caption, card)))
        self.assertEqual(words["source"], "C:/graphics/words.mov")


class PreviewTest(unittest.TestCase):
    """The preview command. Sizes are 1:1 or tiles at 1920x1080 in memory; only small PNGs reach the disk."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        from project.type_library import __main__ as cli

        self.cli = cli
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        patch = mock.patch.object(cli, "OUT_DIR", self.out)
        patch.start()
        self.addCleanup(patch.stop)

    def read(self, name):
        import cv2

        return cv2.imread(str(self.out / name), cv2.IMREAD_UNCHANGED)

    def test_preview_writes_one_png_per_kind(self):
        self.cli.main(["preview", "frameflow", "--size", "1:1"])
        for kind in ("title", "caption", "card", "words"):
            image = self.read(f"frameflow-{kind}.png")
            self.assertEqual(image.shape[:2], (1080, 1080), kind)
            self.assertGreater(image.std(), 5, kind)    # something is drawn over the plain ground

    def test_preview_of_a_family_uses_that_face(self):
        from unittest import mock

        from project.type_library import draw

        seen = []
        real = draw.card_image
        with mock.patch.object(draw, "card_image", side_effect=lambda *a, **k: seen.append(a[1]["face"]) or real(*a, **k)):
            self.cli.main(["preview", "Arimo", "--text", "Hello there", "--size", "9:16"])
        self.assertTrue(seen)
        self.assertTrue(all(face["family"] == "Arimo" for face in seen))
        self.assertEqual(self.read("Arimo-words.png").shape[:2], (1920, 1080))

    def test_an_unknown_name_is_refused(self):
        from project.type_library import TypeLibraryError

        with self.assertRaises(TypeLibraryError):
            self.cli.main(["preview", "no-such-thing"])

    def test_the_contact_sheet_has_a_tile_per_style(self):
        import copy
        from unittest import mock

        import numpy as np

        from project.type_library import styles

        base = styles.load(None)["frameflow"]
        for n, rows in ((4, 1), (5, 2)):
            many = {f"style-{i}": copy.deepcopy(base) for i in range(n)}
            with mock.patch.object(styles, "load", return_value=many):
                self.cli.main(["preview", "--all"])
            sheet = self.read("contact-sheet.png")
            self.assertEqual(sheet.shape[1], 4 * 480)
            self.assertEqual(sheet.shape[0], rows * (270 + self.cli.LABEL))
            self.assertGreater(sheet[:270, :480].std(), 5)    # the first tile is drawn
        # true colours: the said word is the accent, in BGR order as cv2 reads it
        accent = base["words"]["accent"]
        bgr = np.array([int(accent[i:i + 2], 16) for i in (5, 3, 1)])
        quarter = sheet[135:270, 240:480].astype(int)    # the tile's words quarter
        self.assertTrue((np.abs(quarter - bgr).max(axis=2) < 40).any())

    def test_a_single_word_marks_that_word_and_does_not_crash(self):
        from project.type_library import draw, styles

        setting = styles.resolve("frameflow", None, {})["words"]
        one = draw.words_image("HELLO", setting, 480, 270, 1)
        self.assertTrue((one[..., 3] > 0).any())
        self.assertTrue((one == draw.words_image("HELLO", setting, 480, 270, 0)).all())


if __name__ == "__main__":
    unittest.main()
