"""Bengali text helpers: digits, dates, countdowns, country names."""
from __future__ import annotations

from datetime import date

_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
MONTHS = ["জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই",
          "আগস্ট", "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর"]

LEVELS = {
    "bachelor": "ব্যাচেলর", "masters": "মাস্টার্স", "phd": "পিএইচডি",
    "postdoc": "পোস্টডক", "short_course": "শর্ট কোর্স", "other": "অন্যান্য",
}
FUNDING = {"full": "ফুলি ফান্ডেড", "partial": "আংশিক ফান্ডেড", "salary": "বেতনসহ পজিশন", "unknown": ""}

COUNTRIES = {
    "DE": "জার্মানি", "HU": "হাঙ্গেরি", "IT": "ইতালি", "FR": "ফ্রান্স", "NL": "নেদারল্যান্ডস",
    "JP": "জাপান", "KR": "দক্ষিণ কোরিয়া", "CN": "চীন", "TR": "তুরস্ক", "GB": "যুক্তরাজ্য",
    "US": "যুক্তরাষ্ট্র", "CA": "কানাডা", "AU": "অস্ট্রেলিয়া", "NZ": "নিউজিল্যান্ড", "SE": "সুইডেন",
    "IE": "আয়ারল্যান্ড", "BE": "বেলজিয়াম", "AT": "অস্ট্রিয়া", "PL": "পোল্যান্ড", "CH": "সুইজারল্যান্ড",
    "SA": "সৌদি আরব", "RU": "রাশিয়া", "RO": "রোমানিয়া", "TW": "তাইওয়ান", "MY": "মালয়েশিয়া",
    "BN": "ব্রুনাই", "EU": "ইউরোপ", "ES": "স্পেন", "PT": "পর্তুগাল", "FI": "ফিনল্যান্ড",
    "NO": "নরওয়ে", "DK": "ডেনমার্ক", "CZ": "চেক প্রজাতন্ত্র", "TH": "থাইল্যান্ড",
}


def bn_digits(x: object) -> str:
    return str(x).translate(_DIGITS)


def bn_date(d: date, with_year: bool = True) -> str:
    s = f"{bn_digits(d.day)} {MONTHS[d.month - 1]}"
    return f"{s} {bn_digits(d.year)}" if with_year else s


def parse_iso(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def days_left(deadline: date | None, today: date) -> int | None:
    if not deadline:
        return None
    return (deadline - today).days


def country_bn(code: str, fallback: str = "") -> str:
    return COUNTRIES.get((code or "").upper(), fallback)
