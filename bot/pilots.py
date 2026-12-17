"""UniPilot pilots (mentors), synced from the website.

The website rebuilds one page per pilot every day from its database (pilot/<slug>.html, plus the list
data/pilots-static.json). The bot reads those same public pages straight from the website's GitHub
repository, so a new pilot, a changed photo or a new scholarship appears here without any work.
Prices are never read or shown.
"""
from __future__ import annotations

import html as _html
import json
import logging
import re
from pathlib import Path
from typing import Any

import httpx

from . import db
from .config import settings

log = logging.getLogger(__name__)

SITE_REPO_RAW = "https://raw.githubusercontent.com/unipilotglobal/unipilotglobal/main"
SITE = "https://unipilotglobal.com"
UA = {"User-Agent": "Mozilla/5.0 (UniPilot bot)"}


def _text(s: str) -> str:
    s = re.sub(r"<br\s*/?>", "\n", s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"[ \t]+", " ", _html.unescape(s)).strip()


def _list_after(main: str, heading_rx: str) -> list[str]:
    m = re.search(r"<h2>" + heading_rx + r"</h2>\s*<ul>(.*?)</ul>", main, re.S)
    return [_text(x) for x in re.findall(r"<li>(.*?)</li>", m.group(1), re.S)] if m else []


def parse_pilot_page(page: str, slug: str) -> dict[str, Any] | None:
    a, b = page.find("<main"), page.find("</main>")
    if a < 0 or b < 0:
        return None
    main = page[a:b]
    name = _text((re.search(r"<h1[^>]*>(.*?)</h1>", main, re.S) or [None, ""])[1])
    if not name:
        return None
    role = _text((re.search(r"</h1>\s*<p[^>]*><b>(.*?)</b></p>", main, re.S) or [None, ""])[1])
    tagline = _text((re.search(r'</h1>.*?<p class="mute"[^>]*>(.*?)</p>', main, re.S) or [None, ""])[1])
    facts = {_text(k): _text(v) for k, v in re.findall(r"<dt><b>(.*?)</b></dt><dd[^>]*>(.*?)</dd>", main, re.S)}
    about = _text((re.search(r"<h2>About [^<]*</h2><p[^>]*>(.*?)</p>", main, re.S) or [None, ""])[1])
    tip = _text((re.search(r"top tip:</b>(.*?)</blockquote>", main, re.S) or [None, ""])[1])
    photo = (re.search(r'<img src="([^"]+)"', main) or [None, ""])[1]
    split = lambda s: [x.strip() for x in re.split(r",| and ", s or "") if x.strip()]  # noqa: E731
    return {
        "slug": slug, "name": name, "role": role, "tagline": tagline if tagline != role else "",
        "field": facts.get("Field", ""), "studied_in": split(facts.get("Studied in", "")),
        "universities": split(facts.get("Universities", "")), "scholarships": split(facts.get("Scholarships", "")),
        "languages": split(facts.get("Languages", "")), "based_in": facts.get("Based in", ""),
        "verified": bool(facts.get("Verified")), "free_session": "free session" in facts.get("Sessions", "").lower(),
        "best_for": split(facts.get("Best for", "")), "about": about, "tip": tip,
        "helps": _list_after(main, r"How [^<]* can help you"), "education": _list_after(main, r"Education"),
        "highlights": _list_after(main, r"Highlights"),
        "results": _list_after(main, r"Application results"),
        "photo_url": photo, "profile_url": f"{SITE}/pilot/{slug}.html",
    }


async def _get(c: httpx.AsyncClient, url: str) -> httpx.Response | None:
    try:
        r = await c.get(url, headers=UA, follow_redirects=True, timeout=30)
        return r if r.status_code == 200 else None
    except Exception as e:  # noqa: BLE001
        log.warning("pilots: %s: %s", url, e)
        return None


async def sync() -> list[dict[str, Any]]:
    """Read every pilot from the website. Falls back to the last good copy if the website can't be read."""
    out: list[dict[str, Any]] = []
    async with httpx.AsyncClient() as c:
        r = await _get(c, f"{SITE_REPO_RAW}/data/pilots-static.json") or await _get(c, f"{SITE}/data/pilots-static.json")
        slugs = r.json() if r else []
        for slug in slugs if isinstance(slugs, list) else []:
            if not re.fullmatch(r"[a-z0-9-]{2,60}", str(slug)):
                continue
            p = await _get(c, f"{SITE_REPO_RAW}/pilot/{slug}.html") or await _get(c, f"{SITE}/pilot/{slug}.html")
            info = parse_pilot_page(p.text, slug) if p else None
            if info:
                out.append(info)
    if out:
        db.kv_set("pilots_cache", json.dumps(out, ensure_ascii=False))
        return out
    log.warning("pilots: website not readable, using the last saved list")
    return json.loads(db.kv_get("pilots_cache") or "[]")


async def photo_file(p: dict[str, Any]) -> Path | None:
    """Download the pilot's photo (from the website's repository when it is hosted there)."""
    url = p.get("photo_url") or ""
    if not url.startswith("http"):
        return None
    raw = url.replace(SITE + "/", SITE_REPO_RAW + "/") if url.startswith(SITE + "/") else url
    folder = settings.data_dir / "pilot_photos"
    folder.mkdir(parents=True, exist_ok=True)
    ext = (re.search(r"\.(jpe?g|png|webp)(?:\?|$)", url.lower()) or [None, "jpg"])[1]
    out = folder / f"{p['slug']}.{ext}"
    async with httpx.AsyncClient() as c:
        r = await _get(c, raw) or (await _get(c, url) if raw != url else None)
    if not r or not r.content:
        return out if out.exists() else None
    out.write_bytes(r.content)
    return out


def next_pilot(pilots: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The pilot featured longest ago (never featured first), so everyone gets a turn."""
    if not pilots:
        return None
    return min(pilots, key=lambda p: (db.kv_get(f"pilot_featured_{p['slug']}") or "", p["name"]))


def mark_featured(p: dict[str, Any]) -> None:
    db.kv_set(f"pilot_featured_{p['slug']}", db.now())


# ---------------------------------------------------------------- posters
TEMPLATES = ["pilot_spotlight", "pilot_quote", "pilot_journey"]
THEME = {"pilot_spotlight": "navy", "pilot_quote": "light", "pilot_journey": "gold"}
HELPS_BN = {"scholarship search": "স্কলারশিপ খোঁজা", "sop review": "SOP রিভিউ", "cv review": "CV রিভিউ",
            "interview preparation": "ইন্টারভিউ প্রস্তুতি", "research proposal": "রিসার্চ প্রপোজাল",
            "visa guidance": "ভিসা গাইডেন্স", "university choice": "ইউনিভার্সিটি বাছাই",
            "ielts preparation": "IELTS প্রস্তুতি", "contacting professors": "প্রফেসরকে ইমেইল",
            "motivation letter": "মোটিভেশন লেটার"}
COUNTRY_BN = {"france": ("🇫🇷", "ফ্রান্স"), "spain": ("🇪🇸", "স্পেন"), "netherlands": ("🇳🇱", "নেদারল্যান্ডস"),
              "the netherlands": ("🇳🇱", "নেদারল্যান্ডস"), "germany": ("🇩🇪", "জার্মানি"), "italy": ("🇮🇹", "ইতালি"),
              "canada": ("🇨🇦", "কানাডা"), "finland": ("🇫🇮", "ফিনল্যান্ড"), "belgium": ("🇧🇪", "বেলজিয়াম"),
              "portugal": ("🇵🇹", "পর্তুগাল"), "sweden": ("🇸🇪", "সুইডেন"), "japan": ("🇯🇵", "জাপান"),
              "usa": ("🇺🇸", "যুক্তরাষ্ট্র"), "united states": ("🇺🇸", "যুক্তরাষ্ট্র"), "uk": ("🇬🇧", "যুক্তরাজ্য"),
              "united kingdom": ("🇬🇧", "যুক্তরাজ্য"), "australia": ("🇦🇺", "অস্ট্রেলিয়া"), "hungary": ("🇭🇺", "হাঙ্গেরি"),
              "poland": ("🇵🇱", "পোল্যান্ড"), "norway": ("🇳🇴", "নরওয়ে"), "denmark": ("🇩🇰", "ডেনমার্ক"),
              "south korea": ("🇰🇷", "দক্ষিণ কোরিয়া"), "korea": ("🇰🇷", "দক্ষিণ কোরিয়া"), "china": ("🇨🇳", "চীন"),
              "austria": ("🇦🇹", "অস্ট্রিয়া"), "ireland": ("🇮🇪", "আয়ারল্যান্ড"), "czech republic": ("🇨🇿", "চেক প্রজাতন্ত্র")}


def _short(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0].rstrip(",;:-") + "…"


def _quote(p: dict[str, Any]) -> str:
    q = p.get("tip") or p.get("tagline") or ""
    if not q and p.get("about"):
        q = re.split(r"(?<=[.!?])\s", p["about"])[0]
    return _short(q, 170)


def _steps(p: dict[str, Any]) -> list[dict[str, str]]:
    steps = [{"label": "পড়াশোনা", "text": _short(e, 70)} for e in p.get("education", [])[:2]]
    if p.get("scholarships"):
        steps.append({"label": "স্কলারশিপ", "text": _short(", ".join(p["scholarships"][:3]), 80)})
    if p.get("studied_in"):
        steps.append({"label": "যেসব দেশে পড়েছেন", "text": ", ".join(COUNTRY_BN.get(c.lower(), ("", c))[1] for c in p["studied_in"][:5])})
    if p.get("based_in"):
        steps.append({"label": "এখন", "text": _short(p["based_in"].rstrip("."), 60)})
    return steps[:5]


def poster_context(template: str, p: dict[str, Any], photo: Path | None) -> dict[str, Any]:
    from .poster import _brand
    ctx = _brand(THEME[template])
    first = p["name"].split()[0] if p["name"].split()[0].lower() not in ("md", "md.", "mohammad", "muhammad") else \
        (p["name"].split() + [""])[1]
    ctx.update({
        "badge_red": False, "source_domain": "UniPilot Global",
        "footnote_left": "তথ্য: পাইলটের UniPilot প্রোফাইল" + (" • ভেরিফায়েড" if p.get("verified") else ""),
        "footnote_right": "UniPilot Global কোনো এজেন্সি নয়",
        "p": {"kicker": "UniPilot পাইলট", "badge": "ফ্রি সেশন আছে" if p.get("free_session") else "",
              "name": p["name"], "first": first or p["name"], "role": _short(p.get("role", ""), 90),
              "photo": photo.as_uri() if photo else "", "verified": p.get("verified"),
              "initials": "".join(w[0] for w in p["name"].split() if w[0].isalpha() and w.lower() not in ("md", "md."))[:2].upper(),
              "countries": [" ".join(COUNTRY_BN.get(c.lower(), ("📍", c))) for c in p.get("studied_in", [])[:5]],
              "scholarships": [_short(s, 38) for s in p.get("scholarships", [])[:3]],
              "helps": [HELPS_BN.get(h.lower(), h) for h in p.get("helps", [])],
              "quote": _quote(p), "based_in": p.get("based_in", "").rstrip("."),
              "steps": _steps(p), "link": f"unipilotglobal.com/pilot/{p['slug']}.html"},
    })
    return ctx
