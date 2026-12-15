"""Fixed ETF board behind the Themes pane.

Four groups (market, sectors, industries, countries). One yfinance history
download covers the whole universe; returns are computed from adjusted daily
closes. Display names are the short labels in ``NAMES``, not the fund's legal
name. This is a fixed list, not a screener, and nothing is scheduled. A failed
price download is not cached, so the next read retries.

yfinance is touched only by ``_download_closes`` and ``extract_closes``. They
return ``dict[symbol -> list[(date, close)]]``. A provider swap replaces those
two; ``period_returns`` and ``_board_from_closes`` do not call yfinance.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime

import pandas as pd
import yfinance as yf

from app.config import get_settings

logger = logging.getLogger(__name__)

# Trading sessions back from the latest bar. Today is the prior session.
_TODAY = 1
_WEEK = 5
_MONTH = 21
_THREE_MONTH = 63


@dataclass(frozen=True)
class ThemeList:
    id: str
    label: str
    symbols: tuple[str, ...]


@dataclass(frozen=True)
class ThemeRow:
    symbol: str
    name: str | None = None
    today: float | None = None
    week: float | None = None
    month: float | None = None
    three_month: float | None = None


@dataclass(frozen=True)
class ThemeGroup:
    id: str
    label: str
    rows: tuple[ThemeRow, ...]


# Listed order is the order the pane shows before the user sorts.
GROUPS: tuple[ThemeList, ...] = (
    ThemeList(
        "market",
        "Market",
        (
            "SPY",
            "QQQ",
            "IWM",
            "DIA",
            "RSP",
            "QQQE",
            "RPG",
            "SPHB",
            "SPLV",
            "SPMO",
            "SPMD",
            "SPSM",
        ),
    ),
    ThemeList(
        "sectors",
        "Sectors",
        ("XLE", "XLRE", "XLB", "XLU", "XLI", "XLF", "XLK", "XLP", "XLY", "XLC"),
    ),
    ThemeList(
        "industries",
        "Industries",
        (
            "XTL",
            "XOP",
            "XPH",
            "XNTK",
            "XRT",
            "XSW",
            "XHB",
            "XTN",
            "XHS",
            "XHE",
            "XES",
            "KRE",
            "KBE",
            "KIE",
            "JETS",
            "MEME",
            "BUZZ",
            "SOXX",
            "BUG",
            "EUV",
            "COWZ",
            "DRAM",
            "MAGS",
            "IGV",
            "IFRA",
            "PAVE",
            "GRID",
            "MLPX",
            "POWR",
            "XBI",
            "ARKG",
            "PBE",
            "IDNA",
            "XAR",
            "SHLD",
            "ITA",
            "IDEF",
            "JEDI",
            "NASA",
            "ARKX",
            "BOTZ",
            "ARKQ",
            "ARKF",
            "AIPO",
            "CHAT",
            "AIQ",
            "QTUM",
            "NCLD",
            "WGMI",
            "CLOU",
            "WCLD",
            "SKYY",
            "IDGT",
            "DTCR",
            "DAPP",
            "FDN",
            "BOAT",
            "BWET",
            "ICLN",
            "PBW",
            "PHO",
            "MOO",
            "GNR",
            "XME",
            "REMX",
            "SILJ",
            "SLV",
            "COPX",
            "GDX",
            "GLD",
            "SPPP",
            "URA",
            "URNM",
            "IEF",
            "IEI",
            "TLT",
            "UUP",
            "IPO",
        ),
    ),
    ThemeList(
        "countries",
        "Countries",
        (
            "ARGT",
            "EEM",
            "EIDO",
            "EIS",
            "EPOL",
            "EWA",
            "EWC",
            "EWD",
            "EWG",
            "EWH",
            "EWI",
            "EWJ",
            "EWL",
            "EWN",
            "EWP",
            "EWQ",
            "EWS",
            "EWT",
            "EWU",
            "EWW",
            "EWY",
            "EWZ",
            "FXI",
            "GREK",
            "IEUR",
            "KSA",
        ),
    ),
)

# Short labels for the Name column. Kept here, not fetched, so the board stays
# readable. Every symbol in GROUPS has one entry.
NAMES: dict[str, str] = {
    "SPY": "S&P 500",
    "QQQ": "Nasdaq 100",
    "IWM": "Russell 2000",
    "DIA": "Dow",
    "RSP": "S&P 500 Equal Weight",
    "QQQE": "Nasdaq 100 Equal Weight",
    "RPG": "S&P 500 Growth",
    "SPHB": "S&P 500 High Beta",
    "SPLV": "S&P 500 Low Volatility",
    "SPMO": "S&P 500 Momentum",
    "SPMD": "S&P 400",
    "SPSM": "S&P 600",
    "XLE": "Energy",
    "XLRE": "Real Estate",
    "XLB": "Materials",
    "XLU": "Utilities",
    "XLI": "Industrials",
    "XLF": "Financials",
    "XLK": "Technology",
    "XLP": "Consumer Staples",
    "XLY": "Consumer Discretionary",
    "XLC": "Communication Services",
    "XTL": "Telecom",
    "XOP": "Oil & Gas E&P",
    "XPH": "Pharmaceuticals",
    "XNTK": "NYSE Tech",
    "XRT": "Retail",
    "XSW": "Software & Services",
    "XHB": "Homebuilders",
    "XTN": "Transportation",
    "XHS": "Health Care Services",
    "XHE": "Health Care Equipment",
    "XES": "Oil & Gas Equipment",
    "KRE": "Regional Banks",
    "KBE": "Banks",
    "KIE": "Insurance",
    "JETS": "Airlines",
    "MEME": "Meme",
    "BUZZ": "Social Sentiment",
    "SOXX": "Semiconductors",
    "BUG": "Cybersecurity",
    "EUV": "Lithography",
    "COWZ": "Cash Cows",
    "DRAM": "Memory",
    "MAGS": "Magnificent Seven",
    "IGV": "Software",
    "IFRA": "Infrastructure",
    "PAVE": "Infrastructure",
    "GRID": "Smart Grid",
    "MLPX": "MLPs",
    "POWR": "Power",
    "XBI": "Biotech",
    "ARKG": "Genomics",
    "PBE": "Genome",
    "IDNA": "Immunology",
    "XAR": "Aerospace",
    "SHLD": "Defense Tech",
    "ITA": "Aerospace & Defense",
    "IDEF": "Defense Industrials",
    "JEDI": "Drones",
    "NASA": "Space",
    "ARKX": "Space & Defense",
    "BOTZ": "Robotics",
    "ARKQ": "Autonomous Tech",
    "ARKF": "Fintech",
    "AIPO": "AI & Power",
    "CHAT": "Generative AI",
    "AIQ": "Artificial Intelligence",
    "QTUM": "Quantum",
    "NCLD": "Neocloud",
    "WGMI": "Bitcoin Mining",
    "CLOU": "Cloud",
    "WCLD": "Cloud",
    "SKYY": "Cloud",
    "IDGT": "Digital Infrastructure",
    "DTCR": "Data Centers",
    "DAPP": "Crypto",
    "FDN": "Internet",
    "BOAT": "Shipping",
    "BWET": "Tankers",
    "ICLN": "Clean Energy",
    "PBW": "Clean Energy",
    "PHO": "Water",
    "MOO": "Agribusiness",
    "GNR": "Natural Resources",
    "XME": "Metals & Mining",
    "REMX": "Rare Earths",
    "SILJ": "Junior Silver",
    "SLV": "Silver",
    "COPX": "Copper Miners",
    "GDX": "Gold Miners",
    "GLD": "Gold",
    "SPPP": "Platinum & Palladium",
    "URA": "Uranium",
    "URNM": "Uranium Miners",
    "IEF": "7-10 Year Treasury",
    "IEI": "3-7 Year Treasury",
    "TLT": "20+ Year Treasury",
    "UUP": "US Dollar",
    "IPO": "IPOs",
    "ARGT": "Argentina",
    "EEM": "Emerging Markets",
    "EIDO": "Indonesia",
    "EIS": "Israel",
    "EPOL": "Poland",
    "EWA": "Australia",
    "EWC": "Canada",
    "EWD": "Sweden",
    "EWG": "Germany",
    "EWH": "Hong Kong",
    "EWI": "Italy",
    "EWJ": "Japan",
    "EWL": "Switzerland",
    "EWN": "Netherlands",
    "EWP": "Spain",
    "EWQ": "France",
    "EWS": "Singapore",
    "EWT": "Taiwan",
    "EWU": "United Kingdom",
    "EWW": "Mexico",
    "EWY": "South Korea",
    "EWZ": "Brazil",
    "FXI": "China",
    "GREK": "Greece",
    "IEUR": "Europe",
    "KSA": "Saudi Arabia",
}

_cache: tuple[float, tuple[ThemeGroup, ...]] | None = None
_cache_lock = threading.Lock()


def clear_cache() -> None:
    global _cache
    with _cache_lock:
        _cache = None


def period_returns(bars: list[tuple[date, float]]) -> dict[str, float | None]:
    """Percent returns from oldest-first (or any order) daily closes.

    ``today``/``week``/``month``/``three_month`` look back 1/5/21/63 sessions.
    A missing anchor or a zero base is None.
    """
    ordered = sorted(bars, key=lambda bar: bar[0])
    return {
        "today": _change(ordered, _TODAY),
        "week": _change(ordered, _WEEK),
        "month": _change(ordered, _MONTH),
        "three_month": _change(ordered, _THREE_MONTH),
    }


# yfinance adapter. The only yfinance use in this module. Contract is
# ``dict[symbol -> list[(date, close)]]``; a provider swap replaces these two.


def extract_closes(frame: pd.DataFrame | None) -> dict[str, list[tuple[date, float]]]:
    """Turn a downloaded frame into ``dict[symbol -> list[(date, close)]]``.

    Accepts either column order: ``(ticker, field)`` from ``group_by="ticker"``
    or ``(field, ticker)`` from ``group_by="column"``. Parser half of the
    yfinance adapter; ``_download_closes`` is the fetch.
    """
    if frame is None or frame.empty or not isinstance(frame.columns, pd.MultiIndex):
        return {}
    level0 = set(frame.columns.get_level_values(0))
    if "Close" in level0:
        close = frame["Close"]
        return {str(ticker).upper(): _bars(close[ticker]) for ticker in close.columns}
    out: dict[str, list[tuple[date, float]]] = {}
    for ticker in frame.columns.get_level_values(0).unique():
        block = frame[ticker]
        if "Close" not in block.columns:
            continue
        out[str(ticker).upper()] = _bars(block["Close"])
    return out


def _download_closes(symbols: list[str]) -> dict[str, list[tuple[date, float]]]:
    """One year of adjusted closes. The only ``yf.download`` in this module."""
    frame = yf.download(
        symbols,
        period="1y",
        interval="1d",
        auto_adjust=True,
        group_by="ticker",
        threads=True,
        progress=False,
    )
    return extract_closes(frame)


def get_board(*, refresh: bool = False) -> tuple[ThemeGroup, ...]:
    """Return the four groups. ``refresh`` drops the cache and downloads again."""
    if refresh:
        clear_cache()
    else:
        cached = _cache_get()
        if cached is not None:
            return cached
    symbols = _universe()
    try:
        closes = _download_closes(symbols)
    except Exception:
        logger.exception("Theme history download failed")
        return _board_from_closes({})
    if not closes:
        logger.warning("Theme history download returned no closes")
        return _board_from_closes({})
    board = _board_from_closes(closes)
    _cache_put(board)
    return board


def _universe() -> list[str]:
    seen: list[str] = []
    for group in GROUPS:
        for symbol in group.symbols:
            if symbol not in seen:
                seen.append(symbol)
    return seen


def _board_from_closes(closes: dict[str, list[tuple[date, float]]]) -> tuple[ThemeGroup, ...]:
    groups: list[ThemeGroup] = []
    for group in GROUPS:
        rows = []
        for symbol in group.symbols:
            values = period_returns(closes.get(symbol, []))
            rows.append(ThemeRow(symbol=symbol, name=NAMES.get(symbol), **values))
        groups.append(ThemeGroup(id=group.id, label=group.label, rows=tuple(rows)))
    return tuple(groups)


def _cache_get() -> tuple[ThemeGroup, ...] | None:
    with _cache_lock:
        if _cache is None:
            return None
        expires_at, board = _cache
        if time.monotonic() >= expires_at:
            return None
        return board


def _cache_put(board: tuple[ThemeGroup, ...]) -> None:
    global _cache
    with _cache_lock:
        _cache = (time.monotonic() + get_settings().snapshot_cache_ttl, board)


def _bars(series: pd.Series) -> list[tuple[date, float]]:
    bars: list[tuple[date, float]] = []
    for ts, val in series.dropna().items():
        try:
            price = float(val)
        except (TypeError, ValueError):
            continue
        if isinstance(ts, datetime):
            day = ts.date()
        elif isinstance(ts, date):
            day = ts
        else:
            continue
        bars.append((day, price))
    return bars


def _change(bars: list[tuple[date, float]], sessions_back: int) -> float | None:
    if len(bars) <= sessions_back:
        return None
    return _pct(bars[-1][1], bars[-1 - sessions_back][1])


def _pct(last: float, prev: float) -> float | None:
    if prev == 0:
        return None
    return round((last - prev) / prev * 100.0, 2)
