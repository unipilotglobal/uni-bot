"""Publish or schedule a photo post on the Facebook Page (Graph API)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from . import db
from .config import settings

log = logging.getLogger(__name__)


def next_free_slot() -> datetime | None:
    """Next posting slot (Dhaka time) not already taken, at least 15 minutes ahead."""
    if not settings.fb_slots:
        return None
    taken = set(db.scheduled_times())
    now = datetime.now(settings.timezone)
    for day in range(0, 14):
        d = (now + timedelta(days=day)).date()
        for slot in settings.fb_slots:
            h, m = map(int, slot.split(":"))
            t = datetime(d.year, d.month, d.day, h, m, tzinfo=settings.timezone)
            if t > now + timedelta(minutes=15) and t.isoformat() not in taken:
                return t
    return None


def digest_slot() -> datetime | None:
    """Today's digest time (Dhaka). If it has already passed, None = publish right away."""
    h, m = map(int, (settings.digest_time or "20:00").split(":"))
    now = datetime.now(settings.timezone)
    t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    return t if t > now + timedelta(minutes=15) else None


async def publish_photo(image: Path, caption: str, when: datetime | None = None) -> str:
    """Upload the poster with its caption. If `when` is given, Facebook schedules it.
    Returns the Facebook post id."""
    url = f"https://graph.facebook.com/{settings.fb_graph_version}/{settings.fb_page_id}/photos"
    data = {"caption": caption, "access_token": settings.fb_page_token}
    if when is not None:
        data["published"] = "false"
        data["scheduled_publish_time"] = str(int(when.timestamp()))
    async with httpx.AsyncClient(timeout=120) as client:
        with image.open("rb") as fh:
            r = await client.post(url, data=data, files={"source": (image.name, fh, "image/png")})
    js = r.json()
    if r.status_code != 200 or "error" in js:
        raise RuntimeError(js.get("error", {}).get("message", r.text))
    return js.get("post_id") or js.get("id", "")
