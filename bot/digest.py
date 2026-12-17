"""Daily opportunity digest: one Facebook post that lists EVERY new opportunity the bot found
since the last digest (scholarships, PhD, postdoc/researcher jobs, RA/TA, funded master's...),
grouped by continent and country, each with its link. Like a daily newspaper for the page.

Flow (inside the daily run):  collect new items  ->  AI sorts each one (type, country, clean title,
keeps only real openings)  ->  build the Bengali post  ->  cover poster  ->  draft to Telegram.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from . import ai, bn, db, freshness, poster, trust
from .config import settings
from .sources import domain

log = logging.getLogger(__name__)

# Catalogue programmes (e.g. the full Erasmus Mundus list) and fixed source pages are not "news":
# they would flood the digest. Everything found by search, job boards, LinkedIn and your own links is.
NEWS_ORIGINS = ("search", "listing", "lead", "admin")
CHUNK = 40          # items per AI call
MAX_ITEMS = 400     # safety cap per digest (Facebook allows ~63,000 characters)

TYPES = {  # key: (emoji, Bengali label for the summary line, short label in the list)
    "scholarship": ("🎓", "স্কলারশিপ", "Scholarship"),
    "masters": ("📗", "ফান্ডেড মাস্টার্স", "Master's"),
    "phd": ("🔬", "PhD পজিশন", "PhD"),
    "ra_ta": ("🧑‍🔬", "RA/TA/GA", "RA/TA"),
    "postdoc": ("👩‍🏫", "পোস্টডক/রিসার্চার", "Postdoc/Researcher"),
    "fellowship": ("🏅", "ফেলোশিপ/সামার স্কুল", "Fellowship"),
    "other": ("📌", "অন্যান্য", "Opportunity"),
}
CONTINENTS = [  # order in the post
    ("europe", "🇪🇺 ইউরোপ"),
    ("north_america", "🌎 উত্তর আমেরিকা"),
    ("asia", "🌏 এশিয়া"),
    ("middle_east", "🕌 মধ্যপ্রাচ্য"),
    ("oceania", "🌏 ওশেনিয়া (অস্ট্রেলিয়া/নিউজিল্যান্ড)"),
    ("africa", "🌍 আফ্রিকা"),
    ("latin_america", "🌎 লাতিন আমেরিকা"),
    ("global", "🌐 একাধিক দেশ / অনলাইন"),
]
CONT_BN = dict(CONTINENTS)

SORT_TOOL = {
    "name": "record_digest_items",
    "description": "Classify each numbered item for a daily list of study-abroad opportunities.",
    "input_schema": {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "i": {"type": "integer", "description": "The item number from the input."},
                        "keep": {"type": "boolean", "description": (
                            "true only for ONE specific, currently advertised opportunity (a named scholarship, "
                            "PhD/postdoc/RA/TA position, funded programme, fellowship). false for job-search or "
                            "category pages ('87 PhD jobs in Biology'), 'top 20 scholarships' articles, guides, "
                            "news, deadline lists, generic recruitment ads without a host, and anything closed.")},
                        "type": {"type": "string", "enum": list(TYPES)},
                        "title": {"type": "string", "description": (
                            "Short clean English title of the opportunity, max 110 characters, no site name, "
                            "no hashtags, no emojis. Example: 'PhD: Monte Carlo Methods for Aggregated Data'.")},
                        "org": {"type": "string", "description": "University / funder / lab, if named in the item. Else ''."},
                        "country_code": {"type": "string", "description": "ISO-2 code of the host country if clear from the item, 'EU' for several European countries, '' if unclear."},
                        "country": {"type": "string", "description": "Host country in English, '' if unclear."},
                        "continent": {"type": "string", "enum": [c for c, _ in CONTINENTS]},
                        "deadline": {"type": "string", "description": "YYYY-MM-DD ONLY if a full deadline date is written in the item. Never guess. Else ''."},
                        "fully_funded": {"type": "boolean", "description": "true only if the item says fully funded / full scholarship / stipend + tuition."},
                    },
                    "required": ["i", "keep", "type", "title", "continent"],
                },
            }
        },
        "required": ["items"],
    },
}

SORT_SYSTEM = """You prepare a daily list of study-abroad opportunities for Bangladeshi students.
For every numbered item (title, link and site), decide if it is ONE real, specific opportunity and classify it.
- Use ONLY what the item says plus the link's domain. Never invent deadlines, funding or hosts.
- The first line gives today's date. keep=false if the item clearly belongs to a past intake or call
  (e.g. 'Fall 2025' or 'deadline 15 March' already passed) or a deadline written in it has passed.
- type: scholarship (named scholarship/award), masters (funded master's programme), phd (PhD position or studentship),
  ra_ta (graduate research/teaching assistantship, 'lab is hiring graduate students'), postdoc (postdoc,
  research fellow, researcher or scientist job), fellowship (fellowship, summer school, short course), other.
- country/continent: from the university or the site (.ac.uk = United Kingdom, .edu = usually USA, .ca = Canada,
  .de = Germany ...). middle_east = Gulf states, Saudi Arabia, Türkiye, Israel, Iran...; asia = the rest of Asia.
  Several countries or online = global.
- A LinkedIn post by a professor or lab announcing positions counts as an opportunity (keep it).
  A LinkedIn post by an aggregator page that lists many positions, or a LinkedIn job-search page, does not.
Return every item exactly once."""

AGGREGATOR_HINTS = ("opportunit", "scholarship", "lovelymessages", "oyaop", "applykite", "guidecan",
                    "facebook.com", "medium.com", "blogspot", "youtube.com", "instagram.com", "t.me")


def _since() -> str:
    last = db.kv_get("last_digest_at")
    if last:
        return last
    return (datetime.now(settings.timezone) - timedelta(days=1)).isoformat(timespec="seconds")


def _link_ok(url: str, origin: str) -> bool:
    """Same rule as the rest of the bot: official sites and academic job boards. LinkedIn posts by
    professors are allowed as leads; aggregators, blogs and social media are left out."""
    if not url.startswith("http") or trust.is_blocked(url):
        return False
    host = domain(url)
    if "linkedin.com" in host:
        return "/posts/" in url or "/feed/update/" in url
    if trust.status(url) == "trusted":
        return True
    return not any(h in host for h in AGGREGATOR_HINTS) and origin in ("admin", "listing")


def collect(since: str, today: date | None = None) -> list[dict[str, Any]]:
    """New items since `since`: checked opportunities (facts read from the page) and new queue entries.
    Old LinkedIn posts, past-year titles and passed deadlines are left out."""
    today = today or datetime.now(settings.timezone).date()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    with db.connect() as con:
        rows = con.execute("SELECT s.*, b.origin AS b_origin FROM scholarships s LEFT JOIN backlog b ON b.url = s.source_url "
                           "WHERE s.first_seen > ? ORDER BY s.first_seen", (since,)).fetchall()
        for r in rows:
            d = json.loads(r["data_json"] or "{}")
            url = d.get("apply_url") or r["source_url"] or ""
            if not url or url in seen or d.get("status") == "closed" \
                    or freshness.deadline_passed(d.get("deadline_iso"), today) \
                    or freshness.too_old(url, r["name"] or "", today) \
                    or d.get("publisher_type") in ("aggregator", "blog", "news", "social_media") or trust.is_blocked(url):
                continue
            seen.add(url)
            out.append({"url": url, "title": r["name"] or d.get("name", ""), "site": domain(url), "checked": True,
                        "facts": d, "erasmus": freshness.is_erasmus(r["name"] or "", url, r["b_origin"] or "")})
        q = ",".join("?" * len(NEWS_ORIGINS))
        rows = con.execute(f"SELECT * FROM backlog WHERE discovered_at > ? AND origin IN ({q}) ORDER BY discovered_at",
                           (since, *NEWS_ORIGINS)).fetchall()
        for r in rows:
            if r["url"] in seen or r["status"] == "rejected" or not _link_ok(r["url"], r["origin"]) \
                    or freshness.too_old(r["url"], r["title"] or "", today):
                continue
            seen.add(r["url"])
            out.append({"url": r["url"], "title": r["title"] or "", "site": domain(r["url"]), "checked": False,
                        "kind_hint": r["kind"], "erasmus": freshness.is_erasmus(r["title"] or "", r["url"])})
    return out[:MAX_ITEMS]


def _short(t: str, n: int = 120) -> str:
    t = re.sub(r"\s+", " ", t or "").strip()
    if len(t) <= n:
        return t
    return t[:n].rsplit(" ", 1)[0].rstrip(" ,(-–—:") + "…"


def _from_facts(it: dict[str, Any]) -> dict[str, Any]:
    """An item whose page the bot already read: no AI needed."""
    f = it["facts"]
    t = f.get("opportunity_type", "other")
    typ = {"scholarship": "scholarship", "masters_programme": "masters", "phd_position": "phd",
           "postdoc": "postdoc", "fellowship": "fellowship", "short_course": "fellowship"}.get(t, "other")
    cc = (f.get("country_code") or "").upper()
    return {"keep": True, "type": typ, "title": _short(f.get("name") or it["title"]), "org": f.get("university") or f.get("provider", ""),
            "country_code": cc, "country": (f.get("host_countries") or [""])[0], "continent": "",
            "deadline": f.get("deadline_iso", ""), "fully_funded": f.get("funding") == "full"}


async def classify(items: list[dict[str, Any]], today: date | None = None) -> list[dict[str, Any]]:
    today = today or datetime.now(settings.timezone).date()
    result: list[dict[str, Any]] = []
    todo = []
    for it in items:
        if it.get("checked"):
            result.append({**it, **_from_facts(it)})
        else:
            todo.append(it)
    for start in range(0, len(todo), CHUNK):
        chunk = todo[start:start + CHUNK]
        listing = f"Today is {today.isoformat()}.\n" + "\n".join(
            f"{n}. {it['title'][:220]} | {it['url'][:160]} | site: {it['site']}" for n, it in enumerate(chunk))
        try:
            ans = await ai._tool_call(SORT_SYSTEM, listing, SORT_TOOL, max_tokens=6000)
        except Exception as e:  # noqa: BLE001
            log.warning("digest: sorting failed for %d items: %s", len(chunk), e)
            continue
        for a in (ans or {}).get("items", []):
            n = a.get("i")
            if isinstance(n, int) and 0 <= n < len(chunk) and a.get("keep"):
                result.append({**chunk[n], **a})
    # items whose continent is still unknown (from checked facts): fill from the country code
    for r in result:
        if not r.get("country_code") and r.get("country"):
            r["country_code"] = NAME_CC.get(r["country"].strip().lower(), "")
        if not r.get("continent") or (r["continent"] == "global" and r.get("country_code") not in ("", "EU")):
            r["continent"] = continent_of(r.get("country_code", ""))
    result = [r for r in _dedupe(result) if not freshness.deadline_passed(r.get("deadline"), today)]
    # Erasmus Mundus: keep variety. At most 2 a day here, and only while the weekly budget lasts.
    budget = min(2, freshness.erasmus_left(today))
    kept = []
    for r in sorted(result, key=lambda r: (not r.get("erasmus"), r.get("deadline") or "9999")):
        if r.get("erasmus"):
            if budget <= 0:
                continue
            budget -= 1
        kept.append(r)
    used = sum(1 for r in kept if r.get("erasmus"))
    if used:
        freshness.erasmus_used(today, used)
    return [r for r in result if r in kept]


EUROPE = set("AL AD AT BE BA BG HR CY CZ DK EE FI FR DE GR HU IS IE IT LV LI LT LU MT MD MC ME NL MK NO PL PT RO "
             "SM RS SK SI ES SE CH UA GB EU".split())
NAMERICA = {"US", "CA", "MX"}
MIDEAST = set("AE SA QA KW BH OM TR IL IR IQ JO LB EG".split())
OCEANIA = {"AU", "NZ", "FJ"}
LATAM = set("AR BR CL CO PE UY VE EC BO PY CR PA".split())
AFRICA = set("ZA NG KE GH ET RW TZ UG MA TN DZ SN".split())


NAME_CC = {"canada": "CA", "united states": "US", "usa": "US", "united kingdom": "GB", "uk": "GB", "germany": "DE",
           "france": "FR", "italy": "IT", "spain": "ES", "portugal": "PT", "netherlands": "NL", "the netherlands": "NL",
           "belgium": "BE", "sweden": "SE", "finland": "FI", "norway": "NO", "denmark": "DK", "ireland": "IE",
           "austria": "AT", "switzerland": "CH", "poland": "PL", "hungary": "HU", "czech republic": "CZ",
           "australia": "AU", "new zealand": "NZ", "japan": "JP", "south korea": "KR", "korea": "KR", "china": "CN",
           "taiwan": "TW", "hong kong": "HK", "singapore": "SG", "malaysia": "MY", "thailand": "TH", "india": "IN",
           "saudi arabia": "SA", "turkey": "TR", "türkiye": "TR", "qatar": "QA", "united arab emirates": "AE",
           "south africa": "ZA", "brazil": "BR", "chile": "CL", "mexico": "MX"}


def continent_of(cc: str) -> str:
    cc = (cc or "").upper()
    for s, name in ((EUROPE, "europe"), (NAMERICA, "north_america"), (MIDEAST, "middle_east"),
                    (OCEANIA, "oceania"), (LATAM, "latin_america"), (AFRICA, "africa")):
        if cc in s:
            return name
    return "asia" if len(cc) == 2 else "global"


def _dedupe(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out, seen = [], set()
    for it in items:
        key = re.sub(r"[^a-z0-9]", "", (it.get("title") or "").lower())[:60]
        if key and key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def flag(cc: str) -> str:
    cc = (cc or "").upper()
    if cc == "EU":
        return "🇪🇺"
    if len(cc) == 2 and cc.isalpha():
        return "".join(chr(0x1F1E6 + ord(c) - 65) for c in cc)
    return "📍"


def _entry(it: dict[str, Any], today: date) -> str:
    emoji, _, short = TYPES.get(it.get("type", "other"), TYPES["other"])
    title = _short(it.get("title") or "").rstrip(".")
    org = _short(it.get("org") or "", 60)
    head = f"{emoji} {title}"
    if org and org.lower() not in title.lower():
        head += f" — {org}"
    if it.get("fully_funded"):
        head += " (ফুলি ফান্ডেড)"
    lines = [head]
    d = bn.parse_iso(it.get("deadline"))
    if d and d >= today:
        lines.append(f"⏰ ডেডলাইন: {bn.bn_date(d)}")
    lines.append(f"🔗 {it['url']}")
    if "linkedin.com" in it["url"]:
        lines[-1] += "  (প্রফেসরের LinkedIn পোস্ট)"
    return "\n".join(lines)


def build_caption(items: list[dict[str, Any]], today: date) -> str:
    counts = {k: sum(1 for i in items if i.get("type") == k) for k in TYPES}
    summary = " • ".join(f"{TYPES[k][0]} {TYPES[k][1]} {bn.bn_digits(n)}" for k, n in counts.items() if n)
    parts = [
        f"📰 UniPilot ডেইলি অপরচুনিটি আপডেট | {bn.bn_date(today)}",
        f"আজ আমাদের খোঁজে এসেছে মোট {bn.bn_digits(len(items))}টি নতুন সুযোগ:\n{summary}",
        "মহাদেশ ও দেশ অনুযায়ী সাজানো। পোস্টটি সেভ করে রাখুন, যার কাজে লাগবে তাকে ট্যাগ করুন। 👇",
    ]
    order = [c for c, _ in CONTINENTS]
    for cont in order:
        group = [i for i in items if i.get("continent") == cont]
        if not group:
            continue
        block = [f"━━━━━━━━━━━━━━\n{CONT_BN[cont]} ({bn.bn_digits(len(group))})\n━━━━━━━━━━━━━━"]
        by_country: dict[str, list[dict[str, Any]]] = {}
        for i in group:
            cc = (i.get("country_code") or "").upper()
            by_country.setdefault(cc or (i.get("country") or "").strip().lower(), []).append(i)
        for key in sorted(by_country, key=lambda k: (-len(by_country[k]), k)):
            first = by_country[key][0]
            cc = (first.get("country_code") or "").upper()
            name_bn = bn.country_bn(cc, first.get("country") or "অন্যান্য")
            if cc == "EU":
                name_bn = "একাধিক ইউরোপীয় দেশ"
            rows = sorted(by_country[key], key=lambda i: list(TYPES).index(i.get("type", "other")))
            block.append(f"{flag(cc)} {name_bn}\n\n" + "\n\n".join(_entry(i, today) for i in rows))
        parts.append("\n\n".join(block))
    parts += [
        "⚠️ লিংকগুলো অফিসিয়াল সাইট, একাডেমিক জব বোর্ড বা প্রফেসরের নিজের পোস্ট থেকে নেওয়া। "
        "আবেদনের আগে অফিসিয়াল পেজে যোগ্যতা, ফান্ডিং ও ডেডলাইন যাচাই করে নিন।",
        "প্রতিদিন এমন আপডেট পেতে পেজটি ফলো করুন 🔔\n"
        f"আরও ফ্রি গাইড ও টেমপ্লেট: {settings.site_url}\n"
        f"আবেদন নিয়ে ব্যক্তিগত সাহায্য দরকার? সেশন বুক করুন 👉 {settings.site_url}\n"
        "UniPilot Global একটি স্বাধীন গাইডেন্স প্ল্যাটফর্ম, কোনো এজেন্সি নয়।",
        "#UniPilotGlobal #DailyOpportunities #স্কলারশিপ #Scholarship #PhD #FullyFunded #ResearchAssistant "
        "#StudyAbroad #উচ্চশিক্ষা",
    ]
    return "\n\n".join(parts)


def poster_context(items: list[dict[str, Any]], today: date) -> dict[str, Any]:
    ctx = poster._brand("navy")
    counts = [(TYPES[k][0], TYPES[k][1], bn.bn_digits(n))
              for k in TYPES if (n := sum(1 for i in items if i.get("type") == k))]
    conts = [(CONT_BN[c], bn.bn_digits(n)) for c, _ in CONTINENTS
             if (n := sum(1 for i in items if i.get("continent") == c))]
    ctx.update({
        "badge_red": False, "source_domain": "UniPilot Global",
        "footnote_left": "সব লিংক ক্যাপশনে, মহাদেশ ও দেশ অনুযায়ী সাজানো",
        "footnote_right": "আবেদনের আগে অফিসিয়াল সাইটে যাচাই করুন",
        "p": {"kicker": "ডেইলি অপরচুনিটি আপডেট", "badge": bn.bn_date(today),
              "total": bn.bn_digits(len(items)), "counts": counts, "continents": conts},
    })
    return ctx


COUNTRY_EN_KEEP_DAYS = 7  # the website shows today's list and keeps the last week


def publish_for_website(items: list[dict[str, Any]], today: date) -> None:
    """Write config/daily-opportunities.json. The website copies it every few hours and shows it on its home page.
    (config/ is already saved back to GitHub after every run.)"""
    path = settings.root / "config" / "daily-opportunities.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8")).get("days", [])
    except Exception:  # noqa: BLE001
        old = []
    rows = []
    for i in items:
        rows.append({
            "t": (i.get("title") or "")[:160], "o": (i.get("org") or "")[:90], "ty": i.get("type", "other"),
            "cc": (i.get("country_code") or "").upper()[:2], "c": (i.get("country") or "")[:40],
            "ct": i.get("continent") or "global", "dl": (i.get("deadline") or "")[:10] if not freshness.deadline_passed(i.get("deadline"), today) else "",
            "ff": bool(i.get("fully_funded")), "u": i["url"], "li": "linkedin.com" in i["url"],
        })
    keep = (today - timedelta(days=COUNTRY_EN_KEEP_DAYS - 1)).isoformat()
    days = [{"date": today.isoformat(), "items": rows}] + [d for d in old if d.get("date", "") >= keep and d.get("date") != today.isoformat()]
    data = {"updated": datetime.now(settings.timezone).isoformat(timespec="minutes"), "days": days[:COUNTRY_EN_KEEP_DAYS]}
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


async def make_digest_post(today: date | None = None) -> tuple[int | None, str]:
    """Build today's digest draft. Returns (post id or None, a note for the report)."""
    today = today or datetime.now(settings.timezone).date()
    since = _since()
    started = db.now()
    raw = collect(since, today)
    if not raw:
        return None, "ডেইলি আপডেট: আগের আপডেটের পর নতুন কোনো সুযোগ পাওয়া যায়নি।"
    items = await classify(raw, today)
    if not items:
        return None, f"ডেইলি আপডেট: {len(raw)}টি লিংক দেখা হয়েছে, কিন্তু কোনোটি নির্দিষ্ট সুযোগ নয়।"
    try:
        publish_for_website(items, today)
    except Exception:  # noqa: BLE001
        log.exception("could not write the website list")
    caption = build_caption(items, today)
    pid = db.create_post(None, "digest", "", caption, {"items": len(items), "since": since}, kind="digest")
    png = settings.data_dir / "posters" / f"post_{pid}_digest.png"
    await poster.render([("digest", poster_context(items, today), png)])
    db.update_post(pid, poster_path=str(png))
    db.kv_set("last_digest_at", started)
    return pid, f"ডেইলি আপডেট: {len(raw)}টি লিংক দেখে {len(items)}টি সুযোগ রাখা হয়েছে।"
