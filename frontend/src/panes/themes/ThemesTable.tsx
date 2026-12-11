import type { ThemeRow } from "./api";
import { returnColor } from "./color";
import { ALL_COLUMNS, fmtReturn, type SortDir, type SortKey } from "./columns";

function SortIcon({ state }: { state: "none" | "asc" | "desc" }) {
  return (
    <span className="ml-1 inline-flex w-2 flex-col items-center justify-center align-middle leading-none">
      {state === "none" ? (
        <>
          <span className="text-[7px] leading-none text-slate-600">▲</span>
          <span className="text-[7px] leading-none text-slate-600">▼</span>
        </>
      ) : (
        <span className="text-[9px] leading-none text-slate-200">
          {state === "asc" ? "▲" : "▼"}
        </span>
      )}
    </span>
  );
}

function extent(rows: ThemeRow[], key: SortKey): { min: number; max: number } | null {
  let min = Infinity;
  let max = -Infinity;
  for (const row of rows) {
    const value = row[key];
    if (typeof value !== "number") continue;
    if (value < min) min = value;
    if (value > max) max = value;
  }
  if (min === Infinity) return null;
  return { min, max };
}

export default function ThemesTable({
  rows,
  sortKey,
  sortDir,
  onSort,
}: {
  rows: ThemeRow[];
  sortKey: SortKey;
  sortDir: SortDir;
  onSort: (key: SortKey) => void;
}) {
  const totalWeight = ALL_COLUMNS.reduce((sum, col) => sum + col.width, 0);
  const colPct = (weight: number) => `${(weight / totalWeight) * 100}%`;
  const scales = new Map(ALL_COLUMNS.map((col) => [col.key, extent(rows, col.key)]));

  return (
    <div className="overflow-hidden rounded-lg border border-slate-800">
      <table className="w-full table-fixed text-left text-sm">
        <colgroup>
          {ALL_COLUMNS.map((col) => (
            <col key={col.key} style={{ width: colPct(col.width) }} />
          ))}
        </colgroup>
        <thead className="bg-slate-900 text-slate-400">
          <tr>
            {ALL_COLUMNS.map((col) => (
              <th
                key={col.key}
                onClick={() => onSort(col.key)}
                className="cursor-pointer select-none px-3 py-2 font-medium hover:text-slate-200"
              >
                <span
                  className={`flex items-center ${col.numeric ? "justify-end" : "justify-start"}`}
                >
                  <span className="truncate">{col.label}</span>
                  <SortIcon state={sortKey === col.key ? sortDir : "none"} />
                </span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800">
          {rows.map((row) => (
            <tr key={row.symbol} className="hover:bg-slate-900/50">
              {ALL_COLUMNS.map((col) => {
                const value = row[col.key];
                const scale = scales.get(col.key);
                const color =
                  col.numeric && typeof value === "number" && scale
                    ? returnColor(value, scale.min, scale.max)
                    : undefined;
                const text = col.numeric
                  ? fmtReturn(typeof value === "number" ? value : null)
                  : value == null
                    ? "—"
                    : String(value);
                return (
                  <td
                    key={col.key}
                    title={col.truncate && typeof value === "string" ? value : undefined}
                    className={`px-3 py-2 ${
                      col.numeric
                        ? `whitespace-nowrap text-right tabular-nums ${color ? "" : "text-slate-500"}`
                        : col.truncate
                          ? `max-w-0 truncate text-left ${value ? "text-slate-300" : "text-slate-500"}`
                          : "whitespace-nowrap text-left font-semibold text-slate-100"
                    }`}
                    style={color ? { color } : undefined}
                  >
                    {text}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
