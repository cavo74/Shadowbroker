"""Weather for the phone app: trimming Open-Meteo's answer."""

from services.app_weather import parse_forecast


def test_parse_forecast_starts_hours_at_now_and_names_weather():
    data = {
        "current": {"time": "2026-12-05T10:15", "temperature_2m": 3.2, "weather_code": 61, "is_day": 1},
        "hourly": {
            "time": [f"2026-12-05T{h:02d}:00" for h in range(24)],
            "temperature_2m": list(range(24)),
            "precipitation_probability": [10] * 24,
            "weather_code": [3] * 24,
        },
        "daily": {"time": ["2026-12-05", "2026-12-06", "2026-12-07"], "weather_code": [61, 0, 71],
                  "temperature_2m_max": [5, 6, 1], "temperature_2m_min": [0, -1, -4], "precipitation_sum": [3, 0, 2]},
    }
    got = parse_forecast(data)
    assert got["summary"] == "slabý dážď"
    assert got["hours"][0]["time"] == "10:00" and len(got["hours"]) == 12
    assert [d["summary"] for d in got["days"]] == ["slabý dážď", "jasno", "slabé sneženie"]
