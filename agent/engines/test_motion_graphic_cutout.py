"""배경 제거 결과 판정 시험 (엔진은 부르지 않는다)."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image, ImageDraw, ImageFilter

from engines import motion_graphic_cutout as mgc


def alpha(box, level=255, size=(400, 300)):
    im = Image.new("L", size, 0)
    ImageDraw.Draw(im).rectangle(box, fill=level)
    return im


class Cutout(unittest.TestCase):
    def test_good_and_bad_results(self):
        self.assertEqual(mgc.check(alpha((60, 60, 340, 240))), "")
        self.assertIn("거의 없음", mgc.check(alpha((190, 140, 200, 150))))
        self.assertIn("지워지지", mgc.check(alpha((0, 0, 400, 300))))
        half = alpha((60, 60, 200, 240))
        ImageDraw.Draw(half).rectangle((201, 60, 340, 240), fill=120)
        self.assertIn("반투명", mgc.check(half))
        self.assertIn("잘려", mgc.check(alpha((0, 40, 300, 260))))

    def test_plain_background_is_removed_without_the_engine(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(mgc, "is_ready", return_value=False):
            root = Path(tmp)
            im = Image.new("RGB", (1200, 900), (245, 245, 245))
            soft = Image.new("L", im.size, 0)
            ImageDraw.Draw(soft).ellipse((280, 560, 940, 680), fill=70)
            im.paste((60, 60, 60), (0, 0), soft.filter(ImageFilter.GaussianBlur(25)))  # 그림자
            d = ImageDraw.Draw(im)
            d.rectangle((300, 300, 899, 599), fill=(10, 120, 60))
            d.rectangle((500, 400, 600, 500), fill=(245, 245, 245))  # 제품 안의 흰 상표
            d.rectangle((40, 40, 60, 60), fill=(90, 20, 20))  # 떨어진 얼룩
            im.save(root / "in.png")
            w, h = mgc.cut_any(root / "in.png", root / "web/a.png")
            self.assertTrue(600 <= w <= 640 and 300 <= h <= 345, (w, h))
            with Image.open(root / "web/a.png") as out:
                self.assertEqual(out.getpixel((w // 2, 150))[3], 255)
            for y in range(900):
                for x in range(0, 1200, 7):
                    im.putpixel((x, y), (x % 256, y % 256, 90))
            im.save(root / "busy.png")
            with self.assertRaises(ValueError):
                mgc.cut_any(root / "busy.png", root / "web/b.png")
            self.assertFalse((root / "web/b.png").exists())

    def test_result_is_trimmed_and_workspace_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "job/out").mkdir(parents=True)
            im = Image.new("RGBA", (1200, 900), (10, 120, 60, 255))
            im.putalpha(alpha((300, 300, 899, 599), size=(1200, 900)))
            im.save(root / "job/out/cut.png")
            with mock.patch.object(mgc.bg, "WORKSPACE_ROOT", root), mock.patch.object(mgc.bg, "remove_background", return_value=SimpleNamespace(cutout_path=root / "job/out/cut.png")):
                self.assertEqual(mgc.cut(root / "in.jpg", root / "web/a.png"), (612, 312))
            self.assertTrue((root / "web/a.png").is_file())
            self.assertFalse((root / "job").exists())


if __name__ == "__main__":
    unittest.main()
