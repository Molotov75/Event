#!/usr/bin/env python3
# ╔══════════════════════════════════════════════════════════════╗
# ║          LAZ SWAP — Premium Instagram Username Swapper       ║
# ║                  POWERED BY @recoveredz                      ║
# ╚══════════════════════════════════════════════════════════════╝
# pip install python-telegram-bot requests flask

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

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CONFIG
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
BOT_TOKEN    = "9227268551:AAG0-BfriDAO_XHMnR6xOSu3w2eE0LG4FAE"
BOT_USERNAME = "@bloodhoundesclaimerbot"               # set your bot @username here (no @)
ADMIN_IDS    = [8404630327,8881258136,6144217957,9227268551]
CHANNEL      = "@Fuctuals"
CHANNEL_LINK = "https://t.me/Fuctuals"
DATA_FILE    = "laz_swap_data.json"
NEW_DB_FILE  = "laz_premium.json"        # separate file for new features
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# PREMIUM CUSTOM EMOJI HELPER
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def ce(emoji_id: str, fallback: str) -> str:
    """Return Telegram HTML custom emoji tag for message bodies (parse_mode='HTML').
    Premium users see the custom animated emoji; others see the unicode fallback."""
    return f'<tg-emoji emoji-id="{emoji_id}">{fallback}</tg-emoji>'

def cb(emoji_id: str, fallback: str) -> str:
    """Return plain unicode fallback for use in InlineKeyboardButton labels.
    Buttons do NOT support HTML parse_mode so tg-emoji tags would show as raw text."""
    return fallback

# ── PREMIUM THEME ─────────────────────────────────
D     = "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬"
D2    = "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄"
DS    = "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# Premium custom emoji palette — HTML message bodies (parse_mode='HTML')
E_BRAND  = ce("5463258057607760727",  "🩸")
E_STAR   = ce("6294109327716258638",  "🌟")
E_FIRE   = ce("5929393980683848892",  "🚀")
E_USERS  = ce("5870994129244131212",  "👥")
E_BOT    = ce("5870772616305839506",  "🤖")
E_SWAP   = ce("5870930636742595124",  "🔄")
E_SESS   = ce("5870531058755178453",  "💠")
E_STATS  = ce("5870815548798931404",  "📊")
E_SKULL  = ce("5109467556893165131",  "💀")
E_ROCKET = ce("6170163662544707658",  "🚀")
E_DEAD   = ce("5258332798409783582",  "💀")
E_HEART  = ce("5256131095094652290",  "❤️")
E_BLAZE  = ce("4958642964181025908",  "🔥")
E_BOLT   = ce("4958617898751886363",  "⚡️")
E_MAGIC  = ce("4956222745814762495",  "🔮")
E_SHIELD = ce("4958479549265347295",  "🛡")
E_EYE    = ce("4958624886663678191",  "👁")
E_CROWN  = ce("4956606007221421405",  "👑")
E_COMET  = ce("4958728373900674046",  "☄️")
E_WARN   = ce("4958900559139570572",  "⚠️")
E_CFG    = ce("4958808208752772190",  "⚙️")
E_GEN    = ce("4958937938239947673",  "⚗️")
E_SET    = ce("4956420911310832630",  "⚙️")
E_SNIPE  = ce("4956420859771225351",  "🎯")
E_CLAIM  = ce("4956761150030087025",  "🎯")
E_LOAD   = ce("4958534696645428119",  "⏳")
E_AUDIT  = ce("4958845510543737828",  "📋")
E_REF    = ce("4956611513369494230",  "🤝")

# Button-safe variants (plain unicode — for InlineKeyboardButton labels only)
B_BRAND  = cb("5463258057607760727",  "🩸")
B_STAR   = cb("6294109327716258638",  "🌟")
B_FIRE   = cb("5929393980683848892",  "🚀")
B_USERS  = cb("5870994129244131212",  "👥")
B_BOT    = cb("5870772616305839506",  "🤖")
B_SWAP   = cb("5870930636742595124",  "🔄")
B_SESS   = cb("5870531058755178453",  "💠")
B_STATS  = cb("5870815548798931404",  "📊")
B_SKULL  = cb("5109467556893165131",  "💀")
B_ROCKET = cb("6170163662544707658",  "🚀")
B_DEAD   = cb("5258332798409783582",  "💀")
B_HEART  = cb("5256131095094652290",  "❤️")
B_BLAZE  = cb("4958642964181025908",  "🔥")
B_BOLT   = cb("4958617898751886363",  "⚡️")
B_MAGIC  = cb("4956222745814762495",  "🔮")
B_SHIELD = cb("4958479549265347295",  "🛡")
B_EYE    = cb("4958624886663678191",  "👁")
B_CROWN  = cb("4956606007221421405",  "👑")
B_COMET  = cb("4958728373900674046",  "☄️")
B_WARN   = cb("4958900559139570572",  "⚠️")
B_CFG    = cb("4958808208752772190",  "⚙️")
B_GEN    = cb("4958937938239947673",  "⚗️")
B_SET    = cb("4956420911310832630",  "⚙️")
B_SNIPE  = cb("4956420859771225351",  "🎯")
B_CLAIM  = cb("4956761150030087025",  "🎯")
B_LOAD   = cb("4958534696645428119",  "⏳")
B_AUDIT  = cb("4958845510543737828",  "📋")
B_REF    = cb("4956611513369494230",  "🤝")

# Supplementary emojis — reuse premium IDs for consistent premium feel in message bodies
E_OK     = ce("5870930636742595124",  "✅")   # swap icon → checkmark feel
E_ERR    = ce("5109467556893165131",  "❌")   # skull → error
E_LOCK   = ce("4958479549265347295",  "🔐")   # shield → lock
E_PROXY  = ce("5870531058755178453",  "🌐")   # sess icon → proxy
E_ADMIN  = ce("4956606007221421405",  "👑")   # crown
E_KEY    = ce("4956606007221421405",  "🔑")   # crown → key
E_TIME   = ce("4958534696645428119",  "⏰")   # load/hourglass → time
E_USER   = ce("5870994129244131212",  "👤")   # users
E_DOT    = "•"
E_INFO   = ce("5870815548798931404",  "ℹ️")   # stats → info
E_REDEEM = ce("4956761150030087025",  "🎟️")   # claim → redeem
E_DASH   = ce("5870815548798931404",  "🗂️")   # stats → dashboard
E_REVOKE = ce("5109467556893165131",  "🚫")   # skull → revoke
E_ACTIVE = ce("5870930636742595124",  "🟢")   # swap → active
E_COIN   = ce("4956606007221421405",  "💎")   # crown → coin
E_SEARCH = ce("4956420859771225351",  "🔍")   # snipe → search
E_EXPORT = ce("5870815548798931404",  "📤")   # stats → export
E_REW    = ce("6294109327716258638",  "🏆")   # star → reward
E_GIFT   = ce("4958728373900674046",  "🎁")   # comet → gift
E_CLOCK  = ce("4958534696645428119",  "🕐")   # load → clock
E_TRASH  = ce("5109467556893165131",  "🗑️")   # skull → trash
E_EDIT   = ce("4958937938239947673",  "✏️")   # gen/alembic → edit
E_CHAIN  = ce("4958617898751886363",  "⛓️")   # bolt → chain
E_HOOK   = ce("4956420859771225351",  "🪝")   # snipe → hook

# Button-safe supplementary variants
B_OK     = "✅"
B_ERR    = "❌"
B_LOCK   = "🔐"
B_PROXY  = "🌐"
B_ADMIN  = "👑"
B_KEY    = "🔑"
B_TIME   = "⏰"
B_USER   = "👤"
B_INFO   = "ℹ️"
B_REDEEM = "🎟️"
B_DASH   = "🗂️"
B_REVOKE = "🚫"
B_ACTIVE = "🟢"
B_COIN   = "💎"
B_SEARCH = "🔍"
B_EXPORT = "📤"
B_REW    = "🏆"
B_GIFT   = "🎁"
B_CLOCK  = "🕐"
B_TRASH  = "🗑️"
B_EDIT   = "✏️"
B_CHAIN  = "⛓️"
B_HOOK   = "🪝"

BRAND = "LAZ SWAP"
CREDIT = "POWERED BY @recoveredz"

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# IG ENGINE — UNCHANGED FROM ORIGINAL
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
IG_API = "https://i.instagram.com/api/v1"
IG_WEB = "https://www.instagram.com"
_IG_UA = (
    "Instagram 319.0.0.34.109 Android "
    "(31/12; 420dpi; 1080x2280; Google/google; Pixel 4; flame; flame; en_US; 562026914)"
)
_WEB_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)

def _parse_sid(raw):
    sid = urllib.parse.unquote(raw.strip().lstrip("sessionid=").strip())
    m = re.fullmatch(r"([1-9][0-9]{3,}):(.{20,})", sid)
    if not m:
        return None, None, "Format: <code>USERID:TOKEN</code> (e.g. <code>12345678:AbCdEf...</code>)"
    return sid, m.group(1), None

def _bearer(sid, uid_str):
    tok = base64.b64encode(json.dumps(
        {"ds_user_id": uid_str, "sessionid": sid, "should_use_header_over_cookies": True},
        separators=(",", ":")
    ).encode()).decode()
    return "IGT:2:" + tok

def _hdrs(sid, uid_str):
    return {
        "Authorization":        "Bearer " + _bearer(sid, uid_str),
        "Cookie":               f"sessionid={sid}; ds_user_id={uid_str}",
        "IG-INTENDED-USER-ID":  uid_str,
        "X-IG-App-ID":          "567067343352427",
        "X-IG-Capabilities":    "3brTvwE=",
        "X-IG-Connection-Type": "WIFI",
        "X-Auth-Type":          "instagram",
        "User-Agent":           _IG_UA,
        "Accept":               "<b>/</b>",
        "Accept-Encoding":      "gzip, deflate",
        "Accept-Language":      "en-US",
        "Content-Type":         "application/x-www-form-urlencoded; charset=UTF-8",
    }

def ig_verify(sid_raw, proxy=None):
    sid, uid_str, err = _parse_sid(sid_raw)
    if err: return None
    px = {"http": proxy, "https": proxy} if proxy else {}
    s = requests.Session()
    s.headers.update(_hdrs(sid, uid_str))
    if px: s.proxies = px
    try:
        r = s.get(f"{IG_API}/accounts/current_user/?edit=true", timeout=15)
        if r.status_code == 200:
            u = r.json().get("user", {})
            if u.get("pk"):
                return {
                    "username":  u.get("username", ""),
                    "full_name": u.get("full_name", ""),
                    "pk":        str(u.get("pk", "")),
                    "followers": u.get("follower_count", 0),
                    "posts":     u.get("media_count", 0),
                    "private":   u.get("is_private", False),
                    "sid":       sid,
                    "uid_str":   uid_str,
                }
    except Exception: pass
    return None

def ig_csrf(sid, uid_str, proxy=None):
    px = {"http": proxy, "https": proxy} if proxy else {}
    s  = requests.Session()
    s.headers.update(_hdrs(sid, uid_str))
    s.cookies.set("sessionid",  sid,     domain=".instagram.com")
    s.cookies.set("ds_user_id", uid_str, domain=".instagram.com")
    if px:
        s.proxies = px
    try:
        r    = s.get(f"{IG_API}/accounts/current_user/?edit=true", timeout=15, allow_redirects=False)
        csrf = ""
        try:
            body = r.json()
            csrf = (body.get("user") or {}).get("csrf_token", "")
        except Exception:
            pass
        if not csrf:
            csrf = s.cookies.get("csrftoken", "") or r.cookies.get("csrftoken", "")
        if not csrf:
            m = re.search(r'"csrf_token"\s<b>:\s</b>"([^"]+)"', r.text)
            csrf = m.group(1) if m else ""
        if csrf:
            return csrf
    except Exception:
        pass
    try:
        r2 = s.get(
            f"{IG_WEB}/",
            headers={"User-Agent": _WEB_UA, "Accept": "text/html,application/xhtml+xml"},
            timeout=14,
            allow_redirects=True,
        )
        csrf = s.cookies.get("csrftoken", "") or r2.cookies.get("csrftoken", "")
        if csrf:
            return csrf
    except Exception:
        pass
    return ""

def ig_change_username(sid, uid_str, csrf, new_username, full_name="", proxy=None):
    px   = {"http": proxy, "https": proxy} if proxy else {}
    un   = new_username.lstrip("@").strip()
    s    = requests.Session()
    s.headers.update({
        "User-Agent":           _WEB_UA,
        "X-IG-App-ID":          "936619743392459",
        "X-IG-WWW-Claim":       "0",
        "X-CSRFToken":          csrf,
        "X-Requested-With":     "XMLHttpRequest",
        "X-Instagram-AJAX":     "1",
        "Content-Type":         "application/x-www-form-urlencoded",
        "Accept":               "<b>/</b>",
        "Accept-Language":      "en-US,en;q=0.9",
        "Accept-Encoding":      "gzip, deflate, br",
        "Origin":               IG_WEB,
        "Referer":              f"{IG_WEB}/accounts/edit/",
        "Sec-Fetch-Dest":       "empty",
        "Sec-Fetch-Mode":       "cors",
        "Sec-Fetch-Site":       "same-origin",
    })
    s.cookies.set("sessionid",  sid,     domain=".instagram.com")
    s.cookies.set("ds_user_id", uid_str, domain=".instagram.com")
    s.cookies.set("csrftoken",  csrf,    domain=".instagram.com")
    if px:
        s.proxies = px
    payload = {
        "first_name":       full_name or "",
        "email":            "",
        "username":         un,
        "phone_number":     "",
        "biography":        "",
        "external_url":     "",
        "chaining_enabled": "on",
        "_csrftoken":       csrf,
        "_uuid":            str(uuid.uuid4()),
    }
    try:
        r = s.post(
            f"{IG_WEB}/api/v1/web/accounts/edit/",
            data=payload,
            timeout=22,
            allow_redirects=False,
        )
        if r.status_code in (200, 201):
            try:
                body = r.json()
            except Exception:
                return False, f"Non-JSON 200 response: {r.text[:120]}"
            if body.get("status") == "ok":
                got = (body.get("user") or {}).get("username", un)
                return True, got
            ig_msg = body.get("message") or body.get("errors") or body
            return False, f"IG rejected: {ig_msg}"
        try:
            err_body = r.json()
            ig_msg   = err_body.get("message") or err_body.get("error_title") or err_body
        except Exception:
            ig_msg = r.text[:200]
        return False, f"HTTP {r.status_code}: {ig_msg}"
    except requests.Timeout:
        return False, "Request timed out"
    except Exception as e:
        return False, str(e)

def ig_get_userid(username, sid, uid_str, csrf, proxy=None):
    px = {"http": proxy, "https": proxy} if proxy else {}
    try:
        ws = requests.Session()
        ws.headers.update({
            "User-Agent": _WEB_UA, "X-IG-App-ID": "936619743392459",
            "X-CSRFToken": csrf, "X-Requested-With": "XMLHttpRequest",
            "Referer": f"{IG_WEB}/{username}/", "Accept": "<b>/</b>",
        })
        ws.cookies.set("sessionid", sid, domain=".instagram.com")
        ws.cookies.set("ds_user_id", uid_str, domain=".instagram.com")
        ws.cookies.set("csrftoken", csrf, domain=".instagram.com")
        if px: ws.proxies = px
        r = ws.get(f"{IG_WEB}/api/v1/users/web_profile_info/?username={username}", timeout=15)
        if r.status_code == 200:
            pk = r.json().get("data", {}).get("user", {}).get("id", "")
            if pk: return str(pk)
    except: pass
    try:
        ms = requests.Session()
        ms.headers.update(_hdrs(sid, uid_str))
        ms.headers["X-CSRFToken"] = csrf
        if px: ms.proxies = px
        r2 = ms.get(f"{IG_API}/users/search/?query={username}", timeout=12)
        if r2.status_code == 200:
            for u in r2.json().get("users", []):
                if u.get("username", "").lower() == username.lower():
                    return str(u.get("pk", ""))
    except: pass
    return None

def rand_tmp():
    return "tmp_laz_" + "".join(random.choices(string.ascii_lowercase + string.digits, k=10))

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# ORIGINAL DATABASE — UNCHANGED SCHEMA
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def _blank():
    return {
        "users":    {},
        "proxies":  {},
        "accounts": {},
        "settings": {},
        "history":  {},
    }

def load_db():
    if os.path.exists(DATA_FILE):
        try:
            d = json.load(open(DATA_FILE))
            for k, v in _blank().items(): d.setdefault(k, v)
            return d
        except: pass
    return _blank()

def save_db():
    json.dump(DB, open(DATA_FILE, "w"), indent=2)

DB    = load_db()
STATE = {}
JOBS  = {}

def st(uid):
    if uid not in STATE:
        STATE[uid] = {"step": "idle"}
    return STATE[uid]

def user_settings(uid):
    DB.setdefault("settings", {}).setdefault(str(uid), {})
    s = DB["settings"][str(uid)]
    s.setdefault("delay_min",  1.5)
    s.setdefault("delay_max",  3.0)
    s.setdefault("retries",    3)
    s.setdefault("webhook",    "")
    s.setdefault("auto_temp",  True)
    return s

def get_proxy(uid, key=""):
    pool = DB.get("proxies", {}).get(str(uid), [])
    return pool[abs(hash(key)) % len(pool)] if pool else None

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# NEW PREMIUM DATABASE — SEPARATE FILE
# Tables: licenses, redeem_codes, referrals,
#         referral_settings, audit_logs
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def _blank_new():
    return {
        "licenses":           {},  # key_id -> license record
        "license_redemptions":{},  # uid -> [key_ids]
        "redeem_codes":       {},  # code -> record
        "code_redemptions":   {},  # uid -> [codes]
        "referrals":          {},  # uid -> {referrer, referred[], qualified[], rewards}
        "referral_settings":  {
            "enabled":           True,
            "reward_days":       1,
            "reward_ops":        10,
            "qualify_on":        "first_swap",   # or "channel_join"
            "max_reward_per_user": 0,            # 0 = unlimited
        },
        "audit_logs":         [],  # list of {ts, admin, action, detail}
        "rate_limits":        {},  # uid -> {action: last_ts}
    }

def load_ndb():
    if os.path.exists(NEW_DB_FILE):
        try:
            d = json.load(open(NEW_DB_FILE))
            for k, v in _blank_new().items():
                if k not in d:
                    d[k] = v
                elif isinstance(v, dict) and isinstance(d[k], dict):
                    for sk, sv in v.items():
                        d[k].setdefault(sk, sv)
            return d
        except: pass
    return _blank_new()

def save_ndb():
    json.dump(NDB, open(NEW_DB_FILE, "w"), indent=2)

NDB = load_ndb()

def audit(admin_uid, action, detail=""):
    NDB.setdefault("audit_logs", []).insert(0, {
        "ts":     datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        "admin":  str(admin_uid),
        "action": action,
        "detail": detail,
    })
    if len(NDB["audit_logs"]) > 500:
        NDB["audit_logs"] = NDB["audit_logs"][:500]
    save_ndb()

def rate_ok(uid, action, min_gap=3):
    """True if uid may perform action (no spam). min_gap in seconds."""
    now  = time.time()
    rl   = NDB.setdefault("rate_limits", {}).setdefault(str(uid), {})
    last = rl.get(action, 0)
    if now - last < min_gap:
        return False
    rl[action] = now
    save_ndb()
    return True

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# ORIGINAL ACCESS LAYER — UNCHANGED
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def is_admin(uid): return uid in ADMIN_IDS

def sub_status(uid):
    if is_admin(uid): return True, "admin", "∞"
    u = DB.get("users", {}).get(str(uid))
    if not u: return False, "no_subscription", ""
    exp = u.get("expires", 0)
    bonus = u.get("bonus_ops", 0)
    if exp != -1 and time.time() > exp:
        # Expired time sub — check bonus ops
        if bonus > 0:
            return True, "bonus_ops", f"{bonus} swap{'s' if bonus != 1 else ''} remaining"
        return False, "expired", datetime.fromtimestamp(exp).strftime("%Y-%m-%d %H:%M")
    exp_str = "∞" if exp == -1 else datetime.fromtimestamp(exp).strftime("%d %b %Y %H:%M")
    return True, "active", exp_str

def time_left(uid):
    if is_admin(uid): return "∞"
    u = DB.get("users", {}).get(str(uid))
    if not u: return "No subscription"
    exp = u.get("expires", 0)
    if exp == -1: return "Lifetime"
    left = exp - time.time()
    if left <= 0: return "Expired"
    days  = int(left // 86400)
    hours = int((left % 86400) // 3600)
    mins  = int((left % 3600) // 60)
    if days > 0:   return f"{days}d {hours}h"
    if hours > 0:  return f"{hours}h {mins}m"
    return f"{mins}m"

async def check_channel(bot, uid):
    try:
        m = await bot.get_chat_member(CHANNEL, uid)
        return m.status not in (ChatMember.BANNED, ChatMember.LEFT)
    except: return False

def guard(fn):
    async def wrap(update, ctx):
        uid = update.effective_user.id
        ok, reason, exp = sub_status(uid)
        if not ok:
            q    = update.callback_query
            dest = update.message or (q.message if q else None)
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton(f"{B_REDEEM} Redeem Code", callback_data="user_redeem"),
                 InlineKeyboardButton(f"{B_KEY} License Key",    callback_data="user_license")],
            ])
            gate_txt = (
                f"{E_LOCK} <b>No Active Subscription</b>\n{DS}\n"
                f"Redeem a code or enter a license key to get started.\n\n"
                f"Your ID: <code>{uid}</code>\n\n<i>{CREDIT}</i>"
            )
            if q:
                try:
                    await q.edit_message_text(gate_txt, parse_mode="HTML", reply_markup=kb)
                except Exception:
                    await q.message.reply_text(gate_txt, parse_mode="HTML", reply_markup=kb)
                await q.answer()
            elif dest:
                await dest.reply_text(gate_txt, parse_mode="HTML", reply_markup=kb)
            return
        return await fn(update, ctx)
    return wrap

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# LICENSE ENGINE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def gen_license_key(prefix="LAZ"):
    part = lambda n: secrets.token_hex(n).upper()
    return f"{prefix}-{part(3)}-{part(3)}-{part(3)}-{part(3)}"

def parse_duration(text):
    """Parse human duration string to seconds. Returns (seconds, label) or (None, err)."""
    text = text.strip().lower()
    patterns = [
        (r"^(\d+)\s*m(?:in(?:ute)?s?)?$",     60,          "min"),
        (r"^(\d+)\s*h(?:our?s?)?$",            3600,        "hr"),
        (r"^(\d+)\s*d(?:ay?s?)?$",             86400,       "day"),
        (r"^(\d+)\s*w(?:eek?s?)?$",            604800,      "week"),
        (r"^(\d+)\s*mo(?:nth?s?)?$",           2592000,     "month"),
        (r"^(\d+)\s*y(?:ear?s?)?$",            31536000,    "year"),
    ]
    for pat, mult, unit in patterns:
        m = re.match(pat, text)
        if m:
            n = int(m.group(1))
            secs = n * mult
            label = f"{n} {unit}{'s' if n != 1 else ''}"
            return secs, label
    return None, "Invalid duration. Examples: <code>30min</code> <code>6h</code> <code>7d</code> <code>2w</code> <code>1mo</code>"

def create_license(plan, ops_limit, duration_secs, duration_label, admin_uid, quantity=1):
    """Create license key(s). Returns list of key_ids."""
    created = []
    for _ in range(quantity):
        kid = gen_license_key()
        NDB["licenses"][kid] = {
            "plan":           plan,
            "ops_limit":      ops_limit,
            "ops_remaining":  ops_limit,
            "duration_secs":  duration_secs,
            "duration_label": duration_label,
            "status":         "unused",
            "created_at":     time.time(),
            "created_by":     str(admin_uid),
            "activated_at":   None,
            "expires_at":     None,
            "redeemed_by":    None,
        }
        created.append(kid)
    save_ndb()
    return created

def redeem_license(uid, key):
    """Redeem a license key. Returns (True, record) or (False, reason)."""
    key = key.strip().upper()
    lic = NDB["licenses"].get(key)
    if not lic:
        return False, "License key not found."
    if lic["status"] == "revoked":
        return False, "This key has been revoked."
    if lic["status"] == "used":
        return False, "This key has already been redeemed."
    already = NDB.get("license_redemptions", {}).get(str(uid), [])
    if key in already:
        return False, "You already redeemed this key."
    # Activate
    now = time.time()
    exp = now + lic["duration_secs"]
    lic["status"]       = "used"
    lic["activated_at"] = now
    lic["expires_at"]   = exp
    lic["redeemed_by"]  = str(uid)
    NDB.setdefault("license_redemptions", {}).setdefault(str(uid), []).append(key)
    # Grant access in main DB
    DB.setdefault("users", {})[str(uid)] = {
        "plan":           lic["plan"],
        "expires":        exp,
        "joined_channel": True,
        "granted_by":     f"license:{key}",
    }
    save_ndb()
    save_db()
    return True, lic

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# REDEEM CODE ENGINE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def create_redeem_code(code, plan, duration_secs, duration_label, ops,
                       max_uses, admin_uid, start_at=None, expires_at=None,
                       per_user_limit=1):
    code = code.strip().upper()
    if code in NDB["redeem_codes"]:
        return False, "Code already exists."
    NDB["redeem_codes"][code] = {
        "plan":           plan,
        "duration_secs":  duration_secs,
        "duration_label": duration_label,
        "ops":            ops,
        "max_uses":       max_uses,     # 0 = unlimited
        "uses":           0,
        "per_user_limit": per_user_limit,
        "status":         "active",
        "created_at":     time.time(),
        "created_by":     str(admin_uid),
        "start_at":       start_at or time.time(),
        "expires_at":     expires_at,   # None = no expiry
        "redemptions":    [],           # [{uid, ts}]
    }
    save_ndb()
    return True, NDB["redeem_codes"][code]

def redeem_code(uid, code):
    code = code.strip().upper()
    rec  = NDB["redeem_codes"].get(code)
    if not rec:
        return False, "Code not found."
    if rec["status"] != "active":
        return False, "This code is inactive."
    now = time.time()
    if rec.get("start_at") and now < rec["start_at"]:
        return False, "This code is not active yet."
    if rec.get("expires_at") and now > rec["expires_at"]:
        return False, "This code has expired."
    if rec["max_uses"] > 0 and rec["uses"] >= rec["max_uses"]:
        return False, "This code has reached its redemption limit."
    # Per-user check
    user_uses = sum(1 for r in rec["redemptions"] if r["uid"] == str(uid))
    if rec["per_user_limit"] > 0 and user_uses >= rec["per_user_limit"]:
        return False, "You have already redeemed this code."
    # Apply
    exp = now + rec["duration_secs"]
    # Extend existing subscription if any
    existing = DB.get("users", {}).get(str(uid), {})
    cur_exp  = existing.get("expires", 0)
    if cur_exp != -1 and cur_exp > now:
        exp = cur_exp + rec["duration_secs"]
    DB.setdefault("users", {})[str(uid)] = {
        "plan":           rec["plan"],
        "expires":        exp,
        "joined_channel": True,
        "granted_by":     f"code:{code}",
    }
    rec["uses"]     += 1
    rec["redemptions"].append({"uid": str(uid), "ts": now})
    NDB.setdefault("code_redemptions", {}).setdefault(str(uid), []).append(code)
    save_ndb()
    save_db()
    return True, rec

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# REFERRAL ENGINE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def get_referral_link(uid):
    return f"https://t.me/{BOT_USERNAME}?start=ref_{uid}"

def register_referral(new_uid, referrer_uid):
    """Register that new_uid was referred by referrer_uid."""
    if str(new_uid) == str(referrer_uid):
        return False, "Self-referral not allowed."
    refs = NDB.setdefault("referrals", {})
    if str(new_uid) in refs:
        return False, "User already has a referrer."
    refs[str(new_uid)] = {
        "referrer":  str(referrer_uid),
        "ts":        time.time(),
        "qualified": False,
        "rewarded":  False,
    }
    # Track referred list on referrer
    rr = refs.setdefault(str(referrer_uid), {
        "referrer": None, "ts": time.time(), "qualified": False, "rewarded": False
    })
    rr.setdefault("referred", [])
    if str(new_uid) not in rr["referred"]:
        rr["referred"].append(str(new_uid))
    save_ndb()
    return True, "Referral registered."

def qualify_referral(new_uid):
    """Mark referral as qualified and issue reward to referrer."""
    cfg  = NDB.get("referral_settings", {})
    if not cfg.get("enabled", True):
        return
    refs = NDB.get("referrals", {})
    rec  = refs.get(str(new_uid))
    if not rec or rec.get("qualified"):
        return
    rec["qualified"] = True
    referrer = rec.get("referrer")
    if not referrer:
        save_ndb()
        return
    rr = refs.get(referrer, {})
    # Count qualified referrals for this referrer
    qualified_count = sum(
        1 for uid, r in refs.items()
        if r.get("referrer") == referrer and r.get("qualified")
    )
    max_r = cfg.get("max_reward_per_user", 0)
    if max_r > 0 and rr.get("reward_count", 0) >= max_r:
        save_ndb()
        return
    # Grant reward — 1 referral = 1 bonus swap usage
    DB.setdefault("users", {}).setdefault(referrer, {})
    DB["users"][referrer]["bonus_ops"] = DB["users"][referrer].get("bonus_ops", 0) + 1
    rr["reward_count"] = rr.get("reward_count", 0) + 1
    rec["rewarded"] = True
    save_ndb()
    save_db()
    return referrer, 1

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# PREMIUM UI HELPERS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def kb_main(uid):
    ok, _, _ = sub_status(uid)
    rows = [
        [InlineKeyboardButton(f"{B_USER} Accounts",   callback_data="sess_menu"),
         InlineKeyboardButton(f"{B_SWAP} Swap",        callback_data="swap_menu")],
        [InlineKeyboardButton(f"{B_SET} Settings",    callback_data="settings_menu"),
         InlineKeyboardButton(f"{B_REF} Referrals",   callback_data="user_referral")],
    ]
    # Only show redeem/license for users without an active subscription (not for active subs or admins)
    if not ok and not is_admin(uid):
        rows.append([
            InlineKeyboardButton(f"{B_REDEEM} Redeem Code", callback_data="user_redeem"),
            InlineKeyboardButton(f"{B_KEY} License Key",    callback_data="user_license"),
        ])
    if is_admin(uid):
        rows.append([InlineKeyboardButton(f"{B_CROWN} Admin Panel", callback_data="admin_panel")])
    return InlineKeyboardMarkup(rows)

def kb_back(dest="back"):
    return InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data=dest)]])

def _ig_card(acc_data, label_emoji, label):
    """Render an Instagram-style profile card for one account."""
    if not acc_data:
        return f"{label_emoji} <b>{label}</b>\n<i>Not connected</i>"
    u        = html.escape(acc_data.get("username", ""))
    fn       = html.escape(acc_data.get("full_name", "") or u)
    posts    = acc_data.get("posts", 0)
    followers = acc_data.get("followers", 0)
    # followers display
    if followers >= 1_000_000:
        f_disp = f"{followers/1_000_000:.1f}M"
    elif followers >= 1_000:
        f_disp = f"{followers/1_000:.1f}K"
    else:
        f_disp = str(followers)
    return (
        f"{label_emoji} <b>{fn}</b>\n"
        f"<code>@{u}</code>\n"
        f"<b>{posts}</b> posts  ·  <b>{f_disp}</b> followers  ·  <b>0</b> following"
    )

def home_text(uid):
    ok, _, exp = sub_status(uid)
    acc  = DB.get("accounts", {}).get(str(uid), {})
    main = acc.get("main", {})
    tgt  = acc.get("target", {})
    pc   = len(DB.get("proxies", {}).get(str(uid), []))
    plan = DB.get("users", {}).get(str(uid), {}).get("plan", "Free Trial") if not is_admin(uid) else "Admin"
    tl   = html.escape(time_left(uid))
    exp_h = html.escape(str(exp))
    main_card = _ig_card(main, E_USER,  "Main Account")
    tgt_card  = _ig_card(tgt,  E_SNIPE, "Target Account")
    return (
        f"{E_BRAND} <b>{BRAND}</b>\n"
        f"{DS}\n"
        f"{main_card}\n"
        f"{DS}\n"
        f"{tgt_card}\n"
        f"{DS}\n"
        f"{E_KEY} <b>{html.escape(plan)}</b>  ·  {E_TIME} <code>{tl}</code>\n"
        f"<i>— {CREDIT}</i>"
    )

def admin_home_text():
    total_users  = len(DB.get("users", {}))
    active_users = sum(1 for u in DB.get("users", {}).values()
                       if u.get("expires", 0) == -1 or time.time() < u.get("expires", 0))
    total_keys   = len(NDB.get("licenses", {}))
    used_keys    = sum(1 for l in NDB.get("licenses", {}).values() if l.get("status") == "used")
    unused_keys  = total_keys - used_keys
    total_codes  = len(NDB.get("redeem_codes", {}))
    active_codes = sum(1 for c in NDB.get("redeem_codes", {}).values() if c.get("status") == "active")
    total_refs   = len(NDB.get("referrals", {}))
    qual_refs    = sum(1 for r in NDB.get("referrals", {}).values() if r.get("qualified"))
    return (
        f"{E_CROWN} <b>{BRAND} — Admin Dashboard</b>\n"
        f"{DS}\n"
        f"{E_USERS} Total Users:    <code>{total_users}</code>\n"
        f"{E_ACTIVE} Active Subs:   <code>{active_users}</code>\n"
        f"{DS}\n"
        f"{E_KEY} Total Keys:      <code>{total_keys}</code>\n"
        f"{E_OK} Used Keys:        <code>{used_keys}</code>\n"
        f"{E_CLOCK} Unused Keys:   <code>{unused_keys}</code>\n"
        f"{DS}\n"
        f"{E_REDEEM} Total Codes:  <code>{total_codes}</code>\n"
        f"{E_ACTIVE} Active Codes: <code>{active_codes}</code>\n"
        f"{DS}\n"
        f"{E_REF} Total Referrals: <code>{total_refs}</code>\n"
        f"{E_CROWN} Qualified:      <code>{qual_refs}</code>\n"
        f"{DS}\n"
        f"<i>{CREDIT}</i>"
    )

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# /start + activation — REDESIGNED
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid  = update.effective_user.id
    name = html.escape(update.effective_user.first_name or "User")
    args = ctx.args

    # Referral tracking
    if args and args[0].startswith("ref_"):
        try:
            referrer_uid = int(args[0][4:])
            ok, msg_ref = register_referral(uid, referrer_uid)
        except: pass

    # ── CHANNEL GATE ──────────────────────────────────────────────
    in_channel = await check_channel(ctx.bot, uid)
    if not in_channel:
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"Join {CHANNEL}", url=CHANNEL_LINK)],
            [InlineKeyboardButton("✅ I Joined", callback_data="verify_channel")],
        ])
        await update.message.reply_text(
            f"{E_LOCK} <b>Channel Join Required</b>\n{DS}\n"
            f"You must join our channel to use {BRAND}.\n\n"
            f"<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )
        return
    # ─────────────────────────────────────────────────────────────

    ok, reason, exp = sub_status(uid)
    if not ok:
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"{B_REDEEM} Redeem Code", callback_data="user_redeem"),
             InlineKeyboardButton(f"{B_KEY} License Key",    callback_data="user_license")],
        ])
        boot_txt = (
            f"{E_BRAND} <b>{BRAND}</b>\n"
            f"{DS}\n"
            f"{E_ROCKET} Professional Instagram Username Swapper\n\n"
            f"Enter your redeem code or license key to get started.\n\n"
            f"<i>{CREDIT}</i>"
        )
        await update.message.reply_text(boot_txt, parse_mode="HTML", reply_markup=kb)
        return

    await update.message.reply_text(
        home_text(uid), parse_mode="HTML", reply_markup=kb_main(uid)
    )

async def cb_verify_channel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    in_channel = await check_channel(ctx.bot, uid)
    if not in_channel:
        await q.answer("❌ You haven't joined yet. Please join first!", show_alert=True)
        return
    ok, reason, exp = sub_status(uid)
    if not ok:
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"{B_REDEEM} Redeem Code", callback_data="user_redeem"),
             InlineKeyboardButton(f"{B_KEY} License Key",    callback_data="user_license")],
        ])
        await q.edit_message_text(
            f"{E_BRAND} <b>{BRAND}</b>\n{DS}\n"
            f"{E_ROCKET} Professional Instagram Username Swapper\n\n"
            f"Enter your redeem code or license key to get started.\n\n"
            f"<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )
    else:
        await q.edit_message_text(
            home_text(uid), parse_mode="HTML", reply_markup=kb_main(uid)
        )

def _try_qualify(uid):
    """Attempt to mark a referral as qualified (call after first meaningful activation)."""
    try:
        result = qualify_referral(uid)
        return result
    except: return None

async def cb_back(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    try:
        await q.edit_message_text(home_text(uid), parse_mode="HTML", reply_markup=kb_main(uid))
    except Exception:
        await q.message.reply_text(home_text(uid), parse_mode="HTML", reply_markup=kb_main(uid))

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SESSION MODULE — UNCHANGED LOGIC, REDESIGNED UI
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@guard
async def cb_sess_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    acc  = DB.get("accounts", {}).get(str(uid), {})
    main = acc.get("main", {})
    tgt  = acc.get("target", {})
    main_card = _ig_card(main, E_USER,  "Main Account")
    tgt_card  = _ig_card(tgt,  E_SNIPE, "Target Account")
    main_btn_lbl = f"{B_USER} {'Change Main' if main else 'Add Main Account'}"
    tgt_btn_lbl  = f"{B_SNIPE} {'Change Target' if tgt else 'Add Target Account'}"
    rows = [
        [InlineKeyboardButton(main_btn_lbl,                callback_data="set_main_sess")],
        [InlineKeyboardButton(tgt_btn_lbl,                 callback_data="set_tgt_sess")],
    ]
    if main or tgt:
        rows.append([InlineKeyboardButton(f"{B_SKULL} Clear All Accounts", callback_data="clear_accounts")])
    rows.append([InlineKeyboardButton("Back", callback_data="back")])
    kb = InlineKeyboardMarkup(rows)
    await q.edit_message_text(
        f"{E_SESS} <b>Accounts</b>\n{DS}\n"
        f"{main_card}\n{DS}\n"
        f"{tgt_card}\n\n<i>{CREDIT}</i>",
        parse_mode="HTML", reply_markup=kb
    )

@guard
async def cb_set_main_sess(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    st(q.from_user.id)["step"] = "await_main_sess"
    await q.edit_message_text(
        f"{E_USER} <b>Connect Main Account</b>\n{DS}\n"
        f"Paste your <b>Instagram session ID</b> below.\n\n"
        f"This is the account that will <b>receive</b> the username.\n\n"
        f"Format: <code>USERID:TOKEN</code>",
        parse_mode="HTML", reply_markup=kb_back("sess_menu")
    )

@guard
async def cb_set_tgt_sess(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    st(q.from_user.id)["step"] = "await_tgt_sess"
    await q.edit_message_text(
        f"{E_SNIPE} <b>Connect Target Account</b>\n{DS}\n"
        f"Paste the <b>Instagram session ID</b> of the account\n"
        f"whose username you want to <b>acquire</b>.\n\n"
        f"Format: <code>USERID:TOKEN</code>",
        parse_mode="HTML", reply_markup=kb_back("sess_menu")
    )

@guard
async def cb_view_accounts(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    acc  = DB.get("accounts", {}).get(str(uid), {})
    main = acc.get("main", {})
    tgt  = acc.get("target", {})
    main_card = _ig_card(main, E_USER,  "Main Account")
    tgt_card  = _ig_card(tgt,  E_SNIPE, "Target Account")
    await q.edit_message_text(
        f"{E_SESS} <b>Connected Accounts</b>\n{DS}\n"
        f"{main_card}\n{DS}\n"
        f"{tgt_card}\n\n<i>{CREDIT}</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data="sess_menu")]])
    )

@guard
async def cb_clear_accounts(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    DB.setdefault("accounts", {})[str(uid)] = {}
    save_db()
    await q.edit_message_text(
        f"{E_SKULL} <b>Accounts cleared.</b>\n\n<i>{CREDIT}</i>",
        parse_mode="HTML", reply_markup=kb_main(uid)
    )

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# PROXY MODULE — UNCHANGED LOGIC
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@guard
async def cb_proxy_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    pool    = DB.get("proxies", {}).get(str(uid), [])
    preview = "\n".join(f"  <code>{html.escape(p)}</code>" for p in pool[:5])
    if len(pool) > 5: preview += f"\n  <i>...+{len(pool)-5} more</i>"
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("Add",         callback_data="proxy_add"),
         InlineKeyboardButton(f"{B_SKULL} Clear", callback_data="proxy_clear")],
        [InlineKeyboardButton("Back",         callback_data="back")],
    ])
    await q.edit_message_text(
        f"{E_PROXY} <b>Proxy Manager</b>\n{DS}\nLoaded: <code>{len(pool)}</code>\n{preview}\n\n<i>{CREDIT}</i>",
        parse_mode="HTML", reply_markup=kb
    )

@guard
async def cb_proxy_add(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    st(q.from_user.id)["step"] = "await_proxy"
    await q.edit_message_text(
        f"{E_PROXY} <b>Add Proxies — one per line</b>\n{DS}\n"
        f"<code>http://ip:port</code>\n<code>http://user:pass@ip:port</code>\n<code>socks5://ip:port</code>",
        parse_mode="HTML", reply_markup=kb_back("settings_menu")
    )

@guard
async def cb_proxy_clear(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    DB.setdefault("proxies", {})[str(uid)] = []
    save_db()
    await q.edit_message_text(
        f"{E_SKULL} <b>Proxies cleared.</b>\n\n<i>{CREDIT}</i>",
        parse_mode="HTML", reply_markup=kb_back("settings_menu")
    )

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SWAP TOOL — UNCHANGED LOGIC, REDESIGNED UI
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@guard
async def cb_swap_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    acc  = DB.get("accounts", {}).get(str(uid), {})
    main = acc.get("main", {})
    tgt  = acc.get("target", {})
    main_lbl = f"{B_USER} {'Change Main' if main else 'Connect Main'}"
    tgt_lbl  = f"{B_SNIPE} {'Change Target' if tgt else 'Connect Target'}"
    kb   = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{B_SWAP} Execute Swap",         callback_data="exec_swap")],
        [InlineKeyboardButton(main_lbl,                         callback_data="set_main_sess"),
         InlineKeyboardButton(tgt_lbl,                          callback_data="set_tgt_sess")],
        [InlineKeyboardButton("Back",                        callback_data="back")],
    ])
    m_txt = html.escape(f"@{main['username']}" if main else "Not set")
    t_txt = html.escape(f"@{tgt['username']}"  if tgt  else "Not set")
    sett  = user_settings(uid)
    main_card = _ig_card(main, E_USER,  "Main")
    tgt_card  = _ig_card(tgt,  E_SNIPE, "Target")
    await q.edit_message_text(
        f"{E_SWAP} <b>Username Swap</b>\n{DS}\n"
        f"{main_card}\n{DS}\n"
        f"{tgt_card}\n{DS}\n"
        f"{E_SET} Delay: <code>{sett['delay_min']}–{sett['delay_max']}s</code>  "
        f"{E_SET} Retries: <code>{sett['retries']}</code>\n\n<i>{CREDIT}</i>",
        parse_mode="HTML", reply_markup=kb
    )

@guard
async def cb_exec_swap(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    acc  = DB.get("accounts", {}).get(str(uid), {})
    main = acc.get("main", {})
    tgt  = acc.get("target", {})

    if not main:
        await q.message.reply_text(f"{E_ERR} Set a main account first.", reply_markup=kb_main(uid)); return
    if not tgt:
        await q.message.reply_text(f"{E_ERR} Set a target account first.", reply_markup=kb_main(uid)); return
    if JOBS.get((uid, "swap"), {}).get("running"):
        await q.message.reply_text(f"{E_WARN} Swap already running.", reply_markup=kb_main(uid)); return

    JOBS[(uid, "swap")] = {"running": True, "cancel": False}
    sett   = user_settings(uid)
    retries = sett["retries"]

    main_sid     = main["sid"]
    main_uid_str = main["uid_str"]
    main_user    = main["username"]
    main_fn      = main.get("full_name", "")
    tgt_sid      = tgt["sid"]
    tgt_uid_str  = tgt["uid_str"]
    tgt_user     = tgt["username"]
    px_m         = get_proxy(uid, main_sid)
    px_t         = get_proxy(uid, tgt_sid)

    msg  = await q.message.reply_text(
        f"{E_SWAP} <b>Swap Initiated</b>\n{DS}\n"
        f"{E_USER} <code>@{html.escape(main_user)}</code> ↔ {E_SNIPE} <code>@{html.escape(tgt_user)}</code>\n\n{E_LOAD} Preparing...",
        parse_mode="HTML"
    )
    loop = asyncio.get_running_loop()

    async def run_ig(fn):
        return await loop.run_in_executor(None, fn)

    async def setp(txt):
        try:
            await msg.edit_text(txt, parse_mode="HTML")
        except Exception:
            pass

    async def fail(txt, rollback_fn=None):
        JOBS[(uid, "swap")]["running"] = False
        if rollback_fn:
            try:
                await run_ig(rollback_fn)
            except Exception:
                pass
        err_txt = (
            f"{E_ERR} <b>Swap Failed</b>\n{DS}\n"
            f"{txt}\n{DS}\n"
            f"<i>Sessions are still valid — fix the issue and try again.</i>\n\n"
            f"<i>{CREDIT}</i>"
        )
        try:
            await msg.edit_text(err_txt, parse_mode="HTML", reply_markup=kb_main(uid))
        except Exception:
            try:
                await q.message.reply_text(err_txt, parse_mode="HTML", reply_markup=kb_main(uid))
            except Exception:
                pass

    async def do_swap():
        try:
            await setp(f"{E_LOAD} <b>[1/4]</b> Fetching session tokens...")
            csrf_m = await run_ig(lambda: ig_csrf(main_sid, main_uid_str, px_m))
            csrf_t = await run_ig(lambda: ig_csrf(tgt_sid,  tgt_uid_str,  px_t))
            if not csrf_m:
                await fail("Main account CSRF fetch failed — is the session still valid?"); return
            if not csrf_t:
                await fail("Target account CSRF fetch failed — is the session still valid?"); return

            temp = rand_tmp()
            await setp(f"{E_LOAD} <b>[2/4]</b> Moving <code>@{html.escape(main_user)}</code> → <code>@{html.escape(temp)}</code>...")
            ok          = False
            last_reason = "No attempts made"
            for attempt in range(max(1, retries)):
                ok, last_reason = await run_ig(
                    lambda c=csrf_m, t=temp: ig_change_username(
                        main_sid, main_uid_str, c, t, main_fn, px_m
                    )
                )
                if ok: break
                csrf_m = await run_ig(lambda: ig_csrf(main_sid, main_uid_str, px_m))
                if not csrf_m:
                    await fail(f"Step 2 — CSRF refresh failed on attempt {attempt+1}"); return
                await asyncio.sleep(random.uniform(sett["delay_min"], sett["delay_max"]))

            if not ok:
                await fail(
                    f"Step 2 — could not move <code>@{main_user}</code> → temp after {retries} attempt(s).\n"
                    f"Reason: <code>{last_reason}</code>\n_Main account unchanged._"
                )
                return

            await asyncio.sleep(random.uniform(sett["delay_min"], sett["delay_max"]))
            await setp(f"{E_LOAD} <b>[3/4]</b> Moving <code>@{html.escape(tgt_user)}</code> → <code>@{html.escape(main_user)}</code>...")
            csrf_t = await run_ig(lambda: ig_csrf(tgt_sid, tgt_uid_str, px_t))
            if not csrf_t:
                await fail(
                    f"Step 3 — CSRF fetch failed for target.\n"
                    f"<i>Main is now on <code>@{temp}</code> — rename it back manually in IG settings.</i>"
                )
                return

            ok          = False
            last_reason = "No attempts made"
            for attempt in range(max(1, retries)):
                ok, last_reason = await run_ig(
                    lambda c=csrf_t: ig_change_username(
                        tgt_sid, tgt_uid_str, c, main_user, "", px_t
                    )
                )
                if ok: break
                csrf_t = await run_ig(lambda: ig_csrf(tgt_sid, tgt_uid_str, px_t))
                if not csrf_t: break
                await asyncio.sleep(random.uniform(sett["delay_min"], sett["delay_max"]))

            if not ok:
                csrf_m_rb = await run_ig(lambda: ig_csrf(main_sid, main_uid_str, px_m))
                await fail(
                    f"Step 3 — could not move <code>@{tgt_user}</code> → <code>@{main_user}</code> after {retries} attempt(s).\n"
                    f"Reason: <code>{last_reason}</code>\n_Rolling back main from <code>@{temp}</code> → <code>@{main_user}</code>..._",
                    rollback_fn=(
                        (lambda c=csrf_m_rb: ig_change_username(
                            main_sid, main_uid_str, c, main_user, main_fn, px_m
                        )) if csrf_m_rb else None
                    ),
                )
                return

            await asyncio.sleep(random.uniform(sett["delay_min"], sett["delay_max"]))
            await setp(f"{E_LOAD} <b>[4/4]</b> Moving <code>@{html.escape(temp)}</code> → <code>@{html.escape(tgt_user)}</code>...")
            csrf_m = await run_ig(lambda: ig_csrf(main_sid, main_uid_str, px_m))
            if not csrf_m:
                await fail(
                    f"Step 4 — CSRF fetch failed for main.\n"
                    f"_Main is on <code>@{temp}</code>, target is on <code>@{main_user}</code>._\n"
                    f"<i>Rename main manually in IG settings.</i>"
                )
                return

            ok          = False
            last_reason = "No attempts made"
            for attempt in range(max(1, retries)):
                ok, last_reason = await run_ig(
                    lambda c=csrf_m: ig_change_username(
                        main_sid, main_uid_str, c, tgt_user, main_fn, px_m
                    )
                )
                if ok: break
                csrf_m = await run_ig(lambda: ig_csrf(main_sid, main_uid_str, px_m))
                if not csrf_m: break
                await asyncio.sleep(random.uniform(sett["delay_min"], sett["delay_max"]))

            if not ok:
                await fail(
                    f"Step 4 — could not move <code>@{temp}</code> → <code>@{tgt_user}</code> after {retries} attempt(s).\n"
                    f"Reason: <code>{last_reason}</code>\n_Main is still on <code>@{temp}</code> — rename it manually._"
                )
                return

            # Done
            JOBS[(uid, "swap")]["running"] = False
            DB.setdefault("accounts", {})[str(uid)].setdefault("main",   {})["username"] = tgt_user
            DB.setdefault("accounts", {})[str(uid)].setdefault("target", {})["username"] = main_user
            record = {
                "time":        datetime.now().strftime("%Y-%m-%d %H:%M"),
                "main_before": main_user, "main_after": tgt_user,
                "tgt_before":  tgt_user,  "tgt_after":  main_user,
            }
            DB.setdefault("history", {}).setdefault(str(uid), []).insert(0, record)
            if len(DB["history"][str(uid)]) > 50:
                DB["history"][str(uid)] = DB["history"][str(uid)][:50]
            # Deduct bonus op if user is on bonus_ops mode
            _, reason, _ = sub_status(uid)
            if reason == "bonus_ops":
                u = DB["users"].get(str(uid), {})
                u["bonus_ops"] = max(0, u.get("bonus_ops", 1) - 1)
            save_db()
            # Referral qualification on first swap
            _try_qualify(uid)

            wh = sett.get("webhook", "")
            if wh:
                try:
                    requests.post(wh, json={"event": "swap_complete", **record}, timeout=5)
                except Exception:
                    pass

            done_txt = (
                f"{E_OK} <b>Swap Complete!</b>\n{DS}\n"
                f"{E_USER} Main:   <code>@{html.escape(main_user)}</code> → <code>@{html.escape(tgt_user)}</code>\n"
                f"{E_SNIPE} Target: <code>@{html.escape(tgt_user)}</code> → <code>@{html.escape(main_user)}</code>\n\n"
                f"<i>{CREDIT}</i>"
            )
            try:
                await msg.edit_text(done_txt, parse_mode="HTML", reply_markup=kb_main(uid))
            except Exception:
                try:
                    await q.message.reply_text(done_txt, parse_mode="HTML", reply_markup=kb_main(uid))
                except Exception:
                    pass

        except Exception as exc:
            JOBS[(uid, "swap")]["running"] = False
            try:
                await msg.edit_text(
                    f"{E_ERR} <b>Unexpected error</b>\n{DS}\n<code>{html.escape(str(exc))}</code>\n\n<i>{CREDIT}</i>",
                    parse_mode="HTML", reply_markup=kb_main(uid),
                )
            except Exception:
                pass

    asyncio.create_task(do_swap())

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SETTINGS — UNCHANGED LOGIC
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@guard
async def cb_settings_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    s    = user_settings(uid)
    pool = DB.get("proxies", {}).get(str(uid), [])
    kb   = InlineKeyboardMarkup([
        [InlineKeyboardButton("Delay Range",          callback_data="set_delay"),
         InlineKeyboardButton("Retries",              callback_data="set_retries")],
        [InlineKeyboardButton(f"{B_HOOK} Webhook",    callback_data="set_webhook")],
        [InlineKeyboardButton(f"{B_PROXY} Add Proxies",  callback_data="proxy_add"),
         InlineKeyboardButton("Clear Proxies",           callback_data="proxy_clear")],
        [InlineKeyboardButton("Back",                 callback_data="back")],
    ])
    wh = html.escape(s.get("webhook", "") or "Not set")
    try:
        await q.edit_message_text(
            f"{E_SET} <b>Settings</b>\n{DS}\n"
            f"Delay:   <code>{s['delay_min']}–{s['delay_max']}s</code>\n"
            f"Retries: <code>{s['retries']}</code>\n"
            f"{E_HOOK} Webhook: <i>{wh}</i>\n"
            f"{E_PROXY} Proxies: <code>{len(pool)}</code> loaded\n"
            f"{DS}\n"
            f"{E_TIME} Sub expires: <code>{time_left(uid)}</code>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )
    except Exception:
        await q.message.reply_text(
            f"{E_SET} <b>Settings</b>\n{DS}\n"
            f"Delay:   <code>{s['delay_min']}–{s['delay_max']}s</code>\n"
            f"Retries: <code>{s['retries']}</code>\n"
            f"{E_HOOK} Webhook: <i>{wh}</i>\n"
            f"{E_PROXY} Proxies: <code>{len(pool)}</code> loaded\n"
            f"{DS}\n"
            f"{E_TIME} Sub expires: <code>{time_left(uid)}</code>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )

@guard
async def cb_set_delay(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    st(q.from_user.id)["step"] = "await_delay"
    try:
        await q.edit_message_text(
            f"⏱ <b>Set Delay Range</b>\n{DS}\nSend two numbers: <code>min max</code>\nExample: <code>1.5 3.0</code>",
            parse_mode="HTML", reply_markup=kb_back("settings_menu")
        )
    except Exception:
        await q.message.reply_text(
            f"⏱ <b>Set Delay Range</b>\n{DS}\nSend two numbers: <code>min max</code>\nExample: <code>1.5 3.0</code>",
            parse_mode="HTML", reply_markup=kb_back("settings_menu")
        )

@guard
async def cb_set_retries(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    st(q.from_user.id)["step"] = "await_retries"
    try:
        await q.edit_message_text(
            f"🔁 <b>Set Retries</b>\n{DS}\nSend a number <code>1–10</code>:",
            parse_mode="HTML", reply_markup=kb_back("settings_menu")
        )
    except Exception:
        await q.message.reply_text(
            f"🔁 <b>Set Retries</b>\n{DS}\nSend a number <code>1–10</code>:",
            parse_mode="HTML", reply_markup=kb_back("settings_menu")
        )

@guard
async def cb_set_webhook(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    st(q.from_user.id)["step"] = "await_webhook"
    try:
        await q.edit_message_text(
            f"{E_HOOK} <b>Set Webhook URL</b>\n{DS}\n"
            f"Send a URL to receive POST notifications on swap complete.\n"
            f"Send <code>clear</code> to remove webhook.",
            parse_mode="HTML", reply_markup=kb_back("settings_menu")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_HOOK} <b>Set Webhook URL</b>\n{DS}\n"
            f"Send a URL to receive POST notifications on swap complete.\n"
            f"Send <code>clear</code> to remove webhook.",
            parse_mode="HTML", reply_markup=kb_back("settings_menu")
        )

@guard
async def cb_view_sub(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    ok, reason, exp = sub_status(uid)
    u    = DB.get("users", {}).get(str(uid), {})
    plan = u.get("plan", "Free Trial") if not is_admin(uid) else "Admin"
    sub_txt = (
        f"{E_KEY} <b>Subscription Info</b>\n{DS}\n"
        f"Plan:    <b>{html.escape(plan)}</b>\n"
        f"Status:  <code>{'Active' if ok else 'Expired'}</code>\n"
        f"Expires: <code>{html.escape(str(exp))}</code>\n"
        f"Left:    <code>{html.escape(time_left(uid))}</code>\n\n<i>{CREDIT}</i>"
    )
    try:
        await q.edit_message_text(
            sub_txt, parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data="settings_menu")]])
        )
    except Exception:
        await q.message.reply_text(
            sub_txt, parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data="settings_menu")]])
        )

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# HISTORY — UNCHANGED LOGIC
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@guard
async def cb_history(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    hist = DB.get("history", {}).get(str(uid), [])
    if not hist:
        try:
            await q.edit_message_text(f"{E_INFO} No swap history yet.", reply_markup=kb_main(uid))
        except Exception:
            await q.message.reply_text(f"{E_INFO} No swap history yet.", reply_markup=kb_main(uid))
        return
    lines = [f"{E_STATS} <b>Swap History ({len(hist)})</b>", DS]
    for r in hist[:10]:
        lines.append(f"<code>{html.escape(r['time'])}</code> — <code>@{html.escape(r['main_before'])}</code> ↔ <code>@{html.escape(r['tgt_before'])}</code>")
    if len(hist) > 10:
        lines.append(f"<i>...+{len(hist)-10} more</i>")
    lines.append(f"\n<i>{CREDIT}</i>")
    hist_txt = "\n".join(lines)
    try:
        await q.edit_message_text(
            hist_txt, parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data="back")]])
        )
    except Exception:
        await q.message.reply_text(
            hist_txt, parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data="back")]])
        )

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# USER — REDEEM CODE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
async def cb_user_redeem(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    st(q.from_user.id)["step"] = "await_redeem_code"
    try:
        await q.edit_message_text(
            f"{E_REDEEM} <b>Redeem Promo Code</b>\n{DS}\n"
            f"Enter your promo code below:\n<i>(e.g. LAZFREE, WELCOME2026)</i>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data="back")]])
        )
    except Exception:
        await q.message.reply_text(
            f"{E_REDEEM} <b>Redeem Promo Code</b>\n{DS}\n"
            f"Enter your promo code below:\n<i>(e.g. LAZFREE, WELCOME2026)</i>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data="back")]])
        )

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# USER — LICENSE KEY
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
async def cb_user_license(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    st(q.from_user.id)["step"] = "await_license_key"
    try:
        await q.edit_message_text(
            f"{E_KEY} <b>Redeem License Key</b>\n{DS}\n"
            f"Enter your license key below:\n<i>(e.g. LAZ-XXXX-XXXX-XXXX-XXXX)</i>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data="back")]])
        )
    except Exception:
        await q.message.reply_text(
            f"{E_KEY} <b>Redeem License Key</b>\n{DS}\n"
            f"Enter your license key below:\n<i>(e.g. LAZ-XXXX-XXXX-XXXX-XXXX)</i>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data="back")]])
        )

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# USER — REFERRAL DASHBOARD
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@guard
async def cb_user_referral(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    link = get_referral_link(uid)
    refs = NDB.get("referrals", {})
    total_invited = len(refs.get(str(uid), {}).get("referred", []))
    qualified     = sum(
        1 for u, r in refs.items()
        if r.get("referrer") == str(uid) and r.get("qualified")
    )
    rewards = refs.get(str(uid), {}).get("reward_count", 0)
    cfg     = NDB.get("referral_settings", {})
    reward_days = cfg.get("reward_days", 1)
    reward_ops  = cfg.get("reward_ops", 10)

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("View History", callback_data="ref_history")],
        [InlineKeyboardButton("Back",         callback_data="back")],
    ])
    ref_txt = (
        f"{E_REF} <b>Referral Center</b>\n{DS}\n"
        f"Your Referral Link:\n<code>{html.escape(link)}</code>\n\n"
        f"{E_USERS} Total Invited:    <code>{total_invited}</code>\n"
        f"{E_OK} Successful Refs:   <code>{qualified}</code>\n"
        f"{E_REW} Rewards Earned:    <code>{rewards}</code>\n"
        f"{DS}\n"
        f"Each qualified referral awards:\n"
        f"{E_TIME} +{reward_days} day(s) of access\n"
        f"{E_BOLT} +{reward_ops} extra operations\n"
        f"{DS}\n"
        f"<i>{CREDIT}</i>"
    )
    try:
        await q.edit_message_text(ref_txt, parse_mode="HTML", reply_markup=kb)
    except Exception:
        await q.message.reply_text(ref_txt, parse_mode="HTML", reply_markup=kb)

@guard
async def cb_ref_history(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    refs = NDB.get("referrals", {})
    referred = refs.get(str(uid), {}).get("referred", [])
    if not referred:
        try:
            await q.edit_message_text(
                f"{E_INFO} No referrals yet. Share your link to earn rewards!",
                reply_markup=kb_back("user_referral")
            )
        except Exception:
            await q.message.reply_text(
                f"{E_INFO} No referrals yet. Share your link to earn rewards!",
                reply_markup=kb_back("user_referral")
            )
        return
    lines = [f"{E_REF} <b>Your Referrals</b>", DS]
    for r_uid in referred[:15]:
        r_rec  = refs.get(r_uid, {})
        status = f"{E_OK} Qualified" if r_rec.get("qualified") else f"{E_LOAD} Pending"
        lines.append(f"<code>{html.escape(str(r_uid))}</code> — {status}")
    if len(referred) > 15:
        lines.append(f"<i>...+{len(referred)-15} more</i>")
    lines.append(f"\n<i>{CREDIT}</i>")
    ref_hist_txt = "\n".join(lines)
    try:
        await q.edit_message_text(ref_hist_txt, parse_mode="HTML", reply_markup=kb_back("user_referral"))
    except Exception:
        await q.message.reply_text(ref_hist_txt, parse_mode="HTML", reply_markup=kb_back("user_referral"))

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# ADMIN PANEL — REDESIGNED + EXPANDED
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
async def _ag(q):
    if not is_admin(q.from_user.id):
        await q.answer("Access denied.", show_alert=True)
        return False
    return True

async def cb_admin_panel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{B_STATS} Dashboard Stats",   callback_data="admin_stats"),
         InlineKeyboardButton(f"{B_USERS} User Management",   callback_data="admin_users")],
        [InlineKeyboardButton(f"{B_GEN} Generate Keys",       callback_data="admin_gen_keys"),
         InlineKeyboardButton(f"{B_KEY} Manage Keys",         callback_data="admin_manage_keys")],
        [InlineKeyboardButton(f"{B_REDEEM} Redeem Codes",     callback_data="admin_codes"),
         InlineKeyboardButton(f"{B_REF} Referral Settings",   callback_data="admin_ref_settings")],
        [InlineKeyboardButton(f"{B_AUDIT} Audit Logs",        callback_data="admin_audit"),
         InlineKeyboardButton("Broadcast",                 callback_data="admin_broadcast")],
        [InlineKeyboardButton("Grant Access",              callback_data="admin_grant"),
         InlineKeyboardButton("Revoke Access",             callback_data="admin_revoke")],
        [InlineKeyboardButton("List Users",                callback_data="admin_list_users"),
         InlineKeyboardButton(f"{B_SEARCH} Check User",       callback_data="admin_check_user")],
        [InlineKeyboardButton("Back",                      callback_data="back")],
    ])
    try:
        await q.edit_message_text(admin_home_text(), parse_mode="HTML", reply_markup=kb)
    except Exception:
        await q.message.reply_text(admin_home_text(), parse_mode="HTML", reply_markup=kb)

# ── Admin Stats ──────────────────────────────────
async def cb_admin_stats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    try:
        await q.edit_message_text(
            admin_home_text(), parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("Refresh",   callback_data="admin_stats"),
                 InlineKeyboardButton("Back",      callback_data="admin_panel")]
            ])
        )
    except Exception:
        await q.message.reply_text(
            admin_home_text(), parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("Refresh",   callback_data="admin_stats"),
                 InlineKeyboardButton("Back",      callback_data="admin_panel")]
            ])
        )

# ── License Key Generator ────────────────────────
async def cb_admin_gen_keys(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("Basic  (10 ops · 1d)",     callback_data="gen_plan_basic"),
         InlineKeyboardButton("Standard (50 · 7d)",       callback_data="gen_plan_standard")],
        [InlineKeyboardButton("Premium (200 · 30d)",      callback_data="gen_plan_premium"),
         InlineKeyboardButton("Ultimate (500 · 90d)",     callback_data="gen_plan_ultimate")],
        [InlineKeyboardButton(f"{B_CFG} Custom Plan",        callback_data="gen_plan_custom")],
        [InlineKeyboardButton("Back",                     callback_data="admin_panel")],
    ])
    try:
        await q.edit_message_text(
            f"{E_GEN} <b>Generate License Keys</b>\n{DS}\n"
            f"Select a plan or define a custom one:\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )
    except Exception:
        await q.message.reply_text(
            f"{E_GEN} <b>Generate License Keys</b>\n{DS}\n"
            f"Select a plan or define a custom one:\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )

async def _gen_preset(update, ctx, plan, ops, dur_secs, dur_label):
    q   = update.callback_query
    uid = q.from_user.id
    if not await _ag(q): return
    await q.answer()
    st(uid)["step"]     = "await_gen_qty"
    st(uid)["gen_plan"] = {"plan": plan, "ops": ops, "dur_secs": dur_secs, "dur_label": dur_label}
    try:
        await q.edit_message_text(
            f"{E_GEN} <b>Generate: {html.escape(plan)}</b>\n{DS}\n"
            f"Plan:     <code>{html.escape(plan)}</code>\n"
            f"Ops:      <code>{ops}</code>\n"
            f"Duration: <code>{html.escape(dur_label)}</code>\n\n"
            f"How many keys? <i>(1–100)</i>",
            parse_mode="HTML", reply_markup=kb_back("admin_gen_keys")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_GEN} <b>Generate: {html.escape(plan)}</b>\n{DS}\n"
            f"Plan:     <code>{html.escape(plan)}</code>\n"
            f"Ops:      <code>{ops}</code>\n"
            f"Duration: <code>{html.escape(dur_label)}</code>\n\n"
            f"How many keys? <i>(1–100)</i>",
            parse_mode="HTML", reply_markup=kb_back("admin_gen_keys")
        )

async def cb_gen_plan_basic(u, c):
    await _gen_preset(u, c, "Basic", 10, 86400, "1 day")
async def cb_gen_plan_standard(u, c):
    await _gen_preset(u, c, "Standard", 50, 604800, "7 days")
async def cb_gen_plan_premium(u, c):
    await _gen_preset(u, c, "Premium", 200, 2592000, "30 days")
async def cb_gen_plan_ultimate(u, c):
    await _gen_preset(u, c, "Ultimate", 500, 7776000, "90 days")

async def cb_gen_plan_custom(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    if not await _ag(q): return
    await q.answer()
    st(uid)["step"] = "await_custom_plan"
    try:
        await q.edit_message_text(
            f"{E_CFG} <b>Custom Plan</b>\n{DS}\n"
            f"Send in this format:\n"
            f"<code>PLAN_NAME OPS DURATION QTY</code>\n\n"
            f"Examples:\n"
            f"<code>VIP 999 30d 5</code>\n"
            f"<code>Trial 5 12h 50</code>\n"
            f"<code>Gold 100 90d 1</code>\n\n"
            f"Durations: <code>30min</code> <code>6h</code> <code>7d</code> <code>2w</code> <code>1mo</code> <code>1y</code>",
            parse_mode="HTML", reply_markup=kb_back("admin_gen_keys")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_CFG} <b>Custom Plan</b>\n{DS}\n"
            f"Send in this format:\n"
            f"<code>PLAN_NAME OPS DURATION QTY</code>\n\n"
            f"Examples:\n"
            f"<code>VIP 999 30d 5</code>\n"
            f"<code>Trial 5 12h 50</code>\n"
            f"<code>Gold 100 90d 1</code>\n\n"
            f"Durations: <code>30min</code> <code>6h</code> <code>7d</code> <code>2w</code> <code>1mo</code> <code>1y</code>",
            parse_mode="HTML", reply_markup=kb_back("admin_gen_keys")
        )

# ── Manage Keys ──────────────────────────────────
async def cb_admin_manage_keys(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    keys = NDB.get("licenses", {})
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{B_ACTIVE} Active Keys",   callback_data="admin_keys_active"),
         InlineKeyboardButton(f"{B_DEAD} Used Keys",       callback_data="admin_keys_used")],
        [InlineKeyboardButton(f"{B_CLOCK} Unused Keys",   callback_data="admin_keys_unused"),
         InlineKeyboardButton(f"{B_REVOKE} Revoked Keys", callback_data="admin_keys_revoked")],
        [InlineKeyboardButton(f"{B_SEARCH} Search Key",   callback_data="admin_key_search"),
         InlineKeyboardButton(f"{B_EXPORT} Export Keys",  callback_data="admin_key_export")],
        [InlineKeyboardButton("Back",                  callback_data="admin_panel")],
    ])
    total  = len(keys)
    used   = sum(1 for l in keys.values() if l.get("status") == "used")
    unused = sum(1 for l in keys.values() if l.get("status") == "unused")
    rev    = sum(1 for l in keys.values() if l.get("status") == "revoked")
    try:
        await q.edit_message_text(
            f"{E_KEY} <b>Key Management</b>\n{DS}\n"
            f"Total:   <code>{total}</code>\n"
            f"Used:    <code>{used}</code>\n"
            f"Unused:  <code>{unused}</code>\n"
            f"Revoked: <code>{rev}</code>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )
    except Exception:
        await q.message.reply_text(
            f"{E_KEY} <b>Key Management</b>\n{DS}\n"
            f"Total:   <code>{total}</code>\n"
            f"Used:    <code>{used}</code>\n"
            f"Unused:  <code>{unused}</code>\n"
            f"Revoked: <code>{rev}</code>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )

def _fmt_key_list(keys_dict, filter_status=None, limit=20):
    items = [(k, v) for k, v in keys_dict.items()
             if filter_status is None or v.get("status") == filter_status]
    if not items:
        return "<i>No keys found.</i>"
    lines = []
    for k, v in items[:limit]:
        exp = v.get("expires_at")
        exp_s = datetime.fromtimestamp(exp).strftime("%d %b %Y") if exp else "—"
        lines.append(
            f"<code>{html.escape(k)}</code>\n"
            f"  Plan: {html.escape(str(v.get('plan','?')))} | Status: {html.escape(str(v.get('status','?')))}\n"
            f"  Expires: {html.escape(exp_s)} | By: <code>{html.escape(str(v.get('redeemed_by','—')))}</code>"
        )
    if len(items) > limit:
        lines.append(f"<i>...+{len(items)-limit} more</i>")
    return "\n".join(lines)

async def cb_admin_keys_active(u, c):
    q = u.callback_query
    if not await _ag(q): return
    await q.answer()
    txt = _fmt_key_list(NDB.get("licenses", {}), "unused")
    try:
        await q.edit_message_text(
            f"{E_ACTIVE} <b>Unused (Ready) Keys</b>\n{DS}\n{txt}\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb_back("admin_manage_keys")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_ACTIVE} <b>Unused (Ready) Keys</b>\n{DS}\n{txt}\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb_back("admin_manage_keys")
        )

async def cb_admin_keys_used(u, c):
    q = u.callback_query
    if not await _ag(q): return
    await q.answer()
    txt = _fmt_key_list(NDB.get("licenses", {}), "used")
    try:
        await q.edit_message_text(
            f"{E_DEAD} <b>Used Keys</b>\n{DS}\n{txt}\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb_back("admin_manage_keys")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_DEAD} <b>Used Keys</b>\n{DS}\n{txt}\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb_back("admin_manage_keys")
        )

async def cb_admin_keys_unused(u, c):
    await cb_admin_keys_active(u, c)

async def cb_admin_keys_revoked(u, c):
    q = u.callback_query
    if not await _ag(q): return
    await q.answer()
    txt = _fmt_key_list(NDB.get("licenses", {}), "revoked")
    try:
        await q.edit_message_text(
            f"{E_REVOKE} <b>Revoked Keys</b>\n{DS}\n{txt}\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb_back("admin_manage_keys")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_REVOKE} <b>Revoked Keys</b>\n{DS}\n{txt}\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb_back("admin_manage_keys")
        )

async def cb_admin_key_search(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    if not await _ag(q): return
    await q.answer()
    st(uid)["step"] = "admin_key_search"
    try:
        await q.edit_message_text(
            f"{E_SEARCH} <b>Search Key</b>\n{DS}\nSend the full key or partial prefix:",
            parse_mode="HTML", reply_markup=kb_back("admin_manage_keys")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_SEARCH} <b>Search Key</b>\n{DS}\nSend the full key or partial prefix:",
            parse_mode="HTML", reply_markup=kb_back("admin_manage_keys")
        )

async def cb_admin_key_export(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    if not await _ag(q): return
    await q.answer()
    keys = NDB.get("licenses", {})
    lines = ["KEY,PLAN,STATUS,OPS,DURATION,REDEEMED_BY,EXPIRES"]
    for k, v in keys.items():
        exp = datetime.fromtimestamp(v["expires_at"]).strftime("%Y-%m-%d") if v.get("expires_at") else ""
        lines.append(
            f"{k},{v.get('plan','')},{v.get('status','')},{v.get('ops_limit','')},{v.get('duration_label','')},{v.get('redeemed_by','')},{exp}"
        )
    csv_text = "\n".join(lines)
    fname = f"laz_keys_{int(time.time())}.csv"
    with open(fname, "w") as f:
        f.write(csv_text)
    await ctx.bot.send_document(uid, open(fname, "rb"), filename=fname,
                                caption=f"{E_EXPORT} License key export\n<i>{CREDIT}</i>",
                                parse_mode="HTML")
    os.remove(fname)
    audit(uid, "key_export", f"{len(keys)} keys exported")

# ── Redeem Code Manager ──────────────────────────
async def cb_admin_codes(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    codes  = NDB.get("redeem_codes", {})
    active = sum(1 for c in codes.values() if c.get("status") == "active")
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("Create Code",          callback_data="admin_code_create"),
         InlineKeyboardButton("List Codes",           callback_data="admin_code_list")],
        [InlineKeyboardButton(f"{B_EDIT} Edit/Toggle",   callback_data="admin_code_toggle"),
         InlineKeyboardButton(f"{B_TRASH} Delete Code",  callback_data="admin_code_delete")],
        [InlineKeyboardButton("Redemption History",   callback_data="admin_code_history")],
        [InlineKeyboardButton("Back",                 callback_data="admin_panel")],
    ])
    try:
        await q.edit_message_text(
            f"{E_REDEEM} <b>Redeem Code Manager</b>\n{DS}\n"
            f"Total Codes:  <code>{len(codes)}</code>\n"
            f"Active:       <code>{active}</code>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )
    except Exception:
        await q.message.reply_text(
            f"{E_REDEEM} <b>Redeem Code Manager</b>\n{DS}\n"
            f"Total Codes:  <code>{len(codes)}</code>\n"
            f"Active:       <code>{active}</code>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )

async def cb_admin_code_create(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    if not await _ag(q): return
    await q.answer()
    st(uid)["step"] = "await_code_create"
    try:
        await q.edit_message_text(
            f"{E_REDEEM} <b>Create Redeem Code</b>\n{DS}\n"
            f"Format:\n<code>CODE PLAN OPS DURATION MAX_USES</code>\n\n"
            f"Examples:\n"
            f"<code>LAZFREE FreePass 10 1d 500</code>\n"
            f"<code>WELCOME2026 Premium 50 7d 100</code>\n"
            f"<code>UNLIMITED Pro 200 30d 0</code>  ← 0 = unlimited uses\n\n"
            f"Or send <code>RANDOM</code> as code to auto-generate.",
            parse_mode="HTML", reply_markup=kb_back("admin_codes")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_REDEEM} <b>Create Redeem Code</b>\n{DS}\n"
            f"Format:\n<code>CODE PLAN OPS DURATION MAX_USES</code>\n\n"
            f"Examples:\n"
            f"<code>LAZFREE FreePass 10 1d 500</code>\n"
            f"<code>WELCOME2026 Premium 50 7d 100</code>\n"
            f"<code>UNLIMITED Pro 200 30d 0</code>  ← 0 = unlimited uses\n\n"
            f"Or send <code>RANDOM</code> as code to auto-generate.",
            parse_mode="HTML", reply_markup=kb_back("admin_codes")
        )

async def cb_admin_code_list(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    codes = NDB.get("redeem_codes", {})
    if not codes:
        try:
            await q.edit_message_text(f"{E_INFO} No redeem codes yet.", reply_markup=kb_back("admin_codes"))
        except Exception:
            await q.message.reply_text(f"{E_INFO} No redeem codes yet.", reply_markup=kb_back("admin_codes"))
        return
    lines = [f"{E_REDEEM} <b>All Codes ({len(codes)})</b>", DS]
    for code, r in list(codes.items())[:20]:
        status = f"{E_ACTIVE}" if r.get("status") == "active" else f"{E_DEAD}"
        uses   = r.get("uses", 0)
        maxu   = r.get("max_uses", 0)
        maxu_s = "∞" if maxu == 0 else str(maxu)
        lines.append(f"{status} <code>{html.escape(code)}</code> — {html.escape(str(r.get('plan','?')))} | {html.escape(str(r.get('duration_label','?')))} | {uses}/{maxu_s}")
    if len(codes) > 20:
        lines.append(f"<i>...+{len(codes)-20} more</i>")
    lines.append(f"\n<i>{CREDIT}</i>")
    try:
        await q.edit_message_text(
            "\n".join(lines), parse_mode="HTML",
            reply_markup=kb_back("admin_codes")
        )
    except Exception:
        await q.message.reply_text(
            "\n".join(lines), parse_mode="HTML",
            reply_markup=kb_back("admin_codes")
        )

async def cb_admin_code_toggle(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    if not await _ag(q): return
    await q.answer()
    st(uid)["step"] = "admin_code_toggle"
    try:
        await q.edit_message_text(
            f"{E_EDIT} <b>Toggle Code Status</b>\n{DS}\nSend the code name to toggle active/inactive:",
            parse_mode="HTML", reply_markup=kb_back("admin_codes")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_EDIT} <b>Toggle Code Status</b>\n{DS}\nSend the code name to toggle active/inactive:",
            parse_mode="HTML", reply_markup=kb_back("admin_codes")
        )

async def cb_admin_code_delete(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    if not await _ag(q): return
    await q.answer()
    st(uid)["step"] = "admin_code_delete"
    try:
        await q.edit_message_text(
            f"{E_TRASH} <b>Delete Redeem Code</b>\n{DS}\nSend the code name to delete:",
            parse_mode="HTML", reply_markup=kb_back("admin_codes")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_TRASH} <b>Delete Redeem Code</b>\n{DS}\nSend the code name to delete:",
            parse_mode="HTML", reply_markup=kb_back("admin_codes")
        )

async def cb_admin_code_history(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    codes  = NDB.get("redeem_codes", {})
    all_rx = []
    for code, r in codes.items():
        for rx in r.get("redemptions", [])[-5:]:
            all_rx.append((rx.get("ts", 0), code, rx.get("uid", "?")))
    all_rx.sort(reverse=True)
    if not all_rx:
        try:
            await q.edit_message_text(f"{E_INFO} No redemptions yet.", reply_markup=kb_back("admin_codes"))
        except Exception:
            await q.message.reply_text(f"{E_INFO} No redemptions yet.", reply_markup=kb_back("admin_codes"))
        return
    lines = [f"{E_STATS} <b>Recent Redemptions</b>", DS]
    for ts, code, uid_r in all_rx[:20]:
        dt = datetime.fromtimestamp(ts).strftime("%d %b %H:%M")
        lines.append(f"<code>{html.escape(dt)}</code> — <code>{html.escape(code)}</code> by <code>{html.escape(str(uid_r))}</code>")
    lines.append(f"\n<i>{CREDIT}</i>")
    try:
        await q.edit_message_text(
            "\n".join(lines), parse_mode="HTML",
            reply_markup=kb_back("admin_codes")
        )
    except Exception:
        await q.message.reply_text(
            "\n".join(lines), parse_mode="HTML",
            reply_markup=kb_back("admin_codes")
        )

# ── Referral Settings ────────────────────────────
async def cb_admin_ref_settings(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    cfg = NDB.get("referral_settings", {})
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("Configure Rewards",   callback_data="admin_ref_config"),
         InlineKeyboardButton("Toggle Program",      callback_data="admin_ref_toggle")],
        [InlineKeyboardButton("View Stats",          callback_data="admin_ref_stats")],
        [InlineKeyboardButton("Back",               callback_data="admin_panel")],
    ])
    enabled = f"{E_ACTIVE} Enabled" if cfg.get("enabled", True) else f"{E_DEAD} Disabled"
    try:
        await q.edit_message_text(
            f"{E_REF} <b>Referral System Settings</b>\n{DS}\n"
            f"Status:        {enabled}\n"
            f"Reward Days:   <code>{cfg.get('reward_days', 1)}</code>\n"
            f"Reward Ops:    <code>{cfg.get('reward_ops', 10)}</code>\n"
            f"Max Per User:  <code>{cfg.get('max_reward_per_user', 0) or 'Unlimited'}</code>\n"
            f"Qualify On:    <code>{html.escape(str(cfg.get('qualify_on','first_swap')))}</code>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )
    except Exception:
        await q.message.reply_text(
            f"{E_REF} <b>Referral System Settings</b>\n{DS}\n"
            f"Status:        {enabled}\n"
            f"Reward Days:   <code>{cfg.get('reward_days', 1)}</code>\n"
            f"Reward Ops:    <code>{cfg.get('reward_ops', 10)}</code>\n"
            f"Max Per User:  <code>{cfg.get('max_reward_per_user', 0) or 'Unlimited'}</code>\n"
            f"Qualify On:    <code>{html.escape(str(cfg.get('qualify_on','first_swap')))}</code>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )

async def cb_admin_ref_config(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    if not await _ag(q): return
    await q.answer()
    st(uid)["step"] = "admin_ref_config"
    try:
        await q.edit_message_text(
            f"{E_REF} <b>Configure Referral Rewards</b>\n{DS}\n"
            f"Send: <code>REWARD_DAYS REWARD_OPS MAX_PER_USER</code>\n"
            f"Example: <code>1 10 0</code>  ← 1 day, 10 ops, unlimited\n"
            f"Use 0 for unlimited max rewards.",
            parse_mode="HTML", reply_markup=kb_back("admin_ref_settings")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_REF} <b>Configure Referral Rewards</b>\n{DS}\n"
            f"Send: <code>REWARD_DAYS REWARD_OPS MAX_PER_USER</code>\n"
            f"Example: <code>1 10 0</code>  ← 1 day, 10 ops, unlimited\n"
            f"Use 0 for unlimited max rewards.",
            parse_mode="HTML", reply_markup=kb_back("admin_ref_settings")
        )

async def cb_admin_ref_toggle(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    cfg = NDB.setdefault("referral_settings", {})
    cfg["enabled"] = not cfg.get("enabled", True)
    save_ndb()
    status = "Enabled" if cfg["enabled"] else "Disabled"
    audit(q.from_user.id, "ref_toggle", status)
    try:
        await q.edit_message_text(
            f"{E_OK} Referral program: <b>{html.escape(status)}</b>",
            parse_mode="HTML", reply_markup=kb_back("admin_ref_settings")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_OK} Referral program: <b>{html.escape(status)}</b>",
            parse_mode="HTML", reply_markup=kb_back("admin_ref_settings")
        )

async def cb_admin_ref_stats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    refs  = NDB.get("referrals", {})
    total = len(refs)
    qual  = sum(1 for r in refs.values() if r.get("qualified"))
    rews  = sum(r.get("reward_count", 0) for r in refs.values())
    try:
        await q.edit_message_text(
            f"{E_STATS} <b>Referral Stats</b>\n{DS}\n"
            f"Total Registered: <code>{total}</code>\n"
            f"Qualified:        <code>{qual}</code>\n"
            f"Rewards Issued:   <code>{rews}</code>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb_back("admin_ref_settings")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_STATS} <b>Referral Stats</b>\n{DS}\n"
            f"Total Registered: <code>{total}</code>\n"
            f"Qualified:        <code>{qual}</code>\n"
            f"Rewards Issued:   <code>{rews}</code>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb_back("admin_ref_settings")
        )

# ── Audit Logs ───────────────────────────────────
async def cb_admin_audit(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    logs = NDB.get("audit_logs", [])
    if not logs:
        try:
            await q.edit_message_text(f"{E_INFO} No audit logs yet.", reply_markup=kb_back("admin_panel"))
        except Exception:
            await q.message.reply_text(f"{E_INFO} No audit logs yet.", reply_markup=kb_back("admin_panel"))
        return
    lines = [f"{E_AUDIT} <b>Audit Log (last {min(20,len(logs))})</b>", DS]
    for entry in logs[:20]:
        lines.append(f"<code>{html.escape(str(entry.get('ts','')))}</code> — <code>{html.escape(str(entry.get('action','')))}</code> by <code>{html.escape(str(entry.get('admin','?')))}</code>")
        if entry.get("detail"):
            lines.append(f"  <i>{html.escape(str(entry['detail']))}</i>")
    lines.append(f"\n<i>{CREDIT}</i>")
    try:
        await q.edit_message_text(
            "\n".join(lines), parse_mode="HTML",
            reply_markup=kb_back("admin_panel")
        )
    except Exception:
        await q.message.reply_text(
            "\n".join(lines), parse_mode="HTML",
            reply_markup=kb_back("admin_panel")
        )

# ── Admin User Management ────────────────────────
async def cb_admin_users(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    total  = len(DB.get("users", {}))
    active = sum(1 for u in DB.get("users", {}).values()
                 if u.get("expires", 0) == -1 or time.time() < u.get("expires", 0))
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("Grant",          callback_data="admin_grant"),
         InlineKeyboardButton("Revoke",         callback_data="admin_revoke")],
        [InlineKeyboardButton("List All",       callback_data="admin_list_users"),
         InlineKeyboardButton(f"{B_SEARCH} Check", callback_data="admin_check_user")],
        [InlineKeyboardButton("Back",           callback_data="admin_panel")],
    ])
    try:
        await q.edit_message_text(
            f"{E_USERS} <b>User Management</b>\n{DS}\n"
            f"Total: <code>{total}</code> | Active: <code>{active}</code>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )
    except Exception:
        await q.message.reply_text(
            f"{E_USERS} <b>User Management</b>\n{DS}\n"
            f"Total: <code>{total}</code> | Active: <code>{active}</code>\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb
        )

async def cb_admin_grant(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    st(q.from_user.id)["step"] = "admin_grant"
    await q.answer()
    try:
        await q.edit_message_text(
            f"{E_ADMIN} <b>Grant Access</b>\n{DS}\n"
            f"Send: <code>USER_ID DAYS PLAN_NAME</code>\n"
            f"Examples:\n<code>123456 7 Basic</code>\n<code>123456 30 Pro</code>\n<code>123456 -1 Lifetime</code>\n"
            f"<i>Use -1 for lifetime</i>",
            parse_mode="HTML", reply_markup=kb_back("admin_panel")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_ADMIN} <b>Grant Access</b>\n{DS}\n"
            f"Send: <code>USER_ID DAYS PLAN_NAME</code>\n"
            f"Examples:\n<code>123456 7 Basic</code>\n<code>123456 30 Pro</code>\n<code>123456 -1 Lifetime</code>\n"
            f"<i>Use -1 for lifetime</i>",
            parse_mode="HTML", reply_markup=kb_back("admin_panel")
        )

async def cb_admin_revoke(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    st(q.from_user.id)["step"] = "admin_revoke"
    await q.answer()
    try:
        await q.edit_message_text(
            f"{E_ADMIN} Send Telegram user ID to revoke:",
            parse_mode="HTML", reply_markup=kb_back("admin_panel")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_ADMIN} Send Telegram user ID to revoke:",
            parse_mode="HTML", reply_markup=kb_back("admin_panel")
        )

async def cb_admin_list_users(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    await q.answer()
    users = DB.get("users", {})
    if not users:
        try:
            await q.edit_message_text(f"{E_INFO} No users yet.", reply_markup=kb_main(q.from_user.id))
        except Exception:
            await q.message.reply_text(f"{E_INFO} No users yet.", reply_markup=kb_main(q.from_user.id))
        return
    lines = [f"{E_ADMIN} <b>All Users ({len(users)})</b>", DS]
    for uid_s, u in list(users.items())[:20]:
        exp     = u.get("expires", 0)
        exp_str = "∞" if exp == -1 else ("Expired" if time.time() > exp else
                   datetime.fromtimestamp(exp).strftime("%d %b"))
        lines.append(f"<code>{html.escape(str(uid_s))}</code> — {html.escape(str(u.get('plan','?')))} — <code>{html.escape(exp_str)}</code>")
    if len(users) > 20:
        lines.append(f"<i>...+{len(users)-20} more</i>")
    lines.append(f"\n<i>{CREDIT}</i>")
    try:
        await q.edit_message_text(
            "\n".join(lines), parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data="admin_panel")]])
        )
    except Exception:
        await q.message.reply_text(
            "\n".join(lines), parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data="admin_panel")]])
        )

async def cb_admin_check_user(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    st(q.from_user.id)["step"] = "admin_check"
    await q.answer()
    try:
        await q.edit_message_text(
            f"{E_ADMIN} Send user ID to check:",
            parse_mode="HTML", reply_markup=kb_back("admin_panel")
        )
    except Exception:
        await q.message.reply_text(
            f"{E_ADMIN} Send user ID to check:",
            parse_mode="HTML", reply_markup=kb_back("admin_panel")
        )

async def cb_admin_broadcast(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await _ag(q): return
    st(q.from_user.id)["step"] = "admin_broadcast"
    await q.answer()
    try:
        await q.edit_message_text(
            f"📢 <b>Broadcast</b>\n{DS}\nSend the message to broadcast to all users:",
            parse_mode="HTML", reply_markup=kb_back("admin_panel")
        )
    except Exception:
        await q.message.reply_text(
            f"📢 <b>Broadcast</b>\n{DS}\nSend the message to broadcast to all users:",
            parse_mode="HTML", reply_markup=kb_back("admin_panel")
        )

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# MESSAGE HANDLER — ORIGINAL STEPS PRESERVED + NEW
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
async def on_msg(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid  = update.effective_user.id
    s    = st(uid)
    text = update.message.text.strip()
    step = s.get("step", "idle")

    async def verify_and_store(role):
        msg = await update.message.reply_text(f"{E_LOAD} Verifying session...")
        sid, uid_str, err = _parse_sid(text)
        if err:
            await msg.edit_text(
                f"{E_ERR} <b>Invalid format</b>\n<code>{html.escape(str(err))}</code>",
                parse_mode="HTML", reply_markup=kb_main(uid)
            )
            return
        px   = get_proxy(uid, sid)
        info = ig_verify(sid, px)
        if info:
            DB.setdefault("accounts", {}).setdefault(str(uid), {})[role] = {
                **info, "sid": sid, "uid_str": uid_str
            }
            save_db()
            followers = info.get("followers", 0)
            if followers >= 1_000_000:
                f_disp = f"{followers/1_000_000:.1f}M"
            elif followers >= 1_000:
                f_disp = f"{followers/1_000:.1f}K"
            else:
                f_disp = str(followers)
            fn = html.escape(info.get("full_name", "") or info["username"])
            u  = html.escape(info["username"])
            login_txt = (
                f"{E_OK} <b>Account Connected</b>\n{DS}\n"
                f"<b>{fn}</b>\n"
                f"<code>@{u}</code>\n"
                f"{DS}\n"
                f"<b>{info['posts']}</b> posts  ·  <b>{f_disp}</b> followers  ·  <b>0</b> following\n\n"
                f"{E_ACTIVE} Account Active"
            )
            try:
                await msg.edit_text(login_txt, parse_mode="HTML")
            except:
                await update.message.reply_text(login_txt, parse_mode="HTML")
            await update.message.reply_text(
                home_text(uid), parse_mode="HTML", reply_markup=kb_main(uid)
            )
        else:
            await msg.edit_text(
                f"{E_ERR} <b>Session rejected by Instagram</b>\n{DS}\n"
                f"• Session expired — log out &amp; back in\n"
                f"• Copy full value, no spaces\n"
                f"• Try without proxy\n\n<i>{CREDIT}</i>",
                parse_mode="HTML", reply_markup=kb_main(uid)
            )

    # ── ORIGINAL SESSION STEPS ─────────────────────
    if step == "await_main_sess":
        s["step"] = "idle"
        await verify_and_store("main")

    elif step == "await_tgt_sess":
        s["step"] = "idle"
        await verify_and_store("target")

    # ── ORIGINAL PROXY ─────────────────────────────
    elif step == "await_proxy":
        s["step"] = "idle"
        raw = [l.strip() for l in text.splitlines() if l.strip()]
        vp  = []
        for p in raw:
            if p.startswith(("http://","https://","socks5://","socks4://")): vp.append(p)
            elif re.match(r"\d+\.\d+\.\d+\.\d+:\d+", p): vp.append("http://" + p)
        DB.setdefault("proxies", {})[str(uid)] = vp
        save_db()
        await update.message.reply_text(f"{E_OK} <code>{len(vp)}</code> proxies loaded.", parse_mode="HTML", reply_markup=kb_main(uid))

    # ── ORIGINAL SETTINGS STEPS ────────────────────
    elif step == "await_delay":
        s["step"] = "idle"
        parts = text.split()
        try:
            mn, mx = float(parts[0]), float(parts[1])
            user_settings(uid)
            DB["settings"][str(uid)]["delay_min"] = round(max(0.5, mn), 1)
            DB["settings"][str(uid)]["delay_max"] = round(max(mn, mx), 1)
            save_db()
            await update.message.reply_text(f"{E_OK} Delay: <code>{mn}–{mx}s</code>", parse_mode="HTML", reply_markup=kb_main(uid))
        except:
            await update.message.reply_text(f"{E_ERR} Send two numbers: <code>1.5 3.0</code>", reply_markup=kb_main(uid))

    elif step == "await_retries":
        s["step"] = "idle"
        try:
            n = max(1, min(10, int(text.strip())))
            user_settings(uid)
            DB["settings"][str(uid)]["retries"] = n
            save_db()
            await update.message.reply_text(f"{E_OK} Retries: <code>{n}</code>", parse_mode="HTML", reply_markup=kb_main(uid))
        except:
            await update.message.reply_text(f"{E_ERR} Enter a number 1–10.", reply_markup=kb_main(uid))

    elif step == "await_webhook":
        s["step"] = "idle"
        wh = text.strip()
        user_settings(uid)
        if wh.lower() == "clear":
            DB["settings"][str(uid)]["webhook"] = ""
            save_db()
            await update.message.reply_text(f"{E_OK} Webhook cleared.", reply_markup=kb_main(uid))
        elif wh.startswith("http"):
            DB["settings"][str(uid)]["webhook"] = wh
            save_db()
            await update.message.reply_text(f"{E_OK} Webhook set:\n<code>{wh}</code>", parse_mode="HTML", reply_markup=kb_main(uid))
        else:
            await update.message.reply_text(f"{E_ERR} Invalid URL.", reply_markup=kb_main(uid))

    # ── NEW: REDEEM CODE ────────────────────────────
    elif step == "await_redeem_code":
        s["step"] = "idle"
        if not rate_ok(uid, "redeem", 5):
            await update.message.reply_text(f"{E_WARN} Slow down — try again in a few seconds.", reply_markup=kb_main(uid))
            return
        ok, result = redeem_code(uid, text)
        if ok:
            await update.message.reply_text(
                f"{E_OK} <b>Redeem Successful</b>\n{DS}\n"
                f"Code:      <code>{text.strip().upper()}</code>\n"
                f"Plan:      <b>{result['plan']}</b>\n"
                f"Duration:  <code>{result['duration_label']}</code>\n"
                f"Ops:       <code>{result['ops']}</code>\n\n"
                f"<i>{CREDIT}</i>",
                parse_mode="HTML", reply_markup=kb_main(uid)
            )
            _try_qualify(uid)
        else:
            await update.message.reply_text(
                f"{E_ERR} <b>Redeem Failed</b>\n{DS}\n{result}\n\n<i>{CREDIT}</i>",
                parse_mode="HTML", reply_markup=kb_main(uid)
            )

    # ── NEW: LICENSE KEY ────────────────────────────
    elif step == "await_license_key":
        s["step"] = "idle"
        if not rate_ok(uid, "license", 5):
            await update.message.reply_text(f"{E_WARN} Slow down — try again in a few seconds.", reply_markup=kb_main(uid))
            return
        ok, result = redeem_license(uid, text)
        if ok:
            exp = datetime.fromtimestamp(result["expires_at"]).strftime("%d %b %Y %H:%M")
            await update.message.reply_text(
                f"{E_OK} <b>License Activated</b>\n{DS}\n"
                f"Plan:      <b>{result['plan']}</b>\n"
                f"Duration:  <code>{result['duration_label']}</code>\n"
                f"Expires:   <code>{exp}</code>\n\n"
                f"<i>{CREDIT}</i>",
                parse_mode="HTML", reply_markup=kb_main(uid)
            )
            _try_qualify(uid)
        else:
            await update.message.reply_text(
                f"{E_ERR} <b>License Invalid</b>\n{DS}\n{result}\n\n<i>{CREDIT}</i>",
                parse_mode="HTML", reply_markup=kb_main(uid)
            )

    # ── NEW: ADMIN KEY GENERATION QTY ──────────────
    elif step == "await_gen_qty" and is_admin(uid):
        s["step"] = "idle"
        try:
            qty  = max(1, min(100, int(text.strip())))
            info = s.get("gen_plan", {})
            keys = create_license(
                info["plan"], info["ops"], info["dur_secs"], info["dur_label"], uid, qty
            )
            audit(uid, "keys_generated", f"{qty}x {info['plan']} [{info['dur_label']}]")
            msg = await update.message.reply_text(f"{E_LOAD} Generating {qty} key(s)...")
            lines = [f"{E_GEN} <b>{qty} Key(s) Generated</b>\n{DS}", f"Plan: <b>{info['plan']}</b> | {info['dur_label']} | {info['ops']} ops\n{DS}"]
            for k in keys:
                lines.append(f"<code>{k}</code>")
            await msg.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=kb_main(uid))
        except Exception as e:
            await update.message.reply_text(f"{E_ERR} Error: <code>{e}</code>", reply_markup=kb_main(uid))

    # ── NEW: ADMIN CUSTOM PLAN ──────────────────────
    elif step == "await_custom_plan" and is_admin(uid):
        s["step"] = "idle"
        try:
            parts = text.strip().split()
            plan_name = parts[0]
            ops       = int(parts[1])
            dur_str   = parts[2]
            qty       = int(parts[3]) if len(parts) > 3 else 1
            dur_secs, dur_label = parse_duration(dur_str)
            if dur_secs is None:
                await update.message.reply_text(f"{E_ERR} {dur_label}", reply_markup=kb_main(uid)); return
            keys = create_license(plan_name, ops, dur_secs, dur_label, uid, min(qty, 100))
            audit(uid, "keys_custom_generated", f"{qty}x {plan_name}")
            lines = [f"{E_GEN} <b>{len(keys)} Custom Key(s)</b>\n{DS}",
                     f"Plan: <b>{plan_name}</b> | {dur_label} | {ops} ops\n{DS}"]
            for k in keys:
                lines.append(f"<code>{k}</code>")
            await update.message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=kb_main(uid))
        except Exception as e:
            await update.message.reply_text(f"{E_ERR} Format: <code>NAME OPS DURATION QTY</code>\n<code>{e}</code>", reply_markup=kb_main(uid))

    # ── NEW: ADMIN CODE CREATION ────────────────────
    elif step == "await_code_create" and is_admin(uid):
        s["step"] = "idle"
        try:
            parts   = text.strip().split()
            code_in = parts[0]
            if code_in.upper() == "RANDOM":
                code_in = "LAZ" + secrets.token_hex(4).upper()
            plan_n  = parts[1]
            ops     = int(parts[2])
            dur_str = parts[3]
            max_u   = int(parts[4]) if len(parts) > 4 else 0
            dur_secs, dur_label = parse_duration(dur_str)
            if dur_secs is None:
                await update.message.reply_text(f"{E_ERR} {dur_label}", reply_markup=kb_main(uid)); return
            ok, result = create_redeem_code(code_in, plan_n, dur_secs, dur_label, ops, max_u, uid)
            if ok:
                audit(uid, "code_created", code_in)
                maxu_s = "Unlimited" if max_u == 0 else str(max_u)
                await update.message.reply_text(
                    f"{E_OK} <b>Redeem Code Created</b>\n{DS}\n"
                    f"Code:      <code>{code_in.upper()}</code>\n"
                    f"Plan:      <b>{plan_n}</b>\n"
                    f"Ops:       <code>{ops}</code>\n"
                    f"Duration:  <code>{dur_label}</code>\n"
                    f"Max Uses:  <code>{maxu_s}</code>\n\n<i>{CREDIT}</i>",
                    parse_mode="HTML", reply_markup=kb_main(uid)
                )
            else:
                await update.message.reply_text(f"{E_ERR} {result}", reply_markup=kb_main(uid))
        except Exception as e:
            await update.message.reply_text(f"{E_ERR} Format: <code>CODE PLAN OPS DURATION MAX_USES</code>\n<code>{e}</code>", reply_markup=kb_main(uid))

    # ── NEW: ADMIN CODE TOGGLE ──────────────────────
    elif step == "admin_code_toggle" and is_admin(uid):
        s["step"] = "idle"
        code = text.strip().upper()
        rec  = NDB.get("redeem_codes", {}).get(code)
        if not rec:
            await update.message.reply_text(f"{E_ERR} Code <code>{code}</code> not found.", parse_mode="HTML", reply_markup=kb_main(uid)); return
        rec["status"] = "inactive" if rec["status"] == "active" else "active"
        save_ndb()
        audit(uid, "code_toggle", f"{code} -> {rec['status']}")
        await update.message.reply_text(
            f"{E_OK} Code <code>{code}</code> is now <b>{rec['status']}</b>.", parse_mode="HTML", reply_markup=kb_main(uid)
        )

    # ── NEW: ADMIN CODE DELETE ──────────────────────
    elif step == "admin_code_delete" and is_admin(uid):
        s["step"] = "idle"
        code = text.strip().upper()
        if code in NDB.get("redeem_codes", {}):
            del NDB["redeem_codes"][code]
            save_ndb()
            audit(uid, "code_deleted", code)
            await update.message.reply_text(f"{E_OK} Code <code>{code}</code> deleted.", parse_mode="HTML", reply_markup=kb_main(uid))
        else:
            await update.message.reply_text(f"{E_ERR} Code not found.", reply_markup=kb_main(uid))

    # ── NEW: ADMIN KEY SEARCH ───────────────────────
    elif step == "admin_key_search" and is_admin(uid):
        s["step"] = "idle"
        query = text.strip().upper()
        matches = {k: v for k, v in NDB.get("licenses", {}).items() if query in k}
        if not matches:
            await update.message.reply_text(f"{E_INFO} No keys matching <code>{query}</code>.", parse_mode="HTML", reply_markup=kb_main(uid)); return
        txt = _fmt_key_list(matches, limit=10)
        await update.message.reply_text(
            f"{E_SEARCH} <b>Key Search: <code>{query}</code></b>\n{DS}\n{txt}\n\n<i>{CREDIT}</i>",
            parse_mode="HTML", reply_markup=kb_main(uid)
        )

    # ── NEW: ADMIN REF CONFIG ───────────────────────
    elif step == "admin_ref_config" and is_admin(uid):
        s["step"] = "idle"
        try:
            parts = text.strip().split()
            days  = int(parts[0])
            ops   = int(parts[1])
            maxr  = int(parts[2]) if len(parts) > 2 else 0
            cfg   = NDB.setdefault("referral_settings", {})
            cfg["reward_days"]          = days
            cfg["reward_ops"]           = ops
            cfg["max_reward_per_user"]  = maxr
            save_ndb()
            audit(uid, "ref_config", f"{days}d {ops}ops max{maxr}")
            await update.message.reply_text(
                f"{E_OK} Referral rewards updated:\n"
                f"+{days} day(s) | +{ops} ops | Max: {maxr or 'unlimited'}",
                parse_mode="HTML", reply_markup=kb_main(uid)
            )
        except:
            await update.message.reply_text(f"{E_ERR} Format: <code>DAYS OPS MAX</code>", reply_markup=kb_main(uid))

    # ── ORIGINAL ADMIN STEPS ───────────────────────
    elif step == "admin_grant" and is_admin(uid):
        s["step"] = "idle"
        try:
            parts   = text.strip().split()
            tgt_id  = str(int(parts[0]))
            days    = int(parts[1])
            plan    = " ".join(parts[2:]) if len(parts) > 2 else "Pro"
            expires = -1 if days == -1 else time.time() + days * 86400
            DB.setdefault("users", {})[tgt_id] = {
                "plan": plan, "expires": expires,
                "joined_channel": True, "granted_by": str(uid),
            }
            save_db()
            audit(uid, "grant", f"{tgt_id} {plan} {days}d")
            exp_str = "Lifetime" if expires == -1 else f"{days} days"
            await update.message.reply_text(
                f"{E_OK} Granted <code>{plan}</code> ({exp_str}) to <code>{tgt_id}</code>.",
                parse_mode="HTML", reply_markup=kb_main(uid)
            )
            try:
                exp_display = "Lifetime" if expires == -1 else datetime.fromtimestamp(expires).strftime("%d %b %Y %H:%M")
                await ctx.bot.send_message(
                    int(tgt_id),
                    f"{E_OK} <b>Your {BRAND} access has been granted!</b>\n{DS}\n"
                    f"Plan:    <b>{plan}</b>\n"
                    f"Expires: <code>{exp_display}</code>\n\n"
                    f"Use /start to begin.\n\n<i>{CREDIT}</i>",
                    parse_mode="HTML"
                )
            except: pass
        except Exception as e:
            await update.message.reply_text(f"{E_ERR} Format: <code>USER_ID DAYS PLAN</code>\nError: {e}", reply_markup=kb_main(uid))

    elif step == "admin_revoke" and is_admin(uid):
        s["step"] = "idle"
        try:
            tgt_id = str(int(text.strip()))
            if tgt_id in DB.get("users", {}):
                del DB["users"][tgt_id]
                save_db()
                audit(uid, "revoke", tgt_id)
                await update.message.reply_text(f"{E_OK} <code>{tgt_id}</code> revoked.", parse_mode="HTML", reply_markup=kb_main(uid))
                try:
                    await ctx.bot.send_message(int(tgt_id),
                        f"{E_ERR} <b>Your {BRAND} subscription has been revoked.</b>\nContact admin for renewal.\n\n<i>{CREDIT}</i>",
                        parse_mode="HTML")
                except: pass
            else:
                await update.message.reply_text(f"{E_ERR} User not found.", reply_markup=kb_main(uid))
        except:
            await update.message.reply_text(f"{E_ERR} Invalid ID.", reply_markup=kb_main(uid))

    elif step == "admin_check" and is_admin(uid):
        s["step"] = "idle"
        try:
            tgt_id = str(int(text.strip()))
            u = DB.get("users", {}).get(tgt_id)
            if not u:
                await update.message.reply_text(f"{E_INFO} No subscription found for <code>{tgt_id}</code>.", parse_mode="HTML", reply_markup=kb_main(uid)); return
            exp     = u.get("expires", 0)
            exp_str = "∞" if exp == -1 else datetime.fromtimestamp(exp).strftime("%d %b %Y %H:%M")
            status  = "Active" if (exp == -1 or time.time() < exp) else "Expired"
            # Also check license redemptions
            keys_redeemed = NDB.get("license_redemptions", {}).get(tgt_id, [])
            codes_redeemed = NDB.get("code_redemptions", {}).get(tgt_id, [])
            await update.message.reply_text(
                f"{E_ADMIN} <b>User Info</b>\n{DS}\n"
                f"ID:      <code>{tgt_id}</code>\n"
                f"Plan:    <b>{u.get('plan','?')}</b>\n"
                f"Status:  <code>{status}</code>\n"
                f"Expires: <code>{exp_str}</code>\n"
                f"Granted: <code>{u.get('granted_by','?')}</code>\n"
                f"Keys:    <code>{len(keys_redeemed)}</code>\n"
                f"Codes:   <code>{len(codes_redeemed)}</code>\n\n<i>{CREDIT}</i>",
                parse_mode="HTML", reply_markup=kb_main(uid)
            )
        except:
            await update.message.reply_text(f"{E_ERR} Invalid ID.", reply_markup=kb_main(uid))

    elif step == "admin_broadcast" and is_admin(uid):
        s["step"] = "idle"
        users     = list(DB.get("users", {}).keys())
        sent = failed = 0
        bcast_msg = await update.message.reply_text(f"{E_LOAD} Broadcasting to {len(users)} users...")
        for uid_s in users:
            try:
                await ctx.bot.send_message(
                    int(uid_s),
                    f"📢 <b>{BRAND} — Announcement</b>\n{DS}\n{text}\n\n<i>{CREDIT}</i>",
                    parse_mode="HTML"
                )
                sent += 1
            except: failed += 1
            await asyncio.sleep(0.1)
        audit(uid, "broadcast", f"{sent} sent")
        await bcast_msg.edit_text(
            f"{E_OK} Broadcast complete — <code>{sent}</code> sent, <code>{failed}</code> failed.",
            reply_markup=kb_main(uid)
        )

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# MAIN
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def main():
    print(f"{BRAND} starting... {CREDIT}")
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))

    # ── All callback handlers ──────────────────────
    CB = {
        # ── Original callbacks (all preserved) ──
        "sess_menu":          cb_sess_menu,
        "set_main_sess":      cb_set_main_sess,
        "set_tgt_sess":       cb_set_tgt_sess,
        "view_accounts":      cb_view_accounts,
        "clear_accounts":     cb_clear_accounts,
        "proxy_menu":         cb_proxy_menu,
        "proxy_add":          cb_proxy_add,
        "proxy_clear":        cb_proxy_clear,
        "swap_menu":          cb_swap_menu,
        "exec_swap":          cb_exec_swap,
        "settings_menu":      cb_settings_menu,
        "set_delay":          cb_set_delay,
        "set_retries":        cb_set_retries,
        "set_webhook":        cb_set_webhook,
        "view_sub":           cb_view_sub,
        "history":            cb_history,
        "admin_panel":        cb_admin_panel,
        "admin_grant":        cb_admin_grant,
        "admin_revoke":       cb_admin_revoke,
        "admin_list_users":   cb_admin_list_users,
        "admin_check_user":   cb_admin_check_user,
        "admin_broadcast":    cb_admin_broadcast,
        "back":               cb_back,
        # ── New callbacks ──
        "user_redeem":        cb_user_redeem,
        "user_license":       cb_user_license,
        "user_referral":      cb_user_referral,
        "ref_history":        cb_ref_history,
        "admin_stats":        cb_admin_stats,
        "admin_users":        cb_admin_users,
        "admin_gen_keys":     cb_admin_gen_keys,
        "gen_plan_basic":     cb_gen_plan_basic,
        "gen_plan_standard":  cb_gen_plan_standard,
        "gen_plan_premium":   cb_gen_plan_premium,
        "gen_plan_ultimate":  cb_gen_plan_ultimate,
        "gen_plan_custom":    cb_gen_plan_custom,
        "admin_manage_keys":  cb_admin_manage_keys,
        "admin_keys_active":  cb_admin_keys_active,
        "admin_keys_used":    cb_admin_keys_used,
        "admin_keys_unused":  cb_admin_keys_unused,
        "admin_keys_revoked": cb_admin_keys_revoked,
        "admin_key_search":   cb_admin_key_search,
        "admin_key_export":   cb_admin_key_export,
        "admin_codes":        cb_admin_codes,
        "admin_code_create":  cb_admin_code_create,
        "admin_code_list":    cb_admin_code_list,
        "admin_code_toggle":  cb_admin_code_toggle,
        "admin_code_delete":  cb_admin_code_delete,
        "admin_code_history": cb_admin_code_history,
        "admin_ref_settings": cb_admin_ref_settings,
        "admin_ref_config":   cb_admin_ref_config,
        "admin_ref_toggle":   cb_admin_ref_toggle,
        "admin_ref_stats":    cb_admin_ref_stats,
        "admin_audit":        cb_admin_audit,
        "verify_channel":     cb_verify_channel,
    }
    for key, fn in CB.items():
        app.add_handler(CallbackQueryHandler(fn, pattern=f"^{key}$"))

    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_msg))
    print("Online.")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    keep_alive()
    main()
