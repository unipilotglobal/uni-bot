"""All settings come from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _list(name: str, default: str = "") -> list[str]:
    raw = os.getenv(name, default)
    return [x.strip() for x in raw.split(",") if x.strip()]


@dataclass
class Settings:
    # Telegram
    telegram_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    admin_ids: list[int] = field(default_factory=lambda: [int(x) for x in _list("ADMIN_CHAT_IDS")])

    # AI provider: gemini (free tier, Google AI Studio key) | github (GitHub Models, retired 30 July 2026) | gemini (free tier) | anthropic (Claude, paid, best + web search)
    ai_provider: str = os.getenv("AI_PROVIDER", "gemini").lower()
    # GitHub Models: inside GitHub Actions the built-in GITHUB_TOKEN works; on a PC use a fine-grained token with "Models: read"
    github_token: str = os.getenv("GITHUB_MODELS_TOKEN") or os.getenv("GITHUB_TOKEN", "")
    gemini_key: str = os.getenv("GEMINI_API_KEY", "")
    # Free web search (Tavily, 1,000 searches/month): finds USA/Canada RA/TA, PhD boards, LinkedIn posts
    tavily_key: str = os.getenv("TAVILY_API_KEY", "")
    # Model for reading pages / fact-checks (many calls) and for writing Bengali posts (few calls)
    model_fast: str = os.getenv("MODEL_FAST", "")
    model_writer: str = os.getenv("MODEL_WRITER", "")
    # Claude (Anthropic API, paid)
    anthropic_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    claude_model: str = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")
    web_search_tool: str = os.getenv("WEB_SEARCH_TOOL", "web_search_20250305")
    web_search_enabled: bool = os.getenv("WEB_SEARCH", "true").lower() == "true"
    verify_posts: bool = os.getenv("VERIFY_POSTS", "true").lower() == "true"

    # Facebook Page (optional: without it you post manually)
    fb_page_id: str = os.getenv("FB_PAGE_ID", "")
    fb_page_token: str = os.getenv("FB_PAGE_TOKEN", "")
    fb_graph_version: str = os.getenv("FB_GRAPH_VERSION", "v26.0")
    # Posting slots (Dhaka time). Approved posts are scheduled into the next free slot.
    # Leave empty to publish immediately on approval.
    fb_slots: list[str] = field(default_factory=lambda: _list("FB_POST_SLOTS", "10:00,12:30,15:30,19:30,21:00,22:30"))
    # Daily opportunity digest (one post listing everything found that day). Empty = off.
    digest_time: str = os.getenv("FB_DIGEST_TIME", "20:00")

    # Daily run
    timezone: ZoneInfo = ZoneInfo(os.getenv("TIMEZONE", "Asia/Dhaka"))
    daily_time: str = os.getenv("DAILY_TIME", "08:00")
    posts_per_day: int = int(os.getenv("POSTS_PER_DAY", "4"))
    # What a normal day looks like. The numbers are shares of POSTS_PER_DAY.
    daily_mix: str = os.getenv("DAILY_MIX", "scholarship:2,phd:2")
    # Weekly extras (Dhaka weekday 0=Mon ... 6=Sun). Each one replaces one opportunity post that day,
    # so the day still has POSTS_PER_DAY posts + the daily update.
    weekly_extras: str = os.getenv("WEEKLY_EXTRAS", "0:engage,2:mentor,3:engage,5:website")
    roundup_weekday: int = int(os.getenv("ROUNDUP_WEEKDAY", "4"))  # 0=Mon ... 4=Fri
    cooldown_days: int = int(os.getenv("REPOST_COOLDOWN_DAYS", "45"))
    deadline_alert_days: int = int(os.getenv("DEADLINE_ALERT_DAYS", "21"))

    # Paths
    root: Path = ROOT
    data_dir: Path = ROOT / "data"
    db_path: Path = ROOT / "data" / "bot.db"
    sources_file: Path = ROOT / "config" / "sources.yaml"
    templates_dir: Path = ROOT / "templates"
    assets_dir: Path = ROOT / "assets"

    # Brand
    site_url: str = os.getenv("SITE_URL", "unipilotglobal.com")

    @property
    def facebook_enabled(self) -> bool:
        return bool(self.fb_page_id and self.fb_page_token)

    @property
    def ai_ready(self) -> bool:
        return bool({"github": self.github_token, "gemini": self.gemini_key,
                     "anthropic": self.anthropic_key}.get(self.ai_provider))

    @property
    def can_web_search(self) -> bool:
        # web search needs Claude's search tool; the free providers find opportunities via sources, catalogues and job boards
        return self.web_search_enabled and self.ai_provider == "anthropic"

    def models(self) -> tuple[str, str]:
        defaults = {"github": ("openai/gpt-4o-mini", "openai/gpt-4.1"),
                    "gemini": ("gemini-3.5-flash-lite", "gemini-3.6-flash"),
                    "anthropic": (self.claude_model, self.claude_model)}[self.ai_provider]
        return (self.model_fast or defaults[0], self.model_writer or defaults[1])


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
