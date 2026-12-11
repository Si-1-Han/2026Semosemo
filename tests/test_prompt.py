import random

from aiframe.prompt import LANDSCAPES, build_prompt
from aiframe.weather import WeatherInfo, condition_from_kma_code


def _w(cond="rain", tod="night"):
    return WeatherInfo(cond, "비", 10.0, 80, tod, "서울")


def test_prompt_contains_weather_time_and_style():
    prompt, scene = build_prompt(_w(), random.Random(0))
    assert scene in LANDSCAPES
    assert "rain" in prompt
    assert "night" in prompt
    assert "pen and ink" in prompt


def test_kma_weather_code_mapping():
    assert condition_from_kma_code(45) == "fog"
    assert condition_from_kma_code(55) == "drizzle"
    assert condition_from_kma_code(65) == "rain"
    assert condition_from_kma_code(75) == "snow"
    assert condition_from_kma_code(95) == "thunderstorm"
    assert condition_from_kma_code(-9, cloud_amount=1) == "clear"
    assert condition_from_kma_code(-9, cloud_amount=8) == "clouds"


def test_kma_code_00_03_uses_cloud_amount():
    # 00~03은 구름 변화 코드라 맑음이 아님 -> 운량으로 판단
    assert condition_from_kma_code(2, cloud_amount=10) == "clouds"
    assert condition_from_kma_code(0, cloud_amount=1) == "clear"
    assert condition_from_kma_code(1) == "clear"  # 운량 없으면 기존처럼 맑음


def test_kma_snow_showers_and_missing_code_with_rain():
    assert condition_from_kma_code(85) == "snow"
    assert condition_from_kma_code(86) == "snow"
    assert condition_from_kma_code(81) == "rain"
    # 코드 결측(-9)이어도 강수량이 있으면 비/눈
    assert condition_from_kma_code(-9, cloud_amount=10, rain_mm=1.5, temp_c=8) == "rain"
    assert condition_from_kma_code(-9, cloud_amount=10, rain_mm=0.5, temp_c=-2) == "snow"
    assert condition_from_kma_code(-9, cloud_amount=10, rain_mm=0.0, temp_c=8) == "clouds"
