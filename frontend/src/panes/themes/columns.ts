import type { ThemeRow } from "./api";

export type SortDir = "asc" | "desc";
export type SortKey = keyof ThemeRow;

export type Column = {
  key: SortKey;
  label: string;
  width: number;
  numeric?: boolean;
  truncate?: boolean;
};

export const ALL_COLUMNS: Column[] = [
  { key: "symbol", label: "Symbol", width: 10 },
  { key: "name", label: "Name", width: 32, truncate: true },
  { key: "today", label: "Today", width: 12, numeric: true },
  { key: "week", label: "W", width: 12, numeric: true },
  { key: "month", label: "M", width: 12, numeric: true },
  { key: "three_month", label: "3M", width: 12, numeric: true },
];

export function compare(a: ThemeRow, b: ThemeRow, key: SortKey, dir: SortDir): number {
  const av = a[key];
  const bv = b[key];
  if (av == null && bv == null) return 0;
  if (av == null) return 1;
  if (bv == null) return -1;
  const result =
    typeof av === "number" && typeof bv === "number"
      ? av - bv
      : String(av).localeCompare(String(bv));
  return dir === "asc" ? result : -result;
}

export function fmtReturn(value: number | null): string {
  if (value == null) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(2)}%`;
}
