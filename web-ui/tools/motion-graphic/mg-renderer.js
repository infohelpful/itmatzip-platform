/**
 * 브라우저 미리보기 렌더러 — mg-core.js composeFrame 결과를 DOM 으로 그린다.
 * Remotion 쪽(agent/engines/motion_graphic_core/src/Main.tsx)과 같은 규칙:
 *  - zoom 은 원본 영상 + 효과 레이어를 담은 박스에 transform (translate(-ox,-oy) scale(s), origin 0 0)
 *  - full(FULL 장면)은 그 위에 원본 해상도 좌표로 그리고 CSS scale 로 화면에 맞춘다
 */
import { composeFrame, UNITLESS } from "./mg-core.js?v=8";
import { composeV3, drawCanvas } from "./mg3-core.js?v=4";

const SVG_NS = "http://www.w3.org/2000/svg";
const SVG_TAGS = new Set(["svg", "path", "circle", "rect", "ellipse", "line", "polyline", "polygon", "g", "defs", "linearGradient", "stop"]);

function cssName(key) {
  if (key.startsWith("Webkit")) return `-webkit-${cssName(key.slice(6).replace(/^./, (m) => m.toLowerCase()))}`;
  return key.replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`);
}

function applyStyle(el, style) {
  for (const [key, value] of Object.entries(style || {})) {
    if (value === undefined || value === null) continue;
    const v = typeof value === "number" && !UNITLESS.has(key) ? `${value}px` : String(value);
    el.style.setProperty(cssName(key), v);
  }
}

let assetUrl = (name) => name;

function build(node, ctx) {
  if (!node) return null;
  if (node.t === "img") {
    const img = document.createElement("img");
    img.decoding = "async";
    const raw = node.a?.src;
    const name = typeof raw === "object" && raw ? raw.asset : String(raw || "");
    img.src = /^https?:\/\//i.test(name) ? name : assetUrl(name);
    applyStyle(img, node.s);
    return img;
  }
  if (node.t === "video") {
    const raw = node.a?.src;
    const name = typeof raw === "object" && raw ? raw.asset : String(raw || "");
    const startFrame = Number(node.a?.startFrame || 0);
    const key = `${name}|${startFrame}`;
    let video = ctx.videoPool.get(key);
    if (!video) {
      video = document.createElement("video");
      video.src = /^https?:\/\//i.test(name) ? name : assetUrl(name);
      video.muted = true;
      video.playsInline = true;
      video.preload = "auto";
      ctx.videoPool.set(key, video);
    }
    ctx.used.add(key);
    const elapsed = Math.max(0, (ctx.frame - startFrame) / ctx.fps);
    const target = Number.isFinite(video.duration) ? Math.min(elapsed, Math.max(0, video.duration - 0.05)) : elapsed;
    if (video.readyState >= 1 && Math.abs(video.currentTime - target) > 0.2) video.currentTime = target;
    if (ctx.playing && (!Number.isFinite(video.duration) || elapsed < video.duration)) {
      if (video.paused) void video.play().catch(() => {});
    } else if (!video.paused) video.pause();
    applyStyle(video, node.s);
    return video;
  }
  if (node.t === "canvas") {
    // 같은 그림이면 다시 그리지 않는다 (블록 13만 개는 한 장에 0.1초가 든다)
    const key = JSON.stringify([node.a, node.s]);
    if (ctx.canvas.key === key) return ctx.canvas.el;
    const canvas = document.createElement("canvas");
    canvas.width = node.a.width;
    canvas.height = node.a.height;
    applyStyle(canvas, node.s);
    drawCanvas(canvas, node.a);
    Object.assign(ctx.canvas, { key, el: canvas });
    return canvas;
  }
  const isSvg = SVG_TAGS.has(node.t);
  const el = isSvg ? document.createElementNS(SVG_NS, node.t) : document.createElement(node.t);
  applyStyle(el, node.s);
  if (node.a) for (const [k, v] of Object.entries(node.a)) el.setAttribute(k, String(v));
  if (typeof node.c === "string") el.textContent = node.c;
  else if (Array.isArray(node.c)) {
    for (const child of node.c) {
      const c = build(child, ctx);
      if (c) el.appendChild(c);
    }
  }
  return el;
}

export class DesignRenderer {
  /**
   * @param {{zoomBox: HTMLElement, fxRoot: HTMLElement, fullRoot: HTMLElement}} roots
   *   zoomBox: 원본 video 와 fxRoot 를 담은 박스(무대 크기), fxRoot/fullRoot: 원본 해상도 크기 레이어(CSS scale 로 맞춤)
   */
  constructor(roots, assetUrlFn) {
    Object.assign(this, roots);
    if (assetUrlFn) assetUrl = assetUrlFn;
    this.lastKey = "";
    this.enabled = true;
    this.videoPool = new Map();
    this.canvas = { key: "", el: null }; // 마지막으로 그린 많은 개체 그림
  }

  render(design, frame, revisionKey = "", playing = false) {
    if (!design || !this.enabled) {
      if (this.lastKey !== "off") this.clear();
      this.lastKey = "off";
      return null;
    }
    const key = `${revisionKey}|${frame}|${playing}`;
    if (key === this.lastKey) return this.lastState;
    this.lastKey = key;
    const W = design.width || 1920;
    const H = design.height || 1080;
    const state = (design.version === 3 ? composeV3 : composeFrame)(design, frame, { w: W, h: H });
    const ctx = { frame, fps: design.fps?.value || 30, playing, videoPool: this.videoPool, used: new Set(), canvas: this.canvas };
    const { s, ox, oy } = state.zoom;
    this.zoomBox.style.transform = s === 1 && !ox && !oy ? "" : `translate(${(-ox / W) * 100}%, ${(-oy / H) * 100}%) scale(${s})`;
    this.fxRoot.replaceChildren(...state.fx.map((node) => build(node, ctx)).filter(Boolean));
    this.fullRoot.replaceChildren(...(state.full ? [build(state.full, ctx)] : []));
    for (const [id, video] of this.videoPool) if (!ctx.used.has(id)) {
      video.pause();
      this.videoPool.delete(id);
    }
    this.lastState = state;
    return state;
  }

  clear() {
    for (const video of this.videoPool.values()) video.pause();
    this.videoPool.clear();
    this.zoomBox.style.transform = "";
    this.fxRoot.replaceChildren();
    this.fullRoot.replaceChildren();
  }

  invalidate() {
    this.lastKey = "";
  }
}
