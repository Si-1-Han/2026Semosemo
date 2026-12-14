"""매분 시계 갱신(부분 갱신) 테스트.

E-Paper 드라이버는 spidev/gpiozero를 가짜로 바꿔, 실제 패널 없이도
컨트롤러(SSD1683)에 어떤 명령이 어떤 순서로 가는지 확인한다.
"""
import datetime as dt
import sys
import types

import pytest
from PIL import Image, ImageChops

from aiframe import main as main_mod
from aiframe.config import Config, DisplayConfig, ImagingConfig
from aiframe.display.base import Display
from aiframe.display.mock import MockDisplay
from aiframe.history import RunHistory
from aiframe.image_gen import mock_image
from aiframe.imaging import draw_overlay, prepare_base, process
from aiframe.weather import WeatherInfo


def _w(temp=3.0):
    return WeatherInfo("clouds", "흐림", temp, 50, "afternoon", "수원")


# --- 가짜 SPI/GPIO -----------------------------------------------------------

class _Bus:
    """D/C 핀 상태로 명령/데이터를 구분해 (명령, 데이터 바이트) 목록으로 모은다."""

    def __init__(self):
        self.dc_high = True
        self.log: list[list] = []

    def write(self, data):
        data = bytes(data)
        if self.dc_high:
            if self.log:
                self.log[-1][1] += data
        else:
            for b in data:
                self.log.append([b, b""])

    def commands(self):
        return [(cmd, bytes(data)) for cmd, data in self.log]


@pytest.fixture
def epd(monkeypatch):
    bus = _Bus()

    class Out:
        def __init__(self, pin, initial_value=True):
            self.pin = pin

        def on(self):
            if self.pin == 25:
                bus.dc_high = True

        def off(self):
            if self.pin == 25:
                bus.dc_high = False

        def close(self):
            pass

    class In:
        value = 0

        def __init__(self, pin, pull_up=False):
            pass

        def close(self):
            pass

    class Spi:
        def open(self, *a):
            pass

        def writebytes(self, data):
            bus.write(data)

        writebytes2 = writebytes

        def close(self):
            pass

    monkeypatch.setitem(sys.modules, "spidev", types.SimpleNamespace(SpiDev=Spi))
    monkeypatch.setitem(sys.modules, "gpiozero",
                        types.SimpleNamespace(DigitalOutputDevice=Out, DigitalInputDevice=In))
    monkeypatch.setattr("aiframe.display.epd42.time.sleep", lambda s: None)
    from aiframe.display.epd42 import EPD42

    def make(**kw):
        return EPD42(DisplayConfig(driver="epd42", **kw)), bus
    return make


def _update_modes(bus):
    return [data[0] for cmd, data in bus.commands() if cmd == 0x22 and data[0] in (0xF7, 0xFF)]


def _ram_writes(bus):
    return [(cmd, data) for cmd, data in bus.commands() if cmd in (0x24, 0x26)]


def test_first_partial_falls_back_to_full_refresh(epd):
    disp, bus = epd()
    disp.show_partial(Image.new("1", (400, 300), 1))
    assert _update_modes(bus) == [0xF7]


def test_partial_writes_previous_and_new_frame(epd):
    disp, bus = epd()
    old = Image.new("1", (400, 300), 1)
    new = old.copy()
    new.paste(0, (10, 10, 60, 40))
    disp.show(old)
    bus.log.clear()

    disp.show_partial(new)

    assert _update_modes(bus) == [0xFF]
    writes = _ram_writes(bus)
    assert [cmd for cmd, _ in writes] == [0x26, 0x24]  # 0x26=이전 프레임, 0x24=새 프레임
    assert writes[0][1] == old.tobytes() and writes[1][1] == new.tobytes()
    assert (0x21, b"\x00\x00") in bus.commands()  # 이전 프레임 RAM을 비교 기준으로
    assert bus.commands()[-1] == (0x10, b"\x01")   # 끝나면 deep sleep


def test_partial_skips_identical_frame_and_forces_full_periodically(epd):
    disp, bus = epd(full_refresh_every=2)
    img = Image.new("1", (400, 300), 1)
    disp.show(img)
    bus.log.clear()
    disp.show_partial(img)  # 바뀐 게 없음
    assert bus.commands() == []

    frames = []
    for i in range(3):
        f = img.copy()
        f.paste(0, (i * 20, 0, i * 20 + 10, 10))
        frames.append(f)
    for f in frames:
        disp.show_partial(f)
    assert _update_modes(bus) == [0xFF, 0xFF, 0xF7]  # 부분 2번 뒤 전체 1번


def test_full_refresh_every_zero_disables_partial(epd):
    disp, bus = epd(full_refresh_every=0)
    disp.show(Image.new("1", (400, 300), 1))
    disp.show_partial(Image.new("1", (400, 300), 0))
    assert _update_modes(bus) == [0xF7, 0xF7]


# --- 디스플레이 인터페이스 ------------------------------------------------------

def test_base_display_partial_defaults_to_full_show():
    shown = []

    class D(Display):
        width, height = 4, 4

        def show(self, image):
            shown.append(image)

    D().show_partial(Image.new("1", (4, 4), 1))
    assert len(shown) == 1


def test_mock_partial_overwrites_latest_only(tmp_path):
    disp = MockDisplay(DisplayConfig(), str(tmp_path))
    for _ in range(3):
        disp.show_partial(Image.new("1", (400, 300), 1))
    assert (tmp_path / "latest.png").exists()
    assert not list(tmp_path.glob("frame_*.png"))


# --- 그림/글자 분리 -----------------------------------------------------------

def test_process_equals_base_plus_overlay():
    cfg = ImagingConfig(font_path="")
    now = dt.datetime(2026, 12, 14, 13, 5)
    raw = mock_image("x")
    a = process(raw, _w(), cfg, 400, 300, now)
    b = draw_overlay(prepare_base(raw, cfg, 400, 300), _w(), "", now)
    assert ImageChops.difference(a.convert("L"), b.convert("L")).getbbox() is None


def test_minute_change_only_touches_top_area():
    base = prepare_base(mock_image("x"), ImagingConfig(), 400, 300)
    a = draw_overlay(base, _w(), "", dt.datetime(2026, 12, 14, 13, 5))
    b = draw_overlay(base, _w(), "", dt.datetime(2026, 12, 14, 13, 6))
    box = ImageChops.difference(a.convert("L"), b.convert("L")).getbbox()
    assert box is not None and box[3] < 80  # 바뀐 픽셀은 위쪽 글자 줄에만 있음


# --- 실시간 루프 ---------------------------------------------------------------

def _mock_cfg(tmp_path):
    cfg = Config()
    cfg.output_dir = str(tmp_path)
    cfg.weather.provider = cfg.image_gen.provider = cfg.display.driver = "mock"
    cfg.imaging.font_path = ""
    cfg.schedule.weather_minutes = 10
    return cfg


def test_run_once_fills_live_frame_and_saves_base(tmp_path):
    cfg = _mock_cfg(tmp_path)
    live = main_mod.LiveFrame()
    main_mod.run_once(cfg, MockDisplay(cfg.display, str(tmp_path)), RunHistory(tmp_path), live)
    assert live.ready and live.weather_at is not None
    assert (tmp_path / "latest_base.png").exists()

    restored = main_mod.load_live_frame(cfg)  # 재시작 후에도 같은 그림으로 시계를 이어 감
    assert restored.ready and restored.weather_at is None
    assert restored.weather.temp_c == live.weather.temp_c


def test_clock_tick_refreshes_weather_only_every_n_minutes(tmp_path, monkeypatch):
    cfg = _mock_cfg(tmp_path)
    temps = iter([4.0, 6.0])
    calls = []

    def fake_fetch(loc, wcfg):
        calls.append(1)
        return _w(next(temps))

    monkeypatch.setattr(main_mod, "fetch_weather", fake_fetch)
    shown = []

    class D(Display):
        width, height = 400, 300

        def show(self, image):
            shown.append(image)

    base = prepare_base(mock_image("x"), cfg.imaging, 400, 300)
    t0 = dt.datetime(2026, 12, 14, 13, 1)
    live = main_mod.LiveFrame(base=base, weather=_w(3.0), weather_at=t0)
    for minute in range(1, 12):  # 13:02 ~ 13:12
        main_mod.clock_tick(cfg, D(), live, t0 + dt.timedelta(minutes=minute))
    assert len(shown) == 11
    assert len(calls) == 1 and live.weather.temp_c == 4.0  # 13:11에 한 번만 조회


def test_weather_failure_keeps_previous_value(tmp_path, monkeypatch):
    cfg = _mock_cfg(tmp_path)

    def broken(loc, wcfg):
        raise ConnectionError("offline")

    monkeypatch.setattr(main_mod, "fetch_weather", broken)
    live = main_mod.LiveFrame(base=Image.new("1", (400, 300), 1), weather=_w(7.0))
    now = dt.datetime(2026, 12, 14, 13, 0)
    main_mod.refresh_weather(cfg, live, now)
    assert live.weather.temp_c == 7.0 and live.weather_at == now


def test_next_minute():
    assert main_mod.next_minute(dt.datetime(2026, 12, 14, 13, 5, 42)) == dt.datetime(2026, 12, 14, 13, 6)
    assert main_mod.next_minute(dt.datetime(2026, 12, 14, 23, 59, 1)) == dt.datetime(2026, 12, 15, 0, 0)
