"""전원 버튼 배선 확인용 (액자 프로그램 없이 버튼만 테스트).

    .venv/bin/python scripts/test_button.py           # config의 power.pin 사용 (기본 GPIO27)
    .venv/bin/python scripts/test_button.py --pin 22  # 다른 핀으로 시험

버튼을 누르고 뗄 때마다 한 줄씩 출력한다. Ctrl+C로 종료.
액자 서비스(aiframe)가 같은 핀을 쓰고 있으면 먼저 멈춘다: sudo systemctl stop aiframe
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aiframe.config import load_config  # noqa: E402
from aiframe.power import _gpio_args, describe, detect_button  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pin", type=int, help="BCM 번호 (기본: config의 power.pin)")
    args = ap.parse_args()
    cfg = load_config().power
    if args.pin is not None:
        cfg.pin = args.pin

    from gpiozero import Button

    pull_up, active_state = _gpio_args(cfg)
    if pull_up is None and active_state is None:
        pull_up, active_state = detect_button(cfg.pin)
        print(f"자동 판별: {describe(pull_up, active_state)}")
    else:
        print(f"설정값 사용: {describe(pull_up, active_state)}")
    btn = Button(cfg.pin, pull_up=pull_up, active_state=active_state, bounce_time=0.05)
    count = 0

    def pressed():
        global count
        count += 1
        print(f"{time.strftime('%H:%M:%S')}  눌림 ({count}번째)")

    btn.when_pressed = pressed
    btn.when_released = lambda: print(f"{time.strftime('%H:%M:%S')}  뗌")
    print(f"GPIO{cfg.pin} 대기 중 — 버튼을 눌러 보세요 (Ctrl+C로 종료)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print(f"\n종료: 총 {count}번 눌림")
    finally:
        btn.close()
