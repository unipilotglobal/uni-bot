"""Daily flow:
  plan the day's mix  ->  discover (queue new official pages)  ->  read queued pages  ->  extract facts
  ->  filter (trusted, open, eligible, not recent)  ->  write caption  ->  fact-check  ->  design poster
  ->  evergreen posts (guide / myth / poll / quiz), weekly deadline roundup  ->  drafts to Telegram
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import ai, bn, content, db, discovery, poster, trust
from .config import settings
from .sources import Document, Source, broken_sources, domain, fetch_doc, fetch_many, load_sources, new_client

log = logging.getLogger(__name__)

BRAND_TAGS = ["#UniPilotGlobal", "#স্কলারশিপ", "#Scholarship", "#StudyAbroad", "#উচ্চশিক্ষা"]
PHD_TYPES = {"phd_position", "postdoc"}


@dataclass
class RunReport:
    post_ids: list[int] = field(default_factory=list)
    plan: list[str] = field(default_factory=list)
    discovered: int = 0
    read: int = 0
    skipped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    broken: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- planning
def day_plan(n: int, today: date) -> list[str]:
    shares = {}
    for part in settings.daily_mix.split(","):
        if ":" in part:
            k, v = part.split(":")
            shares[k.strip()] = float(v)
    total = sum(shares.values()) or 1
    raw = {k: n * v / total for k, v in shares.items()}
    counts = {k: int(v) for k, v in raw.items()}
    for k in sorted(raw, key=lambda k: raw[k] - counts[k], reverse=True)[: n - sum(counts.values())]:
        counts[k] += 1
    plan = [k for k in ("scholarship", "phd", "guide", "engage") for _ in range(counts.get(k, 0))]
    if today.weekday() == settings.roundup_weekday and "scholarship" in plan:
        plan[plan.index("scholarship")] = "roundup"
    # weekly extras: engagement posts, a mentor (pilot) promotion and a website promotion
    for part in (settings.weekly_extras or "").split(","):
        if ":" not in part:
            continue
        wd, kind = part.split(":", 1)
        if wd.strip().isdigit() and int(wd) == today.weekday():
            for take in ("scholarship", "phd"):
                if plan.count(take) >= 1 and (take == "phd" or plan.count("scholarship") >= 1):
                    plan[len(plan) - 1 - plan[::-1].index(take)] = kind.strip()
                    break
    return plan


# ---------------------------------------------------------------- helpers
def _same_site(a: str, b: str) -> bool:
    da, dbb = domain(a), domain(b)
    return bool(da and dbb) and (da == dbb or da.endswith("." + dbb) or dbb.endswith("." + da))


def bucket(facts: dict[str, Any]) -> str:
    return "phd" if facts.get("opportunity_type") in PHD_TYPES else "scholarship"


def validate(facts: dict[str, Any] | None, url: str, today: date, admin: bool = False,
             vouched: bool = False) -> str | None:
    """Reason to skip, or None if the opportunity can be posted."""
    if not facts or facts.get("_error"):
        return "could not read" + (f" ({facts['_error'][:90]})" if facts and facts.get("_error") else "")
    if not facts.get("is_scholarship_info") or not facts.get("name"):
        return "no single opportunity on page"
    # vouched = linked from an official catalogue (e.g. EACEA Erasmus Mundus catalogue -> the programme's own site)
    if not admin and not vouched and not trust.accept(url, facts.get("publisher_type")):
        return f"not an official source ({facts.get('publisher_type', '?')})"
    if facts.get("eligible_for_bangladesh") == "no":
        return "not open to Bangladesh"
    if facts.get("status") == "closed":
        return "call closed"
    dl = bn.parse_iso(facts.get("deadline_iso"))
    if dl and dl < today:
        return "deadline passed"
    if not admin and db.recently_posted(facts["name"], facts.get("provider", ""), settings.cooldown_days):
        return "posted recently"
    return None


def build_caption(post: dict[str, Any], link: str, original_post: str = "") -> str:
    tags = list(dict.fromkeys(BRAND_TAGS + [t if t.startswith("#") else f"#{t}" for t in post.get("hashtags", [])]))
    links = f"🔗 অফিসিয়াল লিংক: {link}" if link else ""
    if original_post:
        links = (links + "\n" if links else "") + f"📌 মূল পোস্ট: {original_post}"
    parts = [
        post.get("caption_bn", "").strip(),
        links,
        "⚠️ আবেদনের আগে অফিসিয়াল ওয়েবসাইটে সর্বশেষ তথ্য যাচাই করে নিন।",
        f"আবেদন নিয়ে সাহায্য দরকার? সেশন বুক করুন 👉 {settings.site_url}\n"
        "UniPilot Global একটি স্বাধীন গাইডেন্স প্ল্যাটফর্ম, কোনো এজেন্সি নয়।",
        " ".join(tags[:12]),
    ]
    return "\n\n".join(p for p in parts if p)


def _rank(item: tuple[Document, dict[str, Any], dict], today: date) -> tuple:
    doc, f, row = item
    days = bn.days_left(bn.parse_iso(f.get("deadline_iso")), today)
    soon = 0 if (days is not None and days <= settings.deadline_alert_days) else 1
    origin = {"admin": 0, "search": 1, "lead": 1}.get(row.get("origin", ""), 2)
    return (soon, 0 if f.get("status") in ("open", "upcoming") else 1,
            0 if f.get("funding") in ("full", "salary") else 1, origin, -int(row.get("priority", 3)))


def _png(pid: int, tpl: str, today: date) -> Path:
    return settings.data_dir / "posters" / today.isoformat() / f"post_{pid}_{tpl}.png"


# ---------------------------------------------------------------- fact-based posts
async def compose_fact_post(doc: Document, facts: dict[str, Any], kind: str, today: date,
                            template: str | None = None, post: dict | None = None, source_note: str = "") -> int:
    facts["_kind"] = kind
    dl = bn.parse_iso(facts.get("deadline_iso"))
    if post is None:
        post = await ai.compose_post(facts, today, bn.bn_date(dl) if dl else "", kind)
        if not post:
            raise RuntimeError("caption generation failed")
    original = ""
    if source_note:  # admin-supplied post (e.g. LinkedIn): show the post AND the official link if one was given
        original = doc.url
        link = facts.get("apply_url") if facts.get("apply_url") and facts.get("apply_url") != doc.url else ""
    else:
        link = facts.get("apply_url") or doc.url
        if not _same_site(link, doc.url):
            link = doc.url  # only link to the official site we actually read
        facts["apply_url"] = link
        original = facts.get("_original_post", "")  # e.g. the professor's LinkedIn post that led us here
    options = poster.available_templates(facts, post, bn.days_left(dl, today))
    tpl = template if template in options else poster.choose_template(options, db.last_templates())
    caption = build_caption(post, link, original)
    warnings = ""
    if settings.verify_posts:
        try:
            issues = await ai.verify_post(post.get("caption_bn", ""), facts)
            warnings = "\n".join(issues[:5])
        except Exception:  # noqa: BLE001
            log.exception("verify failed")
    sid = db.upsert_scholarship(facts, doc.url)
    pid = db.create_post(sid, tpl, "", caption, post, kind=kind, warnings=warnings)
    png = _png(pid, tpl, today)
    await poster.render([(tpl, poster.build_context(tpl, facts, post, today, doc.url), png)])
    db.update_post(pid, poster_path=str(png))
    return pid


async def _follow_lead(doc: Document, facts: dict | None, r: dict, today: date):
    """A professor's LinkedIn post is only a lead: open the official page it links to and use that instead."""
    link = (facts or {}).get("apply_url") or ""
    if facts and not facts.get("_error") and link.startswith("http") and "linkedin.com" not in link:
        found = await fetch_many([(link, Source(name=doc.source.name, url=link, hint=r["kind"]))])
        if found:
            official = found[0]
            try:
                f2 = await ai.extract_facts(official.text, official.url, doc.source.name, today)
            except Exception as e:  # noqa: BLE001
                f2 = {"_error": str(e)}
            if f2 and not f2.get("_error"):
                f2["_original_post"] = doc.url
                db.backlog_mark(doc.url, "done")
                return official, f2, dict(r, origin="search")
    return doc, {"_error": "LinkedIn post without an official page that opens"}, r


async def make_fact_posts(need: dict[str, int], today: date, rep: RunReport, progress=None) -> list[int]:
    if not sum(need.values()):
        return []
    from . import freshness
    srcs = {s.name: s for s in load_sources()}
    erasmus_left = min(freshness.erasmus_left(today), 1)  # at most 1 Erasmus Mundus post a day, ~5 a week
    rows = []
    for kind, k in need.items():
        if not k:
            continue
        for r in map(dict, db.backlog_take((kind,), k * 6 + 6)):
            old = freshness.too_old(r["url"], r["title"] or "", today)
            if old:
                db.backlog_mark(r["url"], "rejected", old)
                continue
            if freshness.is_erasmus(r["title"] or "", r["url"], r["origin"]):
                if erasmus_left <= 0:
                    continue  # stays in the queue for another week
                erasmus_left -= 1
            rows.append(r)
            if sum(1 for x in rows if x["kind"] == kind) >= k * 2 + 2:
                break
    items = [(r["url"], srcs.get(r["source"]) or Source(name=r["source"] or "web", url=r["url"], hint=r["kind"])) for r in rows]
    docs = {d.url: d for d in await fetch_many(items)}
    rep.read += len(docs)
    for r in rows:
        if r["url"] not in docs:
            db.backlog_mark(r["url"], "failed", "could not open")
            if r["origin"] == "source":
                db.record_fetch(r["url"], ok=False)
        elif r["origin"] == "source":
            db.record_fetch(r["url"], ok=True)

    sem = asyncio.Semaphore(3)

    async def extract(r):
        doc = docs[r["url"]]
        async with sem:
            try:
                return doc, await ai.extract_facts(doc.text, doc.url, doc.source.name, today), r
            except Exception as e:  # noqa: BLE001
                log.exception("extract failed %s", doc.url)
                return doc, {"_error": str(e)}, r

    results = await asyncio.gather(*(extract(r) for r in rows if r["url"] in docs))
    results = [await _follow_lead(doc, facts, r, today) if r["origin"] == "lead" else (doc, facts, r)
               for doc, facts, r in results]
    good: dict[str, list] = {"scholarship": [], "phd": []}
    seen: set[str] = set()
    for doc, facts, r in results:
        reason = validate(facts, doc.url, today, admin=r["origin"] == "admin", vouched=r["origin"] == "catalogue")
        key = db.make_key((facts or {}).get("name", ""), (facts or {}).get("provider", ""))
        if not reason and key in seen:
            reason = "duplicate"
        if reason:
            db.backlog_mark(doc.url, "rejected", reason)
            rep.skipped.append(f"{(r['title'] or doc.source.name)[:50]}: {reason}")
            continue
        seen.add(key)
        facts["_kind"] = bucket(facts)
        db.upsert_scholarship(facts, doc.url)  # remember verified facts (deadlines feed the weekly roundup)
        good[bucket(facts)].append((doc, facts, r))

    for b in good:
        good[b].sort(key=lambda it: _rank(it, today))
    # fill each bucket; if one is short, the other fills in
    chosen: list[tuple[str, tuple]] = []
    for b in ("scholarship", "phd"):
        chosen += [(b, it) for it in good[b][: need.get(b, 0)]]
    short = sum(need.values()) - len(chosen)
    if short > 0:
        rest = [(b, it) for b in good for it in good[b][need.get(b, 0):]]
        chosen += rest[:short]

    if progress and chosen:
        await progress(f"✍️ {len(chosen)}টি স্কলারশিপ/পজিশনের পোস্ট লিখছি ও যাচাই করছি…")
    out = []
    for b, (doc, facts, r) in chosen:
        try:
            pid = await compose_fact_post(doc, facts, b, today)
            db.backlog_mark(doc.url, "done")
            out.append(pid)
            if freshness.is_erasmus(facts.get("name", ""), doc.url, r["origin"]):
                freshness.erasmus_used(today)
        except Exception as e:  # noqa: BLE001
            log.exception("compose failed")
            rep.skipped.append(f"{facts.get('name', '')[:50]}: {e}")
    return out


# ---------------------------------------------------------------- pilot (mentor) posts, synced from the website
async def make_pilot_post(slug: str | None = None, template: str | None = None) -> int:
    """Feature one real pilot from unipilotglobal.com. Falls back to a general mentor post if none can be read."""
    from . import pilots
    today = datetime.now(settings.timezone).date()
    everyone = await pilots.sync()
    p = next((x for x in everyone if x["slug"] == slug), None) if slug else pilots.next_pilot(everyone)
    if not p:
        return await make_evergreen_post("mentor")
    photo = await pilots.photo_file(p)
    if not template:
        i = int(db.kv_get("pilot_template_i") or 0)
        template = pilots.TEMPLATES[i % len(pilots.TEMPLATES)]
        if template != "pilot_spotlight" and not photo:
            template = "pilot_spotlight"
        db.kv_set("pilot_template_i", str(i + 1))
    post = await ai.compose_pilot(p) or {}
    if not post.get("caption_bn"):
        raise RuntimeError("pilot caption failed")
    caption = content.evergreen_caption({"caption_bn": post["caption_bn"] + f"\n\n👉 প্রোফাইল ও সেশন বুকিং: {p['profile_url']}",
                                         "hashtags": ["UniPilotPilot", "Mentor"] + post.get("hashtags", [])})
    pid = db.create_post(None, template, "", caption, {"_pilot": p["slug"], "_template": template}, kind="pilot")
    png = _png(pid, template, today)
    await poster.render([(template, pilots.poster_context(template, p, photo), png)])
    db.update_post(pid, poster_path=str(png))
    pilots.mark_featured(p)
    return pid


# ---------------------------------------------------------------- evergreen posts
async def make_evergreen_post(kind: str, topic: str | None = None, story_text: str | None = None) -> int:
    today = datetime.now(settings.timezone).date()
    if kind == "story":
        post, caption = await content.make_story(story_text or "")
    else:
        post, caption, topic = await content.make_evergreen(kind, topic)
        post["_topic"] = topic
    tpl = content.TEMPLATE_FOR[kind]
    pid = db.create_post(None, tpl, "", caption, post, kind=kind)
    png = _png(pid, tpl, today)
    await poster.render([(tpl, poster.evergreen_context(tpl, kind, post), png)])
    db.update_post(pid, poster_path=str(png))
    return pid


async def make_roundup_post(today: date) -> int | None:
    made = content.make_roundup(today)
    if not made:
        return None
    post, caption = made
    pid = db.create_post(None, "roundup", "", caption, post, kind="roundup")
    png = _png(pid, "roundup", today)
    await poster.render([("roundup", poster.evergreen_context("roundup", "roundup", post), png)])
    db.update_post(pid, poster_path=str(png))
    return pid


# ---------------------------------------------------------------- the daily run
async def run_daily(n: int | None = None, progress=None) -> RunReport:
    n = n or settings.posts_per_day
    today = datetime.now(settings.timezone).date()
    rep = RunReport(plan=day_plan(n, today))
    if progress:
        await progress("🔎 নতুন সুযোগ খুঁজছি: অফিসিয়াল সোর্স, ক্যাটালগ, জব বোর্ড ও ওয়েব সার্চ…")
    try:
        disc = await discovery.run_discovery(today)
        rep.discovered = disc.new_items
        rep.notes += disc.notes
    except Exception as e:  # noqa: BLE001
        log.exception("discovery failed")
        rep.notes.append(f"ডিসকভারি সমস্যা: {e}")

    extra = 0  # the digest does not count towards the day's normal posts
    if settings.digest_time:
        if progress:
            await progress("📰 আজকের ডেইলি অপরচুনিটি আপডেট সাজাচ্ছি…")
        try:
            from . import digest
            pid, note = await digest.make_digest_post(today)
            rep.notes.append(note)
            if pid:
                rep.post_ids.append(pid)
                extra = 1
        except Exception as e:  # noqa: BLE001
            log.exception("digest failed")
            rep.notes.append(f"ডেইলি আপডেট বানানো যায়নি: {str(e)[:150]}")

    need = {"scholarship": rep.plan.count("scholarship"), "phd": rep.plan.count("phd")}
    rep.post_ids += await make_fact_posts(need, today, rep, progress)

    if "roundup" in rep.plan:
        pid = await make_roundup_post(today)
        if pid:
            rep.post_ids.append(pid)
        else:
            rep.notes.append("রাউন্ডআপের জন্য যথেষ্ট ডেডলাইন নেই, তাই আজ রাউন্ডআপ নেই।")

    day = today.toordinal()
    for i, slot in enumerate(s for s in rep.plan if s in ("guide", "engage", "mentor", "website")):
        if slot in ("mentor", "website"):
            kind = slot
        else:
            kinds = content.GUIDE_KINDS if slot == "guide" else content.ENGAGE_KINDS
            kind = kinds[(day // 3 + i) % len(kinds)]
        try:
            rep.post_ids.append(await (make_pilot_post() if kind == "mentor" else make_evergreen_post(kind)))
        except Exception as e:  # noqa: BLE001
            log.exception("evergreen failed")
            rep.skipped.append(f"{kind}: {e}")

    # No generic filler posts: if fewer real opportunities passed the checks, the day simply has fewer posts.
    missing = n + extra - len(rep.post_ids)
    if missing > 0:
        rep.notes.append(f"আজ যাচাই করা সুযোগ কম ছিল, তাই {missing}টি পোস্ট কম (সাধারণ পোস্ট দিয়ে ভরানো হয়নি)।")
    rep.broken = [s.name for s in broken_sources(load_sources())]
    return rep


# ---------------------------------------------------------------- admin input (links, LinkedIn text, stories)
LINK_RX = re.compile(r"https?://\S+")


async def from_admin(text: str) -> tuple[int | None, str]:
    """Build a post from something the admin sent: a URL, or pasted text (e.g. a professor's LinkedIn post) with an optional URL.
    Returns (post_id, message)."""
    today = datetime.now(settings.timezone).date()
    urls = LINK_RX.findall(text)
    url = urls[0].rstrip(").,") if urls else ""
    pasted = LINK_RX.sub("", text).strip()
    linkedin = "linkedin.com" in url
    if url and not linkedin and len(pasted) < 200:
        async with new_client() as client:
            doc = await fetch_doc(client, url, Source(name="Admin link", url=url))
        if not doc:
            return None, "পেজটা খুলতে পারিনি। পোস্টের লেখাটা কপি করে লিংকসহ পাঠান।"
    elif len(pasted) >= 120:
        doc = Document(Source(name="Admin text", url=url), url or "", "", pasted[:18000], "")
    elif linkedin:
        return None, ("LinkedIn পড়তে লগইন লাগে, তাই আমি নিজে খুলতে পারি না। "
                      "পোস্টের পুরো লেখাটা কপি করে, লিংকসহ একসাথে পাঠান।")
    else:
        return None, "একটা লিংক অথবা পোস্টের পুরো লেখা পাঠান।"

    facts = await ai.extract_facts(doc.text, doc.url or "(pasted by admin)", doc.source.name, today)
    reason = validate(facts, doc.url, today, admin=True)
    if reason:
        return None, f"এটা থেকে পোস্ট বানানো গেল না: {reason}"
    if not doc.url:
        doc.url = facts.get("apply_url") or ""
    if not doc.url:
        return None, "লিংক পাইনি। পোস্টে অফিসিয়াল লিংক থাকতে হবে, লিংকসহ আবার পাঠান।"
    note = "original" if (linkedin or not _same_site(doc.url, facts.get("apply_url") or doc.url)) and len(pasted) >= 120 else ""
    pid = await compose_fact_post(doc, facts, bucket(facts), today, source_note=note)
    return pid, "✅ ড্রাফট তৈরি হয়েছে।"


# ---------------------------------------------------------------- button actions
async def redo_post(post_id: int, new_caption: bool = False, new_design: bool = False) -> int:
    row = db.get_post(post_id)
    if not row:
        raise ValueError("post not found")
    kind = row["kind"] or "scholarship"
    today = datetime.now(settings.timezone).date()
    old = json.loads(row["poster_json"])
    db.update_post(post_id, status="skipped")
    if kind == "pilot":
        from . import pilots
        tpl = None
        if new_design:
            i = pilots.TEMPLATES.index(row["template"]) if row["template"] in pilots.TEMPLATES else -1
            tpl = pilots.TEMPLATES[(i + 1) % len(pilots.TEMPLATES)]
        return await make_pilot_post(old.get("_pilot"), tpl or row["template"])
    if kind in ("guide", "myth", "poll", "quiz", "mentor", "website"):
        return await make_evergreen_post(kind, topic=None if new_design else old.get("_topic"))
    if kind == "roundup":
        return await make_roundup_post(today) or post_id
    if kind == "story":
        raise ValueError("story: please send the story again with /story")
    if kind == "digest":
        raise ValueError("ডেইলি আপডেটের লেখা বদলাতে ✏️ এডিট ব্যবহার করুন, অথবা /digest দিয়ে নতুন করে বানান")
    facts = db.get_scholarship(row["scholarship_id"]) or {}
    src_url = facts.get("_source_url", "")
    clean = {k: v for k, v in facts.items() if not k.startswith("_")}
    doc = Document(Source(name=clean.get("provider", ""), url=src_url), src_url, "", "", "")
    template = row["template"]
    if new_design:
        dl = bn.parse_iso(clean.get("deadline_iso"))
        clean["_kind"] = kind
        opts = poster.available_templates(clean, old, bn.days_left(dl, today))
        i = opts.index(template) if template in opts else -1
        template = opts[(i + 1) % len(opts)]
    return await compose_fact_post(doc, clean, kind, today, template=template, post=None if new_caption else old)


def set_caption(post_id: int, text: str) -> None:
    db.update_post(post_id, caption=text)
