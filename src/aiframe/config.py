"""설정 로딩 모듈.

config/config.yaml(지역, 갱신 주기, 디스플레이 등)과 .env(API 키)를 읽어
하나의 Config 객체로 묶는다.

담당: 한시원
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "config.yaml"
EXAMPLE_CONFIG_PATH = PROJECT_ROOT / "config" / "config.example.yaml"


@dataclass
class LocationConfig:
    city: str = "Suwon"
    country: str = "KR"
    lat: float | None = None
    lon: float | None = None
    label: str = "수원"  # 화면에 표시할 지역 이름


@dataclass
class WeatherConfig:
    provider: str = "kma"  # kma | mock
    station_id: int = 119  # 수원 ASOS: 군포에 가까운 ASOS 관측소
    api_key: str = ""


@dataclass
class ImageGenConfig:
    provider: str = "openai"  # openai | mock
    model: str = "gpt-image-2.5-flare"
    size: str = "1024x768"  # 4:3 = 디스플레이(400x300)와 같은 비율
    quality: str = "low"
    timeout_s: float = 120.0  # 이미지 1장 생성 대기 한도(초)
    max_retries: int = 2      # 네트워크 오류·서버 오류 시 재시도 횟수
    api_key: str = ""


@dataclass
class ImagingConfig:
    dither: str = "floyd-steinberg"  # floyd-steinberg | atkinson | threshold
    contrast: float = 1.3
    overlay: bool = True
    font_path: str = ""  # 비워 두면 내장 Pretendard 사용


@dataclass
class DisplayConfig:
    driver: str = "mock"  # epd42 | mock
    width: int = 400
    height: int = 300
    rotate: int = 0
    spi_bus: int = 0
    spi_device: int = 0
    spi_speed_hz: int = 4_000_000
    spi_mode: int = 3  # WeAct 예제 기준
    pin_rst: int = 17   # BCM 번호 (물리 11번)
    pin_dc: int = 25    # BCM 번호 (물리 22번)
    pin_busy: int = 24  # BCM 번호 (물리 18번)
    # 시계처럼 일부만 바뀔 때 쓰는 부분 갱신을 이만큼 반복하면 한 번은 전체 갱신해 잔상을 지운다.
    # 0이면 부분 갱신을 쓰지 않고 매번 전체 갱신(깜빡임)한다.
    full_refresh_every: int = 60

    @property
    def canvas_size(self) -> tuple[int, int]:
        """그림을 그릴 크기. 90/270도로 돌려 세로로 걸면 가로·세로가 바뀐다."""
        if self.rotate % 180 == 90:
            return self.height, self.width
        return self.width, self.height


@dataclass
class ScheduleConfig:
    interval_minutes: int = 60       # 갱신 주기. 시계 정각 기준으로 맞춰 실행
    retry_minutes: int = 10          # 실패 시 다음 시도까지 대기
    quiet_hours: list[int] | None = None  # [시작시, 끝시) 예: [1, 6] -> 01:00~05:59 갱신 안 함
    history_limit: int = 500         # history.jsonl / history/*.png 보관 개수
    clock: bool = True               # 그림은 interval마다, 시각·기온은 1분마다 부분 갱신
    weather_minutes: int = 10        # 시계 모드에서 기온·날씨 문구를 다시 조회하는 주기(분)


@dataclass
class PowerConfig:
    button: bool = False          # 전원 버튼(켜기/끄기) 사용. 버튼을 연결한 Pi에서만 true로
    pin: int = 27                 # 버튼 S(신호)선 BCM 번호 (물리 13번)
    active_high: bool | None = None  # 눌렀을 때 HIGH면 true, LOW면 false, null이면 시작할 때 자동 판별
    pull: str = "none"            # 모듈에 저항이 있으면 none, 맨 버튼이면 up(GND에 연결) | down(3.3V에 연결)
    exit_screen: bool = True      # 프로그램·라즈베리파이 종료 시 '꺼짐' 화면을 남김 (멈춘 시계 대신)


@dataclass
class Config:
    location: LocationConfig = field(default_factory=LocationConfig)
    weather: WeatherConfig = field(default_factory=WeatherConfig)
    image_gen: ImageGenConfig = field(default_factory=ImageGenConfig)
    imaging: ImagingConfig = field(default_factory=ImagingConfig)
    display: DisplayConfig = field(default_factory=DisplayConfig)
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    power: PowerConfig = field(default_factory=PowerConfig)
    output_dir: str = "output"

    @property
    def interval_minutes(self) -> int:  # 이전 코드 호환용
        return self.schedule.interval_minutes


def _merge(dc, values: dict | None):
    for key, value in (values or {}).items():
        if hasattr(dc, key):
            setattr(dc, key, value)
    return dc


def load_config(path: str | Path | None = None) -> Config:
    """YAML 설정과 환경 변수를 읽어 Config를 만든다."""
    load_dotenv(PROJECT_ROOT / ".env")

    if path is None:
        path = DEFAULT_CONFIG_PATH if DEFAULT_CONFIG_PATH.exists() else EXAMPLE_CONFIG_PATH
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}

    cfg = Config()
    _merge(cfg.location, raw.get("location"))
    _merge(cfg.weather, raw.get("weather"))
    _merge(cfg.image_gen, raw.get("image_gen"))
    _merge(cfg.imaging, raw.get("imaging"))
    _merge(cfg.display, raw.get("display"))
    _merge(cfg.schedule, raw.get("schedule"))
    _merge(cfg.power, raw.get("power"))
    if "interval_minutes" in raw:  # 예전 형식(최상위 interval_minutes)도 지원
        cfg.schedule.interval_minutes = raw["interval_minutes"]
    cfg.output_dir = raw.get("output_dir", cfg.output_dir)

    # API 키는 YAML이 아니라 .env에서만 읽는다 (깃에 올라가지 않도록)
    cfg.weather.api_key = os.getenv("KMA_API_KEY", "")
    cfg.image_gen.api_key = os.getenv("OPENAI_API_KEY", "")
    return cfg
