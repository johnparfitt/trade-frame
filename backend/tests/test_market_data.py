"""Snapshot helpers that read yfinance price history (no network)."""

from __future__ import annotations

import pandas as pd

from app.services import market_data


def _history(days: int, splits: dict[str, float] | None = None) -> pd.DataFrame:
    index = pd.bdate_range(end="2026-10-27", periods=days, tz="America/New_York")
    close = [100.0 + (i % 7) for i in range(days)]
    df = pd.DataFrame(
        {
            "Open": close,
            "High": [c + 2 for c in close],
            "Low": [c - 2 for c in close],
            "Close": close,
            "Volume": 1_000_000,
            "Dividends": 0.0,
            "Stock Splits": 0.0,
        },
        index=index,
    )
    for day, ratio in (splits or {}).items():
        df.loc[pd.Timestamp(day, tz="America/New_York"), "Stock Splits"] = ratio
    return df


def test_atr_extension_uses_six_month_window_of_year_history():
    year = _history(250)
    six_months = year[year.index >= year.index[-1] - pd.Timedelta(days=183)]
    assert market_data._compute_atr_pct_50(year, 105.0) == market_data._compute_atr_pct_50(
        six_months, 105.0
    )
    assert market_data._compute_atr_pct_50(year, 105.0) is not None


def test_atr_extension_failed_fetch_is_none():
    assert market_data._compute_atr_pct_50(None, 105.0) is None
    assert market_data._compute_atr_pct_50(pd.DataFrame(), 105.0) is None


def test_rvol_matches_the_trailing_window_of_one_history():
    # Last bar is 2x the prior 20. Earlier bars must not change the average.
    hist = _history(40)
    hist["Volume"] = [500_000] * 19 + [1_000_000] * 20 + [2_000_000]
    window = hist.iloc[-21:]
    assert market_data._compute_rvol(hist, 20) == market_data._compute_rvol(window, 20) == 2.0


def test_rvol_short_history_averages_the_prior_bars():
    hist = _history(5)
    hist["Volume"] = [100, 100, 100, 100, 200]
    assert market_data._compute_rvol(hist, 20) == 2.0


def test_rvol_missing_history_is_none():
    assert market_data._compute_rvol(None, 20) is None
    assert market_data._compute_rvol(pd.DataFrame(), 20) is None
    assert market_data._compute_rvol(_history(1), 20) is None


def test_adr_pct_matches_the_last_lookback_bars():
    hist = _history(60)
    last = hist.iloc[-20:]
    # (High - Low) / Close = 4 / close. Mean of the last 20 closes.
    expected = round(float((4.0 / last["Close"] * 100.0).mean()), 1)
    assert market_data._compute_adr_pct(hist, 20) == market_data._compute_adr_pct(last, 20)
    assert market_data._compute_adr_pct(hist, 20) == expected


def test_adr_pct_short_or_missing_history_is_none():
    assert market_data._compute_adr_pct(_history(10), 20) is None
    assert market_data._compute_adr_pct(None) is None
    assert market_data._compute_adr_pct(pd.DataFrame()) is None


def test_pct_change_from_history_uses_the_last_two_closes():
    hist = _history(30)
    # Close is 100 + (i % 7): day 28 is 100, day 29 is 101.
    assert market_data._pct_change_from_history(hist) == 1.0
    assert market_data._pct_change_from_history(hist) == market_data._pct_change_from_history(
        hist.iloc[-5:]
    )


def test_pct_change_prefers_the_quote_and_missing_history_is_none():
    hist = _history(30)
    assert market_data._compute_pct_change(hist, 110.0, 100.0) == 10.0
    assert market_data._compute_pct_change(hist, None, None) == 1.0
    assert market_data._pct_change_from_history(None) is None
    assert market_data._pct_change_from_history(pd.DataFrame()) is None
