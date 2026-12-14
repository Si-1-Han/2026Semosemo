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
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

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


def format_temperature(temp_c: float) -> str:
    """기온을 정수 °로 표시한다.

    f"{t:.0f}"는 -0.4를 "-0"으로, 2.5를 "2"로(짝수 쪽 반올림) 만들기 때문에
    사사오입(0.5는 올림)으로 직접 반올림하고 -0은 0으로 바꾼다.
    """
    value = math.floor(temp_c + 0.5)
    return f"{0 if value == 0 else value}°"


def _outlined_mask(mask: Image.Image, stroke: int) -> tuple[Image.Image, Image.Image]:
    """글자 마스크와, 그 주변 stroke 픽셀까지 넓힌 흰 테두리용 마스크를 같은 크기로 만든다."""
    size = (mask.width + 2 * stroke, mask.height + 2 * stroke)
    glyph = Image.new("L", size, 0)
    glyph.paste(mask.convert("L"), (stroke, stroke))
    outline = glyph.filter(ImageFilter.MaxFilter(2 * stroke + 1))
    return glyph.point(lambda v: 255 if v else 0, "1"), outline.point(lambda v: 255 if v else 0, "1")


def draw_overlay(img: Image.Image, weather: WeatherInfo, font_path: str,
                 now: dt.datetime | None = None) -> Image.Image:
    """그림 위에 날짜·시간과 날씨를 표시한다.

    디더링된 그림 위에 바로 쓰면 어두운 영역에서 글자가 묻히므로
    모든 글자에 흰 테두리를 둘러 배경과 상관없이 읽히게 한다.
    """
    now = now or dt.datetime.now()
    img = img.copy()
    draw = ImageDraw.Draw(img)
    width, height = img.size
    scale = min(width / 400, height / 300)
    margin = round(15 * scale)
    gap = round(10 * scale)
    stroke = max(1, round(2 * scale))
    text_style = {"fill": 0, "stroke_width": stroke, "stroke_fill": 255}
    temperature = format_temperature(weather.temp_c)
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

    draw.text((margin, round(12 * scale)), time, font=time_font, anchor="lt", **text_style)
    draw.text((margin, round(41 * scale)), date, font=detail_font, anchor="lt", **text_style)
    draw.text((detail_right, round(19 * scale)), location,
              font=location_font, anchor="rt", **text_style)
    draw.text((detail_right, round(40 * scale)), weather.description,
              font=detail_font, anchor="rt", **text_style)
    temp_y = (round(62 * scale) - temp_mask.height) // 2 + round(4 * scale)
    glyph, outline = _outlined_mask(temp_mask, stroke)
    pos = (temp_x - stroke, temp_y - stroke)
    img.paste(1, pos, outline)  # 흰 테두리 먼저
    img.paste(0, pos, glyph)    # 그 위에 검은 글자
    return img


def prepare_base(img: Image.Image, cfg: ImagingConfig, width: int, height: int) -> Image.Image:
    """글자 없이 그림만 1비트로 만든다 (리사이즈 -> 대비 -> 디더링).

    시계 모드에서는 이 결과를 보관해 두고, 매분 draw_overlay로 시각·기온만 새로 얹는다.
    """
    fitted = fit_to_display(img, width, height)
    gray = to_gray(fitted, cfg.contrast)
    return dither(gray, cfg.dither)


def process(img: Image.Image, weather: WeatherInfo, cfg: ImagingConfig,
            width: int, height: int, now: dt.datetime | None = None) -> Image.Image:
    """전체 영상처리 파이프라인. 결과는 PIL '1' 모드(1비트) 이미지."""
    bw = prepare_base(img, cfg, width, height)
    if cfg.overlay:
        return draw_overlay(bw, weather, cfg.font_path, now)
    return bw
