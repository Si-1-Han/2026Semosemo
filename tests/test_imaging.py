import numpy as np
from PIL import Image

from aiframe.config import DisplayConfig, ImagingConfig
from aiframe.display.epd42 import image_to_buffer
from aiframe.image_gen import mock_image
from aiframe.imaging import dither_floyd_steinberg, draw_overlay, format_temperature, process
from aiframe.weather import WeatherInfo


def test_fs_dither_is_binary_and_preserves_mean():
    gray = np.full((40, 40), 100, dtype=np.float32)
    out = dither_floyd_steinberg(gray)
    assert set(np.unique(out)) <= {0, 255}
    # 평균 밝기(100)가 대략 유지되어야 오차 확산이 제대로 된 것
    assert abs(out.mean() - 100) < 10


def test_process_outputs_1bit_400x300_and_15000_byte_buffer():
    w = WeatherInfo("clear", "맑음", 12, 40, "morning", "서울")
    cfg = ImagingConfig(dither="floyd-steinberg", overlay=True, font_path="")
    frame = process(mock_image("x"), w, cfg, 400, 300)
    assert frame.mode == "1"
    assert frame.size == (400, 300)
    assert len(image_to_buffer(frame, 400, 300)) == 15000


def test_format_temperature_has_no_negative_zero_and_rounds_half_up():
    assert format_temperature(-0.4) == "0°"
    assert format_temperature(-0.2) == "0°"
    assert format_temperature(2.5) == "3°"
    assert format_temperature(-2.5) == "-2°"
    assert format_temperature(-2.6) == "-3°"
    assert format_temperature(12.0) == "12°"


def test_overlay_text_stays_readable_on_black_background():
    # 완전히 검은 그림 위에서도 흰 테두리 덕분에 글자 영역에 흰 픽셀이 생겨야 함
    black = Image.new("1", (400, 300), 0)
    w = WeatherInfo("clear", "맑음", -0.3, 40, "morning", "수원")
    out = draw_overlay(black, w, "")
    top = np.asarray(out.convert("L"))[:70]
    assert (top == 255).mean() > 0.03
    assert (np.asarray(out.convert("L"))[150:] == 0).all()  # 아래쪽 그림은 그대로


def test_rotate_90_renders_portrait_and_fits_panel():
    cfg = DisplayConfig(rotate=90)
    assert cfg.canvas_size == (300, 400)
    w = WeatherInfo("clear", "맑음", 12, 40, "morning", "서울")
    frame = process(mock_image("x"), w, ImagingConfig(font_path=""), *cfg.canvas_size)
    assert frame.size == (300, 400)
    for rotate in (90, 270):
        assert len(image_to_buffer(frame, 400, 300, rotate)) == 15000
    assert DisplayConfig(rotate=180).canvas_size == (400, 300)
