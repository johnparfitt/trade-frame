"""SEC filing significance scorer — fake LLM + fake EDGAR session, no network."""

from __future__ import annotations

from datetime import date, timedelta

import httpx
import pytest

from app.db.models import SecDismissedFiling, SecSignificanceScore
from app.services import edgar, ownership, sec_significance
from app.services.edgar import FilingInfo, FilingRef


@pytest.fixture(autouse=True)
def _clear_cache():
    sec_significance.clear_cache()
    edgar.clear_cache()
    yield
    sec_significance.clear_cache()
    edgar.clear_cache()


def _recent(days_ago: int = 0) -> str:
    """ISO filing date ``days_ago`` days before today (inside the recency window)."""
    return (date.today() - timedelta(days=days_ago)).isoformat()


class _Resp:
    def __init__(self, text: str):
        self.text = text

    def raise_for_status(self) -> None:
        pass


class _DocSession:
    def __init__(self, docs: dict[str, str]):
        self._docs = docs
        self.gets: list[str] = []

    def get(self, url: str, *, headers=None) -> _Resp:  # noqa: ARG002
        self.gets.append(url)
        return _Resp(self._docs.get(url, ""))


class _FakeLLM:
    """LLM client stub: returns whatever ``fn(prompt)`` yields; records calls."""

    def __init__(self, fn):
        self._fn = fn
        self.calls: list[str] = []

    def analyze(self, prompt: str, model: str) -> str:  # noqa: ARG002
        self.calls.append(prompt)
        return self._fn(prompt)


class _FakeSettings:
    def __init__(self, *, enabled=True, minimum=50, recent_days=3650):
        self.sec_significance_enabled = enabled
        self.sec_significance_min = minimum
        self.sec_significance_recent_days = recent_days
        self.llm_model = "test-model"


def _ref(form, d, accession, *, doc, items=()):
    return FilingRef(
        form=form,
        date=d,
        url=f"https://www.sec.gov/{accession}-index.htm",
        accession=accession,
        primary_doc="x.htm",
        doc_url=doc,
        items=items,
    )


# --- heuristic --------------------------------------------------------------


def test_heuristic_form_and_item_mapping():
    assert sec_significance._heuristic("8-K", ["2.02"]) == (25, "neutral", "results of operations")
    assert sec_significance._heuristic("8-K", ["3.02"]) == (
        70,
        "bearish",
        "unregistered equity sale (dilution)",
    )
    assert sec_significance._heuristic("8-K", []) == (35, "neutral", "current report (8-K)")
    assert sec_significance._heuristic("10-Q", [])[0] == 30
    assert sec_significance._heuristic("424B5", []) == (
        70,
        "bearish",
        "prospectus / offering (supply)",
    )
    assert sec_significance._heuristic("ZZZ", []) == sec_significance._DEFAULT_HEURISTIC


# --- evaluate ---------------------------------------------------------------


def test_evaluate_returns_highest_recent_above_threshold():
    cand = _ref("8-K", _recent(1), "acc1", doc="http://doc1")
    session = _DocSession({"http://doc1": "news about a large offering"})
    llm = _FakeLLM(
        lambda p: '{"score": 80, "direction": "bearish", "reason": "Priced $150M offering"}'
    )

    res = sec_significance.evaluate("T", [cand], session=session, llm_client=llm)

    assert res.score == 80
    assert res.direction == "bearish"
    assert res.url == cand.url
    assert res.form == "8-K"
    assert res.note.startswith("Significance 80/100 (bearish)")
    assert "Priced $150M offering" in res.note


def test_evaluate_skips_worthless_filing_above_a_real_one():
    junk = _ref("8-K", _recent(1), "accJunk", doc="http://junk")
    real = _ref("424B5", _recent(2), "accReal", doc="http://real")
    session = _DocSession({"http://junk": "JUNK routine", "http://real": "REAL offering"})
    llm = _FakeLLM(
        lambda p: (
            '{"score": 20, "reason": "routine"}'
            if "JUNK" in p
            else '{"score": 90, "direction": "bearish", "reason": "offering"}'
        )
    )

    res = sec_significance.evaluate("T", [junk, real], session=session, llm_client=llm)

    assert res.score == 90
    assert res.url == real.url
    assert len(llm.calls) == 2  # had to score the junk one before reaching the real one


def test_evaluate_blank_when_nothing_clears_threshold():
    a = _ref("10-Q", _recent(1), "a1", doc="http://a1")
    b = _ref("8-K", _recent(2), "a2", doc="http://a2")
    session = _DocSession({"http://a1": "routine", "http://a2": "routine"})
    llm = _FakeLLM(lambda p: '{"score": 30, "reason": "routine"}')

    res = sec_significance.evaluate("T", [a, b], session=session, llm_client=llm)

    assert res is sec_significance.EMPTY
    assert res.score is None


def test_evaluate_returns_every_in_window_qualifier():
    newest = _ref("424B5", _recent(1), "f1", doc="http://f1")
    junk = _ref("10-Q", _recent(3), "junk", doc="http://junk")
    older = _ref("8-K", _recent(8), "f2", doc="http://f2")
    session = _DocSession(
        {
            "http://f1": "FIRST offering",
            "http://junk": "routine quarterly",
            "http://f2": "SECOND offering",
        }
    )

    def respond(prompt: str) -> str:
        if "SECOND offering" in prompt:
            return '{"score": 77, "direction": "bearish", "reason": "second offering"}'
        if "routine quarterly" in prompt:
            return '{"score": 20, "reason": "routine"}'
        return '{"score": 85, "direction": "bearish", "reason": "first offering"}'

    llm = _FakeLLM(respond)
    res = sec_significance.evaluate("T", [newest, junk, older], session=session, llm_client=llm)

    assert res.score == 85
    assert res.url == newest.url
    assert "first offering" in (res.note or "")
    assert "second offering" not in (res.note or "")
    assert [(f.score, f.reason, f.url) for f in res.filings] == [
        (85, "first offering", newest.url),
        (77, "second offering", older.url),
    ]
    assert len(llm.calls) == 3  # the below-threshold filing is scored, then omitted


def test_evaluate_caches_by_accession():
    cand = _ref("424B5", _recent(1), "acc1", doc="http://doc1")
    session = _DocSession({"http://doc1": "offering"})
    llm = _FakeLLM(lambda p: '{"score": 70, "direction": "bearish", "reason": "offering"}')

    sec_significance.evaluate("T", [cand], session=session, llm_client=llm)
    sec_significance.evaluate("T", [cand], session=session, llm_client=llm)

    assert len(llm.calls) == 1  # second lookup served from the accession cache
    assert len(session.gets) == 1


class _ErrorSession:
    """Every document GET fails with ``status``; records calls."""

    def __init__(self, status: int):
        self._status = status
        self.gets: list[str] = []

    def get(self, url: str, *, headers=None):  # noqa: ARG002
        self.gets.append(url)
        request = httpx.Request("GET", url)
        return httpx.Response(self._status, request=request)


def test_transient_document_failure_falls_back_and_is_retried():
    cand = _ref("424B5", _recent(1), "acc1", doc="http://doc1")
    session = _ErrorSession(503)
    llm = _FakeLLM(lambda p: '{"score": 99, "reason": "x"}')

    first = sec_significance.evaluate("T", [cand], session=session, llm_client=llm)
    sec_significance.evaluate("T", [cand], session=session, llm_client=llm)

    assert first.score == 70  # 424B heuristic
    assert llm.calls == []
    assert len(session.gets) == 2  # not cached, so the next refresh retries


def test_permanent_document_failure_is_cached():
    cand = _ref("424B5", _recent(1), "acc1", doc="http://doc1")
    session = _ErrorSession(404)

    sec_significance.evaluate("T", [cand], session=session, llm_client=None)
    sec_significance.evaluate("T", [cand], session=session, llm_client=None)

    assert len(session.gets) == 1


def test_llm_score_survives_a_restart():
    cand = _ref("424B5", _recent(1), "acc1", doc="http://doc1")
    session = _DocSession({"http://doc1": "offering"})
    first_llm = _FakeLLM(lambda p: '{"score": 70, "direction": "bearish", "reason": "offering"}')
    sec_significance.evaluate("T", [cand], session=session, llm_client=first_llm)

    sec_significance.clear_cache()  # a restart drops the in-memory cache
    second_llm = _FakeLLM(lambda p: '{"score": 10, "reason": "x"}')
    res = sec_significance.evaluate("T", [cand], session=session, llm_client=second_llm)

    assert res.score == 70
    assert second_llm.calls == []
    assert len(session.gets) == 1


def test_stored_score_is_ignored_after_prompt_change(monkeypatch):
    cand = _ref("424B5", _recent(1), "acc1", doc="http://doc1")
    session = _DocSession({"http://doc1": "offering"})
    sec_significance.evaluate(
        "T", [cand], session=session, llm_client=_FakeLLM(lambda p: '{"score": 70, "reason": "a"}')
    )

    sec_significance.clear_cache()
    monkeypatch.setattr(sec_significance, "_prompt_key", lambda: "new-prompt")
    res = sec_significance.evaluate(
        "T", [cand], session=session, llm_client=_FakeLLM(lambda p: '{"score": 90, "reason": "b"}')
    )

    assert res.score == 90


def test_heuristic_fallback_is_not_stored():
    cand = _ref("424B5", _recent(1), "acc1", doc="http://doc1")
    session = _DocSession({"http://doc1": "offering"})
    # llm_client=None + no configured key -> heuristic.
    sec_significance.evaluate("T", [cand], session=session, llm_client=None)

    sec_significance.clear_cache()
    llm = _FakeLLM(lambda p: '{"score": 90, "direction": "bearish", "reason": "offering"}')
    res = sec_significance.evaluate("T", [cand], session=session, llm_client=llm)

    assert res.score == 90
    assert len(llm.calls) == 1


def test_store_outage_still_scores():
    def broken():
        raise RuntimeError("db locked")

    sec_significance.set_session_factory(broken)
    cand = _ref("424B5", _recent(1), "acc1", doc="http://doc1")
    session = _DocSession({"http://doc1": "offering"})
    llm = _FakeLLM(lambda p: '{"score": 80, "direction": "bearish", "reason": "offering"}')

    assert sec_significance.evaluate("T", [cand], session=session, llm_client=llm).score == 80


def test_evaluate_empty_candidates_is_blank():
    assert sec_significance.evaluate("T", []) is sec_significance.EMPTY


# --- recency gate -----------------------------------------------------------


def test_evaluate_ignores_filings_older_than_window():
    # Older than the default 30-day window: must be blank and never scored.
    cand = _ref("424B5", _recent(40), "accOld", doc="http://old")
    session = _DocSession({"http://old": "offering"})
    llm = _FakeLLM(lambda p: '{"score": 95, "direction": "bearish", "reason": "offering"}')

    res = sec_significance.evaluate("T", [cand], session=session, llm_client=llm)

    assert res is sec_significance.EMPTY
    assert llm.calls == []  # stale filing is never handed to the LLM
    assert session.gets == []


def test_evaluate_stops_scan_at_first_stale_candidate():
    # Newest-first: once a stale one is hit, the rest (older) are skipped too.
    fresh_junk = _ref("8-K", _recent(1), "fresh", doc="http://fresh")
    stale_real = _ref("424B5", _recent(31), "stale", doc="http://stale")
    session = _DocSession({"http://fresh": "routine", "http://stale": "offering"})
    llm = _FakeLLM(
        lambda p: (
            '{"score": 20, "reason": "routine"}'
            if "routine" in p
            else '{"score": 95, "direction": "bearish", "reason": "offering"}'
        )
    )

    res = sec_significance.evaluate("T", [fresh_junk, stale_real], session=session, llm_client=llm)

    assert res is sec_significance.EMPTY
    assert len(llm.calls) == 1  # only the fresh junk filing was scored
    assert "http://stale" not in session.gets


# --- direction --------------------------------------------------------------


def test_direction_defaults_to_neutral_when_model_omits_it():
    cand = _ref("8-K", _recent(1), "acc1", doc="http://doc1")
    session = _DocSession({"http://doc1": "big news"})
    llm = _FakeLLM(lambda p: '{"score": 80, "reason": "big"}')

    res = sec_significance.evaluate("T", [cand], session=session, llm_client=llm)

    assert res.direction == "neutral"
    assert "(neutral)" in res.note


def test_bullish_direction_propagates():
    cand = _ref("8-K", _recent(1), "acc1", doc="http://doc1")
    session = _DocSession({"http://doc1": "buyback"})
    llm = _FakeLLM(lambda p: '{"score": 75, "direction": "bullish", "reason": "$2B buyback"}')

    res = sec_significance.evaluate("T", [cand], session=session, llm_client=llm)

    assert res.direction == "bullish"


# --- fallbacks --------------------------------------------------------------


def test_malformed_llm_output_falls_back_to_heuristic():
    cand = _ref("424B5", _recent(1), "acc1", doc="http://doc1")
    session = _DocSession({"http://doc1": "offering text"})
    llm = _FakeLLM(lambda p: "sorry, I cannot comply")

    res = sec_significance.evaluate("T", [cand], session=session, llm_client=llm)

    assert res.score == 70  # 424B heuristic
    assert res.direction == "bearish"
    assert "supply" in res.note


def test_missing_key_falls_back_to_heuristic():
    cand = _ref("424B5", _recent(1), "acc1", doc="http://doc1")
    session = _DocSession({"http://doc1": "offering text"})

    # llm_client=None + no configured key -> llm.run raises -> heuristic.
    res = sec_significance.evaluate("T", [cand], session=session, llm_client=None)

    assert res.score == 70


def test_disabled_uses_heuristic_without_fetching(monkeypatch):
    monkeypatch.setattr(sec_significance, "get_settings", lambda: _FakeSettings(enabled=False))
    cand = _ref("424B5", _recent(1), "acc1", doc="http://doc1")

    called = _FakeLLM(lambda p: '{"score": 99, "reason": "x"}')
    res = sec_significance.evaluate("T", [cand], session=None, llm_client=called)

    assert res.score == 70  # heuristic, not the LLM's 99
    assert called.calls == []


def test_earnings_item_stays_below_threshold(monkeypatch):
    # Earnings (8-K 2.02) must never surface: heuristic keeps it well under 50.
    monkeypatch.setattr(sec_significance, "get_settings", lambda: _FakeSettings(enabled=False))
    cand = _ref("8-K", _recent(1), "accEarn", doc="http://earn", items=("2.02", "9.01"))

    res = sec_significance.evaluate("T", [cand], session=None, llm_client=None)

    assert res is sec_significance.EMPTY


# --- Form 4 / Form 144 ------------------------------------------------------


def _txn(
    code: str, shares: str | None = None, plan: str | None = None, *, derivative: bool = False
) -> str:
    tag = "derivativeTransaction" if derivative else "nonDerivativeTransaction"
    amounts = ""
    if shares is not None:
        amounts = (
            "<transactionAmounts><transactionShares>"
            f"<value>{shares}</value></transactionShares></transactionAmounts>"
        )
    flag = "" if plan is None else f"<aff10b5One>{plan}</aff10b5One>"
    return (
        f"<{tag}><transactionCoding><transactionCode>{code}</transactionCode>"
        f"</transactionCoding>{amounts}{flag}</{tag}>"
    )


def _form4(*transactions: str) -> str:
    return (
        "<ownershipDocument><nonDerivativeTable>"
        + "".join(transactions)
        + "</nonDerivativeTable></ownershipDocument>"
    )


def _form144(*, plan_date: str | None = None, units: tuple[str, ...] = ()) -> str:
    lots = "".join(
        f"<securitiesInformation><noOfUnitsSold>{n}</noOfUnitsSold></securitiesInformation>"
        for n in units
    )
    plan = ""
    if plan_date is not None:
        plan = (
            f"<noticeSignature><planAdoptionDates><planAdoptionDate>{plan_date}"
            "</planAdoptionDate></planAdoptionDates></noticeSignature>"
        )
    return f"<edgarSubmission>{lots}{plan}</edgarSubmission>"


def test_form4_purchase_is_bullish_even_when_planned():
    bought = ownership.classify("4", _form4(_txn("P", "12000", "1")))
    assert bought is not None
    assert bought.direction == "bullish"
    assert bought.reason == "Open-market purchase (P), 12,000 shares"


def test_form4_discretionary_sale_is_bearish():
    sold = ownership.classify("4", _form4(_txn("S", "8000", "0")))
    assert sold is not None
    assert sold.direction == "bearish"
    assert sold.reason == "Discretionary open-market sale (S), 8,000 shares"
    # A missing flag is not a plan.
    unflagged = ownership.classify("4/A", _form4(_txn("S", "8000")))
    assert unflagged is not None
    assert unflagged.direction == "bearish"


def test_form4_planned_sale_and_other_codes_are_dropped():
    assert ownership.classify("4", _form4(_txn("S", "8000", "1"))) is None
    assert ownership.classify("4", _form4(_txn("S", "8000", "true"))) is None
    assert ownership.classify("4", _form4(_txn("A", "100"))) is None
    assert ownership.classify("4", _form4(_txn("M", "100"), _txn("F", "40"))) is None
    assert ownership.classify("4", "not xml") is None


def test_form4_keeps_a_purchase_beside_a_planned_sale():
    xml = _form4(_txn("S", "5000", "1"), _txn("P", "1000", "0"))
    kept = ownership.classify("4", xml)
    assert kept is not None
    assert kept.direction == "bullish"
    assert kept.reason == "Open-market purchase (P), 1,000 shares"


def test_form4_with_a_purchase_and_a_discretionary_sale_is_neutral():
    xml = (
        "<ownershipDocument><nonDerivativeTable>"
        + _txn("P", "12000")
        + "</nonDerivativeTable>"
        + _txn("S", "8000", "0", derivative=True)
        + "</ownershipDocument>"
    )
    mixed = ownership.classify("4", xml)
    assert mixed is not None
    assert mixed.direction == "neutral"
    assert mixed.reason == (
        "Open-market purchase (P), 12,000 shares and discretionary sale (S), 8,000 shares"
    )


def test_form4_namespaced_plan_flag_drops_the_sale():
    xml = (
        '<ownershipDocument xmlns:n="urn:test"><n:nonDerivativeTransaction>'
        "<n:transactionCoding><n:transactionCode>S</n:transactionCode></n:transactionCoding>"
        "<n:transactionShares><n:value>10</n:value></n:transactionShares>"
        "<n:aff10b5One>1</n:aff10b5One>"
        "</n:nonDerivativeTransaction></ownershipDocument>"
    )
    assert ownership.classify("4", xml) is None


def test_form144_without_a_plan_date_is_a_discretionary_sale():
    kept = ownership.classify("144", _form144(units=("17087", "18000")))
    assert kept is not None
    assert kept.direction == "bearish"
    assert kept.reason == "Proposed sale (Form 144), 35,087 shares; not a 10b5-1 plan"
    blank_date = ownership.classify("144/A", _form144(plan_date="   ", units=("10",)))
    assert blank_date is not None
    assert blank_date.direction == "bearish"


def test_form144_with_a_plan_adoption_date_is_dropped():
    assert ownership.classify("144", _form144(plan_date="08/15/2022", units=("10",))) is None


def test_evaluate_surfaces_a_form4_without_calling_the_llm(monkeypatch):
    monkeypatch.setattr(sec_significance, "get_settings", lambda: _FakeSettings(minimum=80))
    cand = _ref("4", _recent(0), "buy", doc="http://buy")
    session = _DocSession({"http://buy": _form4(_txn("P", "12000", "0"))})
    llm = _FakeLLM(lambda _p: (_ for _ in ()).throw(AssertionError("llm")))

    res = sec_significance.evaluate(
        "T", [], session=session, llm_client=llm, ownership_filings=[cand]
    )

    assert res.score == 60
    assert res.direction == "bullish"
    assert res.form == "4"
    assert "12,000" in (res.note or "")
    assert llm.calls == []


def test_evaluate_merges_ownership_ahead_of_an_older_filing():
    form4 = _ref("4", _recent(0), "buy", doc="http://buy")
    eight = _ref("8-K", _recent(5), "eight", doc="http://eight")
    session = _DocSession(
        {
            "http://buy": _form4(_txn("S", "8000", "0")),
            "http://eight": "priced offering",
        }
    )
    llm = _FakeLLM(lambda _p: '{"score": 90, "direction": "bearish", "reason": "Priced offering"}')

    res = sec_significance.evaluate(
        "T", [eight], session=session, llm_client=llm, ownership_filings=[form4]
    )

    assert res.form == "4"
    assert res.score == 60
    assert [filing.form for filing in res.filings] == ["4", "8-K"]
    assert len(llm.calls) == 1
    assert "8000" not in llm.calls[0]


def test_evaluate_keeps_a_newer_filing_ahead_of_an_older_form4():
    form4 = _ref("4", _recent(4), "buy", doc="http://buy")
    eight = _ref("8-K", _recent(1), "eight", doc="http://eight")
    session = _DocSession({"http://buy": _form4(_txn("P", "10")), "http://eight": "buyback"})
    llm = _FakeLLM(lambda _p: '{"score": 75, "direction": "bullish", "reason": "Buyback"}')

    res = sec_significance.evaluate(
        "T", [eight], session=session, llm_client=llm, ownership_filings=[form4]
    )

    assert res.form == "8-K"
    assert [filing.form for filing in res.filings] == ["8-K", "4"]


def test_planned_sale_is_remembered_and_not_refetched():
    cand = _ref("4", _recent(1), "planned", doc="http://planned")
    session = _DocSession({"http://planned": _form4(_txn("S", "8000", "1"))})

    assert (
        sec_significance.evaluate("T", [], session=session, ownership_filings=[cand])
        is sec_significance.EMPTY
    )
    assert (
        sec_significance.evaluate("T", [], session=session, ownership_filings=[cand])
        is sec_significance.EMPTY
    )
    assert session.gets == ["http://planned"]


def test_transient_ownership_fetch_is_retried():
    class _Flaky:
        def __init__(self):
            self.gets: list[str] = []

        def get(self, url: str, *, headers=None) -> _Resp:  # noqa: ARG002
            self.gets.append(url)
            if len(self.gets) == 1:
                raise httpx.ConnectError("edgar down")
            return _Resp(_form4(_txn("P", "100")))

    cand = _ref("4", _recent(1), "flaky", doc="http://flaky")
    session = _Flaky()

    assert (
        sec_significance.evaluate("T", [], session=session, ownership_filings=[cand])
        is sec_significance.EMPTY
    )
    res = sec_significance.evaluate("T", [], session=session, ownership_filings=[cand])

    assert res.score == 60
    assert res.direction == "bullish"
    assert session.gets == ["http://flaky", "http://flaky"]


def test_stale_ownership_filing_is_not_fetched():
    cand = _ref("4", _recent(40), "old", doc="http://old")
    session = _DocSession({"http://old": _form4(_txn("P", "10"))})

    assert (
        sec_significance.evaluate("T", [], session=session, ownership_filings=[cand])
        is sec_significance.EMPTY
    )
    assert session.gets == []


def test_unparseable_ownership_xml_is_not_flagged_or_refetched():
    cand = _ref("144", _recent(1), "junk", doc="http://junk")
    session = _DocSession({"http://junk": "this is not xml"})

    assert (
        sec_significance.evaluate("T", [], session=session, ownership_filings=[cand])
        is sec_significance.EMPTY
    )
    assert (
        sec_significance.evaluate("T", [], session=session, ownership_filings=[cand])
        is sec_significance.EMPTY
    )
    assert session.gets == ["http://junk"]


def test_parse_llm_json_handles_fences_and_direction():
    assert sec_significance._parse_llm_json(
        '```json\n{"score": 72, "direction": "bearish", "reason": "x"}\n```'
    ) == (72, "bearish", "x")
    # Missing/invalid direction normalizes to neutral.
    assert sec_significance._parse_llm_json('{"score": 72, "reason": "x"}') == (72, "neutral", "x")
    assert sec_significance._parse_llm_json(
        '{"score": 72, "direction": "sideways", "reason": "x"}'
    ) == (72, "neutral", "x")
    assert sec_significance._parse_llm_json("no json here") is None


def _scored_text(prompt: str) -> str:
    if "newest offering" in prompt:
        return '{"score": 90, "direction": "bearish", "reason": "newest"}'
    if "middle shelf" in prompt:
        return '{"score": 80, "direction": "bearish", "reason": "middle"}'
    return '{"score": 70, "direction": "bearish", "reason": "oldest"}'


def test_remove_one_of_three_changes_the_headline_and_stays_gone(monkeypatch, significance_store):
    newest = _ref("8-K", _recent(1), "new", doc="http://new")
    middle = _ref("8-K", _recent(2), "mid", doc="http://mid")
    oldest = _ref("8-K", _recent(3), "old", doc="http://old")
    filings = [newest, middle, oldest]
    session = _DocSession(
        {
            "http://new": "newest offering",
            "http://mid": "middle shelf",
            "http://old": "oldest registration",
        }
    )
    llm = _FakeLLM(_scored_text)
    info = FilingInfo(ok=True, found=True, candidates=tuple(filings), cik=1)
    monkeypatch.setattr(sec_significance.edgar, "get_filings", lambda symbol, session=None: info)

    first = sec_significance.evaluate("T", filings, session=session, llm_client=llm)
    assert first.score == 90
    assert [filing.url for filing in first.filings] == [newest.url, middle.url, oldest.url]
    assert len(llm.calls) == 3

    sec_significance.remove_filing("T", newest.url, session=session)
    sec_significance.remove_filing("T", newest.url, session=session)
    kept = sec_significance.evaluate("T", filings, session=session, llm_client=llm)
    assert kept.score == 80
    assert [filing.url for filing in kept.filings] == [middle.url, oldest.url]
    assert len(llm.calls) == 3

    with significance_store() as db:
        assert db.get(SecSignificanceScore, "new") is not None
        assert db.get(SecDismissedFiling, "new") is not None
        assert db.get(SecDismissedFiling, "mid") is None

    sec_significance.clear_cache()
    later = sec_significance.evaluate("T", filings, session=session, llm_client=llm)
    assert later.score == 80
    assert newest.url not in [filing.url for filing in later.filings]
    assert len(llm.calls) == 3

    sec_significance.remove_filing("T", middle.url, session=session)
    sec_significance.remove_filing("T", oldest.url, session=session)
    assert (
        sec_significance.evaluate("T", filings, session=session, llm_client=llm)
        is sec_significance.EMPTY
    )


def test_remove_skips_an_ownership_filing_before_fetch(monkeypatch):
    cand = _ref("4", _recent(0), "buy", doc="http://buy")
    session = _DocSession({"http://buy": _form4(_txn("P", "12000", "0"))})
    info = FilingInfo(ok=True, found=True, ownership=(cand,), cik=1)
    monkeypatch.setattr(sec_significance.edgar, "get_filings", lambda symbol, session=None: info)

    sec_significance.remove_filing("T", cand.url, session=session)
    res = sec_significance.evaluate("T", [], session=session, ownership_filings=[cand])

    assert res is sec_significance.EMPTY
    assert session.gets == []
