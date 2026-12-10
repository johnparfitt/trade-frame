"""Classify Form 4 and Form 144 filings for the watchlist SEC column.

The SEC column otherwise scores filings with an LLM. These two forms are not
scored that way. A Form 4 is kept only for an open-market purchase (code P)
or a discretionary open-market sale (code S). A sale flagged ``aff10b5One``
was pre-planned under Rule 10b5-1 and is ignored. Every other transaction
code (award, exercise, gift, tax withholding) is ignored. A Form 144 is a
proposed sale with no transaction code; it is ignored when the notice lists
a ``planAdoptionDate``.

SEC's code P means "open market or private purchase", and S means the same
for a sale. The form has no separate open-market flag, so a private P or S
is kept.

The result is a fixed score so the existing cell can show a number. Callers
skip the significance minimum and do not send these documents to the model.
A definite non-match is remembered by accession. Nothing here is written to
``sec_significance_scores``.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from xml.etree import ElementTree

# High enough for the cell to show a number. These filings skip the minimum
# gate, so raising TF_SEC_SIGNIFICANCE_MIN does not hide one that qualified.
SCORE = 60

_TRANSACTION_TAGS = {"nonDerivativeTransaction", "derivativeTransaction"}
_KEEP_CODES = {"P", "S"}
_PLAN_FLAGS = {"1", "true", "yes", "y"}


@dataclass(frozen=True)
class Classification:
    """One ownership filing that should appear in the SEC cell."""

    direction: str  # bullish | bearish | neutral
    reason: str


# accession -> Classification, or None when the filing was read and dropped.
# A missing key means "not yet classified" (including a transient fetch).
_cache: dict[str, Classification | None] = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    """Test helper: drop remembered classifications."""
    with _cache_lock:
        _cache.clear()


def recall(accession: str) -> tuple[bool, Classification | None]:
    """Return ``(known, classification)``. ``known`` is False if never stored."""
    with _cache_lock:
        if accession not in _cache:
            return False, None
        return True, _cache[accession]


def remember(accession: str, result: Classification | None) -> None:
    """Remember a definite result. Do not call this after a transient failure."""
    with _cache_lock:
        _cache[accession] = result


def classify(form: str, xml: str) -> Classification | None:
    """Return a classification, or None when the filing should not be flagged.

    Never raises. Unparseable XML is a non-match.
    """
    form = (form or "").strip().upper()
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        return None
    if form in {"4", "4/A"}:
        return _classify_form4(root)
    if form in {"144", "144/A"}:
        return _classify_form144(root)
    return None


def _local(tag: str) -> str:
    if tag.startswith("{"):
        return tag.rsplit("}", 1)[-1]
    return tag


def _descendants(el: ElementTree.Element, name: str):
    for child in el.iter():
        if child is not el and _local(child.tag) == name:
            yield child


def _text(el: ElementTree.Element | None) -> str:
    """Element text, or the text of a nested ``value`` (Form 4's footnote wrapper)."""
    if el is None:
        return ""
    for child in el:
        if _local(child.tag) == "value" and (child.text or "").strip():
            return child.text.strip()
    return (el.text or "").strip()


def _is_plan(el: ElementTree.Element | None) -> bool:
    return _text(el).casefold() in _PLAN_FLAGS


def _shares(text: str) -> float | None:
    cleaned = text.replace(",", "").strip()
    if not cleaned:
        return None
    try:
        value = float(cleaned)
    except ValueError:
        return None
    if value < 0:
        return None
    return value


def _fmt_shares(n: float) -> str:
    if abs(n - round(n)) < 1e-6:
        return f"{int(round(n)):,}"
    return f"{n:,.2f}"


def _with_shares(label: str, amounts: list[float | None]) -> str:
    """Append a share total only when every kept trade on this side reported one."""
    parsed = [n for n in amounts if n is not None]
    if amounts and len(parsed) == len(amounts):
        return f"{label}, {_fmt_shares(sum(parsed))} shares"
    return label


def _classify_form4(root: ElementTree.Element) -> Classification | None:
    purchases: list[float | None] = []
    sales: list[float | None] = []
    for txn in root.iter():
        if _local(txn.tag) not in _TRANSACTION_TAGS:
            continue
        code = _text(next(_descendants(txn, "transactionCode"), None)).strip().upper()
        if code not in _KEEP_CODES:
            continue
        amount = _shares(_text(next(_descendants(txn, "transactionShares"), None)))
        if code == "S" and _is_plan(next(_descendants(txn, "aff10b5One"), None)):
            continue
        if code == "P":
            purchases.append(amount)
        else:
            sales.append(amount)
    if not purchases and not sales:
        return None
    if purchases and sales:
        direction = "neutral"
        sell = _with_shares("discretionary sale (S)", sales)
        reason = f"{_with_shares('Open-market purchase (P)', purchases)} and {sell}"
    elif purchases:
        direction = "bullish"
        reason = _with_shares("Open-market purchase (P)", purchases)
    else:
        direction = "bearish"
        reason = _with_shares("Discretionary open-market sale (S)", sales)
    return Classification(direction=direction, reason=reason)


def _classify_form144(root: ElementTree.Element) -> Classification | None:
    for el in root.iter():
        if _local(el.tag) == "planAdoptionDate" and (el.text or "").strip():
            return None
    amounts = [
        _shares(_text(el)) for el in root.iter() if _local(el.tag) == "noOfUnitsSold"
    ]
    reason = _with_shares("Proposed sale (Form 144)", amounts)
    if amounts:
        reason = f"{reason}; not a 10b5-1 plan"
    else:
        reason = "Proposed sale (Form 144); not a 10b5-1 plan"
    return Classification(direction="bearish", reason=reason)
