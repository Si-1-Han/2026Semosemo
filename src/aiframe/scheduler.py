"""갱신 스케줄러.

단순히 `sleep(interval)`을 반복하면 실행 시간만큼 시각이 계속 밀린다
(예: 10:00 -> 11:01 -> 12:02 ...). 여기서는 자정 기준 interval 배수 시각
(60분이면 매 정각, 30분이면 :00/:30)에 맞춰 실행하고,
야간 휴식 시간(quiet_hours)에는 갱신을 건너뛴다.
E-Paper는 전원이 없어도 마지막 그림이 유지되므로 쉬는 동안에도 액자는 그대로다.

담당: 한시원
"""
from __future__ import annotations

import datetime as dt
import math
import threading
import time
from collections.abc import Callable

from .config import ScheduleConfig


def in_quiet_hours(t: dt.datetime, quiet_hours: list[int] | None) -> bool:
    """quiet_hours=[start, end) 시(hour) 범위 안인지. 자정을 넘는 범위(예: [23, 6])도 지원."""
    if not quiet_hours:
        return False
    start, end = int(quiet_hours[0]) % 24, int(quiet_hours[1]) % 24
    if start == end:
        return False
    h = t.hour
    return start <= h < end if start < end else (h >= start or h < end)


def next_slot(now: dt.datetime, interval_minutes: int) -> dt.datetime:
    """now 이후(now 제외) 첫 번째 interval 배수 시각."""
    interval = max(1, int(interval_minutes))
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elapsed = (now - midnight).total_seconds() / 60
    k = math.floor(elapsed / interval) + 1
    return midnight + dt.timedelta(minutes=k * interval)


def next_run_time(now: dt.datetime, cfg: ScheduleConfig) -> dt.datetime:
    """휴식 시간을 건너뛴 다음 실행 시각."""
    t = next_slot(now, cfg.interval_minutes)
    for _ in range(24 * 60):  # 휴식 시간이 하루 전체여도 무한 루프 방지
        if not in_quiet_hours(t, cfg.quiet_hours):
            return t
        t = next_slot(t, cfg.interval_minutes)
    return t


def next_after_failure(now: dt.datetime, cfg: ScheduleConfig) -> dt.datetime:
    """실패했을 때: retry_minutes 뒤 재시도. 단, 다음 정규 시각이 더 빠르면 그때 실행."""
    retry_at = now + dt.timedelta(minutes=max(1, cfg.retry_minutes))
    regular = next_run_time(now, cfg)
    if retry_at >= regular or in_quiet_hours(retry_at, cfg.quiet_hours):
        return regular
    return retry_at


def sleep_until(target: dt.datetime, now_fn: Callable[[], dt.datetime] = dt.datetime.now,
                max_chunk_s: float = 60.0) -> None:
    """target 시각까지 대기. 짧게 나눠 자서 시스템 시계 보정(NTP)에도 정확히 깬다."""
    while True:
        remaining = (target - now_fn()).total_seconds()
        if remaining <= 0:
            return
        time.sleep(min(remaining, max_chunk_s))


def wait_until(target: dt.datetime | None, event: threading.Event,
               now_fn: Callable[[], dt.datetime] = dt.datetime.now,
               max_chunk_s: float = 60.0) -> bool:
    """target 시각까지 기다리되, 그 전에 event(버튼 눌림)가 오면 바로 깬다.

    target이 None이면 event가 올 때까지 기다린다 (액자가 꺼져 있을 때).
    event 때문에 깼으면 True.
    """
    while True:
        if target is None:
            timeout = max_chunk_s
        else:
            timeout = (target - now_fn()).total_seconds()
            if timeout <= 0:
                return False
        if event.wait(min(timeout, max_chunk_s)):
            return True
