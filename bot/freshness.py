"""Keep old news out, and keep Erasmus Mundus from flooding the page.

- LinkedIn post links carry the time they were posted (inside the activity number), so old posts are
  dropped no matter what the search engine says.
- Titles that only mention past years ("Fall 2025 PhD openings", "2024 call") are dropped.
- Erasmus Mundus master's: at most ERASMUS_PER_WEEK (default 5) in a rolling week, posts and the daily
  update together, so the page keeps its variety.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta, timezone

from . import db

LINKEDIN_MAX_DAYS = int(os.getenv("LINKEDIN_MAX_DAYS", "30"))
ERASMUS_PER_WEEK = int(os.getenv("ERASMUS_PER_WEEK", "5"))

_LI_ID = re.compile(r"(?:activity|share|ugcPost)[-:%3A]+(\d{18,20})", re.I)
_YEAR = re.compile(r"(?<!\d)(20[1-3]\d)(?!\d)")


def linkedin_date(url: str) -> date | None:
    """Date a LinkedIn post was published, read from its activity number (first 41 bits = milliseconds)."""
    m = _LI_ID.search(url or "")
    if not m:
        return None
    try:
        ms = int(m.group(1)) >> 22
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).date()
    except (ValueError, OverflowError, OSError):
        return None


def too_old(url: str, title: str, today: date) -> str:
    """Reason to drop the item, or '' if it looks current."""
    if "linkedin.com" in (url or ""):
        d = linkedin_date(url)
        if d is None:
            return "LinkedIn post without a date"
        if (today - d).days > LINKEDIN_MAX_DAYS:
            return f"LinkedIn post from {d.isoformat()}"
    years = [int(y) for y in _YEAR.findall(f"{title} {url}")]
    if years and max(years) < today.year:
        return f"mentions only past years ({max(years)})"
    return ""


def deadline_passed(deadline_iso: str | None, today: date) -> bool:
    try:
        return bool(deadline_iso) and date.fromisoformat(deadline_iso[:10]) < today
    except ValueError:
        return False


# ---------------------------------------------------------------- Erasmus Mundus weekly budget
def is_erasmus(name: str = "", url: str = "", origin: str = "") -> bool:
    text = f"{name} {url}".lower()
    return origin == "catalogue" or "erasmus mundus" in text or "emjm" in text or "erasmus-mundus" in text


def _log() -> list[str]:
    try:
        return json.loads(db.kv_get("erasmus_log") or "[]")
    except ValueError:
        return []


def erasmus_left(today: date) -> int:
    week_ago = (today - timedelta(days=6)).isoformat()
    return max(0, ERASMUS_PER_WEEK - sum(1 for d in _log() if d >= week_ago))


def erasmus_used(today: date, n: int = 1) -> None:
    keep = (today - timedelta(days=14)).isoformat()
    db.kv_set("erasmus_log", json.dumps([d for d in _log() if d >= keep] + [today.isoformat()] * n))
