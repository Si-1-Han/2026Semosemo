"""전원 버튼(켜기/끄기)과 켜짐/꺼짐 화면 테스트 (하드웨어 없이)."""
import datetime as dt
import json
import threading

import numpy as np
from PIL import Image

from aiframe import main as main_mod
from aiframe.config import Config, PowerConfig
from aiframe.display.base import Display
from aiframe.history import RunHistory
from aiframe.power import _gpio_args, load_power_state, save_power_state
from aiframe.scheduler import wait_until
from aiframe.screens import power_screen

NOW = dt.datetime(2026, 12, 15, 16, 5)


def _black_ratio(img):
    return (np.asarray(img.convert("L")) == 0).mean()


class Rec(Display):
    """어떤 방식(전체/부분)으로 무엇을 그렸는지 기록하는 가짜 디스플레이."""
    width, height = 400, 300

    def __init__(self):
        self.calls = []

    def show(self, image):
        self.calls.append(("full", image))

    def show_partial(self, image):
        self.calls.append(("partial", image))


def _cfg(tmp_path, button=True):
    cfg = Config()
    cfg.output_dir = str(tmp_path)
    cfg.weather.provider = cfg.image_gen.provider = cfg.display.driver = "mock"
    cfg.imaging.font_path = ""
    cfg.power.button = button
    cfg.schedule.quiet_hours = None
    return cfg


def _runner(tmp_path, **kw):
    cfg = _cfg(tmp_path, kw.pop("button", True))
    disp = Rec()
    runner = main_mod.FrameRunner(cfg, disp, RunHistory(tmp_path), start_now=False, now=NOW, **kw)
    return runner, disp


# --- 화면 ---------------------------------------------------------------------

def test_on_screen_is_white_and_off_screen_is_black():
    on = power_screen(True, NOW)
    off = power_screen(False, NOW)
    assert on.mode == off.mode == "1" and on.size == off.size == (400, 300)
    assert _black_ratio(on) < 0.2 and _black_ratio(off) > 0.8


def test_power_screen_fits_portrait_canvas():
    img = power_screen(False, NOW, size=(300, 400), reason="system")
    assert img.size == (300, 400)


# --- 상태 저장 / GPIO 설정 ------------------------------------------------------

def test_power_state_roundtrip_and_ignored_without_button(tmp_path):
    cfg = _cfg(tmp_path)
    assert load_power_state(cfg) is True  # 파일 없으면 켜짐
    save_power_state(cfg, False, NOW)
    assert load_power_state(cfg) is False
    assert json.loads((tmp_path / "power_state.json").read_text())["on"] is False
    cfg.power.button = False
    assert load_power_state(cfg) is True  # 버튼을 안 쓰면 꺼진 채로 갇히지 않음


def test_classify_button_module_types():
    from aiframe.power import classify_button
    assert classify_button(0, 1) == (True, None)   # 떠 있는 핀: 저항 없는 S-G 버튼 -> 내부 풀업
    assert classify_button(0, 0) == (None, True)   # 모듈이 LOW로 잡음 -> 누르면 HIGH
    assert classify_button(1, 1) == (None, False)  # 모듈이 HIGH로 잡음 -> 누르면 LOW


def test_gpio_args():
    assert _gpio_args(PowerConfig(pull="up")) == (True, None)
    assert _gpio_args(PowerConfig(pull="down")) == (False, None)
    assert _gpio_args(PowerConfig(active_high=True)) == (None, True)
    assert _gpio_args(PowerConfig()) == (None, None)  # 자동 판별


# --- 켜기/끄기 흐름 ---------------------------------------------------------------

def test_boot_shows_on_screen_only_with_button(tmp_path):
    runner, disp = _runner(tmp_path)
    runner.boot(NOW)
    assert len(disp.calls) == 1 and _black_ratio(disp.calls[0][1]) < 0.2
    assert runner.full_next is True

    runner, disp = _runner(tmp_path / "nobutton", button=False)
    runner.boot(NOW)
    assert disp.calls == []  # 버튼을 안 쓰면 예전과 똑같이 동작


def test_turn_off_shows_black_screen_and_stops_work(tmp_path):
    runner, disp = _runner(tmp_path)
    assert runner.toggle(NOW) is True
    assert runner.power_on is False
    kind, img = disp.calls[-1]
    assert kind == "full" and _black_ratio(img) > 0.8
    assert load_power_state(runner.cfg) is False

    disp.calls.clear()
    assert runner.step(NOW + dt.timedelta(hours=3)) is None  # 그림 시각이 지나도 아무것도 안 함
    assert disp.calls == []


def test_toggle_guard_ignores_rapid_second_press(tmp_path):
    runner, _ = _runner(tmp_path)
    assert runner.toggle(NOW)
    assert not runner.toggle(NOW + dt.timedelta(seconds=1))
    assert runner.power_on is False
    assert runner.toggle(NOW + dt.timedelta(seconds=3))
    assert runner.power_on is True


def test_turn_on_reuses_recent_picture_without_api(tmp_path, monkeypatch):
    runner, disp = _runner(tmp_path, power_on=False)
    runner.live = main_mod.LiveFrame(
        base=Image.new("1", (400, 300), 1),
        weather=main_mod.WeatherInfo("clear", "맑음", 3.0, 40, "afternoon", "수원"),
        weather_at=NOW, image_at=NOW - dt.timedelta(minutes=20))
    monkeypatch.setattr(main_mod, "run_once", lambda *a, **k: (_ for _ in ()).throw(AssertionError))

    on_at = NOW + dt.timedelta(minutes=5)
    runner.turn_on(on_at)
    assert _black_ratio(disp.calls[-1][1]) < 0.2   # 켜짐 화면
    assert runner.next_image > on_at                # 바로 새로 그리지 않음
    runner.step(on_at)
    assert disp.calls[-1][0] == "full"              # 안내 화면 다음은 전체 갱신으로 그림 복귀
    runner.step(on_at + dt.timedelta(minutes=1))
    assert disp.calls[-1][0] == "partial"           # 그 뒤로는 다시 부분 갱신


def test_turn_on_after_long_off_draws_new_picture(tmp_path):
    runner, disp = _runner(tmp_path, power_on=False)
    runner.live = main_mod.LiveFrame(
        base=Image.new("1", (400, 300), 1),
        weather=main_mod.WeatherInfo("clear", "맑음", 3.0, 40, "afternoon", "수원"),
        weather_at=NOW, image_at=NOW - dt.timedelta(hours=5))
    runner.turn_on(NOW)
    assert runner.next_image == NOW
    runner.step(NOW)  # mock 파이프라인으로 새 그림
    assert (tmp_path / "history.jsonl").exists()
    assert runner.live.image_at > NOW - dt.timedelta(minutes=1)


def test_shutdown_leaves_off_screen_but_keeps_state_on(tmp_path):
    runner, disp = _runner(tmp_path)
    runner.shutdown(NOW)
    assert _black_ratio(disp.calls[-1][1]) > 0.8
    assert load_power_state(runner.cfg) is True  # 다음 부팅 때는 다시 켜짐

    disp.calls.clear()
    runner.power_on = False  # 이미 버튼으로 꺼져 있으면 다시 그리지 않음
    runner.shutdown(NOW)
    assert disp.calls == []


# --- 버튼으로 대기 깨우기 -----------------------------------------------------------

def test_wait_until_wakes_on_button_press():
    ev = threading.Event()
    threading.Timer(0.05, ev.set).start()
    assert wait_until(None, ev, max_chunk_s=1) is True  # 꺼져 있을 때: 버튼만 기다림

    ev.clear()
    past = dt.datetime.now() - dt.timedelta(seconds=1)
    assert wait_until(past, ev) is False
