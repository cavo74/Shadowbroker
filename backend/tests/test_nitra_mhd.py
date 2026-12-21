"""MHD Nitra: CIS timetable PDFs read back into trips and a GTFS feed."""

import zlib
from datetime import date, datetime

from services.fetchers import ba_transit as bt
from services.fetchers import nitra_mhd as nm

# ---------------------------------------------------------------------------
# A small PDF laid out like the operator's (ComponentOne, CIS): every cell a
# clipped text run, Identity-H fonts with ToUnicode maps, pictograms in a
# separate "TimeTable" font, and hours and minutes as separate runs.
# ---------------------------------------------------------------------------


def _esc(raw: bytes) -> bytes:
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _pdf(cells: list[tuple[float, float, str, bool, float]]) -> bytes:
    chars = sorted({c for _, _, text, _, _ in cells for c in text})
    cmap = (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        f"{len(chars)} beginbfchar\n"
        + "".join(f"<{ord(c):04X}> <{ord(c):04X}>\n" for c in chars)
        + "endbfchar\nendcmap\n"
    ).encode()
    content = bytearray()
    for cx, y, text, symbol, size in cells:
        w = 4.0 * len(text)
        x = cx - w / 2
        font = "F2" if symbol else "F1"
        raw = b"".join(ord(c).to_bytes(2, "big") for c in text)
        content += (
            f"q {x:.2f} {y:.2f} {w:.2f} 7 re W n\nBT {x:.2f} {y + 1:.2f} Td /{font} {size} Tf\n".encode()
            + b"[(" + _esc(raw) + b")] TJ\nET\nQ\n"
        )
    objs: dict[int, bytes] = {}

    def stream(data: bytes) -> bytes:
        z = zlib.compress(data)
        return b"<<\r\n/Filter /FlateDecode\r\n/Length %d\r\n>>\r\nstream\r\n" % len(z) + z + b"\r\nendstream"

    objs[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[2] = b"<< /Type /Pages /Count 1 /Kids [3 0 R ] >>"
    objs[3] = b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources 5 0 R >>"
    objs[4] = stream(bytes(content))
    objs[5] = b"<< /ProcSet [/PDF/Text] /Font << /F1 6 0 R /F2 7 0 R >> >>"
    objs[6] = b"<< /Type /Font /Subtype /Type0 /BaseFont /AAAAAA+Arial /Encoding /Identity-H /ToUnicode 8 0 R >>"
    objs[7] = (
        b"<< /Type /Font /Subtype /Type0 /BaseFont /AAAAAA+TimeTable#5Fnove#5FSK"
        b" /Encoding /Identity-H /ToUnicode 8 0 R >>"
    )
    objs[8] = stream(cmap)
    out = bytearray(b"%PDF-1.3\r\n")
    for n in sorted(objs):
        out += b"%d 0 obj\r\n" % n + objs[n] + b"\r\nendobj\r\n"
    out += b"trailer\r\n<< /Root 1 0 R >>\r\n%%EOF\r\n"
    return bytes(out)


COLS = {"3": 165.0, "51": 186.0, "303": 207.0}


def _times(y: float, values: dict[str, str]) -> list[tuple[float, float, str, bool, float]]:
    out = []
    for trip, value in values.items():
        cx = COLS[trip]
        if value in ("K", "|"):
            out.append((cx, y, value, True, 6.5))
        else:
            out += [(cx - 4, y, value[:2], False, 5.4), (cx + 4.5, y, value[2:], False, 5.4)]
    return out


def _stop(y: float, name: str, values: dict[str, str], kind: str = "") -> list[tuple[float, float, str, bool, float]]:
    row = [(35.0, y, "D", True, 6.5), (38.0 + 2 * len(name), y, name, False, 5.4)]
    if kind:
        row.append((148.0, y, kind, False, 5.4))
    return row + _times(y, values)


def _timetable_pdf() -> bytes:
    cells = [
        (70.0, 538.0, "6", False, 28.4),
        (277.0, 545.0, "CHRENOVÁ, Gorazdova - KLOKOČINA, Edisonova", False, 14.2),
        (655.0, 546.0, "Platí od 14.12.2025", False, 10.8),
        (745.0, 546.0, "do 12.12.2026", False, 10.8),
        (150.0, 526.0, "Prepravu zabezpečuje:", False, 7.1),
        (300.0, 526.0, "TD Transport s. r. o., Nitra, Štefánikova trieda 50", False, 7.1),
        (88.0, 500.0, "Zoznam zastávok", False, 5.4),
        (400.0, 500.0, "PRACOVNÉ DNI", False, 5.4),
    ]
    cells += [(cx, 492.0, trip, False, 5.4) for trip, cx in COLS.items()]
    cells += [(COLS["3"], 484.0, "X", True, 6.5), (COLS["51"], 484.0, "X", True, 6.5)]
    cells += [(COLS["303"] - 3, 484.0, "6", True, 6.5), (COLS["303"] + 3, 484.0, "+", True, 6.5)]
    cells += [(COLS["3"], 476.0, "fc", True, 6.5), (COLS["51"], 476.0, "ba", True, 6.5), (COLS["303"], 476.0, "fd", True, 6.5)]
    cells += _stop(468.0, "Gorazdova", {"3": "0505", "303": "2350"}, "odch")
    cells += _stop(460.0, "Železničná zastávka Mlynárce", {"3": "K", "51": "0744", "303": "K"})
    cells += _stop(452.0, "Nitra, Poliklinika Klokočina", {"3": "0527", "51": "0748", "303": "2358"})
    cells += [(70.0, 444.0, "32 zo smeru Gorazdova", False, 5.4), (148.0, 444.0, "prích", False, 5.4)]
    cells += _times(444.0, {"3": "0530"})
    cells += _stop(436.0, "Edisonova", {"3": "0535", "51": "0756", "303": "0006"}, "prích")
    cells += [
        (47.0, 300.0, "fc", True, 6.5), (140.0, 300.0, "nepremáva od 29.12. do 2.1.", False, 5.4),
        (308.0, 300.0, "ba", True, 6.5), (420.0, 300.0, "nepremáva od 22.12. do 7.1., od 1.7. do 31.8.", False, 5.4),
        (47.0, 292.0, "fd", True, 6.5), (160.0, 292.0, "premáva tiež 29.12.,30.12., nepremáva 24.12.", False, 5.4),
        (308.0, 292.0, "X", True, 6.5), (380.0, 292.0, "premáva v pracovné dni", False, 5.4),
        (47.0, 284.0, "D", True, 6.5), (160.0, 284.0, "zastávka je len na znamenie alebo požiadanie", False, 5.4),
    ]
    return _pdf(cells)


def _hm(trip: nm.TimetableTrip) -> list[tuple[str, str]]:
    return [(name, f"{arr // 3600:02d}:{arr % 3600 // 60:02d}") for name, arr, _ in trip.stops]


def test_pdf_text_runs_decode_identity_fonts_and_pictograms():
    runs = nm.pdf_pages(_timetable_pdf())[0]
    texts = {r.text for r in runs}
    assert "Železničná zastávka Mlynárce" in texts  # through the ToUnicode map
    assert next(r for r in runs if r.text == "fc").symbol
    assert not next(r for r in runs if r.text == "Edisonova").symbol


def test_parse_timetable_trips_days_and_notes():
    tt = nm.parse_timetable(_timetable_pdf(), "x")
    assert tt.line == "6"
    assert (tt.valid_from, tt.valid_to) == (date(2025, 12, 14), date(2026, 12, 12))
    assert tt.operator.startswith("TD Transport")
    trips = {t.number: t for t in tt.trips}
    assert set(trips) == {"3", "51", "303"}
    # the "32 zo smeru" connection row and the K (other route) cells are no stops
    assert _hm(trips["3"]) == [("Gorazdova", "05:05"), ("Nitra, Poliklinika Klokočina", "05:27"), ("Edisonova", "05:35")]
    assert _hm(trips["51"])[0] == ("Železničná zastávka Mlynárce", "07:44")
    assert trips["303"].stops[-1][1] == 24 * 3600 + 6 * 60  # past midnight
    assert (trips["3"].days, trips["3"].notes) == ("X", ["fc"])
    assert trips["303"].days == "6+"
    assert tt.notes["fc"] == "nepremáva od 29.12. do 2.1."
    assert tt.notes["fd"] == "premáva tiež 29.12.,30.12., nepremáva 24.12."


def test_service_days_follow_day_codes_holidays_and_footnotes():
    tt = nm.parse_timetable(_timetable_pdf(), "x")
    trips = {t.number: nm.service_days(t, tt) for t in tt.trips}
    assert date(2026, 12, 2) in trips["3"]  # a Wednesday
    assert date(2025, 12, 30) not in trips["3"]  # fc: not 29.12.-2.1.
    assert date(2026, 1, 6) not in trips["3"]  # Epiphany, a day off
    assert date(2026, 4, 6) not in trips["3"]  # Easter Monday
    assert date(2026, 7, 15) not in trips["51"]  # ba: summer holidays
    assert date(2026, 9, 1) in trips["51"]  # no longer a day off since 2025
    assert date(2026, 12, 5) in trips["303"]  # Saturday
    assert date(2026, 12, 2) not in trips["303"]
    assert date(2025, 12, 30) in trips["303"]  # fd: also 30.12.
    assert date(2025, 12, 24) not in trips["303"]  # fd: not 24.12. (a day off, so "+")
    assert date(2026, 1, 6) in trips["303"]


def test_service_days_premava_only_and_within():
    tt = nm.Timetable("9", date(2025, 12, 14), date(2026, 12, 12), "TD", notes={
        "da": "premáva len 31.12.",
        "fb": "premáva od 22.12. do 23.12., od 5.1. do 7.1.,2.2.",
    })
    only = nm.TimetableTrip("401", "", ["da"], [])
    assert nm.service_days(only, tt) == {date(2025, 12, 31)}
    within = nm.TimetableTrip("13", "X", ["fb"], [])
    assert nm.service_days(within, tt) == {
        date(2025, 12, 22), date(2025, 12, 23), date(2026, 1, 5), date(2026, 1, 7), date(2026, 2, 2),
    }  # 6.1. is a holiday


def test_side_by_side_tables_split_into_bands():
    def run(x, y, text):
        return nm.TextRun(x, y, 4.0 * len(text), 7, 5.4, text, False)

    runs = [
        run(67, 500, "Zoznam zastávok"), run(444, 500, "Zoznam zastávok"),
        run(38, 468, "Murániho"), run(330, 468, "0508"),
        run(415, 468, "Bizetova"), run(560, 468, "1407"),
        run(70, 300, "nepremáva od 29.12. do 2.1."),
    ]
    left, right = nm._bands(runs)
    assert {r.text for r in left} == {"Zoznam zastávok", "Murániho", "0508", "nepremáva od 29.12. do 2.1."}
    assert {r.text for r in right} == {"Zoznam zastávok", "Bizetova", "1407"}


def test_holidays_and_easter():
    assert nm._easter(2026) == date(2026, 4, 5)
    h = nm.holidays(2026)
    assert {date(2026, 4, 3), date(2026, 4, 6), date(2026, 12, 24)} <= h
    assert date(2026, 11, 17) not in h and date(2024, 11, 17) in nm.holidays(2024)


def test_pdf_urls_skip_archived_editions():
    html = (
        '<a href="http://nitra.transdev.sk/wp-content/uploads/2025/12/01.pdf">1</a>'
        '<a href="https://nitra.transdev.sk/wp-content/uploads/2026/07/35.pdf">35</a>'
        '<a href="http://nitra.transdev.sk/wp-content/uploads/2023/03/000010.pdf">old</a>'
        '<a href="https://nitra.transdev.sk/wp-content/uploads/2024/09/Linky-MHD-10-12-2023.pdf">scheme</a>'
    )
    assert nm.pdf_urls(html) == [
        ("1", "https://nitra.transdev.sk/wp-content/uploads/2025/12/01.pdf"),
        ("35", "https://nitra.transdev.sk/wp-content/uploads/2026/07/35.pdf"),
    ]


def test_gtfs_loads_as_a_city_feed_with_osm_stops(monkeypatch):
    from services.fetchers.sk_bus_stops import Index

    idx = Index(
        [
            ["Gorazdova", 48.3210, 18.1150],
            ["Železničná zastávka Mlynárce", 48.3180, 18.0560],
            ["Poliklinika Klokočina", 48.3120, 18.0610],
            ["Edisonova", 48.3060, 18.0530],
            ["Edisonova", 48.7000, 19.1000],  # same name in another town
        ],
        [["Nitra", 48.3076, 18.0845]],
    )
    monkeypatch.setattr("services.fetchers.sk_bus_stops.get_index", lambda: idx)
    tt = nm.parse_timetable(_timetable_pdf(), "6")
    blob = nm.build_gtfs([tt])
    feed = bt.parse_feed("nitra-mhd", "MHD Nitra", blob, date(2026, 12, 2))
    assert bt.feed_category("nitra-mhd") == "mhd"
    assert sorted(feed.names) == ["Edisonova", "Gorazdova", "Poliklinika Klokočina", "Železničná zastávka Mlynárce"]
    i = feed.names.index("Edisonova")
    assert (feed.lats[i], feed.lons[i]) == (48.3060, 18.0530)
    assert sorted(t.line for t in feed.trips) == ["6", "6"]  # 303 runs at weekends only
    monkeypatch.setitem(bt._feeds, "nitra-mhd", feed)
    now = datetime(2026, 12, 2, 7, 40, tzinfo=bt.TZ)
    deps = bt.departures(48.3180, 18.0560, "Železničná zastávka Mlynárce", now=now)
    assert [(d["time"], d["line"], d["headsign"]) for d in deps] == [("07:44", "6", "Edisonova")]


def test_village_stops_are_placed_among_that_villages_stops():
    from services.fetchers.sk_bus_stops import Index

    idx = Index(
        [
            ["Železničná stanica Nitra", 48.3050, 18.0720],
            ["Branč, železničná stanica", 48.2060, 18.1560],
            ["Lužianky, železničná stanica", 48.3350, 18.0450],
            ["CENTRUM, Mlyny", 48.3074, 18.0854],
        ],
        [["Nitra", 48.3076, 18.0845], ["Branč", 48.2100, 18.1450], ["Lužianky", 48.3380, 18.0500]],
    )
    assert nm.place_stop(idx, "Branč, železničná stanica") == (48.2060, 18.1560)
    assert nm.place_stop(idx, "Nitra, CENTRUM Mlyny") == (48.3074, 18.0854)
    assert nm.place_stop(idx, "Ivanka pri Nitre, železničná stanica") is None  # not in OSM: skipped


def test_download_caches_pdfs_and_refetches_only_new_or_stale(monkeypatch, tmp_path):
    import os
    import time
    from types import SimpleNamespace

    pdf = _timetable_pdf()
    urls = [
        "https://nitra.transdev.sk/wp-content/uploads/2025/12/06.pdf",
        "https://nitra.transdev.sk/wp-content/uploads/2025/12/07.pdf",
    ]
    calls: list[str] = []

    def fake_fetch(url, **kwargs):
        calls.append(url)
        if url == nm.LIST_URL:
            return SimpleNamespace(status_code=200, text="".join(f'<a href="{u}">x</a>' for u in urls), content=b"")
        return SimpleNamespace(status_code=200, text="", content=pdf)

    monkeypatch.setattr("services.network_utils.fetch_with_curl", fake_fetch)
    monkeypatch.setattr(nm, "_PDF_DIR", tmp_path)
    assert nm.download()[:2] == b"PK"
    assert calls[1:] == urls
    calls.clear()
    nm.download()
    assert calls == [nm.LIST_URL]  # both PDFs served from the cache
    old = time.time() - nm._PDF_MAX_AGE_S - 60
    os.utime(nm._cache_path(urls[0]), (old, old))
    urls[1] = "https://nitra.transdev.sk/wp-content/uploads/2026/12/07.pdf"  # a new edition
    calls.clear()
    nm.download()
    assert sorted(calls[1:]) == sorted(urls)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2025_12_06.pdf", "2026_12_07.pdf"]
