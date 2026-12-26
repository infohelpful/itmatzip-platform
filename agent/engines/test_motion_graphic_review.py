"""화면 자동 점검: 도구가 보는 규칙 (렌더 없이 만든 그림으로)."""
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from engines import motion_graphic_review as mgv


def element(eid, kind="text", **over):
    return {"id": eid, "type": kind, "enter": {"f": 0, "dur": 5, "kind": "fade"}, "moves": [], "fx": [], **over}


def scene(elements, sec=6.0, **over):
    return {"id": "s1", "type": "FULL", "from": 0, "durationInFrames": round(sec * 30), "elements": elements, "camera": {}, "idea": "", "subs": [], **over}


class Checks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def shots(self, s, draw, texts=()):
        got = {}
        for i, f in enumerate(mgv.frames_of(s, 30)):
            im = Image.new("RGB", (960, 540), (10, 12, 20))
            draw(ImageDraw.Draw(im), i)
            path = Path(self.tmp.name) / f"{f}.png"
            im.save(path)
            got[f] = {"file": path, "texts": list(texts), "error": None}
        return got

    moving = staticmethod(lambda d, i: d.rectangle([50 + i * 60, 100, 500 + i * 60, 400], fill=(220, 220, 220)))

    def test_good_scene_has_no_problem(self):
        s = scene([element("a"), element("b")])
        self.assertEqual(mgv.check_stills(s, self.shots(s, self.moving, [["a", "제목", 100, 100, 600, 200, 1], ["b", "설명", 100, 300, 600, 380, 1]]), 30), [])

    def test_empty_and_frozen_screens(self):
        s = scene([element("a")])
        self.assertTrue(any("비어" in x for x in mgv.check_stills(s, self.shots(s, lambda d, i: None), 30)))
        self.assertTrue(any("멈춰" in x for x in mgv.check_stills(s, self.shots(s, lambda d, i: d.rectangle([50, 50, 700, 400], fill=(200, 0, 0))), 30)))

    def test_text_position(self):
        s = scene([element("a"), element("b")])
        rows = [["a", "아래로 내려온 글", 100, 850, 700, 950, 1], ["b", "잘린 글", 1700, 200, 2010, 300, 1]]
        got = mgv.check_stills(s, self.shots(s, self.moving, rows), 30)
        self.assertEqual(len(got), 2)
        self.assertTrue(any("자막 자리" in x for x in got) and any("잘립니다" in x for x in got))

    def test_overlap_is_ignored_only_while_moving(self):
        rows = [["a", "첫째", 100, 100, 600, 200, 1], ["b", "둘째", 150, 120, 640, 210, 1]]
        s = scene([element("a"), element("b")])
        self.assertTrue(any("겹칩니다" in x for x in mgv.check_stills(s, self.shots(s, self.moving, rows), 30)))
        s = scene([element("a"), element("b", enter={"f": 0, "dur": 999, "kind": "fade"})])
        self.assertEqual(mgv.check_stills(s, self.shots(s, self.moving, rows), 30), [])

    def test_missing_material_is_reported(self):
        s = scene([element("a")])
        got = self.shots(s, self.moving)
        next(iter(got.values()))["error"] = "Error loading image"
        self.assertIn("그리지 못했습니다", mgv.check_stills(s, got, 30)[0])

    def test_answer_for_unknown_scene_is_dropped(self):
        self.assertEqual(mgv.read_review({"scenes": [{"id": "s1", "problems": ["가려짐", ""]}, {"id": "zz", "problems": ["x"]}]}, [scene([])]), {"s1": ["가려짐"]})

    def test_problem_written_as_object_is_read_as_text(self):
        self.assertEqual(mgv.read_review({"scenes": [{"id": "s1", "see": "막대", "problems": [{"text": "막대가 겹침"}, {}, None]}]}, [scene([])]), {"s1": ["막대가 겹침"]})

    def test_last_picture_is_taken_before_the_next_scene_fades_in(self):
        for n in (30, 68, 135, 400):
            frames = mgv.frames_of({"from": 100, "durationInFrames": n}, 30)
            self.assertGreaterEqual(len(frames), 3)
            self.assertLessEqual(frames[-1], 100 + n - 1 - 7)


if __name__ == "__main__":
    unittest.main()
