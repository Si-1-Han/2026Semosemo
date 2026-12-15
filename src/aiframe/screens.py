"""전원 상태 안내 화면 (켜짐 / 꺼짐).

버튼으로 액자를 켜고 끌 때, 그리고 라즈베리파이가 종료될 때 E-Paper에 띄운다.
E-Paper는 전원이 없어도 마지막 화면이 남으므로, 꺼진 뒤에 멈춘 시계 대신
'꺼짐' 화면이 남아 있어야 지금 액자가 동작하지 않는다는 걸 바로 알 수 있다.

  - 켜짐: 흰 바탕에 검은 글자. 프로젝트 제목을 크게, 그 아래 "전원이 켜졌습니다"
  - 꺼짐: 검은 바탕에 흰 글자 (멀리서도 상태가 구분되도록 반전). 상태 문구를 크게

담당: 한시원
"""
from __future__ import annotations

import datetime as dt

from PIL import Image, ImageDraw

from .imaging import _load_font

WEEKDAYS = "월화수목금토일"
TITLE = "날씨 기반 AI 전자액자"
TEAM = "팀 세모세모"

# (큰 제목, 상태 문구, 안내 문구)
MESSAGES = {
    "on": (TITLE, "전원이 켜졌습니다", "새 그림을 준비하고 있어요"),
    "button": ("액자를 껐습니다", None, "버튼을 누르면 다시 켜져요"),
    "system": ("액자가 꺼졌습니다", None, "라즈베리파이가 종료되었어요"),
}


def _stamp(now: dt.datetime) -> str:
    return f"{now.month}월 {now.day}일 ({WEEKDAYS[now.weekday()]}) {now:%H:%M}"


def _power_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, width: int, fill: int) -> None:
    """전원 기호(⏻): 위쪽이 트인 원 + 가운데 세로선."""
    box = [cx - r, cy - r, cx + r, cy + r]
    draw.arc(box, start=-58, end=238, fill=fill, width=width)  # 0도=3시 방향, 시계 방향
    draw.line([(cx, cy - r - width // 2), (cx, cy - r // 6)], fill=fill, width=width)


def power_screen(on: bool, now: dt.datetime | None = None, size: tuple[int, int] = (400, 300),
                 font_path: str = "", reason: str = "button") -> Image.Image:
    """켜짐/꺼짐 안내 화면을 1비트 이미지로 만든다.

    reason: 꺼질 때만 의미가 있다. "button"(버튼으로 끔) | "system"(프로그램·라즈베리파이 종료)
    """
    now = now or dt.datetime.now()
    width, height = size
    scale = min(width / 400, height / 300)
    bg, fg = (1, 0) if on else (0, 1)
    img = Image.new("1", size, bg)
    draw = ImageDraw.Draw(img)

    title, status, hint = MESSAGES["on" if on else reason]
    cx = width // 2
    r = round(30 * scale if status else 34 * scale)
    icon_cy = round(height * (0.24 if status else 0.30))
    _power_icon(draw, cx, icon_cy, r, max(2, round(7 * scale)), fg)

    title_font = _load_font(font_path, round(30 * scale), weight=700)
    status_font = _load_font(font_path, round(19 * scale), weight=600)
    sub_font = _load_font(font_path, round(16 * scale))
    small_font = _load_font(font_path, round(14 * scale))
    y = icon_cy + r + round(22 * scale)
    draw.text((cx, y), title, font=title_font, fill=fg, anchor="mt")
    y += round(42 * scale)
    if status:
        draw.text((cx, y), status, font=status_font, fill=fg, anchor="mt")
        y += round(28 * scale)
    draw.text((cx, y), hint, font=sub_font, fill=fg, anchor="mt")

    # 아래 줄: 왼쪽 이름, 오른쪽 켜진/꺼진 시각 (켜짐 화면은 제목이 위에 있으니 팀 이름)
    margin = round(16 * scale)
    line_y = height - round(38 * scale)
    draw.line([(margin, line_y), (width - margin, line_y)], fill=fg, width=1)
    text_y = height - round(14 * scale)
    draw.text((margin, text_y), TEAM if on else TITLE, font=small_font, fill=fg, anchor="ls")
    label = ("켜진 시각 " if on else "꺼진 시각 ") + _stamp(now)
    draw.text((width - margin, text_y), label, font=small_font, fill=fg, anchor="rs")
    return img
