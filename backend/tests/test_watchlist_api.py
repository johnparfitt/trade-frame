"""Watchlist CRUD via the HTTP API. Market data is mocked — no yfinance, no live network."""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.models import SecDismissedFiling, SecFilingBrief, SecSignificanceScore
from app.db.session import Base, get_db
from app.main import app
from app.services import edgar, llm, market_data, sec_significance
from app.services.edgar import FilingInfo, FilingRef
from app.services.market_data import SymbolSnapshot
from app.services.sec_significance import SecFiling

KNOWN = {"AAPL", "MSFT"}


def _snapshot(symbol: str) -> SymbolSnapshot:
    return SymbolSnapshot(
        symbol=symbol,
        company="Apple Inc.",
        industry="Consumer Electronics",
        last=190.0,
        pct_change=1.23,
        rvol=1.5,
        range_pct_52w=80.0,
        next_earnings="2026-10-01",
        avg_volume=50_000_000,
        atr_pct_50=0.5,
        adr_pct=2.1,
        float_shares=15_000_000_000,
        short_pct_float=0.8,
        days_to_cover=1.2,
        gamma_magnet=195.0,
        sec_filing_url="https://www.sec.gov/Archives/edgar/data/320193/x/y-index.htm",
        sec_filing_form="8-K",
        sec_filing_date="2026-09-30",
        sec_significance=82,
        sec_significance_note=(
            "Significance 82/100 (bearish)\n8-K filed 2026-09-30\nPriced offering"
        ),
        sec_significance_direction="bearish",
        sec_filings=(
            SecFiling(
                score=82,
                direction="bearish",
                reason="Priced offering",
                form="8-K",
                date="2026-09-30",
                url="https://www.sec.gov/Archives/edgar/data/320193/x/y-index.htm",
            ),
            SecFiling(
                score=70,
                direction="bearish",
                reason="Shelf registration",
                form="S-3",
                date="2026-09-20",
                url="https://www.sec.gov/Archives/edgar/data/320193/x/shelf-index.htm",
            ),
        ),
        error=None,
    )


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}",
        connect_args={"check_same_thread": False},
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    from app.db import models  # noqa: F401

    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(
        "app.services.market_data.symbol_exists",
        lambda symbol: symbol.strip().upper() in KNOWN,
    )
    monkeypatch.setattr(
        "app.services.market_data.get_snapshot",
        lambda symbol: _snapshot(symbol.strip().upper()),
    )

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_get_empty_watchlist(client: TestClient):
    res = client.get("/api/watchlist")
    assert res.status_code == 200
    assert res.json() == []


def test_add_then_list(client: TestClient):
    res = client.post("/api/watchlist", json={"symbol": "AAPL"})
    assert res.status_code == 201
    body = res.json()
    assert body["symbol"] == "AAPL"
    assert body["company"] == "Apple Inc."
    assert [f["score"] for f in body["sec_filings"]] == [82, 70]
    assert body["sec_filings"][1]["form"] == "S-3"

    listed = client.get("/api/watchlist")
    assert listed.status_code == 200
    rows = listed.json()
    assert len(rows) == 1
    assert rows[0]["symbol"] == "AAPL"
    assert rows[0]["gamma_magnet"] == 195.0


def test_gamma_magnet_is_served_on_the_row(client: TestClient):
    client.post("/api/watchlist", json={"symbol": "AAPL"})

    row = client.get("/api/watchlist").json()[0]

    assert row["gamma_magnet"] == 195.0


def test_add_unknown_symbol_not_stored(client: TestClient):
    res = client.post("/api/watchlist", json={"symbol": "ZZZZZ"})
    assert res.status_code == 404
    listed = client.get("/api/watchlist")
    assert listed.json() == []


def test_add_duplicate_is_idempotent(client: TestClient):
    first = client.post("/api/watchlist", json={"symbol": "AAPL"})
    second = client.post("/api/watchlist", json={"symbol": "AAPL"})
    assert first.status_code == 201
    assert second.status_code == 201
    listed = client.get("/api/watchlist")
    assert len(listed.json()) == 1


def test_delete_then_missing(client: TestClient):
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    removed = client.delete("/api/watchlist/AAPL")
    assert removed.status_code == 204
    assert client.get("/api/watchlist").json() == []

    missing = client.delete("/api/watchlist/AAPL")
    assert missing.status_code == 404


def test_blank_and_invalid_body_are_422(client: TestClient):
    assert client.post("/api/watchlist", json={"symbol": ""}).status_code == 422
    assert client.post("/api/watchlist", json={"symbol": "   "}).status_code == 422
    assert client.post("/api/watchlist", json={}).status_code == 422


def test_symbols_load_concurrently_in_order(client: TestClient, monkeypatch):
    client.post("/api/watchlist", json={"symbol": "MSFT"})
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    # Each lookup waits for the other: a serial loop would break the barrier.
    barrier = threading.Barrier(2, timeout=5)

    def slow_snapshot(symbol: str) -> SymbolSnapshot:
        barrier.wait()
        return _snapshot(symbol)

    monkeypatch.setattr("app.services.market_data.get_snapshot", slow_snapshot)

    rows = client.get("/api/watchlist").json()

    assert [r["symbol"] for r in rows] == ["AAPL", "MSFT"]
    assert all(r["error"] is None for r in rows)


def test_one_failing_lookup_does_not_fail_the_list(client: TestClient, monkeypatch):
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    client.post("/api/watchlist", json={"symbol": "MSFT"})

    def flaky(symbol: str) -> SymbolSnapshot:
        if symbol == "MSFT":
            raise RuntimeError("boom")
        return _snapshot(symbol)

    monkeypatch.setattr("app.services.market_data.get_snapshot", flaky)

    rows = {r["symbol"]: r for r in client.get("/api/watchlist").json()}

    assert rows["AAPL"]["error"] is None
    assert rows["MSFT"]["error"] == "Lookup failed: boom"


def test_symbol_stored_uppercase(client: TestClient):
    res = client.post("/api/watchlist", json={"symbol": "aapl"})
    assert res.status_code == 201
    assert res.json()["symbol"] == "AAPL"
    assert client.get("/api/watchlist").json()[0]["symbol"] == "AAPL"


def _filing_info(*pairs: tuple[str, int, str]) -> FilingInfo:
    today = date.today()
    refs = tuple(
        FilingRef(
            form="8-K",
            date=(today - timedelta(days=days)).isoformat(),
            url=f"https://www.sec.gov/{accession}-index.htm",
            accession=accession,
            primary_doc="x.htm",
            doc_url=url,
        )
        for accession, days, url in pairs
    )
    return FilingInfo(ok=True, found=True, candidates=refs, cik=1)


def _patch_filings(monkeypatch, info: FilingInfo, run) -> None:
    sec_significance.clear_cache()
    monkeypatch.setattr(sec_significance.edgar, "get_filings", lambda symbol, session=None: info)
    monkeypatch.setattr(
        sec_significance.edgar,
        "fetch_document_text",
        lambda url, *, session, max_chars=edgar.DOC_MAX_CHARS: edgar.DocText(text=f"body {url}"),
    )
    monkeypatch.setattr(sec_significance.llm, "run", run)


def _brief_rows(significance_store) -> list[SecFilingBrief]:
    with significance_store() as db:
        return list(db.execute(select(SecFilingBrief)).scalars().all())


def test_sec_brief_persists_and_second_call_skips_llm(client, monkeypatch, significance_store):
    calls: list[str] = []

    def run(prompt: str, *, model=None, client=None) -> str:  # noqa: ARG001
        calls.append(prompt)
        if "Filing 1" in prompt:
            return (
                '{"related": true, "score": 74, "direction": "bearish",'
                ' "text": "The takedown changes the shelf."}'
            )
        if "http://d1" in prompt:
            return '{"score": 85, "direction": "bearish", "reason": "takedown"}'
        return '{"score": 80, "direction": "bearish", "reason": "shelf"}'

    info = _filing_info(("acc-a", 1, "http://d1"), ("acc-b", 8, "http://d2"))
    _patch_filings(monkeypatch, info, run)

    first = client.post("/api/watchlist/META/sec-brief")
    assert first.status_code == 200
    body = first.json()
    assert body["related"] is True
    assert body["score"] == 74
    assert body["direction"] == "bearish"
    assert body["text"] == "The takedown changes the shelf."
    assert len(calls) == 3  # two scores, then the combined read
    stored = _brief_rows(significance_store)
    assert len(stored) == 1
    assert stored[0].related is True
    assert stored[0].score == 74

    second = client.post("/api/watchlist/META/sec-brief")
    assert second.status_code == 200
    assert second.json()["text"] == body["text"]
    assert second.json()["score"] == 74
    assert len(calls) == 3

    overlaid = sec_significance.evaluate("META", info.candidates)
    assert overlaid.score == 74
    assert overlaid.direction == "bearish"
    assert overlaid.combined_text == "The takedown changes the shelf."
    assert len(calls) == 3

    later = _filing_info(
        ("acc-a", 1, "http://d1"), ("acc-b", 8, "http://d2"), ("acc-c", 2, "http://d3")
    )
    fallen_back = sec_significance.evaluate("META", later.candidates)
    assert fallen_back.combined_text is None
    assert fallen_back.score == 85


def test_sec_brief_one_qualifier_is_404(client, monkeypatch, significance_store):
    def run(prompt: str, *, model=None, client=None) -> str:  # noqa: ARG001
        return '{"score": 80, "direction": "bearish", "reason": "offering"}'

    _patch_filings(monkeypatch, _filing_info(("acc-only", 1, "http://only")), run)

    res = client.post("/api/watchlist/META/sec-brief")
    assert res.status_code == 404
    assert _brief_rows(significance_store) == []


def test_sec_brief_failure_is_not_stored(client, monkeypatch, significance_store):
    def run(prompt: str, *, model=None, client=None) -> str:  # noqa: ARG001
        if "Filing 1" in prompt:
            raise llm.LLMError("down")
        return '{"score": 80, "direction": "bearish", "reason": "offering"}'

    _patch_filings(
        monkeypatch,
        _filing_info(("acc-x", 1, "http://x"), ("acc-y", 6, "http://y")),
        run,
    )

    res = client.post("/api/watchlist/META/sec-brief")
    assert res.status_code == 503
    assert _brief_rows(significance_store) == []


def test_sec_brief_unrelated_does_not_change_the_cell(client, monkeypatch, significance_store):
    def run(prompt: str, *, model=None, client=None) -> str:  # noqa: ARG001
        if "Filing 1" in prompt:
            return (
                '{"related": false, "score": null, "direction": null, "text": "Separate events."}'
            )
        if "http://d1" in prompt:
            return '{"score": 85, "direction": "bearish", "reason": "takedown"}'
        return '{"score": 80, "direction": "bearish", "reason": "shelf"}'

    info = _filing_info(("acc-a", 1, "http://d1"), ("acc-b", 8, "http://d2"))
    _patch_filings(monkeypatch, info, run)

    res = client.post("/api/watchlist/META/sec-brief")
    assert res.status_code == 200
    assert res.json()["related"] is False
    assert res.json()["score"] is None
    stored = _brief_rows(significance_store)
    assert stored[0].related is False
    assert stored[0].score is None

    result = sec_significance.evaluate("META", info.candidates)
    assert result.combined_text is None
    assert result.score == 85


def test_sec_brief_unparseable_is_not_stored(client, monkeypatch, significance_store):
    def run(prompt: str, *, model=None, client=None) -> str:  # noqa: ARG001
        if "Filing 1" in prompt:
            return "They are related, score 90."
        return '{"score": 80, "direction": "bearish", "reason": "offering"}'

    _patch_filings(
        monkeypatch,
        _filing_info(("acc-x", 1, "http://x"), ("acc-y", 6, "http://y")),
        run,
    )

    res = client.post("/api/watchlist/META/sec-brief")
    assert res.status_code == 503
    assert _brief_rows(significance_store) == []


def _score_rows(significance_store) -> list[SecSignificanceScore]:
    with significance_store() as db:
        return list(db.execute(select(SecSignificanceScore)).scalars().all())


def _review_run(prompt: str, *, model=None, client=None) -> str:  # noqa: ARG001
    if "agree with the current analysis" in prompt:
        return '{"agrees": false, "score": 28, "direction": "bullish", "reason": "It is a buyback"}'
    return '{"score": 82, "direction": "bearish", "reason": "treasury dilution"}'


def test_sec_review_does_not_change_the_stored_score(client, monkeypatch, significance_store):
    calls: list[str] = []

    def run(prompt: str, *, model=None, client=None) -> str:  # noqa: ARG001
        calls.append(prompt)
        return _review_run(prompt)

    _patch_filings(monkeypatch, _filing_info(("acc-a", 1, "http://d1")), run)
    url = "https://www.sec.gov/acc-a-index.htm"

    res = client.post("/api/watchlist/META/sec-review", json={"url": url})

    assert res.status_code == 200
    body = res.json()
    assert body["agrees"] is False
    assert body["score"] == 28
    assert body["direction"] == "bullish"
    assert body["will_show"] is False
    assert "treasury dilution" in calls[-1]
    rows = _score_rows(significance_store)
    assert len(rows) == 1
    assert rows[0].score == 82
    assert rows[0].direction == "bearish"


def test_sec_review_apply_replaces_the_score(client, monkeypatch, significance_store):
    _patch_filings(monkeypatch, _filing_info(("acc-a", 1, "http://d1")), _review_run)
    url = "https://www.sec.gov/acc-a-index.htm"
    market_data._cache["META"] = (time.monotonic() + 30, SymbolSnapshot(symbol="META"))

    res = client.post(
        "/api/watchlist/META/sec-review/apply",
        json={"url": url, "score": 28, "direction": "bullish", "reason": "It is a buyback"},
    )

    assert res.status_code == 200
    body = res.json()
    # Score 28 is below the significance floor, so the filing leaves the cell.
    assert body["sec_significance"] is None
    assert body["sec_filings"] == []
    rows = _score_rows(significance_store)
    assert len(rows) == 1
    assert rows[0].accession == "acc-a"
    assert rows[0].score == 28
    assert rows[0].direction == "bullish"
    assert rows[0].reason == "It is a buyback"
    # The snapshot is patched in place (not dropped), keeping warm price/UW data.
    assert "META" in market_data._cache
    assert market_data._cache["META"][1].sec_significance is None


def test_sec_review_unknown_filing_is_404(client, monkeypatch, significance_store):
    _patch_filings(monkeypatch, _filing_info(("acc-a", 1, "http://d1")), _review_run)

    res = client.post(
        "/api/watchlist/META/sec-review",
        json={"url": "https://www.sec.gov/missing-index.htm"},
    )

    assert res.status_code == 404
    assert _score_rows(significance_store) == []


def test_sec_review_failure_leaves_the_score(client, monkeypatch, significance_store):
    def run(prompt: str, *, model=None, client=None) -> str:  # noqa: ARG001
        if "agree with the current analysis" in prompt:
            raise llm.LLMError("down")
        return '{"score": 82, "direction": "bearish", "reason": "treasury dilution"}'

    _patch_filings(monkeypatch, _filing_info(("acc-a", 1, "http://d1")), run)
    url = "https://www.sec.gov/acc-a-index.htm"

    res = client.post("/api/watchlist/META/sec-review", json={"url": url})

    assert res.status_code == 503
    rows = _score_rows(significance_store)
    assert len(rows) == 1
    assert rows[0].score == 82


def _snapshot_from_lookup(symbol: str) -> SymbolSnapshot:
    """Watchlist row source that honors the snapshot cache and the live SEC cell."""
    cached = market_data._cache_get(symbol)
    if cached is not None:
        return cached
    sig = sec_significance.lookup(symbol)
    built = replace(
        _snapshot(symbol),
        sec_filing_url=sig.url,
        sec_filing_form=sig.form,
        sec_filing_date=sig.date,
        sec_significance=sig.score,
        sec_significance_note=sig.note,
        sec_significance_direction=sig.direction,
        sec_filings=sig.filings,
        sec_combined_text=sig.combined_text,
    )
    market_data._cache_put(symbol, built)
    return built


def test_remove_sec_filing_drops_it_from_the_row(client, monkeypatch, significance_store):
    calls: list[str] = []

    def run(prompt: str, *, model=None, client=None) -> str:  # noqa: ARG001
        calls.append(prompt)
        if "Filing 1" in prompt:
            return (
                '{"related": true, "score": 74, "direction": "bearish",'
                ' "text": "They belong together."}'
            )
        if "http://d1" in prompt:
            return '{"score": 90, "direction": "bearish", "reason": "newest"}'
        if "http://d2" in prompt:
            return '{"score": 80, "direction": "bearish", "reason": "middle"}'
        return '{"score": 70, "direction": "bearish", "reason": "oldest"}'

    info = _filing_info(
        ("acc-a", 1, "http://d1"),
        ("acc-b", 2, "http://d2"),
        ("acc-c", 3, "http://d3"),
    )
    _patch_filings(monkeypatch, info, run)
    monkeypatch.setattr("app.services.market_data.get_snapshot", _snapshot_from_lookup)
    market_data.drop_snapshot("AAPL")
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    url = info.candidates[0].url

    before = client.get("/api/watchlist").json()[0]
    assert before["sec_significance"] == 90
    assert len(before["sec_filings"]) == 3

    brief = client.post("/api/watchlist/AAPL/sec-brief")
    assert brief.status_code == 200
    combined = client.get("/api/watchlist").json()[0]
    assert combined["sec_significance"] == 74
    assert combined["sec_combined_text"] == "They belong together."

    removed = client.post("/api/watchlist/AAPL/sec-filings/remove", json={"url": url})
    assert removed.status_code == 200
    assert removed.json()["sec_significance"] == 80
    again = client.post("/api/watchlist/AAPL/sec-filings/remove", json={"url": url})
    assert again.status_code == 200

    row = client.get("/api/watchlist").json()[0]
    assert row["sec_significance"] == 80
    assert row["sec_combined_text"] is None
    assert [filing["url"] for filing in row["sec_filings"]] == [
        info.candidates[1].url,
        info.candidates[2].url,
    ]
    with significance_store() as db:
        assert db.get(SecSignificanceScore, "acc-a") is not None
        assert db.get(SecDismissedFiling, "acc-a") is not None

    again_brief = client.post("/api/watchlist/AAPL/sec-brief")
    assert again_brief.status_code == 200
    assert "http://d1" not in calls[-1]
    assert "http://d2" in calls[-1]

    review = client.post("/api/watchlist/AAPL/sec-review", json={"url": url})
    assert review.status_code == 404
    missing = client.post(
        "/api/watchlist/AAPL/sec-filings/remove",
        json={"url": "https://www.sec.gov/missing-index.htm"},
    )
    assert missing.status_code == 404


def test_remove_all_sec_filings_blanks_the_cell(client, monkeypatch, significance_store):
    def run(prompt: str, *, model=None, client=None) -> str:  # noqa: ARG001
        if "http://d1" in prompt:
            return '{"score": 90, "direction": "bearish", "reason": "newest"}'
        if "http://d2" in prompt:
            return '{"score": 80, "direction": "bearish", "reason": "middle"}'
        return '{"score": 70, "direction": "bearish", "reason": "oldest"}'

    info = _filing_info(
        ("acc-a", 1, "http://d1"),
        ("acc-b", 2, "http://d2"),
        ("acc-c", 3, "http://d3"),
    )
    _patch_filings(monkeypatch, info, run)
    monkeypatch.setattr("app.services.market_data.get_snapshot", _snapshot_from_lookup)
    market_data.drop_snapshot("AAPL")
    client.post("/api/watchlist", json={"symbol": "AAPL"})

    before = client.get("/api/watchlist").json()[0]
    assert len(before["sec_filings"]) == 3

    urls = [cand.url for cand in info.candidates]
    removed = client.post("/api/watchlist/AAPL/sec-filings/remove-all", json={"urls": urls})
    assert removed.status_code == 200
    assert removed.json()["sec_significance"] is None
    assert removed.json()["sec_filings"] == []
    again = client.post("/api/watchlist/AAPL/sec-filings/remove-all", json={"urls": urls})
    assert again.status_code == 200

    row = client.get("/api/watchlist").json()[0]
    assert row["sec_significance"] is None
    assert row["sec_filings"] == []

    with significance_store() as db:
        for accession in ("acc-a", "acc-b", "acc-c"):
            assert db.get(SecSignificanceScore, accession) is not None
            assert db.get(SecDismissedFiling, accession) is not None


def test_sec_action_patches_snapshot_in_place_without_rebuild(
    client, monkeypatch, significance_store
):
    def run(prompt: str, *, model=None, client=None) -> str:  # noqa: ARG001
        if "http://d1" in prompt:
            return '{"score": 90, "direction": "bearish", "reason": "newest"}'
        return '{"score": 80, "direction": "bearish", "reason": "older"}'

    info = _filing_info(("acc-a", 1, "http://d1"), ("acc-b", 2, "http://d2"))
    _patch_filings(monkeypatch, info, run)
    monkeypatch.setattr("app.services.market_data.get_snapshot", _snapshot_from_lookup)
    market_data.drop_snapshot("AAPL")
    client.post("/api/watchlist", json={"symbol": "AAPL"})

    warm = market_data._cache["AAPL"][1]
    assert warm.sec_significance == 90
    assert warm.company == "Apple Inc."  # warm, non-SEC data is present

    url = info.candidates[0].url
    res = client.post("/api/watchlist/AAPL/sec-filings/remove", json={"url": url})
    assert res.status_code == 200
    assert res.json()["sec_significance"] == 80

    # Same object, mutated in place: SEC updated, price/identity untouched (no refetch).
    patched = market_data._cache["AAPL"][1]
    assert patched is warm
    assert patched.sec_significance == 80
    assert patched.company == "Apple Inc."
    assert patched.last == 190.0
