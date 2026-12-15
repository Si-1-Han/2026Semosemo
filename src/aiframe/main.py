"""AI 전자액자 진입점.

    python -m aiframe --once          # 한 번만 실행
    python -m aiframe                 # 정해진 주기(정각 기준)로 반복
    python -m aiframe --display mock  # 하드웨어 없이 PNG로 저장
    python -m aiframe --mock          # 날씨·이미지 API도 mock (키·네트워크 불필요)
    python -m aiframe --next          # 다음 실행 예정 시각만 출력
    python -m aiframe --no-clock      # 매분 시계 갱신 없이 그림 주기에만 갱신
    python -m aiframe --no-button     # 설정과 관계없이 전원 버튼 끄기

전체 흐름: 설정 -> 날씨 -> 프롬프트 -> 이미지 생성 -> 영상처리 -> 디스플레이

반복 모드의 두 가지 주기
  - 그림: schedule.interval_minutes(기본 60분)마다 새로 생성하고 전체 갱신
  - 시계: 1분마다 보관해 둔 그림 위에 시각·기온만 다시 그려 부분 갱신 (깜빡임 없음)
          기온·날씨 문구는 schedule.weather_minutes(기본 10분)마다 다시 조회

전원 버튼(power.button: true): 누를 때마다 액자를 끄고 켠다. 꺼져 있는 동안은
그림·시계·날씨 조회를 모두 멈추고 화면에 '꺼짐' 안내를 남긴다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import signal
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from .config import Config, load_config
from .display import create_display
from .history import RunHistory
from .image_gen import generate_image
from .imaging import draw_overlay, prepare_base
from .power import load_power_state, save_power_state, start_button
from .prompt import build_prompt
from .scheduler import in_quiet_hours, next_after_failure, next_run_time, wait_until
from .screens import power_screen
from .weather import WeatherInfo, fetch_weather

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


@dataclass
class LiveFrame:
    """시계 모드에서 매분 다시 쓰는 재료: 글자 없는 그림과 가장 최근 날씨."""
    base: Image.Image | None = None
    weather: WeatherInfo | None = None
    weather_at: dt.datetime | None = None
    image_at: dt.datetime | None = None  # 그림을 생성한 시각 (켤 때 새로 그릴지 판단)

    @property
    def ready(self) -> bool:
        return self.base is not None and self.weather is not None


def compose(cfg: Config, base: Image.Image, weather: WeatherInfo,
            now: dt.datetime | None = None) -> Image.Image:
    """보관한 그림 위에 현재 시각·날씨 문구를 얹어 화면 한 장을 만든다."""
    if not cfg.imaging.overlay:
        return base
    return draw_overlay(base, weather, cfg.imaging.font_path, now)


def run_once(cfg: Config, display, history: RunHistory | None = None,
             live: LiveFrame | None = None) -> dict:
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
            base = prepare_base(raw, cfg.imaging, *cfg.display.canvas_size)
            frame = compose(cfg, base, weather)  # 이미지 생성이 끝난 시각으로 표시
        base.save(out / "latest_base.png")
        frame.save(out / "latest_frame.png")
        (out / "latest_meta.json").write_text(
            json.dumps({"scene": scene, "prompt": prompt, "weather": weather.__dict__},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        with timer("display"):
            display.show(frame)
        if live is not None:
            live.base, live.weather = base, weather
            live.weather_at = live.image_at = dt.datetime.now()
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


def refresh_weather(cfg: Config, live: LiveFrame, now: dt.datetime) -> None:
    """기온·날씨 문구만 다시 조회한다. 실패하면 이전 값을 그대로 쓴다."""
    try:
        live.weather = fetch_weather(cfg.location, cfg.weather)
        log.info("날씨 갱신: %s %.1f°C", live.weather.description, live.weather.temp_c)
    except Exception as e:  # 네트워크 오류로 시계까지 멈추면 안 됨
        log.warning("날씨 갱신 실패 — 이전 값 유지 (%s: %s)", type(e).__name__, e)
    live.weather_at = now  # 실패해도 매분 재시도하지 않도록 다음 주기까지 기다림


def weather_due(cfg: Config, live: LiveFrame, now: dt.datetime) -> bool:
    if live.weather_at is None:
        return True
    return now - live.weather_at >= dt.timedelta(minutes=max(1, cfg.schedule.weather_minutes))


def clock_tick(cfg: Config, display, live: LiveFrame, now: dt.datetime | None = None,
               full: bool = False) -> None:
    """1분마다: 필요하면 날씨를 다시 받고, 시각·기온만 바꿔 부분 갱신한다.

    full=True면 전체 갱신 (켜짐 안내 화면처럼 완전히 다른 화면에서 돌아올 때).
    """
    now = now or dt.datetime.now()
    if weather_due(cfg, live, now):
        refresh_weather(cfg, live, now)
    frame = compose(cfg, live.base, live.weather, now)
    if full:
        display.show(frame)
    else:
        display.show_partial(frame)


def next_minute(now: dt.datetime) -> dt.datetime:
    return now.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)


def load_live_frame(cfg: Config) -> LiveFrame:
    """재시작했을 때 지난번 그림으로 시계를 바로 이어 가기 위해 저장된 그림·날씨를 읽는다."""
    out = Path(cfg.output_dir)
    try:
        base = Image.open(out / "latest_base.png").convert("1")
        meta = json.loads((out / "latest_meta.json").read_text(encoding="utf-8"))
        weather = WeatherInfo(**meta["weather"])
    except (OSError, ValueError, KeyError, TypeError):
        return LiveFrame()
    if base.size != cfg.display.canvas_size:  # 화면 회전 설정이 바뀐 경우 등
        return LiveFrame()
    image_at = dt.datetime.fromtimestamp((out / "latest_base.png").stat().st_mtime)
    # weather_at=None -> 첫 틱에서 바로 새로 조회
    return LiveFrame(base=base, weather=weather, image_at=image_at)


# 버튼을 연달아 눌러 켜짐/꺼짐이 오가는 것을 막는 최소 간격(초)
TOGGLE_GUARD_S = 2.0


class FrameRunner:
    """반복 모드의 상태: 그림 주기, 매분 시계, 전원(켜짐/꺼짐)."""

    def __init__(self, cfg: Config, display, history: RunHistory, start_now: bool,
                 power_on: bool = True, now: dt.datetime | None = None):
        self.cfg, self.display, self.history = cfg, display, history
        self.clock = cfg.schedule.clock
        self.live = load_live_frame(cfg) if self.clock else LiveFrame()
        now = now or dt.datetime.now()
        self.next_image = now if start_now else next_run_time(now, cfg.schedule)
        self.power_on = power_on
        self.full_next = False       # 다음 시계 갱신을 전체 갱신으로 (안내 화면 다음)
        self.last_toggle: dt.datetime | None = None

    # --- 전원 ---------------------------------------------------------------
    def _screen(self, on: bool, now: dt.datetime, reason: str = "button"):
        return power_screen(on, now, self.cfg.display.canvas_size,
                            self.cfg.imaging.font_path, reason)

    def boot(self, now: dt.datetime) -> None:
        """시작할 때 현재 상태를 화면으로 알린다 (버튼을 쓸 때만)."""
        if not self.cfg.power.button:
            return
        if self.power_on:
            self.display.show(self._screen(True, now))
            self.full_next = True
            log.info("액자 켜짐")
        else:
            self.display.show(self._screen(False, now))
            log.info("액자 꺼짐 상태로 시작 — 버튼을 누르면 켜집니다")

    def toggle(self, now: dt.datetime) -> bool:
        if self.last_toggle and (now - self.last_toggle).total_seconds() < TOGGLE_GUARD_S:
            return False
        self.last_toggle = now
        if self.power_on:
            self.turn_off(now)
        else:
            self.turn_on(now)
        return True

    def turn_off(self, now: dt.datetime) -> None:
        self.power_on = False
        save_power_state(self.cfg, False, now)
        self.display.show(self._screen(False, now))
        log.info("버튼: 액자 끔")

    def turn_on(self, now: dt.datetime) -> None:
        self.power_on = True
        save_power_state(self.cfg, True, now)
        self.display.show(self._screen(True, now))
        log.info("버튼: 액자 켬")
        interval = dt.timedelta(minutes=max(1, self.cfg.schedule.interval_minutes))
        fresh = (self.live.ready and self.live.image_at is not None
                 and now - self.live.image_at < interval)
        if fresh or in_quiet_hours(now, self.cfg.schedule.quiet_hours):
            # 최근 그림이 있거나 야간 휴식 시간: API를 다시 부르지 않고 보관한 그림으로 시계부터
            self.full_next = True
            self.next_image = next_run_time(now, self.cfg.schedule)
        else:
            self.next_image = now  # 꺼져 있던 사이 그림이 오래됐으면 바로 새로 그림

    def shutdown(self, now: dt.datetime) -> None:
        """프로그램·라즈베리파이 종료: 멈춘 시계가 남지 않도록 '꺼짐' 화면을 띄운다.

        버튼으로 끈 것이 아니므로 상태는 저장하지 않는다 (다음 부팅 때 다시 켜짐).
        """
        if self.power_on and self.cfg.power.exit_screen:
            try:
                self.display.show(self._screen(False, now, reason="system"))
            except Exception:
                log.exception("종료 화면 표시 실패")

    # --- 한 번의 작업 --------------------------------------------------------
    def step(self, now: dt.datetime) -> dt.datetime | None:
        """지금 할 일을 하고, 다음에 깨어날 시각을 돌려준다 (꺼져 있으면 None: 버튼만 기다림)."""
        if not self.power_on:
            return None
        if now >= self.next_image:
            try:
                run_once(self.cfg, self.display, self.history, self.live)
                self.full_next = False
                self.next_image = next_run_time(dt.datetime.now(), self.cfg.schedule)
            except Exception:  # 네트워크 오류 등이 나도 액자는 계속 돌아가야 함
                log.exception("그림 갱신 실패 — 이전 그림을 유지하고 다시 시도")
                self.next_image = next_after_failure(dt.datetime.now(), self.cfg.schedule)
            log.info("다음 그림: %s", self.next_image.strftime("%m/%d %H:%M"))
        elif self.clock and self.live.ready:
            try:
                clock_tick(self.cfg, self.display, self.live, now, full=self.full_next)
                self.full_next = False
            except Exception:
                log.exception("시계 갱신 실패 — 다음 분에 다시 시도")

        if self.clock and self.live.ready:
            return min(next_minute(dt.datetime.now()), self.next_image)
        return self.next_image


def run_forever(cfg: Config, display, history: RunHistory, start_now: bool) -> None:
    """그림은 interval마다 전체 갱신, 그 사이에는 매분 시계 부분 갱신, 버튼으로 켜고 끄기."""
    pressed = threading.Event()
    button = start_button(cfg.power, pressed)
    runner = FrameRunner(cfg, display, history, start_now,
                         power_on=load_power_state(cfg) if button else True)
    if not start_now:
        log.info("첫 그림 예정: %s", runner.next_image.strftime("%m/%d %H:%M"))
    if runner.clock and runner.live.ready:
        log.info("저장된 그림으로 시계를 먼저 시작합니다")
    try:
        runner.boot(dt.datetime.now())
        pressed.clear()  # 시작 화면을 그리는 동안 눌린 것은 무시
        while True:
            if pressed.is_set():
                pressed.clear()
                runner.toggle(dt.datetime.now())
                pressed.clear()  # 화면을 바꾸는 몇 초 동안 또 눌린 것은 무시
                continue
            wait_until(runner.step(dt.datetime.now()), pressed)
    except (SystemExit, KeyboardInterrupt):
        runner.shutdown(dt.datetime.now())
        raise
    finally:
        if button:
            button.close()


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
    parser.add_argument("--no-clock", action="store_true",
                        help="매분 시계·기온 갱신 없이 그림 주기에만 화면 갱신")
    parser.add_argument("--no-button", action="store_true", help="설정과 관계없이 전원 버튼 끄기")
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
    if args.no_clock:
        cfg.schedule.clock = False
    if args.no_button:
        cfg.power.button = False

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

        log.info("반복 모드 시작: 그림 %d분 주기, 시계 %s, 휴식 시간 %s",
                 cfg.schedule.interval_minutes,
                 f"1분마다 (날씨 {cfg.schedule.weather_minutes}분마다)" if cfg.schedule.clock else "끔",
                 cfg.schedule.quiet_hours)
        start_now = args.now and not in_quiet_hours(dt.datetime.now(), cfg.schedule.quiet_hours)
        try:
            run_forever(cfg, display, history, start_now)
        except KeyboardInterrupt:  # Ctrl+C: 종료 화면은 run_forever에서 이미 표시
            log.info("종료")


if __name__ == "__main__":
    main()
