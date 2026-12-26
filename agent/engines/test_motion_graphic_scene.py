"""설계서 v3 형식 검사 시험."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from engines import motion_graphic_scene as ms

ROOT = Path(__file__).resolve().parents[2]
SUBS = {33: {"a": 10.0, "b": 14.0, "t": "512MB는 그보다 약 13만 배 큰"}, 34: {"a": 14.0, "b": 17.0, "t": "지금은 은퇴한 취급"}}
ASSETS = {"ram": {"file": "ram.png", "w": 1000, "h": 250, "alpha": True, "kind": "photo"},
          "desk": {"file": "desk.jpg", "w": 1600, "h": 900, "alpha": False, "kind": "photo"}}


def scene(*elements, **extra):
    return {"id": "s1", "source": "GRAPHIC", "idea": "x", "elements": list(elements), **extra}


def number(**extra):
    return {"id": "n", "type": "number", "value": 1, "x": 960, "y": 540, "size": 340,
            "moves": [{"at": "33:1", "dur": 2, "to": {"value": 131072}}, {"at": "34:0", "dur": 0.5, "to": {"color": "danger"}}],
            "fx": [{"at": "34:2", "kind": "pulse"}], **extra}


def build(raw, start=300, end=510):
    return ms.compile_scene(raw, start=start, end=end, subs=SUBS, fps=30, assets=ASSETS)


class SceneFormat(unittest.TestCase):
    def test_word_time_grows_and_stays_inside(self):
        times = [ms.word_time(SUBS[33], i) for i in range(8)]
        self.assertEqual(times, sorted(times))
        self.assertEqual((times[0], times[-1]), (10.0, 14.0))
        self.assertAlmostEqual(ms.parse_at("33:0+0.5", SUBS), 10.5)
        self.assertAlmostEqual(ms.parse_at({"sub": 33, "word": 0, "plus": -0.2}, SUBS), 9.8)
        for bad in ("99:0", "abc", "33:0+50", None):
            with self.assertRaises(ValueError):
                ms.parse_at(bad, SUBS)

    def test_good_scene(self):
        out, errors = build(scene(number()))
        self.assertEqual(errors, [])
        self.assertEqual(out["type"], "FULL")
        self.assertEqual(out["elements"][0]["type"], "stage")  # 배경을 안 적어도 빈 화면이 되지 않는다
        self.assertEqual(ms.check_scene(out, SUBS, 30), [])

    def test_unknown_and_out_of_range_are_refused(self):
        for bad in ({"type": "html", "id": "a"}, number(script="alert(1)"), number(x=99999), number(color="javascript:"),
                    {"id": "r", "type": "repeat", "look": "grid", "count": 5_000_000}, {"id": "i", "type": "icon", "icon": "nope"},
                    number(id="bad id!"), {"id": "p", "type": "image", "asset": "../../secret"}, number(moves=[{"at": "33:0", "to": {"look": "x"}}]),
                    {"id": "p", "type": "product", "asset": "desk"}):
            out, errors = build(scene(bad))
            self.assertIsNone(out, bad)
            self.assertTrue(errors, bad)

    def test_sentences_and_missing_reference(self):
        out, errors = build(scene({"id": "t", "type": "title", "text": "512MB는 그보다 약 13만 배 큰 용량인데 지금은 은퇴한 취급"}))
        self.assertIn("문장 금지", errors[0])
        _, errors = build(scene(number(attach="ghost")))
        self.assertIn("ghost", errors[0])
        _, errors = build(scene({"id": "a", "type": "group", "parent": "b"}, {"id": "b", "type": "group", "parent": "a"}, number(parent="a")))
        self.assertTrue(errors)

    def test_draw_starts_from_zero_and_fall_lands(self):
        out, _ = build(scene(number(), {"id": "l", "type": "shape", "look": "line", "x": 100, "y": 100, "moves": [{"at": "33:1", "to": {"draw": 1}}]},
                             {"id": "c", "type": "card", "text": "탭", "enter": {"at": "33:2", "kind": "fall"}}))
        line, card = out["elements"][2], out["elements"][3]
        self.assertEqual(line["draw"], 0)
        self.assertEqual(card["enter"]["f"] + card["enter"]["dur"], round(ms.word_time(SUBS[33], 2) * 30))


class SceneQuality(unittest.TestCase):
    def issues(self, *elements, **extra):
        out, errors = build(scene(*elements, **extra))
        self.assertEqual(errors, [])
        return " / ".join(ms.check_scene(out, SUBS, 30))

    def test_silent_sentence(self):
        self.assertIn("자막 34", self.issues(number(moves=[{"at": "33:0", "to": {"value": 5}}], fx=[])))

    def test_text_only(self):
        text = {"id": "t", "type": "title", "text": "13만 배", "enter": {"at": "33:0", "kind": "rise"}, "fx": [{"at": "34:0", "kind": "pulse"}]}
        self.assertIn("글자만", self.issues(text))

    def test_subtitle_area_crop_overlap(self):
        self.assertIn("자막 자리", self.issues(number(y=900)))
        self.assertIn("잘립니다", self.issues(number(x=1900)))
        self.assertIn("겹칩니다", self.issues(number(), {"id": "l", "type": "label", "text": "이름표", "x": 960, "y": 540}))
        self.assertEqual("", self.issues(number(), {"id": "l", "type": "label", "text": "이름표", "x": 960, "y": 780}))

    def test_small_and_still_scenes_are_reported(self):
        self.assertIn("위쪽에만", self.issues(number(y=300)))
        self.assertIn("너무 작아", self.issues(number(size=90)))
        self.assertIn("새로 일어나는 일이 없습니다", self.issues(number(moves=[], fx=[])))

    def test_long_title_screen_filling_shape_and_overflowing_panel(self):
        title = {"id": "t", "type": "title", "text": "요즘 기준으로 보면 버거운 용량인데"}
        self.assertIn("짧은 구절", self.issues(number(), title))
        block = {"id": "b", "type": "shape", "look": "rect", "x": 960, "y": 540, "w": 200, "h": 200, "moves": [{"at": "33:1", "dur": 1, "to": {"scale": 11}}]}
        self.assertIn("다 덮습니다", self.issues(number(), block))
        self.assertIn("삐져나옵니다", self.issues({"id": "p", "type": "panel", "x": 960, "y": 540, "w": 1000, "h": 420}, number()))

    def test_overlap_only_counts_when_both_visible(self):
        first = {"id": "a", "type": "label", "text": "이전", "x": 960, "y": 780, "exit": {"at": "34:0"}}
        second = {"id": "b", "type": "label", "text": "다음", "x": 960, "y": 780, "enter": {"at": "34:0+0.4"}}
        self.assertEqual("", self.issues(number(), first, second))


class PhotoFraming(unittest.TestCase):
    def test_subject_is_never_cropped(self):
        for ar, box in ((1.0, [32, 6, 66, 60]), (0.8, [30, 5, 70, 40]), (2.4, [70, 10, 95, 90]), (1.33, [5, 30, 98, 70])):
            for moves in ([], [{"f": 0, "dur": 30, "to": {"zoom": 1.4}, "ease": "linear"}], [{"f": 0, "dur": 30, "to": {"zoom": 1.1, "focusY": 95}, "ease": "linear"}]):
                el = {"type": "image", "fit": "full", "ar": ar, "zoom": 1.3, "focusY": 90, "moves": json.loads(json.dumps(moves))}
                ms.frame_photo(el, box)
                x0, y0, x1, y1 = ms.photo_subject(el, box, 59)
                self.assertGreaterEqual(min(x0, y0), -1, (ar, moves))
                self.assertLessEqual(x1, 1921)
                self.assertLessEqual(y1, 1081)

    def test_tall_subject_is_swept_from_bottom_to_top(self):
        el = {"type": "image", "fit": "full", "ar": 0.8, "zoom": 1.1, "moves": []}
        ms.frame_photo(el, [40, 8, 65, 96], (0, 80))
        self.assertEqual(el["fit"], "full")
        self.assertLessEqual(ms.photo_subject(el, [40, 8, 65, 96], 0)[3], 1081)
        self.assertGreaterEqual(ms.photo_subject(el, [40, 8, 65, 96], 79)[1], -1)
        short = {"type": "image", "fit": "full", "ar": 0.65, "zoom": 1.1, "moves": []}
        ms.frame_photo(short, [10, 4, 90, 96], (0, 57))
        self.assertEqual(short["fit"], "whole")

    def test_title_on_photo_camera_zoom_and_counting_year_are_fixed(self):
        raw = scene({"id": "p", "type": "image", "asset": "desk", "fit": "full"}, {"id": "t", "type": "title", "text": "아폴로 조작판"},
                    {"id": "y", "type": "number", "value": 1, "suffix": "년", "plain": True, "x": 1500, "y": 300, "moves": [{"at": "33:1", "dur": 1, "to": {"value": 1969}}]},
                    camera={"moves": [{"at": "33:1", "dur": 1, "to": {"zoom": 1.4}}], "fx": [{"at": "33:2", "kind": "shake"}]})
        out, errors = build(raw)
        self.assertEqual(errors, [])
        ms.tidy_scene(out)
        t, y = (next(e for e in out["elements"] if e["id"] == i) for i in "ty")
        self.assertEqual((t["type"], t["x"], y["value"], y["moves"], out["camera"]["moves"], len(out["camera"]["fx"])), ("label", 60, 1969, [], [], 1))

    def test_card_text_fits_and_stamp_is_not_struck_out(self):
        raw = scene({"id": "c", "type": "card", "text": "스마트 스피커", "icon": "speaker", "x": 380, "y": 300, "w": 440, "h": 150, "size": 96},
                    {"id": "s", "type": "stamp", "text": "은퇴", "x": 960, "y": 460, "size": 160},
                    {"id": "l", "type": "shape", "look": "line", "x": 700, "y": 330, "x2": 1220, "y2": 590},
                    {"id": "k", "type": "shape", "look": "line", "x": 300, "y": 800, "x2": 600, "y2": 800})
        out, errors = build(raw)
        self.assertEqual(errors, [])
        ms.tidy_scene(out)
        card = next(e for e in out["elements"] if e["id"] == "c")
        self.assertLess(ms.text_width(card["text"], card["size"]) + 64 + 110, 441)
        ids = [e["id"] for e in out["elements"]]
        self.assertIn("k", ids)
        self.assertNotIn("l", ids)

    def test_big_text_on_a_whole_photo_is_reported(self):
        raw = scene({"id": "p", "type": "image", "asset": "desk", "fit": "whole"}, {"id": "t", "type": "text", "text": "유도 컴퓨터", "x": 960, "y": 170, "size": 96},
                    {"id": "n", "type": "label", "text": "NOUN", "x": 960, "y": 300})
        out, _ = build(raw)
        pic = next(e for e in out["elements"] if e["id"] == "p")
        pic["ar"] = 1.07
        found = ms.covers_subject(out, pic, [5, 4, 96, 96], 30)
        self.assertEqual([x.split("(")[0] for x in found], ["t"])

    def test_wide_panel_on_the_subject_is_reported(self):
        out, _ = build(scene({"id": "p", "type": "image", "asset": "desk", "fit": "full"}, {"id": "b", "type": "panel", "x": 960, "y": 760, "w": 1100, "h": 140}))
        pic = next(e for e in out["elements"] if e["id"] == "p")
        self.assertEqual([x.split("(")[0] for x in ms.covers_subject(out, pic, [5, 4, 96, 96], 30)], ["b"])
        self.assertEqual(ms.covers_subject(out, pic, [5, 4, 40, 40], 30), [])

    def test_text_touching_the_panel_edge_shrinks(self):
        out, _ = build(scene({"id": "b", "type": "panel", "x": 960, "y": 505, "w": 1100, "h": 420}, {"id": "n", "type": "number", "value": 512, "suffix": "MB", "x": 1210, "y": 465, "size": 190}))
        ms.tidy_scene(out)
        n = next(e for e in out["elements"] if e["id"] == "n")
        self.assertLess(n["size"], 190)
        self.assertLessEqual(ms.element_box(n, 1e9)[2], 1510 - 29)

    def test_big_frame_and_excuse_are_reported(self):
        out, _ = build(scene({"id": "b", "type": "panel", "x": 960, "y": 505, "w": 1200, "h": 480}, {"id": "t", "type": "label", "text": "용량 개념도", "x": 960, "y": 600}))
        found = " ".join(ms.check_scene(out, SUBS, 30))
        self.assertIn("네모 틀", found)
        self.assertIn("변명", found)

    def test_foreign_letters_are_reported_unless_spoken(self):
        s = {"elements": [{"id": "t", "text": "容量の限界"}, {"id": "k", "text": "용량의 한계"}]}
        self.assertEqual([x.split(":")[0] for x in ms.foreign_words(s, "")], ["t"])
        self.assertEqual(ms.foreign_words({"elements": [{"id": "t", "text": "三國志"}]}, "게임 三國志"), [])

    def test_slash_over_cross_mark_is_dropped(self):
        raw = scene({"id": "l", "type": "shape", "look": "line", "x": 340, "y": 740, "x2": 960, "y2": 260}, {"id": "c", "type": "shape", "look": "cross", "x": 650, "y": 500, "w": 220, "h": 220})
        sc = {"elements": [dict(e) for e in raw["elements"]]}
        ms.tidy_scene(sc)
        self.assertEqual([e["id"] for e in sc["elements"] if e.get("look") == "line"], [])
        self.assertTrue(any(e.get("look") == "cross" for e in sc["elements"]))

    def test_background_colored_number_is_made_visible(self):
        sc = {"elements": [{"id": "n", "type": "number", "value": 68, "x": 480, "y": 380, "color": "bg"}, {"id": "p", "type": "shape", "look": "circle", "x": 1440, "y": 380, "w": 300, "color": "highlight"}, {"id": "m", "type": "number", "value": 52, "x": 1440, "y": 380, "color": "bg"}]}
        ms.tidy_scene(sc)
        self.assertEqual([e.get("color") for e in sc["elements"]], ["text", "highlight", "bg"])

    def test_too_tall_subject_is_shown_whole(self):
        el = {"type": "image", "fit": "full", "ar": 1.07, "zoom": 1.3, "moves": [{"f": 0, "dur": 30, "to": {"focusY": 80}}]}
        ms.frame_photo(el, [3, 2, 97, 98])
        self.assertEqual((el["fit"], el["moves"]), ("whole", []))
        old = {"type": "video", "fit": "whole", "ar": 1.32, "zoom": 1.0, "moves": []}
        ms.frame_photo(old, [35, 1, 60, 99])
        self.assertEqual((old["fit"], old["zoom"]), ("full", 1.0))


class SharedCore(unittest.TestCase):
    def test_preview_and_render_use_same_file(self):
        for name in ("mg3-core.js", "mg3-icons.js"):
            self.assertEqual((ms.CORE_DIR / "src" / name).read_bytes(), (ROOT / "web-ui/tools/motion-graphic" / name).read_bytes(), name)

    def test_guide_lists_every_element(self):
        text = ms.guide()
        for name in ms.ELEMENTS:
            self.assertIn(f"- {name}:", text)

    @unittest.skipUnless(shutil.which("node"), "node 없음")
    def test_js_draws_every_element_type(self):
        samples = {"asset": "ram", "text": "글자", "value": 5, "max": 10, "look": None, "icon": "cpu", "count": 50, "items": [{"label": "A", "value": 1}], "points": [[0, 1], [1, 2]]}
        items = []
        for name, spec in ms.ELEMENTS.items():
            looks = spec["fields"].get("look", ("enum", (None,)))[1]
            for look in looks:
                el = {"id": f"{name}-{look}", "type": name, **{k: v for k in spec.get("req", ()) if (v := samples[k]) is not None}}
                items.append({**el, "look": look} if look else el)
        items = [{**e, "asset": "desk"} if e["type"] == "image" else e for e in items if e["type"] not in ("video", "group")]
        out, errors = build(scene(*items[:40]))
        self.assertEqual(errors, [])
        rest, errors = build(scene(*items[40:] or [number()]))
        self.assertEqual(errors, [])
        design = {"version": 3, "fps": {"value": 30}, "segments": [out, {**rest, "from": 510}]}
        code = ("import {composeV3} from %s; const d=%s; let bad=[]; for (const f of [330,400,505,540,700]) { const r=composeV3(d,f); const t=JSON.stringify(r);"
                " if (!r.full || /NaN|undefined|Infinity|null,null/.test(t)) bad.push([f, (t.match(/.{60}(NaN|undefined|Infinity).{20}/)||[''])[0]]); } console.log(JSON.stringify(bad));"
                % (json.dumps((ms.CORE_DIR / "src/mg3-core.js").as_uri()), json.dumps(design)))
        proc = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(proc.stdout.strip(), "[]", proc.stderr[-600:])

    def test_text_behind_a_shape_and_piled_icons_are_reported(self):
        box = {"id": "box", "type": "shape", "look": "rect", "x": 960, "y": 455, "w": 820, "h": 190}
        word = {"id": "cap", "type": "text", "text": "16GB", "x": 960, "y": 340, "size": 96}
        find = lambda *e: " ".join(ms.check_scene(build(scene(*e))[0], SUBS, 30))  # noqa: E731
        self.assertIn("도형 box 에 가립니다", find(word, box))
        self.assertIn("가장자리에 걸칩니다", find(box, word))
        self.assertNotIn("box", find(box, {**word, "y": 455}))  # 도형 안에 적은 글자는 괜찮다
        icon = lambda i, x, name: {"id": i, "type": "icon", "icon": name, "x": x, "y": 400, "size": 200}  # noqa: E731
        self.assertIn("아이콘 a 와 b", find(icon("a", 900, "video"), icon("b", 980, "server")))
        self.assertNotIn("아이콘 a 와 b", find(icon("a", 500, "video"), icon("b", 980, "server")))

    def test_overlap_report_says_where_the_product_is(self):
        out, errors = build({**scene({"id": "ram", "type": "product", "asset": "ram", "x": 960, "w": 700}, {"id": "cap", "type": "number", "value": 16, "suffix": "GB", "x": 960, "y": 640, "size": 150}), "source": "PRODUCT"})
        self.assertEqual(errors, [])
        self.assertRegex(" ".join(ms.check_scene(out, SUBS, 30)), r"겹칩니다.*ram 자리: x 610~1310, y \d+~\d+")

    def test_bar_with_a_wrong_unit_is_reported(self):
        def said(value, unit, label="512MB"):
            out, errors = build(scene({"id": "b", "type": "bars", "look": "columns", "x": 960, "y": 500, "w": 900, "h": 360, "items": [{"label": label, "value": value, "unit": unit}, {"label": "1GB", "value": 1, "unit": "GB"}]}))
            self.assertEqual(errors, [])
            return " ".join(ms.check_scene(out, SUBS, 30))
        self.assertIn("값과 단위를", said(0.5, "MB"))
        for ok in ((0.5, "GB"), (512, "MB"), (0.5, "MB", "첫 단계")):
            self.assertNotIn("값과 단위를", said(*ok))

    def test_number_under_a_title_is_not_a_false_alarm(self):
        out, errors = build(scene({"id": "t", "type": "title", "text": "16GB가 표준", "kicker": "STANDARD", "y": 112}, {"id": "num", "type": "number", "value": 16, "suffix": "GB", "x": 960, "y": 250, "size": 180}))
        self.assertEqual(errors, [])
        self.assertNotIn("num 와 t", " ".join(ms.check_scene(out, SUBS, 30)))

    @unittest.skipUnless(shutil.which("node"), "node 없음")
    def test_bar_values_keep_their_decimals(self):
        bars = {"id": "b", "type": "bars", "look": "columns", "x": 960, "y": 500, "w": 900, "h": 360, "items": [{"label": "512MB", "value": 0.5, "unit": "GB"}, {"label": "1GB", "value": 1, "unit": "GB"}]}
        out, errors = build(scene(bars))
        self.assertEqual(errors, [])
        design = {"version": 3, "fps": {"num": 30, "den": 1, "value": 30}, "style": {}, "segments": [out]}
        code = "import(%s).then(({composeV3})=>console.log(JSON.stringify(composeV3(%s,500))))" % (json.dumps((ms.CORE_DIR / "src/mg3-core.js").as_uri()), json.dumps(design))
        proc = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertIn("0.5GB", proc.stdout, proc.stderr[-600:])
        self.assertNotIn("1.0GB", proc.stdout)

    def test_js_element_names_match(self):
        js = (ms.CORE_DIR / "src/mg3-core.js").read_text(encoding="utf-8")
        names = set(re.findall(r"\b([a-z]+)\b", re.search(r"const DRAW = \{(.*?)\};", js, re.S)[1])) | {"group"}
        self.assertLessEqual(set(ms.ELEMENTS), names)


class LastMoments(unittest.TestCase):
    """2026-12-27 시험 영상에서 나온 흠: 다 줄기 전에 끝난 막대, 이름 없는 똑같은 막대들, 모니터 글줄 위의 막대, 로켓 영상 위의 로켓 아이콘."""
    def gauge(self, gid="g", at="34:0", value=2, **extra):
        return {"id": gid, "type": "gauge", "look": "bar", "value": 8, "max": 8, "x": 400, "y": 640, "w": 380, "h": 30, "moves": [{"at": at, "dur": 0.6, "to": {"value": value}}], **extra}

    def made(self, *els, end=440):
        out, errors = build(scene(*els), end=end)
        self.assertEqual(errors, [])
        ms.finish_in_time(out, 30)
        ms.clear_screens(out)
        return out

    def test_amount_finishes_before_the_scene_ends(self):
        out = self.made(self.gauge())  # 말은 420, 장면 끝은 440 → 그대로면 438 에 끝나 읽을 틈이 없다
        m = out["elements"][-1]["moves"][-1]
        self.assertLessEqual(m["f"] + m["dur"], 440 - 10)
        self.assertGreaterEqual(m["f"], 420 - 15)
        early = self.made(self.gauge(at="33:1"))["elements"][-1]["moves"][-1]
        self.assertEqual(early["dur"], 18)

    def test_late_arrival_is_reported(self):
        late = {"id": "c", "type": "card", "text": "늦은 카드", "x": 1400, "y": 480, "enter": {"at": "34:0", "kind": "grow"}}
        self.assertTrue(any("볼 틈이 없습니다" in x for x in ms.check_late(self.made(late, end=436), 30)))
        self.assertEqual(ms.check_late(self.made(late, end=470), 30), [])

    def test_nameless_and_identical_gauges(self):
        twins = self.made(self.gauge("a", "33:1"), self.gauge("b", "33:1", x=1400))
        said = ms.check_gauges(twins)
        self.assertTrue(any("무엇을 재는" in x for x in said) and any("견줄 것이 없습니다" in x for x in said))
        self.assertEqual(ms.check_gauges(self.made(self.gauge("a", "33:1", label="일반"), self.gauge("b", "33:1", x=1400, label="게이머"))), [])
        beside = {"id": "l", "type": "label", "text": "메모리", "x": 400, "y": 720}
        self.assertEqual(ms.check_gauges(self.made(self.gauge("a", "33:1"), beside)), [])

    def test_screen_is_cleared_only_for_content(self):
        monitor = {"id": "pc", "type": "device", "look": "monitor", "x": 960, "y": 480, "h": 420}
        bar = self.gauge("bar", "33:1", x=960, y=440, w=300, label="램")
        cross = {"id": "x", "type": "shape", "look": "cross", "x": 960, "y": 470, "w": 300, "h": 300}
        pick = lambda sc: next(e for e in sc["elements"] if e["id"] == "pc").get("bare")  # noqa: E731
        self.assertTrue(pick(self.made(monitor, bar)))
        self.assertIsNone(pick(self.made(monitor, cross)))
        self.assertIsNone(pick(self.made(monitor, {**bar, "y": 800})))

    def test_icon_repeating_the_photo(self):
        rocket = self.made({"id": "r", "type": "icon", "icon": "rocket", "x": 1600, "y": 400, "size": 240})
        self.assertEqual(len(ms.repeats_photo(rocket, ["새턴 V 로켓 발사 영상"])), 1)
        self.assertEqual(ms.repeats_photo(rocket, ["코어 메모리 모듈"]), [])


class RingOnPhoto(unittest.TestCase):
    def test_ring_around_the_whole_thing_is_refused(self):
        """2026-12-27: 램·스피커 사진 위에 뜻 없는 큰 동그라미가 그려졌다."""
        pic, ring = {"id": "p", "type": "image", "fit": "full"}, {"id": "r", "type": "shape", "look": "ring", "w": 900, "h": 420}
        self.assertEqual(len(ms.check_rings({"elements": [pic, ring]})), 1)
        self.assertEqual(ms.check_rings({"elements": [pic, {**ring, "w": 260, "h": 260}]}), [])
        self.assertEqual(ms.check_rings({"elements": [ring]}), [])


if __name__ == "__main__":
    unittest.main()
