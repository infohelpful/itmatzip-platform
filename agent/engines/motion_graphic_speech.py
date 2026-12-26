"""음성 인식: 자막이 없는 영상·음원에서 자막과 단어 시점을 만든다.

AutoSubtitle 과 같은 모델과 패키지를 쓰지만 코드는 따로다 (AutoSubtitle 코드를 고치거나 부르지 않는다).
이 PC 에 AutoSubtitle 이 받아 둔 모델·패키지가 있으면 읽기만 해서 쓰고, 없으면 이 도구 폴더에 한 번 받는다 (약 1.7GB).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable

from common.bin_manager import get_ffmpeg_exe
from common.subprocess_util import no_window_creationflags
from engines import motion_graphic_ctx as mgx

HUB = "https://github.com/infohelpful/library-hub/releases/download/auto-subtitle-web-lib/"
# 이름, 크기, SHA-256 — 하나라도 다르면 쓰지 않는다
PACKAGES = ("autosub-base-wheels-cp312-win64.zip", 86025702, "2d2332ab4cefbcfe5de52323b1db2e7a5d82d6efe26bf4d8d5cf86946266ddcc")
MODEL = ("autosub-whisper-large-v3-turbo-ct2.zip", 1621670702, "71385ca6d79bf7c94117559a0f73a56c4b9f52002a6141bc734e403d4af11a20")
MODEL_NAME = "deepdml-faster-whisper-large-v3-turbo-ct2"
TOOL_ID = "motion-graphic"
LINE_CHARS, LINE_SEC, GAP_SEC = 30, 4.2, 0.5
_ENDS = re.compile(r"(니다|지만|는데|은데|인데|면서|으며|아서|어서|려고|거나|[요죠고며면서]),?$")  # 이 말 뒤에서 나누면 읽기 좋다

_install_lock = threading.Lock()


def _base() -> Path:
    return Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")) / "ItMatZip"


def _own_site() -> Path:
    return _base() / "engine-runtime" / TOOL_ID / "Lib" / "site-packages"


def _own_model() -> Path:
    return _base() / TOOL_ID / "speech-model"


def _autosub_roots() -> list[Path]:
    data = os.environ.get("ITMATZIP_AGENT_DATA", "").strip()
    return [*([Path(data)] if data else []), _base(), Path(os.environ.get("ProgramData") or r"C:\ProgramData") / "itmatzip-agent"]


def find_model() -> Path | None:
    dirs = [_own_model(), *(r / "auto-subtitle" / "models" / MODEL_NAME for r in _autosub_roots())]
    return next((d for d in dirs if (d / "model.bin").is_file()), None)


def find_packages() -> Path | None:
    dirs = [_own_site(), _base() / "engine-runtime" / "auto-subtitle" / "Lib" / "site-packages"]
    return next((d for d in dirs if (d / "faster_whisper").is_dir() and (d / "ctranslate2").is_dir()), None)


def is_ready() -> bool:
    return bool(find_model() and find_packages())


def is_fast() -> bool:
    """GPU 로 돌려 금방 끝나는 PC 인가 (10분 음성에 1분 안팎). SRT 가 있을 때 단어 시점만 얻으려고 오래 기다리게 하지 않는다."""
    if not (is_ready() and _gpu_dir()):
        return False
    try:
        return subprocess.run(["nvidia-smi", "-L"], capture_output=True, timeout=5, creationflags=no_window_creationflags()).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _gpu_dir() -> Path | None:
    return next((d for d in (r / "auto-subtitle" / "dll" for r in _autosub_roots()) if (d / "cublas64_12.dll").is_file()), None)


# ── 설치 ───────────────────────────────────────────────────────────────

def _fetch(asset: tuple[str, int, str], folder: Path, tell: Callable[[float], None]) -> Path:
    """끊기면 이어 받고, 다 받으면 크기와 SHA-256 을 확인한다."""
    name, size, sha = asset
    folder.mkdir(parents=True, exist_ok=True)
    part, error = folder / f"{name}.part", None
    for attempt in range(4):
        try:
            have = part.stat().st_size if part.exists() else 0
            if have > size:
                part.unlink()
                have = 0
            if have < size:
                req = urllib.request.Request(HUB + name, headers={"User-Agent": "ItMatZip-Agent", **({"Range": f"bytes={have}-"} if have else {})})
                with urllib.request.urlopen(req, timeout=60) as resp, part.open("ab" if have and resp.status == 206 else "wb") as out:  # noqa: S310 — 고정된 https 주소
                    have = have if resp.status == 206 else 0
                    while block := resp.read(1 << 20):
                        out.write(block)
                        have += len(block)
                        tell(have / size)
            h = hashlib.sha256()
            with part.open("rb") as fh:
                for block in iter(lambda: fh.read(8 << 20), b""):
                    h.update(block)
            if part.stat().st_size == size and h.hexdigest() == sha:
                return part
            if part.stat().st_size >= size:
                part.unlink()
            raise RuntimeError("받은 파일이 원본과 다릅니다")
        except Exception as exc:  # noqa: BLE001 — 다시 시도한 뒤 알린다
            error = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"음성 인식 파일을 받지 못했습니다. 인터넷 연결을 확인해 주세요. ({error})")


def _extract(archive: Path, dest: Path) -> None:
    tmp = dest.with_name(dest.name + ".new")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    with zipfile.ZipFile(archive) as zf:
        for m in zf.infolist():
            if tmp.resolve() not in (tmp / m.filename).resolve().parents and (tmp / m.filename).resolve() != tmp.resolve():
                raise RuntimeError(f"잘못된 압축 경로입니다: {m.filename}")
        zf.extractall(tmp)
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(tmp, dest)


def ensure(tell: Callable[[float, str], None]) -> None:
    """모델과 패키지를 갖춘다. tell(0~1, 설명)"""
    if is_ready():
        return
    with _install_lock:
        need = ([PACKAGES] if not find_packages() else []) + ([MODEL] if not find_model() else [])
        if not need:
            return
        temp = _base() / TOOL_ID / "speech-download"
        temp.mkdir(parents=True, exist_ok=True)
        want = sum(a[1] for a in need) * 2.2
        if shutil.disk_usage(temp).free < want:
            raise RuntimeError(f"음성 인식을 준비하려면 디스크에 빈 공간이 {want / 1e9:.1f}GB 필요합니다.")
        total, done = sum(a[1] for a in need), 0
        for asset in need:
            archive = _fetch(asset, temp, lambda f, d=done, a=asset: tell((d + f * a[1]) / total * 0.94, f"음성 인식 준비 (처음 한 번만) {(d + f * a[1]) / 1e6:,.0f} / {total / 1e6:,.0f}MB"))
            done += asset[1]
            tell(done / total * 0.95, "음성 인식 파일을 푸는 중")
            if asset is MODEL:
                _extract(archive, _own_model())
            else:
                _install_packages(archive, temp / "wheels")
            archive.unlink(missing_ok=True)
        shutil.rmtree(temp, ignore_errors=True)
        if not is_ready():
            raise RuntimeError("음성 인식을 준비하지 못했습니다. 다시 시도해 주세요.")


def _install_packages(archive: Path, wheels: Path) -> None:
    from common.runtime_site_packages import finalize_runtime_pip, pip_install_cmd, pip_subprocess_env

    _extract(archive, wheels)
    cmd = [*pip_install_cmd(TOOL_ID, upgrade=True), "--no-index", "--find-links", str(wheels), "-r", str(wheels / "requirements.lock.txt")]
    proc = subprocess.run(cmd, capture_output=True, timeout=1800, env=pip_subprocess_env({"ITMATZIP_RUNTIME_TOOL": TOOL_ID}), creationflags=no_window_creationflags())
    finalize_runtime_pip(TOOL_ID)
    if proc.returncode:
        raise RuntimeError("음성 인식 패키지를 설치하지 못했습니다: " + proc.stderr.decode("utf-8", "replace").strip()[-300:])


# ── 인식 ───────────────────────────────────────────────────────────────

def transcribe(media: Path, work: Path, tell: Callable[[float], None]) -> dict[str, Any]:
    """{"language", "device", "words": [[시작, 끝, 단어], …]}"""
    model, site = find_model(), find_packages()
    if not (model and site):
        raise RuntimeError("음성 인식이 준비되지 않았습니다.")
    work.mkdir(parents=True, exist_ok=True)
    wav, out = work / "speech.wav", work / "speech.json"
    out.unlink(missing_ok=True)
    try:
        proc = subprocess.run([str(get_ffmpeg_exe()), "-hide_banner", "-loglevel", "error", "-y", "-i", str(media), "-vn", "-ac", "1", "-ar", "16000", str(wav)],
                              capture_output=True, timeout=1800, creationflags=no_window_creationflags())
        if proc.returncode or not wav.is_file():
            raise RuntimeError("소리를 꺼내지 못했습니다: " + proc.stderr.decode("utf-8", "replace")[-200:])
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1"}
        if gpu := _gpu_dir():
            env["PATH"] = f"{gpu}{os.pathsep}{env.get('PATH', '')}"
        run = subprocess.Popen([sys.executable, "-u", str(Path(__file__).with_name("motion_graphic_whisper.py")), str(wav), str(model), str(out), str(site)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=env, cwd=str(work), creationflags=no_window_creationflags())
        errors: list[str] = []
        reader = threading.Thread(target=lambda: errors.extend(x.strip() for x in run.stderr if x.strip()), daemon=True)
        reader.start()
        for line in run.stdout:
            try:
                row = json.loads(line)
                if "progress" in row:
                    tell(float(row["progress"]))
            except (ValueError, AttributeError):
                continue
        run.wait(timeout=60)
        reader.join(5)
        if run.returncode or not out.is_file():
            raise RuntimeError("음성을 인식하지 못했습니다: " + (errors[-1][:200] if errors else f"exit {run.returncode}"))
        return json.loads(out.read_text(encoding="utf-8"))
    finally:
        wav.unlink(missing_ok=True)


def to_cues(words: list[list[Any]]) -> list[mgx.Cue]:
    """단어들을 자막 줄로 묶는다. 문장이 끝나거나 숨을 쉬면 나누고, 길면 쉼표나 가장 긴 틈에서 나눈다."""
    lines: list[list[list[Any]]] = []
    now: list[list[Any]] = []

    def close() -> None:
        nonlocal now
        if now:
            lines.append(now)
        now = []
    for w in words:
        if now and w[0] - now[-1][1] >= GAP_SEC:
            close()
        now.append(w)
        size, sec = len(" ".join(x[2] for x in now)), w[1] - now[0][0]
        if re.search(r"[.?!。…]$", w[2]) or (w[2].endswith(",") and size >= LINE_CHARS * 0.6):
            close()
        elif size > LINE_CHARS or sec > LINE_SEC:
            cut = max(range(1, len(now)), key=lambda i: (now[i][0] - now[i - 1][1]) + (0.12 if _ENDS.search(now[i - 1][2]) else 0) - 0.02 * abs(i - len(now) * 0.6), default=0) if len(now) > 2 else 0
            if cut:
                lines.append(now[:cut])
                now = now[cut:]
    close()
    return [mgx.Cue(x[0][0], max(x[-1][1], x[0][0] + 0.1), " ".join(w[2] for w in x)) for x in lines]


def to_srt(cues: list[mgx.Cue]) -> str:
    def stamp(sec: float) -> str:
        ms = round(sec * 1000)
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    return "\n".join(f"{i}\n{stamp(c.start)} --> {stamp(c.end)}\n{c.text}\n" for i, c in enumerate(cues, start=1))


def _plain(text: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", text.lower())


def attach_words(subs: dict[int, dict[str, Any]], words: list[list[Any]]) -> int:
    """자막마다 단어가 실제로 들리는 때(w)를 적는다. 글자가 맞는 단어만 쓰고 나머지는 앞뒤 사이를 글자 수로 나눈다.
    자막 글이 음성과 많이 다르면 적지 않는다(추정 시점을 그대로 쓴다). 적은 자막 수를 돌려준다."""
    count = 0
    for s in subs.values():
        near = [w for w in words if w[1] > s["a"] - 1.0 and w[0] < s["b"] + 1.0]
        heard, times = "", []
        for a, b, text in near:
            p = _plain(text)
            times += [a + (b - a) * i / len(p) for i in range(len(p))]
            heard += p
        parts = [_plain(w) for w in str(s["t"]).split()]
        said = "".join(parts)
        if not said or not heard:
            continue
        blocks = SequenceMatcher(None, said, heard, autojunk=False).get_matching_blocks()
        if sum(b.size for b in blocks) < len(said) * 0.6:
            continue
        at = {b.a + i: times[b.b + i] for b in blocks for i in range(b.size)}
        marks, pos = [], 0  # (글자 자리, 초): 첫 글자나 둘째 글자가 맞은 단어
        starts = []
        for p in parts:
            starts.append(pos)
            hit = next((i for i in (pos, pos + 1) if i in at and i < pos + max(1, len(p))), None)
            if hit is not None:
                marks.append((pos, at[hit]))
            pos += len(p)
        known = [(0, s["a"])] if not marks or marks[0][0] > 0 else []
        for m in marks:
            sec = min(max(m[1], s["a"]), s["b"])
            if not known or sec >= known[-1][1]:
                known.append((m[0], sec))
        known.append((max(pos, known[-1][0] + 1), max(s["b"], known[-1][1])))
        out = []
        for c in starts:
            (c0, t0), (c1, t1) = next(((x, y) for x, y in zip(known, known[1:]) if x[0] <= c < y[0]), (known[-2], known[-1]))
            out.append(round(t0 + (t1 - t0) * (c - c0) / max(1, c1 - c0), 3))
        s["w"] = out
        count += 1
    return count
