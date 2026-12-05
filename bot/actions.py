"""Run the bot on GitHub Actions for free: no computer has to stay on.

    python -m bot.actions daily   make today's drafts and send them to Telegram
    python -m bot.actions inbox   answer your Telegram messages and button taps since the last run

GitHub runs these on a schedule (.github/workflows/). Between runs the bot is "asleep", so a message
or button tap is answered at the next inbox run (every hour by default, or press "Run workflow").
The bot's memory (data/bot.db) is saved back to the repository after each run.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from datetime import datetime, time as dtime

from . import db
from .config import settings
from .telegram_bot import build_app, run_and_send

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("actions")


async def process_inbox(app) -> int:
    from telegram import Update as _U
    offset = int(db.kv_get("tg_offset", "0") or 0)
    try:
        info = await app.bot.get_webhook_info()
        log.info("telegram: %s update(s) waiting, webhook=%r, allowed=%s",
                 info.pending_update_count, info.url, info.allowed_updates)
        if info.url:
            log.warning("a webhook is set: Telegram sends updates there, not to this bot. Removing it.")
            await app.bot.delete_webhook()
    except Exception as e:  # noqa: BLE001
        log.warning("webhook check failed: %s", e)
    updates = await app.bot.get_updates(offset=offset, timeout=0, allowed_updates=list(_U.ALL_TYPES))
    log.info("asked from update %s, got %s", offset, [u.update_id for u in updates])
    for u in updates:
        if u.callback_query:
            log.info("update %s: button %s", u.update_id, u.callback_query.data)
        elif u.message:
            log.info("update %s: message %r", u.update_id, (u.message.text or "")[:40])
        else:
            log.info("update %s: other", u.update_id)
        try:
            await app.process_update(u)
        except Exception:  # noqa: BLE001
            log.exception("update %s failed", u.update_id)
        db.kv_set("tg_offset", str(u.update_id + 1))
    if updates:  # tell Telegram these are handled
        await app.bot.get_updates(offset=updates[-1].update_id + 1, timeout=0)
    return len(updates)


async def main(mode: str) -> None:
    if not settings.telegram_token:
        sys.exit("TELEGRAM_BOT_TOKEN secret is missing")
    saved = db.kv_get("posts_per_day")
    if saved:
        settings.posts_per_day = int(saved)
    app = build_app()
    await app.initialize()
    try:
        n = await process_inbox(app)  # always handle waiting messages first (settings, approvals)
        log.info("handled %d Telegram updates", n)
        # GitHub sometimes skips or delays the 07:30 timetable. Every hourly inbox run therefore checks:
        # if today's posts have not been made yet and it is past 07:30 Dhaka time, make them now.
        now = datetime.now(settings.timezone)
        today = now.date().isoformat()
        if mode == "inbox" and db.kv_get("last_daily_run") != today and now.time() >= dtime(7, 30):
            log.info("today's daily run has not happened yet: running it now")
            mode = "daily"
        if mode == "daily" and os.getenv("GITHUB_EVENT_NAME") == "schedule" and db.kv_get("last_daily_run") == today:
            log.info("today's posts were already made (catch-up run); skipping the late timetable run")
            mode = "inbox"
        if mode == "daily":
            db.kv_set("last_daily_run", today)
            if not settings.admin_ids:
                log.warning("ADMIN_CHAT_IDS secret is empty: send /myid to the bot, add the number as a secret")
            elif not settings.ai_ready:
                log.error("AI provider %s has no key/token", settings.ai_provider)
            else:
                await run_and_send(app)
    finally:
        await app.shutdown()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "inbox"))
