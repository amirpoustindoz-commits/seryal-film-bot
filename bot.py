
import os
import sqlite3
import threading
import asyncio
from flask import Flask
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ContextTypes, filters
)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = [
    int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()
]
CHANNELS = [
    x.strip() for x in os.getenv("CHANNEL_IDS", "").split(",") if x.strip()
]
CHANNEL_LINKS = [
    x.strip() for x in os.getenv("CHANNEL_LINKS", "").split(",") if x.strip()
]

BOT_USERNAME = "seryal_film_ir_bot"
DB = "movies.db"


def init_db():
    with sqlite3.connect(DB) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS movies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                file_id TEXT NOT NULL,
                description TEXT DEFAULT ''
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


def is_admin(user_id):
    return user_id in ADMIN_IDS


async def subscribed(user_id, context):
    for channel in CHANNELS:
        try:
            member = await context.bot.get_chat_member(
                chat_id=channel, user_id=user_id
            )
            if member.status in ("left", "kicked"):
                return False
        except Exception:
            return False
    return True


def join_keyboard():
    buttons = []
    for i, link in enumerate(CHANNEL_LINKS):
        buttons.append([
            InlineKeyboardButton(f"عضویت در کانال {i+1}", url=link)
        ])
    buttons.append([
        InlineKeyboardButton("✅ عضو شدم", callback_data="check")
    ])
    return InlineKeyboardMarkup(buttons)


def main_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎬 فیلم‌ها", callback_data="films"),
            InlineKeyboardButton("📺 سریال‌ها", callback_data="series")
        ],
        [InlineKeyboardButton("🔎 جست‌وجو", callback_data="search")],
        [InlineKeyboardButton("👤 حساب کاربری", callback_data="account")]
    ])


async def send_content(chat_id, movie_id, context, expected_category=None):
    with sqlite3.connect(DB) as con:
        item = con.execute(
            "SELECT title, file_id, description, category "
            "FROM movies WHERE id=?",
            (movie_id,)
        ).fetchone()

    if not item:
        await context.bot.send_message(
            chat_id=chat_id,
            text="❌ این محتوا پیدا نشد یا حذف شده است."
        )
        return

    title, file_id, description, category = item

    if expected_category and category != expected_category:
        await context.bot.send_message(
            chat_id=chat_id,
            text="❌ لینک محتوا معتبر نیست."
        )
        return

    await context.bot.send_video(
        chat_id=chat_id,
        video=file_id,
        caption=f"🎬 {title}\n\n{description or ''}"
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    with sqlite3.connect(DB) as con:
        con.execute(
            "INSERT OR IGNORE INTO users "
            "(user_id, username, first_name) VALUES (?, ?, ?)",
            (user.id, user.username, user.first_name)
        )

    if context.args:
        payload = context.args[0]

        if payload.startswith("film_"):
            category = "film"
            content_id = payload.replace("film_", "", 1)
        elif payload.startswith("series_"):
            category = "series"
            content_id = payload.replace("series_", "", 1)
        else:
            category = None
            content_id = None

        if category and content_id and content_id.isdigit():
            movie_id = int(content_id)

            if not is_admin(user.id) and not await subscribed(user.id, context):
                context.user_data["pending_content_id"] = movie_id
                context.user_data["pending_category"] = category
                await update.message.reply_text(
                    "🎬 برای دریافت این محتوا، ابتدا عضو هر سه کانال شو:",
                    reply_markup=join_keyboard()
                )
                return

            await send_content(user.id, movie_id, context, category)
            return

    if not is_admin(user.id) and not await subscribed(user.id, context):
        await update.message.reply_text(
            "🎬 برای استفاده از ربات، ابتدا عضو هر سه کانال شو:",
            reply_markup=join_keyboard()
        )
        return

    await update.message.reply_text(
        "🎬 به آرشیو فیلم و سریال خوش آمدی!",
        reply_markup=main_keyboard()
    )


async def check_access(query, context):
    user_id = query.from_user.id

    if is_admin(user_id):
        return True

    if not await subscribed(user_id, context):
        await query.message.reply_text(
            "ابتدا عضو هر سه کانال شو:",
            reply_markup=join_keyboard()
        )
        return False

    return True


async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "check":
        user_id = query.from_user.id

        if is_admin(user_id) or await subscribed(user_id, context):
            pending_id = context.user_data.pop("pending_content_id", None)
            pending_category = context.user_data.pop("pending_category", None)

            if pending_id is not None:
                await query.message.reply_text("✅ عضویت تأیید شد! محتوای درخواستی:")
                await send_content(
                    user_id, pending_id, context, pending_category
                )
            else:
                await query.message.reply_text(
                    "✅ عضویت تأیید شد! خوش آمدی.",
                    reply_markup=main_keyboard()
                )
        else:
            await query.message.reply_text(
                "❌ هنوز در همه کانال‌ها عضو نشده‌ای.",
                reply_markup=join_keyboard()
            )
        return

    if not await check_access(query, context):
        return

    if query.data in ("films", "series"):
        category = "film" if query.data == "films" else "series"

        with sqlite3.connect(DB) as con:
            items = con.execute(
                "SELECT id, title FROM movies "
                "WHERE category=? ORDER BY id DESC",
                (category,)
            ).fetchall()

        if not items:
            await query.message.reply_text("هنوز محتوایی اضافه نشده است.")
            return

        keyboard = [
            [InlineKeyboardButton(title, callback_data=f"movie_{item_id}")]
            for item_id, title in items
        ]

        await query.message.reply_text(
            "یکی را انتخاب کن:",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

    elif query.data == "search":
        context.user_data["searching"] = True
        await query.message.reply_text("🔎 اسم فیلم یا سریال را بفرست.")

    elif query.data == "account":
        await query.message.reply_text(
            f"شناسه کاربری شما: {query.from_user.id}"
        )

    elif query.data.startswith("movie_"):
        movie_id = query.data.split("_", 1)[1]
        if movie_id.isdigit():
            await send_content(query.from_user.id, int(movie_id), context)


async def search_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_user is None:
        return
    user_id = update.effective_user.id
    term = update.message.text.strip()

    if context.user_data.get("awaiting_broadcast") and is_admin(user_id):
        context.user_data["awaiting_broadcast"] = False
        context.user_data["broadcast_message"] = term

        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ تأیید و ارسال", callback_data="broadcast_confirm")],
            [InlineKeyboardButton("❌ لغو", callback_data="broadcast_cancel")]
        ])

        await update.message.reply_text(
            "📢 پیش‌نمایش پیام همگانی:\n\n"
            f"{term}\n\nآیا برای همه کاربران ارسال شود؟",
            reply_markup=keyboard
        )
        return

    if not context.user_data.get("searching"):
        return

    if not is_admin(user_id) and not await subscribed(user_id, context):
        await update.message.reply_text(
            "ابتدا عضو کانال‌ها شو:",
            reply_markup=join_keyboard()
        )
        return

    context.user_data["searching"] = False

    with sqlite3.connect(DB) as con:
        items = con.execute(
            "SELECT id, title FROM movies WHERE title LIKE ?",
            (f"%{term}%",)
        ).fetchall()

    if not items:
        await update.message.reply_text("موردی پیدا نشد.")
        return

    keyboard = [
        [InlineKeyboardButton(title, callback_data=f"movie_{item_id}")]
        for item_id, title in items
    ]

    await update.message.reply_text(
        "نتایج جست‌وجو:",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ دسترسی ندارید.")
        return

    keyboard = [
        [InlineKeyboardButton("➕ افزودن فیلم", callback_data="help_film")],
        [InlineKeyboardButton("➕ افزودن سریال", callback_data="help_series")],
        [InlineKeyboardButton("🗑 حذف فیلم", callback_data="delete_film")],
        [InlineKeyboardButton("🗑 حذف سریال", callback_data="delete_series")],
        [InlineKeyboardButton("📊 آمار محتوا", callback_data="stats")],
        [InlineKeyboardButton("👥 کاربران ربات", callback_data="users")],
        [InlineKeyboardButton("📢 پیام همگانی", callback_data="broadcast")]
    ]

    await update.message.reply_text(
        "👑 پنل مدیریت",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def admin_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query

    if not is_admin(query.from_user.id):
        await query.answer("دسترسی ندارید!", show_alert=True)
        return

    await query.answer()
    data = query.data

    if data == "help_film":
        context.user_data["adding"] = "film"
        await query.message.reply_text(
            "حالا ویدیوی فیلم را بفرست و عنوان را در کپشن بنویس."
        )

    elif data == "help_series":
        context.user_data["adding"] = "series"
        await query.message.reply_text(
            "حالا ویدیوی قسمت سریال را بفرست و نام سریال، فصل و قسمت را در کپشن بنویس."
        )

    elif data in ("delete_film", "delete_series"):
        category = "film" if data == "delete_film" else "series"

        with sqlite3.connect(DB) as con:
            items = con.execute(
                "SELECT id, title FROM movies "
                "WHERE category=? ORDER BY id DESC",
                (category,)
            ).fetchall()

        if not items:
            await query.message.reply_text("محتوایی برای حذف وجود ندارد.")
            return

        keyboard = [
            [
                InlineKeyboardButton(
                    f"🗑 {title} (شناسه {item_id})",
                    callback_data=f"delitem_{item_id}"
                )
            ]
            for item_id, title in items
        ]

        await query.message.reply_text(
            "محتوایی را که می‌خواهی حذف کنی انتخاب کن:",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

    elif data.startswith("delitem_"):
        item_id = data.replace("delitem_", "", 1)

        if not item_id.isdigit():
            return

        with sqlite3.connect(DB) as con:
            item = con.execute(
                "SELECT title, category FROM movies WHERE id=?",
                (int(item_id),)
            ).fetchone()

        if not item:
            await query.message.reply_text("این محتوا پیدا نشد.")
            return

        title, category = item
        context.user_data["pending_delete_id"] = int(item_id)

        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ بله، حذف شود", callback_data="confirm_delete")],
            [InlineKeyboardButton("❌ انصراف", callback_data="cancel_delete")]
        ])

        await query.message.reply_text(
            f"⚠️ مطمئنی این محتوا حذف شود؟\n\n"
            f"عنوان: {title}\n"
            f"نوع: {'فیلم' if category == 'film' else 'سریال'}",
            reply_markup=keyboard
        )

    elif data == "confirm_delete":
        item_id = context.user_data.pop("pending_delete_id", None)

        if item_id is None:
            await query.message.reply_text("درخواستی برای حذف پیدا نشد.")
            return

        with sqlite3.connect(DB) as con:
            item = con.execute(
                "SELECT title FROM movies WHERE id=?",
                (item_id,)
            ).fetchone()

            if item:
                con.execute("DELETE FROM movies WHERE id=?", (item_id,))

        if item:
            await query.message.reply_text(f"✅ «{item[0]}» با موفقیت حذف شد.")
        else:
            await query.message.reply_text("این محتوا قبلاً حذف شده است.")

    elif data == "cancel_delete":
        context.user_data.pop("pending_delete_id", None)
        await query.message.reply_text("❌ حذف محتوا لغو شد.")

    elif data == "stats":
        with sqlite3.connect(DB) as con:
            count = con.execute("SELECT COUNT(*) FROM movies").fetchone()[0]
        await query.message.reply_text(f"📊 تعداد محتوا: {count}")

    elif data == "users":
        with sqlite3.connect(DB) as con:
            count = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        await query.message.reply_text(f"👥 تعداد کل کاربران ربات: {count}")

    elif data == "broadcast":
        context.user_data["awaiting_broadcast"] = True
        context.user_data.pop("broadcast_message", None)
        await query.message.reply_text(
            "📢 متن پیام همگانی را بفرست."
        )

    elif data == "broadcast_cancel":
        context.user_data.pop("broadcast_message", None)
        context.user_data.pop("awaiting_broadcast", None)
        await query.message.reply_text("❌ ارسال پیام همگانی لغو شد.")

    elif data == "broadcast_confirm":
        message = context.user_data.pop("broadcast_message", None)

        if not message:
            await query.message.reply_text("❌ پیامی برای ارسال پیدا نشد.")
            return

        await query.message.reply_text("⏳ ارسال پیام همگانی شروع شد...")

        with sqlite3.connect(DB) as con:
            user_ids = [
                row[0] for row in
                con.execute("SELECT user_id FROM users").fetchall()
            ]

        success = 0
        failed = 0

        for uid in user_ids:
            try:
                await context.bot.send_message(chat_id=uid, text=message)
                success += 1
                await asyncio.sleep(0.05)
            except Exception:
                failed += 1

        await query.message.reply_text(
            "✅ ارسال پیام همگانی تمام شد.\n\n"
            f"👥 کل کاربران ثبت‌شده: {len(user_ids)}\n"
            f"✅ ارسال موفق: {success}\n"
            f"❌ ارسال ناموفق: {failed}"
        )


async def receive_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    category = context.user_data.get("adding")

    if not category or not is_admin(user_id):
        return

    video = update.message.video
    title = update.message.caption or "بدون عنوان"

    with sqlite3.connect(DB) as con:
        cursor = con.execute(
            "INSERT INTO movies (title, category, file_id) VALUES (?, ?, ?)",
            (title, category, video.file_id)
        )
        movie_id = cursor.lastrowid

    context.user_data.pop("adding", None)

    prefix = "film" if category == "film" else "series"
    link = f"https://t.me/{BOT_USERNAME}?start={prefix}_{movie_id}"

    await update.message.reply_text(
        "✅ محتوا با موفقیت اضافه شد!\n\n"
        "🔗 لینک اختصاصی دریافت:\n"
        f"{link}\n\n"
        "این لینک را برای کاربران ارسال کن."
    )


def main():
    init_db()

    if not TOKEN:
        raise RuntimeError("BOT_TOKEN is missing in environment variables")

    application = Application.builder().token(TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", admin))

    application.add_handler(
        CallbackQueryHandler(
            admin_buttons,
            pattern=r"^(help_film|help_series|delete_film|delete_series|delitem_\d+|confirm_delete|cancel_delete|stats|users|broadcast|broadcast_confirm|broadcast_cancel)$"
        )
    )

    application.add_handler(CallbackQueryHandler(buttons))
    application.add_handler(MessageHandler(filters.VIDEO, receive_video))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, search_text)
    )

    threading.Thread(target=run_web, daemon=True).start()
    application.run_polling()


app = Flask(__name__)


@app.route("/")
def home():
    return "Seryal Film Bot is running!"


def run_web():
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 10000))
    )


if __name__ == "__main__":
    main()
