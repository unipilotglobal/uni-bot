"""Everything Claude does, each with a forced tool call so the output is always structured:
- discover:        search the web for new official opportunities
- extract_facts:   read one page and record ONLY facts written on it
- compose_post:    Bengali caption + poster text for a scholarship / PhD position
- compose_evergreen: guide, myth vs fact, poll, quiz
- compose_story:   format a real student story the admin sent
- verify_post:     check a caption against the recorded facts
"""
from __future__ import annotations

import json
import logging
from datetime import date
from typing import Any

from anthropic import AsyncAnthropic

from .config import settings

import asyncio as _asyncio
log = logging.getLogger(__name__)
_AI_SEM = _asyncio.Semaphore(2)  # free tiers allow only a few parallel requests
_client: AsyncAnthropic | None = None
_oai = None

OPENAI_COMPATIBLE = {
    "github": "https://models.github.ai/inference",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
}


def client() -> AsyncAnthropic:
    global _client
    if _client is None:
        _client = AsyncAnthropic(api_key=settings.anthropic_key)
    return _client


def oai():
    """OpenAI-compatible client for the free providers (GitHub Models, Gemini)."""
    global _oai
    if _oai is None:
        from openai import AsyncOpenAI
        key = settings.github_token if settings.ai_provider == "github" else settings.gemini_key
        _oai = AsyncOpenAI(base_url=OPENAI_COMPATIBLE[settings.ai_provider], api_key=key, max_retries=4)
    return _oai


async def _tool_call(system: str, user: str, tool: dict, max_tokens: int = 2500, writer: bool = False) -> dict[str, Any] | None:
    """Ask the model and force it to answer through `tool`, so we always get structured data."""
    fast, write = settings.models()
    model = write if writer else fast
    if settings.ai_provider == "anthropic":
        resp = await client().messages.create(
            model=model, max_tokens=max_tokens, system=system, tools=[tool],
            tool_choice={"type": "tool", "name": tool["name"]},
            messages=[{"role": "user", "content": user}],
        )
        for block in resp.content:
            if block.type == "tool_use":
                return dict(block.input)
        return None

    fn = {"type": "function", "function": {"name": tool["name"], "description": tool["description"],
                                           "parameters": tool["input_schema"]}}
    choices = [{"type": "function", "function": {"name": tool["name"]}}, "required", None]
    last_err = ""
    for choice in choices:
        room = 8192 if settings.ai_provider == "gemini" else min(max_tokens, 4000)  # Gemini 3 also spends tokens thinking
        body = {"model": model, "max_tokens": room,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "tools": [fn]}
        if choice:
            body["tool_choice"] = choice
        else:  # last try: ask for plain JSON
            body.pop("tools")
            body["messages"][0]["content"] += ("\n\nAnswer ONLY with one JSON object matching this schema: "
                                               + json.dumps(tool["input_schema"], ensure_ascii=False))
        data, last_err = await _post_chat(body)
        if data is None:
            if last_err.startswith("400"):
                continue  # this provider does not accept this tool_choice form
            raise RuntimeError(last_err)
        msg = (data.get("choices") or [{}])[0].get("message") or {}
        for call in msg.get("tool_calls") or []:
            try:
                return json.loads(call["function"]["arguments"])
            except (KeyError, json.JSONDecodeError):
                log.warning("bad JSON in tool call, retrying")
        txt = (msg.get("content") or "").strip()
        if "{" in txt:
            try:
                return json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
            except json.JSONDecodeError:
                pass
        last_err = f"no usable answer: {txt[:120]!r}"
    raise RuntimeError(last_err or "no answer")


async def _post_chat(body: dict) -> tuple[dict | None, str]:
    """POST an OpenAI-style chat request to GitHub Models / Gemini. Returns (json, error)."""
    import asyncio
    import httpx
    if settings.ai_provider == "github":
        if True:  # GitHub Models was retired on 30 July 2026: the endpoint now only answers "OK"
            return None, ("GitHub Models was retired by GitHub on 30 July 2026. Set the repository variable "
                          "AI_PROVIDER to gemini and add the GEMINI_API_KEY secret.")
        url = "https://models.github.ai/inference/chat/completions"
        key = settings.github_token
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    else:
        url = OPENAI_COMPATIBLE["gemini"].rstrip("/") + "/chat/completions"
        key = settings.gemini_key
        headers = {}
    headers |= {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    async with _AI_SEM:
        for attempt in range(5):
            async with httpx.AsyncClient(timeout=120) as c:
                r = await c.post(url, json=body, headers=headers)
            if r.status_code == 429 or r.status_code >= 500:
                wait = min(int(r.headers.get("retry-after", "0") or 0) or 15 * (attempt + 1), 90)
                log.warning("AI %s, waiting %ss", r.status_code, wait)
                await asyncio.sleep(wait)
                continue
            if r.status_code != 200:
                return None, f"{r.status_code} {r.text[:200]}"
            try:
                return r.json(), ""
            except ValueError:
                return None, f"not JSON ({r.headers.get('content-type')}): {r.text[:200]}"
        return None, "429 rate limit: the free daily/minute limit was reached"


STYLE_BN = """Write in natural, warm Bengali, like a helpful senior who studied abroad. Clear, trustworthy, attractive, never clickbait.
Keep official programme, university, test and degree names in English (e.g. Erasmus Mundus, IELTS, PhD).
Never mention UniPilot prices. Never promise results ("guaranteed", "100%"). Use Bengali digits."""

# ================================================================ discovery (web search)
CANDIDATES_TOOL = {
    "name": "record_candidates",
    "description": "Record the official pages found.",
    "input_schema": {
        "type": "object",
        "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
            "url": {"type": "string"}, "title": {"type": "string"},
            "kind": {"type": "string", "enum": ["scholarship", "phd"]},
        }, "required": ["url", "title", "kind"]}}},
        "required": ["items"],
    },
}


async def discover(queries: list[str], blocked: list[str], today: date) -> list[dict[str, str]]:
    """Use Claude's web search to find official pages for current opportunities."""
    search_tool = {"type": settings.web_search_tool, "name": "web_search", "max_uses": max(3, len(queries) * 2)}
    if blocked:
        search_tool["blocked_domains"] = blocked[:100]
    system = ("You find CURRENT study-abroad opportunities for Bangladeshi students: scholarships, fellowships, "
              "funded master's programmes, PhD and research positions. Keep ONLY pages on official websites "
              "(the funder, government, university, research institute, EU portals, academic job boards). "
              "Skip blogs, news sites, aggregators and pages about calls that already closed. "
              "Prefer the most specific page (the programme or position itself, not a home page). "
              "When done, call record_candidates once with everything you found.")
    user = f"Today is {today.isoformat()}. Search with these queries and collect up to 4 official pages per query:\n" + \
           "\n".join(f"- {q}" for q in queries)
    resp = await client().messages.create(
        model=settings.claude_model, max_tokens=4000, system=system,
        tools=[search_tool, CANDIDATES_TOOL], messages=[{"role": "user", "content": user}],
    )
    for block in resp.content:
        if block.type == "tool_use" and block.name == "record_candidates":
            return list(block.input.get("items", []))
    return []


# ================================================================ extraction
EXTRACT_TOOL = {
    "name": "record_opportunity",
    "description": "Record the facts about ONE opportunity described on the page.",
    "input_schema": {
        "type": "object",
        "properties": {
            "is_scholarship_info": {"type": "boolean", "description": "True only if the page describes ONE specific opportunity with enough facts to post about."},
            "opportunity_type": {"type": "string", "enum": ["scholarship", "masters_programme", "phd_position", "postdoc", "fellowship", "short_course", "internship", "other"]},
            "publisher_type": {"type": "string", "enum": ["university", "government", "funder", "eu", "research_institute", "embassy", "job_board", "aggregator", "blog", "news", "social_media", "other"],
                               "description": "Who published this page."},
            "name": {"type": "string", "description": "Official programme or position title exactly as on the page."},
            "provider": {"type": "string", "description": "Funder or organisation."},
            "university": {"type": "string", "description": "Host university/institute if stated."},
            "field": {"type": "string", "description": "Subject area, short."},
            "supervisor": {"type": "string", "description": "Supervisor or contact name if stated (public, on the page)."},
            "country_code": {"type": "string", "description": "ISO-2 of the main host country, 'EU' for several EU countries, '' if unclear."},
            "host_countries": {"type": "array", "items": {"type": "string"}},
            "levels": {"type": "array", "items": {"type": "string", "enum": ["bachelor", "masters", "phd", "postdoc", "short_course", "other"]}},
            "funding": {"type": "string", "enum": ["full", "partial", "salary", "unknown"],
                        "description": "'full' only if stated fully funded or tuition AND living costs are covered; 'salary' for employment contracts."},
            "benefits": {"type": "array", "items": {"type": "string"}},
            "eligible_for_bangladesh": {"type": "string", "enum": ["yes", "no", "unknown"],
                                        "description": "'yes' only if Bangladesh, all nationalities or a group that includes Bangladesh is stated; 'no' if excluded."},
            "requirements": {"type": "array", "items": {"type": "string"}},
            "documents": {"type": "array", "items": {"type": "string"}},
            "application_steps": {"type": "array", "items": {"type": "string"}},
            "deadline_iso": {"type": "string", "description": "YYYY-MM-DD only for a complete date of the current/next call, else ''."},
            "deadline_note": {"type": "string"},
            "status": {"type": "string", "enum": ["open", "upcoming", "closed", "unknown"]},
            "apply_url": {"type": "string"},
            "evidence": {"type": "array", "items": {"type": "string"}, "description": "Up to 6 short verbatim quotes supporting funding, eligibility and deadline."},
        },
        "required": ["is_scholarship_info", "opportunity_type", "publisher_type", "name", "funding",
                     "eligible_for_bangladesh", "status", "evidence"],
    },
}

EXTRACT_SYSTEM = """You extract opportunity facts for a Bangladeshi student-guidance page.
- Use ONLY the text provided. Never add facts from memory, never guess.
- Missing facts stay empty or 'unknown'.
- deadline_iso only for a complete date of the current or next call. An old year's deadline means status 'closed' or 'unknown'.
- Keep official names in their original language.
- A general list, home page or news article without one clear opportunity: is_scholarship_info=false."""


async def extract_facts(page_text: str, url: str, source_name: str, today: date) -> dict[str, Any] | None:
    return await _tool_call(EXTRACT_SYSTEM,
                            f"Today: {today.isoformat()}\nSource: {source_name}\nURL: {url}\n\nTEXT START\n{page_text}\nTEXT END",
                            EXTRACT_TOOL, 2200)


# ================================================================ scholarship / PhD posts
POST_TOOL = {
    "name": "make_post",
    "description": "Write the Bengali Facebook caption and the poster text.",
    "input_schema": {
        "type": "object",
        "properties": {
            "caption_bn": {"type": "string", "description": "Hook line with one emoji; 1-2 intro lines; 3-6 lines starting with ✅; a line starting with 📅 for the deadline. No links, hashtags or call to action."},
            "hashtags": {"type": "array", "items": {"type": "string"}},
            "poster": {"type": "object", "properties": {
                "kicker_bn": {"type": "string", "description": "Very short top label, e.g. 'স্কলারশিপ • মাস্টার্স • ফুলি ফান্ডেড' or 'PhD পজিশন • জার্মানি'."},
                "subtitle_bn": {"type": "string", "description": "One catchy line, max 60 characters."},
                "badge_bn": {"type": "string", "description": "2-3 words or ''."},
                "hook_bn": {"type": "string", "description": "Short attention line, max 45 characters."},
                "benefits_bn": {"type": "array", "items": {"type": "string"}, "description": "Max 4, each max 32 characters."},
                "requirements_bn": {"type": "array", "items": {"type": "string"}, "description": "Max 6, each max 40 characters."},
                "steps_bn": {"type": "array", "items": {"type": "string"}, "description": "Max 5, each max 42 characters."},
                "field_bn": {"type": "string", "description": "Subject area in short Bengali/English, or ''."},
                "funding_bn": {"type": "string", "description": "Short funding line, e.g. 'ফুলি ফান্ডেড' or 'বেতনসহ চাকরি', or ''."},
            }, "required": ["kicker_bn", "subtitle_bn", "hook_bn", "benefits_bn", "requirements_bn", "steps_bn"]},
        },
        "required": ["caption_bn", "hashtags", "poster"],
    },
}


async def compose_post(facts: dict[str, Any], today: date, deadline_text: str, kind: str = "scholarship") -> dict[str, Any] | None:
    what = ("a funded PhD / research position. Explain who it suits, the topic, the host, funding (only if stated) and how to apply."
            if kind == "phd" else "a scholarship or funded programme.")
    system = (f"You write Facebook posts for UniPilot Global, a scholarship guidance page for Bangladeshi students. This post is about {what}\n"
              f"{STYLE_BN}\nUse ONLY the facts given. If a fact is missing, do not mention it. If eligibility for Bangladesh is 'unknown', "
              "say readers should check eligibility on the official page.")
    user = (f"Today: {today.isoformat()}\nDeadline (already in Bengali): {deadline_text or 'unknown'}\n"
            f"FACTS JSON:\n{json.dumps(facts, ensure_ascii=False, indent=1)}")
    return await _tool_call(system, user, POST_TOOL, writer=True)


# ================================================================ evergreen posts
EVERGREEN_TOOL = {
    "name": "make_evergreen",
    "description": "Write an evergreen Facebook post (guide, myth vs fact, poll or quiz) and its poster text.",
    "input_schema": {
        "type": "object",
        "properties": {
            "caption_bn": {"type": "string", "description": "Full Bengali caption without hashtags and without the UniPilot call to action (added later)."},
            "hashtags": {"type": "array", "items": {"type": "string"}},
            "poster": {"type": "object", "properties": {
                "kicker_bn": {"type": "string"},
                "title_bn": {"type": "string", "description": "Poster headline, max 40 characters."},
                "points_bn": {"type": "array", "items": {"type": "string"}, "description": "guide: 4-6 short points, each max 42 characters."},
                "myth_bn": {"type": "string", "description": "myth: the wrong belief, max 90 characters."},
                "fact_bn": {"type": "string", "description": "myth: the correct fact, max 150 characters."},
                "question_bn": {"type": "string", "description": "poll/quiz: the question, max 70 characters."},
                "options_bn": {"type": "array", "items": {"type": "string"}, "description": "poll/quiz: exactly 4 options, each max 28 characters."},
            }, "required": ["kicker_bn", "title_bn"]},
        },
        "required": ["caption_bn", "hashtags", "poster"],
    },
}

EVERGREEN_RULES = {
    "guide": "A practical how-to or free-template style guide. Give 4-6 clear steps or points students can use today. End the caption by inviting them to the free guides and templates on unipilotglobal.com.",
    "myth": "Myth vs fact. State the common wrong belief, then the correct, balanced fact with a short explanation and one practical tip.",
    "poll": "An engaging poll that invites comments. Exactly 4 options labelled A-D in the caption; ask readers to comment their letter. No right answer.",
    "mentor": ("Promote UniPilot's PILOTS (mentors) for the topic angle given. Facts you may use, nothing else: pilots are "
               "people who won scholarships (e.g. Erasmus Mundus, MSCA) and studied abroad; students open a pilot's profile to "
               "see their journey, filter by country, scholarship or field, pick a time and have a one-to-one video call, and "
               "leave with a clear plan for their application; some pilots offer free slots (depends on the pilot); booking "
               "needs a free sign-in. Link: unipilotglobal.com/pilots.html. Do NOT mention prices or payment, do NOT invent "
               "names, numbers, success rates or testimonials. Say UniPilot is not an agency. poster.points_bn: 4-5 short "
               "benefits or steps."),
    "website": ("Promote one part of the UniPilot website for the topic angle given. Facts you may use, nothing else: "
                "unipilotglobal.com/scholarships.html = scholarship and internship finder on six continents, filters by "
                "degree, subject, continent and country, every listing links to its official page; "
                "unipilotglobal.com/materials.html = free guides, SOP and CV templates, checklists, video guides, seminars "
                "and their recordings; unipilotglobal.com/visa.html = visa guidance by destination (processing time, key "
                "documents, official link); unipilotglobal.com/services.html = SOP and CV review; free sign-in for "
                "materials. Give the exact page link. Do NOT mention prices, do NOT invent numbers. Say UniPilot is not an "
                "agency. poster.points_bn: 4-5 short features or steps."),
    "quiz": "A quiz with exactly 4 options A-D and ONE correct answer. In the caption, ask readers to comment their answer and say the answer will be in the comments (do not reveal it in the caption). Put the correct answer and a 1-2 line explanation after a line '— উত্তর (কমেন্টে দিন) —' at the very end of the caption.",
}


async def compose_evergreen(kind: str, topic: str) -> dict[str, Any] | None:
    system = (f"You write evergreen Facebook posts for UniPilot Global, a scholarship guidance page for Bangladeshi students.\n{STYLE_BN}\n"
              "Content must be accurate, general advice that stays true for years: no years, no specific deadlines, no invented statistics, "
              "no made-up people or testimonials. If a detail varies by country or programme, say so.")
    return await _tool_call(system, f"Post type: {kind}\nRules: {EVERGREEN_RULES[kind]}\nTopic: {topic}", EVERGREEN_TOOL, writer=True)


# ================================================================ real stories from the admin
STORY_TOOL = {
    "name": "make_story",
    "description": "Format a real student story for Facebook.",
    "input_schema": {
        "type": "object",
        "properties": {
            "caption_bn": {"type": "string", "description": "The story retold in Bengali, faithful to the text, with 2-3 lessons for readers at the end."},
            "hashtags": {"type": "array", "items": {"type": "string"}},
            "poster": {"type": "object", "properties": {
                "kicker_bn": {"type": "string"},
                "quote_bn": {"type": "string", "description": "One short quote-style line from the story, max 160 characters."},
                "name": {"type": "string", "description": "Name exactly as given, or 'একজন শিক্ষার্থী' if none."},
                "role_bn": {"type": "string", "description": "e.g. programme/university as given, or ''."},
            }, "required": ["kicker_bn", "quote_bn", "name"]},
        },
        "required": ["caption_bn", "hashtags", "poster"],
    },
}


async def compose_story(text: str) -> dict[str, Any] | None:
    system = (f"You format a REAL student story sent by the page admin.\n{STYLE_BN}\n"
              "Do not add any event, number or detail that is not in the text. Do not invent quotes beyond light rephrasing.")
    return await _tool_call(system, f"STORY TEXT:\n{text}", STORY_TOOL, writer=True)


# ================================================================ verification
VERIFY_TOOL = {
    "name": "report_check",
    "description": "Report claims in the caption that the facts do not support.",
    "input_schema": {"type": "object", "properties": {
        "issues": {"type": "array", "items": {"type": "string"}, "description": "Each unsupported or wrong claim, in short Bengali. Empty if all good."}},
        "required": ["issues"]},
}


async def verify_post(caption: str, facts: dict[str, Any]) -> list[str]:
    system = ("You are a strict fact-checker. Compare the Bengali caption with the FACTS JSON (and its evidence quotes). "
              "List any claim about funding, eligibility, deadline, benefits, country or level that the facts do not support. "
              "Ignore style, general advice and the fixed lines about checking the official site.")
    out = await _tool_call(system, f"FACTS:\n{json.dumps(facts, ensure_ascii=False)}\n\nCAPTION:\n{caption}", VERIFY_TOOL, 800)
    return list((out or {}).get("issues", []))


# ================================================================ pilot (mentor) feature posts
PILOT_TOOL = {
    "name": "make_pilot_post",
    "description": "Write a Bengali Facebook caption introducing one UniPilot pilot (mentor).",
    "input_schema": {"type": "object", "properties": {
        "caption_bn": {"type": "string", "description": "Bengali caption, 90-160 words, without hashtags and without the UniPilot footer."},
        "hashtags": {"type": "array", "items": {"type": "string"}},
    }, "required": ["caption_bn", "hashtags"]},
}


async def compose_pilot(profile: dict[str, Any]) -> dict[str, Any] | None:
    system = (f"You introduce one UniPilot pilot (a mentor who won scholarships and studied abroad) to Bangladeshi students.\n{STYLE_BN}\n"
              "Use ONLY the facts in the profile. Never add achievements, numbers, prices, results or quotes that are not there. "
              "Names, universities and scholarship names stay in English. Structure: a warm hook; who they are (role, where they "
              "studied, scholarships); 3-5 things they can help with; one line in their own words if a tip or tagline is given "
              "(quote it as theirs); then invite readers to open the profile and book a session at the profile link given. "
              "Mention a free session only if free_session is true. Never mention money or payment.")
    facts = {k: v for k, v in profile.items() if k not in ("photo_url",) and v}
    return await _tool_call(system, "PROFILE:\n" + json.dumps(facts, ensure_ascii=False), PILOT_TOOL, writer=True)
