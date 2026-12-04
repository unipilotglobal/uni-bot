"""Start the bot:  python run.py"""
import logging
import sys

from bot.config import settings
from bot.telegram_bot import build_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


def main() -> None:
    if not settings.telegram_token:
        sys.exit("Missing TELEGRAM_BOT_TOKEN in .env  (copy .env.example to .env and fill it in)")
    if not settings.ai_ready:
        need = {"github": "GITHUB_MODELS_TOKEN", "gemini": "GEMINI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
        sys.exit(f"AI_PROVIDER={settings.ai_provider} needs {need.get(settings.ai_provider, '?')} in .env")
    if not settings.admin_ids:
        print("ADMIN_CHAT_IDS is empty: send /myid to the bot, put the number in .env, restart.")
    build_app().run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
