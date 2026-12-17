"""Fill the reading queue (backlog) every day:
- programme pages from sources.yaml come back after the cooldown
- listings (job boards, CSC list) are scanned daily for new positions
- catalogues (e.g. every Erasmus Mundus master) are walked weekly; every programme becomes a queue item
- Claude's web search finds new official pages anywhere on the internet
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime

import yaml

from . import ai, db, trust, websearch
from .config import settings
from .sources import harvest_source, load_sources, new_client

log = logging.getLogger(__name__)


@dataclass
class DiscoveryReport:
    new_items: int = 0
    from_search: int = 0
    from_catalogues: int = 0
    from_listings: int = 0
    notes: list[str] = field(default_factory=list)


def _queries(today: date) -> dict[str, list[str]]:
    cfg = yaml.safe_load((settings.root / "config" / "discovery.yaml").read_text(encoding="utf-8")) or {}
    per = cfg.get("searches_per_day", {})
    out: dict[str, list[str]] = {}
    day = today.toordinal()
    for kind in ("scholarship", "phd"):
        qs = cfg.get(kind, [])
        k = int(per.get(kind, 2))
        if not qs:
            continue
        start = (day * k) % len(qs)
        picked = [qs[(start + i) % len(qs)] for i in range(min(k, len(qs)))]
        out[kind] = [q.format(year=today.year, next_year=today.year + 1) for q in picked]
    return out


def _free_queries(today: date) -> list[tuple[str, str, int, str]]:
    cfg = yaml.safe_load((settings.root / "config" / "discovery.yaml").read_text(encoding="utf-8")) or {}
    out = []
    day = today.toordinal()
    for group, g in (cfg.get("free_search") or {}).items():
        qs, k = g.get("queries") or [], int(g.get("per_day", 1))
        if not qs:
            continue
        start = (day * k) % len(qs)
        for i in range(min(k, len(qs))):
            q = qs[(start + i) % len(qs)].format(year=today.year, next_year=today.year + 1)
            out.append((group, g.get("kind", "phd"), int(g.get("priority", 4)), q))
    return out


async def run_discovery(today: date, progress=None) -> DiscoveryReport:
    rep = DiscoveryReport()
    sources = load_sources()

    # 1) programme pages: back into the queue after the cooldown
    for s in sources:
        if s.kind == "page":
            db.backlog_requeue_page(s.url, s.name, s.hint, s.name, s.priority, settings.cooldown_days)

    # 2) listings daily, catalogues weekly
    week_key = f"catalogue_harvest_{today.isocalendar()[0]}_{today.isocalendar()[1]}"
    async with new_client() as client:
        for s in sources:
            if s.kind == "listing" or (s.kind == "catalogue" and not db.kv_get(f"{week_key}_{s.url}")):
                links = await harvest_source(client, s)
                added = 0
                for url, title in links:
                    if trust.is_blocked(url):
                        continue
                    kind = s.hint if s.kind == "listing" else "scholarship"
                    if db.backlog_add(url, title or s.name, kind, s.name, s.kind, s.priority):
                        added += 1
                if s.kind == "catalogue":
                    db.kv_set(f"{week_key}_{s.url}", "1")
                    rep.from_catalogues += added
                    if links:
                        rep.notes.append(f"{s.name}: {len(links)}টি প্রোগ্রাম পাওয়া গেছে, নতুন {added}টি")
                else:
                    rep.from_listings += added

    # 3) web search for new official pages anywhere
    if settings.can_web_search:
        blocked = sorted(trust._cfg()["block"])
        for kind, qs in _queries(today).items():
            try:
                items = await ai.discover(qs, blocked, today)
            except Exception as e:  # noqa: BLE001
                log.exception("web search failed")
                rep.notes.append(f"ওয়েব সার্চ কাজ করেনি ({kind}): {str(e)[:120]}")
                continue
            for it in items:
                url = it.get("url", "")
                if not url.startswith("http") or trust.is_blocked(url):
                    continue
                if db.backlog_add(url, it.get("title", ""), it.get("kind", kind), "web search", "search", 4):
                    rep.from_search += 1

    # 4) free setup: Tavily web search (USA/Canada RA/TA, PhD boards, professors' LinkedIn posts)
    elif websearch.enabled():
        from .freshness import too_old
        n = old = 0
        for group, kind, priority, q in _free_queries(today):
            recent = "month" if ("linkedin" in group or "linkedin.com" in q) else None
            for it in await websearch.search(q, time_range=recent):
                url = it["url"]
                if trust.is_blocked(url):
                    continue
                if too_old(url, it.get("title", ""), today):
                    old += 1
                    continue
                origin = "lead" if "linkedin.com" in url else "search"
                if db.backlog_add(url, it.get("title", ""), kind, f"web search ({group})", origin, priority):
                    rep.from_search += 1
            n += 1
        rep.notes.append(f"ওয়েব সার্চ: {n}টি সার্চ, নতুন {rep.from_search}টি লিংক (পুরোনো {old}টি বাদ)")

    rep.new_items = rep.from_search + rep.from_catalogues + rep.from_listings
    db.kv_set("last_discovery", datetime.now(settings.timezone).isoformat(timespec="minutes"))
    return rep
