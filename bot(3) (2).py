"""
XEN GRAM — bot.py
Single startup entrypoint. Runs:
  1. The Flask web server (Mini App + API)          [daemon thread]
  2. The Telegram bot (launcher + notifications)    [main loop]
  3. Background jobs (membership monitoring, notification delivery,
     task/bonus expiry, withdrawal housekeeping)    [PTB JobQueue]

ONE command starts everything:

    python bot.py
"""
import os
import re
import html
import asyncio
import logging
import threading

from dotenv import load_dotenv
load_dotenv()

import database as db

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("xengram.bot")

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
BOT_USERNAME = os.environ.get("BOT_USERNAME", "")
WEBAPP_URL = os.environ.get("WEBAPP_URL", "").strip()
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "10188"))

if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN is not configured. Set it in the environment or a .env file.")

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import Application, CommandHandler, ContextTypes

from web import app as flask_app  # noqa: E402  (initializes DB + settings cache)


# --------------------------------------------------------------------------- #
#  Flask in a daemon thread
# --------------------------------------------------------------------------- #

def run_flask():
    log.info("Starting XEN GRAM web server on %s:%s", HOST, PORT)
    flask_app.run(host=HOST, port=PORT, debug=False, use_reloader=False, threaded=True)


# --------------------------------------------------------------------------- #
#  /start — launcher + referral deep links
# --------------------------------------------------------------------------- #

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        tg_user = update.effective_user
        if not tg_user:
            return
        user, created = db.upsert_telegram_user({
            "id": tg_user.id,
            "username": tg_user.username,
            "first_name": tg_user.first_name,
            "last_name": tg_user.last_name,
        })
        payload = " ".join(context.args or [])
        m = re.fullmatch(r"ref_(\d{1,20})", payload or "")
        if m:
            db.handle_referral(int(m.group(1)), tg_user.id, created)

        if user.get("status") == "banned":
            await update.message.reply_text("Your XEN GRAM account is banned.")
            return

        rows = []
        if WEBAPP_URL:
            rows.append([InlineKeyboardButton("💎 OPEN XEN GRAM", web_app=WebAppInfo(url=WEBAPP_URL))])
            rows.append([InlineKeyboardButton("📢 Channel", url=os.environ.get("FORCE_JOIN_URL", "https://t.me/TGCRYPTOUPDATEZ")),
                         InlineKeyboardButton("🛟 Support", url=os.environ.get("SUPPORT_URL", "https://t.me/TGCRYPTOUPDATEZZ"))])
        text = (
            f"💎 <b>XEN GRAM</b>\n"
            f"Complete tasks. Earn TON.\n\n"
            f"Hey {html.escape(tg_user.first_name or 'there')}! Tap the button below to open the app — "
            f"complete tasks, invite friends and withdraw real TON."
        )
        await update.message.reply_text(
            text, parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows) if rows else None)
    except Exception:
        log.exception("start handler failed")


# --------------------------------------------------------------------------- #
#  Background jobs — isolated, one failure never kills the bot
# --------------------------------------------------------------------------- #

async def job_notifications(bot):
    """Deliver queued in-app notifications to Telegram as well."""
    rows = db.unsent_telegram_notifications(15)
    sent = []
    for n in rows:
        try:
            text = f"<b>{html.escape(n['title'])}</b>\n{html.escape(n['message'])}"
            await bot.send_message(chat_id=n["user_id"], text=text, parse_mode="HTML")
            sent.append(n["id"])
        except Exception as e:
            # user blocked the bot / chat unreachable -> stop retrying this one
            log.info("notification %s undeliverable: %s", n["id"], e)
            sent.append(n["id"])
        await asyncio.sleep(0.05)
    db.mark_telegram_sent(sent)


async def job_membership(bot):
    """Re-verify rewarded Telegram memberships after the configured delay."""
    for m in db.due_monitors(50):
        try:
            cm = await bot.get_chat_member(chat_id=m["chat_ref"], user_id=m["user_id"])
            still = getattr(cm, "status", "") in ("member", "administrator", "creator")
        except Exception as e:
            log.info("membership check failed for %s: %s", m["id"], e)
            continue  # retry next cycle; never guess
        if still:
            db.mark_monitor_passed(m["id"])
        else:
            res = db.mark_monitor_left(m["id"])
            if res:
                log.info("membership violation: user=%s reversed=%s outstanding=%s",
                         res["user_id"], res["reversed_nano"], res["outstanding_nano"])


async def job_expiry(bot):
    t = db.expire_tasks()
    b = db.expire_bonus_codes()
    if t or b:
        log.info("expiry sweep: %s tasks, %s bonus codes deactivated", t, b)


async def job_housekeeping(bot):
    """Lightweight withdrawal housekeeping + admin awareness (non-destructive)."""
    row = db.q("SELECT COUNT(*) c FROM withdrawals WHERE status='pending'", one=True)
    proc = db.q("SELECT COUNT(*) c FROM withdrawals WHERE status='processing'", one=True)
    log.info("withdrawal housekeeping: %s pending, %s processing", row["c"], proc["c"])


JOBS = (
    ("notifications", job_notifications, 15, 10),
    ("membership", job_membership, 300, 45),
    ("expiry", job_expiry, 600, 120),
    ("housekeeping", job_housekeeping, 900, 300),
)


async def _job_loop(name, fn, interval, first, bot):
    """One job == one isolated loop. A crash never touches the other jobs/bot."""
    await asyncio.sleep(first)
    while True:
        try:
            await fn(bot)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("background job '%s' failed (will retry next cycle)", name)
        await asyncio.sleep(interval)


async def post_init(application):
    for name, fn, interval, first in JOBS:
        application.create_task(_job_loop(name, fn, interval, first, application.bot),
                                name=f"xengram-job-{name}")
    log.info("background jobs scheduled: %s", ", ".join(j[0] for j in JOBS))


# --------------------------------------------------------------------------- #
#  Startup
# --------------------------------------------------------------------------- #

def main():
    db.init_db()
    log.info("XEN GRAM database ready (%s)", db.DB_PATH)

    flask_thread = threading.Thread(target=run_flask, name="flask", daemon=True)
    flask_thread.start()

    application = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    application.add_handler(CommandHandler("start", cmd_start))

    log.info("XEN GRAM bot starting (webapp=%s)", WEBAPP_URL or "NOT SET — Mini App button hidden")
    application.run_polling(drop_pending_updates=True, allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
