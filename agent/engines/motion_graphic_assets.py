"""모션그래픽 외부 자료 — 후보 주소의 이용 조건을 자료 사이트에서 직접 확인하고 내려받는다.

- AI 는 페이지 주소만 낸다. 작성자·이용 조건·원본 파일 주소는 AI 의 말을 믿지 않고 그 사이트의 공개 API 로 다시 읽는다.
- 받는 곳: Wikimedia Commons, NASA, Openverse, Flickr. 상업적 이용과 편집이 허용된 것만.
- 어느 후보가 맞는지는 제목으로 고르지 않는다. 받은 그림을 AI 가 보고 정한다 (motion_graphic_search.py).
- 밖으로 나가는 것은 검색어와 페이지 주소뿐이다. 영상·자막·사용자 정보는 보내지 않는다.
- 내려받기: https 만, 정해진 사이트만. 다른 주소로 넘어갈 때마다 다시 검사하고 내부망 주소는 막는다. 사진 15MB, 영상 80MB 까지.
"""
from __future__ import annotations

import io
import ipaddress
import json
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageOps

from common.bin_manager import get_ffmpeg_exe, get_ffprobe_exe
from common.subprocess_util import no_window_creationflags

_UA = "ItMatZipTools-MotionGraphic/1.0 (asset search; https://tools.itmatzip.com)"
_ALLOWED = ("wikimedia.org", "nasa.gov", "openverse.org", "staticflickr.com", "flickr.com", "rawpixel.com", "stocksnap.io")
MAX_IMAGE = 15 * 1024 * 1024
MAX_VIDEO = 80 * 1024 * 1024
MIN_IMAGE = (640, 400)     # 긴 변, 짧은 변
MIN_VIDEO_H = 340
MAX_SIDE = 3000
_COMMONS = "https://commons.wikimedia.org/w/api.php?"
_WAIT_MAX = 20.0           # 막혔을 때 그 자리에서 기다려 주는 가장 긴 시간
_WAITS = (5.0, 15.0)       # 다시 물을 때마다 더 오래 쉰다 (사이트가 더 길게 요구하면 그보다 넉넉히)
_BLOCK_SEC = 180.0         # 그래도 막히면 이 사이트를 쉬는 시간 (사이트가 더 길게 요구하면 그만큼)
_FILE_GAP = 5.0            # 파일을 받는 요청 사이 간격 (조회는 0.4초). 원본 파일을 몰아 받으면 사이트가 10분씩 막는다


class Blocked(OSError):
    """자료 사이트가 요청을 잠시 막았다. 다른 사이트로 넘어간다."""


# ── 요청 ───────────────────────────────────────────────────────────────

def check_url(url: str) -> str:
    """https, 허용한 사이트, 바깥 주소인지 확인하고 사이트 이름을 돌려준다."""
    parts = urllib.parse.urlparse(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.port not in (None, 443) or parts.username:
        raise ValueError(f"https 주소만 받을 수 있습니다: {host}")
    if not any(host == d or host.endswith("." + d) for d in _ALLOWED):
        raise ValueError(f"허용되지 않은 사이트입니다: {host}")
    try:
        found = {x[4][0] for x in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)}
    except OSError as exc:
        raise OSError(f"사이트를 찾을 수 없습니다: {host}") from exc
    if not found or not all(ipaddress.ip_address(ip.split("%")[0]).is_global for ip in found):
        raise ValueError(f"내부망 주소는 받을 수 없습니다: {host}")
    return host


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_Redirects)
_site_locks: dict[str, threading.Lock] = {}
_site_last: dict[str, float] = {}
_site_blocked: dict[str, float] = {}
_guard = threading.Lock()


def _site(host: str) -> str:
    return host if host.startswith(("images-", "api.", "upload.")) else ".".join(host.split(".")[-2:])


def _open(url: str, timeout: float, accept: str) -> Any:
    """한 사이트에는 한 번에 하나씩, 조금씩 띄워서 요청한다. 막히면 점점 오래 기다리며 다시 하고, 그래도 막히면 그 사이트를 쉰다."""
    host = check_url(url)
    site = _site(host)
    with _guard:
        lock = _site_locks.setdefault(site, threading.Lock())
    for attempt in range(len(_WAITS) + 1):
        with lock:
            if _site_blocked.get(site, 0) > time.time():
                raise Blocked(f"{host} 이(가) 요청을 잠시 막았습니다.")
            time.sleep(max(0.0, _site_last.get(site, 0) + (_FILE_GAP if accept == "*/*" else 0.4) - time.time()))
            _site_last[site] = time.time()
        try:
            return _opener.open(urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": accept}), timeout=timeout)
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 503):
                raise
            after = str(exc.headers.get("Retry-After") or "")
            asked = float(after) if after.isdigit() else 0.0
            wait = max(asked * 1.3, _WAITS[min(attempt, len(_WAITS) - 1)])
            if attempt >= len(_WAITS) or wait > _WAIT_MAX:
                _site_blocked[site] = time.time() + max(_BLOCK_SEC, asked)
                raise Blocked(f"{host} 이(가) 요청을 잠시 막았습니다.") from exc
            time.sleep(wait)
    raise Blocked(host)


def _get_json(url: str, timeout: float = 15) -> Any:
    with _open(url, timeout, "application/json") as r:
        return json.loads(r.read(8 * 1024 * 1024).decode("utf-8"))


def _read(url: str, limit: int, timeout: float) -> bytes:
    with _open(url, timeout, "*/*") as r:
        if int(r.headers.get("Content-Length") or 0) > limit:
            raise ValueError(f"파일이 {limit // 1024 // 1024}MB 를 넘습니다.")
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"파일이 {limit // 1024 // 1024}MB 를 넘습니다.")
    return data


# ── 이용 조건 ──────────────────────────────────────────────────────────

def license_ok(name: str) -> bool:
    """상업적 이용과 편집이 모두 되는 조건만. 이름을 모르면 쓰지 않는다."""
    up = re.sub(r"[\s_]+", "-", (name or "").upper())
    if re.search(r"(^|-)(NC|ND)(-|$)|NONCOMMERCIAL|NO-?DERIV|FAIR-USE", up):
        return False
    return bool(re.match(r"(CC-?0|PDM?(-|$)|PUBLIC-DOMAIN|NASA|CC-BY|BY(-SA)?(-|$)|NO-RESTRICTIONS|ATTRIBUTION$)", up))


def needs_credit(name: str) -> bool:
    return bool(re.search(r"\bBY\b|ATTRIBUTION", (name or "").upper().replace("-", " ")))


def _plain(s: Any, n: int = 160) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(s or ""))).strip()[:n]


# ── 페이지 주소 → 후보 ─────────────────────────────────────────────────

def parse_page(url: str) -> tuple[str, str] | None:
    """페이지 주소에서 (사이트, 자료 이름) 을 뽑는다. 모르는 사이트면 None."""
    parts = urllib.parse.urlparse(str(url or "").strip())
    host, path = (parts.hostname or "").lower(), urllib.parse.unquote(parts.path)
    if host.endswith("wikimedia.org") or host.endswith("wikipedia.org"):
        m = re.search(r"/(?:File|파일):([^/?#]+)$", path) or re.search(r"/wikipedia/commons/(?:thumb/|transcoded/)?[0-9a-f]/[0-9a-f]{2}/([^/]+)", path)
        title = m.group(1) if m else (urllib.parse.parse_qs(parts.query).get("title") or [""])[0].removeprefix("File:")
        return ("commons", title.replace("_", " ").strip()) if "." in title else None
    if host == "images.nasa.gov":
        m = re.search(r"/details[-/]([^/?#]+?)(?:\.html)?$", path)
        return ("nasa", m.group(1)) if m else None
    if host == "images-assets.nasa.gov":
        m = re.match(r"/(?:image|video)/([^/]+)/", path)
        return ("nasa", m.group(1)) if m else None
    if host.endswith("openverse.org"):
        m = re.search(r"/images?/([0-9a-f-]{36})", path)
        return ("openverse", m.group(1)) if m else None
    if host in ("www.flickr.com", "flickr.com"):
        m = re.match(r"/photos/([^/]+)/(\d+)", path)
        return ("flickr", f"{m.group(1)}/{m.group(2)}") if m else None
    return None


def _from_commons(page: dict[str, Any]) -> dict[str, Any] | None:
    info = (page.get("videoinfo") or page.get("imageinfo") or [None])[0]
    if not info or not info.get("url"):
        return None
    meta = info.get("extmetadata") or {}
    get = lambda k: _plain((meta.get(k) or {}).get("value"))  # noqa: E731
    mime = str(info.get("mime") or "")
    title = re.sub(r"^File:", "", str(page.get("title") or ""))
    out = {"site": "Wikimedia Commons", "title": title, "about": get("ImageDescription"), "date": get("DateTimeOriginal")[:40], "page": info.get("descriptionurl"),
           "author": get("Artist") or "Wikimedia Commons", "license": get("LicenseShortName"), "license_url": _plain((meta.get("LicenseUrl") or {}).get("value")),
           "w": info.get("width"), "h": info.get("height")}
    if mime.startswith("video/") or mime == "application/ogg":
        files = [{"url": info["url"], "h": info.get("height") or 0, "size": info.get("size") or 0}]
        for d in info.get("derivatives") or []:
            files.append({"url": d.get("src"), "h": d.get("height") or 0, "size": round((d.get("bandwidth") or 0) / 8 * (info.get("duration") or 0))})
        files = [f for f in files if f["url"] and f["size"] <= MAX_VIDEO and f["h"] >= MIN_VIDEO_H]
        files.sort(key=lambda f: (abs(min(f["h"], 1080) - 1080), f["size"]))
        return {**out, "kind": "video", "urls": [_https(f["url"]) for f in files]} if files else None
    if mime in ("image/jpeg", "image/png", "image/webp", "image/tiff", "image/gif"):
        # 미리 만든 1920 폭 그림이 있으면 그것을, 없으면 원본을 받는다
        small = info.get("thumburl") if (info.get("width") or 0) > 1920 else None
        return {**out, "kind": "photo", "urls": [_https(u) for u in (small, info["url"]) if u and not (u == info["url"] and (info.get("size") or 0) > MAX_IMAGE)]}
    return None


def _https(url: str) -> str:
    url = "https://" + url.split("://", 1)[1] if url.startswith("http://") else url
    url = url.split("?utm_", 1)[0]
    return urllib.parse.quote(url, safe=":/?&=%~+,;@#!$'()*")


_COMMONS_PROPS = {"action": "query", "format": "json", "prop": "videoinfo", "viprop": "url|extmetadata|mime|size|derivatives", "viurlwidth": "1920"}


def _commons_api(params: dict[str, str]) -> list[dict[str, Any]]:
    data = _get_json(_COMMONS + urllib.parse.urlencode({**_COMMONS_PROPS, **params}))
    if "error" in data:  # 200 으로 와도 「지금은 바쁘다」일 수 있다
        raise Blocked(f"Wikimedia Commons: {data['error'].get('code')}")
    pages = list((data.get("query") or {}).get("pages", {}).values())
    return sorted(pages, key=lambda p: p.get("index", 99))


def _nasa_item(item: dict[str, Any]) -> dict[str, Any] | None:
    meta = (item.get("data") or [{}])[0]
    nid, kind = str(meta.get("nasa_id") or ""), {"image": "photo", "video": "video"}.get(str(meta.get("media_type")))
    if not nid or not kind or meta.get("copyright") or meta.get("secondary_creator") == "Getty Images":
        return None
    return {"site": "NASA", "kind": kind, "title": _plain(meta.get("title")), "about": _plain(meta.get("description")), "date": str(meta.get("date_created") or "")[:10],
            "page": f"https://images.nasa.gov/details/{urllib.parse.quote(nid)}", "author": _plain(meta.get("photographer") or meta.get("center") or "NASA"),
            "license": "NASA (public domain)", "license_url": "https://www.nasa.gov/nasa-brand-center/images-and-media/", "w": None, "h": None, "nasa_id": nid}


def _nasa_files(c: dict[str, Any]) -> list[str]:
    """사진·영상 파일 주소는 필요할 때 읽는다 (큰 것부터)."""
    data = _get_json("https://images-api.nasa.gov/asset/" + urllib.parse.quote(c["nasa_id"]))
    links = [str(x.get("href") or "") for x in (data.get("collection") or {}).get("items", [])]
    ends = ("~large.mp4", "~medium.mp4", "~orig.mp4", "~small.mp4") if c["kind"] == "video" else ("~large.jpg", "~orig.jpg", "~orig.png", "~medium.jpg")
    return [_https(link) for end in ends for link in links if link.endswith(end)]


def _from_openverse(r: dict[str, Any]) -> dict[str, Any] | None:
    if not r.get("url"):
        return None
    return {"site": f"Openverse ({r.get('source') or ''})", "kind": "photo", "title": _plain(r.get("title")), "about": _plain(", ".join(str(t.get("name")) for t in (r.get("tags") or [])[:12] if isinstance(t, dict))),
            "date": "", "page": r.get("foreign_landing_url"), "author": _plain(r.get("creator")), "license": f"CC {str(r.get('license') or '').upper()} {r.get('license_version') or ''}".strip().replace("CC CC0", "CC0").replace("CC PDM", "PDM"),
            "license_url": r.get("license_url") or "", "w": r.get("width"), "h": r.get("height"), "urls": [_https(r["url"])]}


def resolve(pages: list[str]) -> list[tuple[dict[str, Any] | None, str]]:
    """페이지 주소들 → [(후보 또는 None, 못 쓰는 까닭)]. 이용 조건은 자료 사이트에서 직접 읽는다."""
    parsed = [parse_page(p) for p in pages]
    commons: dict[str, dict[str, Any] | None] = {}
    trouble = ""
    names = sorted({name for x in parsed if x and x[0] == "commons" for name in [x[1]]})
    for k in range(0, len(names), 25):
        try:
            for page in _commons_api({"titles": "|".join("File:" + n for n in names[k:k + 25])}):
                title = re.sub(r"^File:", "", str(page.get("title") or ""))
                commons[title.lower()] = _from_commons(page)
        except (OSError, ValueError, KeyError) as exc:
            trouble = str(exc)[:80]
    out: list[tuple[dict[str, Any] | None, str]] = []
    for x in parsed:
        if not x:
            out.append((None, "받을 수 없는 사이트"))
            continue
        site, name = x
        try:
            if site == "commons":
                c = commons.get(name.lower())
                if c is None and trouble:
                    out.append((None, trouble))
                    continue
            elif site == "nasa":
                items = (_get_json("https://images-api.nasa.gov/search?" + urllib.parse.urlencode({"nasa_id": name})).get("collection") or {}).get("items", [])
                c = _nasa_item(items[0]) if items else None
            elif site == "openverse":
                c = _from_openverse(_get_json(f"https://api.openverse.org/v1/images/{name}/"))
            else:
                r = _get_json("https://www.flickr.com/services/oembed/?" + urllib.parse.urlencode({"url": f"https://www.flickr.com/photos/{name}/", "format": "json", "maxwidth": 2048}))
                c = {"site": "Flickr", "kind": "photo", "title": _plain(r.get("title")), "about": "", "date": "", "page": f"https://www.flickr.com/photos/{name}/", "author": _plain(r.get("author_name")),
                     "license": _plain(r.get("license")).replace("Attribution-ShareAlike License", "CC BY-SA").replace("Attribution License", "CC BY").replace("Public Domain Dedication (CC0)", "CC0"),
                     "license_url": r.get("license_url") or "", "w": r.get("width"), "h": r.get("height"), "urls": [_https(r["url"])]} if r.get("type") == "photo" and r.get("url") else None
        except (OSError, ValueError, KeyError) as exc:
            out.append((None, str(exc)[:80]))
            continue
        out.append(screen(c))
    return out


def screen(c: dict[str, Any] | None) -> tuple[dict[str, Any] | None, str]:
    """이용 조건과 크기로 거른다."""
    if not c:
        return None, "없는 파일이거나 쓸 수 없는 형식"
    if not license_ok(c["license"]):
        return None, f"이용 조건: {c['license'] or '알 수 없음'}"
    if c["kind"] == "photo" and c.get("w") and c.get("h") and (max(c["w"], c["h"]) < MIN_IMAGE[0] or min(c["w"], c["h"]) < MIN_IMAGE[1]):
        return None, f"너무 작음 ({c['w']}x{c['h']})"
    return c, ""


def search(query: str, kind: str, limit: int = 6) -> list[dict[str, Any]]:
    """자료 사이트에서 바로 찾기 (AI 웹 검색을 보태는 용도). 막힌 사이트는 건너뛴다."""
    query = re.sub(r"[^\w\s.\-]", " ", query).strip()[:80]
    if not query:
        return []
    out: list[dict[str, Any] | None] = []

    def nasa() -> None:
        data = _get_json("https://images-api.nasa.gov/search?" + urllib.parse.urlencode({"q": query, "media_type": "video" if kind == "video" else "image", "page_size": limit}))
        out.extend(_nasa_item(x) for x in (data.get("collection") or {}).get("items", []))

    def commons() -> None:
        out.extend(_from_commons(p) for p in _commons_api({"generator": "search", "gsrnamespace": "6", "gsrlimit": str(limit), "gsrsearch": f"{query} filetype:{'video' if kind == 'video' else 'bitmap'}"}))

    def openverse() -> None:
        out.extend(_from_openverse(r) for r in _get_json("https://api.openverse.org/v1/images/?" + urllib.parse.urlencode({"q": query, "page_size": limit, "license_type": "commercial,modification", "mature": "false"})).get("results", []))

    space = re.search(r"(?i)\b(nasa|apollo|space|moon|lunar|mars|rocket|saturn v|satellite|astronaut|shuttle|gemini)\b", query)
    for fn in ([commons] + ([nasa] if space else []) + ([openverse] if kind != "video" else [])):
        try:
            fn()
        except (OSError, ValueError, KeyError):
            continue
    return [c for c in (screen(x)[0] for x in out) if c]


# ── 내려받기 ───────────────────────────────────────────────────────────

def black_borders(frames: list[Image.Image]) -> tuple[float, float, float, float] | None:
    """그림 파일 자체에 붙은 검은 띠를 뺀 자리 (왼쪽, 위, 오른쪽, 아래 0~1). 띠가 없으면 None.

    옛 4:3 영상은 양옆에 검은 띠를 붙여 16:9 로 올라온 것이 많다. 밤하늘처럼 원래 어두운 화면을 자르지 않도록
    모든 프레임에서 까맣고, 양쪽 폭이 같고, 곧은 경계에서 갑자기 밝아지는 것만 띠로 본다."""
    if not frames:
        return None
    n = 320
    size = (n, max(8, round(n * frames[0].height / frames[0].width)))
    light = frames[0].convert("L").resize(size)
    for im in frames[1:]:
        light = ImageChops.lighter(light, im.convert("L").resize(size))

    def band(im: Image.Image) -> tuple[float, float]:
        """양옆 띠의 폭 (0~1). 없으면 (0, 0)."""
        w, h = im.size
        px = im.tobytes()
        cols = [sorted(px[x::w]) for x in range(w)]
        dark = [c[int(h * 0.97)] <= 14 for c in cols]  # 붙인 띠는 완전히 고른 검정이다. 어두운 사진은 잡티가 있어 이보다 밝다
        a = next((x for x in range(w) if not dark[x]), w)
        b = next((x for x in range(w) if not dark[w - 1 - x]), w)
        if min(a, b) < w * 0.015 or abs(a - b) > w * 0.04 or a + b > w * 0.6:
            return 0.0, 0.0
        for x in (a + 3, w - 1 - b - 3):  # 경계는 끝에서 끝까지 곧다. 물건의 윤곽은 일부만 밝다
            if sum(v > 22 for v in cols[x]) < h * 0.8:
                return 0.0, 0.0
        return (a + 1) / w, (b + 1) / w  # 경계의 번진 줄까지 뺀다
    left, right = band(light)
    inside = light.crop((round(left * size[0]), 0, size[0] - round(right * size[0]), size[1]))
    top, bottom = band(inside.transpose(Image.Transpose.ROTATE_90).transpose(Image.Transpose.FLIP_TOP_BOTTOM))
    return (left, top, 1 - right, 1 - bottom) if left or top else None


def inside_crop(box: list[int] | None, crop: tuple[float, float, float, float] | None) -> list[int] | None:
    """띠가 있던 그림에서 잰 주인공 자리(0~100)를 띠를 뺀 그림의 자리로 옮긴다."""
    if not box or not crop:
        return box
    x0, y0, x1, y1 = crop
    at = lambda v, a, b: min(100, max(0, round((v / 100 - a) / (b - a) * 100)))  # noqa: E731
    out = [at(box[0], x0, x1), at(box[1], y0, y1), at(box[2], x0, x1), at(box[3], y0, y1)]
    return out if out[2] - out[0] >= 5 and out[3] - out[1] >= 5 else None


def download_photo(c: dict[str, Any], stem: Path) -> dict[str, Any]:
    """사진을 받아 진짜 그림인지 열어 보고, 화면에 맞는 크기의 JPG(투명하면 PNG)로 저장한다."""
    error: Exception = ValueError("받을 주소가 없습니다.")
    for url in c.get("urls") or _nasa_files(c):
        try:
            with Image.open(io.BytesIO(_read(url, MAX_IMAGE, 40))) as im:
                if im.width * im.height > 120_000_000:
                    raise ValueError("그림이 너무 큽니다.")
                im = ImageOps.exif_transpose(im)
                alpha = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
                im = im.convert("RGBA" if alpha else "RGB")
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
            error = exc
            if isinstance(exc, Blocked):
                break
            continue
        crop = None if alpha else black_borders([im])
        if crop:
            im = im.crop((round(crop[0] * im.width), round(crop[1] * im.height), round(crop[2] * im.width), round(crop[3] * im.height)))
        if max(im.size) < MIN_IMAGE[0] or min(im.size) < MIN_IMAGE[1]:
            error = ValueError(f"너무 작은 그림입니다 ({im.width}x{im.height}).")
            continue
        im.thumbnail((MAX_SIDE, MAX_SIDE))
        path = stem.with_suffix(".png" if alpha else ".jpg")
        im.save(path, **({} if alpha else {"quality": 92}))
        return {"path": path, "w": im.width, "h": im.height}
    raise ValueError(str(error)[:120])


def probe_video(path: Path) -> dict[str, Any]:
    out = subprocess.run([str(get_ffprobe_exe()), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration", "-of", "json", str(path)],
                         capture_output=True, timeout=60, creationflags=no_window_creationflags()).stdout
    data = json.loads(out or b"{}")
    s = (data.get("streams") or [{}])[0]
    sec = float((data.get("format") or {}).get("duration") or 0)
    if not s.get("width") or sec <= 0.5:
        raise ValueError("영상 파일이 아닙니다.")
    return {"w": int(s["width"]), "h": int(s["height"]), "sec": sec}


def download_video(c: dict[str, Any], stem: Path) -> dict[str, Any]:
    """영상 원본을 받는다. 소리를 빼고 필요한 부분만 자르는 일은 cut_clip 이 한다."""
    error: Exception = ValueError("받을 주소가 없습니다.")
    for url in c.get("urls") or _nasa_files(c):
        path = stem.with_suffix(".src")
        try:
            data = _read(url, MAX_VIDEO, 120)
            if not (b"ftyp" in data[:32] or data.startswith((b"\x1a\x45\xdf\xa3", b"OggS"))):
                raise ValueError("영상 파일이 아닙니다.")
            path.write_bytes(data)
            info = probe_video(path)
            if info["h"] < MIN_VIDEO_H:
                raise ValueError(f"화질이 낮습니다 ({info['w']}x{info['h']}).")
            return {"path": path, **info}
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            path.unlink(missing_ok=True)
            error = exc
            if isinstance(exc, Blocked):
                break
    raise ValueError(str(error)[:120])


def shots(path: Path, sec: float, most: int = 6) -> list[tuple[float, float]]:
    """영상 안의 컷 (시작, 끝). 2초보다 짧은 컷은 빼고, 긴 컷 하나는 여러 토막으로 나눠 앞·중간·뒤를 다 보게 한다."""
    look = min(sec, 900.0)
    err = subprocess.run([str(get_ffmpeg_exe()), "-hide_banner", "-nostats", "-t", f"{look:.1f}", "-i", str(path), "-an", "-vf", "fps=10,scale=240:-2,select='gt(scene,0.3)',showinfo", "-f", "null", "-"],
                         capture_output=True, timeout=240, creationflags=no_window_creationflags()).stderr.decode("utf-8", "replace")
    cuts = [0.0, *(float(x) for x in re.findall(r"pts_time:([\d.]+)", err)), look]
    found = [(a + 0.15 * (a > 0), b - 0.15) for a, b in zip(cuts, cuts[1:]) if b - a >= 2.0] or [(0.0, look)]
    while len(found) < most:  # 가장 긴 토막부터 반으로
        k = max(range(len(found)), key=lambda i: found[i][1] - found[i][0])
        a, b = found[k]
        if b - a < 8.0:
            break
        found[k:k + 1] = [(a, (a + b) / 2), ((a + b) / 2, b)]
    if len(found) > most:
        found = [found[round(i * (len(found) - 1) / (most - 1))] for i in range(most)]
    return found


def grab(path: Path, sec: float, width: int = 480) -> Image.Image:
    out = subprocess.run([str(get_ffmpeg_exe()), "-hide_banner", "-loglevel", "error", "-ss", f"{sec:.2f}", "-i", str(path), "-frames:v", "1", "-vf", f"scale={width}:-2", "-f", "image2pipe", "-c:v", "png", "-"],
                         capture_output=True, timeout=60, creationflags=no_window_creationflags()).stdout
    try:
        return Image.open(io.BytesIO(out)).convert("RGB")
    except OSError:
        return Image.new("RGB", (width, width * 9 // 16))


def cut_clip(src: Path, dest: Path, start: float, length: float) -> dict[str, Any]:
    """쓸 부분만 소리 없이 MP4 로. 남은 길이가 모자라면 1.6배까지 느리게 해서 채운다. 검은 띠가 붙은 영상은 띠를 잘라 내고 crop 에 그 자리를 적는다."""
    total = probe_video(src)["sec"]
    start = max(0.0, min(start, total - 1.0))
    have = min(length, total - start)
    slow = min(1.6, max(1.0, length / have))
    crop = black_borders([grab(src, start + have * k, 640) for k in (0.05, 0.25, 0.5, 0.75, 0.92)])
    trim = f"crop=trunc(iw*{crop[2] - crop[0]:.4f}/2)*2:trunc(ih*{crop[3] - crop[1]:.4f}/2)*2:iw*{crop[0]:.4f}:ih*{crop[1]:.4f}," if crop else ""
    proc = subprocess.run([str(get_ffmpeg_exe()), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start:.2f}", "-t", f"{have:.2f}", "-i", str(src), "-an",
                           "-vf", f"{trim}setpts={slow:.3f}*PTS,scale='min(1920,iw)':-2,fps=30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-g", "15", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dest)],
                          capture_output=True, timeout=300, creationflags=no_window_creationflags())
    if proc.returncode or not dest.is_file():
        dest.unlink(missing_ok=True)
        raise ValueError("영상을 자르지 못했습니다.")
    return {**probe_video(dest), "crop": crop}


# ── 출처 ───────────────────────────────────────────────────────────────

def read_credits(assets_dir: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads((assets_dir / "credits.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def add_credit(assets_dir: Path, name: str, c: dict[str, Any]) -> None:
    with _guard:
        data = read_credits(assets_dir)
        data[name] = {"source": c.get("site"), **{k: c.get(k) for k in ("title", "page", "license", "license_url", "author")}}
        assets_dir.mkdir(parents=True, exist_ok=True)
        (assets_dir / "credits.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def credit_text(assets_dir: Path, files: list[str]) -> str:
    """완성본에 실제로 쓴 외부 자료의 출처 글 (영상 설명란에 붙여 넣는 용도)."""
    data, rows = read_credits(assets_dir), []
    for f in dict.fromkeys(files):
        c = data.get(Path(f).name) if f.startswith("web/") else None
        if c:
            rows.append(f"- {c.get('title') or f}\n  {c.get('author') or '작성자 미상'} / {c.get('license')} ({c.get('source')})\n  {c.get('page')}" + (f"\n  이용 조건: {c['license_url']}" if c.get("license_url") else ""))
    if not rows:
        return ""
    return "이 영상에 쓴 외부 자료\n(크기와 구도를 바꿔 썼습니다. CC BY 자료는 아래 출처를 영상 설명란에 적어야 합니다.)\n\n" + "\n".join(rows) + "\n"
