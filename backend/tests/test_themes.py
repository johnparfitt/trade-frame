"""Themes returns and HTTP API. yfinance is faked — no live network."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import themes
from app.services.themes import GROUPS, NAMES, extract_closes, period_returns


@pytest.fixture(autouse=True)
def _clean_theme_cache():
    themes.clear_cache()
    yield
    themes.clear_cache()


def _series(n_this_year: int) -> list[tuple[date, float]]:
    """2025-12-31 at 50, then n sessions in 2026 priced 100, 101, 102, ..."""
    bars = [(date(2025, 12, 31), 50.0)]
    start = date(2026, 1, 1)
    for i in range(n_this_year):
        bars.append((start + timedelta(days=i), 100.0 + i))
    return bars


def test_universe_is_the_four_fixed_groups():
    assert [group.id for group in GROUPS] == ["market", "sectors", "industries", "countries"]
    assert [len(group.symbols) for group in GROUPS] == [12, 10, 78, 26]
    for group in GROUPS:
        assert len(group.symbols) == len(set(group.symbols))
    assert GROUPS[0].symbols[0] == "SPY"
    assert GROUPS[2].symbols[0] == "XTL"
    assert GROUPS[2].symbols[-1] == "IPO"
    assert GROUPS[3].symbols[-1] == "KSA"


def test_period_returns_from_a_full_series():
    # 70 sessions in 2026. Last close is 169. Offsets land on 168, 164, 148, 106.
    got = period_returns(_series(70))
    assert got == {
        "today": 0.60,  # (169 - 168) / 168
        "week": 3.05,  # (169 - 164) / 164, 5 sessions
        "month": 14.19,  # (169 - 148) / 148, 21 sessions
        "three_month": 59.43,  # (169 - 106) / 106, 63 sessions
    }


def test_period_returns_sorts_and_skips_missing_anchors():
    short = [(date(2026, 1, 3), 30.0), (date(2026, 1, 1), 10.0), (date(2026, 1, 2), 20.0)]
    assert period_returns(short) == {
        "today": 50.0,
        "week": None,
        "month": None,
        "three_month": None,
    }
    assert period_returns([(date(2026, 1, 1), 0.0), (date(2026, 1, 2), 10.0)])["today"] is None
    assert period_returns([]) == {
        "today": None,
        "week": None,
        "month": None,
        "three_month": None,
    }


def test_names_cover_every_symbol():
    listed = [symbol for group in GROUPS for symbol in group.symbols]
    assert set(NAMES) == set(listed)
    assert NAMES["SPY"] == "S&P 500"
    assert NAMES["XLE"] == "Energy"
    assert NAMES["EWJ"] == "Japan"
    assert all(NAMES[symbol].strip() for symbol in listed)


def test_extract_closes_accepts_either_column_order():
    idx = pd.to_datetime(["2026-01-02", "2026-01-05"])
    by_ticker = pd.DataFrame(
        [[100.0, 50.0], [110.0, None]],
        index=idx,
        columns=pd.MultiIndex.from_tuples([("SPY", "Close"), ("QQQ", "Close")]),
    )
    got = extract_closes(by_ticker)
    assert got["SPY"] == [(date(2026, 1, 2), 100.0), (date(2026, 1, 5), 110.0)]
    assert got["QQQ"] == [(date(2026, 1, 2), 50.0)]

    by_field = pd.DataFrame(
        [[100.0], [110.0]],
        index=idx,
        columns=pd.MultiIndex.from_tuples([("Close", "IWM")]),
    )
    assert extract_closes(by_field)["IWM"] == [
        (date(2026, 1, 2), 100.0),
        (date(2026, 1, 5), 110.0),
    ]
    assert extract_closes(pd.DataFrame()) == {}


def test_board_caches_a_download_and_refresh_bypasses_it(monkeypatch):
    calls = {"n": 0}

    def fake(_symbols: list[str]) -> dict[str, list[tuple[date, float]]]:
        calls["n"] += 1
        return {"SPY": _series(70)}

    monkeypatch.setattr(themes, "_download_closes", fake)
    first = themes.get_board()
    second = themes.get_board()
    assert calls["n"] == 1
    assert second[0].rows[0].symbol == "SPY"
    assert second[0].rows[0].name == "S&P 500"
    assert second[0].rows[0].today == first[0].rows[0].today == 0.60
    assert second[0].rows[1].symbol == "QQQ"
    assert second[0].rows[1].name == "Nasdaq 100"
    assert second[0].rows[1].today is None

    themes.get_board(refresh=True)
    assert calls["n"] == 2


def test_failed_download_is_not_cached(monkeypatch):
    calls = {"n": 0}

    def boom(_symbols: list[str]) -> dict[str, list[tuple[date, float]]]:
        calls["n"] += 1
        raise RuntimeError("yahoo down")

    monkeypatch.setattr(themes, "_download_closes", boom)
    board = themes.get_board()
    assert calls["n"] == 1
    assert all(row.today is None for group in board for row in group.rows)
    themes.get_board()
    assert calls["n"] == 2


def test_get_themes_route(monkeypatch):
    monkeypatch.setattr(themes, "_download_closes", lambda _symbols: {"XLE": _series(70)})
    with TestClient(app) as client:
        res = client.get("/api/themes")
    assert res.status_code == 200
    body = res.json()
    assert [group["id"] for group in body["groups"]] == [
        "market",
        "sectors",
        "industries",
        "countries",
    ]
    sectors = body["groups"][1]
    assert sectors["label"] == "Sectors"
    xle = sectors["rows"][0]
    assert xle["symbol"] == "XLE"
    assert xle["name"] == "Energy"
    assert xle["week"] == 3.05
    assert "ytd" not in xle
    assert sectors["rows"][1]["today"] is None
    assert sectors["rows"][1]["name"] == "Real Estate"

    with TestClient(app) as client:
        again = client.get("/api/themes?refresh=true")
    assert again.status_code == 200
    assert again.json()["groups"][1]["rows"][0]["today"] == 0.60
    assert again.json()["groups"][1]["rows"][0]["name"] == "Energy"
