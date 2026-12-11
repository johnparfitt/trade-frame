import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getThemes, refreshThemes, type ThemeGroup } from "./api";
import ThemesTable from "./ThemesTable";
import { compare, type SortDir, type SortKey } from "./columns";

const VIEWS = [
  { id: "all", label: "All" },
  { id: "market", label: "Market" },
  { id: "sectors", label: "Sectors" },
  { id: "industries", label: "Industries" },
  { id: "countries", label: "Countries" },
];

type SortState = { key: SortKey; dir: SortDir };

const DEFAULT_SORT: SortState = { key: "today", dir: "desc" };

export default function ThemesPane() {
  const queryClient = useQueryClient();
  const [view, setView] = useState("all");
  const [sorts, setSorts] = useState<Record<string, SortState>>({});
  const [actionError, setActionError] = useState<string | null>(null);

  const boardQuery = useQuery({
    queryKey: ["themes"],
    queryFn: getThemes,
  });

  const refreshMutation = useMutation({
    mutationFn: refreshThemes,
    onSuccess: (board) => {
      setActionError(null);
      queryClient.setQueryData(["themes"], board);
    },
    onError: (err: Error) => setActionError(err.message),
  });

  const refreshing = boardQuery.isFetching || refreshMutation.isPending;
  const groups = boardQuery.data?.groups ?? [];
  const visible = view === "all" ? groups : groups.filter((group) => group.id === view);

  function onSort(groupId: string, key: SortKey) {
    setSorts((prev) => {
      const current = prev[groupId] ?? DEFAULT_SORT;
      const next: SortState =
        current.key === key
          ? { key, dir: current.dir === "asc" ? "desc" : "asc" }
          : { key, dir: key === "symbol" || key === "name" ? "asc" : "desc" };
      if (view !== "all") return { ...prev, [groupId]: next };
      const shared: Record<string, SortState> = { ...prev };
      for (const group of groups) shared[group.id] = next;
      return shared;
    });
  }

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={() => refreshMutation.mutate()}
          disabled={refreshing}
          className="rounded-md bg-sky-600 px-4 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {refreshing ? "Refreshing…" : "Refresh"}
        </button>
        <div className="flex flex-wrap gap-1">
          {VIEWS.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setView(item.id)}
              className={`rounded-md px-3 py-1.5 text-sm ${
                view === item.id
                  ? "bg-slate-100 font-medium text-slate-900"
                  : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
        {actionError && <span className="text-sm text-rose-400">{actionError}</span>}
      </div>

      {boardQuery.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {boardQuery.isError && (
        <p className="text-sm text-rose-400">
          {boardQuery.error instanceof Error ? boardQuery.error.message : "Failed to load themes."}
        </p>
      )}
      <div className="space-y-8">
        {visible.map((group) => (
          <ThemeSection
            key={group.id}
            group={group}
            sort={sorts[group.id] ?? DEFAULT_SORT}
            onSort={(key) => onSort(group.id, key)}
          />
        ))}
      </div>
    </div>
  );
}

function ThemeSection({
  group,
  sort,
  onSort,
}: {
  group: ThemeGroup;
  sort: SortState;
  onSort: (key: SortKey) => void;
}) {
  const rows = useMemo(() => {
    const list = [...group.rows];
    list.sort((a, b) => compare(a, b, sort.key, sort.dir));
    return list;
  }, [group.rows, sort.key, sort.dir]);

  return (
    <section>
      <h2 className="mb-2 text-sm font-medium text-slate-300">{group.label}</h2>
      <ThemesTable rows={rows} sortKey={sort.key} sortDir={sort.dir} onSort={onSort} />
    </section>
  );
}
