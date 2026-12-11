"""프롬프트 생성 모듈.

날씨 + 시간대 + 계절 + 무작위 풍경을 조합해 '흑백 펜화' 스타일 프롬프트를 만든다.
E-Paper는 흑백 1비트라서, 처음부터 펜화/판화 스타일로 생성해야
디더링 후에도 형태가 잘 살아난다.

담당: 한시원
"""
from __future__ import annotations

import datetime as dt
import random
from collections.abc import Iterable

from .weather import WeatherInfo

LANDSCAPES = [
    "a mountain range with a winding trail",
    "a quiet seaside with rocks and waves",
    "a small Korean hanok village",
    "a dense pine forest",
    "a calm lake with a wooden pier",
    "a city skyline seen from a hill",
    "rolling farm fields with a lone tree",
    "a narrow alley with old houses",
    "a riverside path with willow trees",
    "a lighthouse on a cliff",
]

WEATHER_PHRASES = {
    "clear": "under a clear sky with crisp sunlight and sharp shadows",
    "clouds": "under a sky full of layered clouds",
    "rain": "in steady rain, with wet ground and puddles reflecting light",
    "drizzle": "in light drizzle and soft mist",
    "thunderstorm": "during a thunderstorm with dramatic clouds and a lightning bolt",
    "snow": "covered in fresh snow while snowflakes fall",
    "fog": "wrapped in thick fog that fades distant shapes",
}

# 밤 장면은 펜화로 그리면 화면 대부분이 검게 칠해져 디더링 후 형태가 사라진다.
# 그래서 '흰 종이 위 선화'로 밤을 표현하도록 유도한다.
TIME_PHRASES = {
    "dawn": "at dawn, the sun just rising on the horizon",
    "morning": "in the bright morning",
    "afternoon": "in the afternoon",
    "evening": "at sunset with long shadows",
    "night": ("at night with a crescent moon and a few stars, "
              "drawn as line art on white paper without large solid black areas"),
}

# 북반구(한국) 기준 월 -> 계절
SEASON_BY_MONTH = {
    12: "winter", 1: "winter", 2: "winter",
    3: "spring", 4: "spring", 5: "spring",
    6: "summer", 7: "summer", 8: "summer",
    9: "autumn", 10: "autumn", 11: "autumn",
}

SEASON_PHRASES = {
    # 어떤 풍경(바다, 도시 등)과도 어울리도록 '나무가 있다면' 식으로 표현
    "winter": "in winter, cold and still, any trees leafless",
    "spring": "in spring, any trees in blossom",
    "summer": "in summer, any plants lush and dense",
    "autumn": "in autumn, with a few fallen leaves drifting",
}

STYLE = (
    "black and white pen and ink illustration, fine cross-hatching, "
    "high contrast, clean white background areas, no color, no gray wash, "
    "no text, no letters, landscape composition, 4:3 aspect ratio"
)


def season_of(date: dt.date) -> str:
    return SEASON_BY_MONTH[date.month]


def ground_phrase(weather: WeatherInfo, season: str) -> str:
    """눈이 오지 않는 날, 땅에 눈을 그릴지 실제 적설로 정한다.

    겨울 풍경이라고만 하면 모델이 쌓인 눈을 임의로 그려 넣기 쉬우므로,
    적설이 없으면(또는 적설 자료가 없으면) 눈 없는 땅을 명시한다.
    """
    depth = weather.snow_depth_cm
    if depth is not None and depth > 0:
        return "with some old snow left on the ground"
    if season == "winter":
        return "bare ground with no snow anywhere"
    return ""


def temperature_phrase(temp_c: float) -> str:
    """기온이 극단적일 때만 분위기 문구를 덧붙인다."""
    if temp_c <= -5:
        return "frost on every surface, breath-visible freezing cold"
    if temp_c >= 30:
        return "shimmering summer heat haze"
    return ""


def pick_scene(rng: random.Random, recent: Iterable[str] = ()) -> str:
    """최근에 그린 풍경은 피해서 고른다 (모두 최근이면 전체에서 고름)."""
    recent_set = set(recent)
    candidates = [s for s in LANDSCAPES if s not in recent_set] or LANDSCAPES
    return rng.choice(candidates)


def build_prompt(weather: WeatherInfo, rng: random.Random | None = None,
                 now: dt.datetime | None = None,
                 recent_scenes: Iterable[str] = ()) -> tuple[str, str]:
    """(프롬프트, 선택된 풍경)을 반환한다.

    recent_scenes: 직전 실행들에서 쓴 풍경 — 같은 그림이 연달아 나오지 않게 제외한다.
    """
    rng = rng or random.Random()
    now = now or dt.datetime.now()
    scene = pick_scene(rng, recent_scenes)

    season = season_of(now.date())
    parts = [scene]
    # 눈 오는 날은 날씨 문구가 이미 겨울 풍경을 만들므로 계절 문구를 생략한다.
    if weather.condition != "snow":
        parts.append(SEASON_PHRASES[season])
        ground = ground_phrase(weather, season)
        if ground:
            parts.append(ground)
    parts.append(WEATHER_PHRASES.get(weather.condition, WEATHER_PHRASES["clouds"]))
    time_phrase = TIME_PHRASES.get(weather.time_of_day, "")
    if time_phrase:
        parts.append(time_phrase)
    temp_phrase = temperature_phrase(weather.temp_c)
    if temp_phrase:
        parts.append(temp_phrase)

    prompt = f"{', '.join(parts)}. Style: {STYLE}."
    return prompt, scene
