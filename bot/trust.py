"""Decide whether a website can be used as a source (see config/trusted.yaml)."""
from __future__ import annotations

import functools

import yaml

from .config import settings
from .sources import domain, load_sources

OFFICIAL_TYPES = {"university", "government", "funder", "eu", "research_institute", "embassy"}
UNI_HINTS = ("univ", "uni-", "-uni.", "university", "universit", "college", "institut",
             "polytechnic", "hochschule", "tu-", "tum.de", "ethz.ch", "epfl.ch", "kth.se", "chalmers.se")


@functools.lru_cache(maxsize=1)
def _cfg() -> dict:
    path = settings.root / "config" / "trusted.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    allow = {d.lower() for d in data.get("allow", [])}
    allow |= {domain(s.url) for s in load_sources()}
    return {"allow": allow, "block": {d.lower() for d in data.get("block", [])},
            "suffixes": tuple(s.lower() for s in data.get("official_suffixes", []))}


def reload() -> None:
    _cfg.cache_clear()


def _match(host: str, names: set[str]) -> bool:
    return any(host == n or host.endswith("." + n) for n in names)


def is_blocked(url: str) -> bool:
    return _match(domain(url), _cfg()["block"])


def status(url: str) -> str:
    """'trusted' | 'blocked' | 'unknown' (unknown = let Claude judge the page)."""
    host = domain(url)
    cfg = _cfg()
    if not host or _match(host, cfg["block"]):
        return "blocked"
    if _match(host, cfg["allow"]) or host.endswith(cfg["suffixes"]) or any(h in host for h in UNI_HINTS):
        return "trusted"
    return "unknown"


def accept(url: str, publisher_type: str | None) -> bool:
    s = status(url)
    if s == "blocked":
        return False
    if s == "trusted":
        return True
    return (publisher_type or "") in OFFICIAL_TYPES
