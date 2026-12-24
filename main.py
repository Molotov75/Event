#!/usr/bin/env python3
"""
Instagram Username Claimer — Telegram Bot Interface
Token  : 9232476898:AAGA8CpU9WP_4aTyno3dgOGHQHqgLRWIZdc
Admin  : 8404630327
stdlib only — no pip required
"""
import asyncio, base64, html, json, os, random, re, secrets, string, time, urllib.parse, uuid
from flask import Flask
from threading import Thread

#only for the web
app_web = Flask(__name__)

@app_web.route("/")
def home():
    return "write whatever u want or create a web page❗️😼", 200

@app_web.route("/health")
def health():
    return "OK", 200

def run():
    app_web.run(host="0.0.0.0", port=10000)

def keep_alive():
    server = Thread(target=run, daemon=True)
    server.start()
from datetime import datetime, timedelta
import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ChatMember
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ContextTypes, filters,
)
import json, time, random, threading, logging, sys, string
import urllib.request, urllib.error, urllib.parse
from typing import Optional

# ── CONFIG ────────────────────────────────────────────────────────────────────

BOT_TOKEN = "9227268551:AAG0-BfriDAO_XHMnR6xOSu3w2eE0LG4FAE"
ADMIN_ID  = 6144217957
API       = f"https://api.telegram.org/bot{BOT_TOKEN}"
TIMEOUT   = 30

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s  %(levelname)-7s  %(message)s")
log = logging.getLogger("igbot")

# ── STATE ─────────────────────────────────────────────────────────────────────

# uid -> {"sessionid":..., "csrftoken":..., "ds_user_id":...}
USER_SESSIONS: dict[int, list[dict]] = {}

# uid -> active claimer thread info
ACTIVE_JOBS: dict[int, dict] = {}
# {"target": str, "stop": threading.Event, "thread": Thread,
#  "stats": dict, "chat_id": int}

# ── TELEGRAM HELPERS ──────────────────────────────────────────────────────────

def tg(method: str, **params) -> Optional[dict]:
    data = json.dumps(params).encode()
    req  = urllib.request.Request(
        f"{API}/{method}", data=data,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT + 5) as r:
            return json.loads(r.read())
    except Exception as e:
        log.warning(f"tg/{method}: {e}")
    return None


def send(chat_id: int, text: str, **extra):
    return tg("sendMessage", chat_id=chat_id, text=text,
               parse_mode="HTML", **extra)


def reply(msg: dict, text: str, **extra):
    return send(msg["chat"]["id"], text,
                reply_to_message_id=msg["message_id"], **extra)


def edit(chat_id: int, mid: int, text: str):
    tg("editMessageText", chat_id=chat_id, message_id=mid,
       text=text, parse_mode="HTML")


def is_admin(msg: dict) -> bool:
    return msg.get("from", {}).get("id") == ADMIN_ID


# ── INSTAGRAM HELPERS ─────────────────────────────────────────────────────────

IG_BASE    = "https://www.instagram.com"
CHECK_URL  = f"{IG_BASE}/api/v1/users/check_username/"
EDIT_URL   = f"{IG_BASE}/api/v1/accounts/edit/"

IG_HEADERS = {
    "User-Agent":           "Instagram 319.0.0.33.109 Android",
    "Accept":               "*/*",
    "Accept-Language":      "en-US,en;q=0.9",
    "X-IG-App-ID":          "936619743392459",
    "X-IG-Capabilities":    "3brTvw==",
    "X-IG-Connection-Type": "WIFI",
    "Content-Type":         "application/x-www-form-urlencoded; charset=UTF-8",
}


def _rand_did() -> str:
    return "-".join(
        "".join(random.choices("0123456789ABCDEF", k=n))
        for n in [8, 4, 4, 4, 12]
    )


def ig_check(session: dict, username: str) -> str:
    """Returns: available | taken | checkpoint | ratelimit | error"""
    csrf = session["csrftoken"]
    cookies = {
        "sessionid":  session["sessionid"],
        "csrftoken":  csrf,
        "ds_user_id": session["ds_user_id"],
        "ig_did":     _rand_did(),
    }
    headers = {**IG_HEADERS, "X-CSRFToken": csrf}
    cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
    headers["Cookie"] = cookie_str
    data = f"username={username}&_csrftoken={csrf}".encode()

    req = urllib.request.Request(CHECK_URL, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read())
            if body.get("available"):
                return "available"
            err = str(body.get("error", "")).lower()
            if "checkpoint" in err:
                return "checkpoint"
            return "taken"
    except urllib.error.HTTPError as e:
        if e.code == 429:
            return "ratelimit"
        loc = e.headers.get("Location", "")
        if "challenge" in loc or "checkpoint" in loc:
            return "checkpoint"
        return "error"
    except Exception:
        return "error"


def ig_claim(session: dict, username: str) -> bool:
    csrf = session["csrftoken"]
    cookies = {
        "sessionid":  session["sessionid"],
        "csrftoken":  csrf,
        "ds_user_id": session["ds_user_id"],
        "ig_did":     _rand_did(),
    }
    headers = {**IG_HEADERS, "X-CSRFToken": csrf}
    headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    data = f"username={username}&_csrftoken={csrf}&_uuid={_rand_did()}".encode()
    req  = urllib.request.Request(EDIT_URL, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            body = json.loads(r.read())
            return body.get("status") == "ok"
    except Exception:
        return False


# ── CLAIMER THREAD ────────────────────────────────────────────────────────────

def claimer_thread(uid: int, target: str, sessions: list[dict],
                   stop_evt: threading.Event, chat_id: int):
    stats = {"attempts": 0, "taken": 0, "errors": 0,
             "checkpoints": 0, "ratelimits": 0, "start": time.time()}
    ACTIVE_JOBS[uid]["stats"] = stats

    # Resolve any pending csrf tokens before starting
    for s in sessions:
        if s.get("csrftoken") == "FETCH":
            resolve_csrf(s)

    # Send status message we'll keep editing
    r = send(chat_id,
             f"⚡ <b>Claimer started</b>\n"
             f"🎯 Target: <code>@{target}</code>\n"
             f"🔑 Sessions: {len(sessions)}\n\n"
             f"⏳ Running...")
    status_mid = r["result"]["message_id"] if r and r.get("ok") else None

    session_pool = list(sessions)
    cool: dict[int, float] = {}   # index -> resume time
    last_edit = time.time()

    def pick_session():
        now = time.time()
        hot = [i for i, _ in enumerate(session_pool)
               if cool.get(i, 0) <= now]
        return random.choice(hot) if hot else None

    while not stop_evt.is_set():
        idx = pick_session()
        if idx is None:
            time.sleep(0.5)
            continue

        sess   = session_pool[idx]
        result = ig_check(sess, target)
        stats["attempts"] += 1

        if result == "available":
            # Try to claim
            claimed = ig_claim(sess, target)
            msg_txt = (
                f"✅ <b>AVAILABLE!</b>\n"
                f"🎯 @{target}\n"
                f"🔄 Attempts: {stats['attempts']}\n"
                f"⏱ Time: {int(time.time()-stats['start'])}s\n\n"
            )
            if claimed:
                msg_txt += f"🏆 <b>CLAIMED!</b> Account swapped to @{target}"
            else:
                msg_txt += "⚠️ Available but rename failed — try manually."

            if status_mid:
                edit(chat_id, status_mid, msg_txt)
            else:
                send(chat_id, msg_txt)

            # Also alert admin if different user
            if uid != ADMIN_ID:
                send(ADMIN_ID,
                     f"🔔 User <code>{uid}</code> {'claimed' if claimed else 'found'} @{target}")
            break

        elif result == "ratelimit":
            stats["ratelimits"] += 1
            cool[idx] = time.time() + 3.0

        elif result == "checkpoint":
            stats["checkpoints"] += 1
            cool[idx] = time.time() + 30.0

        elif result == "taken":
            stats["taken"] += 1

        else:
            stats["errors"] += 1
            cool[idx] = time.time() + 1.0

        # Update status message every 3s
        if status_mid and time.time() - last_edit > 3:
            elapsed = int(time.time() - stats["start"])
            rps     = stats["attempts"] / max(elapsed, 1)
            edit(chat_id, status_mid,
                 f"⚡ <b>Claimer running</b>\n"
                 f"🎯 Target : <code>@{target}</code>\n"
                 f"🔑 Sessions: {len(sessions)}\n\n"
                 f"📊 Attempts : <b>{stats['attempts']}</b>\n"
                 f"⚡ Speed    : <b>{rps:.1f} r/s</b>\n"
                 f"⏱ Elapsed  : {elapsed}s\n"
                 f"🚫 Taken   : {stats['taken']}\n"
                 f"🔒 Checkpoint: {stats['checkpoints']}\n"
                 f"🔄 Ratelimit : {stats['ratelimits']}")
            last_edit = time.time()

        time.sleep(0.05)   # ~20 req/s per session; scale with more sessions

    else:
        # Stopped manually
        elapsed = int(time.time() - stats["start"])
        txt = (f"🛑 <b>Claimer stopped</b>\n"
               f"🎯 @{target}\n"
               f"📊 Attempts: {stats['attempts']}\n"
               f"⏱ Elapsed : {elapsed}s")
        if status_mid:
            edit(chat_id, status_mid, txt)
        else:
            send(chat_id, txt)

    ACTIVE_JOBS.pop(uid, None)


# ── COMMAND HANDLERS ──────────────────────────────────────────────────────────

COMMANDS: dict = {}

def cmd(*names):
    def wrap(fn):
        for n in names:
            COMMANDS[n.lstrip("/")] = fn
        return fn
    return wrap


@cmd("start")
def on_start(msg: dict, args: str):
    send(msg["chat"]["id"],
         "🕵️ <b>Instagram Username Claimer Bot</b>\n\n"
         "Commands:\n"
         "/addsession — add an IG session cookie\n"
         "/sessions — list your sessions\n"
         "/clearsessions — remove all sessions\n"
         "/claim &lt;username&gt; — start claiming\n"
         "/stop — stop active claimer\n"
         "/status — current job status\n"
         "/help — this list")


@cmd("help")
def on_help(msg: dict, args: str):
    on_start(msg, args)


@cmd("addsession")
def on_addsession(msg: dict, args: str):
    uid = msg["from"]["id"]
    send(msg["chat"]["id"],
         "📲 <b>Send your Instagram session ID</b>\n\n"
         "Just paste your raw <code>sessionid</code> cookie value.\n\n"
         "Example:\n"
         "<code>70371224617%3ABNcN2ieitO7kVD%3A14%3AAYlQ...</code>\n\n"
         "Get it from:\n"
         "Chrome → F12 → Application → Cookies → instagram.com → <b>sessionid</b>")
    ACTIVE_JOBS.setdefault(uid, {})["awaiting_session"] = True


@cmd("sessions")
def on_sessions(msg: dict, args: str):
    uid  = msg["from"]["id"]
    sess = USER_SESSIONS.get(uid, [])
    if not sess:
        reply(msg, "No sessions added yet. Use /addsession")
        return
    lines = [f"🔑 <b>{len(sess)} session(s)</b>\n"]
    for i, s in enumerate(sess, 1):
        lines.append(f"{i}. uid=<code>{s['ds_user_id']}</code>")
    reply(msg, "\n".join(lines))


@cmd("clearsessions")
def on_clear(msg: dict, args: str):
    uid = msg["from"]["id"]
    USER_SESSIONS.pop(uid, None)
    reply(msg, "✅ All sessions cleared.")


@cmd("claim")
def on_claim(msg: dict, args: str):
    uid     = msg["from"]["id"]
    chat_id = msg["chat"]["id"]
    target  = args.strip().lstrip("@").lower()

    if not target:
        reply(msg, "Usage: /claim &lt;username&gt;"); return

    if uid in ACTIVE_JOBS and "thread" in ACTIVE_JOBS[uid]:
        t = ACTIVE_JOBS[uid]["thread"]
        if t.is_alive():
            reply(msg, "⚠️ A claimer is already running. /stop it first."); return

    sessions = USER_SESSIONS.get(uid, [])
    if not sessions:
        reply(msg,
              "❌ No sessions added.\n"
              "Use /addsession first."); return

    stop_evt = threading.Event()
    t = threading.Thread(
        target=claimer_thread,
        args=(uid, target, sessions, stop_evt, chat_id),
        daemon=True,
    )
    ACTIVE_JOBS[uid] = {
        "target": target, "stop": stop_evt,
        "thread": t, "chat_id": chat_id,
    }
    t.start()


@cmd("stop")
def on_stop(msg: dict, args: str):
    uid = msg["from"]["id"]
    job = ACTIVE_JOBS.get(uid)
    if not job or not job.get("thread") or not job["thread"].is_alive():
        reply(msg, "No active claimer running."); return
    job["stop"].set()
    reply(msg, "🛑 Stop signal sent — claimer winding down...")


@cmd("status")
def on_status(msg: dict, args: str):
    uid = msg["from"]["id"]
    job = ACTIVE_JOBS.get(uid)
    if not job or not job.get("thread") or not job["thread"].is_alive():
        reply(msg, "No active claimer."); return
    s       = job.get("stats", {})
    elapsed = int(time.time() - s.get("start", time.time()))
    rps     = s.get("attempts", 0) / max(elapsed, 1)
    reply(msg,
          f"⚡ <b>Active Job</b>\n"
          f"🎯 Target  : @{job['target']}\n"
          f"📊 Attempts: {s.get('attempts',0)}\n"
          f"⚡ Speed   : {rps:.1f} r/s\n"
          f"⏱ Elapsed : {elapsed}s\n"
          f"🔒 Checkpoints: {s.get('checkpoints',0)}\n"
          f"🔄 Ratelimits : {s.get('ratelimits',0)}")


# Admin
@cmd("broadcast")
def on_broadcast(msg: dict, args: str):
    if not is_admin(msg):
        reply(msg, "⛔ Admin only."); return
    # FILL: track all user chat_ids if needed
    reply(msg, "Broadcast not wired to user list in this build.")


# ── SESSION INPUT HANDLER ─────────────────────────────────────────────────────

def try_parse_session(text: str) -> Optional[dict]:
    """
    Accept any of:
      1. Raw sessionid cookie value (URL-encoded or plain)
         e.g. 70371224617%3ABNcN2ieitO7kVD%3A14%3AAYlQ...
      2. Full key=value format: sessionid=X csrftoken=Y ds_user_id=Z
      3. Cookie header string: sessionid=X; csrftoken=Y; ds_user_id=Z
    """
    text = text.strip()

    # Decode URL encoding first
    decoded = urllib.parse.unquote(text)

    # Format 2 & 3: contains explicit key=value pairs
    if "sessionid=" in decoded or "csrftoken=" in decoded:
        parts = {}
        # split on space or semicolon
        for token in decoded.replace(";", " ").split():
            if "=" in token:
                k, _, v = token.partition("=")
                parts[k.strip()] = v.strip()
        required = {"sessionid", "csrftoken", "ds_user_id"}
        if required.issubset(parts):
            return {k: parts[k] for k in required}

    # Format 1: raw sessionid value only
    # sessionid encodes uid:token:checksum — extract uid from it
    raw_sid = decoded  # already unquoted
    # Try to extract ds_user_id from the sessionid itself
    # Pattern: <digits>:<rest>
    uid_part = raw_sid.split(":")[0] if ":" in raw_sid else ""

    if uid_part.isdigit() and len(raw_sid) > 20:
        # We have sessionid + embedded uid; csrftoken will be fetched live
        # Use a placeholder csrftoken — bot will grab real one on first request
        return {
            "sessionid":   raw_sid,
            "csrftoken":   "FETCH",   # resolved at first IG request
            "ds_user_id":  uid_part,
        }

    return None


def resolve_csrf(session: dict) -> bool:
    """If csrftoken is placeholder, fetch it via IG homepage."""
    if session.get("csrftoken") != "FETCH":
        return True
    cookies = {
        "sessionid":  session["sessionid"],
        "ds_user_id": session["ds_user_id"],
    }
    cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
    req = urllib.request.Request(
        "https://www.instagram.com/",
        headers={
            "User-Agent": "Instagram 319.0.0.33.109 Android",
            "Cookie": cookie_str,
        }
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            set_cookie = r.headers.get("Set-Cookie", "")
            # Extract csrftoken from Set-Cookie header
            for part in set_cookie.split(";"):
                part = part.strip()
                if part.startswith("csrftoken="):
                    session["csrftoken"] = part.split("=", 1)[1]
                    return True
            # Fallback: parse from response body
            body = r.read().decode(errors="ignore")
            idx  = body.find('"csrf_token":"')
            if idx != -1:
                csrf = body[idx+14:idx+14+32].split('"')[0]
                session["csrftoken"] = csrf
                return True
    except Exception as e:
        log.warning(f"resolve_csrf: {e}")
    return False


# ── MESSAGE HANDLER ───────────────────────────────────────────────────────────

MSG_COUNT = 0

def handle_message(msg: dict):
    global MSG_COUNT
    MSG_COUNT += 1

    uid  = msg.get("from", {}).get("id")
    text = msg.get("text", "")
    if not text:
        return

    # Check if user is in session-input mode
    job = ACTIVE_JOBS.get(uid, {})
    if job.get("awaiting_session"):
        sess = try_parse_session(text)
        if sess:
            # Resolve csrftoken if only sessionid was given
            resolving_msg = reply(msg, "⏳ Validating session...")
            ok = resolve_csrf(sess)
            if not ok:
                if resolving_msg and resolving_msg.get("ok"):
                    edit(msg["chat"]["id"],
                         resolving_msg["result"]["message_id"],
                         "⚠️ Session added but couldn't auto-fetch csrftoken.\n"
                         "It will retry on first claim attempt.")
            USER_SESSIONS.setdefault(uid, []).append(sess)
            ACTIVE_JOBS[uid]["awaiting_session"] = False
            count = len(USER_SESSIONS[uid])
            csrf_status = "✅ csrf resolved" if sess["csrftoken"] != "FETCH" else "⚠️ csrf pending"
            if resolving_msg and resolving_msg.get("ok"):
                edit(msg["chat"]["id"],
                     resolving_msg["result"]["message_id"],
                     f"✅ <b>Session added!</b> ({count} total)\n\n"
                     f"👤 UID : <code>{sess['ds_user_id']}</code>\n"
                     f"🔐 CSRF: {csrf_status}\n\n"
                     f"Use /claim &lt;username&gt; to start.")
        else:
            reply(msg,
                  "❌ Couldn't read that session.\n\n"
                  "Just paste the raw <b>sessionid</b> value from Instagram cookies.\n"
                  "Example:\n<code>70371224617%3ABNcN2ie...</code>")
        return

    if text.startswith("/"):
        parts   = text[1:].split(None, 1)
        command = parts[0].split("@")[0].lower()
        args    = parts[1] if len(parts) > 1 else ""
        handler = COMMANDS.get(command)
        if handler:
            try:
                handler(msg, args)
            except Exception as e:
                log.error(f"/{command}: {e}", exc_info=True)
                reply(msg, "⚠️ Error. Try again.")
        else:
            reply(msg, f"Unknown command. /help for the list.")
    else:
        reply(msg, "Use /help to see available commands.")


def handle_update(update: dict):
    if "message" in update:
        handle_message(update["message"])


# ── POLL ──────────────────────────────────────────────────────────────────────

def poll():
    offset = 0
    log.info("IG Claimer Bot started…")
    send(ADMIN_ID, "🟢 <b>IG Claimer Bot online</b>")

    while True:
        try:
            result = tg("getUpdates", offset=offset, timeout=TIMEOUT)
            if not result or not result.get("ok"):
                time.sleep(2); continue
            for update in result.get("result", []):
                offset = update["update_id"] + 1
                threading.Thread(target=handle_update,
                                 args=(update,), daemon=True).start()
        except KeyboardInterrupt:
            send(ADMIN_ID, "🔴 <b>IG Claimer Bot stopped</b>")
            sys.exit(0)
        except Exception as e:
            log.error(f"Poll: {e}", exc_info=True)
            time.sleep(3)


if __name__ == "__main__":
    me = tg("getMe")
    if not me or not me.get("ok"):
        log.error("Bad token."); sys.exit(1)
    log.info(f"@{me['result'].get('username','?')}")
    poll()
