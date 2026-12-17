"""Non-scholarship posts: guides, myth vs fact, polls, quizzes, deadline roundups, real stories."""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta
from typing import Any

import yaml

from . import ai, bn, db
from .config import settings

TEMPLATE_FOR = {"guide": "guide", "myth": "mythfact", "poll": "poll", "quiz": "poll", "story": "story", "roundup": "roundup",
                "mentor": "guide", "website": "guide"}
ENGAGE_KINDS = ["poll", "quiz", "myth"]
GUIDE_KINDS = ["guide", "guide", "myth"]  # guides twice as often as myths


def _topics() -> dict[str, list[str]]:
    return yaml.safe_load((settings.root / "config" / "topics.yaml").read_text(encoding="utf-8")) or {}


def pick_topic(kind: str) -> str:
    """A topic of this kind not used in the last 30 days (oldest-used first)."""
    topics = _topics().get(kind, [])
    if not topics:
        raise ValueError(f"no topics for {kind} in config/topics.yaml")
    now = datetime.now(settings.timezone)
    fresh, used = [], []
    for t in topics:
        last = db.topic_last_used(f"{kind}:{t}")
        if not last or (now - datetime.fromisoformat(last)).days >= 30:
            fresh.append(t)
        else:
            used.append((last, t))
    if fresh:
        return random.choice(fresh)
    return sorted(used)[0][1]


def evergreen_caption(post: dict[str, Any]) -> str:
    tags = ["#UniPilotGlobal", "#উচ্চশিক্ষা", "#StudyAbroad", "#স্কলারশিপ"] + \
           [t if t.startswith("#") else f"#{t}" for t in post.get("hashtags", [])]
    return "\n\n".join([
        post.get("caption_bn", "").strip(),
        f"আরও ফ্রি গাইড ও টেমপ্লেট: {settings.site_url}\nব্যক্তিগত সাহায্য দরকার? সেশন বুক করুন 👉 {settings.site_url}\n"
        "UniPilot Global একটি স্বাধীন গাইডেন্স প্ল্যাটফর্ম, কোনো এজেন্সি নয়।",
        " ".join(list(dict.fromkeys(tags))[:10]),
    ])


async def make_evergreen(kind: str, topic: str | None = None) -> tuple[dict[str, Any], str, str]:
    """Returns (post, caption, topic)."""
    topic = topic or pick_topic(kind)
    post = await ai.compose_evergreen(kind, topic)
    if not post:
        raise RuntimeError("evergreen generation failed")
    p = post.get("poster", {})
    if kind in ("poll", "quiz") and len(p.get("options_bn", [])) < 4:
        raise RuntimeError("poll without 4 options")
    db.topic_mark(f"{kind}:{topic}")
    return post, evergreen_caption(post), topic


def make_roundup(today: date) -> tuple[dict[str, Any], str] | None:
    """Deadlines in the next 30 days from opportunities the bot has verified. None if fewer than 3."""
    items = db.upcoming_deadlines(today.isoformat(), (today + timedelta(days=30)).isoformat(), 7)
    if len(items) < 3:
        return None
    rows, lines = [], []
    for it in items:
        d = bn.parse_iso(it.get("deadline_iso"))
        rows.append({"date": bn.bn_date(d, with_year=False), "name": it.get("name", "")})
        lines.append(f"📅 {bn.bn_date(d)} — {it.get('name', '')}\n🔗 {it.get('apply_url') or it.get('_source_url', '')}")
    post = {"poster": {"kicker_bn": "সাপ্তাহিক রাউন্ডআপ", "title_bn": "সামনের ৩০ দিনের ডেডলাইন", "items": rows},
            "hashtags": ["Deadline", "ডেডলাইন"]}
    caption = "\n\n".join([
        "⏰ সামনের ৩০ দিনে যেসব স্কলারশিপ ও পজিশনের ডেডলাইন শেষ হচ্ছে, এক জায়গায়। সেভ করে রাখুন!",
        "\n\n".join(lines),
        "⚠️ আবেদনের আগে প্রতিটির অফিসিয়াল ওয়েবসাইটে সর্বশেষ তথ্য যাচাই করে নিন।",
        f"আবেদন নিয়ে সাহায্য দরকার? সেশন বুক করুন 👉 {settings.site_url}\n"
        "UniPilot Global একটি স্বাধীন গাইডেন্স প্ল্যাটফর্ম, কোনো এজেন্সি নয়।",
        "#UniPilotGlobal #স্কলারশিপ #Deadline #StudyAbroad #উচ্চশিক্ষা",
    ])
    return post, caption


async def make_story(text: str) -> tuple[dict[str, Any], str]:
    post = await ai.compose_story(text)
    if not post:
        raise RuntimeError("story generation failed")
    return post, evergreen_caption(post)
