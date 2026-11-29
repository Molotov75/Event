#!/usr/bin/env python3
# =======================================================================
#   @Fuctuals - MEME EVENT  .  Telegram giveaway bot
#   python-telegram-bot + SQLite + Flask (Render Web Service)
# =======================================================================
import os
import html
import random
import sqlite3
import logging
import threading
import time
from datetime import datetime, timezone

from flask import Flask
from threading import Thread

from telegram import (Update, InlineKeyboardButton, InlineKeyboardMarkup, constants)
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import (Application, CommandHandler, CallbackQueryHandler,
                          MessageHandler, ContextTypes, filters)

# ============================== CONFIG ==============================
BOT_TOKEN = os.getenv("BOT_TOKEN", "9089351879:AAG9a4OpIbm-yAiK2-FpZYtTFaFxCWjZ9Cs")
OWNER_IDS = [int(x) for x in os.getenv("OWNER_IDS", "8404630327,7926519234").replace(" ", "").split(",") if x.strip().isdigit()]
CHANNEL = os.getenv("CHANNEL", "@Fuctuals")        # mandatory channel
GROUP = os.getenv("GROUP", "@TensionArea")         # event group
DB_PATH = os.getenv("DB_PATH", "fuctuals.db")      # set to /var/data/fuctuals.db on a Render disk
DEFAULT_THRESHOLD = 40
DEFAULT_COOLDOWN = 30                              # seconds between meme submissions
PRIZE = "3 Months of Telegram Premium"

logging.basicConfig(format="%(asctime)s | %(levelname)s | %(message)s", level=logging.INFO)
log = logging.getLogger("fuctuals")
logging.getLogger("httpx").setLevel(logging.WARNING)

# ============================== FLASK KEEP-ALIVE ==============================
web_app = Flask(__name__)


@web_app.route("/")
def home():
    return "Fuctuals Meme Event Bot is online!", 200


@web_app.route("/health")
def health():
    return "OK", 200


def run():
    web_app.run(host="0.0.0.0", port=int(os.getenv("PORT", "10000")), use_reloader=False)


def keep_alive():
    Thread(target=run, daemon=True).start()


# ============================== DATABASE ==============================
DB_LOCK = threading.RLock()
_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
_conn.row_factory = sqlite3.Row
_conn.execute("PRAGMA journal_mode=WAL")
_conn.execute("PRAGMA foreign_keys=ON")


def db(query, args=(), fetch=None):
    with DB_LOCK:
        cur = _conn.execute(query, args)
        if fetch == "one":
            row = cur.fetchone()
            _conn.commit()
            return row
        if fetch == "all":
            rows = cur.fetchall()
            _conn.commit()
            return rows
        _conn.commit()
        return cur.lastrowid


def init_db():
    with DB_LOCK:
        _conn.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            joined_ok INTEGER DEFAULT 0, referred_by INTEGER, ref_valid INTEGER DEFAULT 0,
            created_at TEXT);
        CREATE TABLE IF NOT EXISTS teams(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, channel TEXT UNIQUE,
            leader_id INTEGER, status TEXT DEFAULT 'pending', invite_code TEXT UNIQUE,
            created_at TEXT);
        CREATE TABLE IF NOT EXISTS team_members(
            team_id INTEGER, user_id INTEGER, role TEXT DEFAULT 'member',
            PRIMARY KEY(team_id, user_id));
        CREATE TABLE IF NOT EXISTS admins(user_id INTEGER PRIMARY KEY, added_by INTEGER, created_at TEXT);
        CREATE TABLE IF NOT EXISTS referrals(
            id INTEGER PRIMARY KEY AUTOINCREMENT, referrer_id INTEGER, invited_id INTEGER UNIQUE,
            valid INTEGER DEFAULT 0, created_at TEXT);
        CREATE TABLE IF NOT EXISTS submissions(
            id INTEGER PRIMARY KEY AUTOINCREMENT, team_id INTEGER, user_id INTEGER,
            file_id TEXT, file_unique_id TEXT, status TEXT DEFAULT 'pending', reason TEXT,
            reviewed_by INTEGER, created_at TEXT);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS winners(
            id INTEGER PRIMARY KEY AUTOINCREMENT, team_id INTEGER, name TEXT, channel TEXT,
            leader TEXT, memes INTEGER, referrals INTEGER, created_at TEXT);
        CREATE TABLE IF NOT EXISTS audit(
            id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id INTEGER, action TEXT, detail TEXT, created_at TEXT);
        CREATE INDEX IF NOT EXISTS ix_tm_user ON team_members(user_id);
        CREATE INDEX IF NOT EXISTS ix_ref_referrer ON referrals(referrer_id);
        CREATE INDEX IF NOT EXISTS ix_sub_team ON submissions(team_id);
        CREATE INDEX IF NOT EXISTS ix_sub_status ON submissions(status);
        """)
        _conn.commit()
    for k, v in (("event_state", "idle"), ("threshold", str(DEFAULT_THRESHOLD)),
                 ("cooldown", str(DEFAULT_COOLDOWN)), ("group_locked", "0"),
                 ("start_announced", "0")):
        if get_setting(k) is None:
            set_setting(k, v)


def get_setting(key, default=None):
    row = db("SELECT value FROM settings WHERE key=?", (key,), "one")
    return row["value"] if row else default


def set_setting(key, value):
    db("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def now():
    return datetime.now(timezone.utc).isoformat()


def audit(actor_id, action, detail=""):
    db("INSERT INTO audit(actor_id,action,detail,created_at) VALUES(?,?,?,?)", (actor_id, action, detail, now()))


# ============================== AUTH / HELPERS ==============================
def is_owner(uid):
    return uid in OWNER_IDS


def is_admin(uid):
    if is_owner(uid):
        return True
    return db("SELECT 1 FROM admins WHERE user_id=?", (uid,), "one") is not None


def esc(s):
    return html.escape(str(s if s is not None else ""))


def gen_code(n=6):
    import secrets
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(n))


def upsert_user(u):
    db("""INSERT INTO users(user_id,username,first_name,created_at) VALUES(?,?,?,?)
          ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name""",
       (u.id, u.username or "", u.first_name or "", now()))


async def bot_username(context):
    if not context.application.bot_data.get("me"):
        context.application.bot_data["me"] = await context.bot.get_me()
    return context.application.bot_data["me"].username


async def check_membership(context, uid):
    """True only if the user is in BOTH the channel and the group."""
    ok_states = ("member", "administrator", "creator", "owner")
    for chat in (CHANNEL, GROUP):
        try:
            m = await context.bot.get_chat_member(chat, uid)
            if m.status not in ok_states:
                return False
        except (BadRequest, Forbidden, TelegramError) as e:
            log.warning("membership check failed for %s in %s: %s", uid, chat, e)
            return False
    return True


# ============================== UI (plain inline keyboards) ==============================
def kb(rows):
    return InlineKeyboardMarkup(rows)


def btn(text, data=None, url=None):
    return InlineKeyboardButton(text, callback_data=data) if url is None else InlineKeyboardButton(text, url=url)


def gate_kb():
    ch = CHANNEL.lstrip("@")
    gr = GROUP.lstrip("@")
    return kb([
        [btn("Join Channel", url=f"https://t.me/{ch}")],
        [btn("Join Group", url=f"https://t.me/{gr}")],
        [btn("Verify Membership", "verify")],
    ])


def main_menu(uid):
    rows = [
        [btn("Register Team", "reg"), btn("Join Team", "jointeam")],
        [btn("My Team", "myteam"), btn("Submit Meme", "submit")],
        [btn("My Submissions", "mysubs"), btn("Leaderboard", "lb")],
        [btn("Referral Link", "reflink"), btn("Referral Stats", "refstats")],
        [btn("Event Rules", "rules"), btn("Event Status", "status")],
    ]
    if is_admin(uid):
        rows.append([btn("Admin Panel", "admin")])
    return kb(rows)


def back_row(to="menu"):
    return [btn("Back", to), btn("Cancel", "menu")]


HEADER = "<b>@Fuctuals - MEME EVENT</b>"


async def send(update, text, markup=None, context=None):
    """Reply to a message or edit a callback message, whichever triggered this."""
    if update.callback_query:
        try:
            await update.callback_query.edit_message_text(text, reply_markup=markup, parse_mode=ParseMode.HTML,
                                                           disable_web_page_preview=True)
            return
        except BadRequest:
            pass
        await update.callback_query.message.reply_text(text, reply_markup=markup, parse_mode=ParseMode.HTML,
                                                       disable_web_page_preview=True)
    else:
        await update.effective_message.reply_text(text, reply_markup=markup, parse_mode=ParseMode.HTML,
                                                  disable_web_page_preview=True)


# ============================== TEAM / REFERRAL LOGIC ==============================
def user_team(uid):
    return db("""SELECT t.* FROM teams t JOIN team_members tm ON tm.team_id=t.id
                 WHERE tm.user_id=?""", (uid,), "one")


def team_members(team_id):
    return db("SELECT tm.*, u.username, u.first_name FROM team_members tm "
              "LEFT JOIN users u ON u.user_id=tm.user_id WHERE tm.team_id=?", (team_id,), "all")


def team_valid_referrals(team_id):
    rows = team_members(team_id)
    ids = [r["user_id"] for r in rows]
    if not ids:
        return 0
    q = "SELECT COUNT(*) c FROM referrals WHERE valid=1 AND referrer_id IN (%s)" % ",".join("?" * len(ids))
    return db(q, ids, "one")["c"]


def team_entries(team_id):
    # 1 base entry + 1 extra chance for every 2 valid team referrals
    return 1 + (team_valid_referrals(team_id) // 2)


def team_approved_memes(team_id):
    return db("SELECT COUNT(*) c FROM submissions WHERE team_id=? AND status='approved'", (team_id,), "one")["c"]


def credit_referral(context_ok, invited_id):
    """Mark the invited user's referral valid once membership is confirmed."""
    r = db("SELECT * FROM referrals WHERE invited_id=?", (invited_id,), "one")
    if r and not r["valid"] and context_ok:
        db("UPDATE referrals SET valid=1 WHERE invited_id=?", (invited_id,))
        db("UPDATE users SET ref_valid=1 WHERE user_id=?", (invited_id,))
        return r["referrer_id"]
    return None


# ============================== COMMAND: /start ==============================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    upsert_user(u)
    context.user_data.clear()
    args = context.args or []

    # deep link: ref_<id> only (referral = extra chance to win).
    # Team members are added by entering a TEAM CODE, not by a link.
    if args:
        a = args[0]
        if a.startswith("ref_") and a[4:].isdigit():
            ref_id = int(a[4:])
            if ref_id != u.id and not db("SELECT 1 FROM referrals WHERE invited_id=?", (u.id,), "one"):
                if db("SELECT 1 FROM users WHERE user_id=?", (ref_id,), "one"):
                    db("INSERT OR IGNORE INTO referrals(referrer_id,invited_id,valid,created_at) VALUES(?,?,0,?)",
                       (ref_id, u.id, now()))
                    db("UPDATE users SET referred_by=? WHERE user_id=?", (ref_id, u.id))

    if not await check_membership(context, u.id):
        await send(update, f"{HEADER}\n\nTo join the event you must be in both communities:\n\n"
                           f"Channel: {esc(CHANNEL)}\nGroup: {esc(GROUP)}\n\n"
                           "Join both, then tap Verify Membership.", gate_kb())
        return

    # membership good -> validate any pending referral
    ref = credit_referral(True, u.id)
    if ref:
        audit(u.id, "referral_valid", f"referrer={ref}")
        try:
            await context.bot.send_message(ref, "One of your referrals just verified - +1 valid referral (extra chance to win).")
        except TelegramError:
            pass

    await send(update, f"{HEADER}\n\nWelcome, {esc(u.first_name)}!\n\n"
                       "Build a team of 4, submit your best memes, invite friends for extra chances to win, "
                       f"and your team can win <b>{esc(PRIZE)}</b>.\n\nPick an option below.", main_menu(u.id))


async def verify_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if await check_membership(context, uid):
        db("UPDATE users SET joined_ok=1 WHERE user_id=?", (uid,))
        ref = credit_referral(True, uid)
        if ref:
            try:
                await context.bot.send_message(ref, "One of your referrals just verified - +1 valid referral (extra chance to win).")
            except TelegramError:
                pass
        await send(update, f"{HEADER}\n\nMembership verified. You're in.\n\nChoose an option below.", main_menu(uid))
    else:
        await q.answer("You haven't joined both yet. Join the channel AND group, then try again.", show_alert=True)


# ============================== MAIN MENU ROUTER ==============================
async def menu_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    upsert_user(q.from_user)
    data = q.data

    # every interactive action re-checks membership
    if data != "menu" and not await check_membership(context, uid):
        await send(update, f"{HEADER}\n\nYou left one of the communities. Re-join to continue.", gate_kb())
        return

    context.user_data.pop("flow", None)

    if data == "menu":
        await send(update, f"{HEADER}\n\nMain menu.", main_menu(uid))
    elif data == "reg":
        await start_register(update, context)
    elif data == "jointeam":
        await start_join(update, context)
    elif data == "myteam":
        await show_my_team(update, context)
    elif data == "submit":
        await prompt_submit(update, context)
    elif data == "mysubs":
        await show_my_subs(update, context)
    elif data == "lb":
        await show_leaderboard(update, context)
    elif data == "reflink":
        await show_reflink(update, context)
    elif data == "refstats":
        await show_refstats(update, context)
    elif data == "rules":
        await show_rules(update, context)
    elif data == "status":
        await show_status(update, context)
    elif data == "admin":
        await admin_panel(update, context)


# ============================== TEAM REGISTRATION ==============================
async def start_register(update, context):
    uid = update.effective_user.id
    if user_team(uid):
        await send(update, f"{HEADER}\n\nYou're already in a team. Leave it first (ask your leader) to register a new one.", kb([back_row()]))
        return
    context.user_data["flow"] = "reg_name"
    await send(update, f"{HEADER}\n\n<b>Register Team - Step 1 of 2</b>\n\nSend your <b>team name</b> (3-30 characters, must be unique).",
               kb([[btn("Cancel", "menu")]]))


async def reg_flow_text(update, context, text):
    uid = update.effective_user.id
    flow = context.user_data.get("flow")
    if flow == "reg_name":
        name = text.strip()
        if not (3 <= len(name) <= 30):
            await update.message.reply_text("Name must be 3-30 characters. Try again:")
            return
        if db("SELECT 1 FROM teams WHERE lower(name)=lower(?)", (name,), "one"):
            await update.message.reply_text("That team name is taken. Pick another:")
            return
        context.user_data["reg_name"] = name
        context.user_data["flow"] = "reg_channel"
        await update.message.reply_text(
            f"Team name: <b>{esc(name)}</b>\n\n<b>Register Team - Step 2 of 2</b>\n\n"
            "Now send your team's <b>Telegram channel</b> as <code>@username</code>.",
            parse_mode=ParseMode.HTML)
    elif flow == "reg_channel":
        ch = text.strip()
        if not ch.startswith("@") or len(ch) < 5 or " " in ch:
            await update.message.reply_text("Send a valid channel like <code>@YourChannel</code>:", parse_mode=ParseMode.HTML)
            return
        if db("SELECT 1 FROM teams WHERE lower(channel)=lower(?)", (ch,), "one"):
            await update.message.reply_text("That channel is already registered by another team. Use a different one:")
            return
        # validate the channel exists
        try:
            await context.bot.get_chat(ch)
        except TelegramError:
            await update.message.reply_text("I couldn't find that channel. Make sure it exists and is public, then send it again:")
            return
        name = context.user_data.get("reg_name")
        code = gen_code()
        while db("SELECT 1 FROM teams WHERE invite_code=?", (code,), "one"):
            code = gen_code()
        tid = db("INSERT INTO teams(name,channel,leader_id,status,invite_code,created_at) VALUES(?,?,?,'pending',?,?)",
                 (name, ch, uid, code, now()))
        db("INSERT OR IGNORE INTO team_members(team_id,user_id,role) VALUES(?,?,'leader')", (tid, uid))
        context.user_data.clear()
        audit(uid, "team_registered", f"team={name} id={tid}")
        await update.message.reply_text(
            f"<b>Team registered.</b>\n\nName: <b>{esc(name)}</b>\nChannel: {esc(ch)}\nLeader: you\n"
            f"Status: <b>pending admin approval</b>\n\n"
            f"<b>Team code: <code>{code}</code></b>\n\n"
            "Share this code with your 3 teammates. Each of them opens the bot, taps "
            "<b>Join Team</b>, and enters this code. Your team needs <b>4 members</b> and "
            "admin approval before it can submit memes.",
            parse_mode=ParseMode.HTML, reply_markup=main_menu(uid))
        # notify admins
        await notify_admins(context,
            f"<b>New team registration</b>\n\nName: {esc(name)}\nChannel: {esc(ch)}\nLeader: {esc(update.effective_user.first_name)} "
            f"(<code>{uid}</code>)\n\nApprove to let them compete.",
            kb([[btn("Approve Team", f"tapprove:{tid}"), btn("Reject Team", f"treject:{tid}")]]))


# ============================== JOIN TEAM (by code) ==============================
async def start_join(update, context):
    uid = update.effective_user.id
    if user_team(uid):
        await send(update, f"{HEADER}\n\nYou're already in a team - you can only be in one.", kb([back_row()]))
        return
    context.user_data["flow"] = "join_code"
    await send(update, f"{HEADER}\n\n<b>Join a Team</b>\n\nAsk your team leader for the <b>team code</b> "
                       "(shown when they registered the team), then send it here.",
               kb([[btn("Cancel", "menu")]]))


async def join_code_text(update, context, text):
    uid = update.effective_user.id
    context.user_data.pop("flow", None)
    code = text.strip().upper()
    t = db("SELECT * FROM teams WHERE upper(invite_code)=?", (code,), "one")
    if not t:
        await update.message.reply_text("That team code is invalid. Check it with your leader and tap Join Team again.",
                                        reply_markup=main_menu(uid))
        return
    if user_team(uid):
        await update.message.reply_text("You're already in a team - you can only be in one.", reply_markup=main_menu(uid))
        return
    if len(team_members(t["id"])) >= 4:
        await update.message.reply_text(f"Team {esc(t['name'])} is already full (4/4).",
                                        parse_mode=ParseMode.HTML, reply_markup=main_menu(uid))
        return
    db("INSERT OR IGNORE INTO team_members(team_id,user_id,role) VALUES(?,?,'member')", (t["id"], uid))
    audit(uid, "team_joined", f"team={t['name']}")
    n = len(team_members(t["id"]))
    await update.message.reply_text(
        f"You joined <b>{esc(t['name'])}</b>. ({n}/4 members)\nChannel: {esc(t['channel'])}",
        parse_mode=ParseMode.HTML, reply_markup=main_menu(uid))
    try:
        await context.bot.send_message(t["leader_id"], f"{esc(update.effective_user.first_name)} joined your team "
                                        f"<b>{esc(t['name'])}</b> ({n}/4).", parse_mode=ParseMode.HTML)
    except TelegramError:
        pass


async def show_my_team(update, context):
    uid = update.effective_user.id
    t = user_team(uid)
    if not t:
        await send(update, f"{HEADER}\n\nYou're not in a team yet. Register one, or tap Join Team and enter a team code.", kb([back_row()]))
        return
    members = team_members(t["id"])
    lines = []
    for m in members:
        tag = "(leader)" if m["role"] == "leader" else "-"
        who = ("@" + m["username"]) if m["username"] else esc(m["first_name"] or m["user_id"])
        lines.append(f"{tag} {esc(who)}")
    status = {"pending": "Pending approval", "approved": "Approved", "rejected": "Rejected"}.get(t["status"], t["status"])
    rows = []
    code_line = ""
    if t["leader_id"] == uid:
        code_line = f"\nTeam code: <code>{esc(t['invite_code'])}</code> (share to add members)"
        if get_setting("event_state") in ("idle", "paused"):
            rows.append([btn("Manage Members", f"tmanage:{t['id']}")])
    rows.append(back_row())
    await send(update,
        f"{HEADER}\n\n<b>{esc(t['name'])}</b>\nChannel: {esc(t['channel'])}\nStatus: {status}{code_line}\n\n"
        f"<b>Members ({len(members)}/4):</b>\n" + "\n".join(lines) +
        f"\n\nEntries: <b>{team_entries(t['id'])}</b>  .  Approved memes: <b>{team_approved_memes(t['id'])}</b>",
        kb(rows))


async def manage_members_cb(update, context):
    q = update.callback_query
    uid = q.from_user.id
    tid = int(q.data.split(":")[1])
    t = db("SELECT * FROM teams WHERE id=?", (tid,), "one")
    if not t or t["leader_id"] != uid:
        await q.answer("Only the team leader can manage members.", show_alert=True)
        return
    if get_setting("event_state") not in ("idle", "paused"):
        await q.answer("Members are locked once the event is running.", show_alert=True)
        return
    await q.answer()
    rows = []
    for m in team_members(tid):
        if m["role"] == "leader":
            continue
        who = ("@" + m["username"]) if m["username"] else (m["first_name"] or str(m["user_id"]))
        rows.append([btn(f"Remove {who}", f"tkick:{tid}:{m['user_id']}")])
    rows.append([btn("Back", "myteam")])
    await send(update, f"{HEADER}\n\n<b>Manage members</b> - remove a teammate to free a slot.", kb(rows))


async def kick_member_cb(update, context):
    q = update.callback_query
    uid = q.from_user.id
    _, tid, target = q.data.split(":")
    tid, target = int(tid), int(target)
    t = db("SELECT * FROM teams WHERE id=?", (tid,), "one")
    if not t or t["leader_id"] != uid or target == uid:
        await q.answer("Not allowed.", show_alert=True)
        return
    db("DELETE FROM team_members WHERE team_id=? AND user_id=?", (tid, target))
    audit(uid, "member_removed", f"team={tid} user={target}")
    await q.answer("Removed.")
    await manage_members_cb(update, context)


# ============================== MEME SUBMISSION ==============================
async def prompt_submit(update, context):
    uid = update.effective_user.id
    t = user_team(uid)
    if not t:
        await send(update, f"{HEADER}\n\nJoin or register a team before submitting.", kb([back_row()]))
        return
    if t["status"] != "approved":
        await send(update, f"{HEADER}\n\nYour team isn't approved yet. Memes open once an admin approves your team.", kb([back_row()]))
        return
    if len(team_members(t["id"])) < 4:
        await send(update, f"{HEADER}\n\nYour team needs 4 members before submitting ({len(team_members(t['id']))}/4).", kb([back_row()]))
        return
    if get_setting("event_state") != "running":
        await send(update, f"{HEADER}\n\nSubmissions are open only while the event is <b>running</b>. Check Event Status.", kb([back_row()]))
        return
    context.user_data["flow"] = "submit"
    await send(update, f"{HEADER}\n\n<b>Submit Meme</b>\n\nSend your meme as a <b>photo</b> (image only).\n"
                       "Text, videos, GIFs and stickers are not accepted.", kb([[btn("Cancel", "menu")]]))


async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get("flow") != "submit":
        return
    uid = update.effective_user.id
    t = user_team(uid)
    if not t or t["status"] != "approved" or get_setting("event_state") != "running":
        context.user_data.pop("flow", None)
        await update.message.reply_text("Submissions aren't open for you right now.")
        return
    # cooldown
    cd = int(get_setting("cooldown", DEFAULT_COOLDOWN))
    last = context.user_data.get("last_submit", 0)
    if time.time() - last < cd:
        await update.message.reply_text(f"Slow down - wait {int(cd - (time.time() - last))}s before the next submission.")
        return
    photo = update.message.photo[-1]
    fuid = photo.file_unique_id
    if db("SELECT 1 FROM submissions WHERE file_unique_id=?", (fuid,), "one"):
        await update.message.reply_text("That exact image was already submitted. Send a different meme.")
        return
    sid = db("INSERT INTO submissions(team_id,user_id,file_id,file_unique_id,status,created_at) VALUES(?,?,?,?, 'pending',?)",
             (t["id"], uid, photo.file_id, fuid, now()))
    context.user_data["last_submit"] = time.time()
    context.user_data.pop("flow", None)
    audit(uid, "meme_submitted", f"sub={sid} team={t['name']}")
    await update.message.reply_text(f"Submitted. (ID #{sid}) - an admin will review it shortly.", reply_markup=main_menu(uid))
    cap = (f"Meme #{sid}\nTeam: {esc(t['name'])}\nChannel: {esc(t['channel'])}\n"
           f"By: <code>{uid}</code>")
    for aid in all_admin_ids():
        try:
            await context.bot.send_photo(aid, photo.file_id, caption=cap, parse_mode=ParseMode.HTML,
                                         reply_markup=kb([[btn("Approve", f"mok:{sid}"), btn("Reject", f"mno:{sid}")]]))
        except TelegramError:
            pass


# ============================== SUBMISSION REVIEW ==============================
async def meme_review_cb(update, context):
    q = update.callback_query
    uid = q.from_user.id
    if not is_admin(uid):
        await q.answer("Admins only.", show_alert=True)
        return
    action, sid = q.data.split(":")
    sid = int(sid)
    s = db("SELECT * FROM submissions WHERE id=?", (sid,), "one")
    if not s:
        await q.answer("Submission not found.", show_alert=True)
        return
    if s["status"] != "pending":
        await q.answer(f"Already {s['status']} - no double review.", show_alert=True)
        return
    t = db("SELECT * FROM teams WHERE id=?", (s["team_id"],), "one")
    if action == "mok":
        db("UPDATE submissions SET status='approved', reviewed_by=? WHERE id=?", (uid, sid))
        audit(uid, "meme_approved", f"sub={sid}")
        await q.answer("Approved.")
        try:
            await q.edit_message_caption((q.message.caption or "") + f"\n\nApproved by <code>{uid}</code>", parse_mode=ParseMode.HTML)
        except BadRequest:
            pass
        # publish to the group, no personal info
        try:
            await context.bot.send_photo(GROUP, s["file_id"], caption=f"via {esc(t['channel'])}", parse_mode=ParseMode.HTML)
        except TelegramError as e:
            log.warning("publish to group failed: %s", e)
        try:
            await context.bot.send_message(s["user_id"], f"Your meme #{sid} was <b>approved</b> and posted to {esc(GROUP)}.",
                                           parse_mode=ParseMode.HTML)
        except TelegramError:
            pass
    else:  # reject -> ask reason
        context.user_data["flow"] = "reject_reason"
        context.user_data["reject_sid"] = sid
        await q.answer()
        await q.message.reply_text(f"Send a short rejection reason for meme #{sid} (or send <code>-</code> for none):",
                                   parse_mode=ParseMode.HTML)


async def reject_reason_text(update, context, text):
    uid = update.effective_user.id
    sid = context.user_data.pop("reject_sid", None)
    context.user_data.pop("flow", None)
    if not sid:
        return
    s = db("SELECT * FROM submissions WHERE id=?", (sid,), "one")
    if not s or s["status"] != "pending":
        await update.message.reply_text("That submission was already handled.")
        return
    reason = "" if text.strip() == "-" else text.strip()[:200]
    db("UPDATE submissions SET status='rejected', reason=?, reviewed_by=? WHERE id=?", (reason, uid, sid))
    audit(uid, "meme_rejected", f"sub={sid} reason={reason}")
    await update.message.reply_text(f"Meme #{sid} rejected.")
    try:
        msg = f"Your meme #{sid} was not approved."
        if reason:
            msg += f"\nReason: {esc(reason)}"
        await context.bot.send_message(s["user_id"], msg, parse_mode=ParseMode.HTML)
    except TelegramError:
        pass


async def show_my_subs(update, context):
    uid = update.effective_user.id
    rows = db("SELECT * FROM submissions WHERE user_id=? ORDER BY id DESC LIMIT 15", (uid,), "all")
    if not rows:
        await send(update, f"{HEADER}\n\nYou haven't submitted any memes yet.", kb([back_row()]))
        return
    lines = [f"#{r['id']} - {r['status']}" + (f" ({esc(r['reason'])})" if r["reason"] else "") for r in rows]
    await send(update, f"{HEADER}\n\n<b>Your submissions</b>\n\n" + "\n".join(lines), kb([back_row()]))


# ============================== REFERRALS (extra chances) ==============================
async def show_reflink(update, context):
    uid = update.effective_user.id
    bu = await bot_username(context)
    link = f"https://t.me/{bu}?start=ref_{uid}"
    await send(update, f"{HEADER}\n\n<b>Your referral link</b>\n\n<code>{link}</code>\n\n"
                       "Share it. Each friend who joins <b>both</b> communities and verifies counts as a valid referral.\n"
                       "<b>Every 2 valid referrals = 1 extra chance to win for your team.</b>", kb([
                           [btn("Share", url=f"https://t.me/share/url?url={link}&text=Join%20the%20Fuctuals%20meme%20event")],
                           back_row()]))


async def show_refstats(update, context):
    uid = update.effective_user.id
    total = db("SELECT COUNT(*) c FROM referrals WHERE referrer_id=?", (uid,), "one")["c"]
    valid = db("SELECT COUNT(*) c FROM referrals WHERE referrer_id=? AND valid=1", (uid,), "one")["c"]
    pending = total - valid
    t = user_team(uid)
    extra = f"\n\nTeam <b>{esc(t['name'])}</b>: {team_valid_referrals(t['id'])} valid refs = <b>{team_entries(t['id'])}</b> chances" if t else ""
    await send(update, f"{HEADER}\n\n<b>Your referrals</b>\n\n"
                       f"Total invited: <b>{total}</b>\nValid: <b>{valid}</b>\nPending: <b>{pending}</b>\n"
                       f"Your extra chances: <b>{valid // 2}</b>{extra}", kb([back_row()]))


# ============================== LEADERBOARD / RULES / STATUS ==============================
async def show_leaderboard(update, context):
    teams = db("SELECT * FROM teams WHERE status='approved'", (), "all")
    ranked = sorted(teams, key=lambda t: (team_approved_memes(t["id"]), team_entries(t["id"])), reverse=True)[:10]
    if not ranked:
        await send(update, f"{HEADER}\n\nNo approved teams yet. Be the first.", kb([back_row()]))
        return
    lines = [f"{i+1}. <b>{esc(t['name'])}</b> - {team_approved_memes(t['id'])} memes, {team_entries(t['id'])} chances"
             for i, t in enumerate(ranked)]
    await send(update, f"{HEADER}\n\n<b>Leaderboard</b>\n\n" + "\n".join(lines), kb([back_row()]))


async def show_rules(update, context):
    thr = get_setting("threshold", DEFAULT_THRESHOLD)
    await send(update, f"{HEADER}\n\n<b>Event Rules</b>\n\n"
               "1. Join both communities and verify.\n"
               "2. Form a team of <b>4</b> with a unique name and channel.\n"
               "3. Members join using the team code from the leader.\n"
               "4. Teams need admin approval to compete.\n"
               "5. Submit <b>image memes</b> via this bot - admins review each one.\n"
               "6. Approved memes post to the group as 'via @TeamChannel'.\n"
               "7. Invite friends - every <b>2</b> valid referrals = <b>1</b> extra chance to win.\n"
               f"8. The event starts when the group hits <b>{esc(thr)}</b> members.\n"
               f"9. Winner is drawn by weighted chances. Prize: <b>{esc(PRIZE)}</b> (gifted manually).\n\n"
               "Play fair - duplicate memes and fake referrals are removed.", kb([back_row()]))


async def group_count(context):
    try:
        return await context.bot.get_chat_member_count(GROUP)
    except TelegramError:
        return None


async def show_status(update, context):
    state = get_setting("event_state")
    thr = int(get_setting("threshold", DEFAULT_THRESHOLD))
    cnt = await group_count(context)
    bar = ""
    if cnt is not None:
        filled = min(10, int(10 * cnt / thr)) if thr else 10
        bar = f"\n\nGroup: <b>{cnt}/{thr}</b>\n[{'#'*filled}{'-'*(10-filled)}]"
    teams = db("SELECT COUNT(*) c FROM teams WHERE status='approved'", (), "one")["c"]
    await send(update, f"{HEADER}\n\n<b>Event Status</b>\n\nState: <b>{state.upper()}</b>\n"
                       f"Approved teams: <b>{teams}</b>{bar}", kb([back_row()]))


# ============================== ADMIN / OWNER ==============================
def all_admin_ids():
    ids = set(OWNER_IDS)
    for r in db("SELECT user_id FROM admins", (), "all"):
        ids.add(r["user_id"])
    return ids


async def notify_admins(context, text, markup=None):
    for aid in all_admin_ids():
        try:
            await context.bot.send_message(aid, text, parse_mode=ParseMode.HTML, reply_markup=markup)
        except TelegramError:
            pass


async def admin_panel(update, context):
    uid = update.effective_user.id
    if not is_admin(uid):
        await send(update, "Admins only.", kb([back_row()]))
        return
    pend_t = db("SELECT COUNT(*) c FROM teams WHERE status='pending'", (), "one")["c"]
    pend_m = db("SELECT COUNT(*) c FROM submissions WHERE status='pending'", (), "one")["c"]
    rows = [
        [btn(f"Pending Teams ({pend_t})", "a_pteams"), btn(f"Pending Memes ({pend_m})", "a_pmemes")],
        [btn("Teams", "a_teams"), btn("Stats", "a_stats")],
    ]
    if is_owner(uid):
        rows += [
            [btn("Start", "a_start"), btn("Pause", "a_pause"), btn("Resume", "a_resume"), btn("End", "a_end")],
            [btn("Lock Group", "a_lock"), btn("Draw Winner", "a_draw")],
            [btn("Add Admin", "a_addadmin"), btn("Remove Admin", "a_deladmin"), btn("Admins", "a_admins")],
            [btn("Broadcast", "a_broadcast"), btn("Audit Logs", "a_logs")],
            [btn("Set Threshold", "a_thr"), btn("Set Cooldown", "a_cd")],
        ]
    rows.append([btn("Back", "menu")])
    await send(update, f"{HEADER}\n\n<b>{'Owner' if is_owner(uid) else 'Admin'} Panel</b>", kb(rows))


async def admin_cb(update, context):
    q = update.callback_query
    uid = q.from_user.id
    data = q.data
    if not is_admin(uid):
        await q.answer("Admins only.", show_alert=True)
        return
    owner_only = {"a_start", "a_pause", "a_resume", "a_end", "a_lock", "a_draw", "a_addadmin",
                  "a_deladmin", "a_admins", "a_broadcast", "a_logs", "a_thr", "a_cd"}
    if data in owner_only and not is_owner(uid):
        await q.answer("Owners only.", show_alert=True)
        return
    await q.answer()

    if data == "a_pteams":
        rows = db("SELECT * FROM teams WHERE status='pending' ORDER BY id", (), "all")
        if not rows:
            await send(update, f"{HEADER}\n\nNo pending teams.", kb([[btn('Back', 'admin')]]))
            return
        body = "\n".join(f"#{t['id']} <b>{esc(t['name'])}</b> - {esc(t['channel'])}" for t in rows)
        kbrows = [[btn(f"Approve #{t['id']}", f"tapprove:{t['id']}"), btn(f"Reject #{t['id']}", f"treject:{t['id']}")] for t in rows[:8]]
        kbrows.append([btn("Back", "admin")])
        await send(update, f"{HEADER}\n\n<b>Pending teams</b>\n\n{body}", kb(kbrows))
    elif data == "a_pmemes":
        rows = db("SELECT * FROM submissions WHERE status='pending' ORDER BY id LIMIT 10", (), "all")
        if not rows:
            await send(update, f"{HEADER}\n\nNo pending memes.", kb([[btn('Back', 'admin')]]))
            return
        for s in rows:
            t = db("SELECT * FROM teams WHERE id=?", (s["team_id"],), "one")
            try:
                await context.bot.send_photo(uid, s["file_id"],
                    caption=f"#{s['id']} . {esc(t['name'] if t else '?')} . {esc(t['channel'] if t else '')}",
                    parse_mode=ParseMode.HTML,
                    reply_markup=kb([[btn("Approve", f"mok:{s['id']}"), btn("Reject", f"mno:{s['id']}")]]))
            except TelegramError:
                pass
        await q.answer("Sent pending memes above.")
    elif data == "a_teams":
        rows = db("SELECT * FROM teams ORDER BY id DESC LIMIT 20", (), "all")
        body = "\n".join(f"[{t['status']}] #{t['id']} {esc(t['name'])} ({len(team_members(t['id']))}/4) {esc(t['channel'])}" for t in rows) or "None"
        await send(update, f"{HEADER}\n\n<b>Teams</b>\n\n{body}", kb([[btn('Back', 'admin')]]))
    elif data == "a_stats":
        s = {
            "users": db("SELECT COUNT(*) c FROM users", (), "one")["c"],
            "teams": db("SELECT COUNT(*) c FROM teams", (), "one")["c"],
            "approved": db("SELECT COUNT(*) c FROM teams WHERE status='approved'", (), "one")["c"],
            "memes": db("SELECT COUNT(*) c FROM submissions WHERE status='approved'", (), "one")["c"],
            "refs": db("SELECT COUNT(*) c FROM referrals WHERE valid=1", (), "one")["c"],
        }
        await send(update, f"{HEADER}\n\n<b>Stats</b>\n\nUsers: {s['users']}\nTeams: {s['teams']} "
                   f"(approved {s['approved']})\nApproved memes: {s['memes']}\nValid referrals: {s['refs']}",
                   kb([[btn('Back', 'admin')]]))
    elif data in ("a_start", "a_pause", "a_resume", "a_end"):
        mp = {"a_start": "running", "a_pause": "paused", "a_resume": "running", "a_end": "ended"}
        set_setting("event_state", mp[data])
        if data == "a_start":
            set_setting("start_announced", "1")
        audit(uid, "event_" + mp[data])
        await send(update, f"{HEADER}\n\nEvent is now <b>{mp[data].upper()}</b>.", kb([[btn('Back', 'admin')]]))
        if data == "a_start":
            try:
                await context.bot.send_message(GROUP, "<b>The @Fuctuals Meme Event has begun.</b> Submit your memes through the bot.",
                                                parse_mode=ParseMode.HTML)
            except TelegramError:
                pass
    elif data == "a_lock":
        set_setting("group_locked", "1")
        try:
            await context.bot.set_chat_permissions(GROUP, constants.ChatPermissions(can_send_messages=False))
            msg = "Group locked - only approved memes post here now."
        except TelegramError as e:
            msg = f"Couldn't change group permissions ({esc(e)}). Make me an admin with the right to change group info / ban users."
        await send(update, f"{HEADER}\n\n{msg}", kb([[btn('Back', 'admin')]]))
    elif data == "a_draw":
        await draw_confirm(update, context)
    elif data == "a_admins":
        rows = db("SELECT user_id FROM admins", (), "all")
        body = "\n".join(f"<code>{o}</code> (owner)" for o in OWNER_IDS)
        body += "\n" + ("\n".join(f"<code>{r['user_id']}</code>" for r in rows) if rows else "")
        await send(update, f"{HEADER}\n\n<b>Admins</b>\n\n{body}", kb([[btn('Back', 'admin')]]))
    elif data in ("a_addadmin", "a_deladmin", "a_broadcast", "a_thr", "a_cd"):
        context.user_data["flow"] = data
        prompts = {"a_addadmin": "Send the numeric Telegram ID to add as admin:",
                   "a_deladmin": "Send the numeric Telegram ID to remove:",
                   "a_broadcast": "Send the broadcast message (sent to all participants):",
                   "a_thr": "Send the new member threshold (number):",
                   "a_cd": "Send the submission cooldown in seconds (number):"}
        await send(update, f"{HEADER}\n\n{prompts[data]}", kb([[btn("Cancel", "admin")]]))
    elif data == "a_logs":
        rows = db("SELECT * FROM audit ORDER BY id DESC LIMIT 20", (), "all")
        body = "\n".join(f"<code>{r['actor_id']}</code> {esc(r['action'])} {esc(r['detail'])}" for r in rows) or "No logs."
        await send(update, f"{HEADER}\n\n<b>Audit (latest 20)</b>\n\n{body}", kb([[btn('Back', 'admin')]]))


async def team_review_cb(update, context):
    q = update.callback_query
    uid = q.from_user.id
    if not is_admin(uid):
        await q.answer("Admins only.", show_alert=True)
        return
    action, tid = q.data.split(":")
    tid = int(tid)
    t = db("SELECT * FROM teams WHERE id=?", (tid,), "one")
    if not t:
        await q.answer("Team not found.", show_alert=True)
        return
    if t["status"] != "pending":
        await q.answer(f"Already {t['status']}.", show_alert=True)
        return
    new = "approved" if action == "tapprove" else "rejected"
    db("UPDATE teams SET status=? WHERE id=?", (new, tid))
    audit(uid, "team_" + new, f"team={tid}")
    await q.answer("Team approved." if new == "approved" else "Team rejected.")
    try:
        await q.edit_message_text((q.message.text or f"Team #{tid}") + f"\n\n{'Approved' if new=='approved' else 'Rejected'} by <code>{uid}</code>",
                                  parse_mode=ParseMode.HTML)
    except BadRequest:
        pass
    msg = (f"Your team <b>{esc(t['name'])}</b> was approved. You can submit memes once the event is running."
           if new == "approved" else f"Your team <b>{esc(t['name'])}</b> was not approved.")
    try:
        await context.bot.send_message(t["leader_id"], msg, parse_mode=ParseMode.HTML)
    except TelegramError:
        pass


async def admin_flow_text(update, context, text):
    uid = update.effective_user.id
    flow = context.user_data.get("flow")
    if not is_owner(uid):
        context.user_data.pop("flow", None)
        return
    context.user_data.pop("flow", None)
    if flow == "a_addadmin":
        if not text.strip().isdigit():
            await update.message.reply_text("That's not a numeric ID.")
            return
        tid = int(text.strip())
        db("INSERT OR IGNORE INTO admins(user_id,added_by,created_at) VALUES(?,?,?)", (tid, uid, now()))
        audit(uid, "admin_added", str(tid))
        await update.message.reply_text(f"<code>{tid}</code> is now an admin.", parse_mode=ParseMode.HTML)
    elif flow == "a_deladmin":
        tid = int(text.strip()) if text.strip().isdigit() else 0
        if tid in OWNER_IDS:
            await update.message.reply_text("Owners cannot be removed.")
            return
        db("DELETE FROM admins WHERE user_id=?", (tid,))
        audit(uid, "admin_removed", str(tid))
        await update.message.reply_text(f"Removed admin <code>{tid}</code>.", parse_mode=ParseMode.HTML)
    elif flow == "a_thr":
        if not text.strip().isdigit():
            await update.message.reply_text("Send a number.")
            return
        set_setting("threshold", int(text.strip()))
        await update.message.reply_text(f"Threshold set to {int(text.strip())}.")
    elif flow == "a_cd":
        if not text.strip().isdigit():
            await update.message.reply_text("Send a number.")
            return
        set_setting("cooldown", int(text.strip()))
        await update.message.reply_text(f"Cooldown set to {int(text.strip())}s.")
    elif flow == "a_broadcast":
        sent = 0
        for r in db("SELECT user_id FROM users WHERE joined_ok=1", (), "all"):
            try:
                await context.bot.send_message(r["user_id"], f"<b>@Fuctuals</b>\n\n{esc(text)}", parse_mode=ParseMode.HTML)
                sent += 1
            except TelegramError:
                pass
        audit(uid, "broadcast", f"sent={sent}")
        await update.message.reply_text(f"Broadcast sent to {sent} participants.")


# ============================== WINNER DRAW ==============================
def eligible_teams():
    out = []
    for t in db("SELECT * FROM teams WHERE status='approved'", (), "all"):
        if len(team_members(t["id"])) >= 4 and team_approved_memes(t["id"]) >= 1:
            out.append(t)
    return out


async def draw_confirm(update, context):
    teams = eligible_teams()
    if not teams:
        await send(update, f"{HEADER}\n\nNo eligible teams (need 4 members, approval and at least 1 approved meme).", kb([[btn('Back', 'admin')]]))
        return
    rows = [[btn(f"{esc(t['name'])} ({team_entries(t['id'])} chances)", f"wpick:{t['id']}")] for t in teams[:10]]
    rows.append([btn("Random (weighted)", "wrandom")])
    rows.append([btn("Back", "admin")])
    await send(update, f"{HEADER}\n\n<b>Draw Winner</b>\n\nPick a team manually, or draw weighted-random by chances.\n"
                       f"Eligible: <b>{len(teams)}</b>", kb(rows))


async def winner_cb(update, context):
    q = update.callback_query
    uid = q.from_user.id
    if not is_owner(uid):
        await q.answer("Owners only.", show_alert=True)
        return
    if db("SELECT 1 FROM winners", (), "one"):
        await q.answer("A winner was already recorded. Check /logs.", show_alert=True)
        return
    teams = eligible_teams()
    if not teams:
        await q.answer("No eligible teams.", show_alert=True)
        return
    if q.data == "wrandom":
        pool = []
        for t in teams:
            pool += [t] * team_entries(t["id"])
        chosen = random.choice(pool)
    else:
        tid = int(q.data.split(":")[1])
        chosen = next((t for t in teams if t["id"] == tid), None)
        if not chosen:
            await q.answer("Not eligible.", show_alert=True)
            return
    context.user_data["win_tid"] = chosen["id"]
    await q.answer()
    await send(update, f"{HEADER}\n\nConfirm winner: <b>{esc(chosen['name'])}</b> ({esc(chosen['channel'])})?\n\n"
               "This is permanent and will be announced publicly.",
               kb([[btn("Confirm and Announce", "wconfirm"), btn("Cancel", "admin")]]))


async def winner_confirm_cb(update, context):
    q = update.callback_query
    uid = q.from_user.id
    if not is_owner(uid):
        await q.answer("Owners only.", show_alert=True)
        return
    if db("SELECT 1 FROM winners", (), "one"):
        await q.answer("Winner already recorded.", show_alert=True)
        return
    tid = context.user_data.pop("win_tid", None)
    t = db("SELECT * FROM teams WHERE id=?", (tid,), "one") if tid else None
    if not t:
        await q.answer("Expired - draw again.", show_alert=True)
        return
    await q.answer()
    leader = db("SELECT * FROM users WHERE user_id=?", (t["leader_id"],), "one")
    lead_tag = ("@" + leader["username"]) if leader and leader["username"] else esc(t["leader_id"])
    memes, refs = team_approved_memes(tid), team_valid_referrals(tid)
    db("INSERT INTO winners(team_id,name,channel,leader,memes,referrals,created_at) VALUES(?,?,?,?,?,?,?)",
       (tid, t["name"], t["channel"], str(lead_tag), memes, refs, now()))
    audit(uid, "winner_drawn", f"team={t['name']}")
    announcement = (f"<b>@Fuctuals - GIVEAWAY WINNER</b>\n\n"
                    f"Team: <b>{esc(t['name'])}</b>\nChannel: {esc(t['channel'])}\nLeader: {esc(lead_tag)}\n"
                    f"Approved Memes: {memes}\nValid Referrals: {refs}\n\n"
                    f"Prize: <b>{esc(PRIZE)}</b>\n\nCongratulations to the winning team!\n\n"
                    "<i>Premium will be gifted manually by the owners.</i>")
    try:
        await context.bot.send_message(GROUP, announcement, parse_mode=ParseMode.HTML)
    except TelegramError as e:
        log.warning("winner announce failed: %s", e)
    for m in team_members(tid):
        try:
            await context.bot.send_message(m["user_id"], f"Your team <b>{esc(t['name'])}</b> won {esc(PRIZE)}. "
                                            "The owners will arrange your prize.", parse_mode=ParseMode.HTML)
        except TelegramError:
            pass
    await send(update, f"{HEADER}\n\nWinner announced: <b>{esc(t['name'])}</b>.", kb([[btn('Back', 'admin')]]))


# ============================== COMMANDS ==============================
async def cmd_help(update, context):
    await update.effective_message.reply_text(
        f"{HEADER}\n\n<b>Commands</b>\n/start . /help . /id\n"
        "Participants use the buttons from /start.\n\n"
        "<b>Admins:</b> /admin /pending /teams /stats\n"
        "<b>Owners:</b> /addadmin /removeadmin /admins /lock /startevent /pause /resume /end /broadcast /draw /winner /logs",
        parse_mode=ParseMode.HTML)


async def cmd_id(update, context):
    u = update.effective_user
    await update.effective_message.reply_text(f"Your ID: <code>{u.id}</code>", parse_mode=ParseMode.HTML)


async def cmd_admin(update, context):
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("Admins only.")
        return
    await admin_panel(update, context)


async def cmd_pending(update, context):
    if not is_admin(update.effective_user.id):
        return
    pt = db("SELECT COUNT(*) c FROM teams WHERE status='pending'", (), "one")["c"]
    pm = db("SELECT COUNT(*) c FROM submissions WHERE status='pending'", (), "one")["c"]
    await update.effective_message.reply_text(f"Pending - teams: {pt}, memes: {pm}. Open /admin to review.")


async def cmd_teams(update, context):
    if not is_admin(update.effective_user.id):
        return
    rows = db("SELECT * FROM teams ORDER BY id DESC LIMIT 20", (), "all")
    body = "\n".join(f"[{t['status']}] #{t['id']} {esc(t['name'])} ({len(team_members(t['id']))}/4)" for t in rows) or "None"
    await update.effective_message.reply_text(f"<b>Teams</b>\n{body}", parse_mode=ParseMode.HTML)


async def cmd_stats(update, context):
    if not is_admin(update.effective_user.id):
        return
    users = db("SELECT COUNT(*) c FROM users", (), "one")["c"]
    teams = db("SELECT COUNT(*) c FROM teams", (), "one")["c"]
    memes = db("SELECT COUNT(*) c FROM submissions WHERE status='approved'", (), "one")["c"]
    await update.effective_message.reply_text(f"Users {users} . Teams {teams} . Approved memes {memes}")


async def _owner_cmd(update, state, label, context):
    if not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("Owners only.")
        return False
    set_setting("event_state", state)
    audit(update.effective_user.id, "event_" + state)
    await update.effective_message.reply_text(f"Event {label}.")
    return True


async def cmd_startevent(update, context):
    if await _owner_cmd(update, "running", "started", context):
        set_setting("start_announced", "1")


async def cmd_pause(update, context):
    await _owner_cmd(update, "paused", "paused", context)


async def cmd_resume(update, context):
    await _owner_cmd(update, "running", "resumed", context)


async def cmd_end(update, context):
    await _owner_cmd(update, "ended", "ended", context)


async def cmd_lock(update, context):
    if not is_owner(update.effective_user.id):
        return
    set_setting("group_locked", "1")
    try:
        await context.bot.set_chat_permissions(GROUP, constants.ChatPermissions(can_send_messages=False))
        await update.effective_message.reply_text("Group locked.")
    except TelegramError as e:
        await update.effective_message.reply_text(f"Couldn't lock: {e} (make me a group admin).")


async def cmd_addadmin(update, context):
    if not is_owner(update.effective_user.id):
        return
    if context.args and context.args[0].isdigit():
        tid = int(context.args[0])
        db("INSERT OR IGNORE INTO admins(user_id,added_by,created_at) VALUES(?,?,?)", (tid, update.effective_user.id, now()))
        audit(update.effective_user.id, "admin_added", str(tid))
        await update.effective_message.reply_text(f"Added admin {tid}.")
    else:
        await update.effective_message.reply_text("Usage: /addadmin <numeric_id>")


async def cmd_removeadmin(update, context):
    if not is_owner(update.effective_user.id):
        return
    if context.args and context.args[0].isdigit():
        tid = int(context.args[0])
        if tid in OWNER_IDS:
            await update.effective_message.reply_text("Owners cannot be removed.")
            return
        db("DELETE FROM admins WHERE user_id=?", (tid,))
        audit(update.effective_user.id, "admin_removed", str(tid))
        await update.effective_message.reply_text(f"Removed admin {tid}.")
    else:
        await update.effective_message.reply_text("Usage: /removeadmin <numeric_id>")


async def cmd_admins(update, context):
    if not is_owner(update.effective_user.id):
        return
    rows = db("SELECT user_id FROM admins", (), "all")
    body = "\n".join([f"{o} (owner)" for o in OWNER_IDS] + [f"{r['user_id']}" for r in rows])
    await update.effective_message.reply_text("Admins:\n" + body)


async def cmd_broadcast(update, context):
    if not is_owner(update.effective_user.id):
        return
    if not context.args:
        await update.effective_message.reply_text("Usage: /broadcast <message>")
        return
    msg = update.effective_message.text.split(" ", 1)[1]
    sent = 0
    for r in db("SELECT user_id FROM users WHERE joined_ok=1", (), "all"):
        try:
            await context.bot.send_message(r["user_id"], f"<b>@Fuctuals</b>\n\n{esc(msg)}", parse_mode=ParseMode.HTML)
            sent += 1
        except TelegramError:
            pass
    await update.effective_message.reply_text(f"Sent to {sent}.")


async def cmd_draw(update, context):
    if not is_owner(update.effective_user.id):
        return
    await admin_panel(update, context)
    await update.effective_message.reply_text("Open Draw Winner in the panel above.")


async def cmd_winner(update, context):
    w = db("SELECT * FROM winners ORDER BY id DESC LIMIT 1", (), "one")
    if not w:
        await update.effective_message.reply_text("No winner drawn yet.")
        return
    await update.effective_message.reply_text(
        f"Winner: <b>{esc(w['name'])}</b> ({esc(w['channel'])})\nMemes {w['memes']} . Refs {w['referrals']}",
        parse_mode=ParseMode.HTML)


async def cmd_logs(update, context):
    if not is_owner(update.effective_user.id):
        return
    rows = db("SELECT * FROM audit ORDER BY id DESC LIMIT 25", (), "all")
    body = "\n".join(f"{r['actor_id']} {r['action']} {r['detail']}" for r in rows) or "No logs."
    await update.effective_message.reply_text(body[:4000])


# ============================== TEXT ROUTER ==============================
async def text_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_message or not update.effective_message.text:
        return
    flow = context.user_data.get("flow")
    text = update.effective_message.text
    if flow in ("reg_name", "reg_channel"):
        await reg_flow_text(update, context, text)
    elif flow == "join_code":
        await join_code_text(update, context, text)
    elif flow == "reject_reason":
        await reject_reason_text(update, context, text)
    elif flow in ("a_addadmin", "a_deladmin", "a_broadcast", "a_thr", "a_cd"):
        await admin_flow_text(update, context, text)


# ============================== EVENT AUTO-START JOB ==============================
async def event_watch(context: ContextTypes.DEFAULT_TYPE):
    if get_setting("event_state") != "idle" or get_setting("start_announced") == "1":
        return
    thr = int(get_setting("threshold", DEFAULT_THRESHOLD))
    cnt = await group_count(context)
    if cnt is not None and cnt >= thr:
        set_setting("event_state", "running")
        set_setting("start_announced", "1")
        audit(0, "event_auto_started", f"count={cnt}")
        try:
            await context.bot.send_message(GROUP, f"<b>The @Fuctuals Meme Event has begun.</b> ({cnt} members) "
                                            "Submit your memes through the bot.", parse_mode=ParseMode.HTML)
        except TelegramError:
            pass


# ============================== ERRORS ==============================
async def on_error(update, context):
    log.error("handler error: %s", context.error)


# ============================== MAIN ==============================
def main():
    if not BOT_TOKEN or ":" not in BOT_TOKEN:
        raise SystemExit("BOT_TOKEN is missing or invalid. Set the BOT_TOKEN environment variable.")
    if not OWNER_IDS:
        raise SystemExit("OWNER_IDS is empty. Set at least one numeric owner ID.")
    init_db()
    log.info("DB ready at %s | owners=%s", DB_PATH, OWNER_IDS)

    keep_alive()
    log.info("Flask keep-alive started on port %s", os.getenv("PORT", "10000"))

    app = Application.builder().token(BOT_TOKEN).build()

    # commands
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("admin", cmd_admin))
    app.add_handler(CommandHandler("pending", cmd_pending))
    app.add_handler(CommandHandler("teams", cmd_teams))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("lock", cmd_lock))
    app.add_handler(CommandHandler("startevent", cmd_startevent))
    app.add_handler(CommandHandler("pause", cmd_pause))
    app.add_handler(CommandHandler("resume", cmd_resume))
    app.add_handler(CommandHandler("end", cmd_end))
    app.add_handler(CommandHandler("addadmin", cmd_addadmin))
    app.add_handler(CommandHandler("removeadmin", cmd_removeadmin))
    app.add_handler(CommandHandler("admins", cmd_admins))
    app.add_handler(CommandHandler("broadcast", cmd_broadcast))
    app.add_handler(CommandHandler("draw", cmd_draw))
    app.add_handler(CommandHandler("winner", cmd_winner))
    app.add_handler(CommandHandler("logs", cmd_logs))

    # callbacks
    app.add_handler(CallbackQueryHandler(verify_cb, pattern=r"^verify$"))
    app.add_handler(CallbackQueryHandler(admin_cb, pattern=r"^a_"))
    app.add_handler(CallbackQueryHandler(team_review_cb, pattern=r"^(tapprove|treject):"))
    app.add_handler(CallbackQueryHandler(meme_review_cb, pattern=r"^(mok|mno):"))
    app.add_handler(CallbackQueryHandler(manage_members_cb, pattern=r"^tmanage:"))
    app.add_handler(CallbackQueryHandler(kick_member_cb, pattern=r"^tkick:"))
    app.add_handler(CallbackQueryHandler(winner_cb, pattern=r"^(wpick:|wrandom$)"))
    app.add_handler(CallbackQueryHandler(winner_confirm_cb, pattern=r"^wconfirm$"))
    app.add_handler(CallbackQueryHandler(menu_cb, pattern=r"^(menu|reg|jointeam|myteam|submit|mysubs|lb|reflink|refstats|rules|status|admin)$"))

    # messages
    app.add_handler(MessageHandler(filters.PHOTO & filters.ChatType.PRIVATE, photo_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, text_router))

    app.add_error_handler(on_error)

    if app.job_queue:
        app.job_queue.run_repeating(event_watch, interval=60, first=20)

    log.info("Bot starting (polling)...")
    app.run_polling(drop_pending_updates=True, allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
