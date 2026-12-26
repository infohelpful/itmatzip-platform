/**
 * 모션그래픽도구 설계서 v3 그리기 — 순수 함수. 미리보기(브라우저)와 렌더(Remotion)가 이 파일 하나를 똑같이 쓴다.
 *   agent/engines/motion_graphic_core/src/mg3-core.js  ← 원본
 *   web-ui/tools/motion-graphic/mg3-core.js            ← 바이트 복사본 (test_motion_graphic_scene.py 가 일치 검사)
 *
 * 장면 = 요소(elements) + 움직임(moves). 완성된 장면 틀은 없다. 시점은 Python 이 자막·단어 → 프레임(f)으로 바꿔 넣는다.
 * 좌표는 항상 1920x1080 기준(x, y 는 요소의 가운데)이고 마지막에 실제 해상도로 늘린다.
 * AI 가 쓴 글자는 글자로만 쓰고, 색은 이름이나 #rrggbb 만 받는다 (motion_graphic_scene.py 가 검사).
 */
import { ICONS } from "./mg3-icons.js";

export const W = 1920;
export const H = 1080;
export const FLOOR = 720; // 바닥선
export const SAFE_Y = 864; // 이 아래는 자막 자리
const FONT = "'Pretendard','Malgun Gothic','Apple SD Gothic Neo','Noto Sans KR',sans-serif";
const MONO = "'JetBrains Mono',Consolas,monospace";

export const DEFAULT_PALETTE = {
  bg: "#02040a", bg2: "#10285e", primary: "#4db4ff", second: "#7d8dff", third: "#39d0c4",
  highlight: "#ffc24a", danger: "#ff5a6a", text: "#f2f7ff", sub: "#9db4d6",
};

/* ── 수학 ──────────────────────────────────────────────────────────── */

const clamp = (v, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
function bezier(x1, y1, x2, y2) {
  const c = (a, b, t) => ((1 - 3 * b + 3 * a) * t + (3 * b - 6 * a)) * t * t + 3 * a * t;
  return (x) => {
    if (x <= 0 || x >= 1) return clamp(x);
    let lo = 0;
    let hi = 1;
    for (let i = 0; i < 26; i++) {
      const m = (lo + hi) / 2;
      if (c(x1, x2, m) < x) lo = m;
      else hi = m;
    }
    return c(y1, y2, (lo + hi) / 2);
  };
}
const EASE = {
  out: bezier(0.16, 1, 0.3, 1),
  inOut: bezier(0.65, 0, 0.35, 1),
  back: bezier(0.34, 1.45, 0.64, 1),
  in: (t) => t * t,
  linear: (t) => t,
};
export const EASES = Object.keys(EASE);
/** f 가 a→b 로 갈 때 x→y */
const L = (f, a, b, x = 0, y = 1, e = EASE.out) => x + (y - x) * e(clamp((f - a) / Math.max(b - a, 0.01)));
function rand(seed) {
  let n = 2166136261;
  const s = String(seed);
  for (let i = 0; i < s.length; i++) n = Math.imul(n ^ s.charCodeAt(i), 16777619);
  n = Math.imul(n ^ (n >>> 15), 2246822507);
  n = Math.imul(n ^ (n >>> 13), 3266489909);
  return ((n ^ (n >>> 16)) >>> 0) / 4294967296;
}

/* ── 색 ────────────────────────────────────────────────────────────── */

const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const hex = (c) => `#${c.map((v) => clamp(Math.round(v), 0, 255).toString(16).padStart(2, "0")).join("")}`;
const mix = (a, b, k) => {
  const x = rgb(a);
  const y = rgb(b);
  return hex(x.map((v, i) => v + (y[i] - v) * k));
};
const rgba = (c, o) => `rgba(${rgb(c).join(",")},${Math.round(clamp(o) * 1000) / 1000})`;
const luma = (c) => rgb(c).reduce((s, v, i) => s + v * [0.299, 0.587, 0.114][i], 0) / 255;
const COLOR_RE = /^#[0-9a-f]{6}$/i;

function paletteOf(design) {
  const p = { ...DEFAULT_PALETTE };
  const own = design.style && typeof design.style === "object" ? design.style.palette || {} : {};
  for (const k of Object.keys(p)) if (COLOR_RE.test(own[k] || "")) p[k] = own[k].toLowerCase();
  return p;
}
const colorOf = (c, name, fallback) => (COLOR_RE.test(name || "") ? name : c.pal[name] || c.pal[fallback] || fallback);

const isLight = (c) => luma(c.pal.bg) > 0.45;
/** 아직 안 찬 칸·빈 막대 색: 배경과 구분은 되지만 눈에 띄지 않게 */
const emptyTone = (c) => mix(mix(c.pal.bg, c.pal.bg2, 0.6), c.pal.text, isLight(c) ? 0.12 : 0.04);

/* ── 노드 ──────────────────────────────────────────────────────────── */

const h = (t, s, c, a) => {
  const node = { t, s: s || {} };
  if (a) node.a = a;
  if (c !== undefined && c !== null && c !== "") node.c = Array.isArray(c) ? c.filter(Boolean) : String(c);
  return node;
};
const box = (x, y, w, hh, extra) => ({ position: "absolute", left: x, top: y, width: w, height: hh, ...extra });
const FILL = { position: "absolute", left: 0, top: 0, width: W, height: H };
const svg = (children, s, view) => h("svg", { ...FILL, overflow: "visible", ...s }, children, { width: s?.width || W, height: s?.height || H, viewBox: view || `0 0 ${W} ${H}` });
const img = (name, s) => (name ? h("img", s, null, { src: { asset: name } }) : null);
const font = (size, weight, extra) => ({ fontFamily: FONT, fontSize: size, fontWeight: weight, whiteSpace: "nowrap", lineHeight: 1.2, ...extra });
/** (x, y) 를 가운데로 하는 자리. 폭을 몰라도 가운데 정렬된다. */
const at = (x, y, align) => ({
  position: "absolute", left: x, top: y,
  transform: `translate(${align === "left" ? 0 : align === "right" ? -100 : -50}%, -50%)`,
});
const metal = (c) => `linear-gradient(180deg,${mix(c, "#ffffff", 0.78)} 10%,${c} 55%,${mix(c, "#7a2c00", 0.28)})`;
const clipText = (background) => ({ backgroundImage: background, WebkitBackgroundClip: "text", backgroundClip: "text", color: "transparent" });

export function formatNumber(v, el = {}) {
  const d = clamp(Math.round(el.decimals || 0), 0, 3);
  const n = Math.abs(v).toFixed(d);
  const [a, b] = n.split(".");
  const whole = el.plain || a.length < 4 ? a : a.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${v < 0 && Number(n) !== 0 ? "-" : ""}${whole}${b ? `.${b}` : ""}`;
}

/* ── 요소의 지금 상태: 처음 값 + 움직임 ───────────────────────────────── */

const BASE = { x: 960, y: 540, scale: 1, rotate: 0, rotateY: 0, opacity: 1, blur: 0, bright: 1, gray: 0, glow: 1, tint: 0, draw: 1, progress: 1, lift: 0, zoom: 1, focusX: 50, focusY: 50 };

export function stateAt(el, f) {
  const s = { ...BASE, ...el };
  for (const m of el.moves || []) {
    if (f < m.f) continue;
    const t = clamp((f - m.f) / Math.max(m.dur || 0, 0.01));
    const k = (EASE[m.ease] || EASE.inOut)(t);
    for (const [key, to] of Object.entries(m.to || {})) {
      const from = s[key];
      if (typeof to === "number") {
        const a = typeof from === "number" ? from : 0;
        // 몇백 배 넘게 바뀌는 수는 일정한 '배율'로 올려야 눈에 보인다
        const ratio = key === "value" && a > 0 && to > 0 && Math.max(a / to, to / a) > 200;
        s[key] = t >= 1 ? to : ratio ? a * Math.pow(to / a, k) : a + (to - a) * k;
      } else if (key === "color" || key === "glowColor") {
        s[key] = t >= 1 ? to : { from, to, k };
      } else if (t > 0) s[key] = to;
    }
  }
  return s;
}

function stateColor(c, v, fallback) {
  if (v && typeof v === "object") return mix(stateColor(c, v.from, fallback), stateColor(c, v.to, fallback), clamp(v.k));
  return colorOf(c, v, fallback);
}

/** 등장·퇴장·흔들림을 합친 겉모습 */
function presence(el, f, scene, rate = 1) {
  const beat = f * rate; // 30fps 로 센 시각: 흔들림 빠르기가 영상 fps 에 따라 달라지지 않게
  const enter = el.enter || {};
  const a = enter.f ?? scene.from;
  if (f < a) return null;
  const d = Math.max(1, enter.dur || 12);
  let [x, y, k, o, blur, clip] = [0, 0, 1, 1, 0, null];
  const p = L(f, a, a + d);
  const quick = L(f, a, a + Math.min(d, 7), 0, 1, EASE.out);
  switch (enter.kind) {
    case "none": break;
    case "rise": [y, o] = [70 * (1 - p), quick]; break;
    case "drop": [y, o] = [-330 * (1 - EASE.back(clamp((f - a) / d))), quick]; break;
    case "fall": [y, o] = [-620 * (1 - EASE.in(clamp((f - a) / d))), 1]; break;
    case "left": [x, o] = [-160 * (1 - p), quick]; break;
    case "right": [x, o] = [160 * (1 - p), quick]; break;
    case "grow": [k, o] = [0.55 + 0.45 * EASE.back(clamp((f - a) / d)), quick]; break;
    case "slam": [k, o, blur] = [1.55 - 0.55 * p, L(f, a, a + 5), 9 * (1 - L(f, a, a + 7))]; break;
    case "settle": k = 1.25 - 0.25 * p; break;
    case "wipe": clip = `inset(-20% ${(1 - EASE.inOut(clamp((f - a) / d))) * 100}% -20% 0)`; break;
    default: o = quick;
  }
  if (el.exit) {
    const b = el.exit.f;
    const e = Math.max(1, el.exit.dur || 8);
    if (f >= b + e || (el.exit.kind === "none" && f >= b)) return null;
    const q = clamp((f - b) / e);
    if (q > 0) {
      o *= 1 - q;
      if (el.exit.kind === "rise") y -= 90 * q * q;
      if (el.exit.kind === "drop") y += 90 * q * q;
      if (el.exit.kind === "left") x -= 220 * q * q;
      if (el.exit.kind === "right") x += 220 * q * q;
      if (el.exit.kind === "shrink") k *= 1 - 0.5 * q;
    }
  }
  for (const e of el.fx || []) {
    const t = (f - e.f) / Math.max(1, e.dur || 14);
    if (t < 0 || t > 1) continue;
    const amt = e.amount || 1;
    if (e.kind === "shake") {
      x += Math.sin(beat * 2.4) * 10 * amt * (1 - EASE.out(t));
      y += Math.cos(beat * 3.1) * 3 * amt * (1 - EASE.out(t));
    } else if (e.kind === "press") y += 9 * amt * Math.sin(Math.min(1, t * 2.4) * Math.PI * 0.5) * (1 - t * 0.65);
    else if (e.kind === "pulse") k *= 1 + 0.09 * amt * Math.sin(t * Math.PI);
    else if (e.kind === "flicker") o *= beat % 4 < 2 ? 1 : 0.35;
  }
  if (el.idle === "float") y += Math.sin(((f - a) * rate) / 22) * 7;
  if (el.idle === "pulse") k *= 1 + 0.018 * Math.sin(((f - a) * rate) / 9);
  if (el.idle === "sway") x += Math.sin(((f - a) * rate) / 26) * 9;
  return { x, y, k, o, blur, clip, a };
}

/** 가운데 (cx, cy) 를 기준으로 크기·기울임·흐림을 먹인 투명 판 */
function wrap(p, s, cx, cy, children, extra) {
  const k = p.k * s.scale;
  const filter = [
    p.blur + s.blur > 0.05 ? `blur(${p.blur + s.blur}px)` : "",
    s.bright !== 1 ? `brightness(${Math.max(0, s.bright)})` : "",
    s.gray > 0 ? `grayscale(${clamp(s.gray)})` : "",
  ].filter(Boolean).join(" ");
  const turn = s.rotateY ? `perspective(1500px) rotateY(${s.rotateY}deg)` : "";
  const style = { ...FILL, opacity: clamp(p.o * s.opacity), transformOrigin: `${cx}px ${cy}px`, ...extra };
  if (p.x || p.y || k !== 1 || s.rotate || turn) style.transform = `translate(${p.x}px, ${p.y}px) ${turn} rotate(${s.rotate}deg) scale(${k})`;
  if (filter) style.filter = filter;
  if (p.clip) style.clipPath = p.clip;
  return h("div", style, children);
}

/* ── 배경과 조명 ───────────────────────────────────────────────────── */

function motif(c, kind, glow) {
  const f = c.t;
  const inks = [c.pal.primary, c.pal.second, c.pal.third];
  const n = { chips: 15, shapes: 16, rings: 5, dots: 70 }[kind] || 0;
  if (kind === "grid") {
    const lines = [];
    for (let i = 0; i <= 24; i++) lines.push(h("path", {}, null, { d: `M${i * 80} 0V${H}`, stroke: c.pal.primary, "stroke-width": 1, opacity: 0.35 }));
    for (let i = 0; i <= 13; i++) lines.push(h("path", {}, null, { d: `M0 ${i * 80 + ((f * 0.4) % 80)}H${W}`, stroke: c.pal.primary, "stroke-width": 1, opacity: 0.35 }));
    return svg(lines, { opacity: 0.22 * glow + 0.02 });
  }
  if (kind === "lines") {
    return svg(Array.from({ length: 9 }, (_, i) => {
      const y = 90 + i * 84;
      const x = ((rand(`l${i}`) * W + f * (2 + rand(`v${i}`) * 3)) % (W + 500)) - 400;
      return h("path", {}, null, { d: `M${x} ${y}h${160 + rand(`w${i}`) * 260}`, stroke: inks[i % 3], "stroke-width": 3, "stroke-linecap": "round", opacity: 0.6 });
    }), { opacity: 0.25 * glow + 0.02 });
  }
  if (!n) return null;
  return svg(Array.from({ length: n }, (_, i) => {
    const x = rand(`x${i}`) * W;
    const y = rand(`y${i}`) * 760 + Math.sin(f / 50 + i) * 16;
    const z = 44 + rand(`z${i}`) * 62;
    const ink = inks[i % 3];
    if (kind === "dots") return h("circle", {}, null, { cx: x, cy: y, r: 1.5 + rand(`r${i}`) * 3, fill: ink, opacity: 0.4 + 0.6 * Math.abs(Math.sin(f / 34 + i)) });
    if (kind === "rings") return h("circle", {}, null, { cx: W / 2, cy: 460, r: 130 + ((i * 150 + f * 0.7) % 750), fill: "none", stroke: ink, "stroke-width": 2, opacity: 1 - ((i * 150 + f * 0.7) % 750) / 750 });
    const turn = `translate(${x},${y}) rotate(${(rand(`t${i}`) - 0.5) * 50 + f * 0.12 * (i % 2 ? 1 : -1)})`;
    const g = { transform: turn, fill: "none", stroke: ink, "stroke-width": 3 };
    if (kind === "shapes") {
      const q = z * 0.42;
      const d = [`M${-q} ${-q}L${q} ${q}M${q} ${-q}L${-q} ${q}`, `M0 ${-q}L${q} ${q}H${-q}Z`, `M${-q} ${-q}H${q}V${q}H${-q}Z`][i % 4];
      return h("g", {}, [d ? h("path", {}, null, { d }) : h("circle", {}, null, { cx: 0, cy: 0, r: q })], g);
    }
    return h("g", {}, [
      h("rect", {}, null, { x: -z / 2, y: -z / 2, width: z, height: z, rx: 6 }),
      ...[-0.28, 0, 0.28].map((k) => h("path", {}, null, { d: `M${z * k} ${-z / 2}v${-z * 0.2} M${z * k} ${z / 2}v${z * 0.2}` })),
    ], g);
  }), { opacity: 0.16 * glow + 0.03 });
}

function stage(c, s) {
  const { bg, bg2, primary } = c.pal;
  const g = clamp(s.glow);
  const light = luma(bg) > 0.45;
  const deep = mix(bg, bg2, 0.42);
  const floorTop = mix(bg2, primary, light ? 0.05 : 0.1);
  return h("div", { ...FILL, background: bg }, [
    h("div", { ...FILL, opacity: 0.35 + 0.65 * g, backgroundImage: `radial-gradient(ellipse 62% 58% at 50% 42%, ${bg2} 0%, ${deep} 45%, ${mix(bg, bg2, 0.06)} 85%)` }),
    s.tint > 0 ? h("div", { ...FILL, backgroundImage: `radial-gradient(ellipse 50% 50% at 50% 50%, ${rgba(mix(stateColor(c, s.color, "danger"), "#aa0022", 0.35), 0.36 * s.tint)}, transparent 75%)` }) : null,
    motif(c, s.motif, g),
    s.floor === false ? null : h("div", box(0, FLOOR, W, H - FLOOR, { opacity: 0.25 + 0.75 * g, backgroundImage: `linear-gradient(180deg,${floorTop} 0%,${mix(bg, bg2, 0.25)} 32%,${bg} 80%)` })),
    s.floor === false ? null : h("div", box(120, FLOOR, W - 240, 3, { opacity: 0.75 * g, backgroundImage: `linear-gradient(90deg,transparent,${primary},transparent)`, boxShadow: `0 0 26px 5px ${rgba(primary, 0.55)}` })),
  ]);
}

function light(c, s) {
  const col = stateColor(c, s.color, "text");
  const tone = s.color ? col : mix(c.pal.primary, "#ffffff", 0.45);
  if (s.look === "glow") {
    const r = (s.w || 900) / 2;
    return h("div", box(s.x - r, s.y - r, r * 2, r * 2, { backgroundImage: `radial-gradient(circle,${rgba(tone, 0.5)},transparent 68%)` }));
  }
  const w = s.w || 960;
  return h("div", box(s.x - w / 2, -60, w, FLOOR + 100, {
    backgroundImage: `linear-gradient(180deg,${rgba(tone, 0.55)},${rgba(tone, 0.06)} 85%,transparent)`,
    clipPath: "polygon(44% 0,56% 0,94% 100%,6% 100%)", filter: "blur(10px)", mixBlendMode: luma(c.pal.bg) > 0.45 ? "normal" : "screen",
  }));
}

/* ── 사진 · 영상 · 제품컷 ──────────────────────────────────────────── */

/** 자료가 아직 없을 때: 빈칸이 아니라 '무엇이 들어갈 자리인지' 보여 준다 (완성본에는 남지 않아야 한다) */
function placeholder(c, s, x, y, w, hh) {
  return h("div", box(x, y, w, hh, {
    borderRadius: 18, border: `3px dashed ${rgba(c.pal.primary, 0.7)}`, background: rgba(c.pal.bg2, 0.6), boxSizing: "border-box",
    display: "flex", alignItems: "center", justifyContent: "center", ...font(34, 700, { color: c.pal.sub, whiteSpace: "normal", textAlign: "center", padding: 24 }),
  }), `자료 필요: ${s.need || "사진"}`);
}

function media(c, s, el, style) {
  if (el.type === "video") return h("video", style, null, { src: { asset: s.asset }, startFrame: Math.round(el.enter?.f ?? c.scene.from) });
  return img(s.asset, style);
}

function photo(c, s, el, p) {
  const full = s.fit === "full" || s.fit === "whole";
  const [w, hh] = full ? [W, H] : [s.w || 760, s.h || 480];
  const [x, y] = full ? [0, 0] : [s.x - w / 2, s.y - hh / 2];
  if (!s.asset) return full ? h("div", { ...FILL, background: c.pal.bg }, [placeholder(c, s, 360, 200, 1200, 560)]) : placeholder(c, s, x, y, w, hh);
  const end = el.exit?.f ?? c.scene.from + c.scene.durationInFrames;
  // 움직임이 따로 없으면 아주 천천히 밀고 들어가 화면이 멈춰 보이지 않게 한다
  const own = (el.moves || []).some((m) => "zoom" in (m.to || {}));
  const zoom = own ? s.zoom : s.zoom * L(c.f, p.a, end, 1.02, 1.12, EASE.linear);
  const inner = {
    position: "absolute", left: 0, top: 0, width: w, height: hh, objectFit: s.fit === "whole" || s.fit === "contain" ? "contain" : "cover",
    objectPosition: `${s.focusX}% ${s.focusY}%`, transform: `scale(${zoom})`,
    ...(s.gray > 0 || s.bright !== 1 ? { filter: `grayscale(${clamp(s.gray)}) brightness(${Math.max(0, s.bright)})` } : {}),
  };
  if (!full) {
    const edge = stateColor(c, s.color, "primary");
    return h("div", box(x, y, w, hh, {
      borderRadius: 20, overflow: "hidden", boxSizing: "border-box", border: `3px solid ${rgba(edge, 0.66)}`, boxShadow: `0 0 46px ${rgba(edge, 0.34)}`,
      backgroundImage: `radial-gradient(circle at 50% 40%,${mix(c.pal.bg2, c.pal.primary, 0.08)},${c.pal.bg})`,
    }), [media(c, s, el, inner)]);
  }
  return h("div", { ...FILL, background: "#000", overflow: "hidden" }, [
    s.fit === "whole" ? img(el.type === "video" ? null : s.asset, { ...FILL, objectFit: "cover", filter: "blur(46px) brightness(0.42)", transform: "scale(1.15)" }) : null,
    media(c, s, el, inner),
    h("div", { ...FILL, boxShadow: "inset 0 0 260px 40px rgba(0,0,0,.72)" }),
    h("div", { ...FILL, background: "#cfe6ff", opacity: L(c.f, p.a, p.a + 5, 0.35, 0) }),
  ]);
}

function product(c, s, p) {
  const w = s.w || 820;
  const hh = w / (s.ar || 1.6);
  const x = s.x - w / 2;
  const up = Math.max(0, s.lift - p.y);
  const top = FLOOR - hh - 4 - up;
  const glow = stateColor(c, s.glowColor, "primary");
  if (!s.asset) return placeholder(c, s, x, top, w, hh);
  const filter = `grayscale(${clamp(s.gray)}) brightness(${Math.max(0, s.bright)})`;
  const turn = `perspective(1500px) rotateY(${s.rotateY}deg) rotate(${s.rotate}deg)`;
  return h("div", { ...FILL, opacity: clamp(p.o * s.opacity) }, [
    h("img", box(x, FLOOR + 6 + up * 0.75, w, hh, {
      transform: `${turn} scaleY(-1)`, opacity: 0.24 * Math.max(0, 1 - up / 260), WebkitMaskImage: "linear-gradient(0deg,#000,transparent 65%)", maskImage: "linear-gradient(0deg,#000,transparent 65%)", filter: `${filter} blur(2px)`,
    }), null, { src: { asset: s.asset } }),
    h("img", box(x + p.x, top, w, hh, {
      transform: `${turn} scale(${s.scale * p.k})`, transformOrigin: "50% 100%",
      filter: `${filter}${s.glow > 0 ? ` drop-shadow(0 0 26px ${rgba(glow, 0.9 * s.glow)})` : ""}${p.blur ? ` blur(${p.blur}px)` : ""}`,
    }), null, { src: { asset: s.asset } }),
  ]);
}

/* ── 글자 ──────────────────────────────────────────────────────────── */

function title(c, s, el, p) {
  const size = s.size || 66;
  const lift = L(c.f, p.a, p.a + 14, 72, 0);
  return h("div", { position: "absolute", left: 0, top: s.y, width: W, transform: "translateY(-50%)", textAlign: "center" }, [
    s.kicker ? h("div", { fontFamily: MONO, fontSize: 23, fontWeight: 700, letterSpacing: 9, color: c.pal.sub, lineHeight: 1.3 }, s.kicker) : null,
    h("div", { overflow: "hidden", padding: "4px 0 12px" }, [
      h("div", font(size, 900, { transform: `translateY(${lift}px)`, letterSpacing: -1.5, ...clipText(luma(c.pal.bg) > 0.45 ? `linear-gradient(180deg,${c.pal.text} 35%,${mix(c.pal.text, c.pal.primary, 0.5)})` : `linear-gradient(180deg,#ffffff 35%,${mix(c.pal.primary, "#ffffff", 0.38)})`) }), s.text),
    ]),
  ]);
}

function label(c, s) {
  const col = stateColor(c, s.color, "primary");
  const dark = isLight(c) ? mix(c.pal.bg2, "#ffffff", 0.6) : mix(c.pal.bg, "#000000", 0.2);
  return h("div", { ...at(s.x, s.y, s.align), ...font(s.size || 32, 700, { color: luma(dark) > 0.5 ? c.pal.text : "#f2f7ff" }), padding: "9px 24px", borderRadius: 30, background: rgba(dark, 0.9), border: `2px solid ${rgba(col, 0.55)}`, boxShadow: `0 0 18px ${rgba(col, 0.28)}` }, s.text);
}

function text(c, s) {
  const col = stateColor(c, s.color, "text");
  const size = s.size || 60;
  const plain = { color: col, textShadow: luma(c.pal.bg) > 0.45 ? "none" : "0 2px 14px #000,0 0 4px #000" };
  return h("div", { ...at(s.x, s.y, s.align) }, [
    h("div", font(size, 900, { letterSpacing: -size * 0.02, lineHeight: 1.08, textAlign: s.align || "center", ...(s.look === "metal" ? { ...clipText(metal(col)), filter: `drop-shadow(0 6px 26px ${rgba(col, 0.4)})` } : plain) }), s.text),
  ]);
}

function number(c, s, el) {
  const col = stateColor(c, s.color, "highlight");
  const size = s.size || 170;
  return h("div", { ...at(s.x, s.y, s.align) }, [
    h("div", font(size, 900, { letterSpacing: -size * 0.025, lineHeight: 1.08, fontVariantNumeric: (el.moves || []).some((m) => "value" in (m.to || {})) ? "tabular-nums" : "normal", whiteSpace: "pre", ...clipText(metal(col)), filter: `drop-shadow(0 6px 26px ${rgba(col, 0.4)})` }),
      `${s.prefix || ""}${formatNumber(s.value || 0, s)}${s.suffix || ""}`),
  ]);
}

function stamp(c, s) {
  const col = stateColor(c, s.color, "text");
  const size = s.size || 104;
  return h("div", { ...at(s.x, s.y) }, [
    h("div", font(size, 900, { color: col, padding: `${size * 0.04}px ${size * 0.5}px ${size * 0.1}px`, border: `7px solid ${col}`, borderRadius: 16, textShadow: "0 0 30px #000", background: rgba("#000000", 0.18) }), s.text),
  ]);
}

/* ── 도형 · 아이콘 ─────────────────────────────────────────────────── */

const stroke = (d, col, w, draw, extra) => h("path", { filter: `drop-shadow(0 0 9px ${rgba(col, 0.6)})` }, null, {
  d, fill: "none", stroke: col, "stroke-width": w, "stroke-linecap": "round", "stroke-linejoin": "round",
  ...(draw < 1 ? { pathLength: 1, "stroke-dasharray": `${Math.max(draw, 0.0001)} 2` } : {}), ...extra,
});

function shape(c, s, p) {
  const col = stateColor(c, s.color, "primary");
  const w = s.w || 200;
  const hh = s.h || w;
  const [x, y] = [s.x, s.y];
  const sw = s.thick || 6;
  const d = clamp(s.draw);
  const wipe = d < 1 ? { clipPath: `inset(-40px ${(100 - d * 100).toFixed(2)}% -40px -40px)` } : {};
  if (s.look === "rect" && s.thick) { // 테두리만: 안에 넣은 아이콘이 가려지지 않는다
    const r = Math.min(s.radius ?? 16, w / 2, hh / 2);
    const arc = (dx, dy) => `a${r} ${r} 0 0 1 ${dx} ${dy}`;
    return d <= 0.001 ? null : svg([stroke(`M${x - w / 2 + r} ${y - hh / 2}h${w - 2 * r}${arc(r, r)}v${hh - 2 * r}${arc(-r, r)}h${-(w - 2 * r)}${arc(-r, -r)}v${-(hh - 2 * r)}${arc(r, -r)}`, col, sw, d)]);
  }
  switch (s.look === "circle" && s.thick ? "ring" : s.look) {
    case "circle": return svg([h("ellipse", { filter: `drop-shadow(0 0 16px ${rgba(col, 0.5)})` }, null, { cx: x, cy: y, rx: w / 2, ry: hh / 2, fill: col })]);
    case "ring": return svg([stroke(`M${x} ${y - hh / 2}a${w / 2} ${hh / 2} 0 1 1 -0.01 0`, col, sw, d)]);
    case "ripple": return svg([0, 1, 2].map((i) => {
      const k = L(c.f, p.a + i * 4, p.a + i * 4 + 24);
      const r = 80 + (w / 2 - 80) * k;
      return h("circle", {}, null, { cx: x, cy: y, r, fill: "none", stroke: col, "stroke-width": 3, opacity: 0.75 * (1 - k) });
    }));
    case "cross": return svg([h("path", { filter: `drop-shadow(0 0 16px ${rgba(col, 0.8)})` }, null, { d: `M${x - w / 2} ${y - w / 2}l${w} ${w}M${x + w / 2} ${y - w / 2}l${-w} ${w}`, stroke: col, "stroke-width": s.thick || w * 0.25, "stroke-linecap": "round" })]);
    case "check": return svg([stroke(`M${x - w / 2} ${y}l${w * 0.35} ${w * 0.35}l${w * 0.65} ${-w * 0.75}`, col, s.thick || w * 0.2, d)]);
    case "line": return svg([stroke(`M${x} ${y}L${s.x2 ?? x + w} ${s.y2 ?? y}`, col, sw, d)]);
    case "arrow": {
      const [x2, y2] = [s.x2 ?? x + w, s.y2 ?? y];
      const [ex, ey] = [x + (x2 - x) * d, y + (y2 - y) * d];
      const a = Math.atan2(y2 - y, x2 - x);
      const n = sw * 3.4;
      const wing = [0.75, -0.75].map((q) => `M${ex} ${ey}L${ex - n * Math.cos(a + q)} ${ey - n * Math.sin(a + q)}`).join("");
      return d <= 0.01 ? null : svg([stroke(`M${x} ${y}L${ex} ${ey}${wing}`, col, sw, 1)]);
    }
    case "chevrons": { // 위로 흐르는 갈매기 무늬 (dir: up | down)
      const span = hh || 570;
      const up = s.dir === "down" ? -1 : 1;
      return svg(Array.from({ length: 6 }, (_, i) => {
        const v = (c.t * 9 + (i * span) / 6) % span;
        const cy = y + up * (span / 2 - v);
        return h("path", {}, null, { d: `M${x - 52} ${cy}l52 ${-44 * up}l52 ${44 * up}`, fill: "none", stroke: col, "stroke-width": 13, "stroke-linecap": "round", "stroke-linejoin": "round", opacity: Math.sin((v / span) * Math.PI) * 0.85 });
      }));
    }
    case "spotlight": return h("div", box(x - w / 2, y - hh / 2, w, hh, { borderRadius: 16, border: `4px solid ${col}`, boxSizing: "border-box", boxShadow: `0 0 0 4000px rgba(0,0,0,.55), 0 0 34px ${rgba(col, 0.6)}` }));
    default: return h("div", box(x - w / 2, y - hh / 2, w, hh, { borderRadius: s.radius ?? 16, background: col, boxShadow: `0 0 24px ${rgba(col, 0.35)}`, ...wipe }));
  }
}

function glyph(name, col, x, y, size, width = 2, draw = 1) {
  const parts = ICONS[name] || ICONS.box;
  return h("svg", box(x - size / 2, y - size / 2, size, size, { overflow: "visible" }), parts.map(([t, a]) => h(t, {}, null, draw < 1 ? { ...a, pathLength: 1, "stroke-dasharray": `${Math.max(draw, 0.0001)} 2` } : a)), {
    width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: col, "stroke-width": width, "stroke-linecap": "round", "stroke-linejoin": "round",
  });
}

function icon(c, s) {
  const col = stateColor(c, s.color, "primary");
  const size = s.size || 160;
  return h("div", { ...FILL, filter: `drop-shadow(0 0 ${size * 0.1}px ${rgba(col, 0.5 * s.glow)})` }, [glyph(s.icon, col, s.x, s.y, size, 1.8, clamp(s.draw))]);
}

/* ── 수치 ──────────────────────────────────────────────────────────── */

function gauge(c, s) {
  const col = stateColor(c, s.color, "primary");
  const max = s.max || 100;
  const k = clamp((s.value || 0) / max);
  const off = emptyTone(c);
  const shown = s.show ? `${formatNumber(s.value || 0, s)}${s.suffix || ""}` : "";
  if (s.look === "ring") {
    const r = (s.w || 320) / 2 - 16;
    const d = `M${s.x} ${s.y - r}a${r} ${r} 0 1 1 -0.01 0`;
    return h("div", FILL, [
      svg([h("path", {}, null, { d, fill: "none", stroke: off, "stroke-width": 30 }), k > 0.001 ? stroke(d, col, 30, k) : null]),
      h("div", { ...at(s.x, s.y), textAlign: "center" }, [
        shown ? h("div", font(r * 0.5, 900, { color: c.pal.text }), shown) : null,
        s.label ? h("div", font(r * 0.2 + 8, 700, { color: c.pal.sub }), s.label) : null,
      ]),
    ]);
  }
  const w = s.w || 680;
  const hh = s.h || 44;
  const x = s.x - w / 2;
  const cells = clamp(Math.round(s.cells || 20), 4, 40);
  const cw = (w + 7) / cells;
  return h("div", FILL, [
    s.label ? h("div", { ...at(x - 22, s.y, "right"), ...font(30, 700, { color: c.pal.text }) }, s.label) : null,
    ...(s.look === "bar"
      ? [h("div", box(x, s.y - hh / 2, w, hh, { background: off, borderRadius: hh / 2 })), h("div", box(x, s.y - hh / 2, Math.max(k * w, k > 0 ? hh * 0.4 : 0), hh, { background: col, borderRadius: hh / 2, boxShadow: `0 0 18px ${rgba(col, 0.6)}` }))]
      : Array.from({ length: cells }, (_, i) => {
        const on = i < Math.round(k * cells);
        return h("div", box(x + i * cw, s.y - hh / 2, cw - 7, hh, { borderRadius: 4, background: on ? col : off, boxShadow: on ? `0 0 14px ${rgba(col, 0.6)}` : "none" }));
      })),
    shown ? h("div", { ...at(x + w + 22, s.y, "left"), ...font(38, 900, { color: col }) }, shown) : null,
  ]);
}

/** 막대 비교: 길이는 항상 실제 비율 그대로 (Q3) */
function bars(c, s) {
  const items = s.items || [];
  const w = s.w || 1100;
  const hh = s.h || 400;
  const max = Math.max(...items.map((i) => Math.abs(i.value) || 0), 1e-9);
  const n = items.length || 1;
  const nodes = [];
  items.forEach((it, i) => {
    const col = colorOf(c, it.color, i === n - 1 ? "highlight" : "primary");
    const grown = EASE.out(clamp(s.progress * (1 + (n - 1) * 0.6) - i * 0.6));
    const k = (Math.abs(it.value) / max) * grown;
    // 0.5 를 1 로 보이지 않게 소수 자리를 값에 맞춘다
    const decimals = it.decimals ?? [0, 1, 2].find((d) => Math.abs(it.value - Number((+it.value).toFixed(d))) < 1e-9) ?? 2;
    const val = `${formatNumber(it.value, { ...it, decimals })}${it.unit || s.suffix || ""}`;
    if (s.look === "rows") {
      const row = hh / n;
      const y = s.y - hh / 2 + row * (i + 0.5);
      const len = Math.max(3, k * (w - 460));
      nodes.push(h("div", { ...at(s.x - w / 2 + 220, y, "right"), ...font(32, 700, { color: c.pal.text }) }, it.label));
      nodes.push(h("div", box(s.x - w / 2 + 240, y - row * 0.28, len, row * 0.56, { background: `linear-gradient(90deg,${mix(col, c.pal.bg, 0.35)},${col})`, borderRadius: 8, boxShadow: `0 0 20px ${rgba(col, 0.4)}` })));
      nodes.push(h("div", { ...at(s.x - w / 2 + 240 + len + 18, y, "left"), ...font(40, 900, { color: col }), opacity: clamp(grown * 4) }, val));
    } else {
      const col1 = w / n;
      const x = s.x - w / 2 + col1 * (i + 0.5);
      const base = s.y + hh / 2 - 46;
      const len = Math.max(3, k * (hh - 120));
      const bw = Math.min(col1 * 0.56, 190);
      nodes.push(h("div", box(x - bw / 2, base - len, bw, len, { background: `linear-gradient(180deg,${col},${mix(col, c.pal.bg, 0.5)})`, borderRadius: "10px 10px 3px 3px", boxShadow: `0 0 24px ${rgba(col, 0.4)}` })));
      nodes.push(h("div", { ...at(x, base - len - 34), ...font(40, 900, { color: col }), opacity: clamp(grown * 4) }, val));
      nodes.push(h("div", { ...at(x, base + 28), ...font(30, 700, { color: c.pal.text }) }, it.label));
    }
  });
  return h("div", FILL, nodes);
}

function graph(c, s) {
  const pts = s.points || [];
  if (pts.length < 2) return null;
  const col = stateColor(c, s.color, "primary");
  const w = s.w || 1100;
  const hh = s.h || 380;
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  const [x0, x1, y1] = [Math.min(...xs), Math.max(...xs), Math.max(...ys)];
  const y0 = Math.min(0, ...ys);
  const px = (v) => s.x - w / 2 + ((v - x0) / (x1 - x0 || 1)) * w;
  const py = (v) => s.y + hh / 2 - ((v - y0) / (y1 - y0 || 1)) * hh;
  const line = pts.map((p, i) => `${i ? "L" : "M"}${px(p[0])} ${py(p[1])}`).join("");
  const k = clamp(s.draw);
  const pos = k * (pts.length - 1);
  const i = Math.min(pts.length - 2, Math.floor(pos));
  const q = [0, 1].map((n) => pts[i][n] + (pts[i + 1][n] - pts[i][n]) * (pos - i));
  // 선이 점 간격대로 그려지도록 지나온 점까지만 잇는다
  const drawn = pts.slice(0, i + 1).map((p, n) => `${n ? "L" : "M"}${px(p[0])} ${py(p[1])}`).join("") + `L${px(q[0])} ${py(q[1])}`;
  return h("div", FILL, [
    svg([
      h("path", {}, null, { d: `M${s.x - w / 2} ${s.y + hh / 2}h${w}`, stroke: rgba(c.pal.sub, 0.5), "stroke-width": 2 }),
      h("path", {}, null, { d: line, fill: "none", stroke: rgba(c.pal.sub, 0.18), "stroke-width": 3 }),
      k > 0 ? h("path", {}, null, { d: `${drawn}V${s.y + hh / 2}H${px(pts[0][0])}Z`, fill: rgba(col, 0.16) }) : null,
      k > 0 ? stroke(drawn, col, 8, 1) : null,
      k > 0 ? h("circle", {}, null, { cx: px(q[0]), cy: py(q[1]), r: 13, fill: c.pal.bg, stroke: col, "stroke-width": 7 }) : null,
    ]),
    ...(s.labels || []).map((t, n, all) => h("div", { ...at(s.x - w / 2 + (w * n) / Math.max(1, all.length - 1), s.y + hh / 2 + 32), ...font(28, 700, { color: c.pal.sub }) }, t)),
  ]);
}

function timeline(c, s) {
  const items = s.items || [];
  const w = s.w || 1000;
  const col = stateColor(c, s.color, "primary");
  const k = clamp(s.progress);
  const n = Math.max(1, items.length - 1);
  const x = s.x - w / 2;
  return h("div", FILL, [
    svg([
      stroke(`M${x} ${s.y}h${Math.max(0.01, w * k)}`, col, 5, 1),
      ...items.map((it, i) => (k >= i / n - 0.01 ? h("circle", {}, null, { cx: x + (w * i) / n, cy: s.y, r: 12, fill: c.pal.bg, stroke: it.strong ? c.pal.highlight : col, "stroke-width": 5 }) : null)),
    ]),
    ...items.map((it, i) => (k >= i / n - 0.01 ? h("div", { ...at(x + (w * i) / n, s.y + 46), ...font(it.strong ? 48 : 34, 900, { color: it.strong ? c.pal.highlight : c.pal.sub }) }, it.label) : null)),
  ]);
}

/* ── 많은 개체 ─────────────────────────────────────────────────────── */

const hash = (i, a, b) => {
  const v = Math.sin(i * a) * b;
  return v - Math.floor(v);
};

/** 블록 들판의 카메라. zoom 0 = 하나에 바짝, 1 = 전부 보임. 지수로 물러나 배율이 고르게 변한다. */
function fieldCamera(p) {
  const NX = p.columns;
  const NZ = Math.ceil(p.count / NX);
  const GX = NX >> 1;
  const GZ = Math.min(NZ - 1, Math.round(NZ * 0.086));
  const far = 330 * Math.max(NX / 512, NZ / 256, 0.02);
  const k = clamp(p.zoom);
  const dist = 3.6 * Math.pow(Math.max(far, 4) / 3.6, k);
  const pitch = 0.42 + 0.2 * k;
  const [cp, sp, F] = [Math.cos(pitch), Math.sin(pitch), 1250];
  const camY = 0.5 + dist * sp;
  const camZ = GZ + 0.5 + (NZ * 0.273 * (dist - 3.6)) / Math.max(far - 3.6, 0.4) - dist * cp;
  const P = (x, y, z) => {
    const dy = y - camY;
    const dz = z - camZ;
    const d = dz * cp - dy * sp;
    return [960 + (x * F) / d, 530 + 20 * k - ((dz * sp + dy * cp) * F) / d, d];
  };
  return { NX, NZ, GX, GZ, F, P, spot: P(0, 0.8, GZ + 0.4) };
}

function drawField(g, p) {
  const { NX, NZ, GX, GZ, F, P } = fieldCamera(p);
  const C = rgb(p.color);
  // 옆면은 더 짙고 진한 색, 윗면은 밝은 색 (같은 색을 어둡게만 하면 탁해진다)
  const deep = C.map((v) => 255 * Math.pow(v / 255, 2.1));
  const top = C.map((v) => 255 * Math.pow(v / 255, 1.35));
  const paint = (c, k, fog) => `rgb(${c.map((v) => Math.min(255, v * k * fog) | 0).join(",")})`;
  const hot = p.hot;
  for (let z = NZ - 1; z >= 0; z--) {
    const fog = Math.min(1, Math.max(0.2, 1.18 - (z / NZ) * 0.8));
    if (P(0, 0, z)[2] < 0.3) continue;
    // 색 글자를 13만 번 만들지 않도록 한 줄에서 쓰는 색을 24단계로 미리 만든다
    const sides = Array.from({ length: 24 }, (_, n) => paint(deep, 0.47 + (0.35 * n) / 23, fog));
    const tops = Array.from({ length: 24 }, (_, n) => paint(top, 0.84 + (0.16 * n) / 23, fog));
    const shine = mix(paintHex(C, 1, fog), "#ffffff", 0.45 * fog);
    for (let i = 0; i < NX; i++) {
      const id = z * NX + i;
      if (id >= p.count) continue;
      const x = i - GX - 0.4;
      const own = i === GX && z === GZ;
      const r = hash(id, 12.9898, 43758.5453);
      const t = hash(id, 78.233, 12543.123);
      const hh = own ? 0.8 : (0.5 + r * r * r * 2.6) * (0.35 + 0.65 * Math.min(1, p.zoom * 1.6 + 0.35));
      const A = P(x, hh, z);
      const B = P(x, hh, z + 0.8);
      const G = P(x, 0, z);
      if (A[2] < 0.25 || B[2] < 0.25) continue;
      const w = (0.8 * F) / A[2];
      if (A[0] > W || A[0] + w < 0 || B[1] > H || G[1] < 0) continue;
      const w2 = (0.8 * F) / B[2];
      g.fillStyle = own ? mix(hot, "#8a3a00", 0.42) : sides[(t * 24) | 0];
      g.fillRect(A[0], A[1], Math.max(w, 0.8), Math.max(G[1] - A[1], 0.8));
      g.fillStyle = own ? mix(hot, "#ffffff", 0.3) : t > 0.93 ? shine : tops[(t * 24) | 0];
      if (w > 5) {
        g.beginPath();
        g.moveTo(A[0], A[1]);
        g.lineTo(A[0] + w, A[1]);
        g.lineTo(B[0] + w2, B[1]);
        g.lineTo(B[0], B[1]);
        g.fill();
      } else g.fillRect(B[0], B[1], Math.max(w, 0.8), Math.max(A[1] - B[1], 0.8));
    }
  }
}
const paintHex = (C, k, fog) => hex(C.map((v) => v * k * fog));

function gridLayout(p) {
  const cols = p.columns;
  const rows = Math.ceil(p.count / cols);
  const cell = Math.min(p.w / cols, p.h / rows);
  return { cols, rows, cell, x0: p.x - (cell * cols) / 2, y0: p.y - (cell * rows) / 2 };
}
function drawGrid(g, p) {
  const { cols, cell, x0, y0 } = gridLayout(p);
  const gap = cell > 6 ? cell * 0.16 : cell > 2 ? 0.6 : 0;
  const lit = Math.round(p.value);
  for (let i = 0; i < p.count; i++) {
    g.fillStyle = i < lit ? p.color : p.off;
    g.fillRect(x0 + (i % cols) * cell, y0 + Math.floor(i / cols) * cell, Math.max(cell - gap, 0.7), Math.max(cell - gap, 0.7));
  }
}

/** 캔버스 노드가 부르는 그리기. 노드에는 이름과 숫자만 들어간다. */
export function drawCanvas(canvas, a) {
  const g = canvas.getContext("2d");
  g.clearRect(0, 0, canvas.width, canvas.height);
  if (a.draw === "field") drawField(g, a.p);
  if (a.draw === "grid") drawGrid(g, a.p);
}

const repeatParams = (c, s) => ({
  count: Math.round(clamp(s.count || 100, 1, 200000)), columns: Math.round(clamp(s.columns || Math.ceil(Math.sqrt((s.count || 100) * 2)), 1, 1000)),
  zoom: clamp(s.zoom), x: s.x, y: s.y, w: s.w || 1200, h: s.h || 520, value: s.value ?? s.count, color: stateColor(c, s.color, "primary"),
  off: emptyTone(c), hot: c.pal.highlight,
});

function repeat(c, s) {
  const p = repeatParams(c, s);
  const canvas = h("canvas", { ...FILL }, null, { width: W, height: H, draw: s.look === "field" ? "field" : "grid", p });
  if (s.look !== "field") return canvas;
  const bg = c.pal.bg;
  return h("div", FILL, [canvas, h("div", { ...FILL, backgroundImage: `linear-gradient(180deg,${mix(bg, c.pal.bg2, 0.1)} 0%,${rgba(mix(bg, c.pal.bg2, 0.1), 0.88)} 26%,transparent 46%,transparent 78%,${rgba(bg, 0.8)})` })]);
}

function wave(c, s) {
  const col = stateColor(c, s.color, "primary");
  const n = clamp(Math.round(s.count || 61), 9, 121);
  const mid = (n - 1) / 2;
  const w = s.w || 1500;
  const step = w / n;
  return svg(Array.from({ length: n }, (_, i) => {
    const e = Math.exp(-Math.pow((i - mid) / (n / 4), 2));
    const grow = clamp(s.progress * 1.6 - (Math.abs(i - mid) / mid) * 0.6);
    const hh = (0.09 + 0.91 * e * Math.abs(Math.sin(c.t * 0.21 + i * 0.75) * Math.cos(c.t * 0.09 + i * 0.31))) * (s.h || 250) * grow;
    return h("rect", {}, null, { x: s.x + (i - mid) * step - step * 0.28, y: s.y - hh / 2, width: step * 0.56, height: hh, rx: step * 0.28, fill: i % 5 ? col : mix(col, "#ffffff", 0.45), opacity: 0.35 + 0.65 * e });
  }));
}

function particles(c, s) {
  const col = stateColor(c, s.color, s.look === "smoke" ? "highlight" : "primary");
  const n = clamp(Math.round(s.count || (s.look === "smoke" ? 16 : 60)), 1, 200);
  return h("div", FILL, Array.from({ length: n }, (_, i) => {
    if (s.look === "smoke") {
      const p = (c.t / 70 + rand(`s${i}`)) % 1;
      return h("div", box(rand(`sx${i}`) * 2100 - 300 + (i % 2 ? 1 : -1) * p * 160, 850 + rand(`sy${i}`) * 160 - p * 260, 560, 420, { borderRadius: "50%", backgroundImage: `radial-gradient(circle,${rgba(mix(col, "#ffffff", 0.45), 0.5)},transparent 66%)`, opacity: 0.75 * Math.sin(p * Math.PI) }));
    }
    const speed = { snow: 1, spark: -2.6, dust: -0.35 }[s.look] ?? -0.35;
    const p = (((c.t * speed) / 200 + rand(`p${i}`)) % 1 + 1) % 1;
    const size = 3 + rand(`z${i}`) * (s.look === "snow" ? 9 : 5);
    return h("div", box(rand(`px${i}`) * W + Math.sin(c.t / 30 + i) * 20, p * H, size, size, { borderRadius: "50%", background: i % 4 ? col : mix(col, "#ffffff", 0.6), opacity: 0.75 * Math.sin(p * Math.PI), boxShadow: `0 0 10px ${rgba(col, 0.7)}` }));
  }));
}

/* ── 물건 모양 ─────────────────────────────────────────────────────── */

function card(c, s) {
  const w = s.w || 530;
  const hh = s.h || 112;
  const lightLook = s.look === "tab" || s.look === "paper" || s.look === "bubble";
  const col = stateColor(c, s.color, "primary");
  const ink = lightLook ? "#182338" : c.pal.text;
  const size = s.size || Math.min(45, hh * 0.4);
  const radius = s.look === "tab" ? "26px 26px 6px 6px" : 22;
  return h("div", box(s.x - w / 2, s.y - hh / 2, w, hh, {
    borderRadius: radius, boxSizing: "border-box", padding: "0 30px", display: "flex", alignItems: "center", gap: 20, justifyContent: s.icon || s.asset || s.look === "tab" ? "flex-start" : "center",
    ...(lightLook ? { backgroundImage: "linear-gradient(180deg,#ffffff,#dfe7f3)", boxShadow: "0 18px 44px rgba(0,0,0,.6)" }
      : { background: rgba(mix(c.pal.bg2, c.pal.bg, 0.35), 0.86), border: `2px solid ${rgba(col, 0.6)}`, boxShadow: `0 0 34px ${rgba(col, 0.28)}` }),
  }), [
    s.asset ? img(s.asset, { width: hh * 0.6, height: hh * 0.6, objectFit: "contain", flexShrink: 0 }) : s.icon ? h("div", { position: "relative", width: hh * 0.55, height: hh * 0.55, flexShrink: 0 }, [glyph(s.icon, lightLook ? mix(luma(col) > 0.72 && luma(c.pal.bg) < 0.6 ? c.pal.bg : col, "#000000", 0.25) : col, hh * 0.275, hh * 0.275, hh * 0.55, 2.2)]) : null,
    h("div", { minWidth: 0 }, [
      h("div", font(size, 900, { color: ink }), s.text),
      s.sub ? h("div", font(size * 0.58, 700, { color: lightLook ? "#6c7a92" : c.pal.sub }), s.sub) : null,
    ]),
    s.look === "tab" ? h("div", font(45, 700, { marginLeft: "auto", color: "#6c7a92" }), "×") : null,
    s.look === "bubble" ? h("div", { position: "absolute", left: 60, bottom: -20, width: 40, height: 40, background: "#dfe7f3", transform: "rotate(45deg)", borderRadius: 6 }) : null,
  ]);
}

function device(c, s, el) {
  const kind = s.look || "phone";
  const line = stateColor(c, s.color, "primary");
  const edge = mix(line, "#ffffff", 0.45);
  const dark = mix(c.pal.bg, c.pal.bg2, 0.35);
  const ratio = { phone: 0.49, tablet: 0.75, laptop: 1.6, monitor: 1.7, tv: 1.5 }[kind] || 1.6;
  const hh = s.h || (kind === "phone" ? 420 : 400);
  const w = hh * ratio;
  const [x, y] = [s.x - w / 2, s.y - hh / 2];
  const pad = { phone: 0.045, tablet: 0.05, laptop: 0.03, monitor: 0.025, tv: 0.07 }[kind] * hh;
  const screenH = kind === "laptop" ? hh * 0.86 : kind === "monitor" ? hh * 0.82 : hh;
  const inner = [x + pad, y + pad, w - pad * 2, screenH - pad * 2];
  const dots = [];
  if (!s.asset && !s.bare && (kind === "phone" || kind === "tablet")) { // bare: 화면 위에 다른 요소를 얹었다
    const cols = kind === "phone" ? 3 : 5;
    const z = inner[2] / (cols * 1.35);
    const inks = [c.pal.primary, c.pal.second, c.pal.third, c.pal.highlight];
    for (let i = 0; i < cols * 4; i++) dots.push(h("rect", {}, null, { x: inner[0] + z * 0.2 + (i % cols) * z * 1.3, y: inner[1] + z * 0.9 + Math.floor(i / cols) * z * 1.55, width: z, height: z, rx: z * 0.26, fill: inks[i % 4], opacity: 0.85 * L(c.f, (el.enter?.f ?? c.scene.from) + 4 + i, (el.enter?.f ?? c.scene.from) + 10 + i) }));
  }
  if (!s.asset && !s.bare && (kind === "laptop" || kind === "monitor" || kind === "tv")) { // 빈 화면 대신 창 하나
    const [ix, iy, iw, ih] = inner;
    const bar = (px, py, pw, ink, o) => h("rect", {}, null, { x: ix + iw * px, y: iy + ih * py, width: iw * pw, height: ih * 0.06, rx: ih * 0.03, fill: ink, opacity: o });
    dots.push(h("rect", {}, null, { x: ix + iw * 0.12, y: iy + ih * 0.14, width: iw * 0.76, height: ih * 0.68, rx: 10, fill: rgba(line, 0.16), stroke: rgba(line, 0.7), "stroke-width": 3 }),
      bar(0.17, 0.21, 0.3, line, 0.9), bar(0.17, 0.38, 0.62, c.pal.sub, 0.45), bar(0.17, 0.5, 0.5, c.pal.sub, 0.45), bar(0.17, 0.62, 0.56, c.pal.sub, 0.45));
  }
  return h("div", FILL, [
    svg([
      kind === "monitor" ? h("path", {}, null, { d: `M${s.x - w * 0.05} ${y + screenH}h${w * 0.1}v${hh * 0.14}h${w * 0.1}v${hh * 0.03}h${-w * 0.3}v${-hh * 0.03}h${w * 0.1}z`, fill: edge, opacity: 0.8 }) : null,
      kind === "laptop" ? h("path", {}, null, { d: `M${x - w * 0.08} ${y + screenH + 6}h${w * 1.16}l${-w * 0.03} ${hh * 0.1}h${-w * 1.1}z`, fill: edge, opacity: 0.85 }) : null,
      h("rect", { filter: `drop-shadow(0 0 20px ${rgba(line, 0.35)})` }, null, { x, y, width: w, height: screenH, rx: kind === "phone" ? w * 0.16 : 18, fill: dark, stroke: edge, "stroke-width": 6 }),
      ...dots,
    ]),
    s.asset ? h("div", box(...inner, { overflow: "hidden", borderRadius: kind === "phone" ? w * 0.11 : 8 }), [img(s.asset, { position: "absolute", left: 0, top: 0, width: inner[2], height: inner[3], objectFit: "cover", objectPosition: `${s.focusX}% ${s.focusY}%` })]) : null,
  ]);
}

function panel(c, s) {
  const w = s.w || 600;
  const hh = s.h || 420;
  const col = stateColor(c, s.color, "primary");
  return h("div", box(s.x - w / 2, s.y - hh / 2, w, hh, {
    borderRadius: 20, boxSizing: "border-box", border: `3px solid ${rgba(col, 0.66)}`, boxShadow: `0 0 46px ${rgba(col, 0.34)}`,
    backgroundImage: `radial-gradient(circle at 50% 40%,${mix(c.pal.bg2, c.pal.primary, 0.08)},${mix(c.pal.bg, c.pal.bg2, 0.12)})`,
  }));
}

/* ── 장면 ──────────────────────────────────────────────────────────── */

const DRAW = { stage, light, title, label, text, number, stamp, shape, icon, gauge, bars, graph, timeline, repeat, wave, particles, card, device, panel, image: photo, video: photo, product };

/** 다른 요소에 붙은 자리 (들판의 강조 블록, 또는 요소의 지금 위치) */
function attachPoint(c, id) {
  const t = c.scene.elements.find((e) => e.id === id);
  if (!t) return null;
  const s = stateAt(t, c.f);
  if (t.type === "repeat" && s.look === "field") return fieldCamera(repeatParams(c, s)).spot;
  const p = presence(t, c.f, c.scene, c.rate) || { x: 0, y: 0 };
  const y = t.type === "product" ? FLOOR - (s.w || 820) / (s.ar || 1.6) / 2 - s.lift : s.y;
  return [s.x + p.x, y + p.y];
}

function drawElement(c, el, depth) {
  const p = presence(el, c.f, c.scene, c.rate);
  if (!p) return null;
  const s = stateAt(el, c.f);
  if (el.type === "group") {
    if (depth > 3) return null;
    const kids = c.scene.elements.filter((e) => e.parent === el.id).map((e) => drawElement(c, e, depth + 1));
    const [ox, oy] = [el.pivotX ?? 960, el.pivotY ?? 540];
    const moved = { ...p, x: p.x + (s.x - BASE.x), y: p.y + (s.y - BASE.y) };
    return kids.some(Boolean) ? wrap(moved, s, ox, oy, kids) : null;
  }
  const draw = DRAW[el.type];
  if (!draw) return null;
  let leader = null;
  if (el.attach) {
    const q = attachPoint(c, el.attach);
    if (!q) return null;
    const [dx, dy] = [el.dx || 0, el.dy || 0];
    [s.x, s.y] = [q[0] + dx, q[1] + dy];
    if (dx || dy) {
      const col = stateColor(c, s.color, "highlight");
      const bend = Math.min(70, Math.abs(dx) * 0.4) * Math.sign(dx || 1);
      leader = svg([
        h("circle", {}, null, { cx: q[0], cy: q[1], r: 7 + Math.sin(c.t / 4) * 2, fill: col }),
        h("path", {}, null, { d: `M${q[0]} ${q[1]}L${s.x - bend - 14 * Math.sign(dx || 1)} ${s.y}h${bend}`, stroke: col, "stroke-width": 3, fill: "none" }),
      ], { opacity: clamp(p.o * s.opacity) });
    }
  }
  // 자동 점검이 화면에 그려진 자리를 요소별로 재도록 이름을 남긴다
  const tag = (n) => (n ? { ...n, a: { ...(n.a || {}), "data-el": el.id } } : n);
  if (el.type === "product") return tag(product(c, s, p));
  const node = draw(c, s, el.type === "shape" ? p : el, p);
  if (!node) return null;
  const isPhoto = el.type === "image" || el.type === "video";
  const full = isPhoto && (s.fit === "full" || s.fit === "whole");
  const cy = el.type === "light" && s.look !== "glow" ? 0 : s.y;
  // 사진의 흑백·밝기는 사진에만 먹이고 테두리 색은 남긴다
  const look = isPhoto ? { ...s, gray: 0, bright: 1 } : s;
  const main = el.type === "stage" ? h("div", { ...FILL, opacity: clamp(p.o * s.opacity) }, [node]) : wrap(p, look, full ? 960 : s.x, full ? 540 : cy, [node], el.type === "light" ? { mixBlendMode: luma(c.pal.bg) > 0.45 ? "normal" : "screen" } : null);
  return tag(leader ? h("div", FILL, [leader, main]) : main);
}

function cameraAt(scene, f) {
  const cam = stateAt({ zoom: 1, x: 960, y: 540, rotate: 0, ...(scene.camera || {}) }, f);
  let shake = 0;
  for (const e of scene.camera?.fx || []) {
    const t = (f - e.f) / Math.max(1, e.dur || 14);
    if (t >= 0 && t <= 1 && e.kind === "shake") shake += 7 * (e.amount || 1) * (1 - t);
  }
  return { z: Math.max(0.2, cam.zoom), x: cam.x, y: cam.y, r: cam.rotate, sx: (rand(`a${f}`) - 0.5) * shake, sy: (rand(`b${f}`) - 0.5) * shake };
}

export function sceneAt(design, frame) {
  const list = design.segments || [];
  let lo = 0;
  let hi = list.length - 1;
  while (lo <= hi) {
    const m = (lo + hi) >> 1;
    if (frame < list[m].from) hi = m - 1;
    else if (frame >= list[m].from + list[m].durationInFrames) lo = m + 1;
    else return m;
  }
  return -1;
}

/** 전환: 새 장면의 transition 이 앞 장면 끝과 새 장면 처음에 걸린다 */
function transitions(c, scene, next) {
  const f = c.f;
  const out = [];
  const kind = scene.transition;
  if (kind === "fade") out.push(h("div", { ...FILL, background: mix(c.pal.bg, "#000000", 0.4), opacity: L(f, scene.from, scene.from + 8, 1, 0, EASE.linear) }));
  if (kind === "flash") out.push(h("div", { ...FILL, background: "#ffffff", opacity: L(f, scene.from, scene.from + 9, 0.7, 0) }));
  if (next?.transition === "fade") {
    const o = L(f, next.from - 6, next.from, 0, 1, EASE.linear);
    if (o > 0) out.push(h("div", { ...FILL, background: mix(c.pal.bg, "#000000", 0.4), opacity: o }));
  }
  return out;
}

/** v2 composeFrame 과 같은 모양의 결과: 원본 확대(zoom) + 원본 위 효과(fx) + 전면 화면(full) */
export function composeV3(design, frame, { w = W, h: hh = H } = {}) {
  const still = { zoom: { s: 1, ox: 0, oy: 0 }, fx: [], full: null, freeze: null };
  if (design.applied === false) return still;
  const i = sceneAt(design, frame);
  if (i < 0) return still;
  const scene = design.segments[i];
  if (scene.type === "NONE") return still;
  const rate = 30 / (design.fps?.value || 30);
  const c = { f: frame, rate, t: frame * rate, pal: paletteOf(design), scene };
  const nodes = (scene.elements || []).filter((e) => !e.parent).map((e) => drawElement(c, e, 0)).filter(Boolean);
  const cam = cameraAt(scene, frame);
  const k = Math.min(w / W, hh / H);
  const [padX, padY] = [(w - W * k) / 2, (hh - H * k) / 2];
  const base = { position: "absolute", left: padX, top: padY, width: W, height: H, transformOrigin: "0 0", transform: `scale(${k})`, fontFamily: FONT };
  const over = transitions(c, scene, design.segments[i + 1]);
  if (scene.type === "OVERLAY") {
    const z = Math.max(1, cam.z);
    const ox = clamp((cam.x / W) * w * z - w / 2, 0, w * (z - 1));
    const oy = clamp((cam.y / H) * hh * z - hh / 2, 0, hh * (z - 1));
    return { zoom: { s: z, ox, oy }, fx: [h("div", base, nodes)], full: null, freeze: null };
  }
  const moved = cam.z !== 1 || cam.x !== 960 || cam.y !== 540 || cam.r || cam.sx || cam.sy;
  const world = moved
    ? [h("div", { ...FILL, transformOrigin: "0 0", transform: `translate(${960 + cam.sx}px, ${540 + cam.sy}px) rotate(${cam.r}deg) scale(${cam.z}) translate(${-cam.x}px, ${-cam.y}px)` }, nodes)]
    : nodes;
  const bg = c.pal.bg;
  return { ...still, full: h("div", { position: "absolute", left: 0, top: 0, width: w, height: hh, background: bg, overflow: "hidden" }, [h("div", { ...base, overflow: "hidden" }, [...world, ...over])]) };
}
