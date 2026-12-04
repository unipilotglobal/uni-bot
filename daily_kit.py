"""UniPilot daily kit: render posters + captions from JSON, with the bot's own designs.

    python daily_kit.py schema              print the JSON shapes to fill (facts / post) and the writing rules
    python daily_kit.py render posts.json out/    make out/NN_kind.png, out/NN_kind.txt and out/captions.md

posts.json is a list of items:
  {"kind": "scholarship" | "phd" | "guide" | "myth" | "poll" | "quiz" | "story" | "roundup",
   "facts": {...record_opportunity fields...},     # scholarship / phd only
   "post":  {...compose_post or evergreen fields...},
   "source_url": "https://official.page/...",       # the official page the facts were checked on
   "original_post": "https://linkedin.com/...",     # optional: where it was first seen (LinkedIn etc.)
   "template": "spotlight",                         # optional; otherwise chosen automatically
   "caption": "..."}                                # optional: full caption text instead of the built one
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from pathlib import Path

from bot import ai, bn, poster
from bot.content import TEMPLATE_FOR, evergreen_caption
from bot.pipeline import build_caption


def schema() -> None:
    print("## Writing rules\n" + ai.STYLE_BN)
    print("\n## facts (scholarship / phd): fields of record_opportunity")
    print(json.dumps(ai.EXTRACT_TOOL["input_schema"], ensure_ascii=False, indent=1))
    print("\n## post for scholarship / phd: fields of compose_post")
    print(json.dumps(ai.POST_TOOL["input_schema"], ensure_ascii=False, indent=1))
    print("\n## post for guide / myth / poll / quiz")
    for k, v in ai.EVERGREEN_RULES.items():
        print(f"- {k}: {v}")
    print(json.dumps(ai.EVERGREEN_TOOL["input_schema"], ensure_ascii=False, indent=1))
    print("\n## post for story")
    print(json.dumps(ai.STORY_TOOL["input_schema"], ensure_ascii=False, indent=1))
    print('\n## post for roundup\n{"poster": {"kicker_bn": "সাপ্তাহিক রাউন্ডআপ", "title_bn": "...", '
          '"items": [{"date": "১৫ জানুয়ারি", "name": "..."}]}}  + give "caption" with every link')


async def render(src: Path, out: Path) -> None:
    items = json.loads(src.read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    today = date.today()
    jobs, recent, md = [], [], []
    for i, it in enumerate(items, 1):
        kind, post = it["kind"], it.get("post", {})
        if kind in ("scholarship", "phd"):
            facts = dict(it.get("facts", {}), _kind=kind)
            url = it.get("source_url") or facts.get("apply_url", "")
            dl = bn.parse_iso(facts.get("deadline_iso"))
            options = poster.available_templates(facts, post, bn.days_left(dl, today))
            tpl = it.get("template") if it.get("template") in options else poster.choose_template(options, recent)
            ctx = poster.build_context(tpl, facts, post, today, url)
            caption = it.get("caption") or build_caption(post, facts.get("apply_url") or url, it.get("original_post", ""))
        else:
            tpl = TEMPLATE_FOR[kind]
            ctx = poster.evergreen_context(tpl, kind, post)
            caption = it.get("caption") or evergreen_caption(post)
        recent.insert(0, tpl)
        png = out / f"{i:02d}_{kind}.png"
        (out / f"{i:02d}_{kind}.txt").write_text(caption, encoding="utf-8")
        jobs.append((tpl, ctx, png))
        md.append(f"## {i:02d} · {kind} · {tpl}\n\n{caption}\n")
    await poster.render(jobs)
    (out / "captions.md").write_text("\n---\n\n".join(md), encoding="utf-8")
    print("\n".join(str(j[2]) for j in jobs))


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "schema":
        schema()
    elif len(sys.argv) == 4 and sys.argv[1] == "render":
        asyncio.run(render(Path(sys.argv[2]), Path(sys.argv[3])))
    else:
        print(__doc__)
