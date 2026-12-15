"""Watchlist pane request/response models.

``WatchlistRow`` is the enriched read model and must stay field-for-field in
sync with ``SymbolSnapshot`` (see the CONTRACT note on that class). Also holds
the symbol-add input and the SEC filing action models (brief, review, apply).
Breadth and report models live in ``schemas_breadth``/``schemas_report``.
"""

from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class SymbolInput(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=20)

    @field_validator("symbol")
    @classmethod
    def normalize(cls, v: str) -> str:
        v = v.strip().upper()
        if not v:
            raise ValueError("symbol must not be blank")
        return v


class AnalystAction(BaseModel):
    """One counted upgrade or downgrade in the 60-day window."""

    action: str
    name: str
    date: str


class SecFiling(BaseModel):
    """One significant SEC filing inside the recency window."""

    score: int
    direction: str
    reason: str
    form: str
    date: str
    url: str


class SecBrief(BaseModel):
    """On-demand combined read of a symbol's current significant filings."""

    text: str
    generated_at: datetime
    related: bool = False
    score: int | None = None
    direction: str | None = None


class SecReviewRequest(BaseModel):
    """Identify one surfaced filing by its EDGAR index URL."""

    url: str = Field(..., min_length=1)


class SecFilingsRemoveRequest(BaseModel):
    """Identify filings to drop in bulk by their EDGAR index URLs."""

    urls: list[str] = Field(..., min_length=1)


class SecReview(BaseModel):
    """A second read. The stored score is unchanged until the user confirms."""

    agrees: bool
    score: int
    direction: str
    reason: str
    will_show: bool


class SecScoreOverride(BaseModel):
    """The second read the user chose to keep."""

    url: str = Field(..., min_length=1)
    score: int = Field(..., ge=0, le=100)
    direction: str
    reason: str = Field(..., min_length=1, max_length=500)

    @field_validator("direction")
    @classmethod
    def normalize_direction(cls, v: str) -> str:
        text = v.strip().lower()
        if text not in ("bullish", "bearish", "neutral"):
            raise ValueError("direction must be bullish, bearish, or neutral")
        return text

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, v: str) -> str:
        text = v.strip()
        if not text:
            raise ValueError("reason must not be blank")
        return text


class SecCellState(BaseModel):
    """The SEC cell after an action — the ``sec_*`` subset of ``WatchlistRow``.

    Returned by the apply/remove endpoints so the client can patch just that
    cell into its cache without a full watchlist refetch (no yfinance/UW).
    """

    sec_filing_url: str | None = None
    sec_filing_form: str | None = None
    sec_filing_date: str | None = None
    sec_significance: int | None = None
    sec_significance_note: str | None = None
    sec_significance_direction: str | None = None
    sec_filings: list[SecFiling] = Field(default_factory=list)
    sec_combined_text: str | None = None


class WatchlistRow(BaseModel):
    """A watchlist entry enriched with live market data (computed on read).

    CONTRACT: every field below (except `added_at`) must have a same-named,
    same-nullability field on `SymbolSnapshot` in app/services/market_data.py.
    `app/services/watchlist.py::build_row` builds this object by spreading
    `dataclasses.asdict(snapshot)` into this model, so a name/type mismatch
    will raise at runtime (and is caught in tests/test_schema_sync.py) rather
    than silently dropping data. When adding a new metric, add it to
    SymbolSnapshot AND here (same name) — that's the only duplication left.
    """

    symbol: str
    company: str | None = None
    industry: str | None = None
    last: float | None = None
    pct_change: float | None = None  # today's percent change, e.g. 1.23 == +1.23%
    rvol: float | None = None  # relative volume vs trailing average
    range_pct_52w: float | None = None  # 0-100: position within the 52-week range
    next_earnings: str | None = None  # ISO date of next earnings report
    avg_volume: int | None = None  # 3-month average daily volume
    atr_pct_50: float | None = None  # extension from 50 SMA in ATR%-of-price units
    adr_pct: float | None = None  # 20-day average daily range as % of close
    float_shares: int | None = None
    short_pct_float: float | None = None  # % of float shorted
    days_to_cover: float | None = None  # short ratio
    gamma_magnet: float | None = None  # strike with the largest-magnitude net gamma
    analyst_net: int | None = None  # upgrades minus downgrades, last 60 days
    analyst_upgrades: list[str] = Field(default_factory=list)  # ids of those upgrades
    analyst_actions: list[AnalystAction] = Field(default_factory=list)  # newest first
    sec_filing_url: str | None = None  # link to the surfaced (significant) SEC filing
    sec_filing_form: str | None = None  # that filing's form type (e.g. "8-K")
    sec_filing_date: str | None = None  # that filing's ISO date
    sec_significance: int | None = None  # 0-100 LLM significance of that filing
    sec_significance_note: str | None = None  # why it is significant (hover)
    sec_significance_direction: str | None = None  # bullish | bearish | neutral
    sec_filings: list[SecFiling] = Field(default_factory=list)  # in-window qualifiers, newest first
    sec_combined_text: str | None = None  # set when a related combined read is the cell score
    added_at: datetime
    error: str | None = None  # populated if the symbol could not be resolved
