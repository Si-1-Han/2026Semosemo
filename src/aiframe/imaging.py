"""영상처리 모듈.

AI가 만든 컬러 이미지를 400x300 1비트 흑백 이미지로 바꾼다.
  1) 4:3 비율로 중앙 크롭 후 리사이즈
  2) 그레이스케일 + 대비 보정
  3) 디더링 (Floyd–Steinberg / Atkinson / 단순 임계값)
  4) 날짜·지역·기온 오버레이

담당: 채성우
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from .config import ImagingConfig
from .weather import WeatherInfo


def fit_to_display(img: Image.Image, width: int, height: int) -> Image.Image:
    """비율을 유지하며 중앙을 잘라 디스플레이 크기에 맞춘다."""
    return ImageOps.fit(img, (width, height), method=Image.Resampling.LANCZOS)


def to_gray(img: Image.Image, contrast: float = 1.0) -> np.ndarray:
    gray = img.convert("L")
    if contrast != 1.0:
        gray = ImageEnhance.Contrast(gray).enhance(contrast)
    return np.asarray(gray, dtype=np.float32)


# ---------------------------------------------------------------------------
# 디더링 알고리즘 — 오차 확산 방식
# ---------------------------------------------------------------------------

def dither_threshold(gray: np.ndarray, threshold: float = 128) -> np.ndarray:
    return (gray >= threshold).astype(np.uint8) * 255


def dither_floyd_steinberg(gray: np.ndarray) -> np.ndarray:
    """Floyd–Steinberg 오차 확산.

    현재 픽셀을 0/255로 양자화하고, 생긴 오차를 이웃 픽셀에
        오른쪽 7/16, 왼쪽아래 3/16, 아래 5/16, 오른쪽아래 1/16
    비율로 나눠 준다.
    """
    img = gray.astype(np.float32).copy()
    h, w = img.shape
    for y in range(h):
        row = img[y]
        nxt = img[y + 1] if y + 1 < h else None
        for x in range(w):
            old = row[x]
            new = 255.0 if old >= 128 else 0.0
            row[x] = new
            err = old - new
            if x + 1 < w:
                row[x + 1] += err * 7 / 16
            if nxt is not None:
                if x > 0:
                    nxt[x - 1] += err * 3 / 16
                nxt[x] += err * 5 / 16
                if x + 1 < w:
                    nxt[x + 1] += err * 1 / 16
    return np.clip(img, 0, 255).astype(np.uint8)


def dither_atkinson(gray: np.ndarray) -> np.ndarray:
    """Atkinson 디더링: 오차의 6/8만 확산해 대비가 더 강하다 (초기 맥킨토시 방식)."""
    img = gray.astype(np.float32).copy()
    h, w = img.shape
    offsets = [(1, 0), (2, 0), (-1, 1), (0, 1), (1, 1), (0, 2)]
    for y in range(h):
        for x in range(w):
            old = img[y, x]
            new = 255.0 if old >= 128 else 0.0
            img[y, x] = new
            err = (old - new) / 8
            for dx, dy in offsets:
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and ny < h:
                    img[ny, nx] += err
    return np.clip(img, 0, 255).astype(np.uint8)


DITHERERS = {
    "floyd-steinberg": dither_floyd_steinberg,
    "atkinson": dither_atkinson,
    "threshold": dither_threshold,
}


def dither(gray: np.ndarray, method: str = "floyd-steinberg") -> Image.Image:
    try:
        fn = DITHERERS[method]
    except KeyError as e:
        raise ValueError(f"알 수 없는 디더링 방식: {method}") from e
    return Image.fromarray(fn(gray)).convert("1", dither=Image.Dither.NONE)


# ---------------------------------------------------------------------------
# 문구 오버레이
# ---------------------------------------------------------------------------

PRETENDARD = Path(__file__).with_name("fonts") / "PretendardVariable.ttf"


def _load_font(path: str, size: int, weight: int = 500) -> ImageFont.FreeTypeFont:
    if path and Path(path).is_file():
        return ImageFont.truetype(path, size)
    font = ImageFont.truetype(str(PRETENDARD), size)
    font.set_variation_by_axes([weight])
    return font


def draw_overlay(img: Image.Image, weather: WeatherInfo, font_path: str,
                 now: dt.datetime | None = None) -> Image.Image:
    """그림 위에 날짜·시간과 날씨를 표시한다."""
    now = now or dt.datetime.now()
    img = img.copy()
    draw = ImageDraw.Draw(img)
    width, height = img.size
    scale = min(width / 400, height / 300)
    margin = round(15 * scale)
    gap = round(10 * scale)
    temperature = f"{weather.temp_c:.0f}°"
    temp_font = _load_font(font_path, max(1, round(55 * scale)), weight=600)
    temp_left, temp_top, temp_right, temp_bottom = temp_font.getbbox(temperature)
    temp_mask = Image.new("1", (temp_right - temp_left, temp_bottom - temp_top))
    ImageDraw.Draw(temp_mask).text((-temp_left, -temp_top), temperature, font=temp_font, fill=1)
    temp_mask = temp_mask.crop(temp_mask.getbbox())
    temp_cell_width = max(round(88 * scale), temp_mask.width)
    temp_cell_left = width - round(scale) - temp_cell_width
    temp_x = temp_cell_left + (temp_cell_width - temp_mask.width) // 2
    detail_right = temp_x - round(4 * scale)
    time = now.strftime("%H:%M")
    date = f"{now.month}월 {now.day}일"

    detail_font = _load_font(font_path, max(1, round(15 * scale)))
    location_font = _load_font(font_path, max(1, round(17 * scale)))
    time_font = _load_font(font_path, max(1, round(24 * scale)))
    detail_width = detail_right - margin - draw.textlength(time, font=time_font) - gap
    location = weather.location_label
    while location and draw.textlength(location, font=location_font) > detail_width:
        location = location[:-1]

    draw.text((margin, round(12 * scale)), time, font=time_font, fill=0, anchor="lt")
    draw.text((margin, round(41 * scale)), date, font=detail_font, fill=0, anchor="lt")
    draw.text((detail_right, round(19 * scale)), location,
              font=location_font, fill=0, anchor="rt")
    draw.text((detail_right, round(40 * scale)), weather.description,
              font=detail_font, fill=0, anchor="rt")
    temp_y = (round(62 * scale) - temp_mask.height) // 2 + round(4 * scale)
    img.paste(0, (temp_x, temp_y), temp_mask)
    return img


def process(img: Image.Image, weather: WeatherInfo, cfg: ImagingConfig,
            width: int, height: int) -> Image.Image:
    """전체 영상처리 파이프라인. 결과는 PIL '1' 모드(1비트) 이미지."""
    fitted = fit_to_display(img, width, height)
    gray = to_gray(fitted, cfg.contrast)
    bw = dither(gray, cfg.dither)
    if cfg.overlay:
        return draw_overlay(bw, weather, cfg.font_path)
    return bw
