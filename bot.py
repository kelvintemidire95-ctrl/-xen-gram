"""
XEN GRAM — bot.py
Single startup entrypoint. Runs:
  1. Flask web server (Mini App + API)
  2. Telegram bot
  3. Background jobs

Start with: python bot.py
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

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

log = logging.getLogger("xengram.bot")

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
BOT_USERNAME = os.environ.get("BOT_USERNAME", "")
WEBAPP_URL = os.environ.get("WEBAPP_URL", "").strip()

ADMIN_IDS = {
    int(x)
    for x in re.split(
        r"[,\s]+",
        os.environ.get("ADMIN_IDS", "8243824380").strip()
    )
    if x
}

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "10188"))

START_IMAGE_PATH = os.environ.get(
    "START_IMAGE_PATH",
    "start.jpg"
)

if not BOT_TOKEN:
    raise SystemExit(
        "BOT_TOKEN is not configured. Set it in environment variables."
    )

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    WebAppInfo,
)

from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

from web import app as flask_app


# =========================================================
# FLASK SERVER
# =========================================================

def run_flask():
    log.info(
        "Starting XEN GRAM web server on %s:%s",
        HOST,
        PORT
    )

    flask_app.run(
        host=HOST,
        port=PORT,
        debug=False,
        use_reloader=False,
        threaded=True
    )


# =========================================================
# START COMMAND
# =========================================================

async def cmd_start(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    try:
        tg_user = update.effective_user

        if not tg_user or not update.message:
            return

        user, created = db.upsert_telegram_user({
            "id": tg_user.id,
            "username": tg_user.username,
            "first_name": tg_user.first_name,
            "last_name": tg_user.last_name,
        })

        # REFERRAL REGISTRATION
        payload = " ".join(context.args or [])

        match = re.fullmatch(
            r"ref_(\d{1,20})",
            payload or ""
        )

        if match:
            db.handle_referral(
                int(match.group(1)),
                tg_user.id,
                created
            )

        # BANNED USER CHECK
        if user.get("status") == "banned":
            await update.message.reply_text(
                "Your XEN GRAM account is banned."
            )
            return

        # START BUTTONS
        rows = []

        if WEBAPP_URL:

            rows.append([
                InlineKeyboardButton(
                    "💎 OPEN XEN GRAM",
                    web_app=WebAppInfo(url=WEBAPP_URL)
                )
            ])

            rows.append([
                InlineKeyboardButton(
                    "📢 Channel",
                    url=os.environ.get(
                        "FORCE_JOIN_URL",
                        "https://t.me/TGCRYPTOUPDATEZ"
                    )
                ),
                InlineKeyboardButton(
                    "🛟 Support",
                    url=os.environ.get(
                        "SUPPORT_URL",
                        "https://t.me/TGCRYPTOUPDATEZZ"
                    )
                )
            ])

        # SEND START IMAGE FIRST
        if os.path.isfile(START_IMAGE_PATH):

            try:
                with open(START_IMAGE_PATH, "rb") as photo:
                    await update.message.reply_photo(
                        photo=photo
                    )

            except Exception:
                log.exception(
                    "Could not send XEN GRAM start picture"
                )

        else:
            log.warning(
                "Start picture not found: %s",
                START_IMAGE_PATH
            )

        # START MESSAGE
        start_text = (
            f"💎 <b>XEN GRAM</b>\n"
            f"Complete tasks. Earn TON.\n\n"
            f"Hey {html.escape(tg_user.first_name or 'there')}! "
            f"Tap the button below to open the app — "
            f"complete tasks, invite friends and withdraw real TON."
        )

        await update.message.reply_text(
            start_text,
            parse_mode="HTML",
            reply_markup=(
                InlineKeyboardMarkup(rows)
                if rows else None
            )
        )

    except Exception:
        log.exception("start handler failed")


# =========================================================
# ADMIN COMMAND
# =========================================================

async def cmd_admin(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    tg_user = update.effective_user

    if not tg_user or not update.message:
        return

    # ADMIN ID CHECK
    if tg_user.id not in ADMIN_IDS:

        await update.message.reply_text(
            "⛔ You are not authorized to access the admin panel."
        )

        return

    # CHECK MINI APP URL
    if not WEBAPP_URL:

        await update.message.reply_text(
            "The XEN GRAM Mini App URL is not configured."
        )

        return

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "👑 OPEN XEN GRAM ADMIN PANEL",
                web_app=WebAppInfo(url=WEBAPP_URL)
            )
        ]
    ])

    await update.message.reply_text(
        "👑 Admin access granted.",
        reply_markup=keyboard
    )


# =========================================================
# TELEGRAM NOTIFICATIONS
# =========================================================

async def job_notifications(bot):

    rows = db.unsent_telegram_notifications(15)

    sent = []

    for notification in rows:

        try:

            text = (
                f"<b>{html.escape(notification['title'])}</b>\n"
                f"{html.escape(notification['message'])}"
            )

            await bot.send_message(
                chat_id=notification["user_id"],
                text=text,
                parse_mode="HTML"
            )

            sent.append(notification["id"])

        except Exception as exc:

            log.info(
                "notification %s undeliverable: %s",
                notification["id"],
                exc
            )

            sent.append(notification["id"])

        await asyncio.sleep(0.05)

    db.mark_telegram_sent(sent)


# =========================================================
# MEMBERSHIP MONITORING
# =========================================================

async def job_membership(bot):

    for monitor in db.due_monitors(50):

        try:

            chat_member = await bot.get_chat_member(
                chat_id=monitor["chat_ref"],
                user_id=monitor["user_id"]
            )

            still_joined = getattr(
                chat_member,
                "status",
                ""
            ) in (
                "member",
                "administrator",
                "creator"
            )

        except Exception as exc:

            log.info(
                "membership check failed for %s: %s",
                monitor["id"],
                exc
            )

            continue

        if still_joined:

            db.mark_monitor_passed(
                monitor["id"]
            )

        else:

            result = db.mark_monitor_left(
                monitor["id"]
            )

            if result:

                log.info(
                    "membership violation: user=%s reversed=%s outstanding=%s",
                    result["user_id"],
                    result["reversed_nano"],
                    result["outstanding_nano"]
                )


# =========================================================
# TASK AND BONUS EXPIRY
# =========================================================

async def job_expiry(bot):

    expired_tasks = db.expire_tasks()

    expired_bonuses = db.expire_bonus_codes()

    if expired_tasks or expired_bonuses:

        log.info(
            "expiry sweep: %s tasks, %s bonus codes deactivated",
            expired_tasks,
            expired_bonuses
        )


# =========================================================
# WITHDRAWAL HOUSEKEEPING
# =========================================================

async def job_housekeeping(bot):

    pending = db.q(
        "SELECT COUNT(*) c FROM withdrawals WHERE status='pending'",
        one=True
    )

    processing = db.q(
        "SELECT COUNT(*) c FROM withdrawals WHERE status='processing'",
        one=True
    )

    log.info(
        "withdrawal housekeeping: %s pending, %s processing",
        pending["c"],
        processing["c"]
    )


# =========================================================
# BACKGROUND JOB SETTINGS
# =========================================================

JOBS = (

    ("notifications", job_notifications, 15, 10),

    ("membership", job_membership, 300, 45),

    ("expiry", job_expiry, 600, 120),

    ("housekeeping", job_housekeeping, 900, 300),

)


# =========================================================
# BACKGROUND JOB LOOP
# =========================================================

async def _job_loop(
    name,
    function,
    interval,
    first,
    bot
):

    await asyncio.sleep(first)

    while True:

        try:

            await function(bot)

        except asyncio.CancelledError:

            raise

        except Exception:

            log.exception(
                "background job '%s' failed (will retry next cycle)",
                name
            )

        await asyncio.sleep(interval)


# =========================================================
# START BACKGROUND JOBS
# =========================================================

async def post_init(application):

    for name, function, interval, first in JOBS:

        application.create_task(
            _job_loop(
                name,
                function,
                interval,
                first,
                application.bot
            ),
            name=f"xengram-job-{name}"
        )

    log.info(
        "background jobs scheduled: %s",
        ", ".join(job[0] for job in JOBS)
    )


# =========================================================
# MAIN STARTUP
# =========================================================

def main():

    # INITIALIZE DATABASE
    db.init_db()

    log.info(
        "XEN GRAM database ready (%s)",
        db.DB_PATH
    )

    # START FLASK IN BACKGROUND
    flask_thread = threading.Thread(
        target=run_flask,
        name="flask",
        daemon=True
    )

    flask_thread.start()

    # BUILD TELEGRAM BOT
    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    # COMMAND HANDLERS
    application.add_handler(
        CommandHandler("start", cmd_start)
    )

    application.add_handler(
        CommandHandler("admin", cmd_admin)
    )

    log.info(
        "XEN GRAM bot starting (webapp=%s)",
        WEBAPP_URL or "NOT SET — Mini App button hidden"
    )

    # RUN BOT
    application.run_polling(
        drop_pending_updates=True,
        allowed_updates=Update.ALL_TYPES
    )


# =========================================================
# RUN
# =========================================================

if __name__ == "__main__":
    main()