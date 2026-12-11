import datetime as dt
import json
import random

from PIL import Image

from aiframe.config import Config
from aiframe.display.mock import MockDisplay
from aiframe.history import RunHistory
from aiframe.main import run_once
from aiframe.prompt import LANDSCAPES, build_prompt, pick_scene
from aiframe.sun import KST, sun_times
from aiframe.weather import WeatherInfo, _find_station_row, time_of_day


def _w(cond="clear", tod="afternoon", temp=10.0):
    return WeatherInfo(cond, "맑음", temp, 50, tod, "수원")


# --- 일출·일몰 / 시간대 ------------------------------------------------------

def test_sun_times_suwon_december():
    sunrise, sunset = sun_times(dt.date(2026, 12, 2))  # 수원 기본 좌표
    # 실제 값: 일출 07:28, 일몰 17:14 전후
    assert dt.time(7, 20) < sunrise.time() < dt.time(7, 35)
    assert dt.time(17, 5) < sunset.time() < dt.time(17, 25)
    assert sunrise.utcoffset() == dt.timedelta(hours=9)


def test_time_of_day_uses_sun_times_in_winter():
    sunrise, sunset = sun_times(dt.date(2026, 12, 2))
    # 겨울 18:30은 시계상으론 '저녁'이지만 해가 진 지 1시간이 넘었으므로 밤
    assert time_of_day(dt.datetime(2026, 12, 2, 18, 30, tzinfo=KST), sunrise, sunset) == "night"
    assert time_of_day(dt.datetime(2026, 12, 2, 7, 40, tzinfo=KST), sunrise, sunset) == "dawn"
    assert time_of_day(dt.datetime(2026, 12, 2, 16, 40, tzinfo=KST), sunrise, sunset) == "evening"
    assert time_of_day(dt.datetime(2026, 12, 2, 10, 0), sunrise, sunset) == "morning"  # naive 허용


# --- 기상청 응답 파싱 ---------------------------------------------------------

def test_find_station_row_skips_comments():
    from aiframe.weather import KMA_FIELDS
    values = ["-9"] * len(KMA_FIELDS)
    values[0], values[1] = "202612021300", "119"
    values[KMA_FIELDS.index("TA")] = "-3.2"
    text = "#START7777\n# YYMMDDHHMI STN ...\n" + " ".join(values) + "\n#7777END\n"
    row = _find_station_row(text, 119)
    assert row["TA"] == "-3.2"


# --- 프롬프트 ---------------------------------------------------------------

def test_prompt_adds_season_and_skips_it_when_snowing():
    winter = dt.datetime(2026, 12, 2, 14)
    prompt, _ = build_prompt(_w("clear"), random.Random(0), now=winter)
    assert "winter" in prompt
    prompt, _ = build_prompt(_w("snow"), random.Random(0), now=winter)
    assert "leafless" not in prompt and "snow" in prompt


def test_prompt_extreme_temperature_phrase():
    prompt, _ = build_prompt(_w(temp=-8), random.Random(0), now=dt.datetime(2026, 1, 10))
    assert "frost" in prompt


def test_pick_scene_avoids_recent():
    recent = LANDSCAPES[:-1]
    for seed in range(20):
        assert pick_scene(random.Random(seed), recent) == LANDSCAPES[-1]
    assert pick_scene(random.Random(0), LANDSCAPES) in LANDSCAPES  # 전부 최근이어도 동작


# --- 실행 기록 / 전체 파이프라인 -----------------------------------------------

def test_history_prunes_old_records(tmp_path):
    h = RunHistory(tmp_path, limit=3)
    frame = Image.new("1", (8, 8), 1)
    for i in range(5):
        h.append({"id": f"r{i}", "ok": True, "scene": f"s{i}"}, frame)
    recs = h.records()
    assert [r["id"] for r in recs] == ["r2", "r3", "r4"]
    assert not (tmp_path / "history" / "r0.png").exists()
    assert (tmp_path / "history" / "r4.png").exists()
    assert h.recent_scenes(2) == ["s3", "s4"]


def test_run_once_mock_pipeline_writes_history(tmp_path):
    cfg = Config()
    cfg.output_dir = str(tmp_path)
    cfg.weather.provider = cfg.image_gen.provider = cfg.display.driver = "mock"
    cfg.imaging.font_path = ""
    history = RunHistory(tmp_path)
    record = run_once(cfg, MockDisplay(cfg.display, str(tmp_path)), history)

    assert record["ok"] is True
    assert set(record["timings_ms"]) == {"weather", "image_gen", "imaging", "display"}
    saved = json.loads((tmp_path / "history.jsonl").read_text(encoding="utf-8").strip())
    assert saved["scene"] == record["scene"]
    assert Image.open(tmp_path / saved["frame"]).size == (400, 300)


# --- 최신 정시 관측 우선 조회 ---------------------------------------------------

def _kma_text(tm, ta="5.9"):
    from aiframe.weather import KMA_FIELDS
    values = ["-9"] * len(KMA_FIELDS)
    values[0], values[1] = tm, "119"
    values[KMA_FIELDS.index("TA")] = ta
    return "#START7777\n" + " ".join(values) + "\n#7777END\n"


class _Resp:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


def _fake_kma(monkeypatch, available):
    """available: {tm: 응답 본문}. 없는 시각은 주석만 있는 빈 응답."""
    from aiframe import weather
    calls = []

    def fake_get(url, params, timeout):
        calls.append(params["tm"])
        return _Resp(available.get(params["tm"], "#START7777\n#7777END\n"))

    monkeypatch.setattr(weather.requests, "get", fake_get)
    return calls


def test_latest_row_prefers_current_hour(monkeypatch):
    from aiframe.config import WeatherConfig
    from aiframe.weather import _latest_row
    calls = _fake_kma(monkeypatch, {"202612111600": _kma_text("202612111600"),
                                    "202612111500": _kma_text("202612111500", "6.1")})
    row = _latest_row(WeatherConfig(api_key="x"), dt.datetime(2026, 12, 11, 16, 37, tzinfo=KST))
    assert row["TM"] == "202612111600" and calls == ["202612111600"]


def test_latest_row_falls_back_to_previous_hour(monkeypatch):
    from aiframe.config import WeatherConfig
    from aiframe.weather import _latest_row
    calls = _fake_kma(monkeypatch, {"202612111500": _kma_text("202612111500", "6.1")})
    row = _latest_row(WeatherConfig(api_key="x"), dt.datetime(2026, 12, 11, 16, 0, tzinfo=KST))
    assert row["TM"] == "202612111500" and calls == ["202612111600", "202612111500"]
