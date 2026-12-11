"""Themes pane response models (one fixed group, one ETF's period returns)."""

from pydantic import BaseModel


class ThemeRow(BaseModel):
    symbol: str
    name: str | None = None
    today: float | None = None
    week: float | None = None
    month: float | None = None
    three_month: float | None = None


class ThemeGroup(BaseModel):
    id: str
    label: str
    rows: list[ThemeRow]


class ThemesBoard(BaseModel):
    groups: list[ThemeGroup]
