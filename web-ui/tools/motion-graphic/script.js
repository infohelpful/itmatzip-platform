/**
 * 모션그래픽도구 화면 — 촬영 영상+자막 → 참고 영상 → 설계(스타일 분석·소스 판단·장면 설계) → 수정 → MP4 내보내기.
 * 미리보기는 mg3-core.js composeV3 을 그대로 그리므로 최종 MP4 와 같은 화면이다. (v2 설계서는 보기와 내보내기만 된다)
 */
import {
  applyConnectionStatusDot,
  checkAgentConnection,
  configureBridge,
  formatAgentConnectionError,
  getAgentOrigin,
  primeLocalNetworkAccess,
  requestAgent,
  setAgentLongOperationActive,
  showInstallAgentDialog,
  startConnectionMonitor,
} from "../common/bridge.js?v=lna30";
import { AGENT_PICK_VIDEO, AGENT_PICK_SUBTITLE_MEDIA } from "../common/agent-pick-endpoints.js";
import { showAdSense } from "../common/adsense.js?v=12";
import { agentInstallDialogOptions } from "../common/agent-install-ui.js?v=lna22";
import { AGENT_PORT } from "../common/agent-endpoints.js";
import { findSegment } from "./mg-core.js?v=8";
import { DesignRenderer } from "./mg-renderer.js?v=8";

configureBridge({
  origin:
    (window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost") && Number(window.location.port || "0") === AGENT_PORT
      ? window.location.origin
      : undefined,
  healthPath: "/health",
});

const API = "/api/tools/motion-graphic";
const LS = { last: "motion-graphic:last-project", ai: "motion-graphic:ai-client", model: "motion-graphic:ai-model", effort: "motion-graphic:ai-effort" };
const SS = { pid: "motion-graphic:dl-project", output: "motion-graphic:dl-output", name: "motion-graphic:dl-name", encoder: "motion-graphic:dl-encoder", warning: "motion-graphic:dl-warning" };
const LONG_SEC = 180; // 이보다 길면 시작하기 전에 걸리는 시간을 알린다
const SCENE_SEC = 5; // 장면 하나의 평균 길이
const WORK_RATE = 7; // 영상 1초를 설계하는 데 걸리는 시간(초). 12분 37초 영상 실측: 참고 영상 분석부터 점검까지 약 80분
const AI_LABEL = { claude: "Claude Code", codex: "Codex", antigravity: "Antigravity" };

const t = (key, fallback) => (typeof window.itzT === "function" ? window.itzT(key, fallback) : fallback);
const $ = (id) => document.getElementById(id);
/** 장면 소스: 색은 설계서·타임라인에서 같이 쓴다 */
const SOURCES = { GRAPHIC: "#2f9bff", PRODUCT: "#22c3a6", PHOTO: "#f5a524", VIDEO: "#f0627e", SOURCE: "#7c6cff", NONE: "#64748b" };
const sourceName = (id) => ({
  GRAPHIC: t("srcGraphic", "순수 그래픽"), PRODUCT: t("srcProduct", "제품컷 + 그래픽"), PHOTO: t("srcPhoto", "외부 사진 + 그래픽"),
  VIDEO: t("srcVideo", "외부 영상 + 그래픽"), SOURCE: t("srcScreen", "내 원본 화면"), NONE: t("srcNone", "원본 그대로"),
}[id] || id);
/** 참고 영상 분석에서 쓰는 장면 종류 → 같은 색 */
const MIX = { graphic: "GRAPHIC", product: "PRODUCT", photo: "PHOTO", video: "VIDEO", screen: "SOURCE", logo: "NONE" };
const isV3 = () => st.design?.version === 3;
const lsGet = (k) => {
  try {
    return localStorage.getItem(k);
  } catch {
    return null;
  }
};
const lsSet = (k, v) => {
  try {
    localStorage.setItem(k, v);
  } catch {
    /* 저장 불가 */
  }
};

const els = {
  connection: $("connection-status"), readiness: $("bin-readiness"),
  refList: $("ref-list"), refCount: $("ref-count"), btnRef: $("btn-ref"), refStyle: $("ref-style"), docSummary: $("doc-summary"), aiClients: $("ai-clients"), aiHint: $("ai-hint"), aiModel: $("ai-model"), aiEffort: $("ai-effort"),
  directives: $("directives"), dirFile: $("dir-file"),
  stDuration: $("st-duration"), stSubs: $("st-subs"), stSegs: $("st-segs"), stRes: $("st-res"), stDesign: $("st-design"), stApply: $("st-apply"),
  btnDesign: $("btn-design"), btnFresh: $("btn-fresh"), longHint: $("long-hint"), btnApply: $("btn-apply"), btnRender: $("btn-render"), btnOpenDir: $("btn-open-dir"),
  btnUimg: $("btn-uimg"), cutRow: $("cut-row"), cutState: $("cut-state"), btnCut: $("btn-cut"), uimgFile: $("uimg-file"), uimgList: $("uimg-list"), uimgDialog: $("uimg-dialog"), uimgClose: $("uimg-close"), uimgPreview: $("uimg-preview"), uimgFrom: $("uimg-from"), uimgTo: $("uimg-to"), uimgCaption: $("uimg-caption"), uimgPlace: $("uimg-place"),
  videoPath: $("video-path"), pickVideo: $("btn-pick-video"), srtFile: $("srt-file"), srtName: $("srt-name"), load: $("btn-load"), recent: $("recent"),
  tc: $("tc"), stepMsg: $("step-msg"), jobMsg: $("job-msg"), jobCancel: $("btn-job-cancel"),
  aiGate: $("ai-gate"), aiGateTitle: $("ai-gate-title"), aiGateSub: $("ai-gate-sub"), aiGateList: $("ai-gate-list"), aiGateOpen: $("ai-gate-open"), aiGateRetry: $("ai-gate-retry"),
  work: $("work"), drop: $("drop"), initProgress: $("init-progress"), initBar: $("init-bar"), initText: $("init-text"),
  doc: $("doc"), docStats: $("doc-stats"), docBar: $("doc-bar"), docList: $("doc-list"),
  preview: $("preview"), stage: $("stage"), zoomBox: $("zoom-box"), video: $("video"), fxRoot: $("fx-root"), fullRoot: $("full-root"), pvOff: $("pv-off"),
  play: $("btn-play"), segPrev: $("seg-prev"), segCur: $("seg-cur"), segNext: $("seg-next"), subNow: $("sub-now"), tl: $("tl"), tlCanvas: $("tl-canvas"),
  jobPanel: $("job-panel"), jobTitle: $("job-title"), jobSub: $("job-sub"), jobSteps: $("job-steps"), jobHint: $("job-hint"), jobStop: $("btn-job-stop"),
  editTarget: $("edit-target"), editInput: $("edit-input"), editBtn: $("btn-edit"),
  renderOverlay: $("render-loading"), renderStep: $("render-step"), renderPct: $("render-percent"), renderBar: $("render-bar"), renderCancel: $("btn-render-cancel"),
};

const st = {
  agentOk: false,
  agentOld: "", // 새 화면을 못 쓰는 옛 에이전트의 버전
  ready: false,
  refs: [], // 참고 영상 (첫 번째가 메인)
  refMax: 5,
  aiClients: [],
  aiLoaded: false,
  aiTimer: 0,
  probed: new Set(), // 이 화면에서 이미 시험 질문을 보낸 AI
  modelsLoaded: false,
  ffmpegOk: false,
  installFailed: false,
  watching: false, // 설치 진행을 지켜보는 중
  uimgs: [], // 내가 올린 이미지
  aiClient: lsGet(LS.ai) || null,
  aiModel: "",
  aiEffort: ["low", "medium", "high", "xhigh"].includes(lsGet(LS.effort)) ? lsGet(LS.effort) : "",
  pid: null,
  project: null,
  analysis: null,
  range: null, // 타임라인에서 고른 시간 범위 {a, b} (프레임)
  subs: [],
  waveform: [],
  design: null,
  resume: null, // 중간에 멈춘 설계 {stage, done, total, directives}
  view: "design",
  sel: null,
  job: null,
  jobTimer: 0,
  pollTimer: 0,
  srtText: "",
  srtName: "",
  renderJob: null,
};

const renderer = new DesignRenderer({ zoomBox: els.zoomBox, fxRoot: els.fxRoot, fullRoot: els.fullRoot }, (name) =>
  `${getAgentOrigin()}${API}/assets/${encodeURIComponent(st.pid || "")}/${name.split("/").map(encodeURIComponent).join("/")}`);

/* ── 공통 ─────────────────────────────────────────────────────────── */

function fps() {
  return st.design?.fps?.value || st.project?.fps?.value || 30;
}

function fmtSec(sec) {
  const s = Math.max(0, sec || 0);
  return `${Math.floor(s / 60)}:${(s % 60).toFixed(2).padStart(5, "0")}`;
}

function timecode(frame) {
  const f = Math.max(0, frame);
  const r = Math.round(fps());
  const total = Math.floor(f / fps());
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(Math.floor(total / 3600))}:${pad(Math.floor(total / 60) % 60)}:${pad(total % 60)}:${pad(Math.floor(f % r))}`;
}

function showError(err) {
  if (st.job?.state !== "running") renderJobPanel(null); // 시작 요청이 실패하면 「작성 중」 패널을 닫는다
  alert(String(err?.message || err));
}

function currentFrame() {
  return Math.max(0, Math.floor(els.video.currentTime * fps() + 1e-4));
}

function seekFrame(frame) {
  els.video.currentTime = (frame + 0.5) / fps();
}

/* ── 에이전트 버전 확인 ─────────────────────────────────────────────── */

/** 이 화면이 쓰는 기능(참고 영상, 장면 설계 등)이 처음 들어간 에이전트 버전 */
const MIN_AGENT_VERSION = "1.7.59";

function olderThan(installed, minimum) {
  const a = String(installed).split(".").map((n) => Number.parseInt(n, 10) || 0);
  const b = minimum.split(".").map((n) => Number.parseInt(n, 10) || 0);
  for (let i = 0; i < Math.max(a.length, b.length); i += 1) {
    if ((a[i] ?? 0) !== (b[i] ?? 0)) return (a[i] ?? 0) < (b[i] ?? 0);
  }
  return false;
}

/** 옛 에이전트는 연결된 것으로 치지 않는다. 어느 단계도 시작하지 않고 업데이트를 안내한다. */
function setAgent(detail) {
  if (detail?.ok && detail.agentVersion) st.agentOld = olderThan(detail.agentVersion, MIN_AGENT_VERSION) ? detail.agentVersion : "";
  st.agentOk = Boolean(detail?.ok) && !st.agentOld;
}

/** 닫았던 업데이트 창(agent-update-boot.js)이 다시 뜨도록 새로 연다. */
function askUpdateAgain() {
  try {
    Object.keys(sessionStorage).filter((k) => k.startsWith("itz-agent-update-shown:")).forEach((k) => sessionStorage.removeItem(k));
  } catch { /* 저장소를 못 쓰면 그냥 새로고침 */ }
  window.location.reload();
}

/* ── 1단계 AI 연결 · 2단계 자동 설치 ──────────────────────────────── */

const AI_SETTINGS_URL = `http://127.0.0.1:${AGENT_PORT}/settings/ai-mcp`;

/** 상태값을 보내지 않는 옛 에이전트(1.7.58 이하)는 설치·로그인만 보고 판단한다. */
function aiState(c) {
  if (c.state) return c.state;
  if (!c.installed) return "not_installed";
  return c.logged_in === false ? "login_required" : "ready";
}

const aiReady = () => st.aiClients.some((c) => aiState(c) === "ready");
const pickedAiReady = () => st.aiClients.some((c) => c.id === st.aiClient && aiState(c) === "ready");
/** 파일 추가(3단계)는 AI 연결과 FFmpeg 만 있으면 된다. 나머지 설치는 뒤에서 계속된다. */
const canAddFiles = () => st.agentOk && aiReady() && st.ffmpegOk;

function aiStateText(state) {
  return {
    ready: t("stReady", "연결됨"),
    checking: t("stChecking", "확인 중…"),
    unverified: t("stUnverified", "눌러서 확인"),
    not_installed: t("stNotInstalled", "설치 안 됨"),
    not_configured: t("stNotConfigured", "MCP 설정 안 됨"),
    login_required: t("stLogin", "로그인 필요"),
    quota: t("stQuota", "사용 한도 초과"),
    unknown: t("stUnknown", "상태를 확인하지 못함"),
    error: t("stError", "응답 없음"),
  }[state] || state;
}

function renderAiGate() {
  if (st.agentOld) {
    els.aiGate.hidden = false;
    els.drop.hidden = true;
    els.aiGateTitle.textContent = t("oldTitle", "에이전트를 업데이트해 주세요");
    els.aiGateSub.textContent = t("oldSub", "이 화면은 ItMatZip 에이전트 {min} 이상에서 동작합니다. 지금 설치된 버전은 {now}입니다.").replace("{min}", MIN_AGENT_VERSION).replace("{now}", st.agentOld);
    els.aiGateList.replaceChildren();
    els.aiGateOpen.hidden = true;
    els.aiGateRetry.textContent = t("oldUpdate", "업데이트하기");
    return;
  }
  els.aiGateOpen.hidden = false;
  els.aiGateRetry.textContent = t("gateRetry", "다시 확인");
  const show = st.agentOk && st.aiLoaded && !aiReady() && !st.pid;
  els.aiGate.hidden = !show;
  if (show) els.drop.hidden = true;
  else if (!st.pid && els.initProgress.hidden) els.drop.hidden = false;
  if (!show) return;
  const busy = st.aiClients.some((c) => ["checking", "unverified"].includes(aiState(c)));
  els.aiGateTitle.textContent = busy ? t("gateChecking", "AI 연결을 확인하고 있습니다") : t("gateTitle", "먼저 AI를 하나 연결해 주세요");
  els.aiGateSub.textContent = busy
    ? t("gateCheckingSub", "처음에는 30초쯤 걸릴 수 있습니다. 끝나면 자동으로 넘어갑니다.")
    : t("gateSub", "셋 중 하나만 연결하면 됩니다. 설정을 마치고 돌아오면 자동으로 넘어갑니다.");
  els.aiGateList.replaceChildren(
    ...st.aiClients.map((c) => {
      const state = aiState(c);
      const li = document.createElement("li");
      li.className = state === "ready" ? "is-ready" : ["checking", "unverified"].includes(state) ? "is-checking" : "";
      const name = document.createElement("b");
      name.textContent = AI_LABEL[c.id] || c.id;
      const text = document.createElement("span");
      text.textContent = aiStateText(state);
      li.append(name, text);
      if (["quota", "error"].includes(state)) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "mg-btn mg-btn--ghost mg-btn--sm";
        b.textContent = t("gateTest", "다시 시험");
        b.addEventListener("click", () => void probeAi(c.id));
        li.append(b);
      }
      if (c.message && state !== "ready") {
        const why = document.createElement("small");
        why.textContent = c.message;
        li.append(why);
      }
      return li;
    }),
  );
  els.aiGateOpen.href = AI_SETTINGS_URL;
}

async function probeAi(client) {
  try {
    applyAiClients(await requestAgent({ method: "POST", path: `${API}/ai/check`, json: { client } }));
  } catch (err) {
    showError(err);
  }
}

async function checkReadiness() {
  const data = await requestAgent({ method: "GET", path: `${API}/readiness` });
  const b = data?.binaries || {};
  st.ready = Boolean(b.ready);
  st.ffmpegOk = Boolean(b.ffmpeg);
  st.diskFree = b.disk_free_gb;
  els.readiness.className = `mg-chip ${st.ready ? "is-info" : "is-warn"}`;
  els.readiness.textContent = st.ready ? t("readyOk", "Premotion · FFmpeg 준비됨") : t("needEnv", "Premotion · 환경 준비 필요");
  updateSteps();
  if (!st.ready && aiReady()) void watchInstall();
}

/** 제품 사진 배경 지우기: 배경 제거 도구의 엔진이 있으면 쓴다. 용량이 커서 사용자가 누를 때만 설치한다. */
const CUT_API = "/api/tools/background-remover";

async function checkCutout() {
  try {
    const d = await requestAgent({ method: "GET", path: `${CUT_API}/readiness` });
    if (!d?.ok) throw new Error();
    const ready = Boolean(d.binaries?.model_ready && d.binaries?.pip_stack);
    const size = d.pytorch?.gpu_detected ? "3.8GB" : "0.7GB";
    els.cutState.textContent = ready
      ? t("cutReady", "제품 사진 배경 지우기 · 준비됨")
      : `${t("cutMissing", "제품 사진 배경 지우기 · 설치 안 됨 (없어도 설계됩니다)")} · ${size}`;
    els.btnCut.hidden = ready;
    els.btnCut.disabled = false;
    els.cutRow.hidden = false;
    if (!ready) {
      const s = await requestAgent({ method: "GET", path: `${CUT_API}/prepare/status` });
      if (!["not_started", "idle", "ready", "failed"].includes(s?.phase || "idle")) void watchCutout();
    }
  } catch {
    els.cutRow.hidden = true;
  }
}

async function watchCutout() {
  if (st.cutWatching) return;
  st.cutWatching = true;
  els.btnCut.disabled = true;
  let misses = 0;
  try {
    while (misses < 5) {
      try {
        const s = await requestAgent({ method: "GET", path: `${CUT_API}/prepare/status` });
        misses = 0;
        if (s.phase === "failed") throw Object.assign(new Error(s.message || t("cutFail", "배경 지우기 설치 실패")), { final: true });
        if (s.phase === "ready") break;
        els.cutState.textContent = `${t("cutInstalling", "배경 지우기 설치 중")} ${Math.round(s.progress || 0)}%`;
      } catch (err) {
        if (err.final) { showError(err); break; }
        misses += 1; // 잠깐 끊겨도 계속 지켜본다
      }
      await new Promise((r) => setTimeout(r, 1500));
    }
  } finally {
    st.cutWatching = false;
  }
  void checkCutout();
}

els.btnCut.addEventListener("click", async () => {
  els.btnCut.disabled = true;
  try {
    await requestAgent({ method: "POST", path: `${CUT_API}/prepare` });
    void watchCutout();
  } catch (err) {
    showError(err);
    els.btnCut.disabled = false;
  }
});

/** 설치는 공용 설치 패널이 시작한다. 여기서는 끝날 때까지 지켜보며 진행률을 보이고 다음 단계를 연다. */
async function watchInstall() {
  if (st.watching) return;
  st.watching = true;
  try {
    while (st.agentOk && !st.ready) {
      await new Promise((r) => setTimeout(r, 2000));
      try {
        const s = await requestAgent({ method: "GET", path: `${API}/prepare/status` });
        await checkReadiness();
        if (st.ready) break;
        const free = st.diskFree != null ? ` · ${t("diskFree", "남은 공간")} ${st.diskFree}GB` : "";
        st.installFailed = s.phase === "failed";
        updateSteps();
        if (/^(installing|downloading)/.test(s.phase || "")) {
          els.readiness.textContent = `${t("installing", "Premotion 설치 중")} ${Math.round(s.progress || 0)}%${free}`;
        } else if (s.phase === "failed") {
          els.readiness.textContent = t("prepFail", "환경 준비 실패");
          els.readiness.title = s.message || "";
        }
      } catch {
        /* 잠깐 끊겨도 계속 지켜본다 */
      }
    }
  } finally {
    st.watching = false;
  }
}

/* ── 참고 영상 · AI ────────────────────────────────────────────── */

async function loadReferences() {
  try {
    setReferences(st.pid ? await requestAgent({ method: "GET", path: `${API}/project/${st.pid}/references` }) : { items: [] });
  } catch {
    setReferences({ items: [] });
  }
}

function setReferences(data) {
  st.refs = data.items || [];
  st.refMax = data.max || st.refMax;
  renderReferences();
  renderRefStyle();
  if (st.pid && !st.design) renderDoc(); // 「참고 영상을 추가해 주세요」 안내가 남지 않게
  updateSteps();
}

async function addReference() {
  const picked = await requestAgent({ method: "POST", path: AGENT_PICK_VIDEO });
  const path = picked?.video_path || picked?.path || "";
  if (path) setReferences(await requestAgent({ method: "POST", path: `${API}/project/${st.pid}/references`, json: { path } }));
}

async function orderReferences(keys) {
  try {
    setReferences(await requestAgent({ method: "POST", path: `${API}/project/${st.pid}/references/order`, json: { keys } }));
  } catch (err) {
    showError(err);
    void loadReferences();
  }
}

function smallButton(text, title, onClick, disabled = false) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "mg-btn mg-btn--ghost mg-btn--sm";
  b.textContent = text;
  b.title = title;
  b.setAttribute("aria-label", title);
  b.disabled = disabled;
  b.addEventListener("click", onClick);
  return b;
}

function renderReferences() {
  const running = st.job?.state === "running";
  const keys = st.refs.map((x) => x.key);
  els.refCount.textContent = st.refs.length ? `${st.refs.length} / ${st.refMax}` : "";
  els.refList.replaceChildren(
    ...st.refs.map((x, i) => {
      const li = document.createElement("li");
      li.className = i ? "" : "is-main";
      li.innerHTML = '<div class="mg-refs__top"><em></em><b></b></div><div class="mg-refs__bot"><small></small></div>';
      li.querySelector("em").textContent = i ? t("refSub", "보조") : t("refMain", "메인");
      li.querySelector("b").textContent = x.name;
      li.querySelector("b").title = x.path;
      const state = x.analyzed ? t("refDone", "분석됨") : x.exists ? t("refWait", "설계할 때 분석") : t("refGone", "파일을 찾을 수 없음");
      const small = li.querySelector("small");
      small.textContent = `${fmtSec(x.duration).replace(/\.\d+$/, "")} · ${state}`;
      small.classList.toggle("is-warn", !x.exists && !x.analyzed);
      li.querySelector(".mg-refs__bot").append(
        smallButton("↑", t("refUp", "위로 (맨 위가 메인)"), () => {
          const next = [...keys];
          [next[i - 1], next[i]] = [next[i], next[i - 1]];
          void orderReferences(next);
        }, !i || running),
        smallButton("✕", t("refRemove", "목록에서 빼기"), () => void orderReferences(keys.filter((k) => k !== x.key)), running),
      );
      return li;
    }),
  );
  els.btnRef.disabled = !st.pid || !st.agentOk || running || st.refs.length >= st.refMax;
}

/** 분석 결과: 색 · 소스 비중 · 대표 화면 6장. 무엇을 배웠는지 사용자가 눈으로 확인한다. */
function renderRefStyle() {
  els.refStyle.replaceChildren(
    ...st.refs.filter((x) => x.style).map((x) => {
      const box = document.createElement("div");
      box.className = "mg-refstyle__item";
      box.innerHTML = '<div class="mg-refstyle__head"><em></em><b></b><span class="mg-refstyle__sw"></span></div><p></p><div class="mg-mix"></div><div class="mg-mix__names"></div><div class="mg-refstyle__covers"></div>';
      box.querySelector("em").textContent = x.key === st.refs[0].key ? t("refMain", "메인") : t("refSub", "보조");
      box.querySelector("b").textContent = x.name;
      box.querySelector("p").textContent = x.style.summary || "";
      box.querySelector(".mg-refstyle__sw").replaceChildren(...["bg", "bg2", "primary", "second", "highlight", "danger", "text"].map((k) => {
        const i = document.createElement("i");
        i.style.background = x.style.palette?.[k] || "";
        i.title = x.style.palette?.[k] || "";
        return i;
      }));
      const mix = Object.entries(x.style.sourceMix || {}).filter(([, v]) => v >= 0.005);
      box.querySelector(".mg-mix").replaceChildren(...mix.map(([k, v]) => {
        const i = document.createElement("i");
        i.style.cssText = `flex:${v} 1 0;background:${SOURCES[MIX[k]]}`;
        return i;
      }));
      box.querySelector(".mg-mix__names").replaceChildren(...mix.map(([k, v]) => mixName(MIX[k], `${Math.round(v * 100)}%`)));
      box.querySelector(".mg-refstyle__covers").replaceChildren(...(x.style.covers || []).map((name) => {
        const img = document.createElement("img");
        img.src = `${getAgentOrigin()}${API}/references/${x.key}/${encodeURIComponent(name)}`;
        img.alt = "";
        img.loading = "lazy";
        return img;
      }));
      return box;
    }),
  );
}

function mixName(source, value) {
  const span = document.createElement("span");
  const dot = document.createElement("i");
  dot.style.background = SOURCES[source];
  span.append(dot, `${sourceName(source)} ${value}`);
  return span;
}

els.aiModel.addEventListener("change", () => {
  st.aiModel = els.aiModel.value;
  if (st.aiClient) lsSet(`${LS.model}:${st.aiClient}`, st.aiModel);
});

els.aiEffort.value = st.aiEffort;
els.aiEffort.addEventListener("change", () => {
  st.aiEffort = els.aiEffort.value;
  lsSet(LS.effort, st.aiEffort);
});

async function loadAiClients(refresh = false) {
  try {
    applyAiClients(await requestAgent({ method: "GET", path: `${API}/ai/clients${refresh ? "?refresh=true" : ""}` }));
  } catch {
    applyAiClients({ clients: st.aiClients, refreshing: true });
  }
}

function applyAiClients(data) {
  const before = st.aiClient;
  const wasReady = aiReady();
  st.aiClients = data?.clients || [];
  st.aiLoaded = true;
  const usable = st.aiClients.filter((c) => aiState(c) === "ready").map((c) => c.id);
  // 저장된 선택이 아직 확인 중일 수 있으므로, 확실히 못 쓸 때만 다른 AI 로 바꾼다
  const mine = st.aiClients.find((c) => c.id === st.aiClient);
  if (!mine || !["ready", "checking", "unverified"].includes(aiState(mine)) || (usable.length && aiState(mine) !== "ready" && !wasReady)) {
    st.aiClient = usable[0] || mine?.id || null;
  }
  renderAiClients();
  renderAiGate();
  updateSteps();
  if (before !== st.aiClient || !els.aiModel.options.length || !st.modelsLoaded) {
    st.modelsLoaded = true;
    void loadAiModels();
  }
  // 로그인 여부를 알려주지 않는 AI 는, 고른 상태이거나 쓸 수 있는 AI 가 없을 때만 짧은 시험 질문으로 확인한다
  const unverified = st.aiClients.find((c) => aiState(c) === "unverified" && (c.id === st.aiClient || !usable.length));
  if (unverified && !st.probed.has(unverified.id)) {
    st.probed.add(unverified.id);
    void probeAi(unverified.id);
  }
  if (aiReady()) {
    window.__itzSetupHold = false; // 1단계 통과 → 공용 설치 패널이 Premotion 을 자동으로 설치한다
    if (!wasReady) {
      void checkReadiness().catch(() => {});
      void openLastProject();
    }
  }
  clearTimeout(st.aiTimer);
  if (data?.refreshing || !aiReady()) st.aiTimer = setTimeout(() => void loadAiClients(), data?.refreshing ? 2000 : 10000);
}

/* AI 를 고르면 그 AI 의 모델 목록을 받아 드롭다운에 채운다. 고른 모델은 AI 별로 기억. */
async function loadAiModels() {
  const client = st.aiClient;
  const sel = els.aiModel;
  const fill = (rows) => {
    sel.replaceChildren(new Option(t("aiModelDefault", "기본 모델"), ""));
    rows.forEach((m) => sel.append(new Option(m.name || m.id, m.id)));
    const saved = lsGet(`${LS.model}:${client}`) || "";
    st.aiModel = rows.some((m) => m.id === saved) ? saved : "";
    sel.value = st.aiModel;
  };
  fill([]);
  sel.disabled = !client;
  if (!client) return;
  try {
    const res = await requestAgent({ method: "GET", path: `${API}/ai/models?client=${encodeURIComponent(client)}` });
    if (client === st.aiClient) fill(res.models || []);
  } catch {
    /* 목록을 못 받아도 기본 모델로 진행 */
  }
}

function renderAiClients() {
  const list = st.aiClients.length ? st.aiClients : Object.keys(AI_LABEL).map((id) => ({ id, installed: false }));
  els.aiClients.replaceChildren(
    ...list.map((c) => {
      const b = document.createElement("button");
      b.type = "button";
      const state = aiState(c);
      b.className = `${c.id === st.aiClient ? "is-on" : ""}${state === "ready" ? "" : " is-blocked"}`;
      b.disabled = !c.installed;
      b.title = c.message || "";
      b.innerHTML = "<span></span><small></small>";
      b.querySelector("span").textContent = AI_LABEL[c.id] || c.id;
      b.querySelector("small").textContent = aiStateText(state);
      b.addEventListener("click", () => {
        st.aiClient = c.id;
        lsSet(LS.ai, c.id);
        renderAiClients();
        void loadAiModels();
        updateSteps();
        if (["unverified", "quota", "error"].includes(aiState(c))) void probeAi(c.id);
      });
      return b;
    }),
  );
  els.aiHint.textContent = list.some((c) => c.installed)
    ? t("aiHint", "내 PC에 로그인된 AI CLI를 씁니다. 요금은 각 AI 구독에서 나갑니다.")
    : t("aiNone", "설치된 AI CLI 가 없습니다. 트레이 → AI MCP 설정에서 설치·로그인하세요.");
}

/* ── 프로젝트 ─────────────────────────────────────────────────────── */

async function pickVideo() {
  if (!st.agentOk) return showInstallAgentDialog(agentInstallDialogOptions());
  const data = await requestAgent({ method: "POST", path: AGENT_PICK_SUBTITLE_MEDIA }); // 영상과 음원을 함께 고르는 창
  const path = data?.video_path || data?.path || "";
  if (path) els.videoPath.value = path;
}

async function readTextFile(file) {
  const buf = await file.arrayBuffer();
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(buf).replace(/^﻿/, "");
  } catch {
    return new TextDecoder("euc-kr").decode(buf);
  }
}

async function createProject() {
  const video = els.videoPath.value.trim();
  if (!video) {
    await pickVideo();
    if (!els.videoPath.value.trim()) return;
    return createProject();
  }
  const body = { video_path: video };
  if (st.srtText) Object.assign(body, { srt_text: st.srtText, srt_name: st.srtName });
  const res = await requestAgent({ method: "POST", path: `${API}/project/init`, json: body });
  await openProject(res.project_id);
  void loadRecent();
}

async function waitPreprocess(pid) {
  els.drop.hidden = true;
  els.initProgress.hidden = false;
  for (;;) {
    const r = await requestAgent({ method: "GET", path: `${API}/project/${pid}/revision` });
    els.initBar.style.width = `${r.progress || 0}%`;
    els.initText.textContent = r.message || "";
    if (r.phase === "ready") break;
    if (r.phase === "failed") throw new Error(r.message || "전처리 실패");
    await new Promise((res) => setTimeout(res, 800));
  }
  els.initProgress.hidden = true;
}

async function openProject(pid) {
  stopPolling();
  await requestAgent({ method: "POST", path: `${API}/project/${pid}/open` });
  st.pid = pid;
  lsSet(LS.last, pid);
  const first = await requestAgent({ method: "GET", path: `${API}/project/${pid}` });
  if (first.project.phase !== "ready") await waitPreprocess(pid);
  const data = await requestAgent({ method: "GET", path: `${API}/project/${pid}?include=subs,waveform` });
  st.project = data.project;
  st.analysis = data.analysis || null;
  st.subs = Object.entries(data.subs || {}).map(([n, s]) => ({ n: Number(n), ...s })).sort((a, b) => a.n - b.n);
  st.waveform = data.waveform?.levels || [];
  st.design = data.design || null;
  st.resume = data.resume || null;
  st.credits = data.credits || {};
  st.sel = null;
  const said = st.resume?.directives || st.design?.directives;
  if (said && !els.directives.value) els.directives.value = said;
  void loadReferences();
  void loadUserImages();
  els.recent.value = pid;
  els.videoPath.value = st.project.source_path || st.project.video_path || "";
  els.srtName.value = st.project.srt_name || "";
  els.drop.hidden = true;
  els.video.src = `${getAgentOrigin()}${API}/media/${encodeURIComponent(pid)}`;
  els.video.load();
  els.stage.style.aspectRatio = `${st.project.w} / ${st.project.h}`;
  els.stage.style.setProperty("--ar", String(st.project.w / st.project.h));
  for (const layer of [els.fxRoot, els.fullRoot]) {
    layer.style.width = `${st.project.w}px`;
    layer.style.height = `${st.project.h}px`;
  }
  fitLayers();
  setView(st.design ? st.view : "design");
  refreshAll();
  if (data.job?.state === "running") {
    applyJob(data.job);
    void pollJob(data.job.job_id);
  }
  if (data.render_job) void runRender(data.render_job).catch(showError); // 내보내는 중에 창을 닫았다 열었다
  startPolling();
}

async function loadRecent() {
  try {
    const data = await requestAgent({ method: "GET", path: `${API}/projects?limit=15` });
    const keep = st.pid || "";
    els.recent.replaceChildren(new Option(t("recent", "최근 프로젝트"), ""));
    for (const p of data.projects || []) {
      if (p.phase !== "ready") continue;
      const dur = p.duration_sec ? ` · ${fmtSec(p.duration_sec).replace(/\.\d+$/, "")}` : "";
      els.recent.appendChild(new Option(`${p.video_name || p.id}${dur} · ${String(p.created || "").slice(5, 16).replace("T", " ")}`, p.id));
    }
    els.recent.value = keep;
    return data;
  } catch {
    return null;
  }
}

/* 다른 곳(MCP·다른 탭)에서 설계서가 바뀌면 다시 읽는다 */
function startPolling() {
  stopPolling();
  st.pollTimer = setInterval(async () => {
    if (!st.pid || document.hidden || st.job?.state === "running") return;
    try {
      const r = await requestAgent({ method: "GET", path: `${API}/project/${st.pid}/revision` });
      if ((st.design?.revision || 0) !== r.revision) await reloadDesign();
    } catch {
      /* 다음 주기 */
    }
  }, 2000);
}

function stopPolling() {
  clearInterval(st.pollTimer);
}

async function reloadDesign() {
  const data = await requestAgent({ method: "GET", path: `${API}/project/${st.pid}` });
  st.design = data.design || null;
  st.resume = data.resume || null;
  st.credits = data.credits || {};
  renderer.invalidate();
  refreshAll();
}

/* ── AI 작업 (설계 · 수정) ─────────────────────────────────────────── */

const stepLabel = (key) => ({ style: t("jobStyle", "참고 영상 분석"), judge: t("jobJudge", "소스 판단"), assets: t("jobAssets", "자료 찾기"), scenes: t("jobScenes", "장면 설계"), review: t("jobReview", "화면 점검") }[key] || key);

function applyJob(job) {
  st.job = job;
  const running = job?.state === "running";
  els.jobCancel.hidden = !running;
  if (job) {
    const now = Date.now() / 1000;
    const stepTxt = (job.steps || [])
      .map((s) => {
        const mark = s.state === "done" ? "✓" : s.state === "running" ? `… ${s.message && s.key !== "style" ? `${s.message} · ` : ""}${Math.round(now - (s.started || now))}초` : s.state === "failed" ? "✗" : "";
        return `${stepLabel(s.key)}${mark ? ` ${mark}` : ""}`;
      })
      .join(" → ");
    els.jobMsg.textContent = running ? `${job.client_name} · ${stepTxt}` : `${job.client_name} · ${job.message || ""}`;
    els.jobMsg.classList.toggle("is-error", job.state === "failed");
  }
  renderJobPanel(job);
  updateSteps();
}

/* 설계·수정이 도는 동안 작업 영역 가운데에 크게 보여 준다 (상태 바 한 줄로는 안 보인다) */
function renderJobPanel(job) {
  const running = job?.state === "running";
  els.jobPanel.hidden = !running || Boolean(job.preview_ready); // 첫 장면들이 나오면 설계서를 보여 준다
  if (els.jobPanel.hidden) return;
  const now = Date.now() / 1000;
  const total = Math.max(0, Math.round(now - (job.created || now)));
  els.jobTitle.textContent = job.kind === "edit" ? t("jobEdit", "AI 가 장면을 고치는 중입니다") : t("jobDesign", "AI 가 설계하는 중입니다");
  const dur = st.project?.duration_sec ? fmtSec(st.project.duration_sec).replace(/\.\d+$/, "") : "";
  els.jobSub.textContent = `${job.client_name} · ${dur ? `영상 ${dur} · ` : ""}${st.subs.length ? `자막 ${st.subs.length}줄 · ` : ""}${total}초 경과`;
  els.jobSteps.replaceChildren(
    ...(job.steps || []).map((s) => {
      const li = document.createElement("li");
      li.className = `is-${s.state}`;
      const sec = s.state === "running" ? `${s.message ? `${s.message} · ` : ""}${Math.round(now - (s.started || now))}초` : s.state === "done" ? `✓ ${s.elapsed ?? ""}초 ${s.message || ""}` : s.state === "failed" ? `✗ ${s.message || ""}` : "대기";
      li.innerHTML = "<span></span><span></span>";
      li.firstChild.textContent = stepLabel(s.key);
      li.lastChild.textContent = sec;
      return li;
    }),
  );
  els.jobHint.textContent =
    job.kind === "edit"
      ? t("jobHintEdit", "장면 하나에 보통 30초~1분 걸립니다.")
      : t("jobHint", "참고 영상은 처음 한 번만 전체를 분석하고 다음부터는 저장된 결과를 씁니다. 이 창을 닫아도 작업은 계속되고, 다시 열면 이어서 보입니다.");
}

async function pollJob(jobId) {
  clearTimeout(st.jobTimer);
  try {
    const job = await requestAgent({ method: "GET", path: `${API}/design/${jobId}` });
    const said = (j) => (j?.steps || []).map((s) => `${s.state}${s.key === "scenes" ? s.message || "" : ""}`).join("|");
    const moved = said(job) !== said(st.job);
    applyJob(job);
    if (moved && job.steps?.[0]?.key === "style" && job.steps[0].state === "done") void loadReferences();
    if (moved && job.preview_ready && job.state === "running") {
      await reloadDesign();
      setView(st.view);
    }
    if (job.state === "running") {
      st.jobTimer = setTimeout(() => void pollJob(jobId), 1000);
      return;
    }
    setAgentLongOperationActive(false);
    await reloadDesign();
    renderReferences();
    if (job.state === "done" && job.kind === "edit") {
      const seg = st.design?.segments.find((x) => x.id === st.sel);
      if (seg) seekFrame(seg.from);
      setView(st.view);
    } else if (job.state === "done") {
      setView("design");
      els.doc.scrollTop = 0;
    }
    if (job.state === "failed") showError(job.message);
  } catch {
    st.jobTimer = setTimeout(() => void pollJob(jobId), 2500);
  }
}

/** 멈춘 설계를 이어 갈 수 있는가. 지시를 고쳤으면 처음부터 해야 한다. */
const canResume = () => Boolean(st.resume) && els.directives.value.trim() === (st.resume.directives || "");

async function runDesign(fresh = false) {
  if (!st.pid || st.job?.state === "running") return;
  if ((fresh || !canResume()) && (st.design || st.resume) && !confirm(t("redoConfirm", "지금 설계서를 버리고 새로 만듭니다. 계속할까요?"))) return;
  // 서버 응답 전에도 바로 「설계서 작성 중」을 띄운다
  setView("design");
  renderJobPanel({ state: "running", kind: "design", client_name: AI_LABEL[st.aiClient] || "", created: Date.now() / 1000, steps: [
    { key: "style", state: "running", started: Date.now() / 1000 }, ...["judge", "assets", "scenes", "review"].map((key) => ({ key, state: "queued" }))] });
  let job;
  try {
    job = await requestAgent({
      method: "POST",
      path: `${API}/project/${st.pid}/design`,
      json: { client: st.aiClient, model: st.aiModel, effort: st.aiEffort, directives: els.directives.value, fresh },
    });
  } catch (err) {
    renderJobPanel(null);
    throw err;
  }
  setAgentLongOperationActive(true);
  applyJob(job);
  void pollJob(job.job_id);
}

/** 고른 장면만 다시 만든다. over: {sid, request, source, search} */
async function runEdit(over = {}) {
  const request = String(over.request ?? els.editInput.value).trim();
  if (!st.pid || !(request || over.source || over.search)) return;
  const range = over.sid ? null : st.range;
  const rng = range ? { start_frame: range.a, end_frame: range.b } : {};
  const job = await requestAgent({
    method: "POST",
    path: `${API}/project/${st.pid}/design/edit`,
    json: { client: st.aiClient, model: st.aiModel, effort: st.aiEffort, request, segment_id: over.sid || (range ? null : st.sel), frame: currentFrame(), source: over.source || null, search: Boolean(over.search), ...rng },
  });
  els.editInput.value = "";
  if (over.sid) st.sel = over.sid;
  followJob(job);
}

function followJob(job) {
  if (!job.job_id) { // AI 없이 바로 끝난 수정
    st.design = job.design;
    renderer.invalidate();
    refreshAll();
    return;
  }
  applyJob(job);
  void pollJob(job.job_id);
}

async function applyDesign() {
  const res = await requestAgent({ method: "POST", path: `${API}/project/${st.pid}/design/apply?value=true` });
  st.design = res.design;
  setView("preview");
  if (st.sel) {
    const seg = st.design.segments.find((s) => s.id === st.sel);
    if (seg) seekFrame(seg.from);
  }
  refreshAll();
}

/* ── 단계 버튼 · 상태 ─────────────────────────────────────────────── */

/** 설계 버튼 아래 한 줄: 멈춘 곳, 또는 긴 영상을 시작하기 전에 얼마나 걸릴지. */
function renderLongHint(resume, before) {
  const sec = st.project?.duration_sec || 0;
  let text = "";
  if (resume) {
    const { stage, done, total } = st.resume;
    text = `${t("resumeAt", "멈춘 곳")}: ${stepLabel(stage)}${total && stage !== "assets" ? ` ${done}/${total}` : ""}`;
  } else if (before && sec >= LONG_SEC) {
    text = t("longHint", "{len} 영상은 장면이 {scenes}개쯤 나오고 {time} 걸립니다. AI 사용량도 많아 도중에 사용 한도에 걸릴 수 있습니다. 멈춰도 끝난 부분은 저장되고 「이어서 설계」로 이어집니다.")
      .replace("{len}", fmtSec(sec).replace(/\.\d+$/, "")).replace("{scenes}", String(Math.round(sec / SCENE_SEC / 10) * 10)).replace("{time}", aboutTime(sec * WORK_RATE));
  }
  els.longHint.hidden = !text;
  els.longHint.textContent = text;
}

function aboutTime(sec) {
  const half = Math.max(1, Math.round(sec / 1800)); // 30분 단위
  if (half < 2) return t("aboutHalf", "30분쯤");
  return t("aboutHours", "{n}시간쯤").replace("{n}", String(half / 2));
}

function updateSteps() {
  const running = st.job?.state === "running";
  const hasProject = Boolean(st.project && st.project.phase === "ready");
  const hasDesign = Boolean(st.design?.segments?.length);
  const applied = Boolean(st.design?.applied);
  const locked = !canAddFiles();
  for (const el of [els.videoPath, els.pickVideo, els.srtFile, els.load, els.recent, els.drop]) el.disabled = locked;
  els.videoPath.closest(".mg-paths").classList.toggle("is-locked", locked);
  const hasRefs = st.refs.length > 0;
  els.btnDesign.disabled = !hasProject || !hasRefs || !pickedAiReady() || !st.ready || running;
  const resume = !running && canResume();
  els.btnDesign.querySelector("span").textContent = resume ? t("stepResume", "이어서 설계") : hasDesign ? t("stepRedesign", "처음부터 다시 설계") : t("stepDesign", "설계");
  els.btnFresh.hidden = !resume;
  els.btnFresh.disabled = els.btnDesign.disabled;
  renderLongHint(resume, hasProject && !running && !hasDesign);
  els.btnRef.disabled = !st.pid || !st.agentOk || running || st.refs.length >= st.refMax;
  els.btnRef.classList.toggle("mg-btn--primary", hasProject && !hasRefs);
  els.btnApply.hidden = !hasDesign || applied; // 새 설계는 저절로 적용된다. 적용 전에 멈춘 이전 방식 설계서만 해당
  els.btnApply.disabled = running;
  els.btnRender.disabled = !applied || running || !st.agentOk || !st.ready;
  els.btnUimg.disabled = !st.pid || !st.agentOk;
  els.btnOpenDir.disabled = !st.pid || !st.agentOk; // 프로젝트가 열려 있으면 언제든 폴더를 열 수 있다
  els.btnDesign.classList.toggle("is-next", hasProject && hasRefs && (!hasDesign || resume));
  els.btnApply.classList.toggle("is-next", hasDesign && !applied);
  els.btnRender.classList.toggle("is-next", applied && !resume);
  els.btnDesign.classList.toggle("is-done", hasDesign && !resume);
  els.editInput.disabled = !canEdit();
  updateStepsEditOnly();
  let msg = t("msg1", "3단계: 영상(MP4)과 자막(SRT)을 불러오세요.");
  if (st.agentOld) msg = t("oldTitle", "에이전트를 업데이트해 주세요");
  else if (st.agentOk && st.aiLoaded && !aiReady() && !hasProject) msg = t("msgAi", "1단계: 설계에 쓸 AI를 연결해 주세요.");
  else if (st.agentOk && aiReady() && !st.ready && !hasProject) msg = st.installFailed ? t("msgInstallFail", "2단계: 설치하지 못했습니다. 오른쪽 아래에서 이유를 보고 다시 시도해 주세요.") : t("msgInstall", "2단계: 필요한 프로그램을 설치하고 있습니다.");
  if (running) msg = t("msgRun", "AI 가 작업하고 있습니다.");
  else if (resume) msg = t("msgResume", "설계가 중간에 멈춰 있습니다. 「이어서 설계」를 누르면 끝난 부분은 건너뛰고 계속합니다.");
  else if (hasProject && !hasDesign && !hasRefs) msg = t("msgRef", "4단계: 스타일을 따라 할 참고 영상을 추가해 주세요.");
  else if (hasProject && !hasDesign) msg = t("msg2", "5단계: 「설계」를 누르세요. 참고 영상을 분석하고 장면을 만듭니다.");
  else if (hasDesign && !isV3()) msg = t("msgOld", "이전 방식 설계서입니다. 보기와 내보내기만 됩니다. 고치려면 참고 영상을 넣고 새로 설계하세요.");
  else if (hasDesign) msg = t("msg4", "7단계: 미리보기에서 확인하고, 고칠 장면은 아래에 요청하세요. 끝나면 「MP4 내보내기」.");
  els.stepMsg.textContent = msg;
}

function refreshAll() {
  const p = st.project;
  const d = st.design;
  els.stDuration.textContent = p?.duration_sec ? fmtSec(p.duration_sec).replace(/\.\d+$/, "") : "-";
  els.stSubs.textContent = st.subs.length ? st.subs.length + t("linesN", "줄") : "-";
  els.stSegs.textContent = (d ? d.segments.length : 0) + t("scenesN", "개");
  els.stRes.textContent = p?.w ? `${p.w}×${p.h} · ${(p.fps?.value || 30).toFixed(2)}` : "-";
  const running = st.job?.state === "running";
  els.stDesign.textContent = running ? t("stWorking", "작성 중") : d ? t("stDone", "완료") : t("stIdle", "대기");
  els.stDesign.className = running ? "is-run" : d ? "is-ok" : "";
  els.stApply.textContent = d?.applied ? t("stOn", "적용됨") : t("stOff", "미적용");
  els.stApply.className = d?.applied ? "is-ok" : "";
  renderDoc();
  drawTimeline();
  updateEditTarget();
  updateSteps();
}

/* ── 보기 전환 ────────────────────────────────────────────────────── */

function setView(view) {
  st.view = view;
  for (const b of document.querySelectorAll(".mg-view__btn")) b.classList.toggle("is-on", b.dataset.view === view);
  const has = Boolean(st.project);
  els.doc.hidden = !has || view !== "design";
  els.preview.hidden = !has || view !== "preview";
  if (view !== "preview") els.video.pause();
  else renderer.invalidate();
  requestAnimationFrame(() => {
    fitLayers();
    drawTimeline();
  });
  updateEditTarget();
  updateSteps();
}

/* ── 설계서 화면 ─────────────────────────────────────────────────── */

const secondsOf = (list) => fmtSec(list.reduce((a, s) => a + s.durationInFrames, 0) / fps()).replace(/\.\d+$/, "");
const segColor = (s) => (s.source ? SOURCES[s.source] : { FULL: SOURCES.GRAPHIC, OVERLAY: SOURCES.SOURCE }[s.type] || SOURCES.NONE);

/* 설계서의 작은 그림: 그 장면의 실제 모습을 미리보기와 같은 코드로 그린다. 화면에 들어올 때 한 번만. */
const thumbWatch = new IntersectionObserver((entries) => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    thumbWatch.unobserve(e.target);
    const seg = st.design?.segments.find((s) => s.id === e.target.dataset.sid);
    if (seg) drawThumb(e.target, seg);
  }
}, { rootMargin: "300px" });

function drawThumb(box, seg) {
  const d = st.design;
  if (seg.type !== "FULL" || d.version !== 3) {
    const img = document.createElement("img");
    img.alt = "";
    img.src = `${getAgentOrigin()}${API}/project/${encodeURIComponent(st.pid)}/design/thumb/${encodeURIComponent(seg.id)}?r=${d.revision}`;
    img.onerror = () => img.remove();
    box.querySelector(".mg-zoom").prepend(img);
  }
  if (d.version !== 3 || seg.type === "NONE") return;
  const [fxRoot, fullRoot] = box.querySelectorAll(".mg-layer");
  for (const layer of [fxRoot, fullRoot]) layer.style.cssText = `width:${d.width}px;height:${d.height}px;transform:scale(${box.clientWidth / d.width});overflow:hidden`;
  new DesignRenderer({ zoomBox: box.querySelector(".mg-zoom"), fxRoot, fullRoot }).render(d, seg.from + Math.floor(seg.durationInFrames * 0.6));
}

function textEl(tag, cls, text) {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = text;
  return el;
}

function renderDoc() {
  const d = st.design;
  els.docSummary.hidden = !d;
  if (!d) {
    const empty = document.createElement("li");
    empty.className = "mg-scene is-empty";
    empty.textContent = st.job?.state === "running" ? t("docWorking", "AI 가 설계서를 쓰는 중입니다…")
      : st.refs.length ? t("docEmpty", "아직 설계서가 없습니다. 왼쪽 아래 「설계」를 누르세요.")
      : t("docEmptyRef", "왼쪽 「② 참고 영상」에 스타일을 따라 할 영상 파일을 추가해 주세요.");
    els.docList.replaceChildren(empty);
    return;
  }
  const segs = d.segments;
  const kinds = Object.keys(SOURCES).map((k) => [k, segs.filter((s) => (s.source || (s.type === "FULL" ? "GRAPHIC" : s.type === "OVERLAY" ? "SOURCE" : "NONE")) === k)]).filter(([, list]) => list.length);
  els.docStats.replaceChildren(...kinds.map(([k, list]) => {
    const div = document.createElement("div");
    div.className = "mg-doc__stat";
    div.style.borderTopColor = SOURCES[k];
    div.append(textEl("small", "", sourceName(k)), textEl("b", "", String(list.length)), textEl("span", "", secondsOf(list)));
    return div;
  }));
  els.docBar.replaceChildren(...segs.map((s) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = `mg-doc__seg${s.id === st.sel ? " is-sel" : ""}`;
    b.style.cssText = `flex-grow:${s.durationInFrames};background:${segColor(s)}`;
    b.title = `${s.id} · ${fmtSec(s.from / fps())} · ${s.idea || s.title || ""}`;
    b.setAttribute("aria-label", b.title);
    b.addEventListener("click", () => selectSeg(s.id, true));
    return b;
  }));
  thumbWatch.disconnect();
  els.docList.replaceChildren(...segs.map((s) => sceneCard(s)));
}

/** 장면 하나: 실제 모습 · 대사 · 화면 아이디어 · 소스와 그 까닭 · 쓴 자료 · 확인할 점 */
function sceneCard(s) {
  const F = fps();
  const li = document.createElement("li");
  li.className = `mg-scene${s.id === st.sel ? " is-sel" : ""}`;
  li.id = `seg-${s.id}`;
  li.style.borderLeftColor = segColor(s);
  li.innerHTML = '<div><div class="mg-scene__thumb"><div class="mg-zoom"><div class="mg-layer"></div></div><div class="mg-layer"></div></div><div class="mg-scene__time"></div></div><div class="mg-scene__body"><div class="mg-scene__head"></div></div>';
  const box = li.querySelector(".mg-scene__thumb");
  box.dataset.sid = s.id;
  thumbWatch.observe(box);
  li.querySelector(".mg-scene__time").textContent = `${fmtSec(s.from / F)} – ${fmtSec((s.from + s.durationInFrames) / F)} · ${(s.durationInFrames / F).toFixed(1)}${t("sec", "초")}`;
  const head = li.querySelector(".mg-scene__head");
  const body = li.querySelector(".mg-scene__body");
  head.append(textEl("span", "mg-scene__id", s.id));
  if (isV3() && !["head", "tail"].includes(s.id)) {
    const sel = document.createElement("select");
    sel.className = "mg-scene__type";
    sel.title = t("sourceTip", "소스를 바꾸면 이 장면만 다시 설계합니다");
    sel.setAttribute("aria-label", t("sourceLabel", "장면 소스"));
    // 음원만 있는 작업에는 보여 줄 원본 화면이 없다
    sel.append(...Object.keys(SOURCES).filter((k) => !st.project?.blank || (k !== "SOURCE" && k !== "NONE")).map((k) => new Option(sourceName(k), k)));
    sel.value = s.source;
    sel.disabled = !canEdit();
    sel.addEventListener("click", (ev) => ev.stopPropagation());
    sel.addEventListener("change", () => void runEdit({ sid: s.id, source: sel.value, request: "" }).catch((err) => {
      sel.value = s.source;
      showError(err);
    }));
    const redo = smallButton(t("redesignSeg", "이 장면 다시 설계"), t("redesignTip", "아래 입력칸에 적은 요청이 있으면 함께 반영합니다"), (ev) => {
      ev.stopPropagation();
      void runEdit({ sid: s.id, request: els.editInput.value.trim() || t("redesignRequest", "같은 내용을 더 이해하기 쉽고 볼거리가 있는 화면으로 다시 만들어 주세요.") }).catch(showError);
    }, !canEdit());
    const find = smallButton(t("findAsset", "자료 찾기"), t("findAssetTip", "이 장면에 쓸 사진·영상을 웹에서 새로 찾아 다시 만듭니다. 아래 입력칸에 찾을 것을 적으면 그것을 찾습니다."), (ev) => {
      ev.stopPropagation();
      void runEdit({ sid: s.id, request: els.editInput.value.trim(), search: true }).catch(showError);
    }, !canEdit());
    find.classList.add("mg-scene__redo");
    head.append(sel, find, redo);
  } else {
    head.append(textEl("span", "mg-scene__chap", s.source ? sourceName(s.source) : s.type));
  }
  body.append(textEl("h3", "mg-scene__title", s.idea || s.title || t("untouched", "원본을 그대로 둡니다")));
  if (s.reason) body.append(textEl("p", "mg-scene__reason", s.reason));
  if (s.wanted?.what) body.append(textEl("p", "mg-scene__warn", `${t("wanted", "있으면 더 좋은 자료")}: ${s.wanted.what}${s.wanted.why ? ` — ${s.wanted.why}` : ""}`));
  for (const issue of s.issues || []) body.append(textEl("p", "mg-scene__warn", `${t("check", "확인 필요")}: ${issue}`));
  const files = [...new Set((s.elements || []).map((e) => e.asset).filter(Boolean))];
  if (files.length) {
    const row = document.createElement("div");
    row.className = "mg-scene__files";
    row.append(...files.map((f) => {
      const video = /\.(mp4|webm|mov)$/i.test(f);
      const el = document.createElement(video ? "video" : "img");
      el.src = assetSrc(f) + (video ? "#t=0.5" : "");
      el.title = f;
      if (video) {
        el.muted = true;
        el.preload = "metadata";
      } else {
        el.alt = "";
        el.loading = "lazy";
      }
      return el;
    }));
    body.append(row);
    for (const f of files) {
      const c = st.credits?.[f.split("/").pop()];
      if (c && f.startsWith("web/")) body.append(creditLine(c));
    }
  }
  const lines = st.subs.filter((x) => x.e > s.from + 2 && x.s < s.from + s.durationInFrames - 2);
  const said = document.createElement("ol");
  said.className = "mg-scene__said";
  said.append(...lines.slice(0, s.type === "NONE" ? 2 : 12).map((x) => {
    const row = document.createElement("li");
    row.append(textEl("span", "at", `#${x.n}`), x.t);
    return row;
  }));
  if (lines.length > 2 && s.type === "NONE") said.append(textEl("li", "", `… ${lines.length}${t("linesN", "줄")}`));
  body.append(said);
  const lastRequest = (s.edits || []).map((e) => e.request || e.change).filter(Boolean).pop();
  if (lastRequest) body.append(textEl("p", "mg-scene__edits", `✎ ${lastRequest}`));
  li.addEventListener("click", () => selectSeg(s.id, false));
  li.addEventListener("dblclick", () => {
    selectSeg(s.id, false);
    if (st.design?.applied) setView("preview");
    seekFrame(s.from);
  });
  return li;
}

/** 외부 자료의 출처 한 줄: 제목 · 작성자 · 이용 조건 · 원본 페이지 */
function creditLine(c) {
  const p = textEl("p", "mg-scene__credit", `${t("credit", "출처")}: ${[c.title, c.author, c.license].filter(Boolean).join(" · ")} `);
  if (/^https:\/\//.test(c.page || "")) {
    const a = document.createElement("a");
    a.href = c.page;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.textContent = c.source || t("creditPage", "원본 페이지");
    a.addEventListener("click", (ev) => ev.stopPropagation());
    p.append(a);
  }
  return p;
}

function selectSeg(sid, scroll) {
  st.sel = sid;
  const seg = st.design?.segments.find((s) => s.id === sid);
  if (seg) st.range = { a: seg.from, b: seg.from + seg.durationInFrames };
  if (seg && st.view === "preview") seekFrame(seg.from);
  for (const li of els.docList.children) li.classList.toggle("is-sel", li.id === `seg-${sid}`);
  (st.design?.segments || []).forEach((s, i) => els.docBar.children[i]?.classList.toggle("is-sel", s.id === sid));
  if (scroll && st.view === "design") $(`seg-${sid}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  updateEditTarget();
  drawTimeline();
}

function updateEditTarget() {
  if (st.range) {
    const { a: ra, b: rb } = st.range;
    els.editTarget.textContent = `${t("editRange", "선택 범위")}: ${fmtSec(ra / fps())} ~ ${fmtSec(rb / fps())} (${((rb - ra) / fps()).toFixed(1)}${t("sec", "초")})`;
    els.editTarget.classList.add("is-set");
  } else {
    const seg = st.design?.segments.find((s) => s.id === st.sel);
    if (seg) {
      els.editTarget.textContent = `${t("editSel", "선택 대상")}: ${seg.id}`;
      els.editTarget.classList.add("is-set");
    } else {
      els.editTarget.textContent = t("editNone", "선택 대상: 없음");
      els.editTarget.classList.remove("is-set");
    }
  }
  updateStepsEditOnly();
}

const canEdit = () => isV3() && Boolean(st.design.segments.length) && st.job?.state !== "running" && pickedAiReady();

function updateStepsEditOnly() {
  els.editBtn.disabled = !canEdit() || !(st.range || st.sel) || !els.editInput.value.trim();
}

/* ── 미리보기 ─────────────────────────────────────────────────────── */

function fitLayers() {
  if (!st.project) return;
  const k = els.stage.clientWidth / st.project.w;
  for (const layer of [els.fxRoot, els.fullRoot]) layer.style.transform = `scale(${k})`;
}

let lastFrame = -1;
function tick() {
  requestAnimationFrame(tick);
  if (!st.project) return;
  const frame = currentFrame();
  els.tc.textContent = timecode(frame);
  if (st.view !== "preview") return;
  const on = Boolean(st.design?.applied);
  els.pvOff.hidden = on || !st.design;
  renderer.enabled = on;
  renderer.render(on ? st.design : null, frame, `${st.design?.revision || 0}`, !els.video.paused);
  if (frame === lastFrame) return;
  lastFrame = frame;
  const segs = st.design?.segments || [];
  const idx = st.design ? findSegment(st.design, frame) : -1;
  const seg = segs[idx];
  if (seg && !els.video.paused && st.sel !== seg.id) {
    st.sel = seg.id;
    updateEditTarget();
  }
  els.segCur.textContent = seg ? `${t("cur", "현재 장면")} ${seg.id} · ${sourceName(seg.source || seg.type)}` : "";
  els.segPrev.textContent = segs[idx - 1] ? `◀ ${segs[idx - 1].id}` : "◀";
  els.segNext.textContent = segs[idx + 1] ? `${segs[idx + 1].id} ▶` : "▶";
  els.segPrev.disabled = !segs[idx - 1];
  els.segNext.disabled = !segs[idx + 1];
  const sec = frame / fps();
  const sub = st.subs.find((s) => s.a <= sec && sec < s.b);
  els.subNow.textContent = sub ? `#${sub.n} ${sub.t}` : "";
  drawPlayhead(frame);
}

function jumpSeg(delta) {
  const segs = st.design?.segments || [];
  const idx = findSegment(st.design, currentFrame());
  const target = segs[idx + delta];
  if (target) {
    st.sel = target.id;
    seekFrame(target.from);
    updateEditTarget();
  }
}

/* 타임라인: 구간 줄 + 비트 표시 + 자막 줄 + 파형 + 재생 위치 */
let tlBase = null;
function drawTimeline() {
  const c = els.tlCanvas;
  if (!st.project || els.preview.hidden) return;
  const dpr = window.devicePixelRatio || 1;
  const W = c.clientWidth;
  const H = c.clientHeight;
  if (!W || !H) return;
  c.width = W * dpr;
  c.height = H * dpr;
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.fillStyle = "#0a101a";
  g.fillRect(0, 0, W, H);
  const total = st.project.total_frames || 1;
  const x = (f) => (f / total) * W;
  for (const s of st.design?.segments || []) {
    g.fillStyle = segColor(s);
    g.fillRect(x(s.from), 6, Math.max(1, x(s.durationInFrames) - 1), 22);
    if (s.id === st.sel) {
      g.strokeStyle = "#fff";
      g.lineWidth = 2;
      g.strokeRect(x(s.from) + 1, 7, Math.max(1, x(s.durationInFrames) - 2), 20);
    }
    g.fillStyle = "#fff";
    g.font = "bold 10px Consolas, monospace";
    if (x(s.durationInFrames) > 18) g.fillText(s.id, x(s.from) + 3, 20);
    g.fillStyle = "#ffd166";
    for (const b of s.beats || []) g.fillRect(x(b.frame), 27, 2, 5);
  }
  g.fillStyle = "#23324a";
  for (const s of st.subs) g.fillRect(x(s.s), 38, Math.max(1, x(s.e - s.s)), 8);
  const lv = st.waveform;
  if (lv.length) {
    g.fillStyle = "#2b6f9a";
    const per = lv.length / W;
    for (let px = 0; px < W; px++) {
      const v = lv[Math.floor(px * per)] || 0;
      const hh = (v / 255) * 30;
      g.fillRect(px, 66 - hh / 2, 1, Math.max(1, hh));
    }
  }
  tlBase = g.getImageData(0, 0, c.width, c.height);
  drawPlayhead(currentFrame());
}

function drawPlayhead(frame) {
  const c = els.tlCanvas;
  if (!tlBase || !st.project) return;
  const g = c.getContext("2d");
  g.putImageData(tlBase, 0, 0);
  const dpr = window.devicePixelRatio || 1;
  const W = c.width / dpr;
  const H = c.height / dpr;
  const total = st.project.total_frames || 1;
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  if (st.range) {
    const xa = (st.range.a / total) * W;
    const xb = (st.range.b / total) * W;
    g.fillStyle = "rgba(34, 184, 255, 0.2)";
    g.fillRect(xa, 0, xb - xa, H);
    g.fillStyle = "#22b8ff";
    g.fillRect(xa - 1.5, 0, 3, H);
    g.fillRect(xb - 1.5, 0, 3, H);
    // 손잡이
    for (const x of [xa, xb]) {
      g.fillRect(x - 5, H / 2 - 14, 10, 28);
      g.fillStyle = "#06101c";
      g.fillRect(x - 1, H / 2 - 8, 2, 16);
      g.fillStyle = "#22b8ff";
    }
    g.font = "bold 11px Consolas, monospace";
    const la = fmtSec(st.range.a / fps());
    const lb = fmtSec(st.range.b / fps());
    g.fillStyle = "#e6edf7";
    g.fillText(la, Math.min(W - 60, xa + 6), H - 6);
    g.fillText(lb, Math.max(4, xb - 62), H - 6);
  }
  g.fillStyle = "#ff4d6d";
  g.fillRect((frame / total) * W, 0, 2, H);
}

/* ── 렌더 ─────────────────────────────────────────────────────────── */

function setRenderBusy(active, pct = 0, message = "") {
  els.renderOverlay.hidden = !active;
  els.renderBar.style.width = `${Math.max(0, Math.min(100, pct))}%`;
  els.renderPct.textContent = `${Math.round(pct)}%`;
  els.renderStep.textContent = message;
}

function notifyDone(s) {
  try {
    if ("Notification" in window && Notification.permission === "granted") {
      const n = new Notification(t("renderDoneTitle", "모션그래픽 MP4 렌더 완료"), { body: st.project?.video_name || "", tag: "motion-graphic-render" });
      n.onclick = () => window.focus();
    }
  } catch {
    /* 알림 실패 무시 */
  }
  void s;
}

/** running: 이미 돌고 있는 내보내기를 이어서 보여 줄 때 그 작업 번호 */
async function runRender(running = "") {
  try {
    if ("Notification" in window && Notification.permission === "default") void Notification.requestPermission();
  } catch {
    /* 미지원 */
  }
  const baseTitle = document.title;
  els.video.pause();
  setAgentLongOperationActive(true);
  try {
    setRenderBusy(true, 1, t("renderStart", "렌더 준비 중…"));
    const job = running ? { job_id: running } : await requestAgent({ method: "POST", path: `${API}/render`, json: { project_id: st.pid } });
    st.renderJob = job.job_id;
    let missed = 0; // 긴 내보내기 중에 한두 번 답을 못 들었다고 끝내지 않는다
    for (;;) {
      let s;
      try {
        s = await requestAgent({ method: "GET", path: `${API}/render/${job.job_id}` });
        missed = 0;
      } catch (err) {
        if (++missed > 20) throw err;
        await new Promise((r) => setTimeout(r, 3000));
        continue;
      }
      setRenderBusy(true, Number(s.progress || 0), s.message || "");
      document.title = `${Math.round(Number(s.progress || 0))}% · ${baseTitle}`;
      if (s.phase === "ready") {
        document.title = `✓ ${t("renderDone", "렌더 완료")} · ${baseTitle}`;
        notifyDone(s);
        sessionStorage.setItem(SS.pid, st.pid);
        sessionStorage.setItem(SS.output, s.output_path || "");
        sessionStorage.setItem(SS.name, st.project?.video_name || "");
        sessionStorage.setItem(SS.encoder, s.encoder || "");
        sessionStorage.setItem(SS.warning, s.warning || "");
        window.location.assign(new URL("download.html", window.location.href).href);
        return;
      }
      if (s.phase === "failed") throw new Error(s.message || t("renderFail", "렌더 실패"));
      await new Promise((r) => setTimeout(r, 1000));
    }
  } finally {
    if (!document.title.startsWith("✓")) document.title = baseTitle;
    st.renderJob = null;
    setRenderBusy(false);
    setAgentLongOperationActive(false);
  }
}

/* ── 이벤트 ───────────────────────────────────────────────────────── */

els.btnRef.addEventListener("click", () => void addReference().catch(showError));
els.pickVideo.addEventListener("click", () => void pickVideo().catch(showError));
els.drop.addEventListener("click", () => void createProject().catch(showError));
els.srtFile.addEventListener("change", async () => {
  const file = els.srtFile.files?.[0];
  if (!file) return;
  st.srtText = await readTextFile(file);
  st.srtName = file.name;
  els.srtName.value = file.name;
});
els.load.addEventListener("click", () => void createProject().catch(showError));
els.recent.addEventListener("change", () => {
  if (els.recent.value) void openProject(els.recent.value).catch(showError);
});
els.dirFile.addEventListener("change", async () => {
  const file = els.dirFile.files?.[0];
  if (!file) return;
  els.directives.value = await readTextFile(file);
  els.dirFile.value = "";
  els.directives.closest("details").open = true;
});
els.btnDesign.addEventListener("click", () => void runDesign().catch(showError));
els.btnFresh.addEventListener("click", () => void runDesign(true).catch(showError));
els.directives.addEventListener("input", updateSteps);
els.btnApply.addEventListener("click", () => void applyDesign().catch(showError));
els.btnRender.addEventListener("click", () => void runRender().catch(showError));
els.btnOpenDir.addEventListener("click", async () => {
  try {
    const r = await requestAgent({ method: "POST", path: `${API}/project/${st.pid}/open-dir` });
    if (!r?.ok) alert(`${t("openDirFail", "폴더를 열지 못했습니다.")}\n${r?.path || ""}`);
  } catch (err) {
    showError(err);
  }
});
els.jobStop.addEventListener("click", () => els.jobCancel.click());
els.jobCancel.addEventListener("click", async () => {
  if (st.job?.job_id) await requestAgent({ method: "POST", path: `${API}/design/${st.job.job_id}/cancel` }).catch(() => {});
});
els.editBtn.addEventListener("click", () => void runEdit().catch(showError));
els.editInput.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !els.editBtn.disabled) void runEdit().catch(showError);
});
els.editInput.addEventListener("input", updateStepsEditOnly);
for (const b of document.querySelectorAll(".mg-view__btn")) b.addEventListener("click", () => setView(b.dataset.view));

els.play.addEventListener("click", () => (els.video.paused ? void els.video.play() : els.video.pause()));
els.video.addEventListener("play", () => (els.play.textContent = "❚❚"));
els.video.addEventListener("pause", () => {
  els.play.textContent = "▶";
  updateEditTarget();
});
els.stage.addEventListener("click", () => els.play.click());
els.segPrev.addEventListener("click", () => jumpSeg(-1));
els.segNext.addEventListener("click", () => jumpSeg(1));
/* 타임라인 드래그 = 시간 범위 선택. 누른 곳이 시작, 놓은 곳이 끝. 드래그하는 동안 미리보기가 그 시점으로 따라간다.
   놓은 뒤에는 양쪽 손잡이를 끌어 조정한다. 짧게 클릭만 하면 그 시점으로 이동 + 그 구간 선택. */
const MIN_RANGE = 15;
const drag = { mode: null, anchor: 0, startX: 0, moved: false };

function tlFrame(ev) {
  const r = els.tlCanvas.getBoundingClientRect();
  const total = st.project?.total_frames || 1;
  return Math.max(0, Math.min(total - 1, Math.round(((ev.clientX - r.left) / r.width) * total)));
}

function tlHandleAt(ev) {
  if (!st.range || !st.project) return null;
  const r = els.tlCanvas.getBoundingClientRect();
  const total = st.project.total_frames || 1;
  const xa = (st.range.a / total) * r.width;
  const xb = (st.range.b / total) * r.width;
  const x = ev.clientX - r.left;
  if (Math.abs(x - xa) <= 9) return "a";
  if (Math.abs(x - xb) <= 9) return "b";
  return null;
}

els.tl.addEventListener("pointerdown", (ev) => {
  if (!st.project || ev.button !== 0) return;
  els.tl.setPointerCapture(ev.pointerId);
  els.video.pause();
  const f = tlFrame(ev);
  const handle = tlHandleAt(ev);
  drag.startX = ev.clientX;
  drag.moved = false;
  if (handle) {
    drag.mode = handle;
  } else {
    drag.mode = "new";
    drag.anchor = f;
  }
  seekFrame(f);
});

els.tl.addEventListener("pointermove", (ev) => {
  if (!st.project) return;
  if (!drag.mode) {
    els.tl.style.cursor = tlHandleAt(ev) ? "ew-resize" : "crosshair";
    return;
  }
  const f = tlFrame(ev);
  if (Math.abs(ev.clientX - drag.startX) >= 4) drag.moved = true;
  if (!drag.moved) return;
  const total = st.project.total_frames || 1;
  if (drag.mode === "new") {
    st.range = { a: Math.min(drag.anchor, f), b: Math.max(drag.anchor, f) };
  } else if (drag.mode === "a") {
    st.range = { a: Math.min(f, st.range.b - MIN_RANGE), b: st.range.b };
  } else {
    st.range = { a: st.range.a, b: Math.min(total, Math.max(f, st.range.a + MIN_RANGE)) };
  }
  seekFrame(f); // 드래그하는 위치의 장면이 미리보기에 바로 나온다
  updateEditTarget();
  drawPlayhead(f);
});

function endDrag(ev) {
  if (!drag.mode) return;
  const mode = drag.mode;
  drag.mode = null;
  if (mode === "new" && !drag.moved) {
    // 클릭: 그 시점으로 이동 + 그 구간 선택(범위 = 구간 전체)
    const f = tlFrame(ev);
    seekFrame(f);
    const idx = st.design ? findSegment(st.design, f) : -1;
    if (idx >= 0) {
      const seg = st.design.segments[idx];
      st.sel = seg.id;
      st.range = { a: seg.from, b: seg.from + seg.durationInFrames };
    }
  } else if (st.range && st.range.b - st.range.a < MIN_RANGE) {
    st.range = { a: st.range.a, b: Math.min(st.project.total_frames, st.range.a + MIN_RANGE) };
  }
  updateEditTarget();
  drawTimeline();
  els.editInput.focus();
}
els.tl.addEventListener("pointerup", endDrag);
els.tl.addEventListener("pointercancel", () => {
  drag.mode = null;
});
document.addEventListener("keydown", (ev) => {
  if (st.view !== "preview" || ev.target.closest("input, textarea, select")) return;
  if (ev.key === "Escape" && st.range) {
    st.range = null;
    st.sel = null;
    updateEditTarget();
    drawTimeline();
  } else if (ev.code === "Space") {
    ev.preventDefault();
    els.play.click();
  } else if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") {
    ev.preventDefault();
    seekFrame(Math.max(0, currentFrame() + (ev.key === "ArrowLeft" ? -1 : 1) * (ev.shiftKey ? Math.round(fps()) : 1)));
  }
});
els.renderCancel.addEventListener("click", async () => {
  if (st.renderJob) await requestAgent({ method: "POST", path: `${API}/render/${st.renderJob}/cancel` }).catch(() => {});
});
new ResizeObserver(() => {
  fitLayers();
  drawTimeline();
}).observe(els.stage);
setInterval(() => {
  if (st.job?.state === "running") applyJob(st.job); // 경과 초
}, 1000);
document.addEventListener("itz:lang-change", () => {
  renderReferences();
  renderRefStyle();
  refreshAll();
});
window.addEventListener("itz:ai-setup-ready", () => void checkReadiness().catch(() => {}));

/** 에이전트에 연결되면 한 번: AI 연결 확인 → (통과하면) 설치 → 마지막 프로젝트 열기 */
async function startSteps() {
  if (st.started) return;
  st.started = true;
  void checkCutout();
  await Promise.all([checkReadiness().catch(() => {}), loadAiClients(), loadRecent()]);
}

async function openLastProject() {
  if (st.pid) return;
  const last = lsGet(LS.last);
  const recent = await loadRecent();
  if (!st.pid && last && (recent?.projects || []).some((p) => p.id === last && p.phase === "ready")) await openProject(last).catch(console.warn);
}

els.aiGateRetry.addEventListener("click", () => {
  if (st.agentOld) return askUpdateAgain();
  st.probed.clear();
  void loadAiClients(true);
});
window.addEventListener("focus", () => {
  if (st.agentOk && st.aiLoaded && !aiReady()) void loadAiClients(true); // 설정 화면에서 돌아오면 바로 다시 확인
});

/** MP4 와 같은 글꼴 파일로 미리보기를 그린다 */
function loadFonts() {
  for (const [family, weight, file] of [["Pretendard", "700", "Pretendard-Bold.otf"], ["Pretendard", "900", "Pretendard-Black.otf"], ["JetBrains Mono", "700", "JetBrainsMono-Bold.ttf"]]) {
    const face = new FontFace(family, `url(${getAgentOrigin()}${API}/fonts/${file})`, { weight });
    face.load().then((f) => {
      document.fonts.add(f);
      renderer.invalidate();
    }).catch(() => {}); // 못 받으면 화면 글꼴로 그린다
  }
}

async function boot() {
  loadFonts();
  renderReferences();
  renderAiClients();
  updateSteps();
  void showAdSense("editorAboveWorkspace", "#editor-ad-above-path");
  void showAdSense("editorBelowExport", "#editor-ad-below-export");
  requestAnimationFrame(tick);
  startConnectionMonitor({
    onChange: (_ok, detail) => {
      setAgent(detail);
      applyConnectionStatusDot(els.connection, Boolean(detail?.ok), detail);
      els.connection.classList.add("mg-chip");
      if (!st.agentOk && detail?.error) els.connection.title = formatAgentConnectionError(detail.error);
      updateSteps();
      renderAiGate();
      if (st.agentOk && detail?.apiReady !== false) void startSteps().catch(console.warn); // 화면을 연 뒤에 에이전트가 켜진 경우
    },
  });
  try {
    await primeLocalNetworkAccess();
    const connected = await checkAgentConnection();
    setAgent(connected);
    renderAiGate();
    updateSteps();
    applyConnectionStatusDot(els.connection, Boolean(connected?.ok), connected);
    els.connection.classList.add("mg-chip");
    if (!st.agentOk || connected?.apiReady === false) return; // API 가 준비되면 위 감시가 시작한다
    await startSteps();
  } catch (err) {
    console.warn(err);
  }
}

void boot();


/* ── 내 이미지: 올려 두고 특정 자막에 넣기 ───────────────────────────── */

const assetSrc = (path) => `${getAgentOrigin()}${API}/assets/${encodeURIComponent(st.pid || "")}/${path.split("/").map(encodeURIComponent).join("/")}`;

async function loadUserImages() {
  if (!st.pid) { st.uimgs = []; renderUserImages(); return; }
  try {
    st.uimgs = (await requestAgent({ method: "GET", path: `${API}/project/${st.pid}/user-images` })).items || [];
  } catch { st.uimgs = []; }
  renderUserImages();
}

function renderUserImages() {
  if (!st.uimgs.length) { els.uimgList.replaceChildren(); return; }
  els.uimgList.replaceChildren(...st.uimgs.map((im) => {
    const li = document.createElement("li");
    const img = document.createElement("img");
    img.src = assetSrc(im.path);
    img.alt = "";
    const nm = document.createElement("span");
    nm.className = "mg-uimg__name";
    nm.textContent = im.name;
    nm.title = im.name;
    const put = document.createElement("button");
    put.type = "button";
    put.className = "mg-btn mg-btn--sm";
    put.textContent = t("uimgPut", "자막에 넣기");
    put.disabled = !isV3();
    put.title = put.disabled ? t("uimgNeedDesign", "먼저 설계서를 만들어 주세요") : "";
    put.addEventListener("click", () => openPlaceDialog(im));
    const del = document.createElement("button");
    del.type = "button";
    del.className = "mg-btn mg-btn--ghost mg-btn--sm";
    del.textContent = "✕";
    del.title = t("uimgDelete", "삭제");
    del.addEventListener("click", async () => {
      try {
        await requestAgent({ method: "DELETE", path: `${API}/project/${st.pid}/user-images/${encodeURIComponent(im.name)}` });
        await loadUserImages();
      } catch (err) { showError(err); }
    });
    li.append(img, nm, put, del);
    return li;
  }));
}

const fileToBase64 = (f) => new Promise((resolve, reject) => {
  const r = new FileReader();
  r.onload = () => resolve(String(r.result).split(",")[1] || "");
  r.onerror = () => reject(r.error);
  r.readAsDataURL(f);
});

async function uploadImages(files) {
  for (const f of files) {
    try {
      if (f.size > 10 * 1024 * 1024) throw new Error(t("uimgTooBig", "이미지는 한 장에 10MB까지 올릴 수 있습니다.") + ` (${f.name})`);
      await requestAgent({ method: "POST", path: `${API}/project/${st.pid}/user-images`, json: { name: f.name, data: await fileToBase64(f) } });
    } catch (err) { showError(err); }
  }
  await loadUserImages();
}

let placing = null;

function openPlaceDialog(im) {
  placing = im;
  els.uimgPreview.src = assetSrc(im.path);
  const opts = st.subs.map((s) => {
    const o = document.createElement("option");
    o.value = String(s.n);
    o.textContent = `#${s.n} · ${fmtSec(s.a).replace(/\.\d+$/, "")} · ${String(s.t || "").slice(0, 32)}`;
    return o;
  });
  els.uimgFrom.replaceChildren(...opts);
  els.uimgTo.replaceChildren(...opts.map((o) => o.cloneNode(true)));
  const sec = currentFrame() / fps();
  const cur = st.subs.find((s) => s.a <= sec && sec < s.b) || st.subs.find((s) => s.a >= sec) || st.subs[0];
  if (cur) { els.uimgFrom.value = String(cur.n); els.uimgTo.value = String(cur.n); }
  els.uimgCaption.value = "";
  els.uimgDialog.showModal();
}

els.btnUimg.addEventListener("click", () => els.uimgFile.click());
els.uimgFile.addEventListener("change", async () => {
  const files = [...els.uimgFile.files];
  els.uimgFile.value = "";
  if (files.length) await uploadImages(files);
});
els.uimgFrom.addEventListener("change", () => { if (Number(els.uimgTo.value) < Number(els.uimgFrom.value)) els.uimgTo.value = els.uimgFrom.value; });
els.uimgClose.addEventListener("click", () => els.uimgDialog.close());
els.uimgPlace.addEventListener("click", async () => {
  if (!placing) return;
  const sub = Number(els.uimgFrom.value);
  const subEnd = Math.max(sub, Number(els.uimgTo.value));
  els.uimgPlace.disabled = true;
  try {
    const res = await requestAgent({ method: "POST", path: `${API}/project/${st.pid}/design/place-image`,
      json: { client: st.aiClient, model: st.aiModel, effort: st.aiEffort, file: placing.name, sub, sub_end: subEnd, caption: els.uimgCaption.value.trim() } });
    els.uimgDialog.close();
    followJob(res);
  } catch (err) { showError(err); } finally { els.uimgPlace.disabled = false; }
});
