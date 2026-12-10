import { createPortal } from "react-dom";
import { type WatchlistRow } from "../../api";
import { fmtAnalyst } from "./format";
import { usePopover, popoverStyle } from "./usePopover";
import { useSeenUpgrades } from "./useSeenFilings";

// Analysts cell: upgrades minus downgrades over 60 days. A pulsing dot means
// an upgrade in that window has not been acknowledged. Clicking the number
// opens the list and does not clear the dot. Mark as read marks every current
// upgrade for this symbol seen. Downgrades never light the dot. A failed
// lookup stays a dash.
export function AnalystCell({ row }: { row: WatchlistRow }) {
  const { isSeen, markSeenMany } = useSeenUpgrades();
  const { open, setOpen, pos, buttonRef, panelRef, toggle } = usePopover(240);
  const ids = row.analyst_upgrades ?? [];
  const actions = row.analyst_actions ?? [];
  const unseen = ids.some((id) => !isSeen(id));

  if (row.analyst_net == null) return <>—</>;

  function markRead() {
    markSeenMany(ids);
    setOpen(false);
  }

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        className="inline-flex items-center justify-end gap-1 hover:underline"
        aria-label="Analyst upgrades and downgrades"
        aria-expanded={open}
        onClick={toggle}
      >
        {unseen ? (
          <span
            className="inline-block h-2 w-2 animate-pulse rounded-full bg-sky-400"
            aria-hidden
          />
        ) : null}
        {fmtAnalyst(row.analyst_net)}
      </button>
      {open &&
        pos &&
        createPortal(
          <div
            ref={panelRef}
            className="fixed z-50 flex max-h-[min(24rem,70vh)] w-max max-w-sm -translate-x-full flex-col rounded-md border border-slate-700 bg-slate-900/95 text-left text-xs leading-relaxed shadow-xl"
            style={popoverStyle(pos)}
          >
            <div className="min-h-0 overflow-y-auto px-3 py-2">
              <div className="mb-1 font-semibold text-slate-200">Analysts, 60 days</div>
              {actions.length === 0 ? (
                <p className="text-slate-400">No upgrades or downgrades.</p>
              ) : (
                <ul className="space-y-1">
                  {actions.map((action, index) => (
                    <li key={`${action.action}-${action.name}-${action.date}-${index}`}>
                      <span
                        className={
                          action.action === "downgraded" ? "text-rose-400" : "text-emerald-400"
                        }
                      >
                        {action.action === "downgraded" ? "Downgrade" : "Upgrade"}
                      </span>
                      <span className="text-slate-200"> {action.name}</span>
                      <span className="text-slate-400"> · {action.date}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div className="border-t border-slate-800 px-3 py-2">
              <button
                type="button"
                className="rounded border border-slate-600 px-2 py-1 text-slate-200 hover:bg-slate-800"
                onMouseDown={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  markRead();
                }}
              >
                Mark as read
              </button>
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}
