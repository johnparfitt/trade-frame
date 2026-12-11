import { handle } from "../../lib/http";

export interface ThemeRow {
  symbol: string;
  name: string | null;
  today: number | null;
  week: number | null;
  month: number | null;
  three_month: number | null;
}

export interface ThemeGroup {
  id: string;
  label: string;
  rows: ThemeRow[];
}

export interface ThemesBoard {
  groups: ThemeGroup[];
}

export async function getThemes(): Promise<ThemesBoard> {
  return handle(await fetch("/api/themes"));
}

export async function refreshThemes(): Promise<ThemesBoard> {
  return handle(await fetch("/api/themes?refresh=true"));
}
