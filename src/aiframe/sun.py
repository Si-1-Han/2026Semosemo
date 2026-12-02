"""일출·일몰 시각 계산 모듈.

기상청 ASOS 시간자료에는 일출/일몰 시각이 없으므로, NOAA의 근사식
(General Solar Position Calculations)으로 좌표와 날짜만 가지고 계산한다.
오차는 수 분 이내라서 '새벽/저녁/밤' 시간대 판정에는 충분하다.

담당: 한시원
"""
from __future__ import annotations

import datetime as dt
import math

KST = dt.timezone(dt.timedelta(hours=9))

# 좌표가 설정되지 않았을 때 쓰는 기본값: 수원 ASOS(119) 관측소
DEFAULT_LAT = 37.2723
DEFAULT_LON = 126.9853

# 대기 굴절과 태양 반지름을 반영한 일출/일몰 기준 천정각
_ZENITH_DEG = 90.833


def sun_times(date: dt.date, lat: float | None = None, lon: float | None = None,
              tz: dt.tzinfo = KST) -> tuple[dt.datetime, dt.datetime] | None:
    """(일출, 일몰)을 tz 기준 aware datetime으로 반환한다.

    백야/극야처럼 해가 뜨거나 지지 않는 날은 None.
    """
    lat = DEFAULT_LAT if lat is None else float(lat)
    lon = DEFAULT_LON if lon is None else float(lon)

    day_of_year = date.timetuple().tm_yday
    gamma = 2 * math.pi / 365 * (day_of_year - 1)  # 정오 기준 연중 각도(rad)

    # 균시차(분)와 태양 적위(rad)
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma)
    )

    lat_rad = math.radians(lat)
    cos_ha = (math.cos(math.radians(_ZENITH_DEG)) / (math.cos(lat_rad) * math.cos(decl))
              - math.tan(lat_rad) * math.tan(decl))
    if not -1.0 <= cos_ha <= 1.0:
        return None
    ha_deg = math.degrees(math.acos(cos_ha))

    # UTC 자정 기준 분 단위
    sunrise_min = 720 - 4 * (lon + ha_deg) - eqtime
    sunset_min = 720 - 4 * (lon - ha_deg) - eqtime

    midnight_utc = dt.datetime(date.year, date.month, date.day, tzinfo=dt.timezone.utc)
    sunrise = (midnight_utc + dt.timedelta(minutes=sunrise_min)).astimezone(tz)
    sunset = (midnight_utc + dt.timedelta(minutes=sunset_min)).astimezone(tz)
    return sunrise, sunset
