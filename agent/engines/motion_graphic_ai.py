"""모션그래픽도구 — 내 PC 의 AI CLI(Claude Code · Codex · Antigravity) 찾기·상태·실행 옵션.

설계 작업 자체는 engines/motion_graphic_design.py. CLI 찾기·실행 옵션은 AutoSubtitle(engines/mcp_chat.py)과
같은 방식이지만, AutoSubtitle 코드를 건드리지 않도록 이 파일에 따로 둔다.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from urllib.request import urlopen


CLIENTS = ("claude", "codex", "antigravity")
LABELS = {"claude": "Claude Code", "codex": "Codex", "antigravity": "Antigravity"}
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_EFFORT = "medium"

_lock = threading.Lock()

# ── 설치된 AI CLI ─────────────────────────────────────────────────────

_STATUS_FRESH_SEC = 120
_status_cache: tuple[float, list[dict[str, Any]] | None] = (0.0, None)
_status_refreshing = False
_status_checked = False              # 이번 실행에서 정확한 확인이 한 번이라도 끝났나
_SAVED_MAX_AGE_SEC = 24 * 3600       # 저장해 둔 지난 상태를 믿는 시간
_PROBE_OK_SEC = 24 * 3600            # 시험 질문이 통과한 결과를 믿는 시간
_PROBE_FAIL_SEC = 600
_PROBE_TIMEOUT_SEC = 90
_probes: dict[str, dict[str, Any]] = {}   # client -> {"at", "state", "message"}
_probing: set[str] = set()
SETTINGS_URL = "http://127.0.0.1:19876/settings/ai-mcp"   # 설치·로그인·MCP 설정을 하는 에이전트 화면


def _executable(client: str) -> str:
    name = "agy" if client == "antigravity" else client
    path = shutil.which(name)
    if path:
        return path
    # MSI 트레이 프로세스는 로그인 사용자의 PATH 를 못 받을 수 있다.
    profile = Path(os.environ.get("USERPROFILE", ""))
    appdata = Path(os.environ.get("APPDATA", ""))
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates = [profile / ".local" / "bin" / f"{name}.exe", appdata / "npm" / f"{name}.cmd",
                  local / "agy" / "bin" / f"{name}.exe"]
    if client == "codex":
        candidates.extend(sorted((local / "OpenAI" / "Codex" / "bin").glob("*/codex.exe"),
                                 key=lambda item: item.stat().st_mtime, reverse=True))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise ValueError(f"{LABELS.get(client, client)} CLI 를 찾지 못했습니다. 트레이의 AI MCP 설정에서 설치해 주세요.")


def _fetch_status() -> list[dict[str, Any]] | None:
    """Go 에이전트의 AI CLI 상태(설치·로그인). `claude mcp list` 를 돌려서 20초 넘게 걸릴 수 있다."""
    try:
        with urlopen("http://127.0.0.1:19876/api/agent/ai-mcp", timeout=90) as response:
            data = json.load(response)
        out = []
        for item in data.get("clients", []):
            if item.get("id") in CLIENTS:
                out.append({"id": item["id"], "installed": bool(item.get("installed")),
                            "configured": bool(item.get("configured")),
                            "logged_in": item.get("loggedIn") if item.get("loginKnown") else None})
        return out
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _local_status() -> list[dict[str, Any]]:
    out = []
    for client in CLIENTS:
        try:
            _executable(client)
            installed = True
        except ValueError:
            installed = False
        out.append({"id": client, "installed": installed, "configured": None, "logged_in": None})
    return out


def _saved_file() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "ItMatZip" / "motion-ai-status.json"


def _save_status() -> None:
    """정확한 확인은 20초 넘게 걸리므로, 에이전트를 다시 켠 직후에도 기다리지 않게 마지막 상태를 남긴다."""
    with _lock:
        data = {"at": time.time(), "clients": _status_cache[1], "probes": _probes}
        text = json.dumps(data, ensure_ascii=False)
    try:
        path = _saved_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError:
        pass


def _load_saved() -> list[dict[str, Any]] | None:
    try:
        data = json.loads(_saved_file().read_text(encoding="utf-8"))
        if time.time() - float(data["at"]) > _SAVED_MAX_AGE_SEC:
            return None
        rows = [c for c in data["clients"] if c.get("id") in CLIENTS and "installed" in c]
        probes = {k: v for k, v in (data.get("probes") or {}).items() if k in CLIENTS and "at" in v and "state" in v}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if len(rows) != len(CLIENTS):
        return None
    with _lock:
        for k, v in probes.items():
            _probes.setdefault(k, v)
    return rows


def _refresh_status() -> None:
    global _status_cache, _status_refreshing, _status_checked
    try:
        status = _fetch_status()
        with _lock:
            if status is None:   # 확인 실패로 멀쩡한 연결이 끊긴 것처럼 보이면 안 된다: 마지막 상태를 유지
                status = _status_cache[1]
            _status_cache = (time.monotonic(), status or _local_status())
            _status_checked = True
        if status:
            _save_status()
    finally:
        with _lock:
            _status_refreshing = False


def classify_failure(text: str) -> str:
    """CLI 가 남긴 오류 글에서 이유를 고른다: quota | login_required | error"""
    low = text.lower()
    if re.search(r"quota|rate.?limit|usage limit|limit reached|hit your limit|resource.?exhausted|\b429\b|사용 한도", low):
        return "quota"
    if re.search(r"not logged in|log ?in\b|sign ?in\b|unauthenticated|unauthori[sz]ed|authenticat|\b401\b|로그인", low):
        return "login_required"
    return "error"


def _probe(client: str) -> None:
    """짧은 질문을 실제로 보내 쓸 수 있는지 확인한다 (로그인 여부를 알려주지 않는 AI 용)."""
    state, message = "error", ""
    try:
        exe = _executable(client)
        cmd = ["low" if c == _EFFORT else c.replace(f'"{_EFFORT}"', '"low"') for c in _command(client, exe)]
        prompt = "OK 라고만 답하세요."
        if client == "antigravity":
            prompt = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
        work = _saved_file().parent
        work.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=_PROBE_TIMEOUT_SEC, creationflags=_FLAGS, cwd=str(work), env=_environment(client, exe))
        answered = r.returncode == 0 and bool((r.stdout or "").strip())
        if client == "antigravity":
            answered = answered and '"SUCCESS"' in r.stdout
        if answered:
            state = "ready"
        else:
            tail = ((r.stderr or "").strip() or (r.stdout or "").strip())[-600:]
            state, message = classify_failure(tail), tail[-200:]
    except subprocess.TimeoutExpired:
        message = f"{_PROBE_TIMEOUT_SEC}초 안에 답이 없습니다."
    except (OSError, ValueError) as exc:
        message = str(exc)[:200]
    finally:
        with _lock:
            _probes[client] = {"at": time.time(), "state": state, "message": message}
            _probing.discard(client)
        _save_status()


def check_client(client: str) -> None:
    if client not in CLIENTS:
        raise ValueError("Claude Code · Codex · Antigravity 중에서 고르세요.")
    with _lock:
        if client in _probing:
            return
        _probing.add(client)
    threading.Thread(target=_probe, args=(client,), daemon=True).start()


def _connection_state(row: dict[str, Any], checked: bool) -> tuple[str, str]:
    """화면에 보여 줄 연결 상태 하나로 정리. ready 일 때만 다음 단계로 갈 수 있다."""
    if not row["installed"]:
        return "not_installed", ""
    if row.get("configured") is None:
        return ("unknown" if checked else "checking"), ""
    if not row["configured"]:
        return "not_configured", ""
    if row.get("logged_in") is False:
        return "login_required", ""
    if row["id"] in _probing:
        return "checking", ""
    probe = _probes.get(row["id"])
    if probe:
        age = time.time() - float(probe["at"])
        if age < (_PROBE_OK_SEC if probe["state"] == "ready" else _PROBE_FAIL_SEC):
            return probe["state"], str(probe.get("message") or "")
    return ("ready", "") if row.get("logged_in") else ("unverified", "")


def clients_status(refresh: bool = False) -> list[dict[str, Any]]:
    """AI CLI 목록과 연결 상태. 지난 상태로 바로 답하고, 정확한 상태는 뒤에서 갱신한다."""
    global _status_refreshing, _status_cache
    with _lock:
        never = _status_cache[1] is None
    if never:
        saved = _load_saved()
        if saved:
            with _lock:
                if _status_cache[1] is None:
                    _status_cache = (time.monotonic() - _STATUS_FRESH_SEC, saved)
    with _lock:
        stamp, cached = _status_cache
        age = time.monotonic() - stamp
        start = (not _status_checked or age >= (3 if refresh else _STATUS_FRESH_SEC)) and not _status_refreshing
        if start:
            _status_refreshing = True
        checked = _status_checked
    if start:
        threading.Thread(target=_refresh_status, daemon=True).start()
    status = sorted(cached if cached is not None else _local_status(), key=lambda s: CLIENTS.index(s["id"]))
    out = []
    with _lock:
        for s in status:
            state, message = _connection_state(s, checked)
            out.append({**s, "name": LABELS[s["id"]], "state": state, "message": message})
    return out


def status_refreshing() -> bool:
    with _lock:
        return _status_refreshing or bool(_probing)


_BLOCKED = {
    "not_installed": "설치되지 않았습니다", "not_configured": "MCP 연결이 설정되지 않았습니다",
    "login_required": "로그인이 필요합니다", "quota": "사용 한도를 넘었습니다",
}


def require_connected(client: str) -> None:
    """설계·수정 시작 전 확인. 확실히 안 되는 상태만 막고, 아직 확인 중이면 통과시킨다."""
    row = next((c for c in clients_status() if c["id"] == client), None)
    if row and row["state"] in _BLOCKED:
        raise RuntimeError(f"{row['name']}: {_BLOCKED[row['state']]}. AI 연결을 먼저 확인해 주세요.")


def _command(client: str, executable: str) -> list[str]:
    if client == "codex":
        return [executable, "exec", "--skip-git-repo-check", "--ephemeral",
                "-c", f'model_reasoning_effort="{_EFFORT}"', "-c", "mcp_servers={}",
                *(x for name in ("shell_tool", "unified_exec", "apps", "plugins") for x in ("-c", f"features.{name}=false")),  # 명령 실행·외부 앱 없이 답만
                "--sandbox", "read-only", "-"]
    if client == "claude":
        return [executable, "-p", "--effort", _EFFORT, "--no-session-persistence", "--disable-slash-commands",
                "--tools", "", "--strict-mcp-config", "--output-format", "text"]
    return [executable, "--mode", "plan", "--effort", _EFFORT, "--disable-slash-commands", "--sandbox",
            "--input-format", "stream-json", "--output-format", "stream-json"]


WEB_SITES = ("commons.wikimedia.org", "images.nasa.gov", "openverse.org", "www.flickr.com")


def web_command(client: str, cmd: list[str]) -> list[str]:
    """웹 검색만 더 열어 준다. 페이지 읽기는 자료 사이트로 한정한다 (Antigravity 는 원래 검색을 한다)."""
    if client == "claude":
        i = cmd.index("--tools")
        return [*cmd[:i], "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch," + ",".join(f"WebFetch(domain:{d})" for d in WEB_SITES), *cmd[i + 2:]]
    if client == "codex":
        i = cmd.index("exec")
        return [*cmd[:i], "--search", *cmd[i:]]
    return cmd


def _environment(client: str, executable: str) -> dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = str(Path(executable).parent) + os.pathsep + env.get("PATH", "")
    if client == "codex" and env.get("USERPROFILE"):
        env["HOME"] = env["USERPROFILE"]
        env["CODEX_HOME"] = str(Path(env["USERPROFILE"]) / ".codex")
    return env


# ── 모델 선택 ─────────────────────────────────────────────────────────
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-\[\]]{0,63}$")
_MODEL_TTL_SEC = 600
_models_cache: dict[str, tuple[float, list[dict[str, str]]]] = {}
_CLAUDE_MODELS = [
    {"id": "opus", "name": "Opus (최고 성능)"},
    {"id": "sonnet", "name": "Sonnet (균형)"},
    {"id": "haiku", "name": "Haiku (빠름)"},
]


def valid_model(model: str | None) -> str:
    """CLI 에 넘겨도 안전한 모델 id 만 통과. 빈 값 = 각 AI 의 기본 모델."""
    m = (model or "").strip()
    if not m:
        return ""
    if not _MODEL_RE.match(m):
        raise ValueError("모델 이름이 올바르지 않습니다.")
    return m


def _codex_models() -> list[dict[str, str]]:
    home = Path(os.environ.get("USERPROFILE") or Path.home()) / ".codex" / "models_cache.json"
    try:
        data = json.loads(home.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [{"id": m["slug"], "name": m.get("display_name") or m["slug"]}
            for m in data.get("models", []) if m.get("slug") and m.get("visibility") == "list"]


def _antigravity_models() -> list[dict[str, str]]:
    try:
        exe = _executable("antigravity")
        out = subprocess.run([exe, "models"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=20, creationflags=_FLAGS, env=_environment("antigravity", exe)).stdout
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError):
        return []
    rows = []
    for line in out.splitlines():
        parts = line.split("\t", 1)
        if len(parts) == 2 and _MODEL_RE.match(parts[0].strip()):
            rows.append({"id": parts[0].strip(), "name": parts[1].strip()})
    return rows


def models_for(client: str) -> list[dict[str, str]]:
    if client not in CLIENTS:
        return []
    if client == "claude":
        return list(_CLAUDE_MODELS)
    hit = _models_cache.get(client)
    if hit and time.time() - hit[0] < _MODEL_TTL_SEC:
        return hit[1]
    rows = _codex_models() if client == "codex" else _antigravity_models()
    if rows:
        _models_cache[client] = (time.time(), rows)
    return rows


def model_args(client: str, model: str) -> list[str]:
    if not model:
        return []
    return ["-m", model] if client == "codex" else ["--model", model]


EFFORTS = ("low", "medium", "high", "xhigh")


def valid_effort(effort: str | None) -> str:
    """빈 값 = 자동(작업마다 정한 기본 수준)."""
    e = (effort or "").strip().lower()
    if e and e not in EFFORTS:
        raise ValueError("노력 수준이 올바르지 않습니다.")
    return e
