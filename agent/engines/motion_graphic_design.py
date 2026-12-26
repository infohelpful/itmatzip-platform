"""모션그래픽 설계서 보관, AI CLI 실행, 작업 상태, 내 이미지.

새 설계(v3)는 motion_graphic_plan.py 가 만든다. 여기에는 두 방식이 함께 쓰는 것과,
이전 방식(v2) 설계서를 열어 보고 내보내는 데 필요한 것만 남아 있다.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
import uuid
from fractions import Fraction
from pathlib import Path
from typing import Any

from common.bin_manager import get_ffmpeg_exe
from common.subprocess_util import no_window_creationflags
from engines import motion_graphic as mg
from engines import motion_graphic_ai as mai
from engines import motion_graphic_analyze as mga
from engines import motion_graphic_ctx as mgx

LEAD_FRAMES = 3
_CALL_TIMEOUT = 600
CATALOG_PATH = Path(__file__).resolve().parent / "motion_graphic_core" / "catalog.json"

_lock = threading.Lock()
_jobs: dict[str, dict[str, Any]] = {}
_project_job: dict[str, str] = {}


def catalog() -> dict[str, Any]:
    """mg-core.js 의 STYLES · TEMPLATE_META · OVERLAY_FX 를 그대로 옮긴 JSON (mg-core.test.mjs 가 일치 검사)."""
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


# ── 분석 확보 ──────────────────────────────────────────────────────────

def _cues(pid: str) -> list[Any]:
    return mgx.parse_srt((mg.project_dir(pid) / "assets" / "source.srt").read_text(encoding="utf-8"))


def ensure_analysis(pid: str) -> dict[str, Any]:
    path = mg.project_dir(pid) / "analysis.json"
    data = mg._read_json(path)
    if isinstance(data, dict) and data.get("subs"):
        return data
    meta = mg.load_project(pid)
    series = mga.measure_motion(get_ffmpeg_exe(), Path(meta["video_path"]), creationflags=no_window_creationflags())
    data = mga.analyze(_cues(pid), series, fps=mga.parse_fps(meta.get("src_fps")), duration=float(meta["duration_sec"]))
    data["width"], data["height"], data["blank"], data["heard"] = meta["w"], meta["h"], bool(meta.get("blank")), bool(meta.get("heard"))
    mg._write_json(path, data)
    return data


def _subs(analysis: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {int(k): v for k, v in analysis["subs"].items()}


# ── 저장 ───────────────────────────────────────────────────────────────

def _design_path(pid: str) -> Path:
    return mg.project_dir(pid) / "design.json"


def cue_frames(analysis: dict[str, Any]) -> list[int]:
    """자막이 시작되는 프레임(−3프레임) 목록 — 전면 MG 가 자막 문장마다 반응하는 기준."""
    return sorted({max(0, int(s["s"]) - LEAD_FRAMES) for s in analysis["subs"].values()})


def load_design(pid: str) -> dict[str, Any] | None:
    data = mg._read_json(_design_path(pid))
    if not (isinstance(data, dict) and data.get("version") in (2, 3)):
        return None
    if "cues" not in data:  # 큐가 없던 이전 설계서 — 분석 결과에서 채운다
        analysis = mg._read_json(mg.project_dir(pid) / "analysis.json")
        if isinstance(analysis, dict) and analysis.get("subs"):
            data["cues"] = cue_frames(analysis)
    return data


def save_design(pid: str, design: dict[str, Any]) -> dict[str, Any]:
    design["revision"] = int(design.get("revision", 0)) + 1
    design["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    mg._write_json(_design_path(pid), design)
    mg._write_json(mg.project_dir(pid) / "segments.json", {  # 스킬 형식
        "fps": design["fps"]["value"], "width": design["width"], "height": design["height"],
        "durationInFrames": design["durationInFrames"], "source": "source.mp4", "style": design["style"],
        "segments": design["segments"]})
    return design


def thumb_path(pid: str, sid: str) -> Path | None:
    if not sid.isalnum():
        return None
    p = mg.project_dir(pid) / "design_assets" / f"seg_{sid}.jpg"
    return p if p.is_file() else None


_IMG_VARS = {"PHOTO_POINTS": ["img"], "IMAGE_CARDS": ["img1", "img2", "img3"], "SHOWCASE": ["img"]}


def _scene_subtitles(subs: dict[int, dict[str, Any]], start: int, end: int) -> list[tuple[int, dict[str, Any]]]:
    return [(n, sub) for n, sub in sorted(subs.items()) if start <= int(sub["s"]) < end]


def _source_frame_useful(subs: dict[int, dict[str, Any]], start: int, end: int) -> bool:
    """고정 배경화면 같은 원본을 소재로 재사용하지 않는다."""
    relevant = _scene_subtitles(subs, start, end)
    return any(float(s.get("mean") or 0) >= 1 and float(s.get("moving") or 0) >= .1 for _, s in relevant)


def _graphic_fallback(scene: dict[str, Any], seg: dict[str, Any], cat: dict[str, Any]) -> None:
    """사진을 구하지 못한 장면을 같은 메시지의 그래픽 장면으로 바꾼다."""
    old = scene["vars"]
    typ = scene["template"]
    if typ == "PHOTO_POINTS" and any(old.get(f"p{i}") for i in range(1, 4)):
        new_type = "CHECKLIST"
        new_vars = {"header": (scene.get("keys") or [{}])[0].get("text") or seg.get("title") or "핵심 내용"}
        new_vars.update({f"c{i}": " · ".join(filter(None, (old.get(f"p{i}"), old.get(f"d{i}"))))
                         for i in range(1, 4) if old.get(f"p{i}") or old.get(f"d{i}")})
    elif typ == "IMAGE_CARDS" and old.get("t1") and old.get("t2"):
        new_type = "COMPARE"
        new_vars = {"header": old.get("header") or seg.get("title") or "비교", "left": old["t1"],
                    "left_sub": old.get("s1", ""), "right": old["t2"], "right_sub": old.get("s2", ""),
                    "verdict": old.get("t3", "")}
    else:
        new_type = "STATEMENT"
        new_vars = {"header": old.get("header") or seg.get("title") or "핵심 내용",
                    "text": old.get("caption") or old.get("t1") or (scene.get("keys") or [{}])[0].get("text") or seg.get("title") or "핵심 내용",
                    "chip": old.get("chip") or old.get("s1") or ""}
    meta = next(t for t in cat["templates"] if t["id"] == new_type)
    scene["template"] = new_type
    scene["vars"] = {k: str(v)[:meta["max"][k]] for k, v in new_vars.items() if k in meta["vars"] and v}
    scene["beats"] = scene["beats"][:len(meta["slots"])]


def finalize_design(design: dict[str, Any], analysis: dict[str, Any]) -> dict[str, int]:
    """설계 저장·적용 전에 자막 반응과 소재를 보정하고 결과를 기록한다."""
    subs = _subs(analysis)
    cat = catalog()
    report = {"keys_added": 0, "graphic_fallbacks": 0, "stale_frames_removed": 0}
    for seg in design["segments"]:
        if seg["type"] != "FULL":
            continue
        scenes = [sc for sc in seg.get("scenes") or [] if sc.get("beats") and
                  isinstance(sc["beats"][0].get("frame"), int) and
                  seg["from"] <= sc["beats"][0]["frame"] < seg["from"] + seg["durationInFrames"]]
        scenes.sort(key=lambda sc: sc["beats"][0]["frame"])
        scenes = [sc for i, sc in enumerate(scenes) if i == 0 or sc["beats"][0]["frame"] > scenes[i - 1]["beats"][0]["frame"]]
        if not scenes:
            first = _scene_subtitles(subs, seg["from"], seg["from"] + seg["durationInFrames"])
            scenes = [{"template": "STATEMENT", "vars": {"text": seg.get("title") or "핵심 내용"},
                       "beats": [{"sub": first[0][0] if first else None, "frame": seg["from"]}]}]
        scenes[0]["beats"][0]["frame"] = seg["from"]
        seg["scenes"] = scenes
        for i, scene in enumerate(scenes):
            start = scene["beats"][0]["frame"]
            end = scenes[i + 1]["beats"][0]["frame"] if i + 1 < len(scenes) else seg["from"] + seg["durationInFrames"]
            relevant = _scene_subtitles(subs, start, end)
            existing = {k.get("sub") for k in scene.get("keys") or []}
            for n, sub in relevant:
                if n not in existing:
                    text = re.sub(r"\s+", " ", str(sub.get("t") or "")).strip(" .,!?…")[:14]
                    scene.setdefault("keys", []).append({"sub": n, "frame": max(start, int(sub["s"]) - LEAD_FRAMES),
                                                         "text": text or seg.get("title") or "핵심 내용"})
                    report["keys_added"] += 1
            if scene.get("keys"):
                scene["keys"].sort(key=lambda k: k["frame"])
            names = _IMG_VARS.get(scene["template"])
            if not names:
                continue
            useful = _source_frame_useful(subs, start, end)
            for name in names:
                value = scene["vars"].get(name)
                if isinstance(value, str) and value.startswith("frames/") and not useful:
                    del scene["vars"][name]
                    report["stale_frames_removed"] += 1
            required = [name for name in names if scene["template"] != "IMAGE_CARDS" or scene["vars"].get("t" + name[-1])]
            if not required or any(not scene["vars"].get(name) for name in required):
                _graphic_fallback(scene, seg, cat)
                report["graphic_fallbacks"] += 1
        seg["beats"] = [b for sc in scenes for b in sc["beats"]]
    design["quality"] = report
    return report


def discard_missing_media(pid: str, design: dict[str, Any]) -> int:
    """파일이 없거나 프로젝트 밖을 가리키는 이미지 참조를 제거한다."""
    root = (mg.project_dir(pid) / "assets").resolve()
    removed = 0
    for seg in design["segments"]:
        for scene in seg.get("scenes") or []:
            for name, value in list(scene.get("vars", {}).items()):
                if not isinstance(value, str) or not value.startswith(("web/", "frames/", "user/")):
                    continue
                path = (root / value).resolve()
                if not path.is_relative_to(root) or not path.is_file():
                    del scene["vars"][name]
                    removed += 1
    return removed


def validate_design(design: dict[str, Any]) -> None:
    """적용 가능한 타임라인인지 확인한다. 자동 보정 후에도 남은 오류는 적용을 막는다."""
    end = 0
    for seg in design["segments"]:
        start = int(seg["from"])
        stop = start + int(seg["durationInFrames"])
        if start != end or stop <= start:
            raise ValueError("설계 구간이 비거나 겹칩니다.")
        end = stop
        if seg["type"] == "FULL":
            scenes = seg.get("scenes") or []
            if not scenes or scenes[0]["beats"][0]["frame"] != start:
                raise ValueError(f"{seg['id']} 구간에 시작 장면이 없습니다.")
            if any(not sc.get("beats") or not start <= sc["beats"][0]["frame"] < stop for sc in scenes):
                raise ValueError(f"{seg['id']} 구간의 장면 시간이 잘못됐습니다.")
        if any(isinstance(v, str) and v.startswith("asset:") for sc in seg.get("scenes") or [] for v in sc.get("vars", {}).values()):
            raise ValueError(f"{seg['id']} 구간에 받지 못한 이미지 참조가 남아 있습니다.")
    if end != int(design["durationInFrames"]):
        raise ValueError("설계가 영상 끝까지 이어지지 않습니다.")


def fill_missing_images(pid: str, design: dict[str, Any], analysis: dict[str, Any] | None = None) -> int:
    """장면에 실제 움직임이 있는 경우에만 원본 화면을 소재로 캡처한다."""
    analysis = analysis or ensure_analysis(pid)
    subs = _subs(analysis)
    video = Path(mg.load_project(pid)["video_path"])
    fps = float(Fraction(design["fps"]["num"], design["fps"]["den"]))
    out_dir = mg.project_dir(pid) / "assets" / "frames"
    out_dir.mkdir(parents=True, exist_ok=True)
    filled = 0
    for seg in design["segments"]:
        scenes = seg.get("scenes") or []
        for i, sc in enumerate(scenes):
            names = _IMG_VARS.get(sc["template"])
            if not names:
                continue
            want = [n for n in names if not sc["vars"].get(n)]
            # IMAGE_CARDS 는 카드 제목(t1..)이 있는 자리만
            if sc["template"] == "IMAGE_CARDS":
                want = [n for n in want if sc["vars"].get("t" + n[-1])]
            if not want:
                continue
            start = sc["beats"][0]["frame"]
            end = scenes[i + 1]["beats"][0]["frame"] if i + 1 < len(scenes) else seg["from"] + seg["durationInFrames"]
            if not _source_frame_useful(subs, start, end):
                continue
            span = max(1, min(end - start, 300))
            for k, name in enumerate(want):
                t = (start + span * (k + 1) / (len(want) + 1)) / fps
                path = out_dir / f"f_{int(round(t * 100)):07d}.jpg"
                if not path.is_file():
                    subprocess.run([str(get_ffmpeg_exe()), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video),
                                    "-frames:v", "1", "-vf", "scale=1280:-2", "-q:v", "3", str(path)],
                                   capture_output=True, timeout=60, creationflags=no_window_creationflags())
                if path.is_file():
                    sc["vars"][name] = f"frames/{path.name}"
                    filled += 1
    return filled


def apply(pid: str, value: bool = True) -> dict[str, Any]:
    design = load_design(pid)
    if not design:
        raise ValueError("설계서가 없습니다. 먼저 「설계」를 실행하세요.")
    if value and design["version"] == 2:
        analysis = ensure_analysis(pid)
        discard_missing_media(pid, design)
        fill_missing_images(pid, design, analysis)
        finalize_design(design, analysis)
        validate_design(design)
    design["applied"] = bool(value)
    return save_design(pid, design)


# ── CLI ────────────────────────────────────────────────────────────────

class BadAnswer(RuntimeError):
    """답은 왔지만 JSON 으로 읽을 수 없다. 다시 물으면 대개 풀린다."""


def parse_json_answer(client: str, raw: str) -> dict[str, Any]:
    raw = raw.strip()
    if client == "antigravity":
        events = [json.loads(line) for line in raw.splitlines() if line.strip().startswith("{")]
        final = next((e.get("result", {}) for e in reversed(events) if e.get("event") == "result"), None)
        if not final or final.get("status") != "SUCCESS":
            raise RuntimeError("Antigravity 응답 실패: " + str((final or {}).get("error", "결과가 없습니다."))[:300])
        raw = str(final.get("response", "")).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise BadAnswer("AI 가 JSON 을 돌려주지 않았습니다.")
    try:
        answer = json.loads(raw[start:end + 1])
    except ValueError as exc:
        raise BadAnswer(f"AI 답의 JSON 형식이 깨졌습니다: {exc}") from exc
    if not isinstance(answer, dict):
        raise BadAnswer("AI 답이 JSON 객체가 아닙니다.")
    return answer


def why_failed(client: str, code: int, err: str, out: str) -> str:
    """AI 실행이 실패한 까닭을 사람이 바로 알아볼 말로."""
    name, text = mai.LABELS[client], f"{err}\n{out}"
    if re.search(r"(?i)usage limit|hit your limit|rate limit|limit reached|quota|too many requests|out of credits", text):
        when = re.search(r"(?i)(?:try again (?:at|in)|resets?(?: at| in)?) ([^\n.\"}]{2,40})", text)
        return f"{name} 사용 한도를 넘었습니다" + (f" (다시 쓸 수 있는 때: {when.group(1).strip()})" if when else "") + ". 끝난 단계는 저장되어 있으니, 다른 AI 를 고르거나 나중에 「이어서 설계」를 누르면 됩니다."
    if re.search(r"(?i)not logged in|please run /login|login required|unauthorized|authentication|failed to authenticate|auth login|OAuth.{0,20}expired|\b401\b", text):
        return f"{name} 로그인이 풀렸습니다. 다시 로그인한 뒤 「이어서 설계」를 누르세요."
    lines = [x.strip() for x in (err.strip() or out.strip()).splitlines() if x.strip()]
    return f"{name} 실행 실패 (종료 코드 {code}). " + " / ".join(lines[-3:])[:300]


def _cli(job_id: str, client: str, prompt: str, work: Path, effort: str, images: list[Path] | None = None, web: bool = False) -> dict[str, Any]:
    exe = mai._executable(client)
    cmd = mai._command(client, exe)
    extra = mai.model_args(client, _jobs.get(job_id, {}).get("model", ""))
    at = 2 if client == "codex" else 1
    cmd[at:at] = extra
    chosen = _jobs.get(job_id, {}).get("effort", "")
    if chosen:
        effort = chosen   # 사용자가 고른 노력 수준이 작업별 기본값보다 우선
        if client == "antigravity":
            cmd = [c if c != "medium" else effort for c in cmd]
    if client == "claude":
        cmd = [c if c != "medium" else effort for c in cmd]
        if images:
            i = cmd.index("--tools")
            cmd[i:i + 2] = ["--tools", "Read", "--allowedTools", "Read", *(x for d in sorted({str(p.parent) for p in images}) for x in ("--add-dir", d))]
            prompt = "먼저 이 그림을 모두 Read 로 보세요:\n" + "\n".join(map(str, images)) + "\n\n" + prompt
    elif client == "codex":
        cmd = [c.replace('"medium"', f'"{effort}"') for c in cmd]
        if images:
            cmd = cmd[:-1] + [x for p in images for x in ("-i", str(p))] + ["-"]
    elif images:
        cmd += [x for d in sorted({str(p.parent) for p in images}) for x in ("--add-dir", d)]
        prompt = "먼저 이 그림 파일을 모두 열어 보세요:\n" + "\n".join(map(str, images)) + "\n\n" + prompt
    if web:
        cmd = mai.web_command(client, cmd)
    cli_input = (json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
                 if client == "antigravity" else prompt)
    work.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", cwd=str(work), creationflags=no_window_creationflags(),
                            env=mai._environment(client, exe))
    with _lock:
        _jobs[job_id]["_procs"].append(proc)
        stop = _jobs[job_id].get("cancel")
    if stop:
        proc.kill()
    try:
        out, err = proc.communicate(cli_input, timeout=_CALL_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise RuntimeError("AI 응답이 10분 안에 끝나지 않았습니다.")
    finally:
        with _lock:
            _jobs[job_id]["_procs"].remove(proc)
    if _jobs[job_id].get("cancel"):
        raise InterruptedError
    if proc.returncode:
        raise RuntimeError(why_failed(client, proc.returncode, err or "", out or ""))
    (work / f"answer_{int(time.time())}_{client}_{uuid.uuid4().hex[:4]}.txt").write_text(out or "", encoding="utf-8")
    print(f"[motion_graphic_design] {client} prompt={len(prompt)}chars out={len(out or '')}chars", file=sys.stderr, flush=True)
    return parse_json_answer(client, out or "")


# ── 작업 ───────────────────────────────────────────────────────────────

def _step(job_id: str, key: str, **fields: Any) -> None:
    with _lock:
        for st in _jobs[job_id]["steps"]:
            if st["key"] == key:
                if fields.get("state") == "done" and st.get("started"):
                    fields.setdefault("elapsed", round(time.time() - st["started"], 2))
                st.update(fields)


def _worker(job_id: str, kind: str, args: tuple) -> None:
    try:
        with mg.awake():
            msg = _jobs[job_id]["_run"](job_id, *args)
        state = "done"
    except InterruptedError:
        state, msg = "cancelled", "중지했습니다."
    except Exception as exc:  # noqa: BLE001
        state, msg = "failed", str(exc)[:500]
    with _lock:
        job = _jobs[job_id]
        if job.get("cancel"):
            state, msg = "cancelled", "중지했습니다."
        finished = time.time()
        if state == "done":
            timings = " · ".join(f"{st['key']} {st['elapsed']:.1f}초" for st in job["steps"] if "elapsed" in st)
            if timings:
                msg += f" ({timings})"
        job.update(state=state, message=msg, finished=finished, elapsed=round(finished - job["created"], 2))
        for st in job["steps"]:
            if st.get("state") == "running":
                st["state"] = "failed" if state == "failed" else "cancelled"
                st["message"] = msg if state == "failed" else st.get("message", "")
            elif st.get("state") == "queued":
                st["state"] = "cancelled"


def _start(pid: str, client: str, kind: str, steps: list[str], args: tuple, model: str = "", effort: str = "", run=None) -> dict[str, Any]:
    if client not in mai.CLIENTS:
        raise ValueError("Claude Code · Codex · Antigravity 중에서 고르세요.")
    model = mai.valid_model(model)
    effort = mai.valid_effort(effort)
    meta = mg.load_project(pid)
    if meta.get("phase") != "ready":
        raise RuntimeError("영상 분석이 끝난 뒤에 실행할 수 있습니다.")
    mai._executable(client)
    with _lock:
        running = _project_job.get(pid)
        if running and _jobs.get(running, {}).get("state") == "running":
            raise RuntimeError("이 프로젝트는 이미 AI 작업이 진행 중입니다.")
        job_id = uuid.uuid4().hex[:12]
        _jobs[job_id] = {"job_id": job_id, "kind": kind, "project_id": pid, "client": client, "client_name": mai.LABELS[client], "model": model, "effort": effort,
                         "state": "running", "message": "", "created": time.time(), "finished": None, "cancel": False,
                         "_procs": [], "_run": run, "steps": [{"key": k, "state": "queued"} for k in steps]}
        _project_job[pid] = job_id
    threading.Thread(target=_worker, args=(job_id, kind, args), daemon=True).start()
    return status(job_id)


# ── 내 이미지 (사용자가 올린 사진을 특정 자막에 넣기) ─────────────────────────

USER_IMAGE_MAX = 10 * 1024 * 1024
_USER_MAGIC = ((b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"), (b"GIF87a", ".gif"), (b"GIF89a", ".gif"))


def _user_dir(pid: str) -> Path:
    return mg.project_dir(pid) / "assets" / "user"


def _image_ext(data: bytes) -> str | None:
    for magic, ext in _USER_MAGIC:
        if data.startswith(magic):
            return ext
    return ".webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None


def save_user_image(pid: str, name: str, data: bytes) -> dict[str, Any]:
    """올린 이미지를 assets/user/ 에 둔다. 확장자가 아니라 파일 내용(매직 바이트)으로 이미지인지 확인한다."""
    if len(data) > USER_IMAGE_MAX:
        raise ValueError("이미지는 한 장에 10MB 까지 올릴 수 있습니다.")
    ext = _image_ext(data)
    if not ext:
        raise ValueError("PNG · JPG · WEBP · GIF 이미지만 올릴 수 있습니다.")
    stem = re.sub(r"[^0-9A-Za-z가-힣_-]+", "_", Path(name or "image").stem).strip("_")[:40] or "image"
    folder = _user_dir(pid)
    folder.mkdir(parents=True, exist_ok=True)
    final, n = f"{stem}{ext}", 2
    while (folder / final).exists():
        final, n = f"{stem}_{n}{ext}", n + 1
    (folder / final).write_bytes(data)
    return {"name": final, "path": f"user/{final}", "size": len(data)}


def list_user_images(pid: str) -> list[dict[str, Any]]:
    folder = _user_dir(pid)
    if not folder.is_dir():
        return []
    files = sorted((f for f in folder.iterdir() if f.is_file()), key=lambda f: -f.stat().st_mtime)
    return [{"name": f.name, "path": f"user/{f.name}", "size": f.stat().st_size} for f in files]


def delete_user_image(pid: str, name: str) -> bool:
    path = (_user_dir(pid) / Path(name).name)
    if not path.is_file():
        return False
    path.unlink()
    return True


def status(job_id: str) -> dict[str, Any]:
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            raise KeyError(job_id)
        out = {k: v for k, v in job.items() if not k.startswith("_")}
        out["steps"] = [dict(s) for s in job["steps"]]
        return out


def project_status(pid: str) -> dict[str, Any] | None:
    with _lock:
        job_id = _project_job.get(pid)
    try:
        return status(job_id) if job_id else None
    except KeyError:
        return None


def cancel(job_id: str) -> bool:
    with _lock:
        job = _jobs.get(job_id)
        if not job or job["state"] != "running":
            return False
        job["cancel"] = True
        procs = list(job["_procs"])
    for proc in procs:
        try:
            proc.kill()
        except OSError:
            pass
    return True
