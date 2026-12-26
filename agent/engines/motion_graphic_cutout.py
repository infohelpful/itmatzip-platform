"""제품 사진의 배경을 이 PC 에서 지운다 (배경 제거 도구의 BiRefNet 엔진을 불러 쓴다. 그쪽 코드는 고치지 않는다).

엔진이 설치되어 있을 때만 쓴다. 지운 결과가 지저분하면 쓰지 않고, 그 장면은 사진 그대로 크게 보여 주거나 카드로 쓴다.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from engines import background_remover as bg

LONG_SIDE = 1600


def is_ready() -> bool:
    return bg.is_model_ready_fast()


def check(alpha: Image.Image) -> str:
    """지운 결과에서 도구가 알아볼 수 있는 문제. 없으면 빈 글."""
    small = alpha.resize((200, max(1, round(200 * alpha.height / alpha.width))))
    hist, total = small.histogram(), small.width * small.height
    solid, soft = sum(hist[200:]) / total, sum(hist[30:200]) / total
    if solid < 0.03:
        return "남은 것이 거의 없음"
    if solid > 0.93:
        return "배경이 지워지지 않음"
    if soft > max(0.06, solid * 0.35):
        return "가장자리나 속이 반투명하게 흐림"
    solid_box = small.point(lambda v: 255 if v > 200 else 0).getbbox()
    if solid_box:
        edges = [(solid_box[0] <= 0, small.crop((0, 0, 1, small.height)), small.height), (solid_box[2] >= small.width, small.crop((small.width - 1, 0, small.width, small.height)), small.height),
                 (solid_box[1] <= 0, small.crop((0, 0, small.width, 1)), small.width), (solid_box[3] >= small.height, small.crop((0, small.height - 1, small.width, small.height)), small.width)]
        if any(hit and sum(line.histogram()[200:]) > side * 0.35 for hit, line, side in edges):
            return "제품이 사진 밖으로 잘려 있음"
    return ""


def _save(im: Image.Image, dest: Path) -> tuple[int, int]:
    """지운 결과를 검사하고 둘레의 빈 곳을 잘라 저장한다. 결과가 나쁘면 ValueError."""
    alpha = im.getchannel("A")
    if why := check(alpha):
        raise ValueError(why)
    box = alpha.point(lambda v: 255 if v > 24 else 0).getbbox()
    pad = 6
    im = im.crop((max(0, box[0] - pad), max(0, box[1] - pad), min(im.width, box[2] + pad), min(im.height, box[3] + pad)))
    if max(im.size) < 360:
        raise ValueError("제품이 너무 작게 찍힘")
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest)
    return im.size


def _shadow(im: Image.Image, back: tuple[int, ...]) -> Image.Image:
    """배경 위에 진 부드러운 그림자(배경과 같은 색조로 조금 어둡고 무늬가 없는 곳)를 255 로 표시한다."""
    gray, base = im.convert("L"), max(1, round(back[0] * 0.299 + back[1] * 0.587 + back[2] * 0.114))
    same = Image.merge("RGB", [gray.point(lambda v, b=b: min(255, round(v * b / base))) for b in back])
    r, g, b = ImageChops.difference(im, same).split()
    tint = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v <= 12 else 0)
    level = gray.point(lambda v: 255 if v >= base * 0.6 else 0)
    calm = gray.filter(ImageFilter.GaussianBlur(1.2))
    calm = ImageChops.difference(calm.filter(ImageFilter.MaxFilter(5)), calm.filter(ImageFilter.MinFilter(5))).point(lambda v: 255 if v <= 14 else 0)
    return ImageChops.darker(ImageChops.darker(tint, level), calm)


def _main_parts(alpha: Image.Image) -> Image.Image:
    """제품에서 떨어져 남은 작은 얼룩을 지운다. 가장 큰 조각의 5% 가 안 되는 조각은 얼룩으로 본다."""
    scale = 400 / max(alpha.size)
    small = alpha.resize((max(1, round(alpha.width * scale)), max(1, round(alpha.height * scale))), Image.BOX)
    w, h = small.size
    left, parts = {i for i, v in enumerate(small.tobytes()) if v > 50}, []
    while left:
        stack, part = [left.pop()], []
        while stack:
            i = stack.pop()
            part.append(i)
            x = i % w
            for j in (i - w, i + w, i - 1 if x else -1, i + 1 if x < w - 1 else -1):
                if j in left:
                    left.discard(j)
                    stack.append(j)
        parts.append(part)
    keep = bytearray(w * h)
    for part in parts:
        if len(part) >= max(map(len, parts)) * 0.05:
            for i in part:
                keep[i] = 255
    mask = Image.frombytes("L", (w, h), bytes(keep)).filter(ImageFilter.MaxFilter(3)).resize(alpha.size)
    return ImageChops.darker(alpha, mask.point(lambda v: 255 if v > 0 else 0))


def cut_plain(photo: Path, dest: Path, loose: int = 34) -> tuple[int, int]:
    """배경이 한 가지 색인 제품 사진(흰 배경 판매 사진 등)의 배경을 엔진 없이 지운다. 단색이 아니면 ValueError.
    둘레와 이어진 배경색만 지우므로 제품 안의 흰 부분은 남는다."""
    with Image.open(photo) as im:
        im = im.convert("RGB")
    im.thumbnail((LONG_SIDE, LONG_SIDE), Image.LANCZOS)
    w, h = im.size
    edge = max(2, min(w, h) // 60)
    rims = [im.crop(b) for b in ((0, 0, w, edge), (0, h - edge, w, h), (0, 0, edge, h), (w - edge, 0, w, h))]
    raw = b"".join(r.resize((60, 1) if r.width > r.height else (1, 60), Image.BOX).tobytes() for r in rims)
    colors = [raw[i:i + 3] for i in range(0, len(raw), 3)]
    back = tuple(sorted(c[i] for c in colors)[len(colors) // 2] for i in range(3))
    if sum(1 for c in colors if max(abs(c[i] - back[i]) for i in range(3)) <= 26) < len(colors) * 0.93:
        raise ValueError("배경이 한 가지 색이 아님")
    bands = ImageChops.difference(im, Image.new("RGB", im.size, back)).split()
    far = ImageChops.lighter(ImageChops.lighter(bands[0], bands[1]), bands[2])  # 배경색과 다른 정도
    far = Image.composite(Image.new("L", (w, h), 0), far, _shadow(im, back))
    small = far.resize((max(1, w // 2), max(1, h // 2)), Image.BOX).point(lambda v: 0 if v < loose else 255)
    field = Image.new("L", (small.width + 2, small.height + 2), 0)
    field.paste(small, (1, 1))
    ImageDraw.floodfill(field, (0, 0), 128)
    outside = field.crop((1, 1, small.width + 1, small.height + 1)).point(lambda v: 255 if v == 128 else 0).filter(ImageFilter.MaxFilter(3)).resize((w, h))
    soft = far.point(lambda v: max(0, min(255, round((v - loose * 0.5) * 255 / loose))))  # 가장자리는 부드럽게
    alpha = Image.composite(soft, Image.new("L", (w, h), 255), outside)
    out = im.convert("RGBA")
    out.putalpha(_main_parts(alpha))
    return _save(out, dest)


def cut_any(photo: Path, dest: Path) -> tuple[int, int]:
    """엔진이 있으면 엔진으로, 없거나 실패하면 단색 배경만 지운다."""
    if is_ready():
        try:
            return cut(photo, dest)
        except (RuntimeError, ValueError, OSError):
            pass
    return cut_plain(photo, dest)


def cut(photo: Path, dest: Path) -> tuple[int, int]:
    """배경을 지운 PNG 를 dest 에 만들고 (너비, 높이) 를 돌려준다. 결과가 나쁘면 ValueError."""
    result = bg.remove_background(photo, threshold=0.06, max_size=LONG_SIDE, timeout_sec=600)
    try:
        with Image.open(result.cutout_path) as im:
            im = im.convert("RGBA")
        return _save(im, dest)
    finally:
        folder = Path(result.cutout_path).parent.parent
        if folder.parent == bg.WORKSPACE_ROOT.resolve() or folder.parent == bg.WORKSPACE_ROOT:
            shutil.rmtree(folder, ignore_errors=True)
