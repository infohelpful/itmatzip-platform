"""모션그래픽도구 설계서 v3 — 장면 형식 하나로 검사 · 변환 · 배치 확인을 한다.

AI(또는 사람)가 쓴 장면은 요소와 움직임의 목록이다. 완성된 장면 틀은 없다.
  원본 장면(raw)  : 시점을 「자막 번호:단어 순서」로 적는다          → design.json segment["spec"]
  변환한 장면     : 시점을 프레임으로 바꾸고 기본값을 채운다          → mg3-core.js 가 그대로 그린다
AI 가 쓴 코드는 실행하지 않는다. 표(ELEMENTS)에 없는 요소·항목과 범위를 벗어난 값은 거부한다. I/O 없음 → 단위 테스트 대상.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

W, H, FLOOR, SAFE_Y = 1920, 1080, 720, 864
CORE_DIR = Path(__file__).resolve().parent / "motion_graphic_core"

SOURCES = ("GRAPHIC", "PRODUCT", "PHOTO", "VIDEO", "SOURCE", "NONE")
EXTERNAL = ("PRODUCT", "PHOTO", "VIDEO")
COLORS = ("bg", "bg2", "primary", "second", "third", "highlight", "danger", "text", "sub")
COLOR_ALIAS = {"accent": "primary", "gold": "highlight", "red": "danger", "warning": "danger", "white": "text", "background": "bg"}
EASES = ("out", "inOut", "back", "in", "linear")
TRANSITIONS = ("cut", "fade", "flash")
MAX_ELEMENTS, MAX_MOVES = 40, 24

ENTERS = {"none": 0, "fade": 8, "rise": 14, "drop": 13, "fall": 9, "left": 13, "right": 13, "grow": 14, "slam": 11, "settle": 12, "wipe": 14}
EXITS = {"none": 0, "fade": 8, "rise": 9, "drop": 9, "left": 9, "right": 9, "shrink": 9}
FX = {"shake": 14, "press": 16, "pulse": 14, "flicker": 12}

_N = lambda lo, hi: ("num", lo, hi)  # noqa: E731
_T = lambda n: ("text", n)  # noqa: E731
_E = lambda *v: ("enum", v)  # noqa: E731
_C, _ID, _B, _ICON = ("color",), ("id",), ("bool",), ("icon",)

# 모든 요소가 쓰는 항목. x, y 는 요소의 가운데 (1920x1080 좌표)
COMMON: dict[str, tuple] = {
    "x": _N(-600, 2520), "y": _N(-600, 1680), "scale": _N(0, 12), "rotate": _N(-1080, 1080), "rotateY": _N(-80, 80),
    "opacity": _N(0, 1), "blur": _N(0, 60), "bright": _N(0, 2), "gray": _N(0, 1), "color": _C,
}
_ITEMS = ("items", {"label": _T(16), "value": _N(-1e12, 1e12), "unit": _T(8), "color": _C, "decimals": _N(0, 3), "strong": _B})

# 요소 종류: 설명, 전용 항목, 꼭 있어야 하는 항목
ELEMENTS: dict[str, dict[str, Any]] = {
    "stage": {"desc": "배경. motif 는 떠다니는 무늬, floor=false 면 바닥선 없음, tint 0~1 은 color 로 번지는 경고 빛, glow 0~1 은 무대 밝기",
              "fields": {"motif": _E("none", "chips", "shapes", "rings", "dots", "grid", "lines"), "floor": _B, "tint": _N(0, 1), "glow": _N(0, 1)}},
    "light": {"desc": "조명. look=beam(위에서 비추는 빛기둥, x 와 w) | glow(x,y 둘레의 둥근 빛, w)",
              "fields": {"look": _E("beam", "glow"), "w": _N(100, 2400)}},
    "image": {"desc": "사진. fit=full(화면 전체를 채움) | whole(전체 화면, 잘리지 않게 + 흐린 배경) | card(x,y,w,h 카드) | contain(카드 안에 잘리지 않게). zoom·focusX·focusY(0~100, 보여줄 위치)를 움직여 훑는다",
              "fields": {"asset": _ID, "fit": _E("full", "whole", "card", "contain"), "w": _N(80, 1920), "h": _N(80, 1080), "zoom": _N(0.3, 8), "focusX": _N(0, 100), "focusY": _N(0, 100)}, "req": ("asset",)},
    "video": {"desc": "외부 영상(소리 없음). 항목은 image 와 같다", "fields": {"asset": _ID, "fit": _E("full", "whole", "card", "contain"), "w": _N(80, 1920), "h": _N(80, 1080), "zoom": _N(0.3, 8), "focusX": _N(0, 100), "focusY": _N(0, 100)}, "req": ("asset",)},
    "product": {"desc": f"배경 없는 제품컷을 바닥(y={FLOOR})에 세우고 반사를 그린다. y 는 쓰지 않는다. w 폭, lift 는 바닥에서 띄운 높이, rotateY 로 천천히 돌린다, glow 0~1 과 glowColor 는 테두리 빛",
                "fields": {"asset": _ID, "w": _N(120, 1700), "lift": _N(0, 500), "glow": _N(0, 2), "glowColor": _C}, "req": ("asset",)},
    "title": {"desc": "화면 위 제목(짧은 구절, 문장 금지). kicker 는 위의 작은 영문·연도 줄. 기본 자리 y=112", "fields": {"text": _T(22), "kicker": _T(34), "size": _N(36, 110)}, "req": ("text",)},
    "label": {"desc": "알약 모양 이름표", "fields": {"text": _T(22), "size": _N(24, 64), "align": _E("left", "center", "right")}, "req": ("text",)},
    "text": {"desc": "짧은 강조 글자. look=plain | metal(금속 느낌)", "fields": {"text": _T(18), "size": _N(28, 420), "look": _E("plain", "metal"), "align": _E("left", "center", "right")}, "req": ("text",)},
    "number": {"desc": "숫자. value 를 moves 로 바꾸면 올라간다. prefix·suffix(단위), decimals, plain=true 면 쉼표 없음(연도)",
               "fields": {"value": _N(-1e15, 1e15), "prefix": _T(8), "suffix": _T(10), "decimals": _N(0, 3), "plain": _B, "size": _N(28, 420), "align": _E("left", "center", "right")}, "req": ("value",)},
    "stamp": {"desc": "테두리 있는 도장 글자. enter slam 과 rotate 를 함께 쓴다", "fields": {"text": _T(10), "size": _N(40, 220)}, "req": ("text",)},
    "shape": {"desc": "도형. look=rect | circle | ring | ripple(퍼지는 원) | cross(X 표시) | check | line·arrow(x,y → x2,y2) | chevrons(흐르는 ^ 무늬, dir) | spotlight(둘레를 어둡게). rect·circle 은 thick 을 주면 테두리만, 안 주면 속을 채운다. draw 0→1 로 그려진다",
              "fields": {"look": _E("rect", "circle", "ring", "ripple", "cross", "check", "line", "arrow", "chevrons", "spotlight"), "w": _N(4, 2400), "h": _N(4, 1400), "x2": _N(-600, 2520), "y2": _N(-600, 1680), "thick": _N(1, 80), "radius": _N(0, 300), "draw": _N(0, 1), "dir": _E("up", "down")}, "req": ("look",)},
    "icon": {"desc": "선 아이콘. 이름은 아이콘 목록에서만 고른다. draw 0→1 로 그려진다", "fields": {"icon": _ICON, "size": _N(30, 700), "draw": _N(0, 1), "glow": _N(0, 2)}, "req": ("icon",)},
    "gauge": {"desc": "게이지. look=cells(칸) | bar | ring. value/max 만큼 찬다. label 은 왼쪽 이름, show=true 면 값도 쓴다",
              "fields": {"look": _E("cells", "bar", "ring"), "value": _N(0, 1e15), "max": _N(1e-6, 1e15), "cells": _N(4, 40), "label": _T(14), "show": _B, "suffix": _T(8), "decimals": _N(0, 3), "w": _N(120, 1500), "h": _N(12, 600)}, "req": ("value", "max")},
    "bars": {"desc": "막대 비교. items=[{label,value,unit,color}] 실제 값을 넣으면 길이가 실제 비율로 그려진다. look=columns | rows. progress 0→1 로 자란다",
             "fields": {"look": _E("columns", "rows"), "items": _ITEMS, "suffix": _T(8), "w": _N(300, 1800), "h": _N(120, 760), "progress": _N(0, 1)}, "req": ("items",)},
    "graph": {"desc": "선 그래프. points=[[x,y],...] 실제 값, labels=아래 눈금 글자. draw 0→1 로 그려진다",
              "fields": {"points": ("points",), "labels": ("texts", 10), "w": _N(300, 1800), "h": _N(120, 700), "draw": _N(0, 1)}, "req": ("points",)},
    "timeline": {"desc": "연도·순서 선. items=[{label,strong}]. progress 0→1 로 이어진다", "fields": {"items": _ITEMS, "w": _N(300, 1800), "progress": _N(0, 1)}, "req": ("items",)},
    "repeat": {"desc": "같은 것을 실제 개수만큼. look=field(입체 블록 들판, zoom 0=하나에 바짝 → 1=전부 보임. 화면 전체) | grid(x,y,w,h 안의 칸, value 개만 켜짐). 최대 200000개",
               "fields": {"look": _E("field", "grid"), "count": _N(1, 200000), "columns": _N(1, 1000), "zoom": _N(0, 1), "value": _N(0, 200000), "w": _N(100, 1920), "h": _N(60, 1080)}, "req": ("look", "count")},
    "wave": {"desc": "소리 파형 막대. count, w, h, progress 0→1 로 가운데부터 켜진다", "fields": {"count": _N(9, 121), "w": _N(200, 1900), "h": _N(40, 600), "progress": _N(0, 1)}},
    "particles": {"desc": "화면 전체에 떠다니는 것. look=dust | spark | snow | smoke", "fields": {"look": _E("dust", "spark", "snow", "smoke"), "count": _N(1, 200)}},
    "card": {"desc": "물건 카드. look=glass | tab(브라우저 탭) | paper | bubble(말풍선). text, sub(작은 줄), icon 또는 asset(로고)",
             "fields": {"look": _E("glass", "tab", "paper", "bubble"), "text": _T(18), "sub": _T(26), "icon": _ICON, "asset": _ID, "w": _N(120, 1500), "h": _N(60, 700), "size": _N(20, 160)}, "req": ("text",)},
    "device": {"desc": "기기 모양. look=phone | tablet | laptop | monitor | tv. h 높이, asset 이 있으면 화면에 그 사진을 넣는다",
               "fields": {"look": _E("phone", "tablet", "laptop", "monitor", "tv"), "h": _N(120, 900), "asset": _ID, "focusX": _N(0, 100), "focusY": _N(0, 100)}, "req": ("look",)},
    "panel": {"desc": "다른 요소를 올려놓는 빛나는 판", "fields": {"w": _N(80, 1800), "h": _N(60, 900)}},
    "group": {"desc": "다른 요소를 묶는다. 묶인 요소는 parent 에 이 id 를 적는다. 묶음의 움직임(x,y,scale,rotate)은 960,540 과 1 을 기준으로 한 이동량이고 pivotX,pivotY 가 크기·회전의 중심",
              "fields": {"pivotX": _N(-600, 2520), "pivotY": _N(-600, 1680)}},
}
STRUCTURE = {"id", "type", "enter", "exit", "moves", "fx", "parent", "attach", "dx", "dy", "idle"}
IDLES = ("float", "pulse", "sway")
TEXTY = ("title", "label", "text", "number", "stamp")
_DECOR = ("stage", "light", "particles")
_NOT_MOVABLE = {"asset", "icon", "look", "items", "points", "labels", "kicker", "align", "motif", "floor", "fit", "count", "columns", "cells", "max", "decimals", "plain", "show", "dir", "prefix", "suffix", "sub", "label"}
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_AT_RE = re.compile(r"^\s*(\d+)(?::(\d+))?\s*([+-]\s*\d+(?:\.\d+)?)?\s*s?\s*$")


@lru_cache(maxsize=1)
def icon_names() -> tuple[str, ...]:
    text = (CORE_DIR / "src" / "mg3-icons.js").read_text(encoding="utf-8")
    return tuple(re.findall(r'"([a-z0-9-]+)":\[\[', text))


# ── 시점: 자막·단어 → 초 ───────────────────────────────────────────────

def word_time(sub: dict[str, Any], word: int) -> float:
    """자막 안 word 번째 단어가 시작하는 때(초). 음성 인식으로 얻은 시각(w)이 있으면 그것을, 없으면 글자 수 비율로 나눈다."""
    words = str(sub["t"]).split() or [""]
    a, b = float(sub["a"]), float(sub["b"])
    if word <= 0:
        return a
    if word >= len(words):
        return b
    heard = sub.get("w")
    if heard and len(heard) == len(words):
        return float(heard[word])
    weights = [len(re.sub(r"[^0-9A-Za-z가-힣]", "", w)) + 0.6 for w in words]
    return a + (b - a) * sum(weights[:word]) / sum(weights)


def parse_at(at: Any, subs: dict[int, dict[str, Any]]) -> float:
    """「33:2」 「33:2+0.4」 또는 {sub, word, plus} → 초. 틀리면 ValueError."""
    if isinstance(at, dict):
        sub, word, plus = at.get("sub"), at.get("word") or 0, at.get("plus") or 0
    else:
        m = _AT_RE.match(str(at))
        if not m:
            raise ValueError(f"시점 {at!r} 을 읽지 못했습니다. 「자막번호:단어순서」(예: 33:2) 로 적으세요")
        sub, word, plus = m[1], m[2] or 0, (m[3] or "0").replace(" ", "")
    try:
        sub, word, plus = int(sub), int(word), float(plus)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"시점 {at!r} 을 읽지 못했습니다") from exc
    if sub not in subs:
        raise ValueError(f"시점의 자막 {sub}번이 없습니다")
    if abs(plus) > 10:
        raise ValueError(f"시점 {at!r} 의 더하는 초가 너무 큽니다")
    return word_time(subs[sub], word) + plus


# ── 값 검사 ────────────────────────────────────────────────────────────

def _clean(value: Any, rule: tuple, where: str, assets: dict[str, Any] | None) -> Any:
    """규칙에 맞는 값을 돌려준다. 어긋나면 ValueError(사람이 읽을 이유)."""
    kind = rule[0]
    if kind == "num":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{where} 는 숫자여야 합니다")
        if not rule[1] <= value <= rule[2]:
            raise ValueError(f"{where}={value:g} 은(는) 범위({rule[1]:g}~{rule[2]:g})를 벗어났습니다")
        return value
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{where} 는 true/false 여야 합니다")
        return value
    if kind == "enum":
        if value not in rule[1]:
            raise ValueError(f"{where}={value!r} 는 쓸 수 없습니다. 가능: {', '.join(rule[1])}")
        return value
    if kind == "color":
        name = COLOR_ALIAS.get(str(value), str(value))
        if name not in COLORS and not _HEX_RE.match(name):
            raise ValueError(f"{where}={value!r} 는 모르는 색입니다. 가능: {', '.join(COLORS)}")
        return name
    if kind == "icon":
        if value not in icon_names():
            raise ValueError(f"{where}={value!r} 아이콘이 없습니다. 아이콘 목록에서 고르세요")
        return value
    if kind == "id":
        if assets is not None and value not in assets:
            raise ValueError(f"{where}={value!r} 자료가 없습니다. 받은 자료 목록의 id 만 쓰세요")
        if not isinstance(value, str) or not value:
            raise ValueError(f"{where} 는 자료 id 여야 합니다")
        return value
    if kind == "text":
        text = re.sub(r"\s+", " ", str(value if value is not None else ""))
        if not where.endswith((".prefix", ".suffix")):  # 「약 」 처럼 숫자와 띄우는 칸은 남긴다
            text = text.strip()
        if len(text) > rule[1]:
            raise ValueError(f"{where} 글자가 {len(text)}자입니다. {rule[1]}자 안으로 줄이세요(문장 금지): {text[:40]}")
        return text
    if kind == "texts":
        if not isinstance(value, list) or len(value) > 12:
            raise ValueError(f"{where} 는 12개 이하 목록이어야 합니다")
        return [_clean(v, ("text", rule[1]), where, assets) for v in value]
    if kind == "items":
        if not isinstance(value, list) or not 1 <= len(value) <= 10:
            raise ValueError(f"{where} 는 1~10개 목록이어야 합니다")
        out = []
        for i, item in enumerate(value):
            if not isinstance(item, dict):
                raise ValueError(f"{where}[{i}] 는 객체여야 합니다")
            bad = set(item) - set(rule[1])
            if bad:
                raise ValueError(f"{where}[{i}] 에 모르는 항목: {', '.join(sorted(bad))}")
            out.append({k: _clean(v, rule[1][k], f"{where}[{i}].{k}", assets) for k, v in item.items() if v is not None})
        return out
    if kind == "points":
        if (not isinstance(value, list) or not 2 <= len(value) <= 60
                or any(not isinstance(p, list) or len(p) != 2 or any(isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) for n in p) for p in value)):
            raise ValueError(f"{where} 는 [[x,y], ...] 2~60개여야 합니다")
        return value
    raise ValueError(f"{where}: 알 수 없는 규칙")


_DEFAULTS: dict[str, dict[str, Any]] = {
    "stage": {"motif": "none", "floor": True}, "light": {"look": "beam", "opacity": 0.85}, "image": {"fit": "card"}, "video": {"fit": "card"},
    "product": {"w": 820}, "title": {"y": 112}, "text": {"look": "plain"}, "gauge": {"look": "cells"}, "bars": {"look": "columns", "y": 500},
    "graph": {"y": 480}, "card": {"look": "glass"}, "particles": {"look": "dust"},
}
_FIRST_VALUE = {"draw": 0, "progress": 0}


def _compile_element(raw: Any, ctx: dict[str, Any], errors: list[str]) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        errors.append("요소는 객체여야 합니다")
        return None
    typ, eid = raw.get("type"), str(raw.get("id") or "")
    name = f"요소 {eid or '?'}({typ})"
    if typ not in ELEMENTS:
        errors.append(f"{name}: 모르는 요소입니다. 가능: {', '.join(ELEMENTS)}")
        return None
    if not _ID_RE.match(eid) or eid in ctx["ids"]:
        errors.append(f"{name}: id 가 없거나 겹칩니다")
        return None
    spec = ELEMENTS[typ]
    rules = {**COMMON, **spec["fields"]}
    before = len(errors)
    out: dict[str, Any] = {"id": eid, "type": typ, **_DEFAULTS.get(typ, {})}
    for key in spec.get("req", ()):
        if raw.get(key) in (None, "", []):
            errors.append(f"{name}: {key} 가 꼭 있어야 합니다")
    for key, value in raw.items():
        if key in STRUCTURE or value is None:
            continue
        if key not in rules:
            errors.append(f"{name}: 모르는 항목 {key}. 가능: {', '.join(rules)}")
            continue
        try:
            out[key] = _clean(value, rules[key], f"{name}.{key}", ctx["assets"])
        except ValueError as exc:
            errors.append(str(exc))

    def frame(at: Any, what: str) -> int | None:
        try:
            sec = parse_at(at, ctx["subs"])
        except ValueError as exc:
            errors.append(f"{name}.{what}: {exc}")
            return None
        f = round(sec * ctx["fps"])
        if not ctx["from"] - 45 <= f <= ctx["to"] + 45:
            errors.append(f"{name}.{what}: 시점 {at} 이 이 장면 시간 밖입니다")
            return None
        return min(max(f, ctx["from"]), ctx["to"] - 1)

    def length(item: dict[str, Any], start: int, default: int, what: str) -> int:
        if item.get("until") is not None:
            end = frame(item["until"], what + ".until")
            return max(1, end - start) if end is not None else default
        if item.get("dur") is None:
            return default
        try:
            return max(1, round(_clean(item["dur"], ("num", 0, 60), f"{name}.{what}.dur", None) * ctx["fps"]))
        except ValueError as exc:
            errors.append(str(exc))
            return default

    def known(item: Any, keys: set[str], what: str) -> bool:
        if not isinstance(item, dict):
            errors.append(f"{name}.{what} 는 객체여야 합니다")
            return False
        bad = set(item) - keys
        if bad:
            errors.append(f"{name}.{what} 에 모르는 항목: {', '.join(sorted(bad))}")
        return not bad

    enter = raw.get("enter")
    out["enter"] = {"f": ctx["from"], "kind": "none" if typ in ("stage", "group") or out.get("fit") in ("full", "whole") else "fade", "dur": 8}
    if enter is not None and known(enter, {"at", "kind", "dur"}, "enter"):
        kind = enter.get("kind", "fade")
        if kind not in ENTERS:
            errors.append(f"{name}.enter.kind={kind!r}. 가능: {', '.join(ENTERS)}")
        else:
            f = frame(enter["at"], "enter") if enter.get("at") is not None else ctx["from"]
            if f is not None:
                dur = length(enter, f, round(ENTERS[kind] * ctx["fps"] / 30), "enter")
                # 떨어지는 것은 「at 에 닿는다」
                out["enter"] = {"f": max(ctx["from"], f - dur) if kind == "fall" else f, "kind": kind, "dur": dur}
                if kind == "fall":
                    out["enter"]["land"] = f
    exit_ = raw.get("exit")
    if exit_ is not None and known(exit_, {"at", "kind", "dur"}, "exit"):
        kind = exit_.get("kind", "fade")
        f = frame(exit_.get("at"), "exit")
        if kind not in EXITS:
            errors.append(f"{name}.exit.kind={kind!r}. 가능: {', '.join(EXITS)}")
        elif f is not None:
            if f <= out["enter"]["f"]:
                errors.append(f"{name}: 나타나기 전에 사라집니다")
            out["exit"] = {"f": f, "kind": kind, "dur": length(exit_, f, round(EXITS[kind] * ctx["fps"] / 30), "exit")}
    out["moves"] = _compile_moves(raw.get("moves"), rules, frame, length, known, name, errors, ctx)
    fx = []
    for item in raw.get("fx") or []:
        if known(item, {"at", "kind", "dur", "amount"}, "fx"):
            if item.get("kind") not in FX:
                errors.append(f"{name}.fx.kind={item.get('kind')!r}. 가능: {', '.join(FX)}")
                continue
            f = frame(item.get("at"), "fx")
            if f is not None:
                try:
                    amount = _clean(item.get("amount", 1), ("num", 0, 5), f"{name}.fx.amount", None)
                except ValueError as exc:
                    errors.append(str(exc))
                    continue
                fx.append({"f": f, "kind": item["kind"], "dur": length(item, f, round(FX[item["kind"]] * ctx["fps"] / 30), "fx"), "amount": amount})
    if fx:
        out["fx"] = fx
    if raw.get("idle") is not None:
        if raw["idle"] in IDLES:
            out["idle"] = raw["idle"]
        else:
            errors.append(f"{name}.idle 가능: {', '.join(IDLES)}")
    for key in ("parent", "attach"):
        if raw.get(key) is not None:
            out[key] = str(raw[key])
    for key in ("dx", "dy"):
        if raw.get(key) is not None:
            try:
                out[key] = _clean(raw[key], ("num", -1500, 1500), f"{name}.{key}", None)
            except ValueError as exc:
                errors.append(str(exc))
    # 0 에서 1 로 자라는 값은 처음 값을 안 적으면 다 그려진 채 시작해 버린다 → 0 으로 시작
    for key, first in _FIRST_VALUE.items():
        if key in rules and key not in out and any(key in m["to"] for m in out["moves"]):
            out[key] = first
    info = (ctx["assets"] or {}).get(out.get("asset"))
    if isinstance(info, dict):
        out["asset"] = info.get("file")
        out["ar"] = round(info["w"] / info["h"], 4) if info.get("w") and info.get("h") else 1.6
        if typ == "product" and not info.get("alpha"):
            errors.append(f"{name}: {raw.get('asset')} 은(는) 배경이 있는 사진이라 제품컷으로 못 씁니다. image 로 쓰세요")
        if typ == "video" and info.get("kind") != "video":
            errors.append(f"{name}: {raw.get('asset')} 은(는) 영상이 아닙니다. image 로 쓰세요")
        if typ != "video" and info.get("kind") == "video":
            errors.append(f"{name}: {raw.get('asset')} 은(는) 영상입니다. video 로 쓰세요")
    ctx["ids"].add(eid)
    return out if len(errors) == before else None


def _compile_moves(raw: Any, rules: dict[str, tuple], frame, length, known, name: str, errors: list[str], ctx: dict[str, Any]) -> list[dict[str, Any]]:
    moves: list[dict[str, Any]] = []
    if raw is None:
        return moves
    if not isinstance(raw, list) or len(raw) > MAX_MOVES:
        errors.append(f"{name}.moves 는 {MAX_MOVES}개 이하 목록이어야 합니다")
        return moves
    for i, m in enumerate(raw):
        what = f"moves[{i}]"
        if not known(m, {"at", "until", "dur", "to", "ease"}, what):
            continue
        f = frame(m.get("at"), what)
        if m.get("ease") is not None and m["ease"] not in EASES:
            errors.append(f"{name}.{what}.ease 가능: {', '.join(EASES)}")
            continue
        to = m.get("to")
        if not isinstance(to, dict) or not to:
            errors.append(f"{name}.{what}.to 에 바꿀 값을 적으세요")
            continue
        good: dict[str, Any] = {}
        for key, value in to.items():
            if key not in rules or key in _NOT_MOVABLE:
                errors.append(f"{name}.{what}: {key} 는 움직일 수 없습니다")
                continue
            try:
                good[key] = _clean(value, rules[key], f"{name}.{what}.{key}", ctx["assets"])
            except ValueError as exc:
                errors.append(str(exc))
        if f is not None and good:
            moves.append({"f": f, "dur": length(m, f, round(ctx["fps"] / 2), what), "to": good, "ease": m.get("ease") or "inOut"})
    moves.sort(key=lambda m: m["f"])
    return moves


# ── 장면 ───────────────────────────────────────────────────────────────

_CAMERA_RULES = {"zoom": _N(0.2, 40), "x": _N(-600, 2520), "y": _N(-600, 1680), "rotate": _N(-45, 45)}
_SCENE_KEYS = {"id", "start", "subs", "source", "reason", "fallback", "idea", "transition", "camera", "elements"}


def compile_scene(raw: Any, *, start: int, end: int, subs: dict[int, dict[str, Any]], fps: float,
                  assets: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, list[str]]:
    """원본 장면 → (그릴 수 있는 장면, 문제 목록). 문제가 하나라도 있으면 장면은 None."""
    if not isinstance(raw, dict):
        return None, ["장면은 객체여야 합니다"]
    errors: list[str] = []
    source = str(raw.get("source") or "GRAPHIC").upper()
    if source not in SOURCES:
        errors.append(f"source={source!r}. 가능: {', '.join(SOURCES)}")
    unknown = set(raw) - _SCENE_KEYS
    if unknown:
        errors.append(f"장면에 모르는 항목: {', '.join(sorted(unknown))}")
    transition = raw.get("transition") or "cut"
    if transition not in TRANSITIONS:
        errors.append(f"transition 가능: {', '.join(TRANSITIONS)}")
    ctx = {"subs": subs, "fps": fps, "from": start, "to": end, "assets": assets, "ids": set()}
    scene: dict[str, Any] = {
        "id": str(raw.get("id") or ""), "type": {"NONE": "NONE", "SOURCE": "OVERLAY"}.get(source, "FULL"), "source": source,
        "from": start, "durationInFrames": end - start, "reason": str(raw.get("reason") or "")[:300], "idea": str(raw.get("idea") or "")[:300],
        "title": str(raw.get("idea") or "")[:60], "transition": transition, "elements": [],
    }
    if source == "NONE":
        return (scene, []) if not errors else (None, errors)
    items = raw.get("elements")
    if not isinstance(items, list) or not items or len(items) > MAX_ELEMENTS:
        return None, errors + [f"elements 는 1~{MAX_ELEMENTS}개 목록이어야 합니다"]
    for item in items:
        el = _compile_element(item, ctx, errors)
        if el:
            scene["elements"].append(el)
    byid = {e["id"]: e for e in scene["elements"]}
    for el in scene["elements"]:
        if el.get("parent") and byid.get(el["parent"], {}).get("type") != "group":
            errors.append(f"요소 {el['id']}: parent {el['parent']!r} 은(는) group 이 아닙니다")
        if el.get("attach") and (el["attach"] not in byid or el["attach"] == el["id"]):
            errors.append(f"요소 {el['id']}: attach {el['attach']!r} 요소가 없습니다")
        up, seen = el, 0
        while up and up.get("parent") and seen < 5:
            up, seen = byid.get(up["parent"]), seen + 1
        if seen >= 4:
            errors.append(f"요소 {el['id']}: 묶음이 너무 깊거나 서로 물려 있습니다")
    cam = raw.get("camera")
    if cam is not None:
        scene["camera"] = _compile_camera(cam, ctx, errors)
    if source != "SOURCE" and scene["elements"] and not any(e["type"] == "stage" or e.get("fit") in ("full", "whole") for e in scene["elements"]):
        scene["elements"].insert(0, {"id": "_stage", "type": "stage", "motif": "none", "floor": any(e["type"] == "product" for e in scene["elements"]), "enter": {"f": start, "kind": "none", "dur": 0}, "moves": []})
    return (scene, []) if not errors else (None, errors)


def _compile_camera(cam: Any, ctx: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    """카메라는 처음 값 + moves + fx(shake). 요소와 같은 코드로 읽으려고 가짜 요소로 바꿔 넣는다."""
    if isinstance(cam, list):
        cam = {"moves": cam}
    if not isinstance(cam, dict):
        errors.append("camera 는 {zoom,x,y,rotate,moves,fx} 여야 합니다")
        return {}
    bad = set(cam) - set(_CAMERA_RULES) - {"moves", "fx"}
    if bad:
        errors.append(f"camera 에 모르는 항목: {', '.join(sorted(bad))}")
        return {}
    ELEMENTS["_camera"] = {"fields": _CAMERA_RULES}
    try:
        out = _compile_element({**cam, "id": "camera", "type": "_camera"}, {**ctx, "ids": set()}, errors) or {}
    finally:
        ELEMENTS.pop("_camera", None)
    return {k: v for k, v in out.items() if k in _CAMERA_RULES or k in ("moves", "fx")}


# ── 움직임과 배치 확인 ─────────────────────────────────────────────────

_FONT_FILE = {"bold": "Pretendard-Bold.otf", "black": "Pretendard-Black.otf", "mono": "JetBrainsMono-Bold.ttf"}


@lru_cache(maxsize=4)
def _font(kind: str):
    from PIL import ImageFont
    return ImageFont.truetype(str(CORE_DIR / "fonts" / _FONT_FILE[kind]), 100)


@lru_cache(maxsize=4096)
def text_width(text: str, size: float, kind: str = "black") -> float:
    return _font(kind).getlength(text) * size / 100


_BASE = {"x": 960.0, "y": 540.0, "scale": 1.0, "opacity": 1.0, "lift": 0.0}


def state_at(el: dict[str, Any], f: float) -> dict[str, Any]:
    """mg3-core.js stateAt 의 배치용 축약 (끝난 움직임만 정확하면 된다)."""
    s = {**_BASE, **el}
    for m in el.get("moves") or []:
        if f < m["f"]:
            continue
        t = min(1.0, (f - m["f"]) / max(m["dur"], 1))
        for key, to in m["to"].items():
            if isinstance(to, (int, float)) and not isinstance(to, bool) and isinstance(s.get(key, 0), (int, float)):
                s[key] = s.get(key, 0) + (to - s.get(key, 0)) * t
            elif t > 0:
                s[key] = to
    return s


_DEVICE = {"phone": 0.49, "tablet": 0.75, "laptop": 1.6, "monitor": 1.7, "tv": 1.5}


def element_box(el: dict[str, Any], f: float) -> tuple[float, float, float, float] | None:
    """f 시점에 요소가 차지하는 자리 (왼쪽, 위, 오른쪽, 아래). 화면 전체를 쓰거나 장식이면 None."""
    s, typ = state_at(el, f), el["type"]
    if typ in _DECOR or typ == "group" or s.get("fit") in ("full", "whole") or el.get("attach"):
        return None
    x, y, k = s["x"], s["y"], s["scale"]
    dx, dy = 0.0, 0.0
    if typ == "title":
        size = s.get("size", 66)
        w = text_width(s["text"], size)
        kick = 0.0
        if s.get("kicker"):
            w, kick = max(w, text_width(s["kicker"], 23, "mono") + 9 * len(s["kicker"])), 30.0
        x, h = 960, size * 1.2 + 16 + kick
    elif typ == "label":
        size = s.get("size", 32)
        w, h = text_width(s["text"], size, "bold") + 52, size * 1.2 + 22
    elif typ in ("text", "number", "stamp"):
        size = s.get("size", {"text": 60, "number": 170, "stamp": 104}[typ])
        text = s.get("text") if typ != "number" else f"{s.get('prefix', '')}{max([s['value']] + [m['to']['value'] for m in el.get('moves') or [] if 'value' in m['to']], key=abs):,.{int(s.get('decimals', 0))}f}{s.get('suffix', '')}"
        w, h = text_width(str(text), size) * 0.98, size * 0.98
        if typ == "stamp":
            w, h = w + size + 14, size * 1.34 + 14
    elif typ == "product":
        w = s.get("w", 820)
        h = w / s.get("ar", 1.6)
        y = FLOOR - 4 - h / 2 - s["lift"]
        return (x - w * k / 2, FLOOR - 4 - s["lift"] - h * k, x + w * k / 2, FLOOR - 4 - s["lift"])
    elif typ == "device":
        h = s.get("h", 420 if s.get("look") == "phone" else 400)
        w = h * _DEVICE.get(s.get("look"), 1.6) * (1.16 if s.get("look") == "laptop" else 1)
    elif typ == "icon":
        w = h = s.get("size", 160)
    elif typ == "gauge":
        w, h = s.get("w", 320 if s.get("look") == "ring" else 680), s.get("h", 44)
        if s.get("look") == "ring":
            h = w
        else:
            left = text_width(s["label"], 30, "bold") + 22 if s.get("label") else 0
            right = text_width("0" * 7, 38) if s.get("show") else 0
            w, dx = w + left + right, (right - left) / 2
    elif typ == "graph":
        w, h = s.get("w", 1100), s.get("h", 380)
        if s.get("labels"):
            h, dy = h + 56, 28.0
    elif typ == "timeline":
        w, h, dy = s.get("w", 1000) + 60, 90, 28.0
    elif typ == "repeat":
        if s.get("look") == "field":
            return None
        w, h = s.get("w", 1200), s.get("h", 520)
    elif typ == "shape":
        look = s.get("look")
        if look in ("line", "arrow"):
            x2, y2 = s.get("x2", x + 200), s.get("y2", y)
            return (min(x, x2), min(y, y2), max(x, x2), max(y, y2))
        if look in ("ripple", "spotlight", "chevrons"):
            return None
        w = s.get("w", 200)
        h = s.get("h", w)
        if w >= W * 0.95 and look in (None, "rect"):  # 화면 폭을 다 쓰는 판은 배경
            return None
    else:
        w = s.get("w", {"image": 760, "video": 760, "bars": 1100, "wave": 1500, "card": 530, "panel": 600}.get(typ, 400))
        h = s.get("h", {"image": 480, "video": 480, "bars": 400, "wave": 250, "card": 112, "panel": 420}.get(typ, 300))
    w, h, dx, dy = w * k, h * k, dx * k, dy * k
    left = x + dx - (0 if s.get("align") == "left" else w if s.get("align") == "right" else w / 2)
    return (left, y + dy - h / 2, left + w, y + dy + h / 2)


def _parent_shift(el: dict[str, Any], byid: dict[str, dict[str, Any]], box: tuple[float, float, float, float], f: float):
    up = byid.get(el.get("parent") or "")
    for _ in range(4):
        if not up:
            break
        s = state_at(up, f)
        px, py, k = up.get("pivotX", 960), up.get("pivotY", 540), s["scale"]
        mx, my = s["x"] - 960, s["y"] - 540
        box = tuple((v - p) * k + p + d for v, p, d in zip(box, (px, py, px, py), (mx, my, mx, my)))
        up = byid.get(up.get("parent") or "")
    return box


def _visible(el: dict[str, Any], f: float, byid: dict[str, dict[str, Any]]) -> bool:
    up: dict[str, Any] | None = el
    for _ in range(5):
        if not up:
            return True
        if f < up["enter"]["f"] + up["enter"]["dur"] * 0.8 or (up.get("exit") and f >= up["exit"]["f"]) or state_at(up, f)["opacity"] < 0.25:
            return False
        up = byid.get(up.get("parent") or "")
    return True


def _area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _cross(a, b) -> float:
    return _area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def _spot(el: dict[str, Any], b) -> str:
    """요소가 실제로 차지하는 자리. 제품컷처럼 y 를 적지 않는 요소는 이것을 알려 줘야 AI 가 비켜 놓을 수 있다."""
    return f"{el['id']} 자리: x {b[0]:.0f}~{b[2]:.0f}, y {b[1]:.0f}~{b[3]:.0f}"


def _ink(el: dict[str, Any], b):
    """숫자는 위아래로 삐져나오는 획이 없어 글자 칸보다 낮다. 닿지 않았는데 겹친다고 하지 않게 실제 높이로 줄인다."""
    if el["type"] != "number":
        return b
    cut = (b[3] - b[1]) * 0.1
    return b[0], b[1] + cut, b[2], b[3] - cut


def events(scene: dict[str, Any]) -> list[tuple[int, int]]:
    """눈에 보이는 변화가 일어나는 (시작, 끝) 프레임."""
    out: list[tuple[int, int]] = []
    for el in scene["elements"]:
        e = el["enter"]
        if e["kind"] != "none" and e["dur"]:
            out.append((e["f"], e["f"] + e["dur"]))
        for m in (el.get("moves") or []) + (el.get("fx") or []):
            out.append((m["f"], m["f"] + m["dur"]))
        if el.get("exit"):
            out.append((el["exit"]["f"], el["exit"]["f"] + el["exit"]["dur"]))
    cam = scene.get("camera") or {}
    out += [(m["f"], m["f"] + m["dur"]) for m in (cam.get("moves") or []) + (cam.get("fx") or [])]
    out += [(e["enter"]["f"], (e.get("exit") or {}).get("f", scene["from"] + scene["durationInFrames"])) for e in scene["elements"] if e["type"] == "video"]  # 영상은 스스로 움직인다
    if any(e.get("fit") in ("full", "whole") for e in scene["elements"]):
        out.append((scene["from"], scene["from"] + 8))  # 새 사진으로 바뀌는 것 자체가 변화
    return out


# ── 사진 구도 ─────────────────────────────────────────────────────────
# mg3-core.js photo() 와 같은 식: 화면을 덮게 키우고(cover) focus 로 자리를 정한 뒤 화면 가운데를 기준으로 zoom 한다.

def _cover(ar: float) -> tuple[float, float]:
    return (W, W / ar) if ar < W / H else (H * ar, H)


def photo_subject(el: dict[str, Any], box: list[float], f: float) -> tuple[float, float, float, float]:
    """f 시점에 사진의 주인공(box: 그림 안 0~100)이 화면에서 차지하는 자리."""
    s, ar = state_at({"zoom": 1.0, "focusX": 50, "focusY": 50, **el}, f), el.get("ar") or 1.5
    if el.get("fit") == "whole":
        iw, ih = (H * ar, H) if ar < W / H else (W, W / ar)
    else:
        iw, ih = _cover(ar)
    ox, oy = (W - iw) * s["focusX"] / 100, (H - ih) * s["focusY"] / 100
    at = lambda v, size, off, mid: mid + (off + v / 100 * size - mid) * s["zoom"]  # noqa: E731
    return at(box[0], iw, ox, W / 2), at(box[1], ih, oy, H / 2), at(box[2], iw, ox, W / 2), at(box[3], ih, oy, H / 2)


def frame_photo(el: dict[str, Any], box: list[float], span: tuple[int, int] = (0, 60)) -> None:
    """전체 화면 사진에서 주인공이 잘리지 않게 확대와 자리를 고친다. 눈짐작 숫자보다 계산이 정확하다. span=(장면 시작, 길이)"""
    ar = el.get("ar") or 1.5
    iw, ih = _cover(ar)
    room = min(W * 0.97 / max(1, (box[2] - box[0]) / 100 * iw), H * 0.95 / max(1, (box[3] - box[1]) / 100 * ih))
    moves = el.setdefault("moves", [])
    if ar < 0.95 and room < 0.97 and span[1] >= 70:  # 세로 사진의 키 큰 대상(로켓·탑)은 아래에서 위로 훑어 올려 전체를 보여 준다. 짧은 장면이면 발만 보이다 끝나므로 줄여서 한 번에 보여 준다
        spot = lambda y, aim: round(min(100.0, max(0.0, (aim - y / 100 * ih) / (H - ih) * 100)), 1)  # noqa: E731
        x = 50 if iw - W <= 1 else el.get("focusX", 50)
        el.update(fit="full", zoom=1.06, focusX=x, focusY=spot(box[3], H * 0.9))
        el["moves"] = [m for m in moves if not {"zoom", "focusX", "focusY"} & set(m["to"])]
        el["moves"].append({"f": span[0], "dur": max(1, round(span[1] * 0.9)), "to": {"zoom": 1.0, "focusY": spot(box[1], H * 0.08)}, "ease": "inOut"})
        return
    if el.get("type") == "video" and ar >= 1.2 and (el.get("fit") == "whole" or room < 0.97):  # 옛 영상(4:3)은 조금 잘려도 화면을 채운다. 양옆이 검게 비는 것이 더 나쁘다
        el["fit"], room = "full", 1.0
    if el.get("fit") == "whole" or room < 0.97:  # 다 담을 수 없으면 줄여서 전체를 보여 준다
        el.update(fit="whole", focusX=50, focusY=50, zoom=min(1.04, max(0.92, el.get("zoom", 1.0))))
        for m in moves:
            m["to"] = {k: (min(1.04, max(0.92, v)) if k == "zoom" else v) for k, v in m["to"].items() if k not in ("focusX", "focusY")}
        el["moves"] = [m for m in moves if m["to"]]
        return

    def focus(z: float) -> dict[str, float]:
        out = {}
        for key, lo, hi, size, full, aim in (("focusX", box[0], box[2], iw, W, W / 2), ("focusY", box[1], box[3], ih, H, H * 0.49)):
            if size - full > 1:
                want = full / 2 + (aim - full / 2) / z - (lo + hi) / 200 * size
                out[key] = round(min(100.0, max(0.0, want / (full - size) * 100)), 1)
        return out

    def whole(z: float) -> bool:
        x0, y0, x1, y1 = photo_subject({"ar": ar, "fit": "full", "zoom": z, **focus(z)}, box, 0)
        return min(x0, y0) >= 0 and x1 <= W and y1 <= H
    room = max(1.0, room)
    while room > 1.0 and not whole(room):  # 주인공이 그림 가장자리에 붙어 있으면 덜 확대한다
        room = max(1.0, room - 0.02)
    fit = lambda z: min(room, max(1.0, z))  # noqa: E731
    el["zoom"] = fit(el.get("zoom", 1.02))
    zooms = [m for m in moves if "zoom" in m["to"]]
    for m in zooms:
        m["to"]["zoom"] = fit(m["to"]["zoom"])
    sweeps = [m for m in moves if {"focusX", "focusY"} & set(m["to"])]
    last = zooms[-1]["to"]["zoom"] if zooms else el["zoom"]
    if sweeps:  # 훑는 움직임은 살리고, 끝나는 자리만 주인공에 맞춘다
        sweeps[-1]["to"].update({k: v for k, v in focus(last).items() if k in sweeps[-1]["to"]})
        el.update({k: v for k, v in focus(el["zoom"]).items() if not any(k in m["to"] for m in sweeps)})
    else:
        el.update(focus(max(last, el["zoom"])))


HOLD = 0.35             # 자라는 값은 장면이 끝나기 이만큼 전에 다 자라 있어야 읽힌다 (초)
_AMOUNTS = {"value", "progress", "draw", "count"}


def finish_in_time(scene: dict[str, Any], fps: float) -> None:
    """막대·숫자가 다 자라기 전에 장면이 끝나면 틀린 값이 남는다. 끝을 당기고, 모자라면 시작도 0.5초까지 당긴다."""
    end = scene["from"] + scene["durationInFrames"] - round(HOLD * fps)
    least = round(0.3 * fps)
    for e in scene["elements"]:
        moves = [m for m in e.get("moves") or [] if _AMOUNTS & set(m["to"])]
        if not moves or e["type"] in _DECOR or moves[-1]["f"] + moves[-1]["dur"] <= end:
            continue
        m = moves[-1]
        first = max(scene["from"], e["enter"]["f"], m["f"] - round(0.5 * fps), moves[-2]["f"] + moves[-2]["dur"] if len(moves) > 1 else 0)
        m["f"] = min(m["f"], max(first, end - least))
        m["dur"] = max(1, min(m["dur"], end - m["f"])) if end - m["f"] >= least * 0.6 else m["dur"]


def screen_box(el: dict[str, Any], f: float) -> tuple[float, float, float, float]:
    """기기 그림의 화면 자리 (mg3-core.js device() 와 같은 식)."""
    s = state_at(el, f)
    kind, k = s.get("look") or "phone", s["scale"]
    h = s.get("h", 420 if kind == "phone" else 400)
    w, pad = h * _DEVICE.get(kind, 1.6), {"phone": 0.045, "tablet": 0.05, "laptop": 0.03, "monitor": 0.025, "tv": 0.07}.get(kind, 0.04) * h
    tall = h * {"laptop": 0.86, "monitor": 0.82}.get(kind, 1)
    x, y = s["x"], s["y"]
    return x - (w / 2 - pad) * k, y - (h / 2 - pad) * k, x + (w / 2 - pad) * k, y + (tall - h / 2 - pad) * k


def clear_screens(scene: dict[str, Any]) -> None:
    """기기 화면 위에 무언가를 얹으면 화면 속 장식 그림(글줄·아이콘)을 끈다. 켜 두면 막대와 숫자가 그 위에 겹쳐 보인다."""
    last = scene["from"] + scene["durationInFrames"] - 1
    shown = lambda e: e["type"] in ("gauge", "bars", "graph", "repeat", "wave", "card", "image", "video", "icon", "text", "number", "label") or e["type"] == "shape" and e.get("look") in ("rect", "circle") and not e.get("thick")  # noqa: E731  X·체크·화살표는 기기 자체를 가리키는 표시라 화면을 비우지 않는다
    for d in [e for e in scene["elements"] if e["type"] == "device" and not e.get("asset")]:
        box = screen_box(d, last)
        for e in scene["elements"]:
            b = element_box(e, last) if shown(e) and e.get("parent") == d.get("parent") else None
            if b and _cross(b, box) > min(_area(b), _area(box)) * 0.3:
                d["bare"] = True


def tidy_scene(scene: dict[str, Any]) -> None:
    """답이 하나뿐인 결함은 AI 에게 다시 묻지 않고 고친다."""
    els = scene["elements"]
    photo = any(e["type"] in ("image", "video") and e.get("fit") in ("full", "whole") for e in els)
    if photo and not any(e["type"] in ("product", "stage", "device") for e in els):  # 제품 뒤에 깔린 사진은 배경이라 제목을 그대로 둔다
        titles = [e for e in els if e["type"] == "title"]
        corner = any(e["type"] == "label" and e.get("x", 960) < 400 and e.get("y", 540) < 200 for e in els)
        for t in titles:  # 사진 위의 큰 제목은 읽히지 않는다. 왼쪽 위 이름표가 그 일을 한다
            if corner:
                els.remove(t)
            else:
                moves = [m for m in t.get("moves") or [] if "opacity" in m["to"]]
                keep = {k: t[k] for k in ("id", "text", "enter", "exit") if t.get(k)}
                t.clear()
                t.update(keep, type="label", x=60, y=88, align="left", moves=moves)
                corner = True
        cam = scene.get("camera")
        if cam:  # 사진은 스스로 확대된다. 카메라까지 확대하면 위에 얹은 글자가 화면 밖으로 밀린다
            for k in ("zoom", "x", "y"):
                cam.pop(k, None)
            cam["moves"] = [m for m in cam.get("moves") or [] if not {"zoom", "x", "y"} & set(m["to"])]
    stamps = [b for e in els if e["type"] == "stamp" and (b := element_box(e, 1e9))]
    for e in [x for x in els if x["type"] == "shape" and x.get("look") == "line"]:  # 도장 글자에 취소선이 그어지면 뜻이 뒤집힌다
        x1, y1, x2, y2 = e.get("x", 960), e.get("y", 540), e.get("x2", e.get("x", 960) + 200), e.get("y2", e.get("y", 540))
        if any(b[0] < x1 + (x2 - x1) * k / 20 < b[2] and b[1] < y1 + (y2 - y1) * k / 20 < b[3] for b in stamps for k in range(21)):
            els.remove(e)
    plates = [b for e in els if (e["type"] in ("card", "panel", "image", "video") or e["type"] == "shape" and e.get("look") in ("rect", "circle") and not e.get("thick")) and e.get("color") != "bg" and (b := element_box(e, 1e9))]
    for e in els:  # 배경색으로 쓴 숫자·글자·아이콘은 밝은 판 위가 아니면 안 보인다
        if e.get("color") == "bg" and not e.get("parent") and (e["type"] in ("number", "text", "icon") or e["type"] == "shape" and e.get("look") in ("ring", "line", "arrow", "check", "cross")):
            x, y = e.get("x", 960), e.get("y", 540)
            if not any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in plates):
                e["color"] = "text"
    marks = [b for e in els if e["type"] == "shape" and e.get("look") == "cross" and (b := element_box(e, 1e9))]
    for e in [x for x in els if x["type"] == "shape" and x.get("look") == "line"]:  # X 표시 위에 빗금까지 겹치면 어긋난 X 로 보인다
        mx, my = (e.get("x", 960) + e.get("x2", e.get("x", 960) + 200)) / 2, (e.get("y", 540) + e.get("y2", e.get("y", 540))) / 2
        if any(b[0] < mx < b[2] and b[1] < my < b[3] for b in marks):
            els.remove(e)
    for box in [b for e in els if e["type"] == "panel" and not e.get("parent") and (b := element_box(e, 1e9))]:  # 판 테두리에 걸린 글자는 판 안에 들어가는 크기로
        for e in els:
            b = element_box(e, 1e9) if e["type"] in ("number", "text", "label") and e.get("align", "center") == "center" and not e.get("parent") and e.get("size") else None
            if not b or not (box[1] < (b[1] + b[3]) / 2 < box[3]):
                continue
            mid, half = (b[0] + b[2]) / 2, (b[2] - b[0]) / 2
            room = min(mid - box[0], box[2] - mid) - 30
            if room > 60 and room < half < room * 1.6:
                e["size"] = round(e["size"] * room / half, 1)
    for e in els:
        if e["type"] == "card" and e.get("text"):  # 카드 글자는 카드 안에 들어가는 크기로
            w, h = e.get("w", 530), e.get("h", 112)
            room = w - 64 - (h * 0.6 + 20 if e.get("icon") or e.get("asset") else 0) - (50 if e.get("look") == "tab" else 0)
            most = min(h * (0.4 if e.get("sub") else 0.55), room / max(text_width(e["text"], 1), 0.1))
            if e.get("sub"):
                most = min(most, room / max(text_width(e["sub"], 0.58), 0.1))
            e["size"] = round(max(18, min(e.get("size") or min(45, h * 0.4), most)), 1)
        if e["type"] != "number":
            continue
        goals = [m["to"]["value"] for m in e.get("moves") or [] if "value" in m["to"]]
        year = goals and 1800 <= goals[-1] <= 2100 and (e.get("plain") or e.get("suffix") == "년")
        if year and abs(goals[-1] - e.get("value", 0)) > 60:  # 1254년 같은 엉뚱한 해가 지나가지 않게
            e["value"] = goals[-1]
            for m in e["moves"]:
                m["to"].pop("value", None)
            e["moves"] = [m for m in e["moves"] if m["to"]]


def covers_subject(scene: dict[str, Any], el: dict[str, Any], box: list[float], fps: float) -> list[str]:
    """사진의 주인공 위에 글자를 얹었는가. 주인공이 화면을 거의 채우면 이름표는 봐주고, 옆 여백이 있는 whole 사진의 큰 글자만 본다."""
    byid, out = {e["id"]: e for e in scene["elements"]}, []
    f = scene["from"] + scene["durationInFrames"] - 1
    sub = photo_subject(el, box, f)
    for e in scene["elements"]:  # 넓은 판은 주인공이 화면을 가득 채워도 봐주지 않는다
        b = element_box(e, f) if e["type"] == "panel" and _visible(e, min(f, (e.get("exit") or {}).get("f", f + 1) - 1), byid) else None
        if b and _area(b) > 60_000 and _cross(b, sub) > _area(b) * 0.45:
            out.append(f"{e['id']}(panel) 이(가) 사진의 주인공을 덮습니다. 판을 빼고, 이름표와 숫자만 주인공 바깥의 빈 자리에 얹으세요")
    crowded = _area(sub) > W * H * 0.5
    if crowded and el.get("fit") != "whole":
        return out
    for e in scene["elements"]:
        if e["type"] not in (("number", "text", "title") if crowded else ("number", "text", "title", "label", "card")) or e.get("attach"):
            continue
        when = min(f, (e.get("exit") or {}).get("f", f + 1) - 1)
        if not _visible(e, when, byid) or not (b := element_box(e, when)):
            continue
        if _cross(b, photo_subject(el, box, when)) > _area(b) * 0.35:
            out.append(f"{e['id']}({e['type']}) 이(가) 사진의 주인공(화면 x {sub[0]:.0f}~{sub[2]:.0f}, y {sub[1]:.0f}~{sub[3]:.0f})을 가립니다. 그 바깥의 빈 자리로 옮기세요")
    return out


# 합격한 기준 샘플 13장면을 재서 정한 하한 (그 장면들은 모두 통과한다)
STILL_MAX = 1.9          # 새로 일어나는 일이 없는 시간 (초)
VISUAL_AREA = 100_000    # 볼거리 넓이 합 (1920x1080 가운데 약 5%)
PANEL_MAX = 450_000      # 이보다 넓은 판은 장면을 틀에 가둔다 (합격 샘플의 가장 넓은 판은 25만)
TITLE_MAX = 16           # 제목 글자 수 (띄어쓰기 포함)
BOTTOM = 690             # 바닥 없는 장면에서 볼거리가 적어도 내려와야 하는 높이
SPREAD = (620, 330)      # 볼거리와 글자가 펼쳐진 폭·높이
LATE = 0.2               # 다 나타난 뒤 장면이 끝날 때까지 남아야 하는 시간 (초)
RING_MAX = 400         # 사진 위에서 부품 하나를 가리키는 동그라미의 가장 큰 크기
NEAR = 110               # 게이지의 이름으로 볼 수 있는 거리


def check_density(scene: dict[str, Any], fps: float) -> list[str]:
    """비어 보이거나 멈춰 보이는 장면을 찾는다."""
    a, b = scene["from"], scene["from"] + scene["durationInFrames"]
    out: list[str] = []
    photo = any(e.get("fit") in ("full", "whole") for e in scene["elements"])
    field = any(e["type"] == "repeat" and e.get("look") == "field" for e in scene["elements"])
    limit = STILL_MAX + (0.8 if photo else 0)
    live = [(a, a)]
    for owner in [*scene["elements"], scene.get("camera") or {}]:
        if owner.get("type") in ("stage", "light", "particles"):
            continue
        if owner.get("type") == "video":
            live.append((owner["enter"]["f"], (owner.get("exit") or {}).get("f", b)))
        for x in [owner.get("enter"), owner.get("exit"), *(owner.get("fx") or [])]:
            if x and a <= x["f"] < b:
                live.append((x["f"], x["f"] + x.get("dur", 0)))
        for m in owner.get("moves") or []:
            grows = {"value", "count", "progress", "draw", "h", "w", "zoom", "x", "y"} & set(m["to"])  # 돌기·은은한 확대만으로는 새 일이 아니다
            live.append((m["f"], m["f"] + (m["dur"] if grows else min(m["dur"], round(fps * 0.4)))))
    at = a
    for x, y in sorted(live) + [(b, b)]:
        if x - at > limit * fps:
            out.append(f"장면 시작 {(at - a) / fps:.1f}초부터 {(x - at) / fps:.1f}초 동안 새로 일어나는 일이 없습니다. 그 사이의 단어에 맞춰 무언가 나타나거나 바뀌게 하세요")
            break
        at = max(at, y)
    if photo or field or scene["type"] != "FULL":
        return out
    byid = {e["id"]: e for e in scene["elements"]}
    best_area, best_box, low = 0.0, (0.0, 0.0), 0.0
    for f in {int(a + (b - a) * k) for k in (0.5, 0.75, 0.95)}:
        boxes = []
        for e in scene["elements"]:
            if e["type"] in ("group", "panel") or not _visible(e, f, byid):
                continue
            box = element_box(e, f)
            if box:
                boxes.append((e, _parent_shift(e, byid, box, f)))
        area = sum(_area(bx) for e, bx in boxes if e["type"] not in ("title", "label", "text"))
        if boxes and area >= best_area:
            best_area, low = area, max(x[3] for _, x in boxes)
            best_box = (max(x[2] for _, x in boxes) - min(x[0] for _, x in boxes), max(x[3] for _, x in boxes) - min(x[1] for _, x in boxes))
    if best_area < VISUAL_AREA:
        out.append(f"볼거리가 너무 작아 화면이 비어 보입니다 (합친 넓이 {best_area / (W * H):.1%}, 5% 이상 필요). 제품은 폭 700~1000, 큰 숫자 220 이상, 아이콘 240 이상으로 키우거나 볼거리를 더하세요")
    elif best_box[0] < SPREAD[0] or best_box[1] < SPREAD[1]:
        out.append(f"가운데에 뭉쳐 있어 화면이 비어 보입니다 (펼친 크기 {best_box[0]:.0f}x{best_box[1]:.0f}). 폭 {SPREAD[0]}, 높이 {SPREAD[1]} 이상으로 펼치거나 설명하는 요소를 옆에 더하세요")
    if low < BOTTOM and not any(e["type"] == "stage" and e.get("floor") for e in scene["elements"]):
        out.append(f"볼거리가 위쪽에만 몰려 아래가 비어 보입니다 (가장 아래가 y={low:.0f}). 볼거리를 더 크게 하거나 y 540 안팎으로 내리고, 이름표를 아래에 다세요")
    if (b - a) > fps * 2.2 and not any(e["type"] in ("title", "number", "text", "stamp") for e in scene["elements"]):
        out.append("무엇을 말하는 장면인지 알려 주는 제목 한 구절이 없습니다")
    return out


def check_late(scene: dict[str, Any], fps: float) -> list[str]:
    """장면이 끝나기 직전에야 나타나 볼 틈이 없는 것."""
    b, out = scene["from"] + scene["durationInFrames"], []
    if scene["durationInFrames"] < fps * 1.2:
        return out
    for e in scene["elements"]:
        done = e["enter"]["f"] + e["enter"]["dur"]
        if e["type"] in _DECOR or e["type"] == "group" or e["enter"]["kind"] == "none" or e.get("fit") in ("full", "whole"):
            continue
        moves = [m for m in e.get("moves") or [] if _AMOUNTS & set(m["to"])]
        if b - done < fps * LATE:
            out.append(f"{e['id']}({e['type']}) 이(가) 장면이 끝나기 {max(0, b - done) / fps:.1f}초 전에야 다 나타나 볼 틈이 없습니다. 더 앞 단어에 맞춰 0.6초 이상 보이게 하세요")
        elif moves and moves[-1]["f"] + moves[-1]["dur"] > b:
            out.append(f"{e['id']}({e['type']}) 의 값이 다 바뀌기 전에 장면이 끝나 틀린 값으로 보입니다. 더 일찍 시작하세요")
    return out


def check_gauges(scene: dict[str, Any]) -> list[str]:
    """무엇을 재는지 모르는 막대, 서로 똑같아서 견줄 것이 없는 막대들."""
    out, last = [], scene["from"] + scene["durationInFrames"] - 1
    byid = {e["id"]: e for e in scene["elements"]}
    gauges = [e for e in scene["elements"] if e["type"] == "gauge"]

    def seen(e: dict[str, Any]) -> float:
        return min(last, (e.get("exit") or {}).get("f", last + 1) - 1)

    def place(e: dict[str, Any], f: float):
        b = element_box(e, f)
        return _parent_shift(e, byid, b, f) if b else None
    for g in gauges:
        f = seen(g)
        if g.get("label") or g.get("show") or not (b := place(g, f)):
            continue
        near = (b[0] - NEAR, b[1] - NEAR, b[2] + NEAR, b[3] + NEAR)
        if not any(e["type"] in (*TEXTY, "card", "icon", "device", "product", "image") and _visible(e, f, byid) and (x := place(e, f)) and _cross(x, near) > 0 for e in scene["elements"]):
            out.append(f"{g['id']}: 무엇을 재는 게이지인지 알 수 없습니다. label 로 이름을 적거나 바로 옆에 이름표를 붙이세요")
    same: dict[tuple, list[str]] = {}
    for g in gauges:
        if g.get("label") or g.get("show"):
            continue  # 이름이 있는데 같은 높이면 「똑같다·균형」을 뜻하는 것
        s = state_at(g, seen(g))
        same.setdefault((round(s["value"] / s["max"], 3), round(g["value"] / g["max"], 3), g.get("w")), []).append(g["id"])
    for ids in same.values():
        if len(ids) >= 2:
            out.append(f"게이지 {', '.join(ids)} 이(가) 모두 같은 만큼 차서 견줄 것이 없습니다. 대사의 뜻대로 서로 다른 값을 주거나 하나만 남기세요")
    return out


def check_rings(scene: dict[str, Any]) -> list[str]:
    """전체 화면 사진 위에 대상을 통째로 두른 큰 동그라미. 이미 크게 보이는 것을 둘러 봐야 뜻이 없고 지저분하다."""
    if not any(e["type"] in ("image", "video") and e.get("fit") in ("full", "whole") for e in scene["elements"]):
        return []
    return [f"{e['id']}: 사진 속 대상을 통째로 두른 동그라미는 아무 뜻이 없습니다. 빼세요. 대사가 작은 부품 하나를 말할 때만 그 부품 크기(300 이하)로 두르고 이름표를 붙입니다"
            for e in scene["elements"] if e["type"] == "shape" and (e.get("look") == "ring" or e.get("look") == "circle" and e.get("thick")) and max(e.get("w", 0), e.get("h", 0)) > RING_MAX]


# 사진에 이미 보이는 물건을 아이콘으로 또 그린 것 (아이콘 이름 → 자료 설명에 나오는 말)
_ICON_WORDS = {"rocket": "로켓|발사체|새턴", "smartphone": "스마트폰|휴대폰|아이폰", "tablet": "태블릿|아이패드", "laptop": "노트북", "monitor": "모니터|데스크톱", "tv": "텔레비전|TV", "speaker": "스피커",
               "server": "서버", "cpu": "CPU|프로세서", "memory-stick": "램 모듈|메모리 모듈|DIMM", "hard-drive": "하드디스크|SSD", "plane": "비행기|여객기", "car": "자동차", "truck": "트럭", "ship": "선박|여객선|화물선",
               "bike": "자전거", "camera": "카메라", "headphones": "헤드폰|헤드셋", "keyboard": "키보드", "printer": "프린터", "watch": "시계", "satellite": "인공위성", "cat": "고양이", "dog": "강아지|개 한", "bird": "새 한|비둘기"}


def repeats_photo(scene: dict[str, Any], whats: list[str]) -> list[str]:
    """전체 화면 사진·영상에 이미 보이는 물건을 아이콘으로 또 그렸는가."""
    text = " ".join(whats)
    return [f"{e['id']}: 사진(영상)에 이미 보이는 것을 아이콘으로 또 그렸습니다. 아이콘을 빼고, 그 말에는 숫자나 이름표를 쓰세요"
            for e in scene["elements"] if e["type"] == "icon" and e.get("icon") in _ICON_WORDS and re.search(_ICON_WORDS[e["icon"]], text)]


_FOREIGN = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]{2,}")


def foreign_words(scene: dict[str, Any], said: str) -> list[str]:
    """한국어 영상인데 일본어·중국어로 쓴 글자. 대사나 자료 설명에 있는 말이면 그대로 둔다."""
    out = []
    for e in scene["elements"]:
        for key in ("text", "sub", "label", "suffix", "prefix"):
            if any(w not in said for w in _FOREIGN.findall(str(e.get(key) or ""))):
                out.append(f"{e['id']}: 글자를 한국어로 쓰세요: {e[key]}")
    return out


_BYTES = {"KB": 1, "MB": 2, "GB": 3, "TB": 4}


def _size_of(text: str) -> float | None:
    """「512MB」 → 바이트. 용량만 적힌 글이 아니면 None."""
    m = re.fullmatch(r"\s*([\d,]+(?:\.\d+)?)\s*(KB|MB|GB|TB)\s*", text, re.I)
    return float(m[1].replace(",", "")) * 1024 ** _BYTES[m[2].upper()] if m else None


def check_scene(scene: dict[str, Any], subs: dict[int, dict[str, Any]], fps: float) -> list[str]:
    """그려 보지 않고 알 수 있는 품질 문제: 말에 맞춘 변화(Q1), 글자 카드(Q2), 자막 자리(Q6), 겹침·잘림(Q7)."""
    if scene["type"] == "NONE":
        return []
    issues: list[str] = []
    a, b = scene["from"], scene["from"] + scene["durationInFrames"]
    ev = events(scene)
    for n, s in subs.items():
        sa, sb = max(a, round(s["a"] * fps)), min(b, round(s["b"] * fps))
        if sb - sa < fps * 0.8:
            continue
        lead = fps * 0.35
        if not any(sa - lead <= x < sb or (x < sa and y > sa + (sb - sa) * 0.5) for x, y in ev):
            issues.append(f"자막 {n} 「{s['t'][:24]}」을 말하는 동안 화면이 바뀌지 않습니다. 이 말에 맞춘 움직임을 넣으세요")
    body = [e for e in scene["elements"] if e["type"] not in _DECOR + ("group",)]
    if scene["type"] == "FULL" and body and all(e["type"] in ("title", "label", "text", "stamp") or (e["type"] == "card" and not e.get("asset")) for e in body):
        issues.append("글자만 있는 장면입니다. 뜻을 보여 주는 그림·숫자·물건의 움직임을 넣으세요")
    for e in body:
        if e["type"] in ("title", "label", "text") and re.search(r"(습니다|입니다|됩니다|합니다|었다|한다|세요)[.!?]?$", str(e.get("text") or "")):
            issues.append(f"{e['id']}: 문장을 그대로 썼습니다. 짧은 구절로 바꾸세요: {e['text']}")
    issues += check_density(scene, fps) + check_late(scene, fps) + check_gauges(scene) + check_rings(scene)
    for e in body:
        if e["type"] == "title" and len(str(e.get("text") or "")) > TITLE_MAX:
            issues.append(f"{e['id']}: 제목이 길어 대사를 옮긴 것처럼 보입니다. {TITLE_MAX}자 안의 짧은 구절로 줄이세요: {e['text']}")
        if e["type"] == "panel" and e.get("w", 0) * e.get("h", 0) > PANEL_MAX:
            issues.append(f"{e['id']}: 장면을 커다란 네모 틀에 담아 답답합니다. 틀을 빼고 볼거리를 무대에 바로 크게 놓으세요")
        if re.search(r"개념도|개념 그림|도해|재현도|재현 (그림|장면|화면)|(규모|수량) 예시|예시 (수량|그림|화면)|실제.{0,8}(아님|다름)|이해를 돕기", str(e.get("text") or "")):
            issues.append(f"{e['id']}: 변명처럼 보이는 글입니다. 빼세요: {e['text']}")
        if e["type"] == "panel" and any(x["type"] == "repeat" and x.get("look") == "field" for x in body):
            issues.append(f"{e['id']}: 블록 들판 위에 판을 깔아 정작 보여 줄 개수가 가려집니다. 판을 빼고 숫자는 들판 위쪽(y 290 안팎)에 두세요")
        if e["type"] in ("shape", "panel", "card"):
            ends = [x["f"] + x["dur"] for x in e.get("moves") or []] + [e["enter"]["f"] + e["enter"]["dur"]]
            big = max((element_box(e, min(x, b - 1)) or (0, 0, 0, 0) for x in ends), key=_area)
            inside = (max(0, big[0]), max(0, big[1]), min(W, big[2]), min(H, big[3]))
            if _area(inside) > W * H * 0.6 and e.get("look") not in ("ring", "line", "arrow"):
                issues.append(f"{e['id']}({e['type']}) 이(가) 커져 화면을 거의 다 덮습니다. 다른 볼거리가 가려지니 화면의 절반보다 작게 두세요")
        if e["type"] == "gauge" and e.get("look") != "ring" and e.get("h", 44) > e.get("w", 680) * 0.5:
            issues.append(f"{e['id']}: 게이지는 가로로만 찹니다. 세로로 길게 두면 알약처럼 보이니 h 를 w 의 5분의 1보다 작게 하거나, 세로로 자라는 것은 bars columns 를 쓰세요")
        for it in (e.get("items") or []) if e["type"] == "bars" else []:
            said, drawn = _size_of(str(it.get("label") or "")), _size_of(f"{it.get('value')}{it.get('unit') or ''}")
            if said and drawn and abs(said - drawn) > said * 0.03:
                issues.append(f"{e['id']}: 막대 「{it['label']}」 위에 {it['value']:g}{it['unit']} 로 나옵니다. 값과 단위를 이름에 맞추세요")
    byid = {e["id"]: e for e in scene["elements"]}
    zoomed = lambda f: abs(state_at({"zoom": 1.0, **(scene.get("camera") or {})}, f)["zoom"] - 1) > 0.06  # noqa: E731
    times = sorted({min(b - 1, max(a, y + 1)) for _, y in ev} | {min(b - 1, max(a, x - 1)) for x, _ in ev} | {(a + b) // 2, b - 1})
    seen: set[str] = set()

    def say(key: str, text: str) -> None:
        if key not in seen:
            seen.add(key)
            issues.append(text)

    place = {e["id"]: i for i, e in enumerate(scene.get("elements") or [])}

    def root(e: dict[str, Any]) -> dict[str, Any]:
        return root(byid[e["parent"]]) if e.get("parent") in byid else e
    order = {e["id"]: (place.get(root(e)["id"], 0), place.get(e["id"], 0)) for e in body}  # 그리는 차례 (묶음은 묶음 자리에서 그린다)
    for f in times:
        if zoomed(f):
            continue
        boxes = []
        for e in body:
            moving = any(m["f"] < f < m["f"] + m["dur"] and {"x", "y", "scale", "lift"} & set(m["to"]) for m in e.get("moves") or [])
            if moving or not _visible(e, f, byid):
                continue
            box = element_box(e, f)
            if box:
                boxes.append((e, _parent_shift(e, byid, box, f)))
        for e, bx in boxes:
            if bx[3] > SAFE_Y + 4:
                say(f"low{e['id']}", f"{e['id']}({e['type']}) 아래쪽이 y={bx[3]:.0f} 까지 내려옵니다. 자막 자리이므로 {SAFE_Y} 위로 올리세요")
            edge = 6 if e["type"] in TEXTY else -10
            if bx[0] < edge or bx[2] > W - edge or bx[1] < (6 if e["type"] in TEXTY else -10):
                say(f"cut{e['id']}", f"{e['id']}({e['type']}) 이(가) 화면 밖으로 잘립니다: x {bx[0]:.0f}~{bx[2]:.0f}, y {bx[1]:.0f}~{bx[3]:.0f}")
        for i, (p, bp) in enumerate(boxes):
            for q, bq in boxes[i + 1:]:
                hit = _cross(bp, bq)
                small = min(_area(bp), _area(bq)) or 1
                key = f"hit{p['id']}|{q['id']}"
                tp, tq = p["type"] in TEXTY, q["type"] in TEXTY
                if {p["type"], q["type"]} == {"stamp", "title"} and hit > 0:
                    say(key, f"도장 {p['id'] if p['type'] == 'stamp' else q['id']} 이(가) 제목에 닿습니다. 도장을 아래로 내리거나 줄이세요")
                if "stamp" in (p["type"], q["type"]) or p.get("parent") == q["id"] or q.get("parent") == p["id"]:
                    continue
                if tp and tq:
                    bp1, bq1 = _ink(p, bp), _ink(q, bq)
                    if _cross(bp1, bq1) > (min(_area(bp1), _area(bq1)) or 1) * 0.06:
                        say(key, f"글자 {p['id']} 와 {q['id']} 가 겹칩니다. 떨어뜨리세요 ({_spot(p, bp)}, {_spot(q, bq)})")
                    continue
                if p["type"] == q["type"] == "icon" and "search" not in (p.get("icon"), q.get("icon")) and p.get("icon") != q.get("icon"):  # 돋보기와 쌓아 놓은 같은 아이콘은 일부러 겹친 것
                    even = min(_area(bp), _area(bq)) > max(_area(bp), _area(bq)) * 0.35  # 큰 아이콘에 얹은 작은 표시는 괜찮다
                    if even and small * 0.2 < hit < small * 0.9:
                        say(key, f"아이콘 {p['id']} 와 {q['id']} 가 겹칩니다. 떨어뜨리세요")
                    continue
                if not (tp or tq):
                    solid = {"product", "device", "image", "video", "card", "bars", "graph", "gauge", "timeline"}
                    if p["type"] in solid and q["type"] in solid and small * 0.05 < hit < small * 0.85:
                        say(key, f"{p['id']}({p['type']}) 와 {q['id']}({q['type']}) 가 겹칩니다. 자리를 나누세요 ({_spot(p, bp)}, {_spot(q, bq)})")
                    continue
                text, other = (p, q) if tp else (q, p)
                if other["type"] == "panel" and text["type"] in ("number", "text", "title"):
                    if hit > _area(bp if tp else bq) * 0.3 and hit < _area(bp if tp else bq) * 0.93:
                        say(key, f"글자 {text['id']} 가 판 {other['id']} 밖으로 삐져나옵니다. 판을 넓히거나 글자를 줄이세요")
                    continue
                if other["type"] == "shape" and other.get("look") in ("rect", "circle") and not other.get("thick") and state_at(other, f).get("opacity", 1) > 0.5:
                    # 속이 찬 도형: 나중에 그리는 도형은 글자를 가리고, 걸친 글자는 잘 안 읽힌다
                    part = hit / (_area(bp if tp else bq) or 1)
                    if order[text["id"]] < order[other["id"]] and part > 0.1:
                        say(key, f"글자 {text['id']} 가 나중에 그려지는 도형 {other['id']} 에 가립니다. 비켜 놓거나 elements 에서 글자를 도형 뒤에 적으세요")
                    elif 0.05 < part < 0.95 and text["type"] in ("number", "title", "text"):
                        say(key, f"글자 {text['id']} 가 도형 {other['id']} 의 가장자리에 걸칩니다. 완전히 안이나 밖으로 옮기세요")
                    continue
                if other["type"] in ("shape", "icon", "wave", "panel") or (text["type"] == "label" and other["type"] in ("product", "device")):
                    continue
                share = hit / (_area(bp if tp else bq) or 1)
                if 0.15 < share < 0.95 or (share >= 0.95 and other["type"] in ("product", "bars", "graph", "gauge", "timeline", "card")):
                    say(key, f"글자 {text['id']} 가 {other['id']}({other['type']}) 와 겹칩니다. 비켜 놓으세요 ({_spot(text, bp if tp else bq)}, {_spot(other, bq if tp else bp)})")
    cam = state_at({"zoom": 1.0, "x": W / 2, "y": H / 2, **(scene.get("camera") or {})}, b - 1)
    if cam["zoom"] > 1.03:  # 확대가 끝난 화면에서 글자가 밀려나지 않는가
        for e in body:
            box = element_box(e, b - 1) if e["type"] in ("title", "label", "text", "number", "stamp") and _visible(e, b - 1, byid) else None
            if not box:
                continue
            x0, x1 = (W / 2 + (v - cam["x"]) * cam["zoom"] for v in (box[0], box[2]))
            y0 = H / 2 + (box[1] - cam["y"]) * cam["zoom"]
            if x0 < 0 or x1 > W or y0 < 0:
                say(f"cam{e['id']}", f"카메라가 확대되면서 {e['id']}({e['type']}) 이(가) 화면 밖으로 밀려납니다. 확대를 줄이거나 그 전에 exit 으로 빼세요")
    return issues


# ── 설계서 전체 ────────────────────────────────────────────────────────

def scene_ranges(starts: Iterable[float], end: float, fps: float) -> list[tuple[int, int]]:
    """장면 시작 시각(초)들 → 빈틈 없는 프레임 범위."""
    frames = [round(s * fps) for s in starts]
    last = round(end * fps)
    out = []
    for i, a in enumerate(frames):
        b = frames[i + 1] if i + 1 < len(frames) else last
        if b - a < 6:
            raise ValueError(f"{i + 1}번째 장면이 너무 짧습니다")
        out.append((a, b))
    return out


def guide() -> str:
    """AI 에게 주는 형식 설명. 표에서 바로 만들어 검사 규칙과 어긋나지 않는다."""
    def rule(k: str, r: tuple) -> str:
        if r[0] == "enum":
            return f"{k}={'|'.join(r[1])}"
        if r[0] == "num" and abs(r[2]) < 1e6:
            return f"{k}({r[1]:g}~{r[2]:g})"
        return f"{k}(글자 {r[1]}자 이하)" if r[0] == "text" else k
    lines = ["요소 종류 (전용 항목):"]
    for typ, d in ELEMENTS.items():
        lines.append(f"- {typ}: {d['desc']}. [{', '.join(rule(k, r) for k, r in d['fields'].items())}]" + (f" 필수: {', '.join(d['req'])}" if d.get("req") else ""))
    lines += [
        "모든 요소 공통: id, type, " + ", ".join(rule(k, r) for k, r in COMMON.items()),
        f"색 이름: {', '.join(COLORS)}",
        "시점은 「자막번호:단어순서」 문자열입니다. 「33:0」=33번 자막 첫 단어가 시작할 때, 「33:2+0.3」=세 번째 단어에서 0.3초 뒤. 프레임 숫자를 쓰지 않습니다.",
        f"enter={{at,kind,dur}} 나타남. kind={'|'.join(ENTERS)}. fall 은 at 에 '닿도록' 떨어지고 나머지는 at 에 시작합니다. slam=크게 와서 박힘, wipe=왼쪽부터 드러남.",
        f"exit={{at,kind,dur}} 사라짐. kind={'|'.join(EXITS)}. 장면이 끝나면 저절로 없어지므로 도중에 뺄 때만 씁니다.",
        f"moves=[{{at, dur(초) 또는 until(시점), to:{{바꿀 값들}}, ease={'|'.join(EASES)}}}] 위치·크기·회전·투명도·색·흐림·value·draw·progress·zoom 등 숫자와 색을 시간에 따라 바꿉니다.",
        f"fx=[{{at,kind,dur,amount}}] 순간 반응. kind={'|'.join(FX)}. idle={'|'.join(IDLES)} 는 계속되는 잔움직임.",
        "묶기: group 을 만들고 다른 요소의 parent 에 그 id 를 적습니다. 붙이기: attach 에 요소 id, dx·dy 에 거리 → 선으로 이어진 이름표가 따라다닙니다(repeat field 에 붙이면 강조 블록에 붙습니다).",
        "camera={zoom,x,y,rotate,moves,fx} 장면 전체를 움직입니다. x,y 는 화면 가운데에 올 위치.",
        "transition=cut|fade|flash 는 이 장면이 시작될 때의 전환.",
        "아이콘 목록: " + ", ".join(icon_names()),
    ]
    return "\n".join(lines)
