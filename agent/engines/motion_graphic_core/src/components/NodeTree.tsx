import React, { useLayoutEffect, useRef } from "react";
import { Img, OffthreadVideo, Sequence, staticFile } from "remotion";
// @ts-expect-error — 순수 JS 공용 코어
import { drawCanvas } from "../mg3-core.js";

/** mg-core.js 가 만든 선언적 노드 {t, s, a, c} 를 React 요소로 바꾼다. */
export type MgNode = {
  t: string;
  s?: Record<string, unknown>;
  a?: Record<string, unknown>;
  c?: string | Array<MgNode | null>;
};

function resolveAsset(src: unknown): string {
  const name = typeof src === "object" && src !== null ? String((src as { asset?: string }).asset || "") : String(src || "");
  if (/^https?:\/\//i.test(name)) return name;
  return staticFile(name);
}

/** 많은 개체는 DOM 대신 캔버스 한 장에 그린다 (그리기 함수는 mg3-core.js 에 있다). */
const CanvasNode: React.FC<{ style: React.CSSProperties; a: Record<string, unknown> }> = ({ style, a }) => {
  const ref = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    if (ref.current) drawCanvas(ref.current, a);
  });
  return <canvas ref={ref} width={Number(a.width)} height={Number(a.height)} style={style} />;
};

function renderNode(node: MgNode | null, key: string, compositionStart: number): React.ReactNode {
  if (!node) return null;
  const style = (node.s || {}) as React.CSSProperties;
  if (node.t === "img") {
    return <Img key={key} style={style} src={resolveAsset(node.a?.src)} />;
  }
  if (node.t === "canvas") return <CanvasNode key={key} style={style} a={node.a || {}} />;
  if (node.t === "video") {
    const from = Number(node.a?.startFrame || 0) - compositionStart;
    return <Sequence key={key} from={from} layout="none"><OffthreadVideo muted src={resolveAsset(node.a?.src)} style={style} /></Sequence>;
  }
  const props: Record<string, unknown> = { key, style };
  if (node.a) {
    // SVG 속성은 React 이름(strokeWidth)으로. viewBox·data-·aria- 는 그대로.
    for (const [name, value] of Object.entries(node.a)) {
      const key = /^(data|aria)-/.test(name) ? name : name.replace(/-([a-z])/g, (_, ch: string) => ch.toUpperCase());
      props[key] = value;
    }
  }
  const children =
    typeof node.c === "string"
      ? node.c
      : Array.isArray(node.c)
        ? node.c.map((child, i) => renderNode(child, `${key}.${i}`, compositionStart))
        : undefined;
  return React.createElement(node.t, props, children);
}

export const NodeTree: React.FC<{ node: MgNode | null; compositionStart?: number }> = ({ node, compositionStart = 0 }) => <>{renderNode(node, "n", compositionStart)}</>;
