"""긴 영상: 나눠 판단하고, 어디서 멈춰도 이어 가는가 (AI 는 가짜로 바꿔 넣는다)."""
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from engines import motion_graphic as mg
from engines import motion_graphic_plan as mgp
from engines.test_motion_graphic_plan import STYLE

COUNT, FPS = 120, 30


def analysis():
    subs = [{"n": n, "s": (n - 1) * 90, "e": (n - 1) * 90 + 84, "a": (n - 1) * 3.0, "b": (n - 1) * 3.0 + 2.8, "t": f"자막 {n} 번째 말", "k": "말"} for n in range(1, COUNT + 1)]
    return {"fps": {"num": FPS, "den": 1, "value": 30.0}, "duration_frames": COUNT * 90, "duration_sec": COUNT * 3.0, "width": 1920, "height": 1080, "logo_candidates": [],
            "subs": subs, "blank": False}


class Long(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "assets").mkdir()
        style = {**STYLE, "name": "참고", "summary": "남색 무대"}
        (self.dir / "style.json").write_text(json.dumps(style, ensure_ascii=False), encoding="utf-8")
        (self.dir / "project.json").write_text(json.dumps({"id": "p", "video_path": str(self.dir / "없음.mp4")}), encoding="utf-8")
        self.calls, self.trip, self.reviews = [], None, []
        self.lock = threading.Lock()
        data = analysis()
        subs = {s["n"]: s for s in data["subs"]}
        ref = {"key": "k", "name": "참고", "path": "x", "exists": True, "analyzed": True}
        for target, name, value in (
            (mg, "project_dir", lambda pid: self.dir), (mg, "is_ready", lambda: True), (mgp.mgd, "ensure_analysis", lambda pid: data), (mgp.mgd, "_subs", lambda a: subs),
            (mgp, "list_references", lambda pid: [ref]), (mgp.mgr, "folder_of", lambda key: self.dir), (mgp.mgr, "merge_styles", lambda styles: dict(style)),
            (mgp.mgd, "_cli", self.cli), (mgp.mgf, "find", self.find), (mgp, "run_review", self.review), (mgp, "RETRY_WAIT", 0), (mgp.mgd, "cue_frames", lambda a: []),
        ):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    # ── 가짜 AI ──
    def tell(self, kind, detail=None):
        with self.lock:
            self.calls.append((kind, detail))
            if self.trip and self.trip[0] == kind and sum(1 for k, _ in self.calls if k == kind) >= self.trip[1]:
                raise self.trip[2]

    def cli(self, job_id, client, prompt, work, effort, images=None, web=False):
        if "나눠 맡을 사람들이" in prompt:
            self.tell("outline")
            return {"subject": "램", "motif": "chips", "chapters": [{"from": n, "title": f"{n}장", "gist": "말"} for n in (1, 31, 71, 101)], "recurring": [{"what": "램", "query": "ram", "kind": "photo"}]}
        if "장면 나누기" in prompt:
            a, b = map(int, re.search(r"자막 (\d+)~(\d+)만", prompt).groups())
            self.tell("judge", (a, b))
            return {"scenes": [{"start": f"{n}:0", "source": "PHOTO" if n % 10 == 1 else "GRAPHIC", "idea": f"{n} 번 자막을 그림으로 보여 준다", "use": [], "need": {"kind": "photo", "what": f"물건 {n}", "query": f"thing {n}"} if n % 10 == 1 else None,
                                "fallback": {"source": "GRAPHIC", "idea": "그림으로 대신 보여 준다"}} for n in range(a, b + 1, 2)]}
        if "영상 편집 검수자" in prompt:
            self.tell("second")
            return {"changes": []}
        if "장면에 쓸 자료를 웹에서 받았습니다" in prompt:
            self.tell("final")
            return {"changes": []}
        ids = re.findall(r"^\[(s\d+)\] [\d.]+~", prompt, re.M)
        self.tell("scenes", ids)
        return {"scenes": [{"id": i, "elements": [{"id": "bg", "type": "stage"}, {"id": "t", "type": "title", "text": "제목", "x": 960, "y": 120}]} for i in ids]}

    def find(self, needs, subject, assets, work, web, look, alpha, tell, stop, skip=None):
        self.tell("find", [n["query"] for n in needs])
        for n in needs:
            n.update(ids=[], why="없음", dropped=[], got=[])
        return {}

    def review(self, job_id, pid, client, design, plan, made, subs, items, url, keep, part, note):
        self.tell("review", [s["id"] for s in part])
        self.reviews.append([s["id"] for s in part])
        return len(part), 1, 0

    def run_job(self, fresh=False):
        mgp.mgd._jobs["j"] = {"steps": [{"key": k} for k in ("style", "judge", "assets", "scenes", "review")], "_procs": []}
        self.addCleanup(lambda: mgp.mgd._jobs.pop("j", None))
        return mgp.run_design("j", "p", "codex", "", "", None, fresh=fresh)

    def made(self):
        return json.loads((self.dir / "design.json").read_text(encoding="utf-8"))

    def kinds(self, kind):
        return [d for k, d in self.calls if k == kind]

    # ── 시험 ──
    def test_whole_video_is_split_and_joined_without_gaps(self):
        msg = self.run_job()
        parts = sorted(self.kinds("judge"))
        self.assertEqual((parts[0][0], parts[-1][1]), (1, COUNT))
        self.assertTrue(all(b - a < mgp.PART_SUBS for a, b in parts))
        self.assertEqual([a for a, _ in parts[1:]], [b + 1 for _, b in parts[:-1]])
        at = 0
        for s in self.made()["segments"]:
            self.assertEqual(s["from"], at)
            at += s["durationInFrames"]
        self.assertEqual(at, COUNT * 90)
        asked = [i for ids in self.kinds("scenes") for i in ids]
        self.assertEqual(len(set(asked)), 60)
        self.assertEqual([i for part in self.reviews for i in part], [f"s{i}" for i in range(1, 61)])
        self.assertIn("장면 60개", msg)
        self.assertIsNone(mgp.unfinished("p"))

    def test_stopping_anywhere_keeps_what_is_done(self):
        limit = RuntimeError("Codex 사용 한도를 넘었습니다")
        for kind, nth, stage in (("judge", 2, "judge"), ("find", 1, "assets"), ("scenes", 4, "scenes"), ("review", 2, "review")):
            with self.subTest(kind):
                (self.dir / "plan.json").unlink(missing_ok=True)
                self.calls, self.reviews, self.trip = [], [], (kind, nth, limit)
                with self.assertRaises(RuntimeError):
                    self.run_job()
                left = mgp.unfinished("p")
                self.assertEqual(left["stage"], stage)
                kept = set(json.loads((self.dir / "plan.json").read_text(encoding="utf-8")).get("made") or {})
                self.calls, self.trip = [], None
                self.run_job()
                self.assertIsNone(mgp.unfinished("p"))
                self.assertEqual(self.kinds("outline"), [])
                if stage in ("scenes", "review"):
                    self.assertEqual(self.kinds("judge") + self.kinds("find"), [])
                if stage == "review":
                    self.assertEqual(self.kinds("scenes"), [])
                    self.assertEqual(self.reviews[0], [f"s{i}" for i in range(1, 31)])
                    self.assertEqual(self.kinds("review"), [[f"s{i}" for i in range(31, 61)]])
                if stage == "scenes":
                    self.assertTrue(kept)
                    self.assertFalse(kept & {i for ids in self.kinds("scenes") for i in ids})

    def test_changed_directions_or_fresh_start_over(self):
        self.trip = ("scenes", 4, RuntimeError("사용 한도"))
        with self.assertRaises(RuntimeError):
            self.run_job()
        self.trip, self.calls = None, []
        self.run_job(fresh=True)
        self.assertEqual(len(self.kinds("outline")), 1)

    def test_one_passing_error_does_not_stop_the_work(self):
        self.trip = ("outline", 1, RuntimeError("연결이 끊겼습니다"))
        real = self.cli

        def once(*a, **k):
            try:
                return real(*a, **k)
            finally:
                self.trip = None
        with mock.patch.object(mgp.mgd, "_cli", once):
            self.run_job()
        self.assertEqual(len(self.kinds("outline")), 2)

    def test_edit_during_a_pause_survives(self):
        self.trip = ("scenes", 4, RuntimeError("사용 한도"))
        with self.assertRaises(RuntimeError):
            self.run_job()
        scene = {**self.made()["segments"][0], "idea": "사용자가 고친 장면"}
        mgp._sync_made("p", {"s1": scene})
        self.trip = None
        self.run_job()
        self.assertEqual(self.made()["segments"][0]["idea"], "사용자가 고친 장면")


class Parts(unittest.TestCase):
    def test_parts_follow_chapters_and_stay_small(self):
        numbers = list(range(5, 205))
        parts = mgp.split_parts(numbers, [5, 15, 40, 150, 999])
        self.assertEqual([n for p in parts for n in p], numbers)
        self.assertTrue(all(len(p) <= mgp.PART_SUBS for p in parts))
        self.assertEqual(parts[0], list(range(5, 40)))
        self.assertEqual(mgp.split_parts([1, 2, 3], []), [[1, 2, 3]])

    def test_failure_stops_the_rest(self):
        seen = []

        def work(i):
            seen.append(i)
            time.sleep(0.02)
            if i == 1:
                raise RuntimeError("한도")
        with self.assertRaisesRegex(RuntimeError, "한도"):
            mgp._spread(work, list(range(60)))
        self.assertLess(len(seen), 12)


class Repeats(unittest.TestCase):
    ITEMS = {"w1": {"web": True, "alpha": False, "kind": "photo"}, "w2": {"web": True, "alpha": False, "kind": "photo"}, "w3": {"web": True, "alpha": True, "kind": "photo"}, "u1": {"alpha": False, "kind": "photo"}}

    def test_one_photo_does_not_fill_a_long_video(self):
        scenes = [{"id": f"s{i}", "source": "PRODUCT" if u == "w3" else "PHOTO", "use": [u], "reason": "", "idea": "사진", "fallback": {"source": "GRAPHIC", "idea": "그림"}} for i, u in enumerate(["w1"] * 5 + ["w3"] * 6 + ["u1"] * 6)]
        self.assertEqual(mgp.limit_repeats(scenes, self.ITEMS), 5 - mgp.PHOTO_REPEAT)
        self.assertEqual([s["source"] for s in scenes[:5]], ["PHOTO"] * 3 + ["GRAPHIC"] * 2)
        self.assertEqual((scenes[4]["use"], scenes[4]["idea"]), ([], "그림"))
        self.assertNotIn("GRAPHIC", [s["source"] for s in scenes[5:]])

    def test_shared_material_is_handed_out_in_turn(self):
        scenes = [{"id": f"s{i}", "source": "PHOTO", "use": [], "need": None} for i in range(4)]
        mgp.give_found(scenes, [{"kind": "photo", "what": "램", "query": "ram", "scenes": [s["id"] for s in scenes], "ids": ["w1", "w2"], "why": ""}], self.ITEMS)
        self.assertEqual([s["use"] for s in scenes], [["w1"], ["w2"], ["w1"], ["w2"]])


class LimitDuringSearch(unittest.TestCase):
    def test_usage_limit_stops_the_search_instead_of_dropping_scenes(self):
        from engines import motion_graphic_search as mgf
        self.assertEqual(mgp.mai.classify_failure("Codex 사용 한도를 넘었습니다 (다시 쓸 수 있는 때: 9:05 PM)."), "quota")
        self.assertEqual(mgp.mai.classify_failure("Claude Code 로그인이 풀렸습니다."), "login_required")

        def limited(prompt):
            raise RuntimeError("Codex 사용 한도를 넘었습니다.")
        need = {"kind": "photo", "what": "램", "query": "ram", "scenes": ["s1"], "lines": ["말"], "sec": 3.0}
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(RuntimeError, "사용 한도"):
            mgf.find([need], "램", Path(tmp) / "a", Path(tmp) / "w", limited, None, None, lambda m: None, lambda: False)


class SharedCut(unittest.TestCase):
    def test_material_for_many_scenes_is_searched_wider(self):
        from engines import motion_graphic_search as mgf
        many = {"n": 1, "kind": "cutout", "what": "램", "query": "ram", "lines": ["말"], "scenes": [f"s{i}" for i in range(9)], "got": [{"id": f"c{i}", "kind": "photo", "title": "", "about": "", "date": ""} for i in range(6)]}
        one = {**many, "scenes": ["s1"]}
        said = {"items": [{"id": f"c{i}", "subject": True, "era": True, "clean": True, "sharp": True, "rank": i} for i in range(6)]}
        self.assertEqual((len(mgf.accept(many, said)), len(mgf.accept(one, said))), (mgf.KEEP, 2))
        self.assertIn("장면 9개가 함께", mgf.search_prompt([many], "램"))
        self.assertNotIn("개가 함께 씁니다", mgf.search_prompt([one], "램"))

    def test_a_clean_sibling_replaces_a_photo_that_cannot_be_cut(self):
        with tempfile.TemporaryDirectory() as tmp:
            items = {u: {"kind": "photo", "alpha": False, "web": True, "file": f"web/{u}.jpg", "name": f"{u}.jpg", "what": u} for u in ("white", "black")}
            scenes = [{"id": f"s{i}", "source": "PRODUCT", "use": [["white", "black"][i % 2]], "need": None, "reason": ""} for i in range(4)]

            def cut(photo, dest):
                if photo.stem == "white":
                    raise ValueError("배경이 지워지지 않음")
                return 900, 300
            with mock.patch.object(mgp.mg, "project_dir", lambda pid: Path(tmp)), mock.patch.object(mgp.mgcut, "cut_any", cut), mock.patch.object(mgp, "_clean_cuts", lambda *a: set(a[-1])), \
                    mock.patch.object(mgp, "_keep_web"), mock.patch.object(mgp.mgd, "_step"), mock.patch.dict(mgp.mgd._jobs, {"j": {}}):
                mgp.cut_products("j", "p", "claude", scenes, items, last=True, needs=[{"ids": ["white", "black"], "scenes": [s["id"] for s in scenes]}])
            self.assertEqual({s["source"] for s in scenes}, {"PRODUCT"})
            self.assertEqual(len({s["use"][0] for s in scenes}), 1)
            self.assertTrue(items[scenes[0]["use"][0]]["alpha"])


class Export(unittest.TestCase):
    def test_sound_difference_is_told(self):
        self.assertEqual(mg.sound_warning((-20.0, -1.0), (-20.3, -1.2)), "")
        self.assertIn("소리 크기", mg.sound_warning((-20.0, -1.0), (-23.0, -1.0)))
        self.assertIn("소리가 없습니다", mg.sound_warning((-20.0, -1.0), None))
        self.assertEqual(mg.sound_warning(None, None), "")

    def test_disk_space_is_checked_before_a_long_render(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(mg, "project_dir", lambda pid: Path(tmp)):
            (Path(tmp) / "v.mp4").write_bytes(b"0" * 1000)
            meta = {"video_path": str(Path(tmp) / "v.mp4"), "duration_sec": 700}
            for free, ok in ((3e9, False), (9e9, True)):
                with mock.patch.object(mg.shutil, "disk_usage", return_value=mock.Mock(free=free)):
                    self.assertEqual(mg.missing_space("p", meta) == "", ok)

    def test_silent_renderer_is_stopped_but_slow_one_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for body, ok in (("import time\nfor i in range(8):\n print('{\"type\":\"progress\"}',flush=True); time.sleep(0.3)", True), ("import time\ntime.sleep(60)", False)):
                (base / "render.mjs").write_text(body, encoding="utf-8")
                with mock.patch.object(mg, "node_exe", lambda: Path(sys.executable)), mock.patch.object(mg, "core_dir", lambda: base), mock.patch.object(mg, "_node_env", lambda: dict(os.environ)):
                    if ok:
                        mg._node_job("render", {}, base, timeout=1.5)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "응답하지 않아"):
                            mg._node_job("render", {}, base, timeout=1)
                    self.assertFalse((base / "tmp").exists())


if __name__ == "__main__":
    unittest.main()
