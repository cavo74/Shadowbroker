"""Airport boards from AeroDataBox (fetch mocked)."""

from datetime import datetime, timezone

import pytest

from services.fetchers import airport_boards as ab

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc).timestamp()


def _flight(number, sched, actual=None, status="Expected", place="London"):
    here = {"scheduledTime": {"utc": sched}, "terminal": "A"}
    if actual:
        here["revisedTime"] = {"utc": actual}
    return {"number": number, "status": status, "airline": {"name": "X"}, "aircraft": {"model": "A320"},
            "departure": here, "arrival": {"airport": {"name": place, "iata": "STN"}}}


@pytest.fixture
def mocked(monkeypatch):
    calls = []
    data = {"departures": [
        _flight("FR 2", "2026-12-03 12:30Z"),
        _flight("FR 1", "2026-12-03 11:40Z", "2026-12-03 12:03Z", "Departed"),
        _flight("FR 3", "2026-12-03 12:10Z", status="Canceled"),
        _flight("FR 9", "2026-12-03 20:00Z"),
    ]}

    class Resp:
        status_code = 200

        def json(self):
            return data

    def fake_get(url, **kw):
        calls.append(url)
        return Resp()

    monkeypatch.setenv("AERODATABOX_RAPIDAPI_KEY", "k")
    monkeypatch.setattr(ab.requests, "get", fake_get)
    monkeypatch.setattr(ab, "_cache", {})
    return calls


def test_board_rows_delays_summary_and_cache(mocked):
    b = ab.board("lzib", hours_ahead=4, now=NOW)
    deps = b["departures"]
    assert [d["flight"] for d in deps] == ["FR 1", "FR 3", "FR 2"]  # sorted, 20:00Z beyond 4 h
    assert (deps[0]["scheduled"], deps[0]["expected"], deps[0]["delay_min"]) == ("12:40", "13:03", 23)
    assert b["departures_summary"] == {"flights": 3, "canceled": 1, "late_15_plus": 1, "avg_delay_min_now": 23}
    ab.board("LZIB", now=NOW)
    assert len(mocked) == 1  # second call served from cache


def test_board_rejects_bad_code_and_missing_key(mocked, monkeypatch):
    with pytest.raises(ab.BoardError):
        ab.board("LZ;B")
    monkeypatch.delenv("AERODATABOX_RAPIDAPI_KEY")
    with pytest.raises(ab.BoardError, match="not configured"):
        ab.board("LZIB")
