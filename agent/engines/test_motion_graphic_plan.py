"""참고 영상 분석 · 소스 판단 · 장면 설계 시험 (AI 는 가짜로 바꿔 넣는다)."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from engines import motion_graphic as mg
from engines import motion_graphic_plan as mgp
from engines import motion_graphic_reference as mgr
from engines import motion_graphic_scene as mgs

SUBS = mgp.EXAMPLE_SUBS
ITEMS = {"u1": {"file": "user/ssd.png", "name": "ssd.png", "w": 900, "h": 300, "alpha": True, "kind": "photo", "what": "SSD 제품컷"},
         "u2": {"file": "user/pc.jpg", "name": "pc.jpg", "w": 1600, "h": 900, "alpha": False, "kind": "photo", "what": "PC 사진"}}
STYLE = {"summary": "남색 무대", "palette": {}, "typography": "", "space": "", "motif": "chips", "floor": True, "subject": "", "motion": "", "transitions": "", "avoid": [],
         "patterns": [{"when": "수치", "how": "막대", "source": "graphic"}], "sourceMix": {"graphic": 0.6, "photo": 0.4}, "rhythm": {"median_sec": 3.0, "short_ratio": 0.4}}


def plan_of(*rows, numbers=(7, 8, 9), end=31.5):
    scenes, errors = mgp.read_plan({"scenes": list(rows)}, SUBS, list(numbers), ITEMS, 20.0, end)
    for i, (s, n) in enumerate(zip(scenes, [*scenes[1:], {"sec": end}]), start=1):
        s["id"], s["end"] = f"s{i}", n["sec"]
    return scenes, errors


class Reference(unittest.TestCase):
    def test_bounds_from_vanishing_and_jump(self):
        gone, diff = [0.0] * 100, [1.0] * 100
        gone[30], gone[33], gone[60], diff[80] = 0.9, 0.7, 0.55, 40.0
        self.assertEqual(mgr.pick_bounds(gone, diff, 100), [30, 60, 80])

    def test_every_shot_is_seen_at_least_three_times(self):
        self.assertEqual(len(mgr.picks({"a": 10, "b": 20})), 3)
        long = mgr.picks({"a": 0, "b": 50})
        self.assertGreaterEqual(len(long), 5)
        self.assertLessEqual(len(mgr.picks({"a": 0, "b": 3000})), 14)

    def test_style_repairs_unreadable_colors(self):
        info = {"name": "x", "duration": 9, "covers": [], "rhythm": {}, "sourceMix": {}, "colors": {"mode": "dark", "background": "#050a18", "background_deep": "#02040a", "background_lit": "#10285e", "accents": [{"color": "#2e8bff", "share": 0.8}]}}
        raw = {"palette": {"bg": "#ffffff", "text": "#0a0a0a", "primary": "red"}, "patterns": [{"when": "a", "how": "b", "source": "html"}] * 3, "motif": "<b>"}
        style = mgr.normalize_style(raw, info)
        self.assertEqual((style["palette"]["bg"], style["palette"]["primary"], style["motif"]), ("#02040a", "#2e8bff", "none"))
        self.assertGreater(mgr._luma(style["palette"]["text"]), 0.8)
        with self.assertRaises(RuntimeError):
            mgr.normalize_style({"patterns": []}, info)

    def test_accent_that_melts_into_background_is_replaced(self):
        info = {"name": "x", "duration": 9, "covers": [], "rhythm": {}, "sourceMix": {}, "colors": {"mode": "light", "background": "#3370bd", "background_deep": "#1f65bc", "background_lit": "#a3bad9", "accents": [{"color": "#2167bf", "share": 0.6}, {"color": "#e1b644", "share": 0.3}]}}
        raw = {"palette": {"bg": "#1f65bc", "primary": "#1f5fd6", "second": "#e1b644", "danger": "#c65b32", "text": "#ffffff", "sub": "#a3bad9"}, "patterns": [{"when": "a", "how": "b"}] * 3}
        pal = mgr.normalize_style(raw, info)["palette"]
        self.assertTrue(all(mgr._apart(pal[k], pal["bg"]) >= 0.2 for k in ("primary", "second", "third", "highlight", "danger", "text")), pal)
        self.assertEqual((pal["second"], pal["danger"]), ("#e1b644", "#c65b32"))

    def test_second_reference_only_fills_missing_kinds(self):
        other = {**STYLE, "name": "b", "palette": {"bg": "x"}, "patterns": [{"when": "수치", "how": "다른 막대", "source": "graphic"}, {"when": "사용법", "how": "확대", "source": "screen"}]}
        out = mgr.merge_styles([{**STYLE, "name": "a"}, other])
        self.assertEqual([p["source"] for p in out["patterns"]], ["graphic", "screen"])
        self.assertEqual(out["palette"], {})

    def test_missing_shot_answers_are_asked_again(self):
        shots = [{"n": i} for i in range(1, 7)]
        sheets = [{"file": "a.jpg", "first": 1, "last": 3}, {"file": "b.jpg", "first": 4, "last": 6}]
        calls = []

        def ask(prompt, images):
            calls.append(images)
            rows = range(1, 4) if len(calls) == 1 else range(4, 7)
            return {"shots": [{"n": n, "kind": "graphic"} for n in rows]}
        mgr._label_shots(ask, Path("."), sheets, shots, lambda i, n: None)
        self.assertTrue(all("kind" in s for s in shots))
        self.assertEqual(len(calls), 2)


class Judge(unittest.TestCase):
    def test_missing_material_turns_into_fallback(self):
        scenes, errors = plan_of(
            {"start": "7:0", "source": "VIDEO", "idea": "파일이 옮겨 가는 실제 화면", "reason": "r", "need": {"kind": "video", "what": "복사 화면"}, "fallback": {"source": "GRAPHIC", "idea": "상자가 한 칸씩 옮겨진다"}},
            {"start": "8:0", "source": "PRODUCT", "idea": "SSD 가 번쩍이며 끝난다", "use": ["u1", "ghost"]},
            {"start": "9:0", "source": "PRODUCT", "idea": "뜨거워지는 제품을 보여준다", "use": ["u2"], "fallback": {"source": "PHOTO", "idea": "사진 위로 온도계가 오른다"}})
        self.assertEqual(errors, [])
        self.assertEqual(mgp.settle_sources(scenes, ITEMS), 2)
        self.assertEqual([s["source"] for s in scenes], ["GRAPHIC", "PRODUCT", "PHOTO"])
        self.assertEqual(scenes[0]["idea"], "상자가 한 칸씩 옮겨진다")
        self.assertEqual(scenes[0]["wanted"]["source"], "VIDEO")
        self.assertEqual(scenes[1]["use"], ["u1"])

    def test_bad_plan_is_reported(self):
        _, errors = plan_of({"start": "8:0", "source": "PHOTO", "idea": "한참 설명하는 아이디어"}, {"start": "7:0", "source": "GRAPHIC", "idea": "거꾸로 간 장면"}, {"start": "77:0", "source": "GRAPHIC", "idea": "x"}, {"start": "9:0", "source": "HTML"})
        self.assertEqual(len(errors), 3)


class Scenes(unittest.TestCase):
    def setUp(self):
        rows = [{"start": e["start"], "source": e["source"], "idea": "보기 장면의 아이디어", "use": {"PRODUCT": ["u1"], "PHOTO": ["u2"]}.get(e["source"], [])} for e in mgp.EXAMPLES]
        self.plan, errors = plan_of(*rows, numbers=SUBS, end=42.0)
        self.assertEqual(errors, [])
        self.good = [{**copy.deepcopy(e), "id": s["id"]} for e, s in zip(mgp.EXAMPLES, self.plan)]

    def run_batch(self, *answers):
        prompts, queue = [], list(answers)

        def ask(prompt, on_source):
            prompts.append(prompt)
            return {"scenes": queue.pop(0) if queue else []}
        return mgp.design_batch(ask, self.plan, self.plan, SUBS, 30, STYLE, ITEMS, "SSD", None, ""), prompts

    def test_examples_in_the_prompt_pass_our_own_checker(self):
        made, prompts = self.run_batch(self.good)
        self.assertEqual(len(prompts), 1, made)
        self.assertTrue(all(not s.get("issues") for s in made.values()), {k: s.get("issues") for k, s in made.items()})

    def test_only_the_wrong_scene_is_asked_again(self):
        broken = copy.deepcopy(self.good)
        broken[1]["elements"][2]["type"] = "cutout"
        made, prompts = self.run_batch(broken, [self.good[1]])
        self.assertEqual(len(prompts), 2)
        self.assertIn("모르는 요소", prompts[1])
        self.assertNotIn("[s1] 문제", prompts[1])
        self.assertFalse(made["s2"].get("issues"))

    def test_answer_that_keeps_the_users_request_wins(self):
        one = [self.plan[0]]
        ignored, kept = copy.deepcopy(self.good[0]), copy.deepcopy(self.good[0])
        ignored["elements"][0]["id"] = "stillhere"
        judge = lambda news: {sid: ["알약을 빼지 않았습니다"] for sid, raw in news.items() if raw["elements"][0]["id"] == "stillhere"}  # noqa: E731

        def run(*answers):
            prompts, queue = [], [[a] for a in answers]

            def ask(prompt, on_source):
                prompts.append(prompt)
                return {"scenes": queue.pop(0)}
            return mgp.design_batch(ask, one, self.plan, SUBS, 30, STYLE, ITEMS, "SSD", None, "", unmet=judge)["s1"], prompts
        made, prompts = run(ignored, kept)
        self.assertEqual(len(prompts), 2)
        self.assertIn("요청을 지키지 못했습니다: 알약을 빼지 않았습니다", prompts[1])
        self.assertNotIn("stillhere", [e["id"] for e in made["elements"]])
        self.assertFalse(made.get("issues"))
        made, _ = run(ignored, ignored, ignored)  # 끝까지 못 지키면 숨기지 않고 알린다
        self.assertIn("요청을 지키지 못했습니다", made["issues"][0])

    def test_request_check_failure_never_loses_the_scene(self):
        news = {"s1": {"elements": [{"id": "a", "type": "icon"}]}}

        def broken(prompt):
            raise RuntimeError("연결 끊김")

        def stopped(prompt):
            raise InterruptedError
        self.assertEqual(mgp.unmet_requests(broken, "빼 주세요", {}, news), {})
        with self.assertRaises(InterruptedError):
            mgp.unmet_requests(stopped, "빼 주세요", {}, news)
        for odd in ({}, {"scenes": [None, {"id": "s1", "unmet": "글"}]}, []):
            self.assertEqual(mgp.unmet_requests(lambda p: odd, "빼 주세요", {}, news), {})
        self.assertEqual(mgp.unmet_requests(lambda p: {"scenes": [{"id": "s1", "unmet": ["남음", " "]}]}, "빼 주세요", {}, news), {"s1": ["남음"]})

    def test_scene_that_never_gets_right_is_marked(self):
        broken = copy.deepcopy(self.good)
        broken[1]["elements"][4]["color"] = "url(x)"
        made, prompts = self.run_batch(broken, [broken[1]], [broken[1]])
        self.assertEqual(len(prompts), 1 + mgp.RETRIES)
        self.assertTrue(made["s2"]["issues"])
        self.assertNotIn("name", [e["id"] for e in made["s2"]["elements"]])
        made, _ = self.run_batch([self.good[0]])
        self.assertEqual(made["s2"]["type"], "NONE")
        self.assertIn("만들지 못해", made["s2"]["issues"][0])

    def test_empty_looking_scene_is_sent_back(self):
        poor = copy.deepcopy(self.good)
        poor[1]["elements"] = [{"id": "bg", "type": "stage"}, {"id": "ssd", "type": "product", "asset": "u1", "w": 400, "enter": {"at": "9:0"}}]
        _, prompts = self.run_batch(poor, [self.good[1]])
        self.assertIn("비어 보입니다", prompts[1])
        self.assertIn("새로 일어나는 일이 없습니다", prompts[1])

    def test_second_judgement_changes_only_the_source(self):
        n = mgp.apply_review(self.plan, {"changes": [{"n": 1, "source": "PHOTO", "use": ["u2", "zz"], "idea": "PC 실물 사진 위에서 비교한다"}, {"n": 9, "source": "PHOTO"}, {"n": 2, "source": "x", "idea": "모르는 소스 이름을 적음"}]}, ITEMS)
        self.assertEqual((n, self.plan[0]["source"], self.plan[0]["use"], self.plan[1]["source"]), (1, "PHOTO", ["u2"], "PRODUCT"))

    def test_broken_json_is_asked_once_more(self):
        calls = []
        def cli(job, client, prompt, work, effort, images=None, web=False):
            calls.append(prompt)
            if len(calls) == 1:
                raise mgp.mgd.BadAnswer("깨짐")
            return {"ok": 1}
        with mock.patch.object(mgp.mgd, "_cli", cli):
            self.assertEqual(mgp._ask("j", "claude", "질문", None, "medium"), {"ok": 1})
        self.assertIn("올바른 JSON", calls[1])

    def test_paired_material_must_be_used(self):
        rows = [{"start": "7:0", "source": "GRAPHIC", "idea": "막대가 차오르며 차이가 벌어진다", "use": []}]
        _, errors = mgp.read_plan({"pairs": [{"id": "u2", "sub": 7}, {"id": "u1", "sub": None}], "scenes": rows}, SUBS, [7, 8], ITEMS, 20.0, 27.5)
        self.assertEqual([e for e in errors if "짝지었는데" in e and "u2" in e], errors)
        self.assertEqual(len(errors), 1)

    def test_small_first_photo_and_made_up_year_are_sent_back(self):
        poor = copy.deepcopy(self.good)
        poor[2]["elements"][0].update(fit="card", w=500, h=400)
        poor[2]["elements"][2]["value"] = 1931
        mgp.mark_first_photos(self.plan)
        _, prompts = self.run_batch(poor, [self.good[2]])
        self.assertIn("작은 카드로", prompts[1])
        self.assertIn("1931", prompts[1])

    def test_choosing_a_source_offers_the_matching_materials(self):
        self.assertEqual((mgp.fitting(ITEMS, "PRODUCT"), mgp.fitting(ITEMS, "PHOTO"), mgp.fitting(ITEMS, "VIDEO"), mgp.fitting(ITEMS, "GRAPHIC")), (["u1"], ["u2"], [], []))

    def test_audio_only_fills_every_second(self):
        row = {"start": "7:0", "source": "NONE", "idea": "원본을 그대로 둔다", "reason": "", "use": []}
        _, errors = mgp.read_plan({"scenes": [row]}, SUBS, [7, 8, 9], ITEMS, 0.0, 31.5, True)
        self.assertTrue(any("음원만" in e for e in errors))
        self.assertNotIn("- NONE", mgp.rules_for(True))
        self.assertIn("- NONE", mgp.rules_for(False))
        self.assertEqual(mgp.apply_review([{"source": "GRAPHIC", "idea": "x", "reason": "", "use": []}], {"changes": [{"n": 1, "source": "SOURCE", "idea": "원본 화면을 보여 준다"}]}, ITEMS, True), 0)
        s = {"id": "s1", "sec": 20.0, "end": 24.0, "start": "7:0", "source": "GRAPHIC", "use": [], "reason": "", "idea": "", "need": None, "fallback": None}
        self.assertEqual(mgp.stand_in(s, SUBS, 30, ITEMS, [])["type"], "FULL")

    def test_plan_without_video_is_looked_at_again(self):
        still = [{"source": "PHOTO"}]
        self.assertIn("17%", mgp.lacks_video(still, {"sourceMix": {"video": 0.174}}))
        self.assertEqual(mgp.lacks_video(still, {"sourceMix": {"video": 0.02}}), "")
        self.assertEqual(mgp.lacks_video([*still, {"source": "VIDEO"}], {"sourceMix": {"video": 0.174}}), "")
        plan = [{"id": "s1", "source": "PHOTO", "idea": "컴퓨터"}, {"id": "s2", "source": "PHOTO"}]
        mgp.keep_video(plan, {"s1": {"id": "s1", "source": "VIDEO", "idea": "발사"}}, {"sourceMix": {"video": 0.02}})
        self.assertEqual(plan[0]["source"], "PHOTO")
        mgp.keep_video(plan, {"s1": {"id": "s1", "source": "VIDEO", "idea": "발사"}}, {"sourceMix": {"video": 0.174}})
        self.assertEqual((plan[0]["source"], plan[0]["idea"]), ("VIDEO", "발사"))

    def test_found_material_goes_to_the_scene_that_wanted_it(self):
        items = {**ITEMS, "w1": {"kind": "video", "alpha": False, "what": "발사"}}
        scenes = [{"id": "s1", "source": "VIDEO", "use": [], "need": None}, {"id": "s2", "source": "PHOTO", "use": [], "need": None}]
        needs = [{"kind": "video", "what": "발사", "query": "q", "scenes": ["s1"], "ids": ["w1"], "why": ""}, {"kind": "photo", "what": "없는 것", "query": "q", "scenes": ["s2"], "ids": [], "why": "다른 기기"}]
        got = mgp.give_found(scenes, needs, items)
        self.assertEqual([(s["id"], s["source"], s["use"]) for s in got], [("s1", "VIDEO", ["w1"])])
        self.assertEqual(scenes[1]["need"]["why"], "다른 기기")

    def test_product_photo_becomes_cutout_or_stays_a_photo(self):
        with tempfile.TemporaryDirectory() as tmp:
            assets = Path(tmp) / "p" / "assets"
            (assets / "user").mkdir(parents=True)
            Image.new("RGB", (1600, 900)).save(assets / "user/pc.jpg")
            for clean, want in ((True, "PRODUCT"), (False, "PHOTO")):
                def cut(photo, dest):
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    Image.new("RGBA", (800, 500)).save(dest)
                    return 800, 500
                scene = {"id": "s1", "source": "PRODUCT", "use": ["u2"], "reason": ""}
                items = copy.deepcopy(ITEMS)
                with mock.patch.object(mg, "project_dir", return_value=assets.parent), mock.patch.object(mgp.mgcut, "is_ready", return_value=True), mock.patch.object(mgp.mgcut, "cut", side_effect=cut), \
                     mock.patch.object(mgp, "_ask", return_value={"items": [{"id": "u2-1", "ok": clean}]}), mock.patch.dict(mgp.mgd._jobs, {"j": {}}), mock.patch.object(mgp.mgd, "_step"):
                    mgp.cut_products("j", "p", "codex", [scene], items, last=True)
                self.assertEqual(scene["source"], want)
                self.assertEqual(items[scene["use"][0]]["alpha"], clean)
                self.assertEqual((assets / "web/pc_cut.png").is_file(), clean)

    def test_partial_span_keeps_rest_of_video(self):
        made, _ = self.run_batch(self.good)
        segs = mgp._segments(self.plan, made, 30, 3000, SUBS)
        self.assertEqual([s["id"] for s in segs], ["head", "s1", "s2", "s3", "s4", "tail"])
        at = 0
        for s in segs:
            self.assertEqual(s["from"], at)
            at += s["durationInFrames"]
        self.assertEqual(at, 3000)


class Files(unittest.TestCase):
    def test_cutout_is_recognised_by_pixels_not_name(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(mg, "project_dir", lambda pid: Path(tmp)):
            user = Path(tmp) / "assets" / "user"
            user.mkdir(parents=True)
            im = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
            im.paste((200, 30, 30, 255), (40, 20, 160, 80))
            im.save(user / "photo.png")
            Image.new("RGB", (200, 100), (9, 9, 9)).save(user / "cutout.png")
            got = {m["name"]: m["alpha"] for m in mgp.materials("x").values()}
            self.assertEqual(got, {"photo.png": True, "cutout.png": False})

    def test_reference_limits(self):
        with self.assertRaises(ValueError):
            mgr.probe(Path("a.txt"))
        with self.assertRaises(ValueError):
            mgr.folder_of("../../x")


class HeroIsShown(unittest.TestCase):
    """2026-12-27: 참고 영상은 45% 가 제품 실물인데 램 이야기에 램이 한 번도 안 나왔다."""
    def test_plan_without_the_main_thing_is_sent_back(self):
        drawn = [{"source": "GRAPHIC", "sec": 0, "end": 8}, {"source": "PHOTO", "sec": 8, "end": 10}]
        self.assertIn("45%", mgp.lacks_hero(drawn, {"sourceMix": {"product": 0.45}}))
        self.assertEqual(mgp.lacks_hero(drawn, {"sourceMix": {"product": 0.05}}), "")
        self.assertEqual(mgp.lacks_hero([*drawn, {"source": "PRODUCT", "sec": 10, "end": 14}], {"sourceMix": {"product": 0.445}}), "")

    def test_photo_of_the_main_thing_is_kept_when_its_background_stays(self):
        items = {"w1": {"kind": "photo", "alpha": False}}
        s = {"source": "PRODUCT", "use": ["w1"], "need": None, "idea": "램이 한계에 닿는다", "reason": "주인공", "fallback": {"source": "GRAPHIC", "idea": "네모 상자"}}
        self.assertEqual(mgp.settle_sources([s], items), 0)
        self.assertEqual((s["source"], s["use"], s["idea"]), ("PHOTO", ["w1"], "램이 한계에 닿는다"))

    def test_same_material_with_another_query_is_searched_once(self):
        scene = lambda i, what, query: {"id": i, "source": "PRODUCT", "idea": "x", "sec": 0, "end": 3, "need": {"kind": "cutout", "what": what, "query": query}}  # noqa: E731
        needs = mgp.mgf.collect_needs([scene("s1", "램 모듈 한 개", "DDR memory module"), scene("s2", "램 모듈 한 개", "DDR desktop memory module"), scene("s3", "그래픽카드", "graphics card")], lambda s: "말")
        self.assertEqual([n["scenes"] for n in needs], [["s1", "s2"], ["s3"]])


class MadeUpSizes(unittest.TestCase):
    def test_sizes_nobody_said_are_refused(self):
        """2026-12-27: 대사에 없는 32GB 와 「0.00GB」 막대가 화면에 나왔다."""
        said = "512MB는 그보다 약 13만 배 큰 용량 / 램이 약 4KB / 다음 1GB는"
        bad = {"elements": [{"id": "n", "type": "number", "value": 0, "suffix": "GB", "moves": [{"to": {"value": 32}}]},
                            {"id": "b", "type": "bars", "items": [{"label": "당시", "value": 0.004, "unit": "GB"}, {"label": "요즘", "value": 32, "unit": "GB"}]}]}
        found = " ".join(mgp.made_up_sizes(bad, said))
        self.assertIn("n: 32GB", found)
        self.assertIn("화면에 0GB", found)
        good = {"elements": [{"id": "b", "type": "bars", "items": [{"label": "512MB", "value": 0.5, "unit": "GB"}, {"label": "1GB", "value": 1, "unit": "GB"}]},
                             {"id": "t", "type": "text", "text": "4KB → 512MB"}, {"id": "n", "type": "number", "value": 1, "suffix": "배", "moves": [{"to": {"value": 131072}}]}]}
        self.assertEqual(mgp.made_up_sizes(good, said), [])
        self.assertEqual(mgp.made_up_sizes({"elements": [{"id": "t", "type": "text", "text": "24GB"}, {"id": "u", "type": "label", "text": "한 칸 = 1KB"}]}, "램이 24기가입니다"), [])


if __name__ == "__main__":
    unittest.main()


class EditMaterials(unittest.TestCase):
    ITEMS = {"u1": {"alpha": True, "kind": "photo"}, "u2": {"alpha": False, "kind": "photo"}}

    def test_text_request_sees_every_material(self):
        s = {"use": ["u1"], "request": "사진으로 바꿔 줘"}
        mgp.offer_all(s, self.ITEMS)
        self.assertEqual(s["use"], ["u1", "u2"])
        self.assertIn("지금 쓰는 자료: u1", s["request"])

    def test_source_follows_what_is_on_screen(self):
        for asset, want in (("u1", "PRODUCT"), ("u2", "PHOTO"), (None, "GRAPHIC")):
            el = {"type": "image", "asset": asset} if asset else {"type": "icon", "icon": "cpu"}
            s = {"source": "GRAPHIC", "reason": "", "use": ["u1", "u2"], "spec": {"elements": [el]}}
            mgp.settle_used(s, self.ITEMS)
            self.assertEqual((s["source"], s["use"]), (want, [asset] if asset else []))
