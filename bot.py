import os
import sqlite3
import logging
from datetime import datetime, timedelta, timezone
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, ContextTypes
)

TOKEN = os.getenv("BOT_TOKEN")
DB_PATH = os.getenv("DB_PATH", "chiko_clone.db")
WORK_COOLDOWN_MINUTES = 12
START_BALANCE = 0

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO
)
log = logging.getLogger("chiko-clone")

JOBS = {
    "barista": ("☕ کافه‌دار", 317_000),
    "courier": ("🛵 پیک", 250_000),
    "shop": ("🛍 فروشنده", 280_000),
    "designer": ("🎨 طراح", 390_000),
}

def connect():
    db = sqlite3.connect(DB_PATH, timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    return db

def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            cash INTEGER NOT NULL DEFAULT 0,
            bank INTEGER NOT NULL DEFAULT 0,
            mood INTEGER NOT NULL DEFAULT 70,
            job TEXT NOT NULL DEFAULT 'barista',
            last_work TEXT,
            last_sleep TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            amount INTEGER NOT NULL,
            note TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(user_id)
        );
        CREATE TABLE IF NOT EXISTS social (
            actor_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL,
            last_at TEXT NOT NULL,
            PRIMARY KEY(actor_id, target_id)
        );
        """)

def now():
    return datetime.now(timezone.utc)

def stamp(dt=None):
    return (dt or now()).isoformat()

def get_user(tg_user):
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE user_id=?", (tg_user.id,)).fetchone()
        if row is None:
            db.execute("""
                INSERT INTO users(user_id, username, first_name, cash, bank, mood, created_at)
                VALUES(?,?,?,?,?,?,?)
            """, (tg_user.id, tg_user.username or "", tg_user.first_name or "",
                  START_BALANCE, 0, 70, stamp()))
            row = db.execute("SELECT * FROM users WHERE user_id=?", (tg_user.id,)).fetchone()
        else:
            db.execute("UPDATE users SET username=?, first_name=? WHERE user_id=?",
                       (tg_user.username or "", tg_user.first_name or "", tg_user.id))
            row = db.execute("SELECT * FROM users WHERE user_id=?", (tg_user.id,)).fetchone()
        return dict(row)

def money(n):
    return f"{n:,}"

def menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("👤 پروفایل من", callback_data="profile"),
         InlineKeyboardButton("💼 کار و پول", callback_data="workmenu")],
        [InlineKeyboardButton("🏦 بانک", callback_data="bankmenu"),
         InlineKeyboardButton("🌈 حال خوب", callback_data="mood")],
        [InlineKeyboardButton("🏆 برترین‌ها", callback_data="top"),
         InlineKeyboardButton("ℹ️ راهنما", callback_data="help")]
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    get_user(update.effective_user)
    await update.message.reply_text(
        "سلام! به بازی اقتصادی کوچک خوش اومدی 🌱\n"
        "از دکمه‌های زیر استفاده کن. این یک ربات مستقل و آزمایشی است.",
        reply_markup=menu()
    )

async def profile_message(chat, user):
    total = user["cash"] + user["bank"]
    job_name = JOBS.get(user["job"], JOBS["barista"])[0]
    await chat.reply_text(
        f"👤 {user['first_name'] or 'بازیکن'}\n"
        f"💵 پول نقد: {money(user['cash'])}\n"
        f"🏦 بانک: {money(user['bank'])}\n"
        f"💰 دارایی کل: {money(total)}\n"
        f"🙂 حال‌وهوا: {user['mood']}/100\n"
        f"💼 شغل: {job_name}"
    )

async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await profile_message(update.effective_message, get_user(update.effective_user))

async def work(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = get_user(update.effective_user)
    last = datetime.fromisoformat(u["last_work"]) if u["last_work"] else None
    if last:
        remaining = timedelta(minutes=WORK_COOLDOWN_MINUTES) - (now() - last)
        if remaining.total_seconds() > 0:
            mins = int(remaining.total_seconds() // 60)
            secs = int(remaining.total_seconds() % 60)
            await update.effective_message.reply_text(
                f"⏳ هنوز وقت شیفت بعدی نرسیده؛ {mins} دقیقه و {secs} ثانیه دیگه امتحان کن."
            )
            return
    job_name, base_pay = JOBS.get(u["job"], JOBS["barista"])
    multiplier = 0.5 + (u["mood"] / 100)
    earned = int(base_pay * multiplier)
    with connect() as db:
        db.execute("UPDATE users SET cash=cash+?, mood=MAX(0,mood-5), last_work=? WHERE user_id=?",
                   (earned, stamp(), u["user_id"]))
        db.execute("INSERT INTO ledger(user_id,kind,amount,note,created_at) VALUES(?,?,?,?,?)",
                   (u["user_id"], "work", earned, job_name, stamp()))
    await update.effective_message.reply_text(
        f"✅ شیفتت تموم شد!\n{job_name}\n💵 درآمد: {money(earned)} تومان\n"
        f"🙂 حال‌وهوا: {max(0,u['mood']-5)}/100"
    )

async def jobs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lines = ["💼 شغل‌های قابل انتخاب:"]
    keyboard = []
    for key, (name, pay) in JOBS.items():
        lines.append(f"{name} — پایه هر شیفت: {money(pay)} تومان")
        keyboard.append([InlineKeyboardButton(name, callback_data=f"job:{key}")])
    await update.effective_message.reply_text(
        "\n".join(lines), reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def deposit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await transfer(update, "deposit")

async def withdraw(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await transfer(update, "withdraw")

async def transfer(update, kind):
    args = context_args = update.effective_message.text.split()
    if len(args) != 2 or not args[1].isdigit() or int(args[1]) <= 0:
        await update.effective_message.reply_text(
            "مقدار را به شکل عدد مثبت وارد کن:\n"
            f"/{kind} 50000"
        )
        return
    amount = int(args[1])
    uid = update.effective_user.id
    with connect() as db:
        row = db.execute("SELECT cash,bank FROM users WHERE user_id=?", (uid,)).fetchone()
        source = row["cash"] if kind == "deposit" else row["bank"]
        if amount > source:
            await update.effective_message.reply_text("❌ موجودی کافی نیست.")
            return
        if kind == "deposit":
            db.execute("UPDATE users SET cash=cash-?, bank=bank+? WHERE user_id=?",
                       (amount, amount, uid))
        else:
            db.execute("UPDATE users SET bank=bank-?, cash=cash+? WHERE user_id=?",
                       (amount, amount, uid))
        db.execute("INSERT INTO ledger(user_id,kind,amount,note,created_at) VALUES(?,?,?,?,?)",
                   (uid, kind, amount, "انتقال بین کیف پول و بانک", stamp()))
    label = "به بانک واریز شد" if kind == "deposit" else "از بانک برداشت شد"
    await update.effective_message.reply_text(f"✅ {money(amount)} تومان {label}.")

async def sleep(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    u = get_user(update.effective_user)
    last = datetime.fromisoformat(u["last_sleep"]) if u["last_sleep"] else None
    if last and now() - last < timedelta(hours=20):
        await update.effective_message.reply_text("😴 پاداش استراحت روزانه‌ات را قبلاً گرفتی.")
        return
    with connect() as db:
        db.execute("UPDATE users SET mood=100,last_sleep=? WHERE user_id=?", (stamp(), uid))
    await update.effective_message.reply_text("🌙 استراحت کردی و حال‌وهوا به ۱۰۰ رسید!")

async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    u = get_user(q.from_user)
    data = q.data
    if data == "profile":
        await q.message.reply_text(
            f"👤 {u['first_name'] or 'بازیکن'}\n"
            f"💵 نقد: {money(u['cash'])}\n🏦 بانک: {money(u['bank'])}\n"
            f"💰 کل: {money(u['cash']+u['bank'])}\n🙂 حال‌وهوا: {u['mood']}/100"
        )
    elif data == "workmenu":
        await q.message.reply_text("برای کار کردن /work و برای دیدن شغل‌ها /jobs را بزن.")
    elif data == "bankmenu":
        await q.message.reply_text("واریز: /deposit 50000\nبرداشت: /withdraw 20000")
    elif data == "mood":
        await q.message.reply_text("برای بازیابی حال‌وهوا و دریافت پاداش روزانه /sleep را بزن.")
    elif data == "help":
        await q.message.reply_text(
            "راهنما:\n/work کار (هر ۱۲ دقیقه)\n/jobs انتخاب شغل\n"
            "/deposit مبلغ واریز به بانک\n/withdraw مبلغ برداشت\n"
            "/sleep استراحت روزانه\n/me پروفایل\n/top جدول امتیاز"
        )
    elif data == "top":
        await show_top(q.message)
    elif data.startswith("job:"):
        key = data.split(":", 1)[1]
        if key not in JOBS:
            return
        with connect() as db:
            db.execute("UPDATE users SET job=? WHERE user_id=?", (key, q.from_user.id))
        await q.message.reply_text(f"✅ شغلت شد: {JOBS[key][0]}")
    else:
        await q.message.reply_text("از منوی اصلی استفاده کن.", reply_markup=menu())

async def show_top(message):
    with connect() as db:
        rows = db.execute("""
            SELECT first_name, cash+bank AS total FROM users
            ORDER BY total DESC LIMIT 10
        """).fetchall()
    if not rows:
        await message.reply_text("هنوز بازیکنی ثبت نشده.")
        return
    lines = ["🏆 جدول ۱۰ نفر برتر"]
    for i, row in enumerate(rows, 1):
        lines.append(f"{i}. {row['first_name'] or 'بازیکن'} — {money(row['total'])}")
    await message.reply_text("\n".join(lines))

async def top(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await show_top(update.effective_message)

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    log.exception("Unhandled bot error", exc_info=context.error)

def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN is missing. Set it in the hosting service's environment variables.")
    init_db()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("me", profile))
    app.add_handler(CommandHandler("work", work))
    app.add_handler(CommandHandler("jobs", jobs))
    app.add_handler(CommandHandler("deposit", deposit))
    app.add_handler(CommandHandler("withdraw", withdraw))
    app.add_handler(CommandHandler("sleep", sleep))
    app.add_handler(CommandHandler("top", top))
    app.add_handler(CallbackQueryHandler(callback))
    app.add_error_handler(error_handler)
    log.info("Bot is starting")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
