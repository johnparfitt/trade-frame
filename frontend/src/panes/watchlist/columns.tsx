/* eslint-disable react-refresh/only-export-components --
   This is the column registry (data + JSX render fns), not a component module;
   fast-refresh does not apply. The cells live in AnalystCell.tsx / SecCell.tsx. */
import { type ReactNode } from "react";
import { type WatchlistRow } from "../../api";
import { type SortKey } from "./sort";
import { AnalystCell } from "./AnalystCell";
import { SecCell } from "./SecCell";
import {
  analystClass,
  fmtAtrPct50,
  fmtDaysToCover,
  fmtEarnings,
  fmtFloatShares,
  fmtLast,
  fmtPct,
  fmtPctOne,
  fmtRange,
  fmtRvol,
  fmtVolume,
  pctClass,
  significanceClass,
} from "./format";

export interface Column {
  key: SortKey;
  label: string;
  numeric?: boolean;
  truncate?: boolean;
  width: number; // relative weight for proportional column sizing
  render: (row: WatchlistRow) => ReactNode;
  cellClassName?: (row: WatchlistRow) => string;
  title?: (row: WatchlistRow) => string | undefined;
}

export const REMOVE_COL_WIDTH = 44;

export const ALL_COLUMNS: Column[] = [
  {
    key: "symbol",
    label: "Symbol",
    width: 76,
    render: (r) => r.symbol,
    cellClassName: () => "font-semibold text-slate-100",
  },
  {
    key: "company",
    label: "Company",
    truncate: true,
    width: 220,
    render: (r) =>
      r.error ? <span className="text-amber-400">{r.error}</span> : (r.company ?? "—"),
    cellClassName: () => "text-slate-300",
    title: (r) => r.company ?? undefined,
  },
  {
    key: "industry",
    label: "Industry",
    truncate: true,
    width: 190,
    render: (r) => r.industry ?? "—",
    cellClassName: () => "text-slate-400",
    title: (r) => r.industry ?? undefined,
  },
  {
    key: "last",
    label: "Last",
    numeric: true,
    width: 88,
    render: (r) => fmtLast(r.last),
    cellClassName: () => "text-slate-100",
  },
  {
    key: "pct_change",
    label: "%Chg",
    numeric: true,
    width: 96,
    render: (r) => fmtPct(r.pct_change),
    cellClassName: (r) => pctClass(r.pct_change),
  },
  {
    key: "avg_volume",
    label: "AvgVol",
    numeric: true,
    width: 96,
    render: (r) => fmtVolume(r.avg_volume),
    cellClassName: () => "text-slate-300",
  },
  {
    key: "rvol",
    label: "RVOL",
    numeric: true,
    width: 84,
    render: (r) => fmtRvol(r.rvol),
    cellClassName: () => "text-slate-300",
  },
  {
    key: "adr_pct",
    label: "ADR%",
    numeric: true,
    width: 84,
    render: (r) => fmtPctOne(r.adr_pct),
    cellClassName: () => "text-slate-300",
  },
  {
    key: "atr_pct_50",
    label: "%ATR 50",
    numeric: true,
    width: 84,
    render: (r) => fmtAtrPct50(r.atr_pct_50),
    cellClassName: (r) => pctClass(r.atr_pct_50),
  },
  {
    key: "range_pct_52w",
    label: "%52w",
    numeric: true,
    width: 76,
    render: (r) => fmtRange(r.range_pct_52w),
    cellClassName: () => "text-slate-300",
  },
  {
    key: "float_shares",
    label: "Float",
    numeric: true,
    width: 84,
    render: (r) => fmtFloatShares(r.float_shares),
    cellClassName: () => "text-slate-300",
  },
  {
    key: "short_pct_float",
    label: "Float Short",
    numeric: true,
    width: 92,
    render: (r) => fmtPctOne(r.short_pct_float),
    cellClassName: () => "text-slate-300",
  },
  {
    key: "days_to_cover",
    label: "DTC",
    numeric: true,
    width: 72,
    render: (r) => fmtDaysToCover(r.days_to_cover),
    cellClassName: () => "text-slate-300",
    title: () => "Days to Cover",
  },
  {
    key: "gamma_magnet",
    label: "Gamma Magnet",
    numeric: true,
    width: 92,
    render: (r) => fmtLast(r.gamma_magnet),
    cellClassName: () => "text-slate-300",
    title: () => "Strike with the largest-magnitude net gamma (the strongest pin)",
  },
  {
    key: "next_earnings",
    label: "Earnings",
    numeric: true,
    width: 92,
    render: (r) => fmtEarnings(r.next_earnings).label,
    cellClassName: (r) => (fmtEarnings(r.next_earnings).soon ? "text-amber-400" : "text-slate-300"),
  },
  {
    key: "analyst_net",
    label: "Analysts",
    numeric: true,
    width: 80,
    render: (r) => <AnalystCell row={r} />,
    cellClassName: (r) => analystClass(r.analyst_net),
    title: () => "Upgrades minus downgrades from the tracked analysts, last 60 days",
  },
  {
    key: "sec_significance",
    label: "SEC",
    numeric: true,
    width: 72,
    render: (r) => <SecCell row={r} />,
    cellClassName: (r) => significanceClass(r.sec_significance_direction, r.sec_significance),
  },
];

export const ALL_KEYS = ALL_COLUMNS.map((c) => c.key);
