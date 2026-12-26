"""모션그래픽도구 FastAPI 라우터 — docs/motion-graphic-spec-v3.md.

흐름: 영상+SRT(project/init) → 참고 영상(references) → 설계(design: 스타일 분석 → 소스 판단 → 자료 검색 → 장면 → 화면 점검) → 장면 수정(design/edit)
→ MP4 내보내기(render). 이전 방식(v2) 설계서는 보기와 내보내기만 된다.

기존 플랫폼 규칙대로 prefix 는 /api/tools/motion-graphic (브라우저 → Go :19876 → 여기 :19877).
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from common.media_paths import normalize_media_path
from engines import motion_graphic as mg
from engines import motion_graphic_ai as mg_ai
from engines import motion_graphic_assets as mg_assets
from engines import motion_graphic_design as mg_design
from engines import motion_graphic_plan as mg_plan
from engines import motion_graphic_reference as mg_ref
from engines import motion_graphic_styles as mg_styles
from engines import motion_graphic_ctx as mgx

router = APIRouter(prefix="/api/tools/motion-graphic", tags=["motion-graphic"])

_VIDEO_EXT = {".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi"}
_AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"}
_VIDEO_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
                ".mkv": "video/x-matroska", ".avi": "video/x-msvideo"}


# ── 준비 ───────────────────────────────────────────────────────────────

class PrepareStatus(BaseModel):
    phase: str
    progress: float
    message: str | None = None
    step: str | None = None
    detail: str | None = None


_prepare_state = PrepareStatus(phase="not_started", progress=0.0, message="모션그래픽 엔진 준비를 시작하세요.")
_prepare_lock = threading.RLock()
_prepare_thread: threading.Thread | None = None


def _set_prepare(phase: str, progress: float, message: str | None = None, *, step: str | None = None,
                 detail: str | None = None) -> None:
    with _prepare_lock:
        _prepare_state.phase = phase
        _prepare_state.progress = progress
        _prepare_state.message = message
        _prepare_state.step = step
        _prepare_state.detail = detail


def _run_prepare() -> None:
    def report(pct: float, step: str, detail: str = "") -> None:
        phase = "downloading" if ("다운로드" in detail or "Chrome" in detail) else "installing_dependencies"
        _set_prepare(phase, float(pct), f"{step} — {detail}" if detail else step, step=step, detail=detail or None)

    try:
        mg.prepare(report)
        _set_prepare("ready", 100.0, "모션그래픽 엔진 준비가 완료되었습니다.", step="완료",
                     detail=f"Node {mg.NODE_VERSION} · Premotion(Remotion) · {mg.runtime_root()}")
    except Exception as exc:  # noqa: BLE001
        _set_prepare("failed", 0.0, f"준비 중 오류가 발생했습니다: {exc}", step="오류", detail=str(exc))


@router.get("/readiness")
def get_readiness() -> dict[str, Any]:
    try:
        r = mg.readiness()
        return {"ok": True, "tool": "motion-graphic", "binaries": r, "nvenc": None}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "tool": "motion-graphic", "error": str(exc),
                "binaries": {"ffmpeg": False, "node": False, "premotion_core": False, "browser": False, "ready": False}}


@router.post("/prepare")
def post_prepare(force: bool = Query(False)) -> PrepareStatus:
    global _prepare_thread
    with _prepare_lock:
        if _prepare_thread is not None and _prepare_thread.is_alive():
            return _prepare_state.model_copy()
        if not force and mg.is_ready():
            _set_prepare("ready", 100.0, "모션그래픽 엔진이 이미 준비되어 있습니다.", step="완료")
            return _prepare_state.model_copy()
        _set_prepare("installing_dependencies", 2.0, "모션그래픽 엔진 준비를 시작합니다…", step="설치 시작",
                     detail="FFmpeg · Node.js 포터블 · Premotion(Remotion)")
        _prepare_thread = threading.Thread(target=_run_prepare, daemon=True, name="mg-prepare")
        _prepare_thread.start()
        return _prepare_state.model_copy()


@router.get("/prepare/status")
def get_prepare_status() -> PrepareStatus:
    with _prepare_lock:
        return _prepare_state.model_copy()


# ── 프로젝트 ───────────────────────────────────────────────────────────

class ProjectInitBody(BaseModel):
    video_path: str = Field(..., min_length=1, description="로컬 영상 또는 음원 경로")
    srt_path: str | None = Field(None, description="로컬 SRT 경로 (srt_text 와 둘 중 하나)")
    srt_text: str | None = Field(None, max_length=4_000_000, description="SRT 본문 (브라우저에서 읽은 내용)")
    srt_name: str | None = Field(None, max_length=200)


def _resolve_file(raw: str, allowed: set[str], label: str) -> Path:
    path = Path(normalize_media_path(raw))
    if not path.is_absolute() or not path.is_file():
        raise HTTPException(status_code=400, detail=f"{label} 파일을 찾을 수 없습니다: {raw}")
    if path.suffix.lower() not in allowed:
        raise HTTPException(status_code=415, detail=f"지원하지 않는 {label} 형식입니다: {path.suffix}")
    return path


def _read_srt(path: Path) -> str:
    data = path.read_bytes()
    if len(data) > 4_000_000:
        raise HTTPException(status_code=413, detail="SRT 파일이 너무 큽니다.")
    for enc in ("utf-8-sig", "cp949", "utf-16"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise HTTPException(status_code=400, detail="SRT 인코딩을 읽지 못했습니다 (UTF-8 권장).")


@router.post("/project/init")
def post_project_init(body: ProjectInitBody) -> dict[str, Any]:
    video = _resolve_file(body.video_path, _VIDEO_EXT | _AUDIO_EXT, "영상·음원")
    srt_name = body.srt_name or "source.srt"
    if body.srt_text and body.srt_text.strip():
        srt_text = body.srt_text
    elif body.srt_path:
        srt_file = _resolve_file(body.srt_path, {".srt", ".vtt"}, "자막")
        srt_text = _read_srt(srt_file)
        srt_name = srt_file.name
    else:
        sibling = next((video.with_suffix(ext) for ext in (".srt", ".SRT") if video.with_suffix(ext).is_file()), None)
        srt_text = _read_srt(sibling) if sibling else None  # 자막이 없으면 음성을 인식해 만든다
        srt_name = sibling.name if sibling else ""
    try:
        pid = mg.create_project(video, srt_text, srt_name)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"project_id": pid, "phase": "preprocessing"}


@router.get("/projects")
def get_projects(limit: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
    return {"projects": mg.list_projects(limit), "active": mg.active_project()}


def _project_or_404(pid: str) -> str:
    try:
        if not mg.project_exists(pid):
            raise HTTPException(status_code=404, detail=f"프로젝트를 찾을 수 없습니다: {pid}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return pid


@router.get("/project/{pid}")
def get_project(pid: str, include: str = Query("", description="subs,waveform 콤마 구분")) -> dict[str, Any]:
    _project_or_404(pid)
    meta = mg.load_project(pid)
    out: dict[str, Any] = {"project": meta, "design": mg_design.load_design(pid), "job": mg_design.project_status(pid),
                           "credits": mg_assets.read_credits(mg.project_dir(pid) / "assets")}
    wants = {x.strip() for x in include.split(",") if x.strip()}
    out["render_job"] = mg.running_render(pid)
    out["resume"] = mg_plan.unfinished(pid) if meta.get("phase") == "ready" and (out["job"] or {}).get("state") != "running" else None
    if meta.get("phase") == "ready":
        analysis = mg._read_json(mg.project_dir(pid) / "analysis.json")
        if isinstance(analysis, dict):
            out["analysis"] = {k: analysis.get(k) for k in ("fps", "duration_sec", "duration_frames", "static_runs",
                                                            "logo_candidates", "motion", "sample_fps", "width", "height")}
            if "subs" in wants:
                out["subs"] = analysis.get("subs")
        if "waveform" in wants:
            out["waveform"] = mg._read_json(mg.project_dir(pid) / "waveform.json", {"levels": []})
    return out


@router.get("/project/{pid}/revision")
def get_project_revision(pid: str) -> dict[str, Any]:
    """미리보기 폴링용 — 설계서 revision 과 진행 중 AI 작업."""
    _project_or_404(pid)
    meta = mg.load_project(pid)
    design = mg_design.load_design(pid)
    return {"revision": (design or {}).get("revision", 0), "phase": meta.get("phase"), "progress": meta.get("progress"),
            "message": meta.get("message"), "job": mg_design.project_status(pid)}


@router.post("/project/{pid}/open")
def post_project_open(pid: str) -> dict[str, Any]:
    _project_or_404(pid)
    mg.set_active_project(pid)
    return {"ok": True, "project_id": pid}


# ── 설계 ───────────────────────────────────────────────────────────────

@router.get("/catalog")
def get_catalog() -> dict[str, Any]:
    """스타일 프리셋 · FULL 장면 템플릿 · OVERLAY 효과 목록 (mg-core.js 와 같은 내용)."""
    return mg_design.catalog()


@router.get("/styles")
def get_styles(exclude: str | None = Query(None)) -> dict[str, Any]:
    """작업 내역: 지금까지 만든 프로젝트의 디자인(색·배경·움직임). 열린 프로젝트(exclude)는 뺀다."""
    return {"styles": mg_styles.list_styles(exclude)}


@router.get("/ai/clients")
def get_ai_clients(refresh: bool = Query(False)) -> dict[str, Any]:
    clients = mg_ai.clients_status(refresh)
    return {"clients": clients, "refreshing": mg_ai.status_refreshing(), "settings_url": mg_ai.SETTINGS_URL}


class AiCheckBody(BaseModel):
    client: str


@router.post("/ai/check")
def post_ai_check(body: AiCheckBody) -> dict[str, Any]:
    """짧은 시험 질문을 보내 실제로 답하는지 확인한다. 결과는 /ai/clients 로 본다."""
    try:
        mg_ai.check_client(body.client)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return get_ai_clients()


@router.get("/ai/models")
def get_ai_models(client: str) -> dict[str, Any]:
    """AI 별로 고를 수 있는 모델 목록. 빈 목록이면 화면은 '기본 모델'만 보여준다."""
    return {"client": client, "models": mg_ai.models_for(client)}


class DesignBody(BaseModel):
    client: str
    model: str = ""             # 빈 값 = 그 AI 의 기본 모델
    effort: str = ""            # 빈 값 = 자동 | low | medium | high | xhigh
    directives: str = Field("", max_length=20000)
    instruction: str = Field("", max_length=2000)
    start_sec: float | None = Field(None, ge=0)   # 일부 구간만 설계 (둘 다 있을 때)
    end_sec: float | None = Field(None, ge=0)
    fresh: bool = False         # 중간에 멈춘 설계가 있어도 처음부터 다시


class EditBody(BaseModel):
    client: str
    model: str = ""
    effort: str = ""
    request: str = Field("", max_length=1000)
    segment_id: str | None = None
    frame: int | None = None
    source: str | None = None        # 이 장면의 소스를 직접 정함: GRAPHIC | PRODUCT | PHOTO | VIDEO | SOURCE | NONE
    use: list[str] = Field(default_factory=list, max_length=8)  # 꼭 쓸 자료 id
    start_frame: int | None = None   # 타임라인에서 고른 시간 범위 (원본 fps 프레임)
    end_frame: int | None = None
    search: bool = False             # 이 장면에 쓸 사진·영상을 웹에서 새로 찾는다


# ── 참고 영상 ──────────────────────────────────────────────────────────

class ReferenceBody(BaseModel):
    path: str = Field(..., max_length=1000)


class ReferenceOrderBody(BaseModel):
    keys: list[str] = Field(..., max_length=mg_ref.MAX_REFERENCES)


@router.get("/project/{pid}/references")
def get_references(pid: str) -> dict[str, Any]:
    _project_or_404(pid)
    return {"items": mg_plan.list_references(pid), "max": mg_ref.MAX_REFERENCES}


@router.post("/project/{pid}/references")
def post_reference(pid: str, body: ReferenceBody) -> dict[str, Any]:
    _project_or_404(pid)
    try:
        path = _resolve_file(body.path, _VIDEO_EXT, "참고 영상")
        return {"items": mg_plan.add_reference(pid, str(path)), "max": mg_ref.MAX_REFERENCES}
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/project/{pid}/references/order")
def post_reference_order(pid: str, body: ReferenceOrderBody) -> dict[str, Any]:
    """순서 바꾸기와 빼기. 첫 번째가 메인이고, 목록에 없는 것은 뺀다."""
    _project_or_404(pid)
    try:
        return {"items": mg_plan.order_references(pid, body.keys), "max": mg_ref.MAX_REFERENCES}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/references/{key}/{name}")
def get_reference_image(key: str, name: str) -> FileResponse:
    try:
        folder = mg_ref.folder_of(key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    path = folder / Path(name).name
    if path.suffix != ".jpg" or not path.is_file():
        raise HTTPException(status_code=404, detail="그림이 없습니다.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@router.get("/fonts/{name}")
def get_font(name: str) -> FileResponse:
    """미리보기가 MP4 와 같은 글꼴을 쓰도록 엔진에 든 글꼴을 준다."""
    path = mg.font_path(name)
    if not path:
        raise HTTPException(status_code=404, detail="글꼴이 없습니다.")
    return FileResponse(path, media_type="font/otf" if path.suffix == ".otf" else "font/ttf",
                        headers={"Cache-Control": "max-age=604800"})


def _media_url(request: Request, pid: str) -> str:
    """Remotion 이 원본을 읽을 주소 — 이 요청이 들어온 같은 서버의 /media (Range 지원)."""
    return f"{str(request.base_url).rstrip('/')}/api/tools/motion-graphic/media/{pid}"


@router.post("/project/{pid}/design")
def post_design(pid: str, body: DesignBody, request: Request) -> dict[str, Any]:
    _project_or_404(pid)
    try:
        mg_ai.require_connected(body.client)
        span = (body.start_sec, body.end_sec) if body.start_sec is not None and body.end_sec is not None else None
        if span and span[1] - span[0] < 3:
            raise ValueError("설계할 구간은 3초 이상이어야 합니다.")
        return mg_plan.start(pid, body.client, body.directives, body.instruction, body.model, body.effort, span, _media_url(request, pid), body.fresh)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/project/{pid}/design/edit")
def post_design_edit(pid: str, body: EditBody) -> dict[str, Any]:
    _project_or_404(pid)
    try:
        mg_ai.require_connected(body.client)
        return mg_plan.start_edit(pid, body.client, body.request, body.segment_id, body.frame, body.start_frame, body.end_frame, body.source, body.use, body.model, body.effort, body.search)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class UserImageBody(BaseModel):
    name: str = Field(..., max_length=200)
    data: str = Field(..., max_length=16 * 1024 * 1024)  # base64


class PlaceImageBody(BaseModel):
    client: str
    model: str = ""
    effort: str = ""
    file: str = Field(..., max_length=200)
    sub: int
    sub_end: int | None = None
    caption: str = Field("", max_length=60)


@router.get("/project/{pid}/user-images")
def get_user_images(pid: str) -> dict[str, Any]:
    _project_or_404(pid)
    return {"items": mg_design.list_user_images(pid)}


@router.post("/project/{pid}/user-images")
def post_user_image(pid: str, body: UserImageBody) -> dict[str, Any]:
    _project_or_404(pid)
    import base64
    import binascii
    try:
        return mg_design.save_user_image(pid, body.name, base64.b64decode(body.data, validate=True))
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/project/{pid}/user-images/{name}")
def delete_user_image(pid: str, name: str) -> dict[str, Any]:
    _project_or_404(pid)
    return {"ok": mg_design.delete_user_image(pid, name)}


@router.post("/project/{pid}/design/place-image")
def post_place_image(pid: str, body: PlaceImageBody) -> dict[str, Any]:
    _project_or_404(pid)
    try:
        mg_ai.require_connected(body.client)
        return mg_plan.start_place(pid, body.client, body.file, body.sub, body.sub_end, body.caption, body.model, body.effort)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class SegmentBody(BaseModel):
    segment: dict[str, Any]


@router.get("/project/{pid}/scene-guide")
def get_scene_guide(pid: str) -> dict[str, Any]:
    """장면 형식 설명과 쓸 수 있는 자료 (MCP 용)."""
    _project_or_404(pid)
    return mg_plan.scene_guide(pid)


@router.post("/project/{pid}/design/segment/{sid}")
def post_design_segment(pid: str, sid: str, body: SegmentBody) -> dict[str, Any]:
    """장면 하나를 그대로 저장 (MCP·외부 편집용). 형식·배치 검사는 서버가 다시 한다."""
    _project_or_404(pid)
    try:
        return {"design": mg_plan.save_scene(pid, sid, body.segment)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/project/{pid}/design/apply")
def post_design_apply(pid: str, value: bool = Query(True)) -> dict[str, Any]:
    _project_or_404(pid)
    try:
        return {"design": mg_design.apply(pid, value)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/project/{pid}/design/thumb/{sid}")
def get_design_thumb(pid: str, sid: str) -> FileResponse:
    _project_or_404(pid)
    path = mg_plan.thumb(pid, sid) or mg_design.thumb_path(pid, sid)
    if not path:
        raise HTTPException(status_code=404, detail="썸네일이 없습니다.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/design/{job_id}")
def get_design_job(job_id: str) -> dict[str, Any]:
    try:
        return mg_design.status(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="AI 작업을 찾을 수 없습니다.") from exc


@router.post("/design/{job_id}/cancel")
def post_design_cancel(job_id: str) -> dict[str, Any]:
    return {"cancelled": mg_design.cancel(job_id)}


_ASSET_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif",
                ".svg": "image/svg+xml", ".avif": "image/avif", ".mp4": "video/mp4"}


@router.get("/assets/{pid}/{name:path}")
def get_asset(pid: str, name: str) -> FileResponse:
    """프로젝트 assets 폴더의 이미지·짧은 MP4 소재를 제공한다."""
    _project_or_404(pid)
    root = (mg.project_dir(pid) / "assets").resolve()
    path = (root / name).resolve()
    if root not in path.parents or not path.is_file() or path.suffix.lower() not in _ASSET_TYPES:
        raise HTTPException(status_code=404, detail="에셋을 찾을 수 없습니다.")
    headers = {"Cache-Control": "max-age=3600", "X-Content-Type-Options": "nosniff"}
    if path.suffix.lower() == ".svg":
        headers["Content-Security-Policy"] = "sandbox"
    return FileResponse(path, media_type=_ASSET_TYPES[path.suffix.lower()], headers=headers)


@router.get("/media/{pid}")
def get_media(pid: str) -> FileResponse:
    """미리보기용 원본 영상 (Range 지원). 프로젝트에 등록된 파일만 내보낸다."""
    _project_or_404(pid)
    path = Path(mg.load_project(pid)["video_path"])
    if not path.is_file():
        raise HTTPException(status_code=404, detail="원본 영상이 이동되었거나 삭제되었습니다.")
    return FileResponse(path, media_type=_VIDEO_TYPES.get(path.suffix.lower(), "video/mp4"),
                        headers={"Cache-Control": "no-store"})


# ── 렌더 ───────────────────────────────────────────────────────────────

class RenderBody(BaseModel):
    project_id: str


@router.post("/render")
def post_render(body: RenderBody, request: Request) -> dict[str, Any]:
    _project_or_404(body.project_id)
    try:
        return mg.start_render(body.project_id, _media_url(request, body.project_id))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/render/{job_id}")
def get_render(job_id: str) -> dict[str, Any]:
    try:
        return mg.render_status(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc.args[0])) from exc


@router.post("/render/{job_id}/cancel")
def post_render_cancel(job_id: str) -> dict[str, Any]:
    return {"ok": mg.cancel_render(job_id)}


@router.get("/download")
def get_download(project_id: str = Query(...)) -> FileResponse:
    _project_or_404(project_id)
    path = mg.project_dir(project_id) / "output.mp4"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="내보낸 MP4 가 없습니다. 먼저 MP4 내보내기를 완료해 주세요.")
    meta = mg.load_project(project_id)
    stem = Path(meta.get("video_name") or "video").stem
    return FileResponse(path, media_type="video/mp4", filename=f"{stem}-motion.mp4")


@router.post("/project/{pid}/open-dir")
def post_open_project_dir(pid: str) -> dict[str, Any]:
    """프로젝트 폴더 열기 (탐색기)"""
    _project_or_404(pid)
    return {"ok": mg.open_project_folder(pid), "path": str(mg.project_dir(pid))}


@router.post("/open-folder")
def post_open_folder(body: RenderBody) -> dict[str, Any]:
    _project_or_404(body.project_id)
    return {"ok": mg.open_output_folder(body.project_id)}
