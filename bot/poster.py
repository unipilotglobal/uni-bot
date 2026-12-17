"""Render poster PNGs (1080x1350) from HTML templates with headless Chromium."""
from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.async_api import async_playwright

from . import bn
from .config import settings
from .flags import flag_html
from .sources import domain

log = logging.getLogger(__name__)

THEMES = {"spotlight": "navy", "deadline": "navy", "checklist": "light", "country": "gold",
          "benefits": "navy", "steps": "light", "guide": "light", "mythfact": "navy", "poll": "gold",
          "roundup": "navy", "story": "light"}
FACT_TEMPLATES = ["spotlight", "deadline", "checklist", "country", "benefits", "steps"]

env = Environment(loader=FileSystemLoader(str(settings.templates_dir)), autoescape=select_autoescape(["j2", "html"]))


def available_templates(facts: dict[str, Any], post: dict[str, Any], days: int | None) -> list[str]:
    """Templates this opportunity has enough content for."""
    p = post.get("poster", {})
    ok = ["spotlight"]
    if facts.get("_kind") == "phd":
        if days is not None and 0 <= days <= settings.deadline_alert_days:
            ok.append("deadline")
        if len(p.get("requirements_bn", [])) >= 3:
            ok.append("checklist")
        return ok
    if days is not None and 0 <= days <= settings.deadline_alert_days:
        ok.append("deadline")
    if len(p.get("requirements_bn", [])) >= 3:
        ok.append("checklist")
    if len(p.get("steps_bn", [])) >= 3:
        ok.append("steps")
    if len(p.get("benefits_bn", [])) >= 3:
        ok.append("benefits")
        if bn.country_bn(facts.get("country_code", "")):
            ok.append("country")
    return ok


def choose_template(options: list[str], recent: list[str]) -> str:
    if "deadline" in options:
        return "deadline"  # closing soon always wins
    for t in options:          # prefer something not used in the last few posts
        if t not in recent[:3]:
            return t
    return options[0]


def _brand(theme: str) -> dict[str, Any]:
    return {"theme": theme, "check_color": "#F2B53B" if theme == "gold" else "#13254D",
            "fonts": (settings.assets_dir / "fonts").as_uri(), "logo": (settings.assets_dir / "logo.png").as_uri(),
            "site": settings.site_url}


def evergreen_context(template: str, kind: str, post: dict[str, Any]) -> dict[str, Any]:
    p = post.get("poster", {})
    labels = {"guide": "ফ্রি গাইড", "myth": "মিথ বনাম সত্যি", "poll": "আপনার মত কী?", "quiz": "কুইজ টাইম",
              "mentor": "UniPilot পাইলট", "website": "unipilotglobal.com"}
    name = p.get("name", "")
    ctx = _brand(THEMES[template])
    ctx.update({
        "badge_red": False, "source_domain": "UniPilot Global",
        "footnote_left": "UniPilot Global • শিক্ষার্থীদের জন্য ফ্রি গাইড",
        "footnote_right": "সেভ করে রাখুন, বন্ধুদের সাথে শেয়ার করুন",
        "p": {"kicker": p.get("kicker_bn") or labels.get(kind, ""), "badge": {"quiz": "কুইজ", "poll": "পোল"}.get(kind, ""),
              "label": labels.get(kind, ""), "title": p.get("title_bn", ""), "points": p.get("points_bn", []),
              "myth": p.get("myth_bn", ""), "fact": p.get("fact_bn", ""), "question": p.get("question_bn", ""),
              "options": p.get("options_bn", []), "quote": p.get("quote_bn", ""), "name": name,
              "role": p.get("role_bn", ""), "initial": (name[:1] or "★"), "entries": p.get("items", [])},
    })
    if kind == "story":
        ctx["footnote_left"] = "সত্য গল্প • অনুমতি নিয়ে প্রকাশিত"
    if kind == "mentor":
        ctx["p"].update(cta_label="আপনার পাইলট খুঁজুন", cta_link=f"{settings.site_url}/pilots.html")
        ctx["footnote_left"] = "UniPilot Global • কোনো এজেন্সি নয়"
        ctx["footnote_right"] = "কিছু পাইলট ফ্রি সেশনও দেন"
    if kind == "website":
        ctx["p"].update(cta_label="এখনই ঘুরে দেখুন")
        ctx["footnote_left"] = "UniPilot Global • কোনো এজেন্সি নয়"
    if kind == "roundup":
        ctx["footnote_left"] = "তথ্যসূত্র: প্রতিটির অফিসিয়াল ওয়েবসাইট"
        ctx["footnote_right"] = "লিংকগুলো ক্যাপশনে দেওয়া আছে"
        ctx["p"]["badge"] = "সেভ করে রাখুন"
    return ctx


def build_context(template: str, facts: dict[str, Any], post: dict[str, Any], today: date,
                  source_url: str) -> dict[str, Any]:
    p = post.get("poster", {})
    deadline = bn.parse_iso(facts.get("deadline_iso"))
    days = bn.days_left(deadline, today)
    levels = " / ".join(bn.LEVELS.get(x, x) for x in facts.get("levels", []))
    country = bn.country_bn(facts.get("country_code", ""), ", ".join(facts.get("host_countries", [])[:2]))
    funding = bn.FUNDING.get(facts.get("funding", "unknown"), "")

    rows = []
    dl_row = {"label": "ডেডলাইন", "value": bn.bn_date(deadline) if deadline else "অফিসিয়াল সাইটে দেখুন"}
    where = {"label": "কোথায়", "value": country, "flag": flag_html(facts.get("country_code", ""), 66, 44)}
    if facts.get("_kind") == "phd":
        if facts.get("university") or facts.get("provider"):
            rows.append({"label": "প্রতিষ্ঠান", "value": facts.get("university") or facts.get("provider")})
        if p.get("field_bn") or facts.get("field"):
            rows.append({"label": "বিষয়", "value": p.get("field_bn") or facts.get("field")})
        if p.get("funding_bn"):
            rows.append({"label": "ফান্ডিং", "value": p["funding_bn"]})
        rows.append(dl_row)
        if country:
            rows.append(where)
    else:
        if p.get("benefits_bn"):
            rows.append({"label": "কী পাবেন", "value": " • ".join(p["benefits_bn"][:2])})
        rows.append(dl_row)
        if country:
            rows.append(where)
        if levels:
            rows.append({"label": "লেভেল", "value": levels})

    badge = p.get("badge_bn") or funding
    badge_red = False
    if template == "deadline":
        badge, badge_red = "ডেডলাইন ঘনিয়ে আসছে", True

    if facts.get("_kind") == "phd" and template != "deadline":
        badge = p.get("badge_bn") or "PhD পজিশন"
    ctx = _brand(THEMES[template])
    return {
        **ctx,
        "badge_red": badge_red,
        "source_domain": domain(source_url),
        "p": {
            "kicker": p.get("kicker_bn") or "স্কলারশিপ",
            "badge": badge,
            "hook": p.get("hook_bn", ""),
            "title": facts.get("name", ""),
            "provider": facts.get("university") or facts.get("provider", ""),
            "subtitle": p.get("subtitle_bn", ""),
            "rows": rows[:4],
            "benefits": p.get("benefits_bn", []),
            "requirements": p.get("requirements_bn", []),
            "steps": p.get("steps_bn", []),
            "list_label": "আবেদনে যা যা লাগবে",
            "country_bn": country,
            "flag": flag_html(facts.get("country_code", ""), 170, 114),
            "days_bn": bn.bn_digits(days if days is not None else ""),
            "deadline_bn": bn.bn_date(deadline) if deadline else "",
        },
    }


async def render(jobs: list[tuple[str, dict[str, Any], Path]]) -> list[Path]:
    """jobs: (template_name, context, out_png). Returns paths written."""
    out: list[Path] = []
    tmp = settings.data_dir / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = await browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
        for template, ctx, png in jobs:
            html = env.get_template(f"{template}.html.j2").render(**ctx)
            html_path = tmp / (png.stem + ".html")
            html_path.write_text(html, encoding="utf-8")
            await page.goto(html_path.as_uri())
            try:
                await page.wait_for_function("window.__ready === true", timeout=20000)
            except Exception:  # noqa: BLE001
                log.warning("poster %s: fit script timed out, capturing anyway", png.name)
            png.parent.mkdir(parents=True, exist_ok=True)
            await page.screenshot(path=str(png), type="png")
            out.append(png)
        await browser.close()
    return out
