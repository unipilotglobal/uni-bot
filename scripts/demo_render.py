"""Render one sample poster per template, no API keys needed.
Run:  python -m scripts.demo_render      (from the project folder)
Output: data/demo/*.png   (sample text only, for checking the design)
"""
import asyncio
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot import poster  # noqa: E402
from bot.config import settings  # noqa: E402

TODAY = date.today()

SAMPLES = {
    "spotlight": (
        {"name": "Chevening Scholarships", "provider": "UK Government (FCDO)", "country_code": "GB",
         "levels": ["masters"], "funding": "full", "deadline_iso": (TODAY + timedelta(days=60)).isoformat()},
        {"kicker_bn": "স্কলারশিপ • মাস্টার্স • ফুলি ফান্ডেড", "badge_bn": "ফুলি ফান্ডেড",
         "hook_bn": "যুক্তরাজ্যে এক বছরের মাস্টার্স", "subtitle_bn": "ভবিষ্যৎ নেতাদের জন্য যুক্তরাজ্য সরকারের স্কলারশিপ",
         "benefits_bn": ["টিউশন ফি", "মাসিক ভাতা", "যাতায়াত খরচ"], "requirements_bn": [], "steps_bn": []},
    ),
    "deadline": (
        {"name": "Stipendium Hungaricum", "provider": "Tempus Public Foundation", "country_code": "HU",
         "levels": ["bachelor", "masters", "phd"], "funding": "full", "deadline_iso": (TODAY + timedelta(days=9)).isoformat()},
        {"kicker_bn": "স্কলারশিপ • হাঙ্গেরি", "hook_bn": "আর মাত্র কয়েকদিন!", "subtitle_bn": "ব্যাচেলর, মাস্টার্স ও পিএইচডি — তিন লেভেলেই সুযোগ",
         "benefits_bn": ["টিউশন ফ্রি", "মাসিক ভাতা", "আবাসন সহায়তা", "মেডিকেল ইন্স্যুরেন্স"], "requirements_bn": [], "steps_bn": []},
    ),
    "checklist": (
        {"name": "MEXT Scholarship (Embassy Recommendation)", "provider": "Government of Japan", "country_code": "JP",
         "levels": ["masters", "phd"], "funding": "full"},
        {"kicker_bn": "চেকলিস্ট • জাপান", "subtitle_bn": "",
         "benefits_bn": [], "steps_bn": [],
         "requirements_bn": ["পূরণ করা আবেদন ফর্ম", "একাডেমিক ট্রান্সক্রিপ্ট", "গ্র্যাজুয়েশন সার্টিফিকেট",
                             "রেকমেন্ডেশন লেটার", "স্টাডি প্ল্যান", "মেডিকেল সার্টিফিকেট"]},
    ),
    "country": (
        {"name": "Türkiye Burslari", "provider": "Republic of Türkiye", "country_code": "TR",
         "levels": ["bachelor", "masters", "phd"], "funding": "full"},
        {"kicker_bn": "দেশভিত্তিক গাইড", "badge_bn": "ফুলি ফান্ডেড", "subtitle_bn": "তুরস্ক সরকারের পূর্ণ অর্থায়িত স্কলারশিপ",
         "benefits_bn": ["টিউশন ফি", "মাসিক ভাতা", "আবাসন", "এক বছরের তুর্কি ভাষা কোর্স"], "requirements_bn": [], "steps_bn": []},
    ),
    "benefits": (
        {"name": "DAAD Development-Related Postgraduate Courses", "provider": "DAAD", "country_code": "DE",
         "levels": ["masters"], "funding": "full"},
        {"kicker_bn": "স্কলারশিপ • জার্মানি", "badge_bn": "ফুলি ফান্ডেড", "hook_bn": "পেশাজীবীদের জন্য জার্মানিতে মাস্টার্স",
         "benefits_bn": ["মাসিক ভাতা", "যাতায়াত ভাতা", "স্বাস্থ্য বিমা", "পড়াশোনার ভাতা"], "requirements_bn": [], "steps_bn": []},
    ),
    "steps": (
        {"name": "Erasmus Mundus Joint Masters", "provider": "European Commission", "country_code": "EU",
         "levels": ["masters"], "funding": "full"},
        {"kicker_bn": "আবেদন গাইড • ইউরোপ", "subtitle_bn": "",
         "benefits_bn": [], "requirements_bn": [],
         "steps_bn": ["ক্যাটালগ থেকে প্রোগ্রাম বাছাই করুন", "প্রোগ্রামের যোগ্যতা মিলিয়ে নিন",
                      "ডকুমেন্ট ও মোটিভেশন লেটার তৈরি করুন", "প্রোগ্রামের ওয়েবসাইটে আবেদন করুন",
                      "ফলাফলের ইমেইলের জন্য অপেক্ষা করুন"]},
    ),
}


EVERGREEN = {
    "guide": ("guide", {"kicker_bn": "ফ্রি গাইড", "title_bn": "SOP লেখার ৫টি ধাপ",
                        "points_bn": ["শুরু করুন একটি বাস্তব ঘটনা দিয়ে", "কেন এই প্রোগ্রাম, স্পষ্ট লিখুন", "অভিজ্ঞতা প্রমাণসহ দেখান",
                                      "ক্যারিয়ার লক্ষ্য লিখুন", "শব্দসীমা মেনে চলুন"]}),
    "mythfact": ("myth", {"kicker_bn": "মিথ বনাম সত্যি", "title_bn": "", "myth_bn": "স্কলারশিপ পেতে পারফেক্ট সিজিপিএ লাগবেই",
                          "fact_bn": "ভালো রেজাল্ট সাহায্য করে, কিন্তু মোটিভেশন, অভিজ্ঞতা ও পরিষ্কার পরিকল্পনাও সমান গুরুত্বপূর্ণ।"}),
    "poll": ("poll", {"kicker_bn": "পোল", "title_bn": "", "question_bn": "ফান্ডেড মাস্টার্সের জন্য কোন দেশ বেছে নেবেন?",
                      "options_bn": ["জার্মানি", "হাঙ্গেরি", "জাপান", "তুরস্ক"]}),
    "story": ("story", {"kicker_bn": "শিক্ষার্থীর গল্প", "quote_bn": "তিনবার রিজেক্ট হওয়ার পর চতুর্থবারে স্কলারশিপ পেয়েছি। হাল ছাড়িনি, প্রতিবার SOP আরও ভালো করেছি।",
                        "name": "নমুনা নাম", "role_bn": "উদাহরণ: Erasmus Mundus স্কলার"}),
    "roundup": ("roundup", {"kicker_bn": "সাপ্তাহিক রাউন্ডআপ", "title_bn": "সামনের ৩০ দিনের ডেডলাইন",
                            "items": [{"date": "১২ ডিসেম্বর", "name": "Stipendium Hungaricum"}, {"date": "১৫ ডিসেম্বর", "name": "Erasmus Mundus Joint Master"},
                                      {"date": "২০ ডিসেম্বর", "name": "MSCA Doctoral Network"}, {"date": "৫ জানুয়ারি", "name": "Swedish Institute Scholarships"}]}),
}


async def main() -> None:
    out_dir = settings.data_dir / "demo"
    jobs = []
    for tpl, (facts, poster_text) in SAMPLES.items():
        ctx = poster.build_context(tpl, facts, {"poster": poster_text}, TODAY, "https://example.org")
        ctx["source_domain"] = "নমুনা পোস্টার (ডিজাইন প্রিভিউ)"
        jobs.append((tpl, ctx, out_dir / f"{tpl}.png"))
    for tpl, (kind, p) in EVERGREEN.items():
        ctx = poster.evergreen_context(tpl, kind, {"poster": p})
        ctx["footnote_left"] = "নমুনা পোস্টার (ডিজাইন প্রিভিউ)"
        jobs.append((tpl, ctx, out_dir / f"{tpl}.png"))
    for p in await poster.render(jobs):
        print("wrote", p)


if __name__ == "__main__":
    asyncio.run(main())
