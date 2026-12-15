"""전원 버튼과 켜짐/꺼짐 상태 저장.

버튼 모듈(S·V·G 3핀)의 S선을 GPIO로 읽는다. 누를 때마다 액자를 켜거나 끈다.
  - 꺼짐: 그림 생성·시계 갱신·날씨 조회를 모두 멈춤 (API 비용 없음), 화면엔 '꺼짐' 안내
  - 켜짐: '켜짐' 안내 후 그림·시계 재개

버튼 콜백은 gpiozero의 별도 스레드에서 불리므로, 여기서는 Event만 세우고
화면 갱신(SPI)은 전부 메인 루프에서 한다. 두 스레드가 동시에 SPI를 쓰면 화면이 깨진다.

켜짐/꺼짐 상태는 output/power_state.json에 저장해 재부팅 뒤에도 유지한다.

담당: 한시원
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time
from pathlib import Path

from .config import Config, PowerConfig

log = logging.getLogger("aiframe")

STATE_FILE = "power_state.json"


def load_power_state(cfg: Config) -> bool:
    """저장된 상태(켜짐 True). 버튼을 쓰지 않으면 항상 켜짐."""
    if not cfg.power.button:
        return True
    try:
        data = json.loads((Path(cfg.output_dir) / STATE_FILE).read_text(encoding="utf-8"))
        return bool(data.get("on", True))
    except (OSError, ValueError):
        return True


def save_power_state(cfg: Config, on: bool, now: dt.datetime) -> None:
    path = Path(cfg.output_dir) / STATE_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"on": on, "changed_at": now.isoformat(timespec="seconds")}),
                        encoding="utf-8")
    except OSError:
        log.exception("전원 상태 저장 실패")


def _gpio_args(cfg: PowerConfig) -> tuple[bool | None, bool | None]:
    """gpiozero Button의 (pull_up, active_state) 값."""
    if cfg.pull == "up":
        return True, None      # 내부 풀업: 평소 HIGH, 누르면 GND로 LOW
    if cfg.pull == "down":
        return False, None     # 내부 풀다운: 평소 LOW, 누르면 3.3V로 HIGH
    return None, cfg.active_high  # 모듈에 저항이 있음: 내부 저항 끄고 극성만 지정


def classify_button(level_pulled_down: int, level_pulled_up: int) -> tuple[bool | None, bool | None]:
    """버튼을 누르지 않은 상태에서 내부 풀다운/풀업을 각각 걸고 읽은 전압으로 모듈 종류를 정한다.

    | 풀다운 | 풀업 | 뜻                                      | (pull_up, active_state)  |
    |--------|------|-----------------------------------------|--------------------------|
    | 0      | 1    | 핀이 떠 있음: 저항 없이 S-G 사이 스위치   | (True, None)  내부 풀업    |
    | 0      | 0    | 모듈이 LOW로 잡아 둠: 누르면 HIGH         | (None, True)              |
    | 1      | 1    | 모듈이 HIGH로 잡아 둠: 누르면 LOW         | (None, False)             |
    """
    if level_pulled_down == 0 and level_pulled_up == 1:
        return True, None
    if level_pulled_up == 0:
        return None, True
    return None, False


def detect_button(pin: int) -> tuple[bool | None, bool | None]:
    """버튼을 누르지 않은 상태에서 모듈 종류를 판별해 gpiozero Button 인자를 돌려준다."""
    from gpiozero import InputDevice

    def read(pull_up: bool) -> int:
        probe = InputDevice(pin, pull_up=pull_up)
        try:
            time.sleep(0.02)          # 내부 저항이 걸린 뒤 전압이 안정될 때까지
            return int(probe.pin.state)  # active_state와 무관한 실제 전압(0/1)
        finally:
            probe.close()

    return classify_button(read(False), read(True))


def describe(pull_up: bool | None, active_state: bool | None) -> str:
    if pull_up:
        return "저항 없는 버튼(S-G) → 내부 풀업, 누르면 LOW"
    if pull_up is False:
        return "내부 풀다운, 누르면 HIGH"
    return "저항 있는 모듈, 누르면 " + ("HIGH" if active_state else "LOW")


class PowerButton:
    def __init__(self, cfg: PowerConfig, pressed: threading.Event):
        from gpiozero import Button

        pull_up, active_state = _gpio_args(cfg)
        if pull_up is None and active_state is None:
            pull_up, active_state = detect_button(cfg.pin)
            log.info("버튼 자동 판별: %s", describe(pull_up, active_state))
        self.button = Button(cfg.pin, pull_up=pull_up, active_state=active_state, bounce_time=0.05)
        self.button.when_pressed = pressed.set
        log.info("전원 버튼 사용: GPIO%d", cfg.pin)

    def close(self) -> None:
        self.button.close()


def start_button(cfg: PowerConfig, pressed: threading.Event) -> PowerButton | None:
    """설정에서 켰을 때만 버튼을 연다. 실패해도 액자는 버튼 없이 계속 동작한다."""
    if not cfg.button:
        return None
    try:
        return PowerButton(cfg, pressed)
    except Exception:  # gpiozero가 없는 PC, 핀 사용 중 등
        log.exception("전원 버튼을 열지 못했습니다 — 버튼 없이 계속합니다")
        return None
