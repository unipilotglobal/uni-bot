"""Free web search for the free setup (no Claude web search): Tavily, 1,000 free searches a month.

Used for:
- finding new opportunities anywhere (USA/Canada RA/TA positions, PhD boards, professors' LinkedIn posts)
- reading pages that block the bot's own requests (FindAPhD, jobs.ac.uk, Academic Positions ...):
  Tavily returns the page text with the search result, or extracts it on request.
Get a free key at https://app.tavily.com (no card). Put it in the TAVILY_API_KEY secret.
"""
from __future__ import annotations

import logging

import httpx

from . import db
from .config import settings

log = logging.getLogger(__name__)
API = "https://api.tavily.com"
MAX_EXTRACTS_PER_RUN = 10  # keeps the monthly free credits safe
_extracts_used = 0


def enabled() -> bool:
    return bool(settings.tavily_key)


async def _post(path: str, body: dict) -> dict | None:
    try:
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(f"{API}{path}", json=body, headers={"Authorization": f"Bearer {settings.tavily_key}"})
        if r.status_code != 200:
            log.warning("tavily %s %s: %s", path, r.status_code, r.text[:200])
            return None
        return r.json()
    except Exception as e:  # noqa: BLE001
        log.warning("tavily %s failed: %s", path, e)
        return None


async def search(query: str, max_results: int = 6, time_range: str | None = None) -> list[dict]:
    """Search the web. Each result: url, title, content (snippet). Page text is cached for reading later.
    time_range: 'day' | 'week' | 'month' | 'year' = only pages published/updated in that period."""
    body = {"query": query, "search_depth": "basic", "max_results": max_results, "include_raw_content": "text"}
    if time_range:
        body["time_range"] = time_range
    data = await _post("/search", body)
    out = []
    for r in (data or {}).get("results", []):
        url = r.get("url", "")
        if not url.startswith("http"):
            continue
        text = r.get("raw_content") or ""
        if len(text) >= 300:
            db.cache_put(url, r.get("title", ""), text)
        out.append({"url": url, "title": r.get("title", ""), "content": r.get("content", "")})
    return out


async def extract(url: str) -> tuple[str, str] | None:
    """Page text read by Tavily's servers, for sites that block us. Returns (title, text)."""
    global _extracts_used
    if not enabled() or _extracts_used >= MAX_EXTRACTS_PER_RUN:
        return None
    _extracts_used += 1
    data = await _post("/extract", {"urls": [url]})
    for r in (data or {}).get("results", []):
        text = r.get("raw_content") or ""
        if len(text) >= 300:
            db.cache_put(url, r.get("title", "") or "", text)
            return r.get("title", "") or "", text
    return None
