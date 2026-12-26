import React, { useLayoutEffect } from "react";
import { AbsoluteFill, Audio, continueRender, delayRender, Freeze, OffthreadVideo, useCurrentFrame } from "remotion";
// @ts-expect-error — 순수 JS 공용 코어 (web-ui/tools/motion-graphic/mg-core.js 의 바이트 복사본)
import { composeFrame } from "./mg-core.js";
// @ts-expect-error — 설계서 v3 (요소 + 움직임) 공용 코어
import { composeV3 } from "./mg3-core.js";
// @ts-expect-error — 번들러가 파일 주소로 바꾼다
import boldUrl from "../fonts/Pretendard-Bold.otf";
// @ts-expect-error
import blackUrl from "../fonts/Pretendard-Black.otf";
// @ts-expect-error
import monoUrl from "../fonts/JetBrainsMono-Bold.ttf";
import { NodeTree, type MgNode } from "./components/NodeTree";

export type MainProps = {
  design: { version?: number; width: number; height: number; fps: { num: number; den: number; value: number }; segments: unknown[]; style?: string };
  /** 원본 영상 URL (에이전트 /media 엔드포인트, Range 지원) */
  mediaUrl: string;
  /** 이 컴포지션의 0 프레임이 원본 타임라인에서 몇 프레임인지 */
  startFrame: number;
  durationInFrames: number;
  /** 자동 점검: 그려진 글자의 실제 자리를 콘솔로 알린다 */
  probe?: boolean;
};

type Frame = { zoom: { s: number; ox: number; oy: number }; fx: MgNode[]; full: MgNode | null; freeze: number | null };

let fontsAsked = false;
/** v3 는 글꼴을 직접 싣는다 — 사용자 PC 에 글꼴이 없어도 미리보기·완성본이 같게. */
function loadFonts() {
  if (fontsAsked || typeof document === "undefined") return;
  fontsAsked = true;
  const handle = delayRender("글꼴 불러오기");
  const faces = [
    new FontFace("Pretendard", `url(${boldUrl})`, { weight: "700" }),
    new FontFace("Pretendard", `url(${blackUrl})`, { weight: "900" }),
    new FontFace("JetBrains Mono", `url(${monoUrl})`, { weight: "700" }),
  ];
  Promise.all(faces.map((f) => f.load().then((x) => (document.fonts as unknown as { add: (f: FontFace) => void }).add(x))))
    .catch(() => undefined)
    .finally(() => continueRender(handle));
}

/** 화면에 실제로 그려진 글자마다 요소 이름·자리·진하기 */
function measureTexts(frame: number) {
  const out: unknown[] = [];
  const home = document.getElementById("mg-root")?.getBoundingClientRect(); // 그리는 동안 화면 밖에 놓여 있을 수 있다
  const [ox, oy] = [home?.left || 0, home?.top || 0];
  document.querySelectorAll("[data-el]").forEach((root) => {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const text = (n.textContent || "").trim();
      if (!text || !n.parentElement || n.parentElement.closest("[data-el]") !== root) continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      const r = range.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) continue;
      let o = 1;
      for (let e: Element | null = n.parentElement; e; e = e.parentElement) o *= Number(getComputedStyle(e).opacity);
      out.push([root.getAttribute("data-el"), text.slice(0, 60), Math.round(r.left - ox), Math.round(r.top - oy), Math.round(r.right - ox), Math.round(r.bottom - oy), Math.round(o * 100) / 100]);
    }
  });
  console.log(`MGPROBE${JSON.stringify({ frame, texts: out })}`);
}

/** 설계서 한 장으로 원본 + 모션그래픽 + 오디오를 한 번에 그린다 (브라우저 미리보기와 같은 composeFrame). */
export const Main: React.FC<MainProps> = ({ design, mediaUrl, startFrame, probe }) => {
  const frame = useCurrentFrame();
  useLayoutEffect(() => {
    if (!probe) return;
    const handle = delayRender("글자 자리 재기");
    void document.fonts.ready.then(() => requestAnimationFrame(() => {
      measureTexts(startFrame + frame);
      continueRender(handle);
    }));
  }, [probe, frame, startFrame]);
  const W = design.width;
  const H = design.height;
  const v3 = design.version === 3;
  if (v3) loadFonts();
  const st = (v3 ? composeV3 : composeFrame)(design, startFrame + frame, { w: W, h: H, fps: design.fps.value }) as Frame;
  const { s, ox, oy } = st.zoom;
  // v3 전면 화면은 원본을 완전히 덮으므로 뒤에 깔린 원본을 읽지 않는다
  const video = (v3 && st.full) || !mediaUrl ? null : <OffthreadVideo src={mediaUrl} startFrom={startFrame} muted style={{ width: W, height: H }} />;
  return (
    <AbsoluteFill id="mg-root" style={{ backgroundColor: "#000", overflow: "hidden" }}>
      <div style={{ position: "absolute", left: 0, top: 0, width: W, height: H, transformOrigin: "0 0", transform: `translate(${-ox}px, ${-oy}px) scale(${s})` }}>
        {st.freeze !== null ? <Freeze frame={Math.max(0, st.freeze - startFrame)}>{video}</Freeze> : video}
        <div style={{ position: "absolute", inset: 0 }}>
          {st.fx.map((n, i) => (
            <NodeTree key={i} node={n} compositionStart={startFrame} />
          ))}
        </div>
      </div>
      {st.full ? <NodeTree node={st.full} compositionStart={startFrame} /> : null}
      {probe ? null : <Audio src={mediaUrl} startFrom={startFrame} />}
    </AbsoluteFill>
  );
};
