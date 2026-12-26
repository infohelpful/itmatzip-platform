"""python -m unittest engines.test_motion_graphic_design"""
import unittest

from engines import motion_graphic_design as mgd


def subs():
    # 초당 30프레임 가정: 1번 0~90, 2번 90~180, 3번 180~270
    return {1: {"s": 3, "e": 90, "a": 0.1, "b": 3.0, "t": "하나"}, 2: {"s": 93, "e": 180, "a": 3.1, "b": 6.0, "t": "둘"},
            3: {"s": 183, "e": 270, "a": 6.1, "b": 9.0, "t": "셋"}}


def design(segments):
    return {"version": 2, "style": "MINT_WAVE", "fps": {"num": 30, "den": 1, "value": 30.0}, "width": 1920, "height": 1080,
            "durationInFrames": 600, "segments": segments}


if __name__ == "__main__":
    unittest.main()


class StyleTests(unittest.TestCase):
    def test_style_is_made_readable_and_dark(self):
        from engines import motion_graphic_styles as st
        r = st.normalize_style({"name": "밝은 시안", "bg": "waves", "energy": 3, "colors": {"bg": "#e8e8e8", "deep": "#ffffff", "primary": "#333333",
                                                                                          "accent": "#555555", "text": "#999999", "text2": "#bbbbbb"}})
        c = r["colors"]
        self.assertLess(st.luminance(c["bg"]), 0.08)               # 배경은 어둡게
        self.assertGreaterEqual(st.contrast(c["text"], c["bg"]), 7.0)  # 글자는 읽히게
        self.assertGreaterEqual(st.contrast(c["accent"], c["bg"]), 4.5)
        self.assertEqual((r["bg"], r["energy"]), ("waves", 1.4))     # 범위 밖은 clamp

    def test_bad_style_falls_back(self):
        from engines import motion_graphic_styles as st
        self.assertEqual(st.normalize_style("x")["colors"]["bg"], "#001E3C")
        self.assertEqual(st.normalize_style({"bg": "mystery", "colors": {"bg": "red"}})["bg"], "aurora")


class HistoryTests(unittest.TestCase):
    def test_history_reads_projects_automatically(self):
        import json
        import os
        import tempfile
        from pathlib import Path
        from engines import motion_graphic_styles as st
        root = Path(tempfile.mkdtemp())
        os.environ["ITMATZIP_MOTION_PROJECTS"] = str(root)
        try:
            for pid, name, ts, style in (("mg_a", "595화 윈도우 검색.mp4", "2026-11-18T10:00:00", {"name": "블루", "bg": "grid", "colors": {"bg": "#001e3c"}}),
                                         ("mg_b", "601화 무음.mp4", "2026-11-19T10:00:00", {"name": "민트", "bg": "waves", "colors": {"bg": "#04121a"}}),
                                         ("mg_c", "디자인 없는 프로젝트.mp4", "", None),
                                         ("mg_b2", "설계만 하고 내보내지 않은.mp4", "2026-11-20T10:00:00", {"name": "레드", "bg": "grid", "colors": {"bg": "#0b0608"}})):
                d = root / pid
                d.mkdir()
                (d / "project.json").write_text(json.dumps({"id": pid, "video_name": name, "created": ts}), encoding="utf-8")
                if style:
                    (d / "design.json").write_text(json.dumps({"version": 2, "style": style, "updated": ts}), encoding="utf-8")
                if style and pid != "mg_b2":
                    (d / "output.mp4").write_bytes(b"x")  # 내보내기를 끝낸 프로젝트
            items = st.list_styles()
            names = [x["name"] for x in items if not x["seed"]]
            self.assertEqual(names, ["601화 무음", "595화 윈도우 검색"])        # 최근 순, 프로젝트 이름(확장자 없이), 설계서 없거나 내보내지 않은 프로젝트는 제외
            self.assertEqual([x["id"] for x in st.list_styles(exclude="mg_b") if not x["seed"]], ["mg_a"])  # 열린 프로젝트는 뺀다
            self.assertEqual(sum(1 for x in items if x["seed"]), 2)             # 이전 작업 두 개는 항상 함께
            got = st.as_design(st.get_style("mg_a"))
            self.assertEqual((got["bg"], got["ref"], got["ref_name"]), ("grid", "mg_a", "595화 윈도우 검색"))
            self.assertIsNone(st.get_style("../etc"))
        finally:
            os.environ.pop("ITMATZIP_MOTION_PROJECTS", None)


class FailureTests(unittest.TestCase):
    def test_reason_is_readable(self):
        got = mgd.why_failed("codex", 1, "ERROR: You\u2019ve hit your usage limit. Upgrade to Pro (https://x), or try again at 9:05 PM.\ntokens used\n19,580", "")
        self.assertIn("Codex 사용 한도를 넘었습니다 (다시 쓸 수 있는 때: 9:05 PM)", got)
        self.assertIn("한도", mgd.why_failed("claude", 1, "", "You've hit your limit \u00b7 resets 9pm"))
        self.assertIn("로그인", mgd.why_failed("claude", 1, "", "Not logged in \u00b7 Please run /login"))
        self.assertIn("로그인이 풀렸", mgd.why_failed("claude", 1, "", "Failed to authenticate: this login reached its time limit and cannot be renewed. Run `claude auth login` to sign in again"))
        self.assertIn("boom", mgd.why_failed("codex", 2, "trace\nboom", ""))


class QualityGateTests(unittest.TestCase):

    def test_static_source_frames_become_content_graphics_and_keys_are_filled(self):
        scene = {"template": "IMAGE_CARDS", "vars": {"header": "램 선택", "t1": "용량표", "t2": "후기",
                 "s1": "어려운 사양", "s2": "제각각인 의견", "img1": "frames/one.jpg", "img2": "frames/two.jpg"},
                 "beats": [{"sub": 1, "frame": 0}], "keys": [{"sub": 1, "frame": 0, "text": "램 선택"}]}
        d = design([{"id": "A", "type": "FULL", "from": 0, "durationInFrames": 270, "title": "램 선택",
                     "scenes": [scene], "beats": scene["beats"]}])
        d["durationInFrames"] = 270
        an = {"subs": {str(n): {**s, "mean": .04, "moving": 0.0} for n, s in subs().items()}}
        report = mgd.finalize_design(d, an)
        self.assertEqual(report["stale_frames_removed"], 2)
        self.assertEqual(report["graphic_fallbacks"], 1)
        self.assertEqual(report["keys_added"], 2)
        self.assertEqual(scene["template"], "COMPARE")
        self.assertEqual(scene["vars"]["left"], "용량표")
        self.assertEqual([k["sub"] for k in scene["keys"]], [1, 2, 3])
        mgd.validate_design(d)

    def test_apply_repairs_existing_static_project_without_video_capture(self):
        import json
        import os
        import tempfile
        from pathlib import Path
        from engines import motion_graphic as mg
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("ITMATZIP_MOTION_PROJECTS")
            os.environ["ITMATZIP_MOTION_PROJECTS"] = tmp
            try:
                pid = "mg_20261121_000000_abcd"
                root = Path(tmp) / pid
                root.mkdir()
                (root / "project.json").write_text(json.dumps({"id": pid, "video_path": "unused.mp4"}), encoding="utf-8")
                an = {"subs": {str(n): {**s, "mean": .01, "moving": 0} for n, s in subs().items()}}
                (root / "analysis.json").write_text(json.dumps(an), encoding="utf-8")
                sc = {"template": "SHOWCASE", "vars": {"header": "RAM", "caption": "16GB", "img": "frames/missing.jpg"},
                      "beats": [{"sub": 1, "frame": 0}]}
                d = design([{"id": "A", "type": "FULL", "from": 0, "durationInFrames": 270,
                             "scenes": [sc], "beats": sc["beats"]}])
                d["durationInFrames"] = 270
                mg._write_json(root / "design.json", d)
                got = mgd.apply(pid)
                self.assertTrue(got["applied"])
                self.assertEqual(got["segments"][0]["scenes"][0]["template"], "STATEMENT")
                self.assertEqual(got["quality"]["graphic_fallbacks"], 1)
            finally:
                if old is None:
                    os.environ.pop("ITMATZIP_MOTION_PROJECTS", None)
                else:
                    os.environ["ITMATZIP_MOTION_PROJECTS"] = old


class OpenDirTests(unittest.TestCase):
    def test_open_project_folder_launches_explorer_with_the_project_dir(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest import mock
        from engines import motion_graphic as mg
        root = Path(tempfile.mkdtemp())
        os.environ["ITMATZIP_MOTION_PROJECTS"] = str(root)
        try:
            pid = "mg_20261121_000000_abcd"
            (root / pid).mkdir()
            with mock.patch.object(mg.subprocess, "Popen") as popen:
                self.assertEqual(mg.open_project_folder(pid), os.name == "nt")
                if os.name == "nt":
                    self.assertEqual(popen.call_args[0][0], ["explorer", str(root / pid)])
            with mock.patch.object(mg.subprocess, "Popen") as popen:
                self.assertFalse(mg.open_project_folder("mg_20261121_000000_ffff"))  # 없는 프로젝트는 열지 않는다
                popen.assert_not_called()
        finally:
            os.environ.pop("ITMATZIP_MOTION_PROJECTS", None)


class UserImageTests(unittest.TestCase):
    PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32

    def _project(self):
        import json
        import os
        import tempfile
        from pathlib import Path
        root = Path(tempfile.mkdtemp())
        os.environ["ITMATZIP_MOTION_PROJECTS"] = str(root)
        self.addCleanup(lambda: os.environ.pop("ITMATZIP_MOTION_PROJECTS", None))
        pid = "mg_20261121_000000_abcd"
        (root / pid).mkdir()
        (root / pid / "project.json").write_text(json.dumps({"id": pid, "video_path": "x.mp4"}), encoding="utf-8")
        return pid

    def test_upload_checks_content_not_extension(self):
        pid = self._project()
        got = mgd.save_user_image(pid, "내 사진.exe", self.PNG)
        self.assertTrue(got["name"].endswith(".png"))           # 확장자가 아니라 내용으로 판단
        self.assertEqual(mgd.save_user_image(pid, "내 사진.png", self.PNG)["name"], "내_사진_2.png")  # 이름 충돌은 번호로
        with self.assertRaises(ValueError):
            mgd.save_user_image(pid, "a.png", b"MZ\x90\x00 not an image")
        with self.assertRaises(ValueError):
            mgd.save_user_image(pid, "big.png", self.PNG + b"0" * mgd.USER_IMAGE_MAX)
        self.assertEqual(len(mgd.list_user_images(pid)), 2)
        self.assertTrue(mgd.delete_user_image(pid, "../" + got["name"]))  # 경로 조작은 파일 이름만 본다

