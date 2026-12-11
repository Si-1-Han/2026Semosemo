"""기상청 ASOS 시간자료 API 연동 모듈.

기상청 API허브 관측자료를 프롬프트용 WeatherInfo로 정리한다.

담당: 한시원
"""
from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass

import requests

from .config import LocationConfig, WeatherConfig
from .sun import KST, sun_times

log = logging.getLogger("aiframe")

KMA_URL = "https://apihub.kma.go.kr/api/typ01/url/kma_sfctm2.php"
KMA_FIELDS = (
    "TM STN WD WS GST_WD GST_WS GST_TM PA PS PT PR TA TD HM PV RN RN_DAY "
    "RN_JUN RN_INT SD_HR3 SD_DAY SD_TOT WC WP WW CA_TOT CA_MID CH_MIN CT "
    "CT_TOP CT_MID CT_LOW VS SS SI ST_GD TS TE_005 TE_01 TE_02 TE_03 "
    "ST_SEA WH BF IR IX"
).split()


@dataclass
class WeatherInfo:
    condition: str      # clear | clouds | rain | drizzle | thunderstorm | snow | fog
    description: str    # API가 준 한글 설명 (예: "튼구름")
    temp_c: float
    humidity: int
    time_of_day: str    # dawn | morning | afternoon | evening | night
    location_label: str
    snow_depth_cm: float | None = None  # 쌓인 눈(cm, 기상청 SD_TOT). 결측이면 None


# 강수량만 있고 현재일기 코드가 없을 때 눈/비를 가르는 대략적인 기온 기준(°C)
SNOW_TEMP_C = 1.0


def condition_from_kma_code(code: str | int, cloud_amount: float | None = None,
                            rain_mm: float | None = None,
                            temp_c: float | None = None) -> str:
    """GTS 현재일기 코드(WMO 4677)를 프롬프트용 분류로 바꾼다.

    - 00~03은 '구름이 생기는지/흩어지는지'를 나타내는 코드라 맑음을 뜻하지 않는다.
      그래서 운량(CA_TOT, 0~10)으로 맑음/흐림을 정한다.
    - 85~86은 눈 소나기이므로 snow.
    - 무인 관측소처럼 코드가 결측(-9)이면 1시간 강수량(RN)과 기온으로 비/눈을 추정한다.
    """
    try:
        value = int(code)
    except (TypeError, ValueError):
        value = -1
    if 40 <= value <= 49:
        return "fog"
    if 50 <= value <= 59:
        return "drizzle"
    if 60 <= value <= 69:
        return "rain"
    if 70 <= value <= 79:
        return "snow"
    if 80 <= value <= 99:
        if value >= 90:
            return "thunderstorm"
        return "snow" if 85 <= value <= 86 else "rain"
    if 4 <= value <= 39:
        return "clouds"
    if value < 0 and rain_mm is not None and rain_mm > 0:
        return "snow" if temp_c is not None and temp_c <= SNOW_TEMP_C else "rain"
    if cloud_amount is not None:
        return "clear" if cloud_amount <= 2 else "clouds"
    return "clear" if 0 <= value <= 3 else "clouds"


def time_of_day(now: dt.datetime, sunrise: dt.datetime | None = None,
                sunset: dt.datetime | None = None) -> str:
    """현재 시각을 일출/일몰 기준으로 시간대로 나눈다."""
    if sunrise and sunset:
        if now.tzinfo is None:  # naive 시각은 일출/일몰과 같은 시간대로 간주
            now = now.replace(tzinfo=sunrise.tzinfo)
        if now < sunrise - dt.timedelta(minutes=30) or now > sunset + dt.timedelta(minutes=60):
            return "night"
        if now < sunrise + dt.timedelta(hours=1):
            return "dawn"
        if now > sunset - dt.timedelta(hours=1):
            return "evening"
    hour = now.hour
    if hour < 5 or hour >= 21:
        return "night"
    if hour < 7:
        return "dawn"
    if hour < 12:
        return "morning"
    if hour < 17:
        return "afternoon"
    return "evening"


def fetch_weather(loc: LocationConfig, cfg: WeatherConfig, timeout: float = 10.0) -> WeatherInfo:
    if cfg.provider == "mock" or not cfg.api_key:
        return mock_weather(loc)
    if cfg.provider != "kma":
        raise ValueError(f"지원하지 않는 weather.provider: {cfg.provider}")

    now = dt.datetime.now(KST)
    row = _latest_row(cfg, now, timeout)

    def number(field: str) -> float | None:
        return _number(row, field)

    temperature = number("TA")  # _latest_row가 유효한 기온이 있는 행만 돌려준다
    humidity = number("HM")
    cloud_amount = number("CA_TOT")
    rain_mm = number("RN")
    condition = condition_from_kma_code(row["WC"], cloud_amount, rain_mm, temperature)
    description = {
        "clear": "맑음", "clouds": "흐림", "rain": "비", "drizzle": "이슬비",
        "thunderstorm": "뇌우", "snow": "눈", "fog": "안개",
    }[condition]

    return WeatherInfo(
        condition=condition,
        description=description,
        temp_c=temperature,
        humidity=int(humidity) if humidity is not None else 0,
        time_of_day=local_time_of_day(loc, now),
        location_label=loc.label,
        snow_depth_cm=number("SD_TOT"),
    )


def _number(row: dict[str, str], field: str) -> float | None:
    """관측값을 숫자로 바꾼다. 결측(-9, -99 등)이면 None."""
    try:
        value = float(row[field])
    except (KeyError, TypeError, ValueError):
        return None
    # TA는 영하 9도도 정상값이므로 -99 계열만 결측으로 본다.
    missing = {-99.0, -99.9} if field == "TA" else {-9.0, -99.0, -99.9}
    return None if value in missing else value


def _latest_row(cfg: WeatherConfig, now: dt.datetime, timeout: float = 10.0) -> dict[str, str]:
    """가장 최근 정시 관측 행을 가져온다.

    정시 자료는 정시 몇 분 뒤에 올라오므로 이번 정시를 먼저 요청하고,
    아직 없거나 기온이 결측이면 한 시간 전 자료를 쓴다.
    (예전에는 항상 직전 정시를 요청해 16:37에도 15:00 자료를 보여 줬다)
    """
    this_hour = now.astimezone(KST).replace(minute=0, second=0, microsecond=0)
    for observed_at in (this_hour, this_hour - dt.timedelta(hours=1)):
        params = {
            "tm": observed_at.strftime("%Y%m%d%H%M"),
            "stn": cfg.station_id,
            "help": 0,
            "authKey": cfg.api_key,
        }
        resp = requests.get(KMA_URL, params=params, timeout=timeout)
        resp.raise_for_status()
        try:
            row = _find_station_row(resp.text, cfg.station_id)
        except ValueError:  # 아직 올라오지 않은 시각
            continue
        if _number(row, "TA") is not None:
            log.info("기상청 관측 시각: %s", row["TM"])
            return row
    raise ValueError(f"기상청에서 관측소 {cfg.station_id}의 최근 2시간 자료를 찾지 못했습니다")


def local_time_of_day(loc: LocationConfig, now: dt.datetime | None = None) -> str:
    """설정 좌표의 일출·일몰을 계산해 시간대를 정한다."""
    now = now or dt.datetime.now(KST)
    times = sun_times(now.date(), loc.lat, loc.lon)
    if times is None:
        return time_of_day(now)
    return time_of_day(now, *times)


def _find_station_row(text: str, station_id: int) -> dict[str, str]:
    """주석 행을 건너뛰고 지정 관측소의 시간자료 행을 찾는다."""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        values = line.split()
        if len(values) < len(KMA_FIELDS) or not values[0].isdigit():
            continue
        row = dict(zip(KMA_FIELDS, values))
        if row["STN"] == str(station_id):
            return row
    raise ValueError(f"기상청 응답에서 관측소 {station_id}의 시간자료를 찾지 못했습니다")


def mock_weather(loc: LocationConfig) -> WeatherInfo:
    """API 키 없이 개발할 때 쓰는 가짜 날씨."""
    return WeatherInfo(
        condition="clear",
        description="맑음 (mock)",
        temp_c=12.0,
        humidity=45,
        time_of_day=local_time_of_day(loc),
        location_label=loc.label,
    )
