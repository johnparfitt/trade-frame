"""Shared helpers for the thin external HTTP clients (``uw.py``, ``massive.py``).

Keeps secret redaction and error re-raising identical across every client so a
bearer token or ``apiKey`` can never reach the UI or logs. New external HTTP
clients should redact through here and re-raise via :func:`raise_redacted`
rather than copy-pasting their own version.
"""

from __future__ import annotations

import re
from typing import NoReturn

import httpx

# Every secret shape that could surface in an error string or URL.
_BEARER_RE = re.compile(r"(Bearer\s+)[^\s'\"]+", re.IGNORECASE)
_APIKEY_RE = re.compile(r"(apiKey=)[^&\s]+", re.IGNORECASE)


def redact_secrets(text: str) -> str:
    """Strip bearer tokens and ``apiKey`` query params from a message/URL."""
    text = _BEARER_RE.sub(r"\1REDACTED", text)
    text = _APIKEY_RE.sub(r"\1REDACTED", text)
    return text


def raise_redacted(exc: httpx.HTTPStatusError) -> NoReturn:
    """Re-raise an ``HTTPStatusError`` with secrets stripped from its message."""
    raise httpx.HTTPStatusError(
        redact_secrets(str(exc)),
        request=exc.request,
        response=exc.response,
    ) from None
