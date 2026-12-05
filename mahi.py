import asyncio
import base64
import io
import json
import logging
import httpx
import random
import re
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from flask import Flask
from threading import Thread

from pathlib import Path
from urllib.parse import unquote
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
)
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters,
)
from telegram.constants import ParseMode
from PIL import Image, ImageDraw, ImageFont

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# ── config ────────────────────────────────────────────────────────────────
TOKEN    = "9071191364:AAEwLt9ifbn60xtUA8_wcT8mDvWsd_FjBxM"
OWNER_ID = 8404630327

SESSIONS_DIR = Path("sessions")
SESSIONS_DIR.mkdir(exist_ok=True)

MAX_WORKERS       = 8      # parallel report threads
REPORT_DELAY_MIN  = 1.2    # seconds between reports per session
REPORT_DELAY_MAX  = 2.8
RETRY_ATTEMPTS    = 3      # retries per failed report
REQUEST_TIMEOUT   = 15     # httpx / instagrapi timeout

REPORT_REASONS = {
    "🚫 Spam":          "spam",
    "😡 Hate Speech":   "hate",
    "🔞 Nudity":        "nudity",
    "⚔️ Violence":      "violence",
    "👊 Bullying":      "bullying",
    "❌ False Info":    "false_info",
    "💸 Scam / Fraud":  "scam",
    "🏷 Impersonation": "impersonation",
    "🧠 Self-Harm":     "self_harm",
    "🚨 Terrorism":     "terrorism",
}

REASON_CODE = {
    "spam":          1,
    "hate":          2,
    "nudity":        8,
    "violence":      9,
    "bullying":      14,
    "false_info":    10,
    "scam":          19,
    "impersonation": 20,
    "self_harm":     13,
    "terrorism":     18,
}

# ── in-memory state ───────────────────────────────────────────────────────
user_sessions: dict[int, list[str]]  = {}
user_proxies:  dict[int, list[str]]  = {}   # uid → ["http://ip:port", ...]
pending:       dict[int, dict]       = {}
_clients:      dict[str, dict]       = {}   # session_id → {sid, uid, proxy, username}
_executor = ThreadPoolExecutor(max_workers=MAX_WORKERS)

def _sess(uid: int)    -> list[str]: return user_sessions.setdefault(uid, [])
def _proxies(uid: int) -> list[str]: return user_proxies.setdefault(uid, [])

# ── proxy helpers ─────────────────────────────────────────────────────────
def _pick_proxy(uid: int) -> dict | None:
    pool = _proxies(uid)
    if not pool:
        return None
    raw = random.choice(pool)
    # normalise — accept ip:port or full scheme://ip:port
    if not raw.startswith("http"):
        raw = f"http://{raw}"
    return {"http://": raw, "https://": raw}

def _instagrapi_proxy(uid: int) -> str | None:
    pool = _proxies(uid)
    if not pool:
        return None
    raw = random.choice(pool)
    if not raw.startswith("http"):
        raw = f"http://{raw}"
    return raw

# ── ig session ────────────────────────────────────────────────────────────
# ── raw IG auth (no instagrapi login) ────────────────────────────────────
def _parse_session(sid: str) -> tuple[dict | None, str | None]:
    sid = sid.strip()
    if sid.startswith("sessionid="):
        sid = sid[len("sessionid="):]
    if any(ord(c) <= 32 or ord(c) >= 127 or c in ';\"\\,' for c in sid):
        return None, "invalid characters in sessionid"
    m = re.fullmatch(r"([1-9][0-9]*)(?::|%3[aA])(.+)", sid)
    if not m:
        return None, "wrong format — must start with user_id + ':' or '%3A'"
    return {"raw": sid, "uid": m.group(1)}, None

def _build_auth_headers(sid: str, uid: str) -> dict:
    tok = base64.b64encode(json.dumps({
        "ds_user_id": uid,
        "sessionid":  sid,
        "should_use_header_over_cookies": True,
    }, separators=(",", ":")).encode()).decode()
    return {
        "Authorization":          f"Bearer IGT:2:{tok}",
        "Cookie":                 f"sessionid={sid}; ds_user_id={uid}",
        "IG-INTENDED-USER-ID":    uid,
        "X-IG-App-ID":            "124024574287414",
        "X-Auth-Type":            "instagram",
        "User-Agent":             "Instagram 453.0.0",
        "Content-Type":           "application/x-www-form-urlencoded",
        "Accept-Encoding":        "identity",
        "X-GraphQL-Client-Library": "pando",
    }

def _ig_get(sid: str, uid: str, url: str, proxy: str | None) -> dict:
    headers = _build_auth_headers(sid, uid)
    proxies = {"http://": proxy, "https://": proxy} if proxy else None
    with httpx.Client(timeout=REQUEST_TIMEOUT, proxies=proxies,
                      follow_redirects=False) as c:
        r = c.get(url, headers=headers)
        r.raise_for_status()
        return r.json()

def _ig_post(sid: str, uid: str, url: str, data: dict,
             proxy: str | None) -> dict:
    headers = _build_auth_headers(sid, uid)
    proxies = {"http://": proxy, "https://": proxy} if proxy else None
    with httpx.Client(timeout=REQUEST_TIMEOUT, proxies=proxies,
                      follow_redirects=False) as c:
        r = c.post(url, data=data, headers=headers)
        r.raise_for_status()
        return r.json()

def ig_load_session(session_id: str, proxy: str | None = None) -> tuple[bool, str]:
    info, err = _parse_session(session_id)
    if err:
        return False, err
    sid = info["raw"]
    uid = info["uid"]
    try:
        body = _ig_get(sid, uid,
                       f"https://i.instagram.com/api/v1/accounts/current_user/?edit=true",
                       proxy)
        user = body.get("user", {})
        username = user.get("username") or uid
        _clients[session_id] = {"sid": sid, "uid": uid, "proxy": proxy,
                                 "username": username}
        return True, username
    except Exception as e:
        return False, str(e)

def ig_fetch_profile(username: str, uid: int = 0) -> dict | None:
    proxy = _instagrapi_proxy(uid) if uid else None
    # pick any loaded session for auth, or go unauthed
    cl = next(iter(_clients.values()), None)
    try:
        if cl:
            sid, ig_uid = cl["sid"], cl["uid"]
            body = _ig_get(sid, ig_uid,
                           f"https://i.instagram.com/api/v1/users/web_profile_info/"
                           f"?username={username}",
                           proxy)
            u = body.get("data", {}).get("user") or {}
        else:
            # unauthenticated web endpoint
            proxies = {"http://": proxy, "https://": proxy} if proxy else None
            with httpx.Client(timeout=REQUEST_TIMEOUT, proxies=proxies,
                               follow_redirects=True) as c:
                r = c.get(
                    f"https://www.instagram.com/{username}/?__a=1&__d=dis",
                    headers={"User-Agent": "Instagram 453.0.0"},
                )
                r.raise_for_status()
                u = r.json().get("graphql", {}).get("user") or {}

        if not u:
            return None

        # normalise between authed + unauthed response shapes
        edge_media = u.get("edge_owner_to_timeline_media") or                      u.get("media") or {}
        return {
            "user_id":    str(u.get("id") or u.get("pk") or ""),
            "username":   u.get("username", username),
            "full_name":  u.get("full_name") or "—",
            "bio":        (u.get("biography") or "").strip(),
            "followers":  (u.get("edge_followed_by") or
                           u.get("follower_count") or {}).get("count", 0),
            "following":  (u.get("edge_follow") or
                           u.get("following_count") or {}).get("count", 0),
            "posts":      (edge_media.get("count") or
                           u.get("media_count") or 0),
            "is_private": bool(u.get("is_private")),
            "is_verified":bool(u.get("is_verified")),
            "pic_url":    u.get("profile_pic_url_hd") or
                          u.get("profile_pic_url") or "",
        }
    except Exception:
        return None

def _report_once(session_id: str, user_id: str, reason_key: str) -> bool:
    cl = _clients.get(session_id)
    if not cl:
        return False
    sid, uid, proxy = cl["sid"], cl["uid"], cl.get("proxy")
    for attempt in range(RETRY_ATTEMPTS):
        try:
            body = _ig_post(sid, uid,
                f"https://i.instagram.com/api/v1/users/{user_id}/flag/",
                {
                    "source_name":    "profile",
                    "reason_id":      str(REASON_CODE.get(reason_key, 1)),
                    "frx_context":    "",
                },
                proxy,
            )
            # IG returns {"status":"ok"} on success
            if body.get("status") == "ok" or body.get("success"):
                return True
            # checkpoint / login wall
            if body.get("message") in ("checkpoint_required", "login_required"):
                return False
            return False
        except httpx.HTTPStatusError as e:
            if e.response.status_code in (401, 403):
                return False   # dead session, stop retrying
            if attempt < RETRY_ATTEMPTS - 1:
                time.sleep(1.5 * (attempt + 1))
        except Exception:
            if attempt < RETRY_ATTEMPTS - 1:
                time.sleep(1.0)
    return False

# ── parallel report engine ────────────────────────────────────────────────
async def mass_report(
    session_ids: list[str],
    user_id: str,
    reason_key: str,
    count: int,
    log_cb,
) -> int:
    if not session_ids:
        return 0

    # distribute count across sessions
    per_session = max(1, count // len(session_ids))
    remainder   = count - per_session * len(session_ids)

    tasks = []
    for i, sid in enumerate(session_ids):
        n = per_session + (1 if i < remainder else 0)
        tasks.append((sid, n))

    done = 0
    loop = asyncio.get_event_loop()

    async def fire_session(sid: str, n: int):
        nonlocal done
        for _ in range(n):
            ok = await loop.run_in_executor(
                _executor, _report_once, sid, user_id, reason_key)
            if ok:
                done += 1
                log_cb(f"✓ …{sid[-6:]}")
            else:
                log_cb(f"✗ …{sid[-6:]}")
            await asyncio.sleep(random.uniform(REPORT_DELAY_MIN, REPORT_DELAY_MAX))

    await asyncio.gather(*[fire_session(sid, n) for sid, n in tasks])
    return done

# ── card renderer ─────────────────────────────────────────────────────────
def _font(size: int) -> ImageFont.FreeTypeFont:
    for path in [
        "assets/font.ttf",
        "/system/fonts/Roboto-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()

def _fmt(n: int) -> str:
    if n >= 1_000_000: return f"{n/1_000_000:.1f}M"
    if n >= 1_000:     return f"{n/1_000:.1f}K"
    return str(n)

def _avatar(url: str) -> Image.Image:
    try:
        with httpx.Client(timeout=REQUEST_TIMEOUT, follow_redirects=True) as c:
            r = c.get(url)
        return Image.open(io.BytesIO(r.content)).convert("RGBA")
    except Exception:
        return Image.new("RGBA", (110, 110), (40, 40, 60, 255))

def build_card(profile: dict) -> bytes:
    W, H = 720, 320
    AV   = 110
    PAD  = 36

    card = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bg   = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(bg).rounded_rectangle(
        [(0, 0), (W-1, H-1)], radius=24, fill=(14, 14, 20, 255))
    card = Image.alpha_composite(card, bg)
    draw = ImageDraw.Draw(card)

    stripe = Image.new("RGBA", (W, 4), (0, 0, 0, 0))
    for x in range(W):
        t = x / W
        stripe.putpixel((x, 0), (int(127+53*t), 0, int(255-155*t), 255))
        stripe.putpixel((x, 1), (int(127+53*t), 0, int(255-155*t), 180))
        stripe.putpixel((x, 2), (int(127+53*t), 0, int(255-155*t), 80))
        stripe.putpixel((x, 3), (int(127+53*t), 0, int(255-155*t), 20))
    card.alpha_composite(stripe, (0, 0))

    ax, ay = PAD, (H - AV) // 2
    av = _avatar(profile["pic_url"]).resize((AV, AV), Image.LANCZOS)
    mask = Image.new("L", (AV, AV), 0)
    ImageDraw.Draw(mask).ellipse([(0,0),(AV-1,AV-1)], fill=255)
    circ = Image.new("RGBA", (AV, AV), (0,0,0,0))
    circ.paste(av, mask=mask)
    ring = Image.new("RGBA", (AV+6, AV+6), (0,0,0,0))
    ImageDraw.Draw(ring).ellipse([(0,0),(AV+5,AV+5)],
                                  outline=(180,0,255,255), width=3)
    card.alpha_composite(ring, (ax-3, ay-3))
    card.alpha_composite(circ, (ax, ay))

    tx, ty = ax + AV + 24, ay
    badges = ("  ✔" if profile["is_verified"] else "") + \
             ("  🔒" if profile["is_private"] else "")
    draw.text((tx, ty),    profile["full_name"][:28] + badges,
              font=_font(22), fill=(240,240,255))
    draw.text((tx, ty+30), f"@{profile['username']}",
              font=_font(15), fill=(150,100,255))
    bio = profile["bio"][:60] + ("…" if len(profile["bio"]) > 60 else "")
    if bio:
        draw.text((tx, ty+56), bio, font=_font(13), fill=(160,160,180))

    sx, sy = tx, ty + 102
    for label, val in [("POSTS",     _fmt(profile["posts"])),
                        ("FOLLOWERS", _fmt(profile["followers"])),
                        ("FOLLOWING", _fmt(profile["following"]))]:
        draw.text((sx, sy),    val,   font=_font(20), fill=(200,160,255))
        draw.text((sx, sy+26), label, font=_font(10), fill=(100,100,130))
        sx += 130

    draw.text((W-PAD, H-18), "@Fuctuals  ·  @RecoveredZ",
              font=_font(11), fill=(55,55,75), anchor="rs")

    buf = io.BytesIO()
    card.convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()

# ── keyboards ─────────────────────────────────────────────────────────────
def kb_main() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔍 Search Target",  callback_data="search"),
         InlineKeyboardButton("➕ Add Session",    callback_data="add_session")],
        [InlineKeyboardButton("🌐 Add Proxy",      callback_data="add_proxy"),
         InlineKeyboardButton("📡 My Proxies",     callback_data="list_proxies")],
        [InlineKeyboardButton("📋 My Sessions",    callback_data="list_sessions"),
         InlineKeyboardButton("🗑 Clear All",      callback_data="clear_all")],
        [InlineKeyboardButton("ℹ️ About",           callback_data="about")],
    ])

def kb_reasons(ig_uid: str) -> InlineKeyboardMarkup:
    rows = []
    items = list(REPORT_REASONS.items())
    for i in range(0, len(items), 2):
        rows.append([
            InlineKeyboardButton(label, callback_data=f"reason|{ig_uid}|{key}")
            for label, key in items[i:i+2]
        ])
    rows.append([InlineKeyboardButton("🔙 Back", callback_data="back_main")])
    return InlineKeyboardMarkup(rows)

def kb_back() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🔙 Back", callback_data="back_main")
    ]])

def kb_clear_proxies() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🗑 Clear Proxies", callback_data="clear_proxies")],
        [InlineKeyboardButton("🔙 Back",          callback_data="back_main")],
    ])

# ── handlers ──────────────────────────────────────────────────────────────
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    name = update.effective_user.first_name
    uid  = update.effective_user.id
    await update.message.reply_text(
        f"<b>⚡ Fuctuals Reporter</b>\n\n"
        f"Hey <b>{name}</b> — mass reporting, done clean.\n"
        f"Sessions: <b>{len(_sess(uid))}</b>  ·  "
        f"Proxies: <b>{len(_proxies(uid))}</b>\n\n"
        f"<i>by @Fuctuals  ·  dev @RecoveredZ</i>",
        reply_markup=kb_main(), parse_mode=ParseMode.HTML,
    )

async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q   = update.callback_query
    uid = q.from_user.id
    await q.answer()
    d   = q.data

    if d == "back_main":
        await q.message.edit_text(
            f"<b>⚡ Fuctuals Reporter</b>\n\n"
            f"Sessions: <b>{len(_sess(uid))}</b>  ·  "
            f"Proxies: <b>{len(_proxies(uid))}</b>",
            reply_markup=kb_main(), parse_mode=ParseMode.HTML,
        )

    elif d == "about":
        await q.message.edit_text(
            "<b>Fuctuals Reporter</b>\n\n"
            "• Mass report Instagram accounts\n"
            "• Session-based login — no passwords stored\n"
            "• Proxy rotation per session\n"
            "• Parallel report engine — up to 8 threads\n"
            "• Auto-retry on failure\n"
            "• Obsidian profile cards\n\n"
            "Brand: <b>@Fuctuals</b>\n"
            "Dev:   <b>@RecoveredZ</b> on Telegram",
            reply_markup=kb_back(), parse_mode=ParseMode.HTML,
        )

    elif d == "add_session":
        ctx.user_data["awaiting"] = "session"
        await q.message.edit_text(
            "<b>➕ Add Session</b>\n\n"
            "Send your Instagram <code>sessionid</code> cookie.\n\n"
            "<i>Browser DevTools → Application → Cookies → "
            "instagram.com → sessionid</i>",
            reply_markup=kb_back(), parse_mode=ParseMode.HTML,
        )

    elif d == "add_proxy":
        ctx.user_data["awaiting"] = "proxy"
        await q.message.edit_text(
            "<b>🌐 Add Proxies</b>\n\n"
            "Send one proxy per line:\n"
            "<code>ip:port\nip:port:user:pass\nhttp://ip:port</code>\n\n"
            "Proxies rotate randomly across sessions.",
            reply_markup=kb_back(), parse_mode=ParseMode.HTML,
        )

    elif d == "list_proxies":
        pool = _proxies(uid)
        body = "\n".join(f"  {i+1}. <code>{p}</code>"
                         for i, p in enumerate(pool)) if pool else "None added."
        await q.message.edit_text(
            f"<b>📡 Proxies ({len(pool)})</b>\n\n{body}",
            reply_markup=kb_clear_proxies(), parse_mode=ParseMode.HTML,
        )

    elif d == "clear_proxies":
        user_proxies[uid] = []
        await q.message.edit_text("✅ Proxies cleared.", reply_markup=kb_main())

    elif d == "list_sessions":
        sess = _sess(uid)
        body = "\n".join(f"  {i+1}. <code>…{s[-10:]}</code>"
                         for i, s in enumerate(sess)) if sess else "None loaded."
        await q.message.edit_text(
            f"<b>📋 Sessions ({len(sess)})</b>\n\n{body}",
            reply_markup=kb_back(), parse_mode=ParseMode.HTML,
        )

    elif d == "clear_all":
        user_sessions[uid] = []
        user_proxies[uid]  = []
        await q.message.edit_text(
            "✅ Sessions and proxies cleared.", reply_markup=kb_main())

    elif d == "search":
        ctx.user_data["awaiting"] = "target"
        await q.message.edit_text(
            "<b>🔍 Search Target</b>\n\nSend the Instagram username.",
            reply_markup=kb_back(), parse_mode=ParseMode.HTML,
        )

    elif d.startswith("reason|"):
        _, ig_uid, reason_key = d.split("|", 2)
        sess = _sess(uid)
        if not sess:
            await q.message.reply_text(
                "⚠️ Add at least one session first.",
                reply_markup=kb_main(),
            )
            return
        pending[uid] = {"user_id": ig_uid, "reason_key": reason_key}
        ctx.user_data["awaiting"] = "count"
        await q.message.reply_text(
            f"<b>How many reports?</b>\n\n"
            f"Sessions: <b>{len(sess)}</b>  ·  "
            f"Proxies: <b>{len(_proxies(uid))}</b>\n"
            f"Send a number (e.g. <code>50</code>).",
            parse_mode=ParseMode.HTML,
        )

async def on_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid  = update.effective_user.id
    text = update.message.text.strip()
    mode = ctx.user_data.get("awaiting")

    # ── add session ──
    if mode == "session":
        ctx.user_data.pop("awaiting")
        proxy = _instagrapi_proxy(uid)
        msg   = await update.message.reply_text("⏳ Verifying session…")
        ok, info = await asyncio.get_event_loop().run_in_executor(
            _executor, ig_load_session, text, proxy)
        if ok:
            _sess(uid).append(text)
            await msg.edit_text(
                f"✅ Session added — <b>@{info}</b>\n"
                f"Total: <b>{len(_sess(uid))}</b>",
                reply_markup=kb_main(), parse_mode=ParseMode.HTML,
            )
        else:
            await msg.edit_text(
                f"❌ Invalid session.\n<code>{info}</code>",
                reply_markup=kb_main(), parse_mode=ParseMode.HTML,
            )
        return

    # ── add proxies ──
    if mode == "proxy":
        ctx.user_data.pop("awaiting")
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        added = 0
        for line in lines:
            # support ip:port:user:pass → reformat
            parts = line.split(":")
            if len(parts) == 4 and not line.startswith("http"):
                line = f"http://{parts[2]}:{parts[3]}@{parts[0]}:{parts[1]}"
            _proxies(uid).append(line)
            added += 1
        await update.message.reply_text(
            f"✅ <b>{added}</b> proxy/proxies added.\n"
            f"Total pool: <b>{len(_proxies(uid))}</b>",
            reply_markup=kb_main(), parse_mode=ParseMode.HTML,
        )
        return

    # ── search target ──
    if mode == "target":
        ctx.user_data.pop("awaiting")
        username = text.lstrip("@").lower()
        msg = await update.message.reply_text(
            f"⏳ Looking up <b>@{username}</b>…", parse_mode=ParseMode.HTML)
        profile = await asyncio.get_event_loop().run_in_executor(
            _executor, ig_fetch_profile, username, uid)
        if not profile:
            await msg.edit_text("❌ User not found.", reply_markup=kb_main())
            return
        card = await asyncio.get_event_loop().run_in_executor(
            _executor, build_card, profile)
        caption = (
            f"<b>{profile['full_name']}"
            f"{'  ✔' if profile['is_verified'] else ''}"
            f"{'  🔒' if profile['is_private'] else ''}</b>\n"
            f"<code>@{profile['username']}</code>\n\n"
            f"👥 <b>{profile['followers']:,}</b> followers  "
            f"·  <b>{profile['following']:,}</b> following  "
            f"·  <b>{profile['posts']:,}</b> posts\n\n"
            f"<i>{profile['bio'][:120]}</i>"
        )
        await msg.delete()
        await update.message.reply_photo(
            photo=io.BytesIO(card),
            caption=caption,
            reply_markup=kb_reasons(profile["user_id"]),
            parse_mode=ParseMode.HTML,
        )
        return

    # ── report count ──
    if mode == "count":
        ctx.user_data.pop("awaiting")
        p = pending.pop(uid, None)
        if not p:
            await update.message.reply_text(
                "Session expired, start over.", reply_markup=kb_main())
            return
        try:
            count = max(1, min(int(text), 500))
        except ValueError:
            await update.message.reply_text("Send a number.")
            return

        sess = _sess(uid)
        msg  = await update.message.reply_text(
            f"⚡ Firing <b>{count}</b> reports across "
            f"<b>{len(sess)}</b> session(s) "
            f"with <b>{len(_proxies(uid))}</b> proxy/proxies…",
            parse_mode=ParseMode.HTML,
        )

        log_lines: list[str] = []
        def log(line: str): log_lines.append(line)

        t0   = time.time()
        done = await mass_report(sess, p["user_id"], p["reason_key"], count, log)
        elapsed = round(time.time() - t0, 1)

        await msg.edit_text(
            f"<b>✅ Done — {done}/{count} reports filed in {elapsed}s</b>\n\n"
            f"<pre>{chr(10).join(log_lines[-25:])}</pre>",
            reply_markup=kb_main(), parse_mode=ParseMode.HTML,
        )
        return

    await update.message.reply_text("Use the menu.", reply_markup=kb_main())

# ── keep-alive ────────────────────────────────────────────────────────────
flask_app = Flask(__name__)

@flask_app.route("/")
def home():
    return "⚡ Fuctuals Reporter is running. Brand: @Fuctuals | Dev: @RecoveredZ", 200

@flask_app.route("/health")
def health():
    return "OK", 200

def _run_flask():
    flask_app.run(host="0.0.0.0", port=10000)

def keep_alive():
    Thread(target=_run_flask, daemon=True).start()

# ── entry ─────────────────────────────────────────────────────────────────
def main():
    keep_alive()
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND, on_message))
    print("⚡ Fuctuals Reporter online.")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
