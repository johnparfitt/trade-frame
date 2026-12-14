import { useState, type MouseEvent as ReactMouseEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useQueryClient } from "@tanstack/react-query";
import {
  applySecReview,
  removeSecFiling,
  secBrief,
  secReview,
  type SecBrief,
  type SecFiling,
  type SecReview,
  type WatchlistRow,
} from "../../api";
import { significanceClass } from "./format";
import { usePopover, popoverStyle } from "./usePopover";
import { useSeenFilings } from "./useSeenFilings";

const RECENT_DAYS = 7;

function daysSinceFiling(iso: string | null): number | null {
  if (!iso) return null;
  const parts = iso.split("-");
  if (parts.length !== 3) return null;
  const [y, m, d] = parts.map((p) => parseInt(p, 10));
  const filed = new Date(y, m - 1, d).getTime();
  const now = new Date();
  const todayMidnight = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  return Math.round((todayMidnight - filed) / 86_400_000);
}

// SEC cell: blank unless a filing cleared the significance bar. Shows the newest
// score (color-coded) and a pulsing dot while any filing from the last 7 days
// is unseen. Clicking the score opens the list and does not call the model.
// Review, inside that list, sends one filing for a second read. Analyze
// together reads the scored filings as a set. When they bear on each other,
// the cell and this popup show that one score and paragraph instead of the
// scored filings. Mark as read (and a successful Analyze together) marks every
// filing in the cell seen and removes the dot. Remove drops that one filing
// for good; the rest stay, and the cell blanks when none remain.
export function SecCell({ row }: { row: WatchlistRow }) {
  const { isSeen, markSeen, markSeenMany } = useSeenFilings();
  const filings = row.sec_filings ?? [];
  if (row.sec_significance == null || !row.sec_filing_url) return <>—</>;

  const listed = filings.length > 0 ? filings : [loneFiling(row)];

  function markRowRead() {
    markSeenMany([row.sec_filing_url!, ...listed.map((filing) => filing.url)]);
  }

  const alerting = listed.some((filing) => {
    const age = daysSinceFiling(filing.date);
    return age != null && age >= 0 && age <= RECENT_DAYS && !isSeen(filing.url);
  });

  const dot = alerting ? (
    <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-sky-400" aria-hidden />
  ) : null;

  return (
    <SecFilingsMenu
      row={row}
      filings={listed}
      score={row.sec_significance}
      note={row.sec_significance_note}
      adornment={dot}
      markSeen={markSeen}
      markRowRead={markRowRead}
    />
  );
}

function SecFilingsMenu({
  row,
  filings,
  score,
  note,
  adornment,
  markSeen,
  markRowRead,
}: {
  row: WatchlistRow;
  filings: SecFiling[];
  score: number;
  note: string | null;
  adornment?: ReactNode;
  markSeen: (id: string) => void;
  markRowRead: () => void;
}) {
  const { open, setOpen, pos, buttonRef, panelRef, toggle: openToggle } = usePopover(320);
  const [tip, setTip] = useState<{ x: number; y: number } | null>(null);
  const queryClient = useQueryClient();
  const [brief, setBrief] = useState<SecBrief | null>(null);
  const [briefError, setBriefError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [removingUrl, setRemovingUrl] = useState<string | null>(null);
  const colorClass = significanceClass(row.sec_significance_direction, score);
  const noteLines = (note ?? "").split("\n").filter(Boolean);

  function showTip(event: ReactMouseEvent<HTMLButtonElement>) {
    if (open) return;
    const rect = event.currentTarget.getBoundingClientRect();
    setTip({ x: Math.min(rect.right, window.innerWidth - 8), y: rect.bottom + 4 });
  }

  function toggle() {
    setTip(null);
    openToggle();
  }

  const combined = brief?.related
    ? { text: brief.text, score: brief.score, direction: brief.direction }
    : row.sec_combined_text
      ? { text: row.sec_combined_text, score, direction: row.sec_significance_direction }
      : null;

  async function removeFiling(url: string) {
    if (removingUrl) return;
    setRemovingUrl(url);
    setBriefError(null);
    try {
      await removeSecFiling(row.symbol, url);
      setBrief(null);
      await queryClient.invalidateQueries({ queryKey: ["watchlist"] });
    } catch (err) {
      setBriefError(err instanceof Error ? err.message : "Remove failed");
    } finally {
      setRemovingUrl(null);
    }
  }

  async function analyze() {
    setBusy(true);
    setBriefError(null);
    try {
      const result = await secBrief(row.symbol);
      setBrief(result);
      markRowRead();
      if (result.related) {
        await queryClient.invalidateQueries({ queryKey: ["watchlist"] });
      }
    } catch (err) {
      setBriefError(err instanceof Error ? err.message : "Analysis failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        className="inline-flex items-center justify-end gap-1 hover:underline"
        aria-label="Significant SEC filings"
        aria-expanded={open}
        onClick={toggle}
        onMouseEnter={showTip}
        onMouseMove={showTip}
        onMouseLeave={() => setTip(null)}
      >
        {adornment}
        {score}
      </button>
      {!open &&
        tip &&
        noteLines.length > 0 &&
        createPortal(
          <div
            className="pointer-events-none fixed z-50 w-max max-w-xl -translate-x-full rounded-md border border-slate-700 bg-slate-900/95 px-3 py-2 text-left text-xs leading-relaxed shadow-xl"
            style={{ left: tip.x, top: tip.y }}
          >
            {noteLines.map((line, i) =>
              i === 0 ? (
                <div key={i} className={`mb-1 font-semibold ${colorClass}`}>
                  {line}
                </div>
              ) : (
                <div key={i} className="text-slate-300">
                  {line}
                </div>
              ),
            )}
          </div>,
          document.body,
        )}
      {open &&
        pos &&
        createPortal(
          <div
            ref={panelRef}
            className="fixed z-50 flex max-h-[min(24rem,70vh)] w-max max-w-md -translate-x-full flex-col rounded-md border border-slate-700 bg-slate-900/95 text-left text-xs leading-relaxed shadow-xl"
            style={popoverStyle(pos)}
          >
            <div className="min-h-0 overflow-y-auto px-3 py-2">
              {combined ? (
                <>
                  <div className="mb-1 font-semibold text-slate-200">Combined read</div>
                  <p>
                    <span className={significanceClass(combined.direction, combined.score)}>
                      {combined.score}
                    </span>
                    {combined.direction && (
                      <span className="text-slate-400"> {combined.direction}</span>
                    )}
                  </p>
                  <p className="mt-1 whitespace-pre-wrap text-slate-200">{combined.text}</p>
                </>
              ) : (
                <div className="mb-1 font-semibold text-slate-200">
                  Significant filings, 30 days
                </div>
              )}
              {filings.length > 0 && (
                <>
                  {combined && (
                    <div className="mb-1 mt-3 font-semibold text-slate-200">Filings</div>
                  )}
                  <ul className="space-y-2">
                    {filings.map((filing) => (
                      <li key={filing.url}>
                        <a
                          href={filing.url}
                          target="_blank"
                          rel="noreferrer"
                          className="hover:underline"
                          onClick={() => markSeen(filing.url)}
                        >
                          <span className={significanceClass(filing.direction, filing.score)}>
                            {filing.score}
                          </span>
                          <span className="text-slate-400">
                            {" "}
                            {filing.form} · {filing.date}
                          </span>
                        </a>
                        <div className="text-slate-300">{filing.reason}</div>
                        <div className="mt-1 flex flex-wrap gap-2">
                          <button
                            type="button"
                            className="rounded border border-rose-900 px-2 py-1 text-rose-300 hover:bg-slate-800 disabled:opacity-50"
                            disabled={removingUrl !== null}
                            onClick={() => removeFiling(filing.url)}
                          >
                            {removingUrl === filing.url ? "Removing…" : "Remove"}
                          </button>
                        </div>
                        <FilingReview symbol={row.symbol} filing={filing} />
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-slate-800 px-3 py-2">
              {filings.length > 1 &&
                !combined &&
                (brief ? (
                  <p className="w-full whitespace-pre-wrap text-slate-200">{brief.text}</p>
                ) : (
                  <button
                    type="button"
                    className="rounded border border-slate-600 px-2 py-1 text-slate-200 hover:bg-slate-800 disabled:opacity-50"
                    disabled={busy}
                    onClick={analyze}
                  >
                    {busy ? "Analyzing…" : "Analyze together"}
                  </button>
                ))}
              <button
                type="button"
                className="rounded border border-slate-600 px-2 py-1 text-slate-200 hover:bg-slate-800"
                onMouseDown={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  markRowRead();
                  setOpen(false);
                }}
              >
                Mark as read
              </button>
              {briefError && <p className="w-full text-amber-400">{briefError}</p>}
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}

function loneFiling(row: WatchlistRow): SecFiling {
  return {
    score: row.sec_significance ?? 0,
    direction: row.sec_significance_direction ?? "neutral",
    reason: row.sec_significance_note ?? "",
    form: row.sec_filing_form ?? "",
    date: row.sec_filing_date ?? "",
    url: row.sec_filing_url ?? "",
  };
}

function useFilingReview(symbol: string, url: string) {
  const queryClient = useQueryClient();
  const [review, setReview] = useState<SecReview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [applying, setApplying] = useState(false);

  async function run() {
    if (busy) return;
    setBusy(true);
    setError(null);
    setReview(null);
    try {
      setReview(await secReview(symbol, url));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Review failed");
    } finally {
      setBusy(false);
    }
  }

  async function apply() {
    if (!review) return;
    setApplying(true);
    setError(null);
    try {
      await applySecReview(symbol, {
        url,
        score: review.score,
        direction: review.direction,
        reason: review.reason,
      });
      await queryClient.invalidateQueries({ queryKey: ["watchlist"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not replace the score");
      setApplying(false);
    }
  }

  return {
    review,
    error,
    busy,
    applying,
    run,
    apply,
    keep() {
      setReview(null);
      setError(null);
    },
  };
}

function FilingReviewState({ state }: { state: ReturnType<typeof useFilingReview> }) {
  const { review, error, busy, applying } = state;
  if (review) {
    return (
      <div className="mt-1 space-y-1">
        <p>
          <span className="text-slate-400">{review.agrees ? "Agrees. " : "Disagrees. "}</span>
          <span className={significanceClass(review.direction, review.score)}>{review.score}</span>
          <span className="text-slate-400"> {review.direction}</span>
        </p>
        <p className="text-slate-200">{review.reason}</p>
        <p className="text-slate-300">Replace the stored score and reason with this?</p>
        {!review.will_show && (
          <p className="text-amber-400">
            This score is at or below the cutoff, so the filing leaves the column.
          </p>
        )}
        <div className="flex gap-2">
          <button
            type="button"
            className="rounded border border-slate-600 px-2 py-1 text-slate-200 hover:bg-slate-800 disabled:opacity-50"
            disabled={applying}
            onClick={state.apply}
          >
            {applying ? "Replacing…" : "Replace"}
          </button>
          <button
            type="button"
            className="rounded border border-slate-600 px-2 py-1 text-slate-200 hover:bg-slate-800 disabled:opacity-50"
            disabled={applying}
            onClick={state.keep}
          >
            Keep current
          </button>
        </div>
        {error && <p className="text-amber-400">{error}</p>}
      </div>
    );
  }

  return (
    <div className="mt-1">
      {busy && <p className="text-slate-400">Reviewing…</p>}
      {error && <p className="text-amber-400">{error}</p>}
      {!busy && error && (
        <button
          type="button"
          className="mt-1 rounded border border-slate-600 px-2 py-1 text-slate-200 hover:bg-slate-800"
          onClick={state.run}
        >
          Try again
        </button>
      )}
    </div>
  );
}

function FilingReview({ symbol, filing }: { symbol: string; filing: SecFiling }) {
  const state = useFilingReview(symbol, filing.url);
  if (state.review || state.busy || state.error) {
    return <FilingReviewState state={state} />;
  }
  return (
    <div className="mt-1">
      <button
        type="button"
        className="rounded border border-slate-600 px-2 py-1 text-slate-200 hover:bg-slate-800"
        onClick={state.run}
      >
        Review
      </button>
    </div>
  );
}
