"""HTTP routes for the Watchlist pane (``/api/watchlist``).

Lists enriched rows, adds/removes symbols, and exposes the on-demand SEC
filing actions (combined "Analyze together" brief, single-filing "Review",
applying a confirmed review, and permanently removing one filing or all of
them). Row
enrichment lives in
``app.services.watchlist``/``market_data``; the SEC actions in
``app.services.sec_significance``. None of these endpoints run on a schedule.
"""

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas import (
    SecBrief,
    SecCellState,
    SecFilingsRemoveRequest,
    SecReview,
    SecReviewRequest,
    SecScoreOverride,
    SymbolInput,
    WatchlistRow,
)
from app.services import market_data, sec_significance, watchlist

router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])


def _cell_state(sig: sec_significance.SigResult) -> SecCellState:
    """Map the recomputed SEC lookup onto the cell-state response."""
    return SecCellState(
        sec_filing_url=sig.url,
        sec_filing_form=sig.form,
        sec_filing_date=sig.date,
        sec_significance=sig.score,
        sec_significance_note=sig.note,
        sec_significance_direction=sig.direction,
        sec_filings=[asdict(filing) for filing in sig.filings],
        sec_combined_text=sig.combined_text,
    )


@router.get("", response_model=list[WatchlistRow])
def get_watchlist(db: Session = Depends(get_db)) -> list[WatchlistRow]:
    return watchlist.enriched_rows(db)


@router.post("", response_model=WatchlistRow, status_code=status.HTTP_201_CREATED)
def add_to_watchlist(payload: SymbolInput, db: Session = Depends(get_db)) -> WatchlistRow:
    if not market_data.symbol_exists(payload.symbol):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Symbol '{payload.symbol}' could not be resolved.",
        )
    item = watchlist.add_symbol(db, payload.symbol)
    snap = market_data.get_snapshot(item.symbol)
    return watchlist.build_row(item, snap)


@router.post("/{symbol}/sec-brief", response_model=SecBrief)
def sec_brief(symbol: str) -> SecBrief:
    """Combined read of this symbol's significant filings. Not part of a refresh."""
    try:
        brief = sec_significance.cluster_brief(symbol)
    except sec_significance.InsufficientFilings:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Fewer than two significant filings in the window.",
        ) from None
    except sec_significance.BriefUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Combined filing analysis is unavailable.",
        ) from None
    return SecBrief(
        text=brief.text,
        generated_at=brief.generated_at,
        related=brief.related,
        score=brief.score,
        direction=brief.direction,
    )


@router.post("/{symbol}/sec-review", response_model=SecReview)
def sec_review(symbol: str, payload: SecReviewRequest) -> SecReview:
    """Second read of one filing. Does not change the stored score."""
    try:
        review = sec_significance.review_filing(symbol, payload.url)
    except sec_significance.FilingNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That filing is not in the current window.",
        ) from None
    except sec_significance.ReviewUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Filing review is unavailable.",
        ) from None
    return SecReview(
        agrees=review.agrees,
        score=review.score,
        direction=review.direction,
        reason=review.reason,
        will_show=review.will_show,
    )


@router.post("/{symbol}/sec-review/apply", response_model=SecCellState)
def apply_sec_review(symbol: str, payload: SecScoreOverride) -> SecCellState:
    """Replace the stored score and return the updated SEC cell."""
    try:
        sig = sec_significance.apply_review(
            symbol,
            payload.url,
            (payload.score, payload.direction, payload.reason),
        )
    except sec_significance.FilingNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That filing is not in the current window.",
        ) from None
    except sec_significance.ReviewUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not store the replacement score.",
        ) from None
    return _cell_state(sig)


@router.post("/{symbol}/sec-filings/remove", response_model=SecCellState)
def remove_sec_filing(symbol: str, payload: SecReviewRequest) -> SecCellState:
    """Drop one filing from the SEC cell for good and return the updated cell."""
    try:
        sig = sec_significance.remove_filing(symbol, payload.url)
    except sec_significance.FilingNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That filing is not in the current window.",
        ) from None
    return _cell_state(sig)


@router.post("/{symbol}/sec-filings/remove-all", response_model=SecCellState)
def remove_sec_filings(symbol: str, payload: SecFilingsRemoveRequest) -> SecCellState:
    """Drop every listed filing for good and return the updated cell. Misses are no-ops."""
    return _cell_state(sec_significance.remove_filings(symbol, payload.urls))


@router.delete("/{symbol}", status_code=status.HTTP_204_NO_CONTENT)
def remove_from_watchlist(symbol: str, db: Session = Depends(get_db)) -> None:
    removed = watchlist.remove_symbol(db, symbol)
    if not removed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Symbol '{symbol.upper()}' is not on the watchlist.",
        )
