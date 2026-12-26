/**
 * 모션그래픽도구 화면 — 1 영상 올리기(내 영상 + 참고 영상) → 2 설계·미리보기(장면별 수정) → 3 저장(MP4).
 * 미리보기는 mg3-core.js composeV3 을 그대로 그리므로 최종 MP4 와 같은 화면이다. (v2 설계서는 보기와 내보내기만 된다)
 */
import {
  checkAgentConnection,
  configureBridge,
  fetchAgent,
  getAgentOrigin,
  primeLocalNetworkAccess,
  requestAgent,
  setAgentLongOperationActive,
  startConnectionMonitor,
} from "../common/bridge.js?v=lna30";
import { AGENT_PICK_VIDEO, AGENT_PICK_SUBTITLE_MEDIA } from "../common/agent-pick-endpoints.js";
import { showAdSense } from "../common/adsense.js?v=12";
import { AGENT_PORT } from "../common/agent-endpoints.js";
import { findSegment } from "./mg-core.js?v=8";
import { DesignRenderer } from "./mg-renderer.js?v=9";

configureBridge({
  origin:
    (window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost") && Number(window.location.port || "0") === AGENT_PORT
      ? window.location.origin
      : undefined,
  healthPath: "/health",
});

const API = "/api/tools/motion-graphic";
const CUT_API = "/api/tools/background-remover"; // 제품 사진 배경 지우기: 배경 제거 도구의 엔진을 같이 쓴다
const LOCATE_API = "/api/tools/silence-remover/locate-dropped"; // 끌어다 놓은 파일이 PC 어디에 있는지 찾는다 (복사하지 않는다)
const AI_SETTINGS_URL = `http://127.0.0.1:${AGENT_PORT}/settings/ai-mcp`;
/** 이 화면이 쓰는 기능(참고 영상, 장면 설계 등)이 처음 들어간 에이전트 버전 */
const MIN_AGENT_VERSION = "1.7.59";
const LS = { last: "motion-graphic:last-project", ai: "motion-graphic:ai-client", model: "motion-graphic:ai-model", effort: "motion-graphic:ai-effort" };
const LONG_SEC = 180; // 이보다 길면 시작하기 전에 사용량과 걸리는 시간을 자세히 알린다
const SCENE_SEC = 5; // 장면 하나의 평균 길이
const WORK_BASE = 900; // 길이와 상관없이 걸리는 시간(초): 참고 영상 분석, 자료 찾기
const WORK_RATE = 8; // 영상 1초를 설계하는 데 걸리는 시간(초). 실측: 34초 영상 약 21분(1.7.60). 긴 영상은 1.7.59 실측(12분 37초에 약 80분)에 늘어난 점검을 더한 어림값
const MIN_RANGE = 15; // 타임라인에서 고를 수 있는 가장 짧은 범위(프레임)
const RECENT_FEW = 3;
const AI_LABEL = { claude: "Claude Code", codex: "Codex", antigravity: "Antigravity" };
const EFFORTS = ["low", "medium", "high", "xhigh"];
const DESIGN_STEPS = ["style", "judge", "assets", "scenes", "review"];
/** 장면 소스: 색은 설계안·타임라인에서 같이 쓴다 */
const SOURCES = { GRAPHIC: "#2f9bff", PRODUCT: "#22c3a6", PHOTO: "#f5a524", VIDEO: "#f0627e", SOURCE: "#7c6cff", NONE: "#64748b" };
/** 참고 영상 분석에서 쓰는 장면 종류 → 같은 색 */
const MIX = { graphic: "GRAPHIC", product: "PRODUCT", photo: "PHOTO", video: "VIDEO", screen: "SOURCE", logo: "NONE" };

/* ── 도우미 ───────────────────────────────────────────────────────── */

const $ = (id) => document.getElementById(id);
const t = (key, fallback) => (typeof window.itzT === "function" ? window.itzT(key, fallback) : fallback);
const tf = (key, fallback, vars) => Object.entries(vars).reduce((s, [k, v]) => s.split(`{${k}}`).join(String(v)), t(key, fallback));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const get = (path) => requestAgent({ method: "GET", path });
const post = (path, json) => requestAgent({ method: "POST", path, ...(json ? { json } : {}) });

function lsGet(k) {
  try {
    return localStorage.getItem(k);
  } catch {
    return null;
  }
}
function lsSet(k, v) {
  try {
    localStorage.setItem(k, v);
  } catch {
    /* 저장 불가 */
  }
}

/** 요소 만들기. props: class, text, on(클릭), 나머지는 속성. 문구는 언제나 글자로만 넣는다. */
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  if (tag === "button") el.type = "button";
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k === "on") el.addEventListener("click", v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.filter((x) => x != null && x !== false));
  return el;
}

function icon() {
  const box = document.createElement("template");
  box.innerHTML = '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/></svg>';
  return box.content.firstChild;
}

function mm(sec) {
  const s = Math.max(0, Math.floor(sec || 0));
  const pad = (n) => String(n).padStart(2, "0");
  return s >= 3600 ? `${Math.floor(s / 3600)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}` : `${pad(Math.floor(s / 60))}:${pad(s % 60)}`;
}

const baseName = (path) => String(path || "").split(/[\\/]/).pop();
const sourceName = (id) => ({
  GRAPHIC: t("srcGraphic", "순수 그래픽"), PRODUCT: t("srcProduct", "제품컷 + 그래픽"), PHOTO: t("srcPhoto", "외부 사진 + 그래픽"),
  VIDEO: t("srcVideo", "외부 영상 + 그래픽"), SOURCE: t("srcScreen", "내 원본 화면"), NONE: t("srcNone", "원본 그대로"),
}[id] || id);
const dot = (source) => h("i", { class: "mg-dot", style: `background:${SOURCES[source]}` });

let toastTimer = 0;
function toast(message) {
  $("toast").textContent = message;
  $("toast").classList.add("is-on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").classList.remove("is-on"), 3600);
}

/** 창 하나. ok 를 주면 [취소][ok], 아니면 [닫기]. ok 를 눌렀으면 true */
function dialog(title, body, ok = "") {
  const dlg = $("dlg");
  if (dlg.open) dlg.close();
  return new Promise((resolve) => {
    const button = (text, value, cls = "") => h("button", { class: `mg-btn ${cls}`, text, on: () => dlg.close(value) });
    dlg.replaceChildren(
      h("h2", { text: title }),
      typeof body === "string" ? h("p", { text: body }) : body,
      h("div", { class: "mg-acts" }, ...(ok ? [button(t("cancel", "취소"), ""), button(ok, "ok", "is-main")] : [button(t("close", "닫기"), "", "is-main")])),
    );
    dlg.returnValue = "";
    dlg.addEventListener("close", () => resolve(dlg.returnValue === "ok"), { once: true });
    dlg.showModal();
  });
}

function showError(err) {
  void dialog(t("errTitle", "확인해 주세요"), String(err?.message || err));
}
/** 클릭 처리: 실패하면 창으로 알린다 */
const run = (fn) => (...args) => void Promise.resolve().then(() => fn(...args)).catch(showError);

/* ── 상태 ─────────────────────────────────────────────────────────── */

const st = {
  step: 1,
  agentOk: false,
  agentSeen: false, // 연결 확인이 한 번이라도 끝났는가
  agentOld: "", // 새 화면을 못 쓰는 옛 에이전트의 버전
  started: false,
  checked: false, // 설치 상태를 확인했는가
  ready: false,
  ffmpegOk: false,
  install: { pct: 0, failed: "", step: "" },
  watching: false,
  aiClients: [],
  aiLoaded: false,
  aiTimer: 0,
  probed: new Set(), // 이 화면에서 이미 시험 질문을 보낸 AI
  modelsLoaded: false,
  aiClient: lsGet(LS.ai) || null,
  aiModel: "",
  aiEffort: EFFORTS.includes(lsGet(LS.effort)) ? lsGet(LS.effort) : "",
  seq: 0, // 프로젝트를 바꿀 때마다 올라간다. 늦게 온 응답을 버리는 데 쓴다
  pid: null,
  project: null, // 준비가 끝난 프로젝트
  init: null, // 준비 중 {name, src, progress, message, error}
  srt: null, // 영상보다 먼저 고른 자막 {text, name}
  refs: [], // 참고 영상 (첫 번째가 메인)
  refMax: 5,
  waitingRefs: [], // 내 영상보다 먼저 넣은 참고 영상 {path, name}
  finding: "", // 끌어다 놓은 파일을 찾는 중인 칸
  uimgs: [],
  recents: [],
  recentAll: false,
  recentInfo: new Map(), // 프로젝트 id → {state, refs}
  subs: [],
  waveform: [],
  design: null,
  credits: {},
  resume: null, // 중간에 멈춘 설계 {stage, done, total, directives}
  view: "preview",
  sel: null,
  range: null, // 타임라인에서 끌어서 고른 시간 범위 {a, b} (프레임)
  job: null,
  jobTimer: 0,
  pollTimer: 0,
  save: null, // {pid, job_id, state: run|done, pct, message, …}
};

const video = $("video");
const stage = $("stage");
const directives = $("directives");
const editInput = $("edit-input");
const assetSrc = (path) => `${getAgentOrigin()}${API}/assets/${encodeURIComponent(st.pid || "")}/${path.split("/").map(encodeURIComponent).join("/")}`;
const renderer = new DesignRenderer({ zoomBox: $("zoom-box"), fxRoot: $("fx-root"), fullRoot: $("full-root") }, assetSrc);

const segs = () => st.design?.segments || [];
const isV3 = () => st.design?.version === 3;
const running = () => st.job?.state === "running";
const saving = () => st.save?.state === "run";
const mySave = () => (st.save?.pid === st.pid ? st.save : null);
const selected = () => segs().find((s) => s.id === st.sel) || null;
const isEdge = (s) => ["head", "tail"].includes(s.id); // 자막 앞뒤의 빈 구간: 고치지 않는다
const fps = () => st.design?.fps?.value || st.project?.fps?.value || 30;
const totalFrames = () => st.project?.total_frames || 1;
const currentFrame = () => Math.max(0, Math.floor(video.currentTime * fps() + 1e-4));
const seekFrame = (frame) => {
  st.still = null;
  video.currentTime = (frame + 0.5) / fps();
};
/** 멈춘 채 고른 장면은 요소가 다 나온 모습을 보여 준다. 재생하면 장면 처음부터 나온다. */
const stillFrame = (s) => s.from + Math.floor(s.durationInFrames * 0.85);
const showScene = (s) => {
  seekFrame(s.from);
  st.still = stillFrame(s);
};
const segName = (s) => tf("sceneN", "장면 {n}", { n: segs().indexOf(s) + 1 });
const segTitle = (s) => s.idea || s.title || t("untouched", "원본을 그대로 둡니다");
const segSource = (s) => s.source || { FULL: "GRAPHIC", OVERLAY: "SOURCE" }[s.type] || "NONE";
const linesOf = (s) => st.subs.filter((x) => x.e > s.from + 2 && x.s < s.from + s.durationInFrames - 2);
/** 설계하는 동안에는 아직 안 만든 장면에 임시 메모가 붙어 있어 표시하지 않는다 */
const hasIssue = (s) => s.issues?.length > 0 && !(running() && st.job.kind === "design");
const canEdit = () => isV3() && segs().length > 0 && !running() && !saving() && pickedAiReady();
/** 멈춘 설계를 이어 갈 수 있는가. 지시를 고쳤으면 처음부터 해야 한다. */
const canResume = () => Boolean(st.resume) && !running() && directives.value.trim() === (st.resume.directives || "");

/* ── 화면 나누기 ──────────────────────────────────────────────────── */

function gateKind() {
  if (st.agentOld) return "old";
  if (!st.agentOk || st.pid) return "";
  if (st.aiLoaded && !aiReady()) return "ai";
  return aiReady() && st.checked && !st.ready && (!st.ffmpegOk || st.install.failed) ? "install" : "";
}

/** 갈 수 있는 가장 뒤 단계 */
const reach = () => (mySave() ? 3 : segs().length || running() || st.resume ? 2 : 1);

function refresh() {
  const gate = gateKind();
  st.step = Math.min(st.step, reach());
  const step = gate ? 0 : st.step;
  const editor = step === 2 && segs().length > 0 && !(running() && st.job.kind !== "edit" && !st.job.preview_ready);
  const was = !$("step2").hidden;
  $("gate").hidden = !gate;
  $("step1").hidden = step !== 1;
  $("job-card").hidden = step !== 2 || editor;
  $("step2").hidden = !editor;
  $("step3").hidden = step !== 3;
  dodgeSideAds();
  for (const b of $("steps").children) {
    const n = Number(b.dataset.step);
    b.className = n === step ? "is-on" : step && n <= reach() ? "is-done" : "";
    b.disabled = !step || n > reach();
    b.setAttribute("aria-current", n === step ? "step" : "false");
  }
  if (!editor) video.pause();
  renderPill();
  if (gate) renderGate(gate);
  if (step === 1) renderStep1();
  if (step === 2) renderJob();
  if (editor) {
    renderControls();
    if (!was) requestAnimationFrame(() => {
      fitStage();
      drawTimeline();
      centerCard(false);
    });
  }
  if (step === 3) renderSave();
  askAds();
}

function go(step) {
  st.step = step;
  refresh();
  window.scrollTo(0, 0);
}

/** 광고는 그 단계가 실제로 보일 때 한 번만 요청한다 */
let adTimer = 0;
const asked = new Set();
function askAds() {
  clearTimeout(adTimer);
  adTimer = setTimeout(() => {
    for (const [unit, id] of [["editorAboveWorkspace", "editor-ad-above-path"], ["editorBelowExport", "editor-ad-below-export"], ["downloadTop", "ad-save-done"]]) {
      const box = $(id);
      if (asked.has(id) || !box.parentElement.offsetWidth) continue;
      asked.add(id);
      box.classList.add("is-ask");
      void showAdSense(unit, `#${id}`);
    }
  }, 800);
}

function renderPill() {
  const pill = $("pill");
  let [cls, text] = ["is-warn", ""];
  if (st.agentOld) text = t("pillOld", "업데이트 필요");
  else if (!st.agentOk) [cls, text] = st.agentSeen ? ["is-warn", t("pillAgent", "에이전트 연결 필요")] : ["is-wait", t("pillCheck", "연결 확인 중…")];
  else if (!st.aiLoaded || (!pickedAiReady() && st.aiClients.some((c) => ["checking", "unverified"].includes(aiState(c))))) [cls, text] = ["is-wait", t("pillCheck", "연결 확인 중…")];
  else if (!pickedAiReady()) text = t("pillAi", "AI 연결 필요");
  else if (st.checked && !st.ready) text = st.install.failed ? t("pillFail", "설치 실패") : tf("pillInstall", "설치하는 중 {n}%", { n: Math.round(st.install.pct) });
  else [cls, text] = ["", tf("pillReady", "준비됨 · {ai}", { ai: AI_LABEL[st.aiClient] || "" })];
  pill.className = `mg-pill ${cls}`;
  pill.textContent = text;
}

/* ── 준비: 에이전트 · AI 연결 · 설치 ───────────────────────────────── */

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
  const before = `${st.agentSeen}|${st.agentOk}|${st.agentOld}`;
  if (detail?.ok && detail.agentVersion) st.agentOld = olderThan(detail.agentVersion, MIN_AGENT_VERSION) ? detail.agentVersion : "";
  st.agentOk = Boolean(detail?.ok) && !st.agentOld;
  st.agentSeen = true;
  if (before !== `${st.agentSeen}|${st.agentOk}|${st.agentOld}`) refresh();
}

/** 닫았던 업데이트 창(agent-update-boot.js)이 다시 뜨도록 새로 연다. */
function askUpdateAgain() {
  try {
    Object.keys(sessionStorage).filter((k) => k.startsWith("itz-agent-update-shown:")).forEach((k) => sessionStorage.removeItem(k));
  } catch { /* 저장소를 못 쓰면 그냥 새로고침 */ }
  window.location.reload();
}

const openAiSettings = () => window.open(AI_SETTINGS_URL, "_blank", "noopener,noreferrer");
const aiState = (c) => c.state || (!c.installed ? "not_installed" : c.logged_in === false ? "login_required" : "ready");
const aiReady = () => st.aiClients.some((c) => aiState(c) === "ready");
const pickedAiReady = () => st.aiClients.some((c) => c.id === st.aiClient && aiState(c) === "ready");
/** 파일을 넣는 데는 AI 연결과 FFmpeg 만 있으면 된다. 나머지 설치는 뒤에서 계속된다. */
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

function renderGate(kind) {
  const say = (title, sub) => {
    $("gate-title").textContent = title;
    $("gate-sub").textContent = sub;
  };
  $("gate-list").replaceChildren();
  $("gate-open").hidden = kind !== "ai";
  $("gate-progress").hidden = kind !== "install" || Boolean(st.install.failed);
  $("gate-retry").hidden = kind === "install" && !st.install.failed;
  $("gate-retry").classList.toggle("is-main", kind !== "ai");
  if (kind === "old") {
    say(t("oldTitle", "에이전트를 업데이트해 주세요"), tf("oldSub", "이 화면은 ItMatZip 에이전트 {min} 이상에서 동작합니다. 지금 설치된 버전은 {now}입니다.", { min: MIN_AGENT_VERSION, now: st.agentOld }));
    $("gate-retry").textContent = t("oldUpdate", "업데이트하기");
    return;
  }
  if (kind === "install") {
    if (st.install.failed) say(t("installFailT", "설치하지 못했습니다"), st.install.failed);
    else say(t("installT", "처음 한 번만 준비합니다"), t("installSub", "영상을 만드는 데 필요한 프로그램을 설치하고 있습니다. 끝나면 자동으로 넘어갑니다."));
    $("gate-bar").style.width = `${st.install.pct}%`;
    $("gate-step").textContent = [st.install.step, `${Math.round(st.install.pct)}%`, st.diskFree != null ? `${t("diskFree", "남은 공간")} ${st.diskFree}GB` : ""].filter(Boolean).join(" · ");
    $("gate-retry").textContent = t("retry", "다시 시도");
    return;
  }
  const busy = st.aiClients.some((c) => ["checking", "unverified"].includes(aiState(c)));
  if (busy) say(t("gateChecking", "AI 연결을 확인하고 있습니다"), t("gateCheckingSub", "처음에는 30초쯤 걸릴 수 있습니다. 끝나면 자동으로 넘어갑니다."));
  else say(t("gateTitle", "먼저 AI를 하나 연결해 주세요"), t("gateSub", "셋 중 하나만 연결하면 됩니다. 설정을 마치고 돌아오면 자동으로 넘어갑니다."));
  $("gate-retry").textContent = t("gateRetry", "다시 확인");
  $("gate-list").replaceChildren(...st.aiClients.map((c) => {
    const state = aiState(c);
    return h("li", { class: state === "ready" ? "is-ok" : ["checking", "unverified"].includes(state) ? "is-wait" : "" },
      h("b", { text: AI_LABEL[c.id] || c.id }),
      h("span", { text: aiStateText(state) }),
      ["quota", "error"].includes(state) && h("button", { class: "mg-btn is-sm", text: t("gateTest", "다시 시험"), on: run(() => probeAi(c.id)) }),
      c.message && state !== "ready" && h("small", { text: c.message }));
  }));
}

async function probeAi(client) {
  applyAiClients(await post(`${API}/ai/check`, { client }));
}

async function checkReadiness() {
  const b = (await get(`${API}/readiness`))?.binaries || {};
  const before = `${st.checked}|${st.ready}|${st.ffmpegOk}`;
  Object.assign(st, { checked: true, ready: Boolean(b.ready), ffmpegOk: Boolean(b.ffmpeg), diskFree: b.disk_free_gb });
  if (before !== `${st.checked}|${st.ready}|${st.ffmpegOk}`) refresh();
  if (!st.ready && aiReady()) void watchInstall();
}

/** 설치는 공용 설치 패널이 시작한다. 여기서는 끝날 때까지 지켜보며 진행률을 보이고 다음 단계를 연다. */
async function watchInstall() {
  if (st.watching) return;
  st.watching = true;
  try {
    while (st.agentOk && !st.ready) {
      await wait(2000);
      try {
        const s = await get(`${API}/prepare/status`);
        await checkReadiness();
        if (st.ready) break;
        const failed = st.install.failed;
        st.install = { pct: Number(s.progress) || 0, step: s.step || s.message || "", failed: s.phase === "failed" ? s.message || t("prepFail", "환경 준비 실패") : "" };
        if (failed !== st.install.failed) refresh();
        renderPill();
        if (gateKind() === "install") renderGate("install");
        else if (st.step === 1) renderStart();
      } catch {
        /* 잠깐 끊겨도 계속 지켜본다 */
      }
    }
  } finally {
    st.watching = false;
  }
}

/** 제품 사진 배경 지우기는 용량이 커서 사용자가 누를 때만 설치한다. */
async function checkCutout() {
  try {
    const d = await get(`${CUT_API}/readiness`);
    if (!d?.ok) throw new Error();
    const ready = Boolean(d.binaries?.model_ready && d.binaries?.pip_stack);
    $("cut-state").textContent = ready
      ? t("cutReady2", "제품 사진 배경 지우기 준비됨")
      : `${d.pytorch?.gpu_detected ? "3.8GB" : "0.7GB"} · ${t("cutHint", "제품 사진의 배경을 지울 때만 필요합니다")}`;
    $("btn-cut").hidden = ready;
    $("btn-cut").disabled = false;
    $("cut-row").hidden = false;
    if (!ready) {
      const s = await get(`${CUT_API}/prepare/status`);
      if (!["not_started", "idle", "ready", "failed"].includes(s?.phase || "idle")) void watchCutout();
    }
  } catch {
    $("cut-row").hidden = true;
  }
}

async function watchCutout() {
  if (st.cutWatching) return;
  st.cutWatching = true;
  $("btn-cut").disabled = true;
  let misses = 0;
  while (misses < 5) {
    try {
      const s = await get(`${CUT_API}/prepare/status`);
      misses = 0;
      if (s.phase === "failed") {
        showError(s.message || t("cutFail", "배경 지우기 설치 실패"));
        break;
      }
      if (s.phase === "ready") break;
      $("cut-state").textContent = `${t("cutInstalling", "배경 지우기 설치 중")} ${Math.round(s.progress || 0)}%`;
    } catch {
      misses += 1; // 잠깐 끊겨도 계속 지켜본다
    }
    await wait(1500);
  }
  st.cutWatching = false;
  void checkCutout();
}

async function loadAiClients(again = false) {
  try {
    applyAiClients(await get(`${API}/ai/clients${again ? "?refresh=true" : ""}`));
  } catch {
    applyAiClients({ clients: st.aiClients, refreshing: true });
  }
}

function applyAiClients(data) {
  const before = st.aiClient;
  const wasReady = aiReady();
  const wasSame = JSON.stringify([st.aiLoaded, st.aiClient, st.aiClients]);
  st.aiClients = data?.clients || [];
  st.aiLoaded = true;
  const usable = st.aiClients.filter((c) => aiState(c) === "ready").map((c) => c.id);
  // 저장된 선택이 아직 확인 중일 수 있으므로, 확실히 못 쓸 때만 다른 AI 로 바꾼다
  const mine = st.aiClients.find((c) => c.id === st.aiClient);
  if (!mine || !["ready", "checking", "unverified"].includes(aiState(mine)) || (usable.length && aiState(mine) !== "ready" && !wasReady)) {
    st.aiClient = usable[0] || mine?.id || null;
  }
  if (wasSame !== JSON.stringify([st.aiLoaded, st.aiClient, st.aiClients])) refresh();
  if (before !== st.aiClient || !st.modelsLoaded) {
    st.modelsLoaded = true;
    void loadAiModels();
  }
  // 로그인 여부를 알려주지 않는 AI 는, 고른 상태이거나 쓸 수 있는 AI 가 없을 때만 짧은 시험 질문으로 확인한다
  const unverified = st.aiClients.find((c) => aiState(c) === "unverified" && (c.id === st.aiClient || !usable.length));
  if (unverified && !st.probed.has(unverified.id)) {
    st.probed.add(unverified.id);
    void probeAi(unverified.id).catch(showError);
  }
  if (aiReady()) {
    window.__itzSetupHold = false; // AI 연결 확인 통과 → 공용 설치 패널이 Premotion 을 자동으로 설치한다
    if (!wasReady) {
      void checkReadiness().catch(() => {});
      void openLastProject();
    }
  }
  clearTimeout(st.aiTimer);
  if (data?.refreshing || !aiReady()) st.aiTimer = setTimeout(() => void loadAiClients(), data?.refreshing ? 2000 : 10000);
}

/* AI 를 고르면 그 AI 의 모델 목록을 받아 채운다. 고른 모델은 AI 별로 기억한다. */
async function loadAiModels() {
  const client = st.aiClient;
  const sel = $("ai-model");
  const fill = (rows) => {
    sel.replaceChildren(new Option(t("aiModelDefault", "기본 모델"), ""), ...rows.map((m) => new Option(m.name || m.id, m.id)));
    const saved = lsGet(`${LS.model}:${client}`) || "";
    st.aiModel = rows.some((m) => m.id === saved) ? saved : "";
    sel.value = st.aiModel;
    renderOptions();
  };
  fill([]);
  sel.disabled = !client;
  if (!client) return;
  try {
    const res = await get(`${API}/ai/models?client=${encodeURIComponent(client)}`);
    if (client === st.aiClient) fill(res.models || []);
  } catch {
    /* 목록을 못 받아도 기본 모델로 진행 */
  }
}

/* ── 1단계: 영상 올리기 ───────────────────────────────────────────── */

function renderStep1() {
  renderVideo();
  renderRefs();
  renderOptions();
  renderUserImages();
  renderStart();
  renderRecent();
}

const dropButton = (target, hint, slim = "") => {
  const finding = st.finding === target;
  const label = finding ? t("finding", "파일을 찾고 있습니다…") : slim || t("dropPick", "끌어다 놓거나 눌러서 고르기");
  return h("button", { class: `mg-drop ${slim ? "is-slim" : ""}`, disabled: !canAddFiles() || Boolean(st.finding) || running(), on: run(target === "video" ? pickVideo : pickRef) },
    !slim && icon(), h("b", { text: label }), !slim && !finding && h("span", { text: hint }));
};

function renderVideo() {
  const box = $("video-box");
  const state = $("video-state");
  const p = st.project;
  const locked = running() || Boolean(st.finding) || !canAddFiles();
  state.className = p ? "is-ok" : "";
  state.textContent = p ? `✓ ${t("okReady", "준비됨")}` : st.init ? (st.init.error ? "" : t("preparing", "준비하는 중")) : t("videoOrAudio", "영상 또는 음원");
  const srtButton = (text) => h("button", { class: "mg-btn is-sm", text, disabled: locked, on: () => $("srt-file").click() });
  if (!st.pid) {
    box.replaceChildren(
      dropButton("video", "MP4 · MOV · MP3 · WAV · M4A"),
      st.srt
        ? h("div", { class: "mg-file" }, h("div", {}, h("b", { text: st.srt.name }), h("small", { text: t("srtFirst", "내 영상을 넣으면 이 자막을 함께 씁니다") })),
          h("button", { class: "mg-btn is-sm", text: "✕", "aria-label": t("refRemove", "목록에서 빼기"), on: () => { st.srt = null; renderVideo(); } }))
        : h("div", { class: "mg-row" }, h("p", { class: "mg-note", style: "flex:1", text: t("srtNone", "자막(SRT)이 없으면 음성을 인식해 만듭니다. 처음 한 번 약 1.7GB를 받습니다.") }), srtButton(t("srtPut", "SRT 넣기"))),
    );
    return;
  }
  const change = h("button", { class: "mg-btn is-sm", text: t("change", "바꾸기"), disabled: locked, on: run(pickVideo) });
  if (!p) {
    const { name, progress, message, error } = st.init || {};
    box.replaceChildren(h("div", { class: "mg-file" },
      h("div", {}, h("b", { text: name || "" }), h("small", { class: error ? "is-warn" : "", id: "init-text", text: error || message || "" }),
        !error && h("div", { class: "mg-progress" }, h("i", { id: "init-bar", style: `width:${progress || 0}%` }))), change),
    st.init?.srt
      ? h("div", { class: "mg-file" }, h("div", {}, h("b", { text: st.init.srt })), srtButton(t("srtOther", "다른 SRT")))
      : h("div", { class: "mg-row" }, h("p", { class: "mg-note", style: "flex:1", text: t("srtNone2", "가지고 있는 자막(SRT)이 있으면 넣으세요. 음성 인식보다 정확합니다.") }), srtButton(t("srtPut", "SRT 넣기"))));
    return;
  }
  const info = [mm(p.duration_sec), p.blank ? t("audioOnly", "음원") : `${p.w}×${p.h}`, `${Math.round((p.fps?.value || 30) * 100) / 100}fps`].join(" · ");
  box.replaceChildren(
    h("div", { class: "mg-file" }, frameOf(st.pid), h("div", {}, h("b", { text: p.video_name, title: st.src }), h("small", { text: info })), change),
    h("div", { class: "mg-file" }, h("div", {}, h("b", { text: p.srt_name || t("srtAuto", "자막 자동 인식") }),
      h("small", { text: tf(p.srt_name ? "srtFileN" : "srtAutoN", p.srt_name ? "자막 파일 · {n}줄" : "음성에서 {n}줄을 만들었습니다", { n: st.subs.length }) })), srtButton(p.srt_name ? t("srtOther", "다른 SRT") : t("srtPut", "SRT 넣기"))),
  );
}

/** 줄 옆의 작은 그림: 영상에서 한 장면을 뽑아 그린다. 연결을 오래 붙잡지 않게 한 번에 하나씩 한다. */
const frames = new Map();
let grabbing = Promise.resolve();
function frameOf(pid) {
  const make = () => h("canvas", { class: "mg-file__pic", width: 148, height: 84, "aria-hidden": "true" });
  const copy = make(); // 같은 그림이 두 곳(내 영상 · 최근 프로젝트)에 놓일 수 있어 자리마다 따로 그린다
  const had = frames.get(pid);
  if (had) {
    void had.done.then(() => copy.getContext("2d").drawImage(had.canvas, 0, 0));
    return copy;
  }
  const canvas = make();
  grabbing = grabbing.then(() => new Promise((done) => {
    const v = document.createElement("video");
    const end = (ok) => {
      clearTimeout(timer);
      v.onerror = v.onseeked = v.onloadedmetadata = null;
      v.removeAttribute("src");
      v.load();
      if (!ok) frames.delete(pid); // 다음에 다시 해 본다
      done();
    };
    const timer = setTimeout(() => end(false), 6000);
    v.muted = true;
    v.preload = "auto";
    v.onerror = () => end(true); // 파일이 없어졌다: 빈 그림으로 둔다
    v.onloadedmetadata = () => (v.currentTime = Math.min(3, (v.duration || 0) / 3));
    v.onseeked = () => {
      const k = Math.max(canvas.width / (v.videoWidth || 1), canvas.height / (v.videoHeight || 1));
      canvas.getContext("2d").drawImage(v, (canvas.width - v.videoWidth * k) / 2, (canvas.height - v.videoHeight * k) / 2, v.videoWidth * k, v.videoHeight * k);
      end(true);
    };
    v.src = mediaUrl(pid);
  }));
  frames.set(pid, { canvas, done: grabbing });
  void grabbing.then(() => copy.getContext("2d").drawImage(canvas, 0, 0));
  return copy;
}

const mediaUrl = (pid) => `${getAgentOrigin()}${API}/media/${encodeURIComponent(pid)}`;

function renderRefs() {
  const waiting = st.waitingRefs.map((x) => ({ ...x, waiting: true }));
  const rows = [...st.refs, ...waiting];
  const locked = running() || Boolean(st.finding);
  $("ref-state").className = rows.length ? "is-ok" : "";
  $("ref-state").textContent = rows.length ? `✓ ${rows.length} / ${st.refMax}` : tf("refNeed", "1개 이상, 최대 {n}개", { n: st.refMax });
  const move = (i) => {
    const next = [...rows];
    [next[i - 1], next[i]] = [next[i], next[i - 1]];
    return keepRefs(next);
  };
  const reuse = rows.length ? [] : usedRefs();
  $("ref-box").replaceChildren(
    ...rows.map((x, i) => {
      const state = x.waiting ? (st.pid ? t("preparing", "준비하는 중") : t("refWait", "설계할 때 분석")) : x.analyzed ? t("refDone", "분석됨") : x.exists ? t("refWait", "설계할 때 분석") : t("refGone", "파일을 찾을 수 없음");
      const cover = x.style?.covers?.[0];
      const small = h("button", { class: "mg-btn is-sm", text: "✕", title: t("refRemove", "목록에서 빼기"), "aria-label": t("refRemove", "목록에서 빼기"), disabled: locked, on: run(() => keepRefs(rows.filter((r) => r !== x))) });
      return h("div", { class: "mg-file" },
        cover ? h("img", { class: "mg-file__pic", src: coverUrl(x.key, cover), alt: "" }) : h("i", { class: "mg-file__pic" }),
        h("div", {}, h("b", { title: x.path }, h("span", { class: `mg-tag ${i ? "is-sub" : ""}`, text: i ? t("refSub", "보조") : t("refMain", "메인") }), x.name),
          h("small", { class: !x.waiting && !x.exists && !x.analyzed ? "is-warn" : "", text: [x.duration ? mm(x.duration) : "", state].filter(Boolean).join(" · ") })),
        h("div", { class: "mg-file__x" },
          i > 0 && h("button", { class: "mg-btn is-sm", text: "↑", title: t("refUp", "위로 (맨 위가 메인)"), "aria-label": t("refUp", "위로 (맨 위가 메인)"), disabled: locked, on: run(() => move(i)) }), small));
    }),
    ...(rows.length < st.refMax ? [dropButton("ref", t("refPick", "내 PC에 있는 영상 파일"), rows.length ? `＋ ${t("refMore", "참고 영상 더 넣기")}` : "")] : []),
    ...(reuse.length ? [h("div", { class: "mg-reuse" }, t("refReuse", "전에 쓴 영상"), ...reuse.map((x) => h("button", { class: "mg-btn is-sm", text: x.name, title: x.path, disabled: locked || !canAddFiles(), on: run(() => addRef(x.path)) })))] : []),
  );
}

const coverUrl = (key, name) => `${getAgentOrigin()}${API}/references/${key}/${encodeURIComponent(name)}`;

/** 최근 프로젝트에서 쓴 참고 영상 (파일이 아직 있는 것만) */
function usedRefs() {
  const seen = new Map();
  for (const p of st.recents) for (const r of st.recentInfo.get(p.id)?.refs || []) if (r.exists && !seen.has(r.key)) seen.set(r.key, r);
  return [...seen.values()].slice(0, 4);
}

function renderOptions() {
  const list = st.aiClients.length ? st.aiClients : Object.keys(AI_LABEL).map((id) => ({ id, installed: false }));
  $("ai-clients").replaceChildren(...list.map((c) => {
    const state = aiState(c);
    return h("button", { class: `${c.id === st.aiClient ? "is-on" : ""} ${state === "ready" ? "" : "is-off"}`, "aria-pressed": String(c.id === st.aiClient), title: c.message || "", disabled: !c.installed || running(), on: () => pickAi(c) },
      AI_LABEL[c.id] || c.id, h("span", { text: aiStateText(state) }));
  }));
  $("ai-model").disabled = !st.aiClient || running();
  $("ai-effort").disabled = running();
  $("ai-effort").value = st.aiEffort;
  const text = (sel) => sel.selectedOptions[0]?.textContent.replace(/\s*\(.*\)$/, "") || "";
  $("opt-ai").textContent = [AI_LABEL[st.aiClient], st.aiModel && text($("ai-model")), text($("ai-effort"))].filter(Boolean).join(" · ");
  directives.disabled = running();
  $("btn-dir").disabled = running();
  $("dir-state").textContent = directives.value.trim() ? t("written", "적어 둠") : t("optionalN", "선택");
  $("uimg-state").textContent = st.uimgs.length ? tf("imagesN", "{n}장", { n: st.uimgs.length }) : t("optionalN", "선택");
}

function pickAi(c) {
  st.aiClient = c.id;
  lsSet(LS.ai, c.id);
  refresh();
  void loadAiModels();
  if (["unverified", "quota", "error"].includes(aiState(c))) void probeAi(c.id).catch(showError);
}

/** 설계에 걸리는 시간. 실측 비율로 어림한 값이라 크게 잡는다. */
function aboutTime(sec) {
  const min = Math.round((WORK_BASE + sec * WORK_RATE) / 300) * 5;
  if (min < 60) return tf("aboutMin", "{n}분쯤", { n: min });
  return tf("aboutHours", "{n}시간쯤", { n: Math.round(min / 30) / 2 });
}

/** 왜 아직 시작할 수 없는지. 시작할 수 있으면 빈 글 */
function missing() {
  const refs = st.refs.length + st.waitingRefs.length;
  if (running()) return t("needWait", "AI가 작업하고 있습니다. 「설계·미리보기」에서 볼 수 있습니다.");
  if (saving()) return t("needSaved", "저장이 끝나면 다시 설계할 수 있습니다.");
  if (!st.pid && !refs) return t("needBoth", "내 영상과 참고 영상을 넣으면 시작할 수 있습니다.");
  if (!st.pid) return t("needVideo2", "내 영상을 넣어 주세요.");
  if (st.init?.error) return t("needOther", "내 영상을 준비하지 못했습니다. 다른 파일로 바꾸거나 SRT를 넣어 주세요.");
  if (!refs) return t("needRef", "참고 영상을 1개 이상 넣어 주세요.");
  if (!st.project || st.waitingRefs.length) return t("needPrep", "영상을 준비하고 있습니다. 끝나면 시작할 수 있습니다.");
  if (!pickedAiReady()) return tf("needAi", "{ai} 연결을 확인해 주세요. 「AI 선택」에서 다른 AI를 고를 수도 있습니다.", { ai: AI_LABEL[st.aiClient] || "AI" });
  if (!st.ready) return st.install.failed || tf("needInstall", "필요한 프로그램을 설치하고 있습니다. {n}%", { n: Math.round(st.install.pct) });
  return "";
}

function renderStart() {
  const why = missing();
  const resume = canResume();
  const again = segs().length > 0 || Boolean(st.resume);
  const sec = st.project?.duration_sec || 0;
  $("btn-design").disabled = Boolean(why);
  $("btn-design").textContent = resume ? t("stepResume", "이어서 설계") : again ? t("startAgain", "이 설정으로 다시 설계") : t("startDesign", "설계 시작");
  $("btn-fresh").hidden = !resume;
  $("btn-fresh").disabled = Boolean(why);
  $("start-hint").textContent = why || (resume ? `${t("resumeAt", "멈춘 곳")}: ${resumeAt()}` : tf("startHint", "{ai}로 설계합니다. {len} 영상은 {time} 걸립니다.", { ai: AI_LABEL[st.aiClient] || "", len: mm(sec), time: aboutTime(sec) }));
  $("long-hint").hidden = Boolean(why) || resume || sec < LONG_SEC;
  $("long-hint").textContent = tf("longHint2", "장면이 {scenes}개쯤 나옵니다. AI 사용량이 많아 도중에 사용 한도에 걸릴 수 있습니다. 멈춰도 끝난 부분은 저장되고 「이어서 설계」로 이어집니다.", { scenes: Math.round(sec / SCENE_SEC / 10) * 10 });
}

function resumeAt() {
  const { stage: key, done, total } = st.resume;
  return `${stepLabel(key)}${total && key !== "assets" ? ` ${done}/${total}` : ""}`;
}

function renderRecent() {
  const rows = st.recentAll ? st.recents : st.recents.slice(0, RECENT_FEW);
  $("recent-box").hidden = !rows.length && !st.pid;
  $("btn-new").hidden = !st.pid;
  $("btn-recent-all").hidden = st.recents.length <= RECENT_FEW;
  $("btn-recent-all").textContent = st.recentAll ? t("recentLess", "접기") : t("recentAll", "모두 보기");
  $("recent-list").replaceChildren(...rows.map((p) => {
    const info = st.recentInfo.get(p.id);
    if (info && p.id === st.pid) info.state = running() ? "running" : st.resume ? "paused" : st.design ? "done" : "none"; // 열어 둔 프로젝트는 지금 상태 그대로
    const state = { running: t("rcRun", "설계 중"), paused: t("rcPause", "설계 멈춤"), done: t("rcDone", "설계 끝"), none: t("rcNone", "설계 전") }[info?.state] || "";
    const made = String(p.created || "").slice(5, 10).replace("-", ".");
    return h("button", { class: `mg-file ${p.id === st.pid ? "is-on" : ""}`, title: p.video_name, disabled: !canAddFiles(), on: run(() => openProject(p.id)) },
      frameOf(p.id), h("div", {}, h("b", { text: p.video_name || p.id }), h("small", { text: [mm(p.duration_sec), state, made].filter(Boolean).join(" · ") })));
  }));
}

async function loadRecent() {
  try {
    st.recents = ((await get(`${API}/projects?limit=15`)).projects || []).filter((p) => p.phase === "ready");
  } catch {
    return;
  }
  if (st.step === 1) renderRecent();
  void loadRecentInfo();
}

/** 최근 프로젝트가 어디까지 됐는지, 어떤 참고 영상을 썼는지. 보이는 것만 하나씩 읽는다. */
async function loadRecentInfo() {
  for (const p of st.recentAll ? st.recents : st.recents.slice(0, RECENT_FEW + 2)) {
    if (st.recentInfo.has(p.id)) continue;
    try {
      const [d, r] = await Promise.all([get(`${API}/project/${p.id}`), get(`${API}/project/${p.id}/references`)]);
      st.recentInfo.set(p.id, { state: d.job?.state === "running" ? "running" : d.resume ? "paused" : d.design ? "done" : "none", refs: r.items || [] });
    } catch {
      continue;
    }
    if (st.step === 1 && !gateKind()) {
      renderRecent();
      renderRefs();
    }
  }
}

/* 파일 고르기 · 끌어다 놓기 */

async function pickVideo() {
  const picked = await post(AGENT_PICK_SUBTITLE_MEDIA); // 영상과 음원을 함께 고르는 창
  const path = picked?.video_path || picked?.path || "";
  if (path) await createProject(path);
}

async function pickRef() {
  const picked = await post(AGENT_PICK_VIDEO);
  const path = picked?.video_path || picked?.path || "";
  if (path) await addRef(path);
}

async function readTextFile(file) {
  const buf = await file.arrayBuffer();
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(buf).replace(/^\uFEFF/, "");
  } catch {
    return new TextDecoder("euc-kr").decode(buf);
  }
}

/** 자막은 프로젝트를 만들 때 정해지므로, 이미 넣은 영상이 있으면 같은 영상으로 새로 만든다. */
async function useSrt(file) {
  st.srt = { text: await readTextFile(file), name: file.name };
  if (st.pid) await createProject(st.src, true);
  else renderVideo();
}

/** 브라우저는 끌어다 놓은 파일의 위치를 알려 주지 않는다. 에이전트가 이름·크기·수정 시각으로 찾는다. */
async function locate(file) {
  const r = await post(LOCATE_API, { name: file.name, size: file.size, last_modified_ms: file.lastModified || null });
  if (!r?.found || !r.video_path) throw new Error(tf("dropLost", "“{name}” 파일이 PC 어디에 있는지 찾지 못했습니다. 칸을 눌러 직접 골라 주세요.", { name: file.name }));
  return r.video_path;
}

async function dropFiles(target, files) {
  if (target === "img") return uploadImages(files.filter((f) => f.type.startsWith("image/")));
  if (!canAddFiles() || st.finding || running()) return;
  const srt = target === "video" ? files.find((f) => /\.srt$/i.test(f.name)) : null;
  const media = files.filter((f) => f !== srt);
  if (srt && !media.length) return useSrt(srt);
  st.finding = target;
  renderStep1();
  try {
    if (target === "video") {
      const path = await locate(media[0]);
      if (srt) st.srt = { text: await readTextFile(srt), name: srt.name };
      st.finding = "";
      await createProject(path);
    } else {
      for (const f of media) await addRef(await locate(f));
    }
  } finally {
    st.finding = "";
    refresh();
  }
}

/* 참고 영상 */

function setRefs(data) {
  st.refs = data.items || [];
  st.refMax = data.max || st.refMax;
  if (st.step === 1 && !gateKind()) {
    renderRefs();
    renderStart();
  }
  if (!$("step2").hidden) renderStyles();
}

async function loadReferences() {
  const { pid } = st;
  try {
    const data = await get(`${API}/project/${pid}/references`);
    if (pid === st.pid) setRefs(data);
  } catch {
    if (pid === st.pid) setRefs({ items: [] });
  }
}

/** 내 영상을 아직 안 넣었으면 기억해 두었다가 프로젝트가 생길 때 넣는다. */
async function addRef(path) {
  if (!st.pid) {
    if (st.waitingRefs.some((x) => x.path === path)) throw new Error(t("refSame", "이미 넣은 영상입니다."));
    if (st.waitingRefs.length < st.refMax) st.waitingRefs.push({ path, name: baseName(path) });
    refresh();
    return;
  }
  const { pid } = st;
  const data = await post(`${API}/project/${pid}/references`, { path });
  if (pid !== st.pid) return;
  setRefs(data);
  await afterInputs();
}

/** 순서 바꾸기와 빼기. 남길 줄을 순서대로 준다. */
async function keepRefs(rows) {
  if (!st.pid) {
    st.waitingRefs = rows.map(({ path, name }) => ({ path, name }));
    refresh();
    return;
  }
  const { pid } = st;
  try {
    const data = await post(`${API}/project/${pid}/references/order`, { keys: rows.map((x) => x.key).filter(Boolean) });
    if (pid === st.pid) setRefs(data);
  } catch (err) {
    void loadReferences();
    throw err;
  }
  await afterInputs();
}

/** 참고 영상·이미지가 바뀌면 멈춘 설계를 이어 갈 수 있는지가 달라진다. 에이전트에 다시 묻는다. */
async function afterInputs() {
  if (st.project && !running()) await reloadDesign();
}

async function flushRefs(pid) {
  const list = st.waitingRefs;
  for (const x of list) {
    try {
      const data = await post(`${API}/project/${pid}/references`, { path: x.path });
      if (pid !== st.pid) return;
      st.waitingRefs = st.waitingRefs.filter((w) => w !== x);
      setRefs(data);
    } catch (err) {
      if (pid !== st.pid) return;
      st.waitingRefs = st.waitingRefs.filter((w) => w !== x);
      refresh();
      showError(`${x.name}\n${err?.message || err}`);
    }
  }
}

/* ── 프로젝트 ─────────────────────────────────────────────────────── */

/** 새 프로젝트. 이미 넣어 둔 참고 영상·이미지는 그대로 옮긴다. sameVideo: 자막만 바꾸는 경우(구간 지시도 그대로) */
async function createProject(path, sameVideo = false) {
  const from = st.pid;
  const images = st.uimgs;
  const srt = st.srt;
  const hadDesign = segs().length > 0;
  let res;
  try {
    res = await post(`${API}/project/init`, { video_path: path, ...(srt ? { srt_text: srt.text, srt_name: srt.name } : {}) });
  } finally {
    st.srt = null;
    if (!st.pid) renderVideo();
  }
  const keep = [...st.refs, ...st.waitingRefs].map(({ path: p, name }) => ({ path: p, name }));
  const text = !from || sameVideo ? directives.value : "";
  if (hadDesign) toast(t("newProject", "새 프로젝트로 엽니다. 지금까지 한 설계는 「최근 프로젝트」에 남아 있습니다."));
  const opened = openProject(res.project_id, { refs: keep, text });
  if (from && images.length) await copyImages(from, res.project_id, images);
  await opened;
}

async function copyImages(from, to, images) {
  for (const im of images) {
    try {
      const res = await fetchAgent(`${getAgentOrigin()}${API}/assets/${from}/${im.path.split("/").map(encodeURIComponent).join("/")}`);
      if (res.ok) await post(`${API}/project/${to}/user-images`, { name: im.name, data: await toBase64(await res.blob()) });
    } catch {
      toast(tf("copyFail", "“{name}” 이미지는 옮기지 못했습니다. 다시 올려 주세요.", { name: im.name }));
    }
  }
  if (st.pid === to) void loadUserImages();
}

function clearProject() {
  st.seq += 1;
  clearInterval(st.pollTimer);
  clearTimeout(st.jobTimer);
  Object.assign(st, { pid: null, project: null, init: null, src: "", refs: [], waitingRefs: [], uimgs: [], subs: [], waveform: [], design: null, credits: {}, resume: null, sel: null, range: null, job: null, view: "preview" });
  video.pause();
  video.removeAttribute("src");
  video.load();
  directives.value = "";
  editInput.value = "";
  setAgentLongOperationActive(saving());
  buildScenes();
}

function newVideo() {
  if (st.pid) st.recentInfo.delete(st.pid);
  clearProject();
  lsSet(LS.last, "");
  go(1);
  void loadRecent();
}

/** fresh: 방금 만든 프로젝트 {refs, text}. 없으면 전에 만든 프로젝트를 연다. */
async function openProject(pid, fresh = null) {
  if (st.pid) st.recentInfo.delete(st.pid); // 그동안 상태가 바뀌었을 수 있다
  clearProject();
  const { seq } = st;
  const gone = () => seq !== st.seq;
  st.pid = pid;
  st.init = { name: st.recents.find((p) => p.id === pid)?.video_name || "", progress: 0, message: "" };
  if (fresh) {
    st.waitingRefs = fresh.refs;
    directives.value = fresh.text;
  }
  go(1);
  try {
    await post(`${API}/project/${pid}/open`);
    let { project } = await get(`${API}/project/${pid}`);
    if (gone()) return;
    lsSet(LS.last, pid);
    st.src = project.source_path || project.video_path || "";
    st.init.name = project.video_name;
    st.init.srt = project.srt_name;
    if (st.step === 1) renderVideo();
    if (fresh) await flushRefs(pid);
    else await loadReferences();
    void loadUserImages();
    while (!gone() && project.phase !== "ready") {
      if (project.phase === "failed") {
        st.init.error = project.message || t("initFail", "전처리 실패");
        refresh();
        return;
      }
      Object.assign(st.init, { progress: project.progress || 0, message: project.message || "" });
      if ($("init-bar")) {
        $("init-bar").style.width = `${st.init.progress}%`;
        $("init-text").textContent = st.init.message;
      } else if (st.step === 1) renderVideo();
      await wait(800);
      project = { ...project, ...(await get(`${API}/project/${pid}/revision`)) };
    }
    if (gone()) return;
    const data = await get(`${API}/project/${pid}?include=subs,waveform`);
    if (gone()) return;
    showProject(data, fresh);
  } catch (err) {
    if (gone()) return;
    clearProject();
    go(1);
    throw err;
  }
}

function showProject(data, fresh) {
  const { pid } = st;
  st.project = data.project;
  st.init = null;
  st.src = st.project.source_path || st.project.video_path || "";
  st.subs = Object.entries(data.subs || {}).map(([n, s]) => ({ n: Number(n), ...s })).sort((a, b) => a.n - b.n);
  st.waveform = data.waveform?.levels || [];
  if (!fresh) directives.value = data.resume?.directives || data.design?.directives || "";
  video.src = mediaUrl(pid);
  video.load();
  const { w, h: hh } = st.project;
  $("step2").style.setProperty("--ar", String(w / hh));
  stage.style.aspectRatio = `${w} / ${hh}`;
  for (const id of ["fx-root", "full-root"]) Object.assign($(id).style, { width: `${w}px`, height: `${hh}px` });
  if (data.job?.state === "running") st.job = data.job;
  if (data.design || data.resume || running()) st.step = 2;
  takeDesign(data);
  if (running()) {
    setAgentLongOperationActive(true);
    void pollJob(st.job.job_id);
  }
  if (data.render_job && st.save?.job_id !== data.render_job) void runSave(data.render_job).catch(showError); // 저장하는 중에 창을 닫았다 열었다
  else if (mySave()) go(3);
  startPolling();
  void loadRecent();
}

function takeDesign(data) {
  st.design = data.design || null;
  st.resume = data.resume || null;
  st.credits = data.credits || {};
  const done = mySave();
  if (done?.state === "done" && done.revision !== (st.design?.revision || 0)) st.save = null; // 저장한 뒤에 장면이 바뀌었다
  if (!selected() && segs()[0] && currentFrame() === 0) st.still = stillFrame(segs()[0]);
  if (!selected()) st.sel = segs()[Math.max(0, st.design ? findSegment(st.design, currentFrame()) : 0)]?.id || null;
  renderer.invalidate();
  buildScenes();
  refresh();
}

async function reloadDesign() {
  const { pid } = st;
  const data = await get(`${API}/project/${pid}`);
  if (pid === st.pid) takeDesign(data);
}

/* 다른 곳(MCP·다른 탭)에서 설계안이 바뀌면 다시 읽는다 */
function startPolling() {
  clearInterval(st.pollTimer);
  st.pollTimer = setInterval(async () => {
    const { pid } = st;
    if (!pid || !st.project || document.hidden || running()) return;
    try {
      const r = await get(`${API}/project/${pid}/revision`);
      if (pid === st.pid && !running() && (st.design?.revision || 0) !== r.revision) await reloadDesign();
    } catch {
      /* 다음 주기 */
    }
  }, 2000);
}

/* ── AI 작업 (설계 · 수정) ─────────────────────────────────────────── */

const stepLabel = (key) => ({
  style: t("jobStyle", "참고 영상 분석"), judge: t("jobJudge2", "장면마다 소스 고르기"), assets: t("jobAssets2", "사진·영상 자료 찾기"),
  scenes: t("jobScenes", "장면 설계"), review: t("jobReview", "화면 점검"),
}[key] || key);

/** 진행 상황 하나로 정리: 단계별 줄, 전체 비율, 지금 하는 일 */
function jobView() {
  const now = Date.now() / 1000;
  if (!running()) { // 멈춘 설계
    const at = DESIGN_STEPS.indexOf(st.resume?.stage);
    const { done = 0, total = 0 } = st.resume || {};
    const part = total && st.resume.stage !== "assets" ? done / total : 0;
    return { pct: ((at + part) / DESIGN_STEPS.length) * 100, now: st.resume ? resumeAt() : "",
      rows: DESIGN_STEPS.map((key, i) => ({ key, state: i < at ? "done" : i === at ? "now" : "", text: i === at ? (total && key !== "assets" ? `${done} / ${total}` : t("paused", "멈춤")) : "" })) };
  }
  const steps = st.job.steps || [];
  let sum = 0;
  const rows = steps.map((s) => {
    const [, a, b] = /(\d+)\s*\/\s*(\d+)/.exec(s.message || "") || [];
    if (s.state === "done") sum += 1;
    const pc = /(\d+)\s*%/.exec(s.message || "")?.[1];
    // 참고 영상의 「1/2」는 몇 번째를 보는 중인지, 나머지 단계는 몇 개를 끝냈는지다
    if (s.state === "running" && b > 0) sum += Math.min(1, s.key === "style" ? (a - 1 + (pc ? pc / 200 : 0.5)) / b : a / b);
    const time = s.state === "running" ? mm(now - (s.started || now)) : s.state === "done" && s.elapsed != null ? mm(s.elapsed) : "";
    return { key: s.key, state: { done: "done", running: "now", failed: "now" }[s.state] || "", text: [s.state === "queued" ? "" : s.message, time].filter(Boolean).join(" · ") };
  });
  const cur = rows.find((r) => r.state === "now");
  return { pct: (sum / Math.max(1, steps.length)) * 100, rows, now: [cur && stepLabel(cur.key), cur?.text].filter(Boolean).join(" · ") };
}

/** 설계 진행 카드(장면이 아직 없을 때)와 장면 위의 진행 줄. 1초마다 다시 그리므로 단추는 상태가 바뀔 때만 새로 만든다. */
function renderJob() {
  const on = running();
  const edit = on && st.job.kind === "edit";
  const v = jobView();
  const title = edit ? t("jobEditT", "고른 장면을 다시 만들고 있습니다") : on ? t("jobRunT", "AI가 설계하고 있습니다") : t("jobPauseT", "설계가 중간에 멈췄습니다");
  const sec = st.project?.duration_sec || 0;
  $("job-title").textContent = $("banner-title").textContent = title;
  $("job-sub").textContent = on
    ? [st.job.client_name, tf("videoLen", "{len} 영상", { len: mm(sec) }), tf("takes", "{time} 걸립니다", { time: aboutTime(sec) }), tf("spent", "{time} 지남", { time: mm(Date.now() / 1000 - (st.job.created || Date.now() / 1000)) })].join(" · ")
    : canResume() ? t("jobPauseSub", "끝난 부분은 저장되어 있습니다. 이어서 하면 남은 장면부터 계속합니다.") : t("jobChanged", "구간별 지시를 바꿔서 이어 갈 수 없습니다. 바꾼 지시로 처음부터 다시 설계합니다.");
  $("job-bar").style.width = $("banner-bar").style.width = `${Math.max(3, v.pct)}%`;
  $("job-steps").replaceChildren(...v.rows.map((r) => h("li", { class: r.state ? `is-${r.state} ${on ? "is-spin" : ""}` : "" }, h("i", { text: r.state === "done" ? "✓" : "" }), stepLabel(r.key), h("span", { text: r.text }))));
  $("banner").hidden = !on && !st.resume;
  $("banner-sub").textContent = v.now;
  const key = [on, st.job?.job_id, canResume(), pickedAiReady(), saving(), document.documentElement.lang].join("|");
  if (renderJob.key === key) return;
  renderJob.key = key;
  const off = !pickedAiReady() || !st.ready || saving();
  const buttons = () => on
    ? [h("button", { class: "mg-btn is-stop", text: t("stop", "중지"), on: stopJob })]
    : [canResume() && h("button", { class: "mg-btn is-main", text: t("stepResume", "이어서 설계"), disabled: off, on: run(() => runDesign()) }),
      h("button", { class: "mg-btn", text: t("restart", "처음부터 다시"), disabled: off, on: run(() => runDesign(true)) }),
      h("button", { class: "mg-link", text: t("changeSet", "설정 바꾸기"), on: () => go(1) })].filter(Boolean);
  $("job-acts").replaceChildren(...buttons(), ...(on ? [h("small", { text: t("jobKeep", "창을 닫았다 다시 열어도 이어서 보입니다. PC는 켜 두세요.") })] : []));
  $("banner-acts").replaceChildren(...buttons());
}

async function stopJob(ev) {
  ev.currentTarget.disabled = true;
  await post(`${API}/design/${st.job.job_id}/cancel`).catch(() => {});
}

async function pollJob(jobId) {
  clearTimeout(st.jobTimer);
  const { pid } = st;
  const later = (ms) => (st.jobTimer = setTimeout(() => void pollJob(jobId), ms));
  try {
    const job = await get(`${API}/design/${jobId}`);
    if (pid !== st.pid) return;
    const said = (j) => (j?.steps || []).map((s) => `${s.state}${s.key === "scenes" ? s.message || "" : ""}`).join("|");
    const moved = said(job) !== said(st.job);
    st.job = job;
    if (moved && job.steps?.[0]?.key === "style" && job.steps[0].state === "done") void loadReferences();
    if (job.state === "running") {
      if (moved && job.preview_ready) await reloadDesign(); // 먼저 만들어진 장면부터 보여 준다
      else if (st.step === 2) renderJob();
      later(1000);
      return;
    }
    setAgentLongOperationActive(false);
    await reloadDesign();
    void loadReferences();
    if (job.state === "failed") showError(job.message);
    else if (job.state === "cancelled") toast(t("jobStopped", "중지했습니다. 끝난 부분은 저장되어 있습니다."));
    else if (job.kind === "edit") {
      const seg = selected();
      if (seg) selectSeg(seg.id);
      toast(t("editDone", "고친 장면을 확인해 보세요."));
    } else {
      setView("preview");
      if (segs()[0]) selectSeg(segs()[0].id);
      toast(t("designDone", "설계가 끝났습니다. 미리보기에서 확인해 보세요."));
    }
  } catch {
    if (pid !== st.pid) return;
    try { // 에이전트가 다시 켜져 그 작업이 없어졌으면 저장된 데까지 보여 준다
      const data = await get(`${API}/project/${pid}`);
      if (pid !== st.pid) return;
      if (data.job?.state !== "running") {
        setAgentLongOperationActive(false);
        st.job = data.job || null;
        takeDesign(data);
        return;
      }
    } catch { /* 연결이 끊겼다. 다시 물어본다 */ }
    later(2500);
  }
}

async function runDesign(fresh = false) {
  if (missing()) return toast(missing());
  if ((fresh || !canResume()) && (st.design || st.resume)
    && !(await dialog(t("redoT", "처음부터 다시 설계할까요?"), t("redoBody", "지금 설계안을 버리고 새로 만듭니다. 장면 하나만 바꾸려면 「이 장면만 수정」을 쓰세요."), t("redoOk", "다시 설계")))) return;
  // 서버 응답 전에도 바로 진행 화면을 띄운다
  const now = Date.now() / 1000;
  const before = st.job;
  st.job = { state: "running", kind: "design", client_name: AI_LABEL[st.aiClient] || "", created: now, steps: DESIGN_STEPS.map((key, i) => ({ key, state: i ? "queued" : "running", started: now })) };
  go(2);
  const { pid } = st;
  try {
    const job = await post(`${API}/project/${pid}/design`, { client: st.aiClient, model: st.aiModel, effort: st.aiEffort, directives: directives.value, fresh });
    if (pid === st.pid) followJob(job);
  } catch (err) {
    if (pid === st.pid) {
      st.job = before;
      refresh();
    }
    throw err;
  }
}

/** 고른 장면만 다시 만든다. over: {sid, request, source, search}. 없으면 아래 입력칸의 요청을 고른 범위(또는 장면)에 쓴다. */
async function runEdit(over = {}) {
  const request = String(over.request ?? editInput.value).trim();
  if (!canEdit()) return;
  if (!request && !over.source && !over.search) {
    toast(t("editEmpty", "바꾸고 싶은 내용을 한 줄로 적어 주세요."));
    editInput.focus();
    return;
  }
  const range = over.sid ? null : st.range;
  const { pid } = st;
  const res = await post(`${API}/project/${pid}/design/edit`, {
    client: st.aiClient, model: st.aiModel, effort: st.aiEffort, request, segment_id: range ? null : over.sid || st.sel, frame: currentFrame(),
    source: over.source || null, search: Boolean(over.search), ...(range ? { start_frame: range.a, end_frame: range.b } : {}),
  });
  if (pid !== st.pid) return;
  editInput.value = "";
  followJob(res);
}

function followJob(job) {
  if (!job.job_id) return void reloadDesign(); // AI 없이 바로 끝난 수정
  st.job = job;
  setAgentLongOperationActive(true);
  refresh();
  void pollJob(job.job_id);
}

async function applyOldDesign() {
  await post(`${API}/project/${st.pid}/design/apply?value=true`);
  await reloadDesign();
}

/* ── 2단계: 장면 보고 고치기 ───────────────────────────────────────── */

/* 작은 그림: 그 장면의 실제 모습을 미리보기와 같은 코드로 그린다. 보이게 될 때 한 번만. */
const thumbWatch = new IntersectionObserver((entries) => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    thumbWatch.unobserve(e.target);
    const seg = segs().find((s) => s.id === e.target.dataset.sid);
    if (seg) drawThumb(e.target, seg);
  }
}, { rootMargin: "200px" });

function thumb(seg) {
  const box = h("div", { class: "mg-thumb", "data-sid": seg.id, "aria-hidden": "true" }, h("div", { class: "mg-zoom" }, h("div", { class: "mg-layer" })), h("div", { class: "mg-layer" }));
  thumbWatch.observe(box);
  return box;
}

function drawThumb(box, seg) {
  const d = st.design;
  if (seg.type !== "FULL" || !isV3()) {
    const img = h("img", { alt: "", src: `${getAgentOrigin()}${API}/project/${encodeURIComponent(st.pid)}/design/thumb/${encodeURIComponent(seg.id)}?r=${d.revision}` });
    img.onerror = () => img.remove();
    box.querySelector(".mg-zoom").prepend(img);
  }
  if (!isV3() || seg.type === "NONE") return;
  const [fxRoot, fullRoot] = box.querySelectorAll(".mg-layer");
  for (const layer of [fxRoot, fullRoot]) layer.style.cssText = `width:${d.width}px;height:${d.height}px;transform:scale(${box.clientWidth / d.width});overflow:hidden`;
  new DesignRenderer({ zoomBox: box.querySelector(".mg-zoom"), fxRoot, fullRoot }).render(d, stillFrame(seg));
}

/** 장면 카드 줄과 설계안 전체. 설계안이 바뀔 때만 새로 만든다. */
function buildScenes() {
  thumbWatch.disconnect();
  const strip = $("strip");
  const left = strip.scrollLeft;
  const top = $("plan").scrollTop;
  strip.replaceChildren(...segs().map((s, i) => h("button", { class: "mg-sc", "data-sid": s.id, title: segTitle(s), on: () => selectSeg(s.id) },
    thumb(s), h("span", { class: "mg-sc__n", text: i + 1 }), hasIssue(s) && h("span", { class: "mg-sc__w", text: t("checkShort", "확인") }), h("p", { text: segTitle(s) }))));
  const kinds = Object.keys(SOURCES).map((k) => [k, segs().filter((s) => segSource(s) === k).length]).filter(([, n]) => n);
  $("plan-sum").replaceChildren(...kinds.map(([k, n]) => h("span", {}, dot(k), `${sourceName(k)} ${n}`)));
  $("plan-list").replaceChildren(...segs().map((s, i) => h("button", { class: "mg-pl", "data-sid": s.id, on: () => selectSeg(s.id) },
    thumb(s),
    h("span", {}, h("b", { text: `${i + 1}. ${segTitle(s)}` }), s.reason && h("p", { text: s.reason }), hasIssue(s) && h("p", { class: "is-warn", text: t("hasIssue", "확인할 점이 있습니다") })),
    h("span", { class: "mg-pl__k" }, h("span", {}, dot(segSource(s)), sourceName(segSource(s))), mm(s.from / fps())))));
  strip.scrollLeft = left;
  $("plan").scrollTop = top;
  renderStyles();
  markSelected();
}

/** 참고 영상에서 배운 것: 설명 · 색 · 소스 비중 · 대표 화면. 무엇을 배웠는지 눈으로 확인한다. */
function renderStyles() {
  $("ref-style").replaceChildren(...st.refs.filter((x) => x.style).map((x) => {
    const mix = Object.entries(x.style.sourceMix || {}).filter(([k, v]) => MIX[k] && v >= 0.005);
    const main = x.key === st.refs[0].key;
    return h("div", { class: "mg-style" },
      h("div", { class: "mg-style__head" }, h("span", { class: `mg-tag ${main ? "" : "is-sub"}`, text: main ? t("refMain", "메인") : t("refSub", "보조") }), h("b", { text: x.name }),
        h("span", { class: "mg-style__pal" }, ...["bg", "bg2", "primary", "second", "highlight", "danger", "text"].filter((k) => x.style.palette?.[k]).map((k) => h("i", { style: `background:${x.style.palette[k]}`, title: x.style.palette[k] })))),
      h("p", { text: x.style.summary || "" }),
      h("div", { class: "mg-mix" }, ...mix.map(([k, v]) => h("i", { style: `flex:${v} 1 0;background:${SOURCES[MIX[k]]}` }))),
      h("div", { class: "mg-sum" }, ...mix.map(([k, v]) => h("span", {}, dot(MIX[k]), `${sourceName(MIX[k])} ${Math.round(v * 100)}%`))),
      h("div", { class: "mg-style__covers" }, ...(x.style.covers || []).map((name) => h("img", { src: coverUrl(x.key, name), alt: "", loading: "lazy" }))));
  }));
}

/** 고른 장면 표시: 제목 줄 · 카드 · 오른쪽 설명 · 수정 줄 */
function markSelected() {
  const s = selected();
  for (const el of [...$("strip").children, ...$("plan-list").children]) el.classList.toggle("is-on", el.dataset.sid === st.sel);
  $("scene-time").textContent = s ? `${mm(s.from / fps())} ~ ${mm((s.from + s.durationInFrames) / fps())}` : "";
  $("scene-title").textContent = s ? `${segName(s)}. ${segTitle(s)}` : "";
  const i = segs().indexOf(s);
  $("seg-prev").disabled = i <= 0;
  $("seg-next").disabled = i < 0 || i >= segs().length - 1;
  renderSide();
  renderTarget();
}

function centerCard(smooth = true) {
  for (const box of [$("strip"), $("plan")]) {
    const el = box.querySelector(".is-on");
    if (!el || !box.offsetParent) continue;
    const [a, b] = [box.getBoundingClientRect(), el.getBoundingClientRect()];
    const behavior = smooth ? "smooth" : "auto";
    if (box.id === "strip") box.scrollTo({ left: box.scrollLeft + b.left - a.left - (a.width - b.width) / 2, behavior });
    else if (b.top < a.top || b.bottom > a.bottom) box.scrollTo({ top: box.scrollTop + b.top - a.top - (a.height - b.height) / 2, behavior });
  }
}

function selectSeg(sid, seek = true) {
  st.sel = sid;
  st.range = null;
  const s = selected();
  if (s && seek) showScene(s);
  markSelected();
  centerCard();
  drawTimeline();
}

function stepSeg(delta) {
  const s = segs()[segs().indexOf(selected()) + delta];
  if (s) selectSeg(s.id);
}

function setView(view) {
  st.view = view;
  if (view !== "preview") video.pause();
  renderer.invalidate();
  renderControls();
  requestAnimationFrame(() => {
    fitStage();
    drawTimeline();
    centerCard(false);
  });
}

/** 설계안이 그대로일 때도 달라지는 것: 보기 전환, 단추를 누를 수 있는지 */
function renderControls() {
  const plan = st.view === "plan";
  $("preview").hidden = $("strip").hidden = plan;
  $("plan").hidden = !plan;
  for (const b of $("view-seg").children) b.classList.toggle("is-on", b.dataset.view === st.view);
  const old = segs().length > 0 && !st.design.applied; // 적용 전에 멈춘 이전 방식 설계안
  $("btn-render").textContent = old ? t("stepApply2", "설계 적용") : t("save", "MP4로 저장");
  $("btn-render").disabled = running() || saving() || !st.agentOk || !st.ready;
  $("btn-settings").disabled = saving();
  $("btn-play").textContent = video.paused ? t("play", "재생") : t("pause", "멈춤");
  renderSide();
  renderTarget();
}

function renderTarget() {
  const s = selected();
  const r = st.range;
  const f = fps();
  $("edit-target").textContent = r ? `${mm(r.a / f)} ~ ${mm(r.b / f)}` : s ? segName(s) : t("editNone2", "장면을 고르세요");
  $("btn-edit").textContent = r ? t("editRangeBtn", "이 범위만 수정") : t("editBtn", "이 장면만 수정");
  const ok = canEdit() && Boolean(r || (s && !isEdge(s)));
  $("btn-edit").disabled = editInput.disabled = !ok;
}

/** 오른쪽 칸: 고른 장면의 설명과 바꾸기 */
function renderSide() {
  const s = selected();
  if (!s) return $("side").replaceChildren();
  const lines = linesOf(s);
  const files = [...new Set((s.elements || []).map((e) => e.asset).filter((a) => typeof a === "string" && a))];
  const request = (s.edits || []).map((e) => e.request || e.change).filter(Boolean).pop();
  const off = !canEdit();
  const part = (title, ...kids) => h("div", {}, h("h4", { text: title }), ...kids);
  const list = [
    h("div", {}, h("small", { text: `${segName(s)} / ${segs().length} · ${mm(s.from / fps())} ~ ${mm((s.from + s.durationInFrames) / fps())}` }), h("h3", { text: segTitle(s) })),
    s.reason && h("p", { class: "mg-why", text: s.reason }),
    hasIssue(s) && h("p", { class: "mg-warn" }, h("b", { text: t("issues", "확인할 점") }), ...s.issues.flatMap((x) => [h("br"), x])),
  ];
  if (!isV3()) list.push(h("p", { class: "mg-warn", text: t("msgOld2", "이전 방식으로 만든 설계안입니다. 보기와 저장만 됩니다. 고치려면 참고 영상을 넣고 새로 설계하세요.") }));
  else if (!isEdge(s)) {
    // 음원만 있는 작업에는 보여 줄 원본 화면이 없다
    const kinds = Object.keys(SOURCES).filter((k) => !st.project?.blank || !["SOURCE", "NONE"].includes(k));
    const typed = () => editInput.value.trim();
    list.push(
      h("div", {}, h("h4", {}, `${t("sourceT", "화면 소스")} `, h("small", { text: t("sourceSub", "바꾸면 이 장면만 다시 만듭니다") })),
        h("div", { class: "mg-srcs" }, ...kinds.map((k) => h("button", { class: k === s.source ? "is-on" : "", "aria-pressed": String(k === s.source), disabled: off, on: run(() => k !== s.source && runEdit({ sid: s.id, source: k, request: "" })) }, dot(k), sourceName(k))))),
      h("div", { class: "mg-do" },
        h("button", { class: "mg-btn is-sm", text: t("redoScene", "다시 설계"), title: t("redesignTip", "아래 입력칸에 적은 요청이 있으면 함께 반영합니다"), disabled: off,
          on: run(() => runEdit({ sid: s.id, request: typed() || t("redesignRequest", "같은 내용을 더 이해하기 쉽고 볼거리가 있는 화면으로 다시 만들어 주세요.") })) }),
        h("button", { class: "mg-btn is-sm", text: t("findAsset", "자료 찾기"), title: t("findAssetTip", "이 장면에 쓸 사진·영상을 웹에서 새로 찾아 다시 만듭니다. 아래 입력칸에 찾을 것을 적으면 그것을 찾습니다."), disabled: off, on: run(() => runEdit({ sid: s.id, request: typed(), search: true })) }),
        h("button", { class: "mg-btn is-sm", text: t("placeTitle", "내 이미지 넣기"), disabled: off || !st.subs.length, on: openPlace })),
    );
  }
  if (files.length) list.push(part(t("usedT", "쓴 자료"), ...files.map((f) => h("div", { class: "mg-mat" }, material(f), creditText(st.credits[f.split("/").pop()], f)))));
  if (s.wanted?.what) list.push(part(t("wanted", "있으면 더 좋은 자료"), h("p", { class: "mg-why", text: [s.wanted.what, s.wanted.why].filter(Boolean).join(" — ") })));
  if (lines.length) list.push(part(t("saidT", "이 장면의 자막"), h("ol", { class: "mg-said" }, ...lines.map((x) => h("li", {}, h("span", { text: x.n }), x.t)))));
  if (request) list.push(part(t("lastReq", "마지막 요청"), h("p", { class: "mg-why", text: request })));
  const key = JSON.stringify([st.pid, st.design.revision, s.id, off, st.subs.length, list.filter(Boolean).map((x) => x.textContent)]);
  if (renderSide.key === key) return; // 같은 내용이면 스크롤과 자료 그림을 그대로 둔다
  const same = renderSide.sid === s.id;
  const top = $("side").scrollTop;
  Object.assign(renderSide, { key, sid: s.id });
  $("side").replaceChildren(...list.filter(Boolean));
  $("side").scrollTop = same ? top : 0;
}

function material(file) {
  if (!/\.(mp4|webm|mov)$/i.test(file)) return h("img", { src: assetSrc(file), alt: "", title: baseName(file), loading: "lazy" });
  const el = h("video", { src: `${assetSrc(file)}#t=0.5`, title: baseName(file), preload: "metadata" });
  el.muted = true;
  return el;
}

/** 외부 자료의 출처: 제목 · 작성자 · 이용 조건 · 원본 페이지 */
function creditText(c, file) {
  if (!c || !file.startsWith("web/")) return h("span", { text: file.startsWith("user/") ? t("mineT", "내가 올린 이미지") : baseName(file) });
  return h("span", {}, [c.title, c.author, c.license].filter(Boolean).join(" · "), " ",
    /^https:\/\//.test(c.page || "") && h("a", { href: c.page, target: "_blank", rel: "noopener noreferrer", text: c.source || t("creditPage", "원본 페이지") }));
}

/* 미리보기 무대 */

function fitStage() {
  if (!st.project) return;
  const k = stage.clientWidth / st.project.w;
  for (const id of ["fx-root", "full-root"]) $(id).style.transform = `scale(${k})`;
}

let lastFrame = -1;
function tick() {
  requestAnimationFrame(tick);
  if (!st.project || $("step2").hidden || st.view !== "preview") return;
  const frame = currentFrame();
  const on = Boolean(st.design?.applied);
  $("pv-off").hidden = on && !video.error;
  if (video.error) $("pv-off").textContent = t("videoGone", "원본 영상 파일을 찾을 수 없습니다. 파일을 원래 자리로 돌려놓고 다시 열어 주세요.");
  else if (!on) $("pv-off").textContent = t("pvOff", "아직 적용 전이라 원본만 보입니다. 「설계 적용」을 누르세요.");
  renderer.enabled = on;
  renderer.render(on ? st.design : null, video.paused ? st.still ?? frame : frame, `${st.pid}|${st.design?.revision || 0}`, !video.paused);
  if (frame === lastFrame) return;
  lastFrame = frame;
  const seg = segs()[findSegment(st.design, frame)];
  if (seg && seg.id !== st.sel) {
    st.sel = seg.id;
    markSelected();
    centerCard();
    drawTimeline();
  }
  const sec = frame / fps();
  const at = (video.paused ? st.still ?? frame : frame) / fps();
  $("now").textContent = `${mm(sec)} / ${mm(totalFrames() / fps())}`;
  $("sub-now").textContent = st.subs.find((s) => s.a <= at && at < s.b)?.t || "";
  drawPlayhead(frame);
}

/* 타임라인: 장면(소스 색) + 소리 크기 + 고른 범위 + 재생 위치 */
const tl = $("tl");
const canvas = $("tl-canvas");
const BAR = { y: 5, h: 24 };
let tlBase = null;

function drawTimeline() {
  const W = canvas.clientWidth;
  const H = canvas.clientHeight;
  if (!st.project || !W || !H) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = W * dpr;
  canvas.height = H * dpr;
  const g = canvas.getContext("2d");
  g.scale(dpr, dpr);
  const x = (f) => (f / totalFrames()) * W;
  for (const s of segs()) {
    g.globalAlpha = s.id === st.sel ? 1 : 0.5;
    g.fillStyle = SOURCES[segSource(s)];
    g.beginPath();
    g.roundRect(x(s.from), BAR.y, Math.max(1, x(s.durationInFrames) - 1), BAR.h, Math.min(3, x(s.durationInFrames) / 4));
    g.fill();
  }
  g.globalAlpha = 1;
  g.fillStyle = "#3d5270";
  const lv = st.waveform;
  for (let px = 0; lv.length && px < W; px += 2) {
    const hh = Math.max(1, ((lv[Math.floor((px * lv.length) / W)] || 0) / 255) * 15);
    g.fillRect(px, H - hh, 1, hh);
  }
  tlBase = g.getImageData(0, 0, canvas.width, canvas.height);
  drawPlayhead(currentFrame());
}

/** 지금 표시할 범위: 끌어서 고른 범위, 없으면 고른 장면 */
function shownRange() {
  const s = selected();
  return st.range || (s ? { a: s.from, b: s.from + s.durationInFrames } : null);
}

function drawPlayhead(frame) {
  if (!tlBase) return;
  const g = canvas.getContext("2d");
  g.putImageData(tlBase, 0, 0);
  const W = canvas.clientWidth;
  const x = (f) => (f / totalFrames()) * W;
  const r = shownRange();
  if (r) {
    const [a, b] = [x(r.a), Math.max(x(r.b), x(r.a) + 6)];
    g.fillStyle = st.range ? "rgba(255,255,255,.26)" : "rgba(255,255,255,.08)";
    g.fillRect(a, 1, b - a, BAR.h + 8);
    g.strokeStyle = "#fff";
    g.lineWidth = 2;
    g.beginPath();
    g.roundRect(a, 1, b - a, BAR.h + 8, 4);
    g.stroke();
    g.fillStyle = "#fff";
    for (const at of [a, b]) {
      g.beginPath();
      g.roundRect(at - 4, 0, 8, BAR.h + 10, 3);
      g.fill();
    }
  }
  g.fillStyle = "#fb7185";
  g.fillRect(x(frame) - 1, 0, 2, canvas.clientHeight);
}

/* 끌기 = 시간 범위 선택. 끄는 동안 미리보기가 그 시점으로 따라간다. 짧게 누르면 그 장면으로 이동. */
const drag = { mode: "", anchor: 0, startX: 0, moved: false };

function tlFrame(ev) {
  const r = canvas.getBoundingClientRect();
  return Math.max(0, Math.min(totalFrames() - 1, Math.round(((ev.clientX - r.left) / r.width) * totalFrames())));
}

function handleAt(ev) {
  const r = shownRange();
  if (!r) return "";
  const box = canvas.getBoundingClientRect();
  const at = (f) => Math.abs(ev.clientX - box.left - (f / totalFrames()) * box.width);
  const [a, b] = [at(r.a), at(r.b)];
  return Math.min(a, b) > 7 ? "" : a < b ? "a" : "b";
}

tl.addEventListener("pointerdown", (ev) => {
  if (!st.project || ev.button !== 0) return;
  tl.setPointerCapture(ev.pointerId);
  video.pause();
  Object.assign(drag, { mode: handleAt(ev) || "new", anchor: tlFrame(ev), startX: ev.clientX, moved: false, from: shownRange() });
});

tl.addEventListener("pointermove", (ev) => {
  if (!st.project) return;
  if (!drag.mode) {
    tl.style.cursor = handleAt(ev) ? "ew-resize" : "";
    return;
  }
  if (Math.abs(ev.clientX - drag.startX) >= 4) drag.moved = true;
  if (!drag.moved) return;
  const f = tlFrame(ev);
  if (drag.mode === "new") st.range = { a: Math.min(drag.anchor, f), b: Math.max(drag.anchor, f) };
  else if (drag.mode === "a") st.range = { a: Math.max(0, Math.min(f, drag.from.b - MIN_RANGE)), b: drag.from.b };
  else st.range = { a: drag.from.a, b: Math.min(totalFrames(), Math.max(f, drag.from.a + MIN_RANGE)) };
  seekFrame(f);
  renderTarget();
  drawPlayhead(f);
});

tl.addEventListener("pointerup", (ev) => {
  if (!drag.mode) return;
  const { moved } = drag;
  drag.mode = "";
  if (!moved) {
    const f = tlFrame(ev);
    const seg = segs()[findSegment(st.design, f)];
    if (seg) selectSeg(seg.id, false);
    seekFrame(f);
    return;
  }
  if (st.range.b - st.range.a < MIN_RANGE) {
    const a = Math.min(st.range.a, totalFrames() - MIN_RANGE);
    st.range = { a: Math.max(0, a), b: Math.max(0, a) + MIN_RANGE };
  }
  renderTarget();
  drawTimeline();
  editInput.focus({ preventScroll: true });
});
tl.addEventListener("pointercancel", () => {
  drag.mode = "";
});

document.addEventListener("keydown", (ev) => {
  if ($("step2").hidden || st.view !== "preview") return;
  if (ev.target.closest?.("input, textarea, select, dialog, summary, a") && !(ev.key === "Escape" && ev.target === editInput)) return;
  if (ev.key === "Escape" && st.range) {
    st.range = null;
    renderTarget();
    drawTimeline();
  } else if (ev.code === "Space" && !ev.target.closest("button:not(.mg-sc)")) {
    ev.preventDefault();
    togglePlay();
  } else if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") {
    ev.preventDefault();
    seekFrame(Math.max(0, Math.min(totalFrames() - 1, currentFrame() + (ev.key === "ArrowLeft" ? -1 : 1) * (ev.shiftKey ? Math.round(fps()) : 1))));
  }
});

const togglePlay = () => (video.paused ? void video.play().catch(() => {}) : video.pause());

/* ── 3단계: 저장 ──────────────────────────────────────────────────── */

function renderSave() {
  const s = mySave();
  if (!s) return;
  const done = s.state === "done";
  $("save-run").hidden = done;
  $("save-done").hidden = !done;
  if (!done) {
    $("save-pct").textContent = `${Math.round(s.pct)}%`;
    $("save-bar").style.width = `${Math.max(0, Math.min(100, s.pct))}%`;
    $("save-step").textContent = s.message;
    return;
  }
  const p = st.project;
  $("save-name").textContent = baseName(s.output);
  $("save-name").title = s.output;
  $("save-where").textContent = tf("savedAt", "{dir} 폴더에 넣어 두었습니다.", { dir: s.output.slice(0, -baseName(s.output).length - 1) });
  $("save-info").textContent = [mm(s.duration || p?.duration_sec), p ? `${p.w}×${p.h}` : "", t("soundKept", "원본 소리 그대로")].filter(Boolean).join(" · ");
  $("save-warn").hidden = !s.warning;
  $("save-warn").textContent = s.warning;
  $("save-credits").hidden = !s.credits.length;
  $("credit-count").textContent = tf("creditsN", "외부 자료 {n}개", { n: s.credits.length });
  $("credit-list").replaceChildren(...s.credits.map((f) => h("li", {}, creditText(st.credits[baseName(f)], f))));
  const src = `${downloadUrl()}&v=${s.job_id}`;
  if ($("save-video").getAttribute("src") !== src) $("save-video").src = src;
}

const downloadUrl = () => `${getAgentOrigin()}${API}/download?project_id=${encodeURIComponent(st.pid)}`;

function notifyDone(name) {
  try {
    if ("Notification" in window && Notification.permission === "granted") {
      const n = new Notification(t("renderDoneTitle", "모션그래픽 MP4 렌더 완료"), { body: name, tag: "motion-graphic-render" });
      n.onclick = () => window.focus();
    }
  } catch {
    /* 알림 실패 무시 */
  }
}

/** jobId: 이미 돌고 있는 저장을 이어서 보여 줄 때 그 작업 번호 */
async function runSave(jobId = "") {
  if (saving()) return toast(t("saveBusy", "다른 영상을 저장하고 있습니다. 끝난 뒤에 다시 눌러 주세요."));
  try {
    if ("Notification" in window && Notification.permission === "default") void Notification.requestPermission();
  } catch {
    /* 미지원 */
  }
  const { pid } = st;
  const name = st.project?.video_name || "";
  const before = st.save;
  const baseTitle = document.title;
  const save = { pid, job_id: jobId, state: "run", pct: 0, message: t("saveStart", "저장을 준비하고 있습니다…"), revision: st.design?.revision || 0 };
  st.save = save;
  video.pause();
  setAgentLongOperationActive(true);
  go(3);
  try {
    if (!jobId) save.job_id = (await post(`${API}/render`, { project_id: pid })).job_id;
    for (let missed = 0; ;) {
      let s;
      try {
        s = await get(`${API}/render/${save.job_id}`);
        missed = 0;
      } catch (err) {
        if (++missed > 20) throw err; // 긴 저장 중에 한두 번 답을 못 들었다고 끝내지 않는다
        await wait(3000);
        continue;
      }
      if (s.phase === "failed") throw new Error(s.message || t("renderFail", "렌더 실패"));
      if (s.phase === "ready") {
        const used = segs().flatMap((x) => (x.elements || []).map((e) => e.asset)).filter((a) => typeof a === "string" && a.startsWith("web/"));
        Object.assign(save, { state: "done", output: s.output_path || "", warning: s.warning || "", duration: s.duration_sec, credits: st.pid === pid ? [...new Set(used)] : [] });
        document.title = `✓ ${t("saveDone", "저장이 끝났습니다")} · ${baseTitle}`;
        window.addEventListener("focus", () => (document.title = baseTitle), { once: true });
        if (document.hasFocus()) document.title = baseTitle;
        notifyDone(name);
        if (st.pid === pid) refresh();
        else toast(tf("saveOther", "“{name}” 저장이 끝났습니다.", { name }));
        return;
      }
      Object.assign(save, { pct: Number(s.progress || 0), message: s.message || "" });
      document.title = `${Math.round(save.pct)}% · ${baseTitle}`;
      if (st.step === 3 && st.pid === pid) renderSave();
      await wait(1000);
    }
  } catch (err) {
    st.save = before?.state === "done" ? before : null;
    document.title = baseTitle;
    if (st.pid === pid) go(2);
    if (save.cancelled) toast(t("saveCancelled", "저장을 취소했습니다."));
    else throw err;
  } finally {
    setAgentLongOperationActive(running());
    if (st.pid && !$("step2").hidden) renderControls();
  }
}

async function openFolder(path, body) {
  const r = await post(path, body);
  if (r && !r.ok) throw new Error(`${t("openDirFail", "폴더를 열지 못했습니다.")}\n${r.path || ""}`);
}

/* ── 내 이미지: 올려 두고 특정 자막에 넣기 ───────────────────────────── */

async function loadUserImages() {
  const { pid } = st;
  let items = [];
  try {
    items = (await get(`${API}/project/${pid}/user-images`)).items || [];
  } catch { /* 없는 것으로 본다 */ }
  if (pid !== st.pid) return;
  st.uimgs = items;
  if (st.step === 1 && !gateKind()) {
    renderUserImages();
    renderOptions();
  }
  if ($("uimg-dialog").open) fillPlaceImages();
}

function renderUserImages() {
  $("btn-uimg").disabled = !st.pid || !st.agentOk || running();
  $("btn-uimg").title = st.pid ? "" : t("uimgNeed", "내 영상을 먼저 넣어 주세요");
  $("uimg-list").replaceChildren(...st.uimgs.map((im) => h("li", { title: im.name }, h("img", { src: assetSrc(im.path), alt: "" }), h("span", { text: im.name }),
    h("button", { text: "✕", title: t("uimgDelete", "삭제"), "aria-label": `${t("uimgDelete", "삭제")} ${im.name}`, disabled: running(), on: run(async () => {
      await requestAgent({ method: "DELETE", path: `${API}/project/${st.pid}/user-images/${encodeURIComponent(im.name)}` });
      await loadUserImages();
      await afterInputs();
    }) }))));
}

const toBase64 = (blob) => new Promise((resolve, reject) => {
  const r = new FileReader();
  r.onload = () => resolve(String(r.result).split(",")[1] || "");
  r.onerror = () => reject(r.error);
  r.readAsDataURL(blob);
});

async function uploadImages(files) {
  if (!files.length) return;
  if (!st.pid) return toast(t("uimgNeed", "내 영상을 먼저 넣어 주세요"));
  const { pid } = st;
  const failed = [];
  for (const f of files) {
    try {
      if (f.size > 10 * 1024 * 1024) throw new Error(t("uimgTooBig", "이미지는 한 장에 10MB까지 올릴 수 있습니다."));
      await post(`${API}/project/${pid}/user-images`, { name: f.name, data: await toBase64(f) });
    } catch (err) {
      failed.push(`${f.name}: ${err?.message || err}`);
    }
  }
  if (pid !== st.pid) return;
  await loadUserImages();
  await afterInputs();
  if (failed.length) showError(failed.join("\n"));
}

function fillPlaceImages() {
  const pick = $("uimg-pick");
  const had = new Set([...pick.options].map((o) => o.value));
  const keep = pick.value;
  pick.replaceChildren(...st.uimgs.map((im) => new Option(im.name, im.name)));
  pick.value = st.uimgs.find((im) => had.size && !had.has(im.name))?.name || (st.uimgs.some((im) => im.name === keep) ? keep : st.uimgs[0]?.name || "");
  showPlaceImage();
}

function showPlaceImage() {
  const im = st.uimgs.find((x) => x.name === $("uimg-pick").value);
  $("uimg-preview").hidden = !im;
  if (im) $("uimg-preview").src = assetSrc(im.path);
  $("uimg-place").disabled = !im;
}

function openPlace() {
  const s = selected();
  const lines = st.range ? st.subs.filter((x) => x.e > st.range.a && x.s < st.range.b) : s ? linesOf(s) : [];
  const near = lines.length ? lines : [st.subs.find((x) => x.s >= (s?.from || 0)) || st.subs[0]];
  const options = () => st.subs.map((x) => new Option(`${x.n}. ${mm(x.a)} · ${String(x.t || "").slice(0, 32)}`, String(x.n)));
  $("uimg-from").replaceChildren(...options());
  $("uimg-to").replaceChildren(...options());
  $("uimg-from").value = String(near[0].n);
  $("uimg-to").value = String(near.at(-1).n);
  $("uimg-caption").value = "";
  $("uimg-pick").replaceChildren();
  fillPlaceImages();
  $("uimg-dialog").showModal();
}

async function placeImage() {
  const sub = Number($("uimg-from").value);
  $("uimg-place").disabled = true;
  try {
    const res = await post(`${API}/project/${st.pid}/design/place-image`, {
      client: st.aiClient, model: st.aiModel, effort: st.aiEffort, file: $("uimg-pick").value, sub, sub_end: Math.max(sub, Number($("uimg-to").value)), caption: $("uimg-caption").value.trim(),
    });
    $("uimg-dialog").close();
    followJob(res);
  } finally {
    $("uimg-place").disabled = false;
  }
}

/* ── 이벤트 ───────────────────────────────────────────────────────── */

const click = (id, fn) => $(id).addEventListener("click", run(fn));

$("steps").addEventListener("click", (ev) => {
  const b = ev.target.closest("button");
  if (b && Number(b.dataset.step) !== st.step) go(Number(b.dataset.step));
});
async function installAgain() {
  st.install = { pct: 0, step: "", failed: "" };
  refresh();
  await post(`${API}/prepare?force=true`);
  void watchInstall();
}
click("pill", () => (st.agentOld ? askUpdateAgain() : pickedAiReady() && !st.ready && st.install.failed ? installAgain() : openAiSettings()));
click("ai-settings", openAiSettings);
click("gate-open", openAiSettings);
click("gate-retry", async () => {
  const kind = gateKind();
  if (kind === "old") return askUpdateAgain();
  if (kind === "install") return installAgain();
  st.probed.clear();
  await loadAiClients(true);
});
click("btn-help", () => dialog(t("helpT", "이렇게 쓰세요"), h("ol", {},
  h("li", {}, h("b", { text: t("step1", "영상 올리기") }), t("help1", "내 영상과 따라 하고 싶은 영상을 넣고 「설계 시작」을 누릅니다.")),
  h("li", {}, h("b", { text: t("step2", "설계·미리보기") }), t("help2", "고칠 장면을 누르고 바꿀 내용을 한 줄로 적습니다. 색 막대를 끌면 원하는 시간만 고를 수 있습니다. 스페이스바는 재생, 화살표는 한 프레임씩 이동합니다.")),
  h("li", {}, h("b", { text: t("step3", "저장") }), t("help3", "「MP4로 저장」을 누릅니다.")))));

$("srt-file").addEventListener("change", run(async () => {
  const [file] = $("srt-file").files;
  $("srt-file").value = "";
  if (file) await useSrt(file);
}));
$("ai-model").addEventListener("change", () => {
  st.aiModel = $("ai-model").value;
  if (st.aiClient) lsSet(`${LS.model}:${st.aiClient}`, st.aiModel);
  renderOptions();
});
$("ai-effort").addEventListener("change", () => {
  st.aiEffort = $("ai-effort").value;
  lsSet(LS.effort, st.aiEffort);
  renderOptions();
});
click("btn-dir", () => $("dir-file").click());
$("dir-file").addEventListener("change", run(async () => {
  const [file] = $("dir-file").files;
  $("dir-file").value = "";
  if (!file) return;
  directives.value = await readTextFile(file);
  renderOptions();
  renderStart();
}));
directives.addEventListener("input", () => {
  renderOptions();
  renderStart();
});
click("btn-uimg", () => $("uimg-file").click());
click("uimg-more", () => $("uimg-file").click());
$("uimg-file").addEventListener("change", run(async () => {
  const files = [...$("uimg-file").files];
  $("uimg-file").value = "";
  await uploadImages(files);
}));
click("btn-cut", async () => {
  $("btn-cut").disabled = true;
  try {
    await post(`${CUT_API}/prepare`);
    void watchCutout();
  } catch (err) {
    $("btn-cut").disabled = false;
    throw err;
  }
});
click("btn-design", () => runDesign());
click("btn-fresh", () => runDesign(true));
click("btn-new", newVideo);
click("btn-new2", newVideo);
click("btn-recent-all", () => {
  st.recentAll = !st.recentAll;
  renderRecent();
  void loadRecentInfo();
});

$("view-seg").addEventListener("click", (ev) => {
  const { view } = ev.target.dataset;
  if (view && view !== st.view) setView(view);
});
click("btn-play", togglePlay);
stage.addEventListener("click", togglePlay);
click("seg-prev", () => stepSeg(-1));
click("seg-next", () => stepSeg(1));
video.addEventListener("play", () => (st.still = null));
for (const name of ["play", "pause"]) video.addEventListener(name, () => ($("btn-play").textContent = video.paused ? t("play", "재생") : t("pause", "멈춤")));
$("edit").addEventListener("submit", (ev) => {
  ev.preventDefault();
  run(() => runEdit())();
});
click("btn-render", () => (st.design && !st.design.applied ? applyOldDesign() : runSave()));
click("btn-settings", () => go(1));
click("btn-open-dir", () => openFolder(`${API}/project/${st.pid}/open-dir`));
click("btn-render-cancel", async () => {
  const s = mySave();
  if (!s?.job_id) return;
  s.cancelled = true;
  await post(`${API}/render/${s.job_id}/cancel`).catch(() => {});
});
click("btn-download", () => void window.open(downloadUrl(), "_blank", "noopener,noreferrer"));
click("btn-out-folder", () => openFolder(`${API}/open-folder`, { project_id: st.pid }));
click("btn-back", () => go(2));

$("uimg-pick").addEventListener("change", showPlaceImage);
$("uimg-from").addEventListener("change", () => {
  if (Number($("uimg-to").value) < Number($("uimg-from").value)) $("uimg-to").value = $("uimg-from").value;
});
click("uimg-close", () => $("uimg-dialog").close());
click("uimg-place", placeImage);

/* 끌어다 놓기. 칸 밖에 놓아도 브라우저가 그 파일을 열어 버리지 않게 막는다. */
const zoneOf = (ev) => ev.target.closest?.("[data-drop]");
const unmark = () => document.querySelectorAll(".is-over").forEach((x) => x.classList.remove("is-over"));
document.addEventListener("dragover", (ev) => {
  if (!ev.dataTransfer?.types.includes("Files")) return;
  ev.preventDefault();
  unmark();
  zoneOf(ev)?.classList.add("is-over");
});
document.addEventListener("dragleave", (ev) => {
  if (!ev.relatedTarget) unmark();
});
document.addEventListener("drop", (ev) => {
  if (!ev.dataTransfer?.files.length) return;
  ev.preventDefault();
  unmark();
  const zone = zoneOf(ev);
  if (zone) run(dropFiles)(zone.dataset.drop, [...ev.dataTransfer.files]);
});

new ResizeObserver(() => {
  fitStage();
  drawTimeline();
}).observe(stage);
new ResizeObserver(drawTimeline).observe(tl);
/** 구글 자동 광고(양옆 세로 광고)는 화면 위에 떠서 넓은 편집 화면을 가린다. 광고는 그대로 두고 편집 화면이 비켜난다. */
function dodgeSideAds() {
  const main = document.querySelector(".mg-main");
  const W = document.documentElement.clientWidth;
  let [left, right] = [0, 0];
  if (!$("step2").hidden) {
    for (const ad of document.querySelectorAll('ins[data-side-rail-status="displayed"]')) {
      const r = ad.getBoundingClientRect();
      if (r.width < 1 || r.right <= 0 || r.left >= W) continue;
      if (r.left + r.width / 2 < W / 2) left = Math.max(left, r.right + 14);
      else right = Math.max(right, W - r.left + 14);
    }
  }
  let css = "";
  if (left || right) {
    const room = W - Math.max(24, left) - Math.max(24, right);
    const width = Math.min(1432, room);
    const a = Math.max(24, left, Math.min((W - width) / 2, W - Math.max(24, right) - width));
    css = `max-width:none;padding-left:${Math.round(a)}px;padding-right:${Math.round(W - a - width)}px`;
  }
  if (main.style.cssText.replace(/[\s;]/g, "") !== css.replace(/[\s;]/g, "")) main.style.cssText = css;
}

setInterval(() => {
  if (running() && st.step === 2) renderJob(); // 지난 시간
  dodgeSideAds();
}, 1000);
document.addEventListener("itz:lang-change", () => {
  renderSide.key = renderJob.key = "";
  buildScenes();
  void loadAiModels();
  void checkCutout();
  refresh();
});
window.addEventListener("itz:ai-setup-ready", () => void checkReadiness().catch(() => {}));
window.addEventListener("focus", () => {
  if (st.agentOk && st.aiLoaded && !pickedAiReady()) void loadAiClients(true); // 설정 화면에서 돌아오면 바로 다시 확인
});

/* ── 시작 ─────────────────────────────────────────────────────────── */

/** 에이전트에 연결되면 한 번: AI 연결 확인 → (통과하면) 설치 → 마지막 프로젝트 열기 */
async function startSteps() {
  if (st.started) return;
  st.started = true;
  void checkCutout();
  await Promise.all([checkReadiness().catch(() => {}), loadAiClients(), loadRecent()]);
}

async function openLastProject() {
  const last = lsGet(LS.last);
  if (st.pid || !last || st.waitingRefs.length) return;
  if (!st.recents.length) await loadRecent();
  if (!st.pid && st.recents.some((p) => p.id === last)) await openProject(last).catch(console.warn);
}

/** MP4 와 같은 글꼴 파일로 미리보기를 그린다 */
function loadFonts() {
  for (const [family, weight, file] of [["Pretendard", "700", "Pretendard-Bold.otf"], ["Pretendard", "900", "Pretendard-Black.otf"], ["JetBrains Mono", "700", "JetBrainsMono-Bold.ttf"]]) {
    new FontFace(family, `url(${getAgentOrigin()}${API}/fonts/${file})`, { weight }).load().then((f) => {
      document.fonts.add(f);
      renderer.invalidate();
    }).catch(() => {}); // 못 받으면 화면 글꼴로 그린다
  }
}

async function boot() {
  loadFonts();
  refresh();
  requestAnimationFrame(tick);
  const onAgent = (detail) => {
    setAgent(detail);
    if (st.agentOk && detail?.apiReady !== false) void startSteps().catch(console.warn);
  };
  startConnectionMonitor({ onChange: (_ok, detail) => onAgent(detail) }); // 화면을 연 뒤에 에이전트가 켜진 경우
  try {
    await primeLocalNetworkAccess();
    onAgent(await checkAgentConnection());
  } catch (err) {
    console.warn(err);
  }
}

void boot();
