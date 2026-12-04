"""Load official sources, harvest links from listings/catalogues, fetch pages, turn HTML into clean text."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import random
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx
import yaml
from bs4 import BeautifulSoup

from . import db
from .config import settings

log = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/131.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
MAX_TEXT = 18000 if settings.ai_provider == "anthropic" else 11000  # characters sent to the AI per page
SKIP_DOMAINS = ("facebook.com", "twitter.com", "x.com", "linkedin.com", "youtube.com", "instagram.com",
                "google.com", "apple.com", "tiktok.com", "flickr.com", "europa.eu/youreurope", "wikipedia.org",
                "t.me", "whatsapp.com", "goo.gl", "bit.ly")


@dataclass
class Source:
    name: str
    url: str
    country: str = ""
    kind: str = "page"          # page | listing | catalogue
    follow: str = ""
    priority: int = 3
    hint: str = "scholarship"   # scholarship | phd
    external: bool = False
    pages: int = 1
    page_param: str = ""


@dataclass
class Document:
    source: Source
    url: str
    title: str
    text: str
    content_hash: str


def load_sources() -> list[Source]:
    data = yaml.safe_load(settings.sources_file.read_text(encoding="utf-8")) or {}
    return [Source(**{k: v for k, v in s.items() if k in Source.__annotations__}) for s in data.get("sources", [])]


def save_sources(sources: list[Source]) -> None:
    header = settings.sources_file.read_text(encoding="utf-8").split("\nsources:")[0]
    items = []
    defaults = Source(name="", url="")
    for s in sources:
        d = {"name": s.name, "url": s.url}
        for k in ("country", "kind", "follow", "priority", "hint", "external", "pages", "page_param"):
            v = getattr(s, k)
            if v != getattr(defaults, k) or k in ("kind", "priority"):
                d[k] = v
        items.append(d)
    settings.sources_file.write_text(header + "\n" + yaml.safe_dump({"sources": items}, allow_unicode=True,
                                                                    sort_keys=False), encoding="utf-8")


def domain(url: str) -> str:
    host = urlparse(url).netloc.lower().split(":")[0]
    return host[4:] if host.startswith("www.") else host


def pick_sources(sources: list[Source], n: int) -> list[Source]:
    """Weighted random pick: high priority, not read recently, not broken."""
    weighted = []
    for s in sources:
        st = db.source_state(s.url)
        if st and st["fail_count"] >= 5:
            continue
        w = float(s.priority)
        if st and st["last_fetched"]:
            age = (datetime.now(settings.timezone) - datetime.fromisoformat(st["last_fetched"])).days
            w *= min(3.0, 0.4 + age / 7)
        else:
            w *= 2.5
        weighted.append((w, s))
    chosen: list[Source] = []
    pool = weighted[:]
    while pool and len(chosen) < n:
        r = random.uniform(0, sum(w for w, _ in pool))
        acc = 0.0
        for i, (w, s) in enumerate(pool):
            acc += w
            if acc >= r:
                chosen.append(s)
                pool.pop(i)
                break
    return chosen


def html_to_text(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe"]):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    lines = []
    for el in main.find_all(["h1", "h2", "h3", "h4", "p", "li", "td", "th", "dt", "dd"]):
        t = " ".join(el.get_text(" ", strip=True).split())
        if len(t) > 2:
            lines.append(("## " if el.name in ("h1", "h2", "h3", "h4") else "") + t)
    text = "\n".join(dict.fromkeys(lines))
    return title, text[:MAX_TEXT]


def _anchor_title(a) -> str:
    t = " ".join(a.get_text(" ", strip=True).split())
    if len(t) < 6 or t.lower() in ("read more", "more", "website", "visit website", "apply", "details", "learn more"):
        parent = a.find_parent(["article", "li", "div", "tr"])
        h = parent.find(["h2", "h3", "h4", "strong"]) if parent else None
        if h:
            t = " ".join(h.get_text(" ", strip=True).split())
    return t[:200]


def harvest_links(html: str, base: str, follow: str = "", external: bool = False) -> list[tuple[str, str]]:
    """Links worth reading from a listing (same site, matching `follow`) or a catalogue (external programme sites)."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["nav", "footer", "header"]):
        tag.decompose()
    rx = re.compile(follow) if follow else None
    base_dom = domain(base)
    out: dict[str, str] = {}
    for a in soup.find_all("a", href=True):
        url = urljoin(base, a["href"]).split("#")[0]
        if not url.startswith("http") or url.rstrip("/") == base.rstrip("/"):
            continue
        d = domain(url)
        if any(s in url for s in SKIP_DOMAINS):
            continue
        if external:
            ok = d != base_dom and not d.endswith("europa.eu") and not url.lower().endswith((".pdf", ".jpg", ".png"))
        else:
            ok = d == base_dom and (rx.search(url) if rx else True)
        if ok and url not in out:
            out[url] = _anchor_title(a)
    return list(out.items())


def _with_page(url: str, param: str, n: int) -> str:
    parts = urlparse(url)
    q = dict(parse_qsl(parts.query))
    q[param] = str(n)
    return urlunparse(parts._replace(query=urlencode(q)))


async def get_html(client: httpx.AsyncClient, url: str) -> str | None:
    try:
        r = await client.get(url, timeout=30)
        r.raise_for_status()
        if "html" not in r.headers.get("content-type", "html"):
            return None
        return r.text
    except Exception as e:  # noqa: BLE001
        log.warning("fetch failed %s: %s", url, e)
        return None


async def harvest_source(client: httpx.AsyncClient, src: Source) -> list[tuple[str, str]]:
    """Return (url, title) pairs found on a listing/catalogue source (all its pages)."""
    found: dict[str, str] = {}
    pages = max(1, src.pages)
    for n in range(pages):
        url = src.url if n == 0 or not src.page_param else _with_page(src.url, src.page_param, n)
        html = await get_html(client, url)
        if html is None:
            if n == 0:
                db.record_fetch(src.url, ok=False)
                return []
            break
        links = harvest_links(html, src.url, src.follow, src.external)
        new = {u: t for u, t in links if u not in found}
        if n > 0 and not new:
            break  # no new programmes on this page: end of the catalogue
        found.update(new)
        if not src.page_param:
            break
    db.record_fetch(src.url, ok=bool(found), status="ok" if found else "empty")
    return list(found.items())


async def fetch_doc(client: httpx.AsyncClient, url: str, src: Source) -> Document | None:
    from . import websearch
    cached = db.cache_get(url)  # text the search service already read for us
    if cached:
        title, text = cached
        text = text[:MAX_TEXT]
    else:
        html = await get_html(client, url)
        title, text = html_to_text(html) if html else ("", "")
        if len(text) < 300 and websearch.enabled():  # site blocks us (or needs JavaScript): let the search service read it
            got = await websearch.extract(url)
            if got:
                title, text = got[0], got[1][:MAX_TEXT]
    if len(text) < 300:
        return None
    return Document(src, url, title, text, hashlib.sha1(text.encode()).hexdigest())


def new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(headers=HEADERS, follow_redirects=True)


async def fetch_many(items: list[tuple[str, Source]]) -> list[Document]:
    sem = asyncio.Semaphore(4)
    async with new_client() as client:
        async def one(url: str, src: Source) -> Document | None:
            async with sem:
                return await fetch_doc(client, url, src)
        docs = await asyncio.gather(*(one(u, s) for u, s in items))
    return [d for d in docs if d]


def broken_sources(sources: list[Source]) -> list[Source]:
    return [s for s in sources if (st := db.source_state(s.url)) and st["fail_count"] >= 3]
