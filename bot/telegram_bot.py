"""Telegram control panel. Every draft comes here first; nothing is published without your tap."""
from __future__ import annotations

import functools
import logging
import os
import re
from datetime import time as dtime
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler,
                          filters)

from . import db, facebook, pipeline
from .config import settings
from .sources import Source, load_sources, save_sources

log = logging.getLogger(__name__)
# On GitHub Actions the bot wakes up only every 15 minutes. Telegram drops button taps that wait that long,
# so there every draft also gets tap-able commands (/ok_24 ...), which are ordinary messages and never get lost.
GITHUB_MODE = os.getenv("GITHUB_ACTIONS") == "true"
ACTION_RX = re.compile(r"^/(ok|no|cap|des|ed)_(\d+)")

HELP = (
    "<b>UniPilot Scholarship Bot</b>\n\n"
    "প্রতিদিন অফিসিয়াল সোর্স, ক্যাটালগ (যেমন সব Erasmus Mundus প্রোগ্রাম), PhD/MSCA জব বোর্ড ও ওয়েব সার্চ থেকে সুযোগ খুঁজি, "
    "যাচাই করি, বাংলা পোস্ট ও পোস্টার বানিয়ে এখানে পাঠাই। আপনি ✅ চাপলে তবেই ফেসবুকে যায়।\n\n"
    "<b>এখনই বানাও</b>\n"
    "/today – আজকের পুরো সেট (যেমন <code>/today 3</code>)\n"
    "/post guide | myth | poll | quiz | roundup – একটা নির্দিষ্ট ধরনের পোস্ট\n"
    "/pilot – ওয়েবসাইটের একজন পাইলটকে নিয়ে পোস্ট (/pilot slug দিয়ে নির্দিষ্ট জন)\n"
    "/digest – ডেইলি অপরচুনিটি আপডেট (আগের আপডেটের পর পাওয়া সব নতুন সুযোগ, মহাদেশ অনুযায়ী)\n"
    "/story গল্পের লেখা – সত্যি শিক্ষার্থীর গল্প (অনুমতি নিয়ে)\n"
    "যেকোনো <b>লিংক</b> পাঠান, অথবা প্রফেসরের <b>LinkedIn পোস্টের লেখা + লিংক</b> পেস্ট করুন – আমি পোস্ট বানাব\n\n"
    "<b>দেখুন</b>\n"
    "/queue – অনুমোদনের অপেক্ষায় থাকা ড্রাফট\n"
    "/scheduled – ফেসবুকে শিডিউল/পাবলিশ করা পোস্ট\n"
    "/backlog – পড়ার অপেক্ষায় কতগুলো সুযোগ আছে\n"
    "/discover – এখনই নতুন সুযোগ খোঁজো\n"
    "/sources – সোর্সের তালিকা ও অবস্থা\n\n"
    "<b>সেটিংস</b>\n"
    "/addsource URL নাম – নতুন অফিসিয়াল সোর্স\n"
    "/removesource নম্বর – সোর্স বাদ\n"
    "/setcount ৬ – প্রতিদিন কয়টা পোস্ট\n"
    "/settime 08:00 – প্রতিদিন কখন বানাবে (ঢাকা সময়)\n"
    "/status – সেটিংস · /myid – আপনার চ্যাট আইডি"
)
KIND_BN = {"scholarship": "🎓 স্কলারশিপ", "phd": "🔬 PhD/রিসার্চ পজিশন", "guide": "📘 গাইড", "myth": "❓ মিথ বনাম সত্যি",
           "poll": "📊 পোল", "quiz": "🧠 কুইজ", "roundup": "⏰ ডেডলাইন রাউন্ডআপ", "story": "💬 শিক্ষার্থীর গল্প",
           "digest": "📰 ডেইলি অপরচুনিটি আপডেট", "pilot": "🧑‍✈️ পাইলট পরিচিতি",
           "mentor": "🧑‍✈️ পাইলট প্রমোশন", "website": "🌐 ওয়েবসাইট প্রমোশন"}


def admin_only(fn):
    @functools.wraps(fn)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *a, **kw):
        uid = update.effective_user.id if update.effective_user else None
        if uid not in settings.admin_ids:
            if update.effective_message:
                await update.effective_message.reply_text(
                    f"এই বট শুধু অ্যাডমিনদের জন্য। আপনার আইডি: {uid}\n"
                    "অ্যাডমিন হতে এই আইডি .env ফাইলের ADMIN_CHAT_IDS-এ যোগ করে বট রিস্টার্ট করুন।")
            return
        return await fn(update, context, *a, **kw)
    return wrapper


def keyboard(pid: int) -> InlineKeyboardMarkup:
    approve = "✅ অনুমোদন ও ফেসবুকে পাঠাও" if settings.facebook_enabled else "✅ অনুমোদন"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(approve, callback_data=f"ok:{pid}"), InlineKeyboardButton("❌ বাদ", callback_data=f"no:{pid}")],
        [InlineKeyboardButton("🔁 নতুন ক্যাপশন", callback_data=f"cap:{pid}"),
         InlineKeyboardButton("🎨 অন্য ডিজাইন", callback_data=f"des:{pid}"),
         InlineKeyboardButton("✏️ এডিট", callback_data=f"ed:{pid}")],
    ])


def commands_text(pid: int) -> str:
    approve = "অনুমোদন ও ফেসবুকে পাঠাও" if settings.facebook_enabled else "অনুমোদন"
    return (f"👆 ড্রাফট #{pid}: নিচের নীল লেখায় চাপ দিন\n"
            f"✅ {approve}: /ok_{pid}\n❌ বাদ: /no_{pid}\n"
            f"🔁 নতুন ক্যাপশন: /cap_{pid}\n🎨 অন্য ডিজাইন: /des_{pid}\n✏️ এডিট: /ed_{pid}")


def split_text(text: str, limit: int = 3900) -> list[str]:
    """Telegram messages hold 4096 characters; split long captions (the daily digest) at paragraph breaks."""
    parts, cur = [], ""
    for para in text.split("\n\n"):
        while len(para) > limit:
            parts.append(para[:limit])
            para = para[limit:]
        if cur and len(cur) + 2 + len(para) > limit:
            parts.append(cur)
            cur = para
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        parts.append(cur)
    return parts


async def send_draft(bot, chat_id: int, pid: int) -> None:
    row = db.get_post(pid)
    kind = row["kind"] or "scholarship"
    sch = db.get_scholarship(row["scholarship_id"]) if row["scholarship_id"] else None
    head = f"📝 ড্রাফট #{pid} • {KIND_BN.get(kind, kind)}\n🎨 ডিজাইন: {row['template']}"
    if sch:
        head += f"\n📌 {sch.get('name', '')}\n🔗 যাচাই করুন: {sch.get('_source_url', '')}"
    if row["warnings"]:
        head += "\n\n⚠️ ফ্যাক্ট-চেকে যা মেলেনি (ঠিক করে নিন):\n" + "\n".join(f"• {w}" for w in row["warnings"].splitlines())
    png = await ensure_poster(bot, row)
    with png.open("rb") as fh:
        msg = await bot.send_photo(chat_id, fh, caption=head[:1024])
    if not row["tg_file_id"] and msg.photo:
        db.update_post(pid, tg_file_id=msg.photo[-1].file_id)  # Telegram keeps the poster for later runs
    chunks = split_text(row["caption"])
    for i, chunk in enumerate(chunks):
        last = i == len(chunks) - 1
        markup = keyboard(pid) if last and not GITHUB_MODE else None
        await bot.send_message(chat_id, chunk, reply_markup=markup, disable_web_page_preview=True)
    await bot.send_message(chat_id, commands_text(pid))


async def ensure_poster(bot, row) -> Path:
    """The poster file, downloading it back from Telegram if this machine does not have it (e.g. GitHub Actions)."""
    png = Path(row["poster_path"] or settings.data_dir / "posters" / f"post_{row['id']}.png")
    if not png.exists() and row["tg_file_id"]:
        png.parent.mkdir(parents=True, exist_ok=True)
        f = await bot.get_file(row["tg_file_id"])
        await f.download_to_drive(str(png))
    return png


async def broadcast(app: Application, text: str) -> None:
    for cid in settings.admin_ids:
        await app.bot.send_message(cid, text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


async def run_and_send(app: Application, n: int | None = None) -> None:
    async def progress(msg: str) -> None:
        await broadcast(app, msg)
    rep = await pipeline.run_daily(n, progress=progress)
    plan = ", ".join(KIND_BN.get(k, k) for k in rep.plan)
    summary = (f"📊 আজকের রিপোর্ট\nপরিকল্পনা: {plan}\nনতুন সুযোগ খুঁজে পাওয়া: {rep.discovered}\n"
               f"পৃষ্ঠা পড়া: {rep.read}\nনতুন ড্রাফট: {len(rep.post_ids)}")
    if rep.notes:
        summary += "\n\n" + "\n".join(f"ℹ️ {x}" for x in rep.notes[:8])
    if rep.skipped:
        summary += "\n\nবাদ পড়েছে:\n" + "\n".join(f"• {x}" for x in rep.skipped[:12])
    if rep.broken:
        summary += "\n\n⚠️ এই সোর্সগুলো বারবার খুলছে না, ঠিকানা বদলেছে কিনা দেখুন:\n" + "\n".join(f"• {b}" for b in rep.broken)
    await broadcast(app, summary)
    for pid in rep.post_ids:
        for cid in settings.admin_ids:
            await send_draft(app.bot, cid, pid)


# ---------------------------------------------------------------- commands
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP, parse_mode=ParseMode.HTML)


async def cmd_myid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(f"আপনার চ্যাট আইডি: {update.effective_user.id}")


@admin_only
async def cmd_today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    n = int(context.args[0]) if context.args and context.args[0].isdigit() else None
    await update.message.reply_text("⏳ শুরু করছি। কয়েক মিনিট লাগতে পারে…")
    await run_and_send(context.application, n)


@admin_only
async def cmd_queue(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    rows = db.posts_by_status("pending")
    if not rows:
        await update.message.reply_text("অপেক্ষমাণ কোনো ড্রাফট নেই।")
        return
    for r in rows[-10:]:
        await send_draft(context.bot, update.effective_chat.id, r["id"])


@admin_only
async def cmd_scheduled(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    rows = db.posts_by_status("scheduled", "published")[-15:]
    if not rows:
        await update.message.reply_text("এখনো কিছু শিডিউল বা পাবলিশ হয়নি।")
        return
    lines = [f"#{r['id']} • {r['status']} • {r['scheduled_for'] or ''}" for r in rows]
    await update.message.reply_text("\n".join(lines))


@admin_only
async def cmd_sources(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    lines = []
    for i, s in enumerate(load_sources(), 1):
        st = db.source_state(s.url)
        mark = "⚪" if not st else ("✅" if st["fail_count"] == 0 else "⚠️")
        lines.append(f"{i}. {mark} {s.name} ({s.country}) – P{s.priority}")
    await update.message.reply_text("\n".join(lines) + "\n\n⚪ এখনো পড়া হয়নি  ✅ ঠিক আছে  ⚠️ সমস্যা")


@admin_only
async def cmd_addsource(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args or not context.args[0].startswith("http"):
        await update.message.reply_text("ব্যবহার: /addsource https://official-site.org/scholarship নাম")
        return
    url, name = context.args[0], " ".join(context.args[1:]) or context.args[0]
    srcs = load_sources()
    if any(s.url == url for s in srcs):
        await update.message.reply_text("এই সোর্স আগেই আছে।")
        return
    srcs.append(Source(name=name, url=url, priority=3))
    save_sources(srcs)
    from . import trust
    trust.reload()
    await update.message.reply_text(f"✅ যোগ হয়েছে: {name}\nশুধু অফিসিয়াল সাইট যোগ করুন (সরকার, ফান্ডার, বিশ্ববিদ্যালয়)।")


@admin_only
async def cmd_removesource(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    srcs = load_sources()
    if not context.args or not context.args[0].isdigit() or not 1 <= int(context.args[0]) <= len(srcs):
        await update.message.reply_text("ব্যবহার: /removesource নম্বর  (নম্বর /sources থেকে)")
        return
    gone = srcs.pop(int(context.args[0]) - 1)
    save_sources(srcs)
    await update.message.reply_text(f"🗑 বাদ দেওয়া হয়েছে: {gone.name}")


@admin_only
async def cmd_setcount(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args or not context.args[0].isdigit() or not 1 <= int(context.args[0]) <= 15:
        await update.message.reply_text("ব্যবহার: /setcount 6   (১ থেকে ১৫)")
        return
    db.kv_set("posts_per_day", context.args[0])
    settings.posts_per_day = int(context.args[0])
    await update.message.reply_text(f"✅ প্রতিদিন {context.args[0]}টি পোস্ট।")


@admin_only
async def cmd_settime(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        h, m = map(int, context.args[0].split(":"))
        assert 0 <= h < 24 and 0 <= m < 60
    except Exception:  # noqa: BLE001
        await update.message.reply_text("ব্যবহার: /settime 08:00  (ঢাকা সময়, ২৪ ঘণ্টা)")
        return
    import os
    if os.getenv("GITHUB_ACTIONS") == "true":
        await update.message.reply_text("GitHub মোডে সময় বদলাতে .github/workflows/daily.yml ফাইলে cron লাইনটি বদলান "
                                        "(ঢাকা সময় থেকে ৬ ঘণ্টা বাদ দিয়ে UTC লিখুন)।")
        return
    db.kv_set("daily_time", f"{h:02d}:{m:02d}")
    schedule_daily(context.application, f"{h:02d}:{m:02d}")
    await update.message.reply_text(f"✅ প্রতিদিন {h:02d}:{m:02d}-এ নতুন পোস্ট বানাব।")


@admin_only
async def cmd_post(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    kind = (context.args[0].lower() if context.args else "")
    if kind not in ("guide", "myth", "poll", "quiz", "roundup"):
        await update.message.reply_text("ব্যবহার: /post guide | myth | poll | quiz | roundup\n(চাইলে টপিকও দিন: /post guide SOP লেখার নিয়ম)")
        return
    await update.message.reply_text("⏳ বানাচ্ছি…")
    if kind == "roundup":
        from datetime import datetime
        pid = await pipeline.make_roundup_post(datetime.now(settings.timezone).date())
        if not pid:
            await update.message.reply_text("রাউন্ডআপের জন্য সামনের ৩০ দিনে অন্তত ৩টি যাচাই করা ডেডলাইন লাগবে।")
            return
    else:
        topic = " ".join(context.args[1:]) or None
        pid = await pipeline.make_evergreen_post(kind, topic=topic)
    await send_draft(context.bot, update.effective_chat.id, pid)


@admin_only
async def cmd_pilot(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/pilot – feature the next pilot;  /pilot slug – a specific one (slug from the profile link)."""
    await update.message.reply_text("⏳ ওয়েবসাইট থেকে পাইলটের তথ্য নিয়ে পোস্ট বানাচ্ছি…")
    pid = await pipeline.make_pilot_post(context.args[0] if context.args else None)
    await send_draft(context.bot, update.effective_chat.id, pid)


@admin_only
async def cmd_digest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from . import digest
    await update.message.reply_text("⏳ আগের আপডেটের পর পাওয়া সব সুযোগ সাজাচ্ছি…")
    pid, note = await digest.make_digest_post()
    await update.message.reply_text(note)
    if pid:
        await send_draft(context.bot, update.effective_chat.id, pid)


@admin_only
async def cmd_story(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text.partition(" ")[2].strip()
    if len(text) < 80:
        await update.message.reply_text("ব্যবহার: /story তারপর গল্পটা (নাম, প্রোগ্রাম, কী করেছেন)।\n"
                                        "শুধু সত্যি গল্প দিন, এবং যার গল্প তার অনুমতি নিয়ে।")
        return
    await update.message.reply_text("⏳ গল্পটা সাজাচ্ছি…")
    pid = await pipeline.make_evergreen_post("story", story_text=text)
    await send_draft(context.bot, update.effective_chat.id, pid)


@admin_only
async def cmd_discover(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from datetime import datetime
    from . import discovery
    await update.message.reply_text("🔎 খুঁজছি… (কয়েক মিনিট লাগতে পারে)")
    rep = await discovery.run_discovery(datetime.now(settings.timezone).date())
    msg = (f"✅ নতুন যোগ হয়েছে: {rep.new_items}\nওয়েব সার্চ: {rep.from_search} • ক্যাটালগ: {rep.from_catalogues} • "
           f"জব বোর্ড/লিস্ট: {rep.from_listings}")
    if rep.notes:
        msg += "\n\n" + "\n".join(f"ℹ️ {x}" for x in rep.notes)
    await update.message.reply_text(msg)


@admin_only
async def cmd_backlog(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    c = db.backlog_counts()
    def g(k): return c.get(k, 0)
    await update.message.reply_text(
        "📚 পড়ার তালিকা\n"
        f"🎓 স্কলারশিপ/প্রোগ্রাম – অপেক্ষায়: {g('scholarship:new')}, পোস্ট হয়েছে: {g('scholarship:done')}, বাদ: {g('scholarship:rejected')}\n"
        f"🔬 PhD/রিসার্চ – অপেক্ষায়: {g('phd:new')}, পোস্ট হয়েছে: {g('phd:done')}, বাদ: {g('phd:rejected')}\n"
        f"শেষ খোঁজ: {db.kv_get('last_discovery', '—')}")


@admin_only
async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    fb = "সংযুক্ত ✅" if settings.facebook_enabled else "সংযুক্ত নয় (ম্যানুয়াল পোস্ট)"
    slots = ", ".join(settings.fb_slots) if settings.fb_slots else "অনুমোদনের সাথে সাথে"
    await update.message.reply_text(
        f"⏰ প্রতিদিন: {db.kv_get('daily_time', settings.daily_time)} (ঢাকা)\n"
        f"🧮 পোস্ট/দিন: {settings.posts_per_day} ({settings.daily_mix})\n📘 ফেসবুক: {fb}\n🕒 পোস্টিং স্লট: {slots}\n"
        f"🌐 ওয়েব সার্চ: {'চালু' if settings.can_web_search else 'বন্ধ (শুধু Claude-এ)'} • ✔️ ফ্যাক্ট-চেক: {'চালু' if settings.verify_posts else 'বন্ধ'}\n"
        f"🤖 AI: {settings.ai_provider} ({' / '.join(settings.models())})\n📚 সোর্স: {len(load_sources())}টি\n"
        f"⏳ অপেক্ষমাণ ড্রাফট: {len(db.posts_by_status('pending'))}")


# ---------------------------------------------------------------- buttons & edits
@admin_only
async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    try:
        await q.answer()
    except Exception:  # noqa: BLE001  (in GitHub mode the tap may be old)
        pass
    action, pid_s = q.data.split(":")
    try:
        await q.edit_message_reply_markup(None)
    except Exception:  # noqa: BLE001
        pass
    await do_action(context, q.message, action, int(pid_s))


@admin_only
async def on_action_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    m = ACTION_RX.match(update.message.text or "")
    if m:
        await do_action(context, update.message, m.group(1), int(m.group(2)))


async def do_action(context: ContextTypes.DEFAULT_TYPE, msg, action: str, pid: int) -> None:
    """Approve / skip / redo / edit a draft. `msg` is the message to reply to."""
    row = db.get_post(pid)
    if not row or row["status"] != "pending":
        log.info("action %s on post %s ignored: status %s", action, pid, row["status"] if row else "missing")
        await msg.reply_text(f"ড্রাফট #{pid} আর অপেক্ষমাণ নেই।")
        return
    log.info("action %s on post %s", action, pid)

    if action == "no":
        db.update_post(pid, status="skipped")
        await msg.reply_text(f"❌ ড্রাফট #{pid} বাদ দেওয়া হলো।")

    elif action in ("cap", "des"):
        await msg.reply_text("⏳ নতুন ভার্সন বানাচ্ছি…")
        try:
            new_id = await pipeline.redo_post(pid, new_caption=action == "cap", new_design=action == "des")
        except Exception as e:  # noqa: BLE001
            db.update_post(pid, status="pending")
            await msg.reply_text(f"⚠️ নতুন ভার্সন বানানো গেল না: {e}\n{commands_text(pid)}")
            return
        await send_draft(context.bot, msg.chat_id, new_id)

    elif action == "ed":
        db.kv_set(f"edit_post_{msg.chat_id}", str(pid))  # survives until the next run on GitHub
        await msg.reply_text(f"✏️ ড্রাফট #{pid}-এর পুরো নতুন ক্যাপশন লিখে পাঠান (উপরের লেখা কপি করে বদলাতে পারেন)।")

    elif action == "ok":
        png = await ensure_poster(context.bot, row)
        sch = db.get_scholarship(row["scholarship_id"]) if row["scholarship_id"] else None
        if settings.facebook_enabled:
            when = facebook.digest_slot() if row["kind"] == "digest" else facebook.next_free_slot()
            try:
                fb_id = await facebook.publish_photo(png, row["caption"], when)
                log.info("post %s sent to Facebook (%s), scheduled for %s", pid, fb_id, when)
            except Exception as e:  # noqa: BLE001
                log.warning("post %s: Facebook refused: %s", pid, e)
                db.update_post(pid, status="pending")
                await msg.reply_text(f"⚠️ ফেসবুকে পাঠানো যায়নি: {e}\nঠিক করে আবার চেষ্টা করুন: /ok_{pid}")
                return
            db.update_post(pid, status="scheduled" if when else "published", fb_post_id=fb_id,
                           scheduled_for=when.isoformat() if when else db.now())
            if row["scholarship_id"]:
                db.mark_posted(row["scholarship_id"])
            await msg.reply_text(f"✅ #{pid} শিডিউল হয়েছে: {when.strftime('%d %b, %H:%M')} (ঢাকা)" if when
                                 else f"✅ #{pid} ফেসবুকে পাবলিশ হয়েছে।")
        else:
            db.update_post(pid, status="approved")
            if row["scholarship_id"]:
                db.mark_posted(row["scholarship_id"])
            with png.open("rb") as fh:
                await msg.reply_document(fh, filename=f"unipilot_{pid}.png",
                                         caption=f"✅ #{pid} অনুমোদিত • {sch.get('name', '') if sch else KIND_BN.get(row['kind'] or '', '')}\n"
                                                 "পোস্টারটি ডাউনলোড করে উপরের ক্যাপশনসহ পেজে পোস্ট করুন।")


@admin_only
async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text or ""
    key = f"edit_post_{update.effective_chat.id}"
    pid = int(db.kv_get(key) or 0)
    if pid:
        db.kv_set(key, "")
        pipeline.set_caption(pid, text)
        await update.message.reply_text(f"✅ ড্রাফট #{pid}-এর ক্যাপশন আপডেট হয়েছে।")
        await send_draft(context.bot, update.effective_chat.id, pid)
        return
    if "http" in text or len(text) >= 120:
        await update.message.reply_text("⏳ পড়ছি ও যাচাই করছি…")
        new_id, msg = await pipeline.from_admin(text)
        await update.message.reply_text(msg)
        if new_id:
            await send_draft(context.bot, update.effective_chat.id, new_id)
        return
    await update.message.reply_text("কমান্ড দেখতে /start লিখুন। যেকোনো স্কলারশিপ/PhD লিংক বা পোস্টের লেখা পাঠালে আমি পোস্ট বানাব।")


# ---------------------------------------------------------------- scheduling
async def daily_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        await run_and_send(context.application)
    except Exception as e:  # noqa: BLE001
        log.exception("daily run failed")
        await broadcast(context.application, f"⚠️ আজকের রান ব্যর্থ হয়েছে: {e}")


def schedule_daily(app: Application, hhmm: str) -> None:
    for job in app.job_queue.get_jobs_by_name("daily"):
        job.schedule_removal()
    h, m = map(int, hhmm.split(":"))
    app.job_queue.run_daily(daily_job, time=dtime(h, m, tzinfo=settings.timezone), name="daily")


async def on_startup(app: Application) -> None:
    saved = db.kv_get("posts_per_day")
    if saved:
        settings.posts_per_day = int(saved)
    schedule_daily(app, db.kv_get("daily_time", settings.daily_time))
    if settings.admin_ids:
        await broadcast(app, "🤖 UniPilot Scholarship Bot চালু হয়েছে। /start লিখে কমান্ড দেখুন।")


def build_app() -> Application:
    app = (Application.builder().token(settings.telegram_token).concurrent_updates(True)
           .post_init(on_startup).build())
    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("myid", cmd_myid))
    app.add_handler(CommandHandler("today", cmd_today))
    app.add_handler(CommandHandler("queue", cmd_queue))
    app.add_handler(CommandHandler("scheduled", cmd_scheduled))
    app.add_handler(CommandHandler("sources", cmd_sources))
    app.add_handler(CommandHandler("addsource", cmd_addsource))
    app.add_handler(CommandHandler("removesource", cmd_removesource))
    app.add_handler(CommandHandler("setcount", cmd_setcount))
    app.add_handler(CommandHandler("settime", cmd_settime))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("post", cmd_post))
    app.add_handler(CommandHandler("story", cmd_story))
    app.add_handler(CommandHandler("discover", cmd_discover))
    app.add_handler(CommandHandler("backlog", cmd_backlog))
    app.add_handler(CommandHandler("digest", cmd_digest))
    app.add_handler(CommandHandler("pilot", cmd_pilot))
    app.add_handler(MessageHandler(filters.Regex(ACTION_RX), on_action_cmd))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    return app
