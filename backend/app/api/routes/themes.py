"""HTTP routes for the Themes pane (``/api/themes``).

Returns the fixed ETF board. History and return math live in
``app.services.themes``; this module only maps that to HTTP. ``?refresh=true``
drops the in-memory cache and downloads again. Nothing here is scheduled.
"""

from dataclasses import asdict

from fastapi import APIRouter

from app.schemas_themes import ThemeGroup, ThemesBoard
from app.services import themes

router = APIRouter(prefix="/api/themes", tags=["themes"])


@router.get("", response_model=ThemesBoard)
def get_themes(refresh: bool = False) -> ThemesBoard:
    board = themes.get_board(refresh=refresh)
    return ThemesBoard(groups=[ThemeGroup.model_validate(asdict(group)) for group in board])
