"""AI 전자액자 진입점.

    python -m aiframe --once          # 한 번만 실행
    python -m aiframe                 # 정해진 주기(정각 기준)로 반복
    python -m aiframe --display mock  # 하드웨어 없이 PNG로 저장
    python -m aiframe --mock          # 날씨·이미지 API도 mock (키·네트워크 불필요)
    python -m aiframe --next          # 다음 실행 예정 시각만 출력

전체 흐름: 설정 -> 날씨 -> 프롬프트 -> 이미지 생성 -> 영상처리 -> 디스플레이
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import signal
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from .config import Config, load_config
from .display import create_display
from .history import RunHistory
from .image_gen import generate_image
from .imaging import process
from .prompt import build_prompt
from .scheduler import in_quiet_hours, next_after_failure, next_run_time, sleep_until
from .weather import fetch_weather

log = logging.getLogger("aiframe")


class StageTimer:
    """단계별 소요 시간(ms)을 잰다 — 라즈베리파이에서 어느 단계가 병목인지 확인용."""

    def __init__(self):
        self.ms: dict[str, int] = {}

    @contextmanager
    def __call__(self, name: str):
        start = time.perf_counter()
        try:
            yield
        finally:
            self.ms[name] = round((time.perf_counter() - start) * 1000)


def run_once(cfg: Config, display, history: RunHistory | None = None) -> dict:
    """파이프라인을 한 번 실행하고 실행 기록(dict)을 반환한다. 실패하면 예외를 그대로 올린다."""
    now = dt.datetime.now()
    record: dict = {"id": now.strftime("%Y%m%d_%H%M%S"), "started_at": now.isoformat(timespec="seconds")}
    timer = StageTimer()
    frame = None
    try:
        with timer("weather"):
            weather = fetch_weather(cfg.location, cfg.weather)
        record["weather"] = weather.__dict__
        log.info("날씨: %s", weather)

        recent = history.recent_scenes() if history else []
        prompt, scene = build_prompt(weather, now=now, recent_scenes=recent)
        record.update(scene=scene, prompt=prompt)
        log.info("프롬프트: %s", prompt)

        with timer("image_gen"):
            raw = generate_image(prompt, cfg.image_gen)
        out = Path(cfg.output_dir)
        out.mkdir(parents=True, exist_ok=True)
        raw.save(out / "latest_raw.png")

        with timer("imaging"):
            frame = process(raw, weather, cfg.imaging, *cfg.display.canvas_size)
        frame.save(out / "latest_frame.png")
        (out / "latest_meta.json").write_text(
            json.dumps({"scene": scene, "prompt": prompt, "weather": weather.__dict__},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        with timer("display"):
            display.show(frame)
        record["ok"] = True
        log.info("표시 완료 (단계별 ms: %s)", timer.ms)
        return record
    except Exception as e:
        record.update(ok=False, error=f"{type(e).__name__}: {e}")
        raise
    finally:
        record["timings_ms"] = timer.ms
        if history is not None:
            try:
                history.append(record, frame if record.get("ok") else None)
            except Exception:  # 기록 실패가 액자 동작을 멈추면 안 됨
                log.exception("실행 기록 저장 실패")


def _use_korea_time() -> None:
    """화면 시각·스케줄·실행 기록을 한국 시간으로 맞춘다.

    날씨 조회는 KST를 직접 쓰지만 나머지는 시스템 시간대를 따르므로,
    라즈베리파이 시간대가 UTC 등으로 되어 있으면 9시간이 어긋난다.
    TZ 환경 변수가 이미 있으면 그 값을 존중한다. (Windows에는 tzset이 없어 건너뜀)
    """
    os.environ.setdefault("TZ", "Asia/Seoul")
    if hasattr(time, "tzset"):
        time.tzset()


def _install_sigterm_handler() -> None:
    """systemd stop(SIGTERM) 때도 with 블록이 정리되어 E-Paper가 deep sleep으로 들어가게 한다."""
    def handler(signum, frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, handler)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="세모세모 AI 전자액자")
    parser.add_argument("--config", help="설정 파일 경로 (기본: config/config.yaml)")
    parser.add_argument("--once", action="store_true", help="한 번만 실행하고 종료")
    parser.add_argument("--display", choices=["epd42", "mock"], help="디스플레이 드라이버 덮어쓰기")
    parser.add_argument("--mock", action="store_true",
                        help="날씨·이미지·디스플레이를 모두 mock으로 (API 키 불필요)")
    parser.add_argument("--interval", type=int, help="갱신 주기(분) 덮어쓰기")
    parser.add_argument("--no-quiet", action="store_true", help="야간 휴식 시간 무시")
    parser.add_argument("--now", action="store_true",
                        help="반복 모드에서 첫 실행을 정각까지 기다리지 않고 바로 시작 (휴식 시간 제외)")
    parser.add_argument("--next", action="store_true", help="다음 실행 예정 시각만 출력하고 종료")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    _use_korea_time()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    cfg = load_config(args.config)
    if args.mock:
        cfg.weather.provider = cfg.image_gen.provider = cfg.display.driver = "mock"
    if args.display:
        cfg.display.driver = args.display
    if args.interval:
        cfg.schedule.interval_minutes = args.interval
    if args.no_quiet:
        cfg.schedule.quiet_hours = None

    if args.next:
        print(next_run_time(dt.datetime.now(), cfg.schedule).isoformat(timespec="minutes"))
        return

    _install_sigterm_handler()
    history = RunHistory(cfg.output_dir, cfg.schedule.history_limit)

    with create_display(cfg.display, cfg.output_dir) as display:
        if args.once:
            try:
                run_once(cfg, display, history)
            except Exception:
                log.exception("갱신 실패")
                sys.exit(1)
            return

        log.info("반복 모드 시작: %d분 주기, 휴식 시간 %s",
                 cfg.schedule.interval_minutes, cfg.schedule.quiet_hours)
        start_now = args.now and not in_quiet_hours(dt.datetime.now(), cfg.schedule.quiet_hours)
        if not start_now:
            first = next_run_time(dt.datetime.now(), cfg.schedule)
            log.info("첫 실행 예정: %s", first.strftime("%m/%d %H:%M"))
            sleep_until(first)
        while True:
            try:
                run_once(cfg, display, history)
                target = next_run_time(dt.datetime.now(), cfg.schedule)
            except Exception:  # 네트워크 오류 등이 나도 액자는 계속 돌아가야 함
                log.exception("갱신 실패 — 이전 그림을 유지하고 다시 시도")
                target = next_after_failure(dt.datetime.now(), cfg.schedule)
            log.info("다음 실행: %s", target.strftime("%m/%d %H:%M"))
            sleep_until(target)


if __name__ == "__main__":
    main()
