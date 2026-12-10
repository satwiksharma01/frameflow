"""Frameflow's renderer against OpenShot's engine: the same IRs drawn by both, chosen frames compared.

Needs OpenShot on this PC (Frameflow's build of it); skipped elsewhere, as CI is.
"""
import json
import tempfile
import unittest
from pathlib import Path

from project import render
from test_render import _clip, _ir, bar, card, counted, plain

TOLERANCE = 2       # the mean difference, in levels of 255, allowed per compared frame (measured at most 1.0)


class TestMatchesOpenShot(unittest.TestCase):
    def setUp(self):
        from project import openshot_build
        from project.openshot_template import profile_dirs
        if openshot_build.install_dir() is None or not profile_dirs():
            self.skipTest("OpenShot is not installed")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def compare(self, ir: dict) -> list[float]:
        """Draw frames 1, the middle and the last but one through both engines; the differences."""
        import cv2
        from project import openshot_build
        from project.compile_mlt import sec_to_frames
        from project.compile_osp import compile_file
        fps = ir["project"]["fps"]
        last = max(sec_to_frames(c["timeline_start"], fps) + sec_to_frames(c["timeline_duration"], fps)
                   for t in ir["tracks"] for c in t["clips"])
        wanted = [1, last // 2, last - 1]
        (self.root / "p.ir.json").write_text(json.dumps(ir), encoding="utf-8")
        osp = compile_file(self.root / "p.ir.json", self.root / "p.osp")
        jobs = [{"frame": n, "layers": None, "out": str(self.root / f"o{n}.png")} for n in wanted]
        (self.root / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
        result = openshot_build.run_script(Path(render.__file__).parent / "openshot_frames.py", str(osp),
                                           str(self.root / "jobs.json"), cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        render.frames(ir, [{"frame": n, "tracks": None, "out": self.root / f"f{n}.png"} for n in wanted])
        differences = []
        for n in wanted:
            theirs, ours = cv2.imread(str(self.root / f"o{n}.png")), cv2.imread(str(self.root / f"f{n}.png"))
            differences.append(round(float(abs(theirs.astype(int) - ours.astype(int)).mean()), 2))
        for n, difference in zip(wanted, differences):
            self.assertLessEqual(difference, TOLERANCE, f"frame {n}")
        return differences

    def test_cuts(self):
        src = counted(self.root / "c.mp4")
        self.compare(_ir([("V1", "video", [_clip("a", src, 0.0, 0.0, 1.0), _clip("b", src, 0.5, 1.5, 0.5)])],
                         1920, 1080))

    def test_a_punch(self):
        punch = [{"at": 0.5, "value": 1.0}, {"at": 0.5 + 1 / 30, "value": 1.3, "curve": "hold"}]
        self.compare(_ir([("V1", "video", [_clip("a", bar(self.root / "b.mp4", 590, 20), 0.0, 0.0, 1.0, transform={
            "fill": True, "position": {"x": 0.1}, "scale": punch})])], 1080, 1920))

    def test_a_push(self):
        push = [{"at": 0.0, "value": 1.0}, {"at": 1.0, "value": 1.5}]
        self.compare(_ir([("V1", "video", [_clip("a", bar(self.root / "b.mp4", 600, 80), 0.0, 0.0, 1.0, transform={
            "fill": True, "position": {"x": 0.1}, "scale": push})])], 1080, 1920))

    def test_a_2x_ramp(self):
        self.compare(_ir([("V1", "video", [_clip("a", counted(self.root / "c.mp4"), 0.0, 0.0, 1.0, source_out=2.0,
                                                 speed=[{"at": 0.0, "value": 2.0, "curve": "hold"}])])], 1920, 1080))

    def test_a_lut(self):
        cube = self.root / "invert.cube"
        cube.write_text("LUT_3D_SIZE 2\n" + "".join(f"{1 - r} {1 - g} {1 - b}\n" for b in (0, 1) for g in (0, 1)
                                                      for r in (0, 1)), encoding="utf-8")
        self.compare(_ir([("V1", "video", [_clip("a", plain(self.root / "g.mp4", "0x404040"), 0.0, 0.0, 1.0,
                                                 effects=[{"type": "lut", "params": {"path": str(cube)}}])])],
                         1920, 1080))

    def test_fades(self):
        self.compare(_ir([("V1", "video", [_clip("a", plain(self.root / "w.mp4", "white"), 0.0, 0.0, 2.0,
                                                 fade_in={"picture": 1.0}, fade_out={"picture": 0.5})])],
                         1920, 1080))

    def test_a_card_over_footage(self):
        self.compare(_ir([("V1", "video", [_clip("a", counted(self.root / "c.mp4"), 0.0, 0.0, 1.0)]),
                          ("Graphics", "graphics", [_clip("b", card(self.root / "k.mov", (100, 60, 120, 60)),
                                                          0.0, 0.0, 1.0)])], 1920, 1080))

    def test_a_9_16_reframe(self):
        self.compare(_ir([("V1", "video", [_clip("a", bar(self.root / "b.mp4", 590, 20), 0.0, 0.0, 1.0,
                                                 transform={"fill": True, "position": {"x": 0.1}})])], 1080, 1920))


if __name__ == "__main__":
    unittest.main()
