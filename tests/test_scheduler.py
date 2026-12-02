import datetime as dt

from aiframe.config import ScheduleConfig
from aiframe.scheduler import in_quiet_hours, next_after_failure, next_run_time, next_slot


def t(hh, mm=0, day=2):
    return dt.datetime(2026, 12, day, hh, mm)


def test_next_slot_aligns_to_wall_clock():
    assert next_slot(t(10, 1), 60) == t(11, 0)
    assert next_slot(t(10, 0), 60) == t(11, 0)       # 정각 '이후'
    assert next_slot(t(10, 1), 30) == t(10, 30)
    assert next_slot(t(10, 45), 30) == t(11, 0)
    assert next_slot(t(23, 30), 60) == t(0, 0, day=3)  # 자정 넘김


def test_quiet_hours_ranges():
    assert in_quiet_hours(t(2), [1, 6])
    assert not in_quiet_hours(t(6), [1, 6])
    assert in_quiet_hours(t(23, 30), [23, 6])           # 자정을 넘는 범위
    assert in_quiet_hours(t(3), [23, 6])
    assert not in_quiet_hours(t(12), [23, 6])
    assert not in_quiet_hours(t(2), None)


def test_next_run_skips_quiet_hours():
    cfg = ScheduleConfig(interval_minutes=60, quiet_hours=[1, 6])
    assert next_run_time(t(0, 10), cfg) == t(6, 0)
    assert next_run_time(t(14, 10), cfg) == t(15, 0)


def test_failure_retries_soon_but_not_past_regular_slot():
    cfg = ScheduleConfig(interval_minutes=60, retry_minutes=10, quiet_hours=[1, 6])
    assert next_after_failure(t(14, 5), cfg) == t(14, 15)
    assert next_after_failure(t(14, 55), cfg) == t(15, 0)   # 정규 시각이 더 빠름
    assert next_after_failure(t(0, 55), cfg) == t(6, 0)     # 재시도 시각이 휴식 시간
