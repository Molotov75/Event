"""
PocketFM Story Downloader — single-file Telegram bot
Bot token : 8705665462:AAGEqDwP8s6E3tSNSidJP1miN1jxw79HXhY
API ID    : 8404630327
"""

from __future__ import annotations

# ── stdlib ────────────────────────────────────────────────────────────────────
import asyncio
import base64
import concurrent.futures as futures
import hashlib
import html
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

# ── third-party ───────────────────────────────────────────────────────────────
import requests
from flask import Flask
from pyrogram import Client, enums, filters
from pyrogram.errors import RPCError
from pyrogram.handlers import CallbackQueryHandler, MessageHandler
from pyrogram.types import (
    BotCommand,
    BotCommandScopeChat,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
    ReplyParameters,
)
from pywidevine import Cdm, Device
from pywidevine.device import DeviceTypes
from pywidevine.pssh import PSSH

# ═══════════════════════════════════════════════════════════════════════════════
# keep-alive web server
# ═══════════════════════════════════════════════════════════════════════════════

app = Flask(__name__)

@app.route("/")
def home():
    return "🎧 PocketFM Story Downloader Bot is running! Send a PocketFM link to @the_bot on Telegram.", 200

@app.route("/health")
def health():
    return "OK", 200

def _run_flask():
    app.run(host="0.0.0.0", port=10000)

def keep_alive():
    server = threading.Thread(target=_run_flask, daemon=True)
    server.start()

keep_alive()

# ═══════════════════════════════════════════════════════════════════════════════
# config
# ═══════════════════════════════════════════════════════════════════════════════

BOT_TOKEN  = os.environ.get("POCKETFM_BOT_TOKEN", "8705665462:AAGEqDwP8s6E3tSNSidJP1miN1jxw79HXhY")
API_ID     = int(os.environ.get("API_ID", "8404630327"))
API_HASH   = os.environ.get("API_HASH", "6d19044c96341ccb3da294f878df7659")
ADMIN_ID   = int(os.environ.get("POCKETFM_ADMIN_ID", "8786352039"))

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("pocketfm_bot")

# ═══════════════════════════════════════════════════════════════════════════════
# PocketFM client
# ═══════════════════════════════════════════════════════════════════════════════

WEB_URL        = "https://pocketfm.com/"
API_BASE       = "https://api.pocketfm.com"
EPISODE_URL    = "https://pocketfm.com/episode/{story_id}"
SHOW_URL       = "https://pocketfm.com/show/{show_id}"
EPISODE_ACTION = "40fcf5bff259b98f5b39b1cba3bff405dc326aa82f"
LICENSE_ACTION = "401e43ce787a78fcc842aa5c09458cd137942d78a6"
EPISODE_PAGE_MAX = 50
_HEX_ID        = re.compile(r"[0-9a-f]{16,}")
_ACTION_REF    = re.compile(r'createServerReference\)\("([0-9a-f]{32,})"([^)]{0,300})')
_ONELINK_HOSTS = ("onelink.me", "app.link")
_KIND_ROUTES   = (("episode", "/episode/"), ("show", "/show/"))
_MOBILE_UA     = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/151.0.0.0 Mobile Safari/537.36"
)
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36"
)

class PocketFMError(RuntimeError): pass
class AuthError(PocketFMError): pass


def _find_server_action(js: str, fn_name: str) -> str | None:
    for m in _ACTION_REF.finditer(js):
        if fn_name in m.group(2):
            return m.group(1)
    return None


def is_onelink(value: str) -> bool:
    return any(h in value.lower() for h in _ONELINK_HOSTS)


def kind_from_onelink(html_text: str) -> tuple[str, str] | None:
    text = urllib.parse.unquote(html_text)
    kind = re.search(r"entity_type=([A-Za-z_]+)", text)
    ident = re.search(r"entity_id=([0-9a-fA-F]{16,})", text)
    if not kind or not ident:
        return None
    name = kind.group(1).lower()
    return ("episode" if name in ("story", "episode", "audio") else "show"), ident.group(1).lower()


def kind_from_url(value: str) -> tuple[str, str] | None:
    lowered = value.lower()
    for segment, kind in (("/show/", "show"), ("/episode/", "episode")):
        if segment in lowered:
            m = _HEX_ID.search(lowered.split(segment, 1)[1])
            return (kind, m.group(0)) if m else None
    return None


def _extract_id(value: str, kind: str) -> str:
    value = (value or "").strip()
    if not value:
        raise ValueError(f"empty {kind} reference")
    m = re.search(rf"/{kind}/([0-9a-fA-F]{{16,}})", value)
    if m:
        return m.group(1).lower()
    if _HEX_ID.fullmatch(value):
        return value.lower()
    m = _HEX_ID.search(value)
    if m:
        return m.group(0).lower()
    raise ValueError(f"could not find a {kind} id in {value!r}")


def parse_show_id(value: str) -> str:
    return _extract_id(value, "show")


def parse_story_id(value: str) -> str:
    return _extract_id(value, "episode")


@dataclass
class Show:
    show_id: str
    title: str
    image_url: str = ""
    language: str = ""
    plays: int = 0
    avg_rating: float = 0.0
    creator: str = ""
    is_paid: bool = False
    raw: dict = field(default_factory=dict, repr=False)

    @classmethod
    def from_item(cls, item: dict) -> "Show":
        def _int(v):
            try: return int(v)
            except: return 0
        def _float(v):
            try: return float(v)
            except: return 0.0
        return cls(
            show_id=item.get("entity_id") or item.get("show_id") or "",
            title=item.get("title") or item.get("show_title") or "",
            image_url=item.get("image_url") or "",
            language=item.get("language") or "",
            plays=_int(item.get("plays")),
            avg_rating=_float(item.get("avg_rating")),
            creator=item.get("creator_name") or item.get("author_name") or "",
            is_paid=bool(item.get("paid")),
            raw=item,
        )


@dataclass
class Episode:
    story_id: str
    show_id: str
    title: str
    seq_number: int = 0
    duration: float = 0.0
    image_url: str = ""
    media_url_enc: str = ""
    media_url_enc_std: str = ""
    media_url_enc_fairplay: str = ""
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def is_drm(self) -> bool:
        return "drm" in (self.media_url_enc or "").lower() or bool(self.media_url_enc_fairplay)

    @classmethod
    def from_item(cls, item: dict) -> "Episode":
        def _int(v):
            try: return int(v)
            except: return 0
        def _float(v):
            try: return float(v)
            except: return 0.0
        return cls(
            story_id=item.get("story_id") or item.get("entity_id") or "",
            show_id=item.get("show_id") or "",
            title=item.get("story_title") or item.get("title") or "",
            seq_number=_int(item.get("seq_number")),
            duration=_float(item.get("duration")),
            image_url=item.get("image_url") or "",
            media_url_enc=item.get("media_url_enc") or "",
            media_url_enc_std=item.get("media_url_enc_std") or "",
            media_url_enc_fairplay=item.get("media_url_enc_fairplay") or "",
            raw=item,
        )


class PocketFM:
    def __init__(self, token: str | None = None, timeout: int = 30,
                 session: requests.Session | None = None,
                 user_agent: str = DEFAULT_UA) -> None:
        self.timeout = timeout
        self.user_agent = user_agent
        self._token = token
        self._session = session or requests.Session()
        if token:
            self._session.cookies.set("auth-token", token, domain=".pocketfm.com")
        self._episode_action: str | None = None
        self._warm_pages: set = set()

    @property
    def token(self) -> str:
        if not self._token:
            self.bootstrap()
        assert self._token is not None
        return self._token

    def bootstrap(self) -> str:
        try:
            resp = self._session.get(
                WEB_URL, timeout=self.timeout,
                headers={"User-Agent": self.user_agent, "Accept": "text/html,application/xhtml+xml"},
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise AuthError(f"could not reach {WEB_URL}: {exc}") from exc
        tok = self._session.cookies.get("auth-token") or resp.cookies.get("auth-token")
        if not tok:
            raise AuthError("the site did not issue an auth-token cookie")
        self._token = tok
        return tok

    def refresh(self) -> str:
        self._token = None
        return self.bootstrap()

    def _request(self, path: str, *, base: str = API_BASE, method: str = "GET",
                 retry_on_auth: bool = True, **params) -> Any:
        url = path if path.startswith("http") else base + path
        clean = {k: v for k, v in params.items() if v is not None}
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json, text/plain, */*",
            "User-Agent": self.user_agent,
            "Origin": "https://pocketfm.com",
            "Referer": "https://pocketfm.com/",
        }
        resp = self._session.request(method, url, params=clean or None,
                                     headers=headers, timeout=self.timeout)
        if resp.status_code in (401, 403) and retry_on_auth:
            self.refresh()
            return self._request(path, base=base, method=method,
                                 retry_on_auth=False, **params)
        if resp.status_code >= 500:
            raise PocketFMError(f"{resp.status_code} from {url}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise PocketFMError(f"non-JSON ({resp.status_code}) from {url}") from exc
        if isinstance(data, dict) and data.get("code") in ("UNAUTHORIZED", "FORBIDDEN"):
            raise AuthError(data.get("message", "unauthorized"))
        return data

    @staticmethod
    def _unwrap(data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if data.get("status") == 0:
            raise PocketFMError(data.get("message", "unknown API error"))
        return data.get("result", data)

    def classify_ref(self, value: str) -> tuple[str, str]:
        ref = (value or "").strip().strip("<>")
        if not ref:
            return "unknown", ""
        from_url = kind_from_url(ref)
        if from_url:
            return from_url
        if is_onelink(ref):
            return self._classify_onelink(ref)
        if _HEX_ID.fullmatch(ref.lower()):
            hex_id = ref.lower()
            return self._api_kind(hex_id) or self._web_kind(hex_id)
        return "unknown", ""

    def _api_kind(self, hex_id: str) -> tuple[str, str] | None:
        order = ("episode", "show") if len(hex_id) == 32 else ("show", "episode")
        for kind in order:
            if kind == "show":
                try:
                    if self.show(hex_id).get("show_title"):
                        return "show", hex_id
                except PocketFMError:
                    pass
            else:
                try:
                    if self.episode(hex_id).story_id:
                        return "episode", hex_id
                except PocketFMError:
                    pass
        return None

    def _web_kind(self, hex_id: str) -> tuple[str, str]:
        for kind, route in _KIND_ROUTES:
            try:
                resp = self._session.get(
                    f"https://pocketfm.com{route}{hex_id}",
                    timeout=self.timeout,
                    headers={"User-Agent": self.user_agent, "Accept": "text/html"},
                )
            except requests.RequestException:
                continue
            if resp.status_code == 200:
                return kind, hex_id
        return "unknown", hex_id

    def _classify_onelink(self, url: str) -> tuple[str, str]:
        try:
            page = self._session.get(url, timeout=self.timeout,
                                     headers={"User-Agent": _MOBILE_UA, "Accept": "text/html"})
        except requests.RequestException:
            return "unknown", ""
        if page.status_code >= 400:
            return "unknown", ""
        return kind_from_onelink(page.text) or ("unknown", "")

    def search(self, query: str) -> list[Show]:
        if not query.strip():
            raise ValueError("query must not be empty")
        data = self._request("/v2/search/universal.search", q=query, query=query)
        stories = data.get("stories") or []
        return [Show.from_item(s) for s in stories if s.get("entity_type") == "show"]

    def show(self, show_id: str) -> dict:
        result = self._unwrap(self._request("/v2/content_api/show.get_details", show_id=show_id))
        if isinstance(result, list):
            return result[0] if result else {}
        return result or {}

    def episode(self, story_id: str) -> Episode:
        result = self._unwrap(self._request("/v2/content_api/story.get_details", story_id=story_id))
        if isinstance(result, list):
            item = result[0] if result else {}
        elif isinstance(result, dict):
            item = result
        else:
            item = {}
        return Episode.from_item(item)

    def episodes(self, show_id: str, *, page: int | None = None) -> list[Episode]:
        result = self._unwrap(self._request("/v2/content_api/show.get_episodes",
                                            show_id=show_id, page=page))
        if not isinstance(result, dict):
            return []
        return [Episode.from_item(s) for s in (result.get("stories") or [])]

    def _discover_episode_action(self, show_id: str) -> str:
        page_url = SHOW_URL.format(show_id=show_id)
        page = self._session.get(page_url, timeout=self.timeout,
                                 headers={"User-Agent": self.user_agent, "Accept": "text/html"})
        page.raise_for_status()
        chunks = re.findall(r"/_next/static/chunks/([\w\-]+\.js)", page.text)
        for name in dict.fromkeys(chunks):
            try:
                js = self._session.get(
                    f"https://pocketfm.com/_next/static/chunks/{name}",
                    timeout=self.timeout, headers={"User-Agent": self.user_agent},
                ).text
            except requests.RequestException:
                continue
            action = _find_server_action(js, "fetchEpisodeList")
            if action:
                return action
        raise PocketFMError("could not locate fetchEpisodeList server action")

    def _call_episode_action(self, show_id: str, curr_ptr: int,
                              page_size: int, action: str) -> dict:
        url = SHOW_URL.format(show_id=show_id)
        if show_id not in self._warm_pages:
            self._session.get(url, timeout=self.timeout,
                               headers={"User-Agent": self.user_agent, "Accept": "text/html"})
            self._warm_pages.add(show_id)
        resp = self._session.post(
            url,
            headers={
                "Next-Action": action,
                "Content-Type": "text/plain;charset=UTF-8",
                "Accept": "text/x-component",
                "Origin": "https://pocketfm.com",
                "Referer": url,
                "User-Agent": self.user_agent,
            },
            data=json.dumps([{"showId": show_id, "campaignName": "",
                               "currPtr": curr_ptr, "pageSize": page_size}]),
            timeout=self.timeout,
        )
        resp.raise_for_status()
        resp.encoding = "utf-8"
        text = resp.text
        decoder = json.JSONDecoder()
        for m in re.finditer(r"(?:^|\n)\d+:(\{)", text):
            try:
                obj, _ = decoder.raw_decode(text[m.start(1):])
            except ValueError:
                continue
            if isinstance(obj, dict) and isinstance(obj.get("result"), dict):
                if "stories" in obj["result"]:
                    return obj["result"]
        raise PocketFMError(f"no episode payload returned for show {show_id}")

    def episode_page(self, show_id: str, *, curr_ptr: int = 0,
                     page_size: int = EPISODE_PAGE_MAX) -> dict:
        page_size = max(1, min(page_size, EPISODE_PAGE_MAX))
        action = self._episode_action or EPISODE_ACTION
        for attempt in (0, 1):
            try:
                return self._call_episode_action(show_id, curr_ptr, page_size, action)
            except PocketFMError:
                if attempt:
                    raise
                action = self._discover_episode_action(show_id)
                self._episode_action = action
            except requests.HTTPError as exc:
                if attempt or exc.response is None or exc.response.status_code < 400:
                    raise
                action = self._discover_episode_action(show_id)
                self._episode_action = action
        raise PocketFMError("unreachable")

    def episode_count(self, show_id: str) -> int:
        try:
            result = self.episode_page(show_id, curr_ptr=0, page_size=1)
            return int(result.get("episodes_count") or 0)
        except PocketFMError:
            return 0

    def all_episodes(self, show_id: str, page_size: int = EPISODE_PAGE_MAX) -> list[Episode]:
        out: list[Episode] = []
        curr_ptr = 0
        while True:
            result = self.episode_page(show_id, curr_ptr=curr_ptr, page_size=page_size)
            stories = result.get("stories") or []
            out.extend(Episode.from_item(s) for s in stories)
            next_ptr = result.get("next_ptr")
            if next_ptr in (None, -1) or not stories:
                break
            curr_ptr = next_ptr
        return out

    def fetch_license_url(self, story_id: str, show_id: str | None = None, *,
                          fairplay: bool = False) -> dict:
        if not show_id:
            ep = self.episode(story_id)
            show_id = ep.show_id
        episode_url = EPISODE_URL.format(story_id=story_id)
        if story_id not in self._warm_pages:
            self._session.get(episode_url, timeout=self.timeout,
                               headers={"User-Agent": self.user_agent, "Accept": "text/html"})
            self._warm_pages.add(story_id)
        action = LICENSE_ACTION
        resp = self._session.post(
            episode_url,
            headers={
                "Next-Action": action,
                "Content-Type": "text/plain;charset=UTF-8",
                "Accept": "text/x-component",
                "Origin": "https://pocketfm.com",
                "Referer": episode_url,
                "User-Agent": self.user_agent,
            },
            data=json.dumps([{"isFairplay": bool(fairplay), "showId": show_id}]),
            timeout=self.timeout,
        )
        resp.raise_for_status()
        resp.encoding = "utf-8"
        decoder = json.JSONDecoder()
        for m in re.finditer(r"(?:^|\n)\d+:(\{)", resp.text):
            try:
                obj, _ = decoder.raw_decode(resp.text[m.start(1):])
            except ValueError:
                continue
            if isinstance(obj, dict) and obj.get("license_url"):
                return obj
        raise PocketFMError(f"no licence URL returned for show {show_id}")


# ═══════════════════════════════════════════════════════════════════════════════
# Downloader
# ═══════════════════════════════════════════════════════════════════════════════

_CDN_DRM_BASE  = "https://d13yevwzck7i9p.cloudfront.net/drm-aac"
_CHUNK         = 4 * 1024 * 1024
_TRIES         = 3
_UNSAFE_NAME   = re.compile(r'[/\\:*?"<>|\x00-\x1f\x7f-\x9f  ]')
_RESERVED_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL"]
    + [f"COM{i}" for i in range(1, 10)]
    + [f"LPT{i}" for i in range(1, 10)]
)

# CDM search paths — bot puts cdm/ beside this script
_SCRIPT_DIR = Path(__file__).parent
_CDM_CANDIDATES = [
    Path(os.environ["POCKETFM_CDM_DIR"]) if os.environ.get("POCKETFM_CDM_DIR") else None,
    _SCRIPT_DIR / "cdm",
    Path("/tmp/cdm_files/2760340741"),
]
_CDM_DIR = next(
    (d for d in _CDM_CANDIDATES if d and (d / "client_id.bin").exists()),
    Path("/tmp/cdm_files/2760340741"),
)
_CDM_CLIENT_ID   = _CDM_DIR / "client_id.bin"
_CDM_PRIVATE_KEY = _CDM_DIR / "private_key.pem"


def safe_name(text: str, fallback: str = "episode", limit: int = 80) -> str:
    clean = _UNSAFE_NAME.sub(" ", text or "")
    clean = re.sub(r"\s+", " ", clean).strip().strip(".")
    if not clean or clean.split(".", 1)[0].upper() in _RESERVED_NAMES:
        return fallback
    return clean[:limit].strip() or fallback


def cache_dir() -> Path:
    env = os.environ.get("POCKETFM_CACHE_DIR")
    if env:
        return Path(env)
    base = os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")
    return Path(base) / "pocketfm"


def _default_key_cache_path() -> Path:
    env = os.environ.get("POCKETFM_KEY_CACHE")
    if env:
        return Path(env)
    return cache_dir() / "keys.json"


def _read_key_cache(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(s): {str(k): str(v) for k, v in keys.items()}
            for s, keys in data.items() if isinstance(keys, dict)}


def _write_key_cache(path: Path, cache: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(cache, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("could not save key cache: %s", exc)


def _parse_crypto(mpd_text: str) -> tuple[str, str]:
    pssh = re.search(r"<cenc:pssh[^>]*>([A-Za-z0-9+/=]+)</cenc:pssh>", mpd_text)
    kid  = re.search(r'cenc:default_KID="([0-9a-fA-F-]+)"', mpd_text)
    if not pssh or not kid:
        raise PocketFMError("could not find PSSH/KID in manifest")
    return pssh.group(1).strip(), kid.group(1).replace("-", "").lower()


def _renditions(mpd_text: str, mpd_url: str) -> list[str]:
    base = mpd_url.rsplit("/", 1)[0] + "/"
    out = []
    for m in re.finditer(r"<BaseURL>([^<]+)</BaseURL>", mpd_text):
        url = m.group(1).strip()
        out.append(url if url.startswith("http") else base + url)
    return out


def probe_manifest(show_id: str, story_id: str, timeout: int = 15) -> bool:
    url = f"{_CDN_DRM_BASE}/{show_id}/{story_id}/h264.mpd"
    try:
        resp = requests.get(url, headers={"User-Agent": DEFAULT_UA}, timeout=timeout)
    except requests.RequestException:
        return False
    return resp.status_code == 200 and "<?xml" in resp.text[:100]


def _show_id_from_mpd(mpd_url: str) -> str:
    parts = mpd_url.split("/drm-aac/", 1)[-1].split("/")
    return parts[0] if len(parts) >= 3 else ""


@dataclass
class _Prepared:
    story_id: str
    show_id: str
    title: str
    duration: float
    url: str
    size: int
    ranges: bool
    key_hex: str
    kid_hex: str


class Downloader:
    def __init__(self, *, token: str | None = None, tmp_dir: str | None = None,
                 connections: int = 8, key_cache: bool = True,
                 key_cache_path: str | os.PathLike | None = None,
                 mp3_quality: int | None = 6, mp3_bitrate: str = "128k") -> None:
        self.tmp_dir     = tmp_dir or tempfile.mkdtemp(prefix="pocketfm_dl_")
        self.connections = max(1, int(connections))
        self.mp3_quality = mp3_quality
        self.mp3_bitrate = mp3_bitrate
        account   = token or os.environ.get("POCKETFM_PF_TOKEN") or None
        self._pf  = PocketFM(account)
        if not account:
            self._pf.bootstrap()
        self._key_cache: dict = {}
        self._key_lock  = threading.Lock()
        self._device: Device | None = None
        self._local     = threading.local()
        self._cache_path = (Path(key_cache_path) if key_cache_path
                            else _default_key_cache_path())
        if key_cache:
            self._key_cache = _read_key_cache(self._cache_path)

    def _session(self) -> requests.Session:
        s = getattr(self._local, "session", None)
        if s is None:
            s = requests.Session()
            s.headers["User-Agent"] = DEFAULT_UA
            self._local.session = s
        return s

    def _cached_key(self, show_id: str, kid_hex: str) -> str | None:
        return (self._key_cache.get(show_id) or {}).get(kid_hex)

    def _remember_keys(self, show_id: str, keys: dict) -> None:
        self._key_cache.setdefault(show_id, {}).update(keys)
        _write_key_cache(self._cache_path, self._key_cache)

    def _load_device(self) -> Device:
        with open(_CDM_CLIENT_ID, "rb") as f:
            client_id = f.read()
        with open(_CDM_PRIVATE_KEY, "rb") as f:
            private_key = f.read()
        return Device(type_=DeviceTypes.ANDROID, security_level=3, flags=None,
                      private_key=private_key, client_id=client_id)

    def _extract_keys(self, show_id: str, story_id: str, pssh_b64: str) -> dict:
        lic = self._pf.fetch_license_url(story_id, show_id)
        lic_url = lic["license_url"]
        if self._device is None:
            self._device = self._load_device()
        cdm = Cdm.from_device(self._device)
        session_id = cdm.open()
        try:
            challenge = cdm.get_license_challenge(session_id, PSSH(pssh_b64))
            resp = self._session().post(
                lic_url, data=challenge,
                headers={"Content-Type": "application/octet-stream",
                         "Origin": "https://pocketfm.com",
                         "Referer": "https://pocketfm.com/"},
                timeout=30,
            )
            resp.raise_for_status()
            cdm.parse_license(session_id, resp.content)
            return {key.kid.hex: key.key.hex()
                    for key in cdm.get_keys(session_id)
                    if str(key.type) == "CONTENT"}
        finally:
            cdm.close(session_id)

    def _key_for(self, show_id: str, kid_hex: str, pssh_b64: str, story_id: str) -> str:
        key = self._cached_key(show_id, kid_hex)
        if key:
            return key
        with self._key_lock:
            key = self._cached_key(show_id, kid_hex)
            if not key:
                log.info("Extracting keys via CDM for show %s…", show_id)
                keys = self._extract_keys(show_id, story_id, pssh_b64)
                self._remember_keys(show_id, keys)
                key = keys.get(kid_hex)
        if not key:
            raise PocketFMError(f"no content key for KID {kid_hex}")
        return key

    def _probe(self, url: str) -> tuple[int, bool]:
        try:
            r = self._session().get(url, headers={"Range": "bytes=0-0"}, timeout=30, stream=True)
            try:
                cr = r.headers.get("Content-Range")
                if r.status_code == 206 and cr and "/" in cr:
                    return int(cr.rsplit("/", 1)[1]), True
                length = r.headers.get("Content-Length")
                return (int(length), False) if length else (0, False)
            finally:
                r.close()
        except (requests.RequestException, ValueError):
            return 0, False

    def _download(self, url: str, dest: Path, size: int, ranges: bool) -> int:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not ranges or self.connections <= 1 or size <= _CHUNK:
            with self._session().get(url, timeout=300, stream=True) as r:
                r.raise_for_status()
                with open(dest, "wb") as f:
                    for block in r.iter_content(1 << 20):
                        f.write(block)
            return dest.stat().st_size

        step  = (size + self.connections - 1) // self.connections
        spans = [(i * step, min(i * step + step - 1, size - 1))
                 for i in range(self.connections) if i * step < size]

        def fetch(span):
            lo, hi = span
            last = None
            for attempt in range(_TRIES):
                try:
                    r = self._session().get(url, headers={"Range": f"bytes={lo}-{hi}"}, timeout=300)
                    r.raise_for_status()
                    if len(r.content) != hi - lo + 1:
                        raise OSError(f"short range {lo}-{hi}")
                    return r.content
                except (requests.RequestException, OSError) as exc:
                    last = exc
                    if attempt + 1 < _TRIES:
                        time.sleep(0.5 * (attempt + 1))
            raise PocketFMError(f"range {lo}-{hi} failed: {last}")

        fd = os.open(dest, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o644)
        try:
            with futures.ThreadPoolExecutor(len(spans)) as pool:
                for (lo, _), block in zip(spans, pool.map(fetch, spans)):
                    os.pwrite(fd, block, lo)
        finally:
            os.close(fd)
        return dest.stat().st_size

    def _prepare_from_url(self, story_id: str, mpd_url: str,
                          show_id: str = "", title: str = "",
                          duration: float = 0) -> _Prepared:
        show_id = show_id or _show_id_from_mpd(mpd_url)
        resp = self._session().get(mpd_url, timeout=30)
        if resp.status_code >= 400 or "<?xml" not in resp.text[:100]:
            raise PocketFMError(
                f"no public manifest for {story_id} (HTTP {resp.status_code})"
            )
        mpd_text = resp.text
        pssh_b64, kid_hex = _parse_crypto(mpd_text)
        renditions = _renditions(mpd_text, mpd_url)
        if not renditions:
            raise PocketFMError("no audio URL in manifest")
        size, ranges = self._probe(renditions[-1])
        key = self._key_for(show_id, kid_hex, pssh_b64, story_id)
        return _Prepared(story_id=story_id, show_id=show_id, title=title,
                         duration=duration, url=renditions[-1], size=size,
                         ranges=ranges, key_hex=key, kid_hex=kid_hex)

    def _prepare_from_cdn(self, story_id: str, show_id: str,
                          title: str = "", duration: float = 0) -> _Prepared:
        return self._prepare_from_url(
            story_id, f"{_CDN_DRM_BASE}/{show_id}/{story_id}/h264.mpd",
            show_id=show_id, title=title, duration=duration,
        )

    def _prepare(self, story_id: str) -> _Prepared:
        ep = self._pf.episode(story_id)
        if not ep.story_id:
            raise PocketFMError(
                f"episode {story_id} not available via API — may be gated"
            )
        mpd_url = ep.media_url_enc or ep.media_url_enc_std
        if not mpd_url or ".mpd" not in mpd_url:
            raise PocketFMError("no DASH manifest URL for this episode")
        mpd_text = self._session().get(mpd_url, timeout=30).text
        pssh_b64, kid_hex = _parse_crypto(mpd_text)
        renditions = _renditions(mpd_text, mpd_url)
        if not renditions:
            raise PocketFMError("no audio URL in manifest")
        size, ranges = self._probe(renditions[-1])
        key = self._key_for(ep.show_id, kid_hex, pssh_b64, story_id)
        return _Prepared(story_id=story_id, show_id=ep.show_id, title=ep.title,
                         duration=float(ep.duration or 0), url=renditions[-1],
                         size=size, ranges=ranges, key_hex=key, kid_hex=kid_hex)

    def mp3_args(self) -> list:
        if self.mp3_quality is None:
            return ["-acodec", "libmp3lame", "-b:a", self.mp3_bitrate, "-ar", "44100", "-ac", "2"]
        return ["-acodec", "libmp3lame", "-q:a", str(self.mp3_quality),
                "-compression_level", "9", "-ar", "44100", "-ac", "2"]

    def _decrypt(self, enc: Path, prep: _Prepared, out: Path, fmt: str) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.unlink(missing_ok=True)
        cmd = ["ffmpeg", "-y", "-v", "error", "-threads", "0",
               "-decryption_key", prep.key_hex, "-i", str(enc), "-vn"]
        if fmt == "mp3":
            cmd += self.mp3_args()
        else:
            cmd += ["-acodec", "copy"]
        cmd.append(str(out))
        result = subprocess.run(cmd, capture_output=True, timeout=600)
        if result.returncode != 0:
            err = (result.stderr or b"").decode(errors="replace").strip()[-400:]
            raise PocketFMError(f"ffmpeg could not decrypt {prep.story_id}: {err}")
        if not (out.exists() and out.stat().st_size > 1000):
            raise PocketFMError(f"ffmpeg produced no output for {prep.story_id}")
        return out

    def download(self, story_id: str, *, show_id: str | None = None,
                 output: str | None = None, fmt: str = "mp3") -> Path:
        try:
            prep = self._prepare(story_id)
        except PocketFMError:
            if not show_id:
                raise
            prep = self._prepare_from_cdn(story_id, show_id)

        ext = ".m4a" if fmt == "mp4" else ".mp3"
        if output is None:
            safe = safe_name(prep.title or story_id, story_id)
            output = str(Path(self.tmp_dir) / f"{safe}{ext}")
        out_path = Path(output)
        enc = Path(self.tmp_dir) / f"{story_id}_enc.mp4"
        try:
            t0 = time.time()
            n = self._download(prep.url, enc, prep.size, prep.ranges)
            log.info("Downloaded %.1f MB in %.1fs for %s", n / 1e6, time.time() - t0, story_id)
            self._decrypt(enc, prep, out_path, fmt)
        finally:
            enc.unlink(missing_ok=True)
        return out_path

    def download_locked(self, story_id: str, show_id: str, *,
                        mpd_url: str | None = None,
                        output: str | None = None, fmt: str = "mp3",
                        title: str = "", duration: float = 0) -> Path:
        prep = (self._prepare_from_url(story_id, mpd_url, show_id=show_id,
                                       title=title, duration=duration)
                if mpd_url else
                self._prepare_from_cdn(story_id, show_id, title=title, duration=duration))
        ext = ".m4a" if fmt == "mp4" else ".mp3"
        if output is None:
            safe = safe_name(prep.title or story_id, story_id)
            output = str(Path(self.tmp_dir) / f"{safe}{ext}")
        out_path = Path(output)
        enc = Path(self.tmp_dir) / f"{story_id}_enc.mp4"
        try:
            self._download(prep.url, enc, prep.size, prep.ranges)
            self._decrypt(enc, prep, out_path, fmt)
        finally:
            enc.unlink(missing_ok=True)
        return out_path


# ═══════════════════════════════════════════════════════════════════════════════
# Saves store (SQLite)
# ═══════════════════════════════════════════════════════════════════════════════

SAVES_PER_PAGE = 6

def _default_saves_path() -> Path:
    env = os.environ.get("POCKETFM_SAVES_DB")
    if env:
        return Path(env)
    return cache_dir() / "saves.db"

def _ttl_seconds() -> float:
    try:
        hours = float(os.environ.get("POCKETFM_SAVE_TTL_HOURS", "6"))
    except ValueError:
        hours = 6.0
    return max(0.0, hours) * 3600.0


@dataclass(frozen=True)
class Saved:
    id: int
    title: str
    file_id: str
    story_id: str
    show_id: str
    episode: int
    expires_in: float

    @property
    def expired(self) -> bool:
        return self.expires_in <= 0


class SaveStore:
    def __init__(self, path: str | os.PathLike | None = None) -> None:
        self.path = Path(path) if path else _default_saves_path()
        self.ttl  = _ttl_seconds()
        self._lock = threading.Lock()
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS saves (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                file_id TEXT NOT NULL,
                story_id TEXT NOT NULL DEFAULT '',
                show_id TEXT NOT NULL DEFAULT '',
                episode INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            )""")
        self._db.execute("CREATE INDEX IF NOT EXISTS saves_chat ON saves (chat_id)")
        self._db.commit()

    def _now(self): return time.time()

    @staticmethod
    def _row(row, now, ttl) -> Saved:
        return Saved(id=int(row["id"]), title=row["title"], file_id=row["file_id"],
                     story_id=row["story_id"], show_id=row["show_id"],
                     episode=int(row["episode"]),
                     expires_in=max(0.0, row["created_at"] + ttl - now))

    def prune(self, chat_id: int | None = None) -> int:
        cutoff = self._now() - self.ttl
        with self._lock:
            if chat_id is None:
                cur = self._db.execute("DELETE FROM saves WHERE created_at <= ?", (cutoff,))
            else:
                cur = self._db.execute(
                    "DELETE FROM saves WHERE created_at <= ? AND chat_id = ?", (cutoff, chat_id))
            self._db.commit()
        return cur.rowcount or 0

    def add(self, chat_id: int, title: str, file_id: str, *,
            story_id: str = "", show_id: str = "", episode: int = 0) -> int:
        self.prune(chat_id)
        title = (title or "Pocket FM audio").strip() or "Pocket FM audio"
        with self._lock:
            existing = self._db.execute(
                "SELECT id FROM saves WHERE chat_id = ? AND file_id = ?",
                (chat_id, file_id)).fetchone()
            if existing:
                self._db.execute(
                    "UPDATE saves SET created_at = ?, title = ? WHERE id = ?",
                    (self._now(), title, existing["id"]))
                self._db.commit()
                return int(existing["id"])
            cur = self._db.execute(
                "INSERT INTO saves (chat_id, title, file_id, story_id, show_id, episode, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (chat_id, title, file_id, story_id, show_id, episode, self._now()))
            self._db.commit()
        return int(cur.lastrowid or 0)

    def get(self, chat_id: int, save_id: int) -> Saved | None:
        self.prune(chat_id)
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM saves WHERE id = ? AND chat_id = ?", (save_id, chat_id)).fetchone()
        if row is None:
            return None
        return self._row(row, self._now(), self.ttl)

    def page(self, chat_id: int, page: int = 0, per_page: int = SAVES_PER_PAGE):
        self.prune(chat_id)
        now = self._now()
        with self._lock:
            total = int(self._db.execute(
                "SELECT COUNT(*) AS n FROM saves WHERE chat_id = ?", (chat_id,)).fetchone()["n"])
            pages = max(1, -(-total // per_page))
            page  = min(max(0, page), pages - 1)
            rows  = self._db.execute(
                "SELECT * FROM saves WHERE chat_id = ? ORDER BY created_at DESC, id DESC"
                " LIMIT ? OFFSET ?", (chat_id, per_page, page * per_page)).fetchall()
        return [self._row(r, now, self.ttl) for r in rows], page, pages

    def count(self, chat_id: int) -> int:
        self.prune(chat_id)
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) AS n FROM saves WHERE chat_id = ?", (chat_id,)).fetchone()
        return int(row["n"])

    def delete(self, chat_id: int, save_id: int) -> bool:
        with self._lock:
            cur = self._db.execute(
                "DELETE FROM saves WHERE id = ? AND chat_id = ?", (save_id, chat_id))
            self._db.commit()
        return bool(cur.rowcount)


# ═══════════════════════════════════════════════════════════════════════════════
# Access control (ban/restrict)
# ═══════════════════════════════════════════════════════════════════════════════

BAN      = "ban"
RESTRICT = "restrict"
LEVELS   = (BAN, RESTRICT)

def _default_access_path() -> Path:
    env = os.environ.get("POCKETFM_ACCESS_DB")
    if env:
        return Path(env)
    return cache_dir() / "access.db"


class AccessStore:
    def __init__(self, path: str | os.PathLike | None = None) -> None:
        self.path = Path(path) if path else _default_access_path()
        self._lock = threading.Lock()
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS admins (
                user_id INTEGER PRIMARY KEY,
                added_by INTEGER NOT NULL DEFAULT 0,
                added_at REAL NOT NULL
            )""")
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS punished (
                subject_id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                by INTEGER NOT NULL DEFAULT 0,
                at REAL NOT NULL
            )""")
        self._db.commit()

    def is_admin(self, user_id: int, owner_id: int) -> bool:
        if int(user_id or 0) == int(owner_id or 0):
            return True
        with self._lock:
            row = self._db.execute(
                "SELECT 1 FROM admins WHERE user_id = ?", (int(user_id or 0),)).fetchone()
        return row is not None

    def add_admin(self, user_id: int, by: int = 0) -> bool:
        user_id = int(user_id)
        with self._lock:
            if self._db.execute("SELECT 1 FROM admins WHERE user_id = ?", (user_id,)).fetchone():
                return False
            self._db.execute(
                "INSERT INTO admins (user_id, added_by, added_at) VALUES (?, ?, ?)",
                (user_id, int(by), time.time()))
            self._db.commit()
        return True

    def remove_admin(self, user_id: int) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM admins WHERE user_id = ?", (int(user_id),))
            self._db.commit()
        return bool(cur.rowcount)

    def punish(self, subject_id: int, kind: str = BAN, reason: str = "", by: int = 0) -> None:
        if kind not in LEVELS:
            raise ValueError(f"unknown punishment {kind!r}")
        with self._lock:
            self._db.execute(
                "INSERT INTO punished (subject_id, kind, reason, by, at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(subject_id) DO UPDATE SET"
                " kind=excluded.kind, reason=excluded.reason, by=excluded.by, at=excluded.at",
                (int(subject_id), kind, reason or "", int(by), time.time()))
            self._db.commit()

    def forgive(self, subject_id: int) -> bool:
        with self._lock:
            cur = self._db.execute(
                "DELETE FROM punished WHERE subject_id = ?", (int(subject_id),))
            self._db.commit()
        return bool(cur.rowcount)

    def level(self, *subject_ids: int) -> str:
        ids = [int(s) for s in subject_ids if s]
        if not ids:
            return ""
        marks = ",".join("?" * len(ids))
        with self._lock:
            rows = self._db.execute(
                f"SELECT kind FROM punished WHERE subject_id IN ({marks})", ids).fetchall()
        kinds = {r["kind"] for r in rows}
        for level in LEVELS:
            if level in kinds:
                return level
        return ""


# ═══════════════════════════════════════════════════════════════════════════════
# Shared singletons
# ═══════════════════════════════════════════════════════════════════════════════

_pf_client: PocketFM | None    = None
_downloader: Downloader | None = None
_saves_store: SaveStore | None = None
_access_store: AccessStore | None = None

CONCURRENCY = 10
MAX_RANGE   = 50

BOT_COMMANDS = [
    BotCommand("start",    "🎧 Menu"),
    BotCommand("download", "⬇️ Download a link / ID"),
    BotCommand("getlink",  "🔗 App link → web link"),
    BotCommand("saves",    "📚 Saved stories"),
    BotCommand("save",     "💾 Reply to an audio to save it"),
    BotCommand("stop",     "⏹ Stop the active download"),
    BotCommand("cancel",   "🚫 Cancel the active operation"),
]
ADMIN_COMMANDS = [*BOT_COMMANDS, BotCommand("admin", "🛡 Admin panel")]
_NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


def _account_token() -> str | None:
    return os.environ.get("POCKETFM_PF_TOKEN") or None

def _client() -> PocketFM:
    global _pf_client
    if _pf_client is None:
        account = _account_token()
        _pf_client = PocketFM(account)
        if not account:
            _pf_client.bootstrap()
    return _pf_client

def _dl() -> Downloader:
    global _downloader
    if _downloader is None:
        _downloader = Downloader(token=_account_token())
    return _downloader

def _saves() -> SaveStore:
    global _saves_store
    if _saves_store is None:
        _saves_store = SaveStore()
    return _saves_store

def _access() -> AccessStore:
    global _access_store
    if _access_store is None:
        _access_store = AccessStore()
    return _access_store


# ═══════════════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════════════

def _esc(text: Any) -> str:
    return html.escape(str(text if text is not None else ""))

def _reply_to(message_id: int | None) -> ReplyParameters | None:
    return ReplyParameters(message_id=message_id) if message_id else None

def _human(n: float) -> str:
    n = float(n)
    if n >= 1024**3: return f"{n/1024**3:.2f} GB"
    if n >= 1024**2: return f"{n/1024**2:.1f} MB"
    return f"{n/1024:.0f} KB"

def _dur(seconds: float) -> str:
    m, s = divmod(int(seconds or 0), 60)
    h, m = divmod(m, 60)
    if h: return f"{h}h{m:02d}m"
    return f"{m}m{s:02d}s" if m else f"{s}s"

def _heading(seq: int | None, title: str) -> str:
    title = (title or "").strip()
    if not seq: return title
    if not title: return f"Ep {seq}"
    if re.match(rf"^(?:episode|ep|e)?\s*\.?\s*{seq}\b", title, re.IGNORECASE):
        return title
    return f"Ep {seq} — {title}"

def _is_admin(user_id: int) -> bool:
    return _access().is_admin(user_id, ADMIN_ID)

def _identify(message: Message) -> int:
    return int(getattr(message.from_user, "id", 0) or 0)

def _looks_like_ref(text: str) -> bool:
    text = (text or "").strip()
    if not text or len(text) > 300:
        return False
    lower = text.lower()
    if "pocketfm" in lower or "onelink" in lower or "app.link" in lower:
        return True
    return bool(re.fullmatch(r"[0-9a-fA-F]{24,44}", text))

def _cover(image: str) -> Any:
    if not image: return None
    suffix = Path(urlsplit(image).path).suffix.lower()
    if suffix in (".jpg", ".jpeg", ".png"): return image
    cached = cache_dir() / "covers" / f"{hashlib.sha1(image.encode()).hexdigest()}.jpg"
    try:
        if cached.is_file() and cached.stat().st_size:
            return str(cached)
        resp = requests.get(image, timeout=30)
        resp.raise_for_status()
        cached.parent.mkdir(parents=True, exist_ok=True)
        tmp = cached.with_name(f"{cached.stem}.{os.getpid()}.tmp.jpg")
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", "pipe:0",
             "-frames:v", "1", "-q:v", "3", str(tmp)],
            input=resp.content, capture_output=True, timeout=120, check=True)
        os.replace(tmp, cached)
        return str(cached)
    except Exception as exc:
        log.debug("cover conversion failed for %s: %s", image, exc)
        return image


# ═══════════════════════════════════════════════════════════════════════════════
# Show metadata helpers
# ═══════════════════════════════════════════════════════════════════════════════

_reach_cache: dict[str, bool] = {}

def _show_meta(show_id: str) -> dict:
    try: return _client().show(show_id) or {}
    except PocketFMError: return {}

def _total_episodes(show_id: str) -> int:
    try: return _client().episode_count(show_id)
    except PocketFMError: return 0

def _availability(show_id: str) -> str:
    if show_id in _reach_cache:
        reachable = _reach_cache[show_id]
    else:
        reachable = False
        try:
            items  = _client().episode_page(show_id, curr_ptr=0, page_size=24).get("stories") or []
            locked = next((i for i in items if i.get("is_locked")), None)
            reachable = True if locked is None else probe_manifest(show_id, locked["story_id"])
        except (PocketFMError, KeyError):
            return ""
        _reach_cache[show_id] = reachable
    if reachable:
        return "🔓 Locked episodes of this show download too."
    return "🔒 Locked episodes may need a Pocket FM account."

def _card_text(meta: dict, show_id: str, total: int) -> str:
    title    = meta.get("show_title") or show_id
    language = str(meta.get("language") or "").strip().title()
    lines = [f"📖 <b>{_esc(title)}</b>"]
    if language:
        lines.append(f"Language: <b>{_esc(language)}</b>")
    if total:
        lines.append(f"Total Episodes: <b>{total:,}</b>")
    lines += ["", "<b>Enter episode number:</b>",
              "• Single — <code>5</code>",
              "• Range  — <code>1-10</code>"]
    return "\n".join(lines)

def _card_keyboard(show_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("📚 Saves", callback_data="saves:0"),
        InlineKeyboardButton("❌ Close", callback_data="close"),
    ]])


# ═══════════════════════════════════════════════════════════════════════════════
# Per-chat session state
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class Session:
    show_id: str = ""
    title: str = ""
    total: int = 0
    task: asyncio.Task | None = None
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    status: Message | None = None
    pending: str = ""

    def busy(self) -> bool:
        return self.task is not None and not self.task.done()


_sessions: dict[int, Session] = {}

def _session(chat_id: int) -> Session:
    s = _sessions.get(chat_id)
    if s is None:
        s = _sessions[chat_id] = Session()
    return s


# ═══════════════════════════════════════════════════════════════════════════════
# Reference classification
# ═══════════════════════════════════════════════════════════════════════════════

def _classify(ref: str) -> tuple[str, str]:
    return _client().classify_ref(ref)

def _episode_show(story_id: str) -> str:
    ep = _client().episode(story_id)
    if not ep.show_id:
        raise PocketFMError(
            f"could not tell which show {story_id} belongs to — send the show link")
    return ep.show_id

def _resolve_show(ref: str) -> str:
    kind, value = _classify(ref)
    if kind == "show":    return value
    if kind == "episode": return _episode_show(value)
    raise PocketFMError(
        f"could not read ‹{ref}› as a Pocket FM show or episode")

def _web_link(ref: str) -> str:
    kind, value = _classify(ref)
    if kind == "episode": return f"https://pocketfm.com/episode/{value}"
    if kind == "show":    return f"https://pocketfm.com/show/{value}"
    raise PocketFMError(f"could not read ‹{ref}›")


# ═══════════════════════════════════════════════════════════════════════════════
# Episode lookup by sequence number
# ═══════════════════════════════════════════════════════════════════════════════

def _item_at(show_id: str, pos: int) -> dict | None:
    result  = _client().episode_page(show_id, curr_ptr=pos, page_size=1)
    stories = result.get("stories") or []
    return stories[0] if stories else None

def _seq_at(show_id: str, pos: int) -> tuple[int, str] | None:
    item = _item_at(show_id, pos)
    if item is None: return None
    return int(item.get("seq_number") or 0), item["story_id"]

def _episode_item(show_id: str, seq: int) -> dict:
    if seq < 1:
        raise PocketFMError(f"episode numbers start at 1 (got {seq})")
    total = _total_episodes(show_id)
    guess = _item_at(show_id, seq - 1)
    if guess is not None and int(guess.get("seq_number") or 0) == seq:
        return guess
    lo, hi = 0, max(total - 1, 0)
    if _seq_at(show_id, lo) is None:
        raise PocketFMError("this show has no episodes")
    while lo <= hi:
        mid  = (lo + hi) // 2
        item = _item_at(show_id, mid)
        if item is None:
            hi = mid - 1
            continue
        found = int(item.get("seq_number") or 0)
        if found == seq:   return item
        if found < seq:    lo = mid + 1
        else:              hi = mid - 1
    last = _seq_at(show_id, max(total - 1, 0))
    raise PocketFMError(
        f"no episode {seq} — show runs up to {last[0] if last else '?'}")


# ═══════════════════════════════════════════════════════════════════════════════
# Pyrogram bot
# ═══════════════════════════════════════════════════════════════════════════════

bot = Client(
    "pocketfm_bot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN,
)


async def _blocked(message: Message, *, downloading: bool = False) -> bool:
    if _is_admin(_identify(message)):
        return False
    level = await asyncio.to_thread(_access().level, _identify(message), message.chat.id)
    if level == BAN:
        await message.reply_text("🚫 <b>Access blocked.</b> You are banned.",
                                 parse_mode=enums.ParseMode.HTML)
        return True
    if level == RESTRICT and downloading:
        await message.reply_text("⛔️ <b>Access blocked.</b> You are restricted from downloading.",
                                 parse_mode=enums.ParseMode.HTML)
        return True
    return False


# ── /start ───────────────────────────────────────────────────────────────────

def _menu_text(user: Any) -> str:
    name   = _esc(getattr(user, "first_name", "") or "there")
    admin  = _is_admin(getattr(user, "id", 0))
    access = "admin" if admin else "member"
    lines  = [
        f"🎧 <b>Welcome, {name}</b>",
        f"🔑 Access: <b>{access}</b>", "",
        "Here's what you can do:", "",
        "⬇️ <b>/download</b> — paste a Pocket FM link / ID",
        "🔗 <b>/getlink</b> — convert an app link to a web link",
        "📚 <b>/saves</b> — your saved stories",
        "💾 <b>/save</b> — reply to an audio to save it",
        "⏹ <b>/stop</b> — stop active download",
        "🚫 <b>/cancel</b> — cancel active operation",
    ]
    if admin:
        lines.append("🛡 <b>/admin</b> — admin panel")
    lines += ["", "💬 Just paste a story link directly."]
    return "\n".join(lines)

def _menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("📚 Saves", callback_data="saves:0"),
    ]])

@bot.on_message(filters.command("start"))
async def cmd_start(_, message: Message) -> None:
    if await _blocked(message): return
    await message.reply_text(
        _menu_text(message.from_user),
        reply_markup=_menu_keyboard(),
        parse_mode=enums.ParseMode.HTML,
        link_preview_options=_NO_PREVIEW,
    )
    await bot.set_bot_commands(
        ADMIN_COMMANDS if _is_admin(_identify(message)) else BOT_COMMANDS,
        scope=BotCommandScopeChat(chat_id=message.chat.id),
    )


# ── show card ────────────────────────────────────────────────────────────────

async def _send_card(chat_id: int, show_id: str,
                     reply_to_msg: Message | None = None) -> None:
    meta, total, note = await asyncio.to_thread(
        lambda: (_show_meta(show_id), _total_episodes(show_id), _availability(show_id))
    )
    session         = _session(chat_id)
    session.show_id = show_id
    session.title   = meta.get("show_title") or show_id
    session.total   = total

    caption  = _card_text(meta, show_id, total)
    if note:
        caption += f"\n\n{note}"
    keyboard    = _card_keyboard(show_id)
    reply_to_id = getattr(reply_to_msg, "id", None)
    image = str(meta.get("image_url") or "").strip()

    if image:
        try:
            photo = await asyncio.to_thread(_cover, image)
            if photo:
                await bot.send_photo(
                    chat_id, photo=photo, caption=caption,
                    parse_mode=enums.ParseMode.HTML, reply_markup=keyboard,
                    reply_parameters=_reply_to(reply_to_id))
                return
        except (RPCError, OSError, ValueError) as exc:
            log.debug("cover failed: %s", exc)

    await bot.send_message(
        chat_id, caption, parse_mode=enums.ParseMode.HTML,
        reply_markup=keyboard, reply_parameters=_reply_to(reply_to_id),
        link_preview_options=_NO_PREVIEW)


# ── episode download ─────────────────────────────────────────────────────────

def _parse_range(text: str) -> tuple[int, int] | None:
    m = re.fullmatch(r"\s*(\d{1,5})\s*(?:[-–—]\s*(\d{1,5})\s*)?", text or "")
    if not m: return None
    first = int(m.group(1))
    last  = int(m.group(2)) if m.group(2) else first
    return (last, first) if last < first else (first, last)


async def _start_episode(message: Message, story_id: str) -> None:
    """Download and send one episode by its story_id."""
    chat_id = message.chat.id
    sess    = _session(chat_id)
    if sess.busy():
        await message.reply_text("⏳ Already downloading — /stop first.")
        return

    async def run():
        status = await message.reply_text("⬇️ Fetching episode…")
        try:
            ep   = await asyncio.to_thread(_client().episode, story_id)
            path = await asyncio.to_thread(
                _dl().download, story_id, show_id=ep.show_id or None)
            caption = f"🎧 <b>{_esc(ep.title or story_id)}</b>"
            if ep.duration:
                caption += f"\n⏱ {_dur(ep.duration)}"
            msg = await bot.send_audio(
                chat_id, audio=str(path),
                caption=caption, parse_mode=enums.ParseMode.HTML,
                reply_parameters=_reply_to(message.id))
            await status.delete()
            Path(path).unlink(missing_ok=True)
            if hasattr(msg, "audio") and msg.audio:
                _saves().add(chat_id, ep.title or story_id, msg.audio.file_id,
                             story_id=story_id, show_id=ep.show_id,
                             episode=ep.seq_number)
        except PocketFMError as exc:
            await status.edit_text(f"⚠️ {_esc(exc)}", parse_mode=enums.ParseMode.HTML)
        except Exception as exc:
            log.exception("episode download failed: %s", exc)
            await status.edit_text(f"❌ Error: {_esc(exc)}", parse_mode=enums.ParseMode.HTML)

    sess.stop.clear()
    sess.task = asyncio.create_task(run())


async def _start_range(message: Message, show_id: str, first: int, last: int) -> None:
    """Download and send episodes [first, last] for a show."""
    chat_id = message.chat.id
    sess    = _session(chat_id)
    if sess.busy():
        await message.reply_text("⏳ Already downloading — /stop first.")
        return
    span = last - first + 1
    if span > MAX_RANGE:
        await message.reply_text(
            f"⚠️ Max range is {MAX_RANGE} episodes. Requested {span}.")
        return

    async def run():
        status = await message.reply_text(
            f"⬇️ Fetching episodes {first}–{last} of <b>{_esc(show_id)}</b>…",
            parse_mode=enums.ParseMode.HTML)
        sess.status = status
        sent = 0
        for seq in range(first, last + 1):
            if sess.stop.is_set():
                await status.edit_text(f"⏹ Stopped after {sent} episode(s).")
                return
            try:
                item     = await asyncio.to_thread(_episode_item, show_id, seq)
                story_id = item["story_id"]
                title    = item.get("story_title") or item.get("title") or ""
                duration = float(item.get("duration") or 0)
                mpd_url  = item.get("media_url_enc") or item.get("media_url_enc_std") or None
                await status.edit_text(
                    f"⬇️ Ep {seq}/{last} — {_esc(title)}…",
                    parse_mode=enums.ParseMode.HTML)

                if mpd_url and ".mpd" in mpd_url:
                    path = await asyncio.to_thread(
                        _dl().download_locked, story_id, show_id,
                        mpd_url=mpd_url, title=title, duration=duration)
                else:
                    path = await asyncio.to_thread(
                        _dl().download, story_id, show_id=show_id)

                caption = f"🎧 <b>{_esc(_heading(seq, title))}</b>"
                if duration:
                    caption += f"\n⏱ {_dur(duration)}"
                msg = await bot.send_audio(
                    chat_id, audio=str(path),
                    caption=caption, parse_mode=enums.ParseMode.HTML,
                    reply_parameters=_reply_to(message.id))
                Path(path).unlink(missing_ok=True)
                if hasattr(msg, "audio") and msg.audio:
                    _saves().add(chat_id, _heading(seq, title), msg.audio.file_id,
                                 story_id=story_id, show_id=show_id, episode=seq)
                sent += 1
            except PocketFMError as exc:
                await bot.send_message(
                    chat_id, f"⚠️ Ep {seq}: {_esc(exc)}",
                    parse_mode=enums.ParseMode.HTML)
            except Exception as exc:
                log.exception("range ep %s failed: %s", seq, exc)
                await bot.send_message(
                    chat_id, f"❌ Ep {seq}: {_esc(exc)}",
                    parse_mode=enums.ParseMode.HTML)

        await status.edit_text(f"✅ Done — sent {sent}/{span} episode(s).")

    sess.stop.clear()
    sess.task = asyncio.create_task(run())


# ── /download ────────────────────────────────────────────────────────────────

@bot.on_message(filters.command("download"))
async def cmd_download(_, message: Message) -> None:
    if await _blocked(message, downloading=True): return
    args = list(message.command[1:])
    if not args:
        await message.reply_text(
            "Usage:\n"
            "/download &lt;link or id&gt;         — show card\n"
            "/download &lt;show id&gt; 1-10        — range\n\n"
            "Or just paste the link here.",
            parse_mode=enums.ParseMode.HTML)
        return

    span = _parse_range(args[-1]) if len(args) > 1 else None
    ref  = " ".join(args[:-1]).strip() if span else " ".join(args).strip()

    try:
        kind, value = await asyncio.to_thread(_classify, ref)
    except PocketFMError as exc:
        await message.reply_text(f"⚠️ {_esc(exc)}", parse_mode=enums.ParseMode.HTML)
        return

    if kind == "unknown":
        await message.reply_text(
            f"⚠️ Could not read ‹{_esc(ref)}› as a show or episode.",
            parse_mode=enums.ParseMode.HTML)
        return

    if span:
        show_id = value if kind == "show" else await asyncio.to_thread(_episode_show, value)
        await _start_range(message, show_id, span[0], span[1])
        return

    if kind == "episode":
        await _start_episode(message, value)
        return

    await _send_card(message.chat.id, value, message)


# ── /getlink ─────────────────────────────────────────────────────────────────

@bot.on_message(filters.command("getlink"))
async def cmd_getlink(_, message: Message) -> None:
    if await _blocked(message): return
    ref = " ".join(message.command[1:]).strip()
    if not ref:
        await message.reply_text(
            "Usage: /getlink &lt;app share link&gt;",
            parse_mode=enums.ParseMode.HTML)
        return
    try:
        link = await asyncio.to_thread(_web_link, ref)
    except (PocketFMError, ValueError) as exc:
        await message.reply_text(f"⚠️ {_esc(exc)}", parse_mode=enums.ParseMode.HTML)
        return
    await message.reply_text(
        f"🔗 <b>Web url:</b>\n<code>{_esc(link)}</code>",
        parse_mode=enums.ParseMode.HTML, link_preview_options=_NO_PREVIEW)


# ── /save + /saves ───────────────────────────────────────────────────────────

@bot.on_message(filters.command("save"))
async def cmd_save(_, message: Message) -> None:
    if await _blocked(message): return
    replied = message.reply_to_message
    audio   = getattr(replied, "audio", None) or getattr(replied, "voice", None)
    if audio is None:
        await message.reply_text("Reply to an audio with /save to keep it.")
        return
    title = (getattr(audio, "title", "") or getattr(audio, "file_name", "")
             or "Pocket FM audio")
    save_id = _saves().add(message.chat.id, title, audio.file_id)
    await message.reply_text(
        f"💾 Saved — ID <code>{save_id}</code>. Use /saves to list.",
        parse_mode=enums.ParseMode.HTML)


def _saves_keyboard(saves: list[Saved], page: int, pages: int) -> InlineKeyboardMarkup:
    rows = []
    for s in saves:
        label = f"🎧 {s.title[:40]}" + (f" ({_dur(s.expires_in)} left)" if s.expires_in < 3600 else "")
        rows.append([InlineKeyboardButton(label, callback_data=f"resend:{s.id}")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ Prev", callback_data=f"saves:{page-1}"))
    if page < pages - 1:
        nav.append(InlineKeyboardButton("Next ▶️", callback_data=f"saves:{page+1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton("❌ Close", callback_data="close")])
    return InlineKeyboardMarkup(rows)

@bot.on_message(filters.command("saves"))
async def cmd_saves(_, message: Message) -> None:
    if await _blocked(message): return
    chat_id = message.chat.id
    rows, page, pages = _saves().page(chat_id, 0)
    if not rows:
        await message.reply_text("📚 No saves yet. Send audio and /save it.")
        return
    await message.reply_text(
        f"📚 <b>Saves</b> (page {page+1}/{pages})",
        parse_mode=enums.ParseMode.HTML,
        reply_markup=_saves_keyboard(rows, page, pages))


# ── /stop + /cancel ──────────────────────────────────────────────────────────

@bot.on_message(filters.command("stop"))
async def cmd_stop(_, message: Message) -> None:
    if await _blocked(message): return
    sess = _session(message.chat.id)
    if not sess.busy():
        await message.reply_text("Nothing running.")
        return
    sess.stop.set()
    await message.reply_text("⏹ Stop signal sent.")

@bot.on_message(filters.command("cancel"))
async def cmd_cancel(_, message: Message) -> None:
    if await _blocked(message): return
    sess = _session(message.chat.id)
    if not sess.busy():
        await message.reply_text("Nothing to cancel.")
        return
    sess.task.cancel()
    await message.reply_text("🚫 Cancelled.")


# ── /admin ───────────────────────────────────────────────────────────────────

def _admin_text() -> str:
    return (
        "🛡 <b>Admin Panel</b>\n\n"
        "Commands:\n"
        "• <code>ban &lt;user_id&gt;</code>\n"
        "• <code>restrict &lt;user_id&gt;</code>\n"
        "• <code>unban &lt;user_id&gt;</code>\n"
        "• <code>addadmin &lt;user_id&gt;</code>\n"
        "• <code>removeadmin &lt;user_id&gt;</code>"
    )

@bot.on_message(filters.command("admin"))
async def cmd_admin(_, message: Message) -> None:
    if not _is_admin(_identify(message)):
        return
    args = message.command[1:]
    if not args:
        await message.reply_text(_admin_text(), parse_mode=enums.ParseMode.HTML)
        return
    sub = args[0].lower()
    try:
        target = int(args[1]) if len(args) > 1 else None
    except ValueError:
        await message.reply_text("Invalid user ID.")
        return

    acc = _access()
    if sub == "ban" and target:
        acc.punish(target, BAN)
        await message.reply_text(f"🚫 Banned <code>{target}</code>.", parse_mode=enums.ParseMode.HTML)
    elif sub == "restrict" and target:
        acc.punish(target, RESTRICT)
        await message.reply_text(f"⛔️ Restricted <code>{target}</code>.", parse_mode=enums.ParseMode.HTML)
    elif sub in ("unban", "forgive") and target:
        acc.forgive(target)
        await message.reply_text(f"✅ Forgave <code>{target}</code>.", parse_mode=enums.ParseMode.HTML)
    elif sub == "addadmin" and target:
        acc.add_admin(target, by=_identify(message))
        await message.reply_text(f"✅ Promoted <code>{target}</code>.", parse_mode=enums.ParseMode.HTML)
    elif sub == "removeadmin" and target:
        acc.remove_admin(target)
        await message.reply_text(f"✅ Demoted <code>{target}</code>.", parse_mode=enums.ParseMode.HTML)
    else:
        await message.reply_text(_admin_text(), parse_mode=enums.ParseMode.HTML)


# ── plain-text handler (pasted links + episode numbers) ──────────────────────

@bot.on_message(filters.text & ~filters.command(["start","download","getlink",
                                                  "save","saves","stop","cancel","admin"]))
async def on_text(_, message: Message) -> None:
    text = (message.text or "").strip()
    if not text: return
    if await _blocked(message): return

    sess = _session(message.chat.id)

    # episode / range number after a card
    span = _parse_range(text)
    if span and sess.show_id:
        if span[0] == span[1]:
            # single episode via range parser
            try:
                item     = await asyncio.to_thread(_episode_item, sess.show_id, span[0])
                story_id = item["story_id"]
                title    = item.get("story_title") or item.get("title") or ""
                seq      = int(item.get("seq_number") or span[0])
                mpd_url  = item.get("media_url_enc") or item.get("media_url_enc_std") or None
            except PocketFMError as exc:
                await message.reply_text(f"⚠️ {_esc(exc)}", parse_mode=enums.ParseMode.HTML)
                return

            chat_id = message.chat.id
            status  = await message.reply_text(f"⬇️ Fetching ep {seq}…")
            try:
                if mpd_url and ".mpd" in mpd_url:
                    path = await asyncio.to_thread(
                        _dl().download_locked, story_id, sess.show_id,
                        mpd_url=mpd_url, title=title)
                else:
                    path = await asyncio.to_thread(
                        _dl().download, story_id, show_id=sess.show_id)
                caption = f"🎧 <b>{_esc(_heading(seq, title))}</b>"
                msg = await bot.send_audio(
                    chat_id, audio=str(path),
                    caption=caption, parse_mode=enums.ParseMode.HTML,
                    reply_parameters=_reply_to(message.id))
                await status.delete()
                Path(path).unlink(missing_ok=True)
                if hasattr(msg, "audio") and msg.audio:
                    _saves().add(chat_id, _heading(seq, title), msg.audio.file_id,
                                 story_id=story_id, show_id=sess.show_id, episode=seq)
            except PocketFMError as exc:
                await status.edit_text(f"⚠️ {_esc(exc)}", parse_mode=enums.ParseMode.HTML)
            except Exception as exc:
                log.exception("on_text ep download failed: %s", exc)
                await status.edit_text(f"❌ {_esc(exc)}", parse_mode=enums.ParseMode.HTML)
        else:
            await _start_range(message, sess.show_id, span[0], span[1])
        return

    # pasted link
    if _looks_like_ref(text):
        try:
            kind, value = await asyncio.to_thread(_classify, text)
        except PocketFMError as exc:
            await message.reply_text(f"⚠️ {_esc(exc)}", parse_mode=enums.ParseMode.HTML)
            return
        if kind == "episode":
            await _start_episode(message, value)
        elif kind == "show":
            await _send_card(message.chat.id, value, message)
        else:
            await message.reply_text(
                f"⚠️ Could not read ‹{_esc(text)}› as a Pocket FM link.",
                parse_mode=enums.ParseMode.HTML)
        return

    if span:
        await message.reply_text(
            "Send a show link first, then the episode number.",
            parse_mode=enums.ParseMode.HTML)


# ── callback query handler ────────────────────────────────────────────────────

@bot.on_callback_query()
async def on_callback(_, query: CallbackQuery) -> None:
    data    = query.data or ""
    chat_id = query.message.chat.id

    if data == "close":
        await query.message.delete()
        await query.answer()
        return

    if data.startswith("saves:"):
        page     = int(data.split(":", 1)[1])
        rows, page, pages = _saves().page(chat_id, page)
        if not rows:
            await query.answer("No saves.")
            return
        await query.message.edit_text(
            f"📚 <b>Saves</b> (page {page+1}/{pages})",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=_saves_keyboard(rows, page, pages))
        await query.answer()
        return

    if data.startswith("resend:"):
        save_id = int(data.split(":", 1)[1])
        saved   = _saves().get(chat_id, save_id)
        if saved is None:
            await query.answer("Save not found or expired.", show_alert=True)
            return
        try:
            await bot.send_audio(chat_id, audio=saved.file_id,
                                 caption=f"🎧 <b>{_esc(saved.title)}</b>",
                                 parse_mode=enums.ParseMode.HTML)
            await query.answer("Sent!")
        except RPCError as exc:
            await query.answer(f"Could not resend: {exc}", show_alert=True)
        return

    await query.answer()


# ═══════════════════════════════════════════════════════════════════════════════
# Entry point
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    log.info("PocketFM bot starting…")
    bot.run()
