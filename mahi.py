#!/usr/bin/env python3
"""BEAX Chromium Monitor: owner-only public profile availability alerts.

No Instagram credentials, private API, proxies, or anti-detection features.
Run python mahi.py --self-test for offline logic checks.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import html
import json
import logging
import os
import re
import signal
import sqlite3
import threading
import time
import unittest
from dataclasses import dataclass, replace
from secrets import token_hex
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tempfile import TemporaryDirectory
from unittest.mock import patch
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler

LOG = logging.getLogger('beax')
USERNAME = re.compile(r'[A-Za-z0-9._]{1,30}\Z')
HOSTS = {'www.instagram.com', 'instagram.com'}
MIN_INTERVAL = 1800
GLOBAL_GAP = 60
MAX_ACCOUNTS = 10
WATCHES = {"banwatch": 1, "unbanwatch": 2, "postwatch": 4, "verifywatch": 8}
ALL_WATCHES = 15
DEFAULT_BACKOFF = 3600
BROWSER_TIMEOUT = 20000
STATUS_TEXT = {'visible': '🟢 Publicly visible', 'unavailable': '🔴 Public URL unavailable', 'unknown': '🟡 Check inconclusive', 'pending': '⚪ Not checked yet'}
HELP = ('BEAX • Chromium Monitor\n\n'
        'Monitor public profiles you own or are authorized to monitor.\n\n'
        '/add username — enable all four watches\n'
        '/banwatch username — public availability loss\n'
        '/unbanwatch username — public visibility return\n'
        '/postwatch username — public post-count/grid changes\n'
        '/verifywatch username — visible verification badge changes\n'
        '/remove username — stop monitoring\n'
        '/list — monitoring dashboard\n'
        '/check username — last saved profile card\n'
        '/scan username — same cached profile card\n'
        '/help — help\n\n'
        'Checks occur automatically. No Instagram login is used. '
        'Unavailable does not prove a ban. Login walls and rate limits are inconclusive.')


def normalize_username(raw: str) -> str:
    name = raw.strip().lstrip('@').lower()
    if not USERNAME.fullmatch(name) or name.startswith('.') or name.endswith('.') or '..' in name:
        raise ValueError('Enter a single valid Instagram username, not a URL.')
    return name


def profile_path(url: str, username: str) -> bool:
    try:
        parsed = urlsplit(url)
        return (parsed.scheme == 'https' and parsed.hostname in HOSTS
                and parsed.path.rstrip('/').lower() == '/' + username.lower())
    except ValueError:
        return False


@dataclass(frozen=True)
class Observation:
    state: str
    reason: str
    backoff: int = 0
    display_name: str = ''
    posts: str = ''
    followers: str = ''
    following: str = ''
    badge: str = 'unknown'
    avatar: bytes = b''
    post_links: tuple[str, ...] = ()


def classify(username: str, status: int, final_url: str, og_url: str = '',
             canonical: str = '', og_title: str = '', og_description: str = '',
             heading: str = '', retry_after: str = '') -> Observation:
    if status == 429:
        with contextlib.suppress(ValueError, TypeError):
            delay = max(DEFAULT_BACKOFF, int(retry_after))
            return Observation('unknown', 'Instagram rate limited this check.', delay)
        return Observation('unknown', 'Instagram rate limited this check.', DEFAULT_BACKOFF)
    if status in (401, 403, 451):
        return Observation('unknown', 'Access is restricted.', DEFAULT_BACKOFF)
    if not profile_path(final_url, username):
        return Observation('unknown', 'Redirected away from the requested profile.', DEFAULT_BACKOFF)
    if status in (404, 410):
        return Observation('unavailable', f'Public profile URL returned HTTP {status}.')
    if status != 200:
        return Observation('unknown', f'Unexpected HTTP {status}.', MIN_INTERVAL)
    content = f'{og_title} {og_description} {heading}'.lower()
    name_pattern = r'(?<![a-z0-9._])@' + re.escape(username.lower()) + r'(?![a-z0-9._])'
    if (profile_path(og_url, username) or profile_path(canonical, username)) and re.search(name_pattern, content):
        return Observation('visible', 'Public profile URL and username metadata matched.')
    return Observation('unknown', 'No definitive public profile metadata was available.', MIN_INTERVAL)


METRIC_PATTERN = re.compile(r'(?<![\w.,])([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?\s*[KMB]?)\s+(Followers|Following|Posts)\b', re.I)


def extract_metrics(description):
    # Parse only the leading public profile summary, never biography text.
    part = re.split(r'\s[-–—]\s', description, maxsplit=1)[0][:300]
    result = {}
    for value, label in METRIC_PATTERN.findall(part):
        result[label.lower()] = re.sub(r'\s+', '', value).upper()
    return {key: result.get(key, '') for key in ('posts', 'followers', 'following')}


def parse_profile_metadata(username, metadata, base):
    if base.state != 'visible':
        return base
    title = metadata.get('og_title', '')
    name = re.split(r'\(\s*@' + re.escape(username) + r'\s*\)', title, maxsplit=1, flags=re.I)[0].strip()
    if not re.search(r'\(\s*@' + re.escape(username) + r'\s*\)', title, re.I):
        name = ''
    badge = metadata.get('badge', 'unknown')
    if badge not in ('shown', 'not_shown'):
        badge = 'unknown'
    links = tuple(dict.fromkeys(x for x in metadata.get('post_links', [])
                                if isinstance(x,str) and re.fullmatch(r'/(?:p|reel)/[A-Za-z0-9_-]{1,40}/',x)))[:12]
    return replace(base, display_name=name[:80], badge=badge,post_links=links,
                   **extract_metrics(metadata.get('og_description', '')))


def allowed_avatar_url(url):
    try:
        p = urlsplit(url)
        host = p.hostname or ''
        return (p.scheme == 'https' and p.port in (443, None) and not p.username and not p.password
                and any(host == d or host.endswith('.' + d) for d in ('cdninstagram.com', 'fbcdn.net')))
    except ValueError:
        return False


def avatar_bytes(url):
    if not allowed_avatar_url(url):
        return b''
    from PIL import Image, ImageOps
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *_args, **_kwargs):
            return None
    try:
        request = Request(url, headers={'Accept': 'image/*'})
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            if not allowed_avatar_url(response.geturl()) or not response.headers.get('Content-Type', '').startswith('image/'):
                return b''
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            return b''
        with Image.open(BytesIO(raw)) as photo:
            if photo.width * photo.height > 12_000_000:
                return b''
            photo = ImageOps.fit(photo.convert('RGB'), (256, 256))
            buffer = BytesIO(); photo.save(buffer, 'JPEG', quality=88)
            return buffer.getvalue()
    except Exception:
        return b''


def profile_card(row):
    """Generate the actual Telegram card from saved observation data."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter
    w, h = 1200, 680
    image = Image.new('RGB', (w,h), '#0b151c')
    glow = Image.new('RGB', (w,h), '#0b151c'); gd = ImageDraw.Draw(glow)
    gd.ellipse((640,-310,1510,620), fill='#17483e')
    gd.ellipse((-340,400,510,1000), fill='#112d37')
    image = glow.filter(ImageFilter.GaussianBlur(118))
    d = ImageDraw.Draw(image)
    def font(size, bold=False):
        try:
            return ImageFont.truetype('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf', size)
        except OSError:
            return ImageFont.load_default(size=size)
    def text(x,y,value,size,fill='#eaf5f1',bold=False,maxwidth=None):
        value = str(value).replace('\n',' ')
        f=font(size,bold)
        if maxwidth:
            while len(value)>1 and d.textlength(value,font=f)>maxwidth:
                value=value[:-1]
            if len(value)<len(str(row.get('display_name',''))) and size==38:
                value=value.rstrip()+ '…'
        d.text((x,y),value,font=f,fill=fill,anchor='lt')
    accent={'visible':'#56e1b6','unavailable':'#ff797e','unknown':'#f2c772','pending':'#a4b9c4'}.get(row.get('observed'),'#a4b9c4')
    d.rounded_rectangle((22,22,w-22,h-22),radius=33,outline='#36524f',width=2)
    d.rounded_rectangle((64,57,110,103),radius=13,fill='#56e1b6')
    text(75,69,'B',26,'#0a2521',True)
    text(126,60,'BEAX',31,bold=True)
    text(126,96,'PROFILE MONITOR',13,'#92b9b4',True)
    status={'visible':'PUBLICLY VISIBLE','unavailable':'PUBLIC URL UNAVAILABLE','unknown':'CHECK INCONCLUSIVE','pending':'AWAITING FIRST CHECK'}.get(row.get('observed'),'CHECK INCONCLUSIVE')
    d.rounded_rectangle((63,148,496,192),radius=22,fill='#142c30',outline=accent,width=1)
    d.ellipse((80,162,94,176),fill=accent)
    text(105,160,status,18,accent,True)
    uname='@'+row['username']
    size=64
    while d.textlength(uname,font=font(size,True))>715 and size>25:
        size-=2
    text(65,222,uname,size,bold=True)
    name=row.get('display_name') or 'Display name unavailable'
    text(65,307,name,38,'#b9cfca',maxwidth=715)
    badge={'shown':'VERIFICATION BADGE VISIBLE','not_shown':'BADGE NOT SHOWN','unknown':'VERIFICATION UNKNOWN'}.get(row.get('badge'),'VERIFICATION UNKNOWN')
    text(68,369,badge,18,'#8dbbb5',True)
    cx,cy,r=985,244,115
    d.ellipse((cx-r-10,cy-r-10,cx+r+10,cy+r+10),outline=accent,width=3)
    d.ellipse((cx-r,cy-r,cx+r,cy+r),fill='#1a3c41')
    photo=row.get('avatar') or b''
    if photo:
        try:
            with Image.open(BytesIO(photo)) as source:
                avatar=ImageOps.fit(source.convert('RGB'),(r*2,r*2))
                mask=Image.new('L',avatar.size,0);ImageDraw.Draw(mask).ellipse((0,0,r*2-1,r*2-1),fill=255)
                image.paste(avatar,(cx-r,cy-r),mask)
        except Exception:
            photo=b''
    if not photo:
        d.text((cx,cy-10),row['username'][:1].upper(),font=font(80,True),fill='#79cbbb',anchor='mm')
        d.text((cx,cy+67),'PFP UNAVAILABLE',font=font(12,True),fill='#b3cecb',anchor='mm')
    for x,key,label in ((64,'posts','POSTS'),(443,'followers','FOLLOWERS'),(822,'following','FOLLOWING')):
        d.rounded_rectangle((x,431,x+314,553),radius=17,fill='#152a31',outline='#2a4447',width=1)
        val=row.get(key) or '—'
        sz=46
        while d.textlength(val,font=font(sz,True))>270 and sz>22: sz-=2
        text(x+24,451,val,sz,bold=True)
        text(x+24,512,label,15,'#9ebfbb',True)
    d.line((64,582,1137,582),fill='#35514f',width=1)
    text(64,603,'LAST CHECK',13,'#89b4b0',True)
    text(64,625,timestamp(row.get('checked',0)),18)
    text(640,603,'PROFILE DATA',13,'#89b4b0',True)
    text(640,625,timestamp(row.get('profile_at',0)) if row.get('profile_at') else 'Not available',18)
    if row.get('demo'):
        text(977,61,'DEMO DATA',15,'#9cbeb8',True)
    buffer=BytesIO(); image.save(buffer,'JPEG',quality=92,optimize=True)
    return buffer.getvalue()


class Store:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA busy_timeout=5000')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS profiles(
                username TEXT PRIMARY KEY, stable TEXT NOT NULL DEFAULT 'pending',
                observed TEXT NOT NULL DEFAULT 'pending', reason TEXT NOT NULL DEFAULT '',
                misses INTEGER NOT NULL DEFAULT 0, checked REAL NOT NULL DEFAULT 0,
                next_at REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY AUTOINCREMENT,
                message TEXT NOT NULL, next_at REAL NOT NULL DEFAULT 0);
        ''')
        # Idempotent migration for earlier BEAX databases.
        existing = {r[1] for r in self.db.execute('PRAGMA table_info(profiles)')}
        for key, definition in {
            'watch_mask': 'INTEGER NOT NULL DEFAULT 15', 'display_name': "TEXT NOT NULL DEFAULT ''",
            'posts': "TEXT NOT NULL DEFAULT ''", 'followers': "TEXT NOT NULL DEFAULT ''",
            'following': "TEXT NOT NULL DEFAULT ''", 'badge': "TEXT NOT NULL DEFAULT 'unknown'",
            'avatar': "BLOB NOT NULL DEFAULT X''", 'profile_at': 'REAL NOT NULL DEFAULT 0',
            'post_baseline': "TEXT NOT NULL DEFAULT ''", 'badge_baseline': "TEXT NOT NULL DEFAULT 'unknown'", 'seen_links': "TEXT NOT NULL DEFAULT '[]'"
        }.items():
            if key not in existing:
                self.db.execute(f'ALTER TABLE profiles ADD COLUMN {key} {definition}')
        if 'card' not in {r[1] for r in self.db.execute('PRAGMA table_info(outbox)')}:
            self.db.execute('ALTER TABLE outbox ADD COLUMN card BLOB')
        self.db.commit()

    def close(self):
        self.db.close()

    def get(self, name):
        return self.db.execute('SELECT * FROM profiles WHERE username=?', (name,)).fetchone()

    def rows(self):
        return self.db.execute('SELECT * FROM profiles ORDER BY username').fetchall()

    def add(self, name, mask=ALL_WATCHES):
        existing = self.get(name)
        if existing:
            with self.db:
                self.db.execute('UPDATE profiles SET watch_mask=watch_mask | ? WHERE username=?', (mask,name))
            return False
        if self.db.execute('SELECT count(*) FROM profiles').fetchone()[0] >= MAX_ACCOUNTS:
            raise ValueError(f'Maximum {MAX_ACCOUNTS} monitored profiles.')
        with self.db:
            self.db.execute('INSERT INTO profiles(username,watch_mask) VALUES (?,?)', (name,mask))
        return True

    def remove(self, name):
        with self.db:
            return self.db.execute('DELETE FROM profiles WHERE username=?', (name,)).rowcount > 0

    def toggle_watch(self, name, watch):
        row=self.get(name)
        if not row or watch not in WATCHES:
            return 0
        mask=row['watch_mask'] ^ WATCHES[watch]
        with self.db:
            if mask:
                self.db.execute('UPDATE profiles SET watch_mask=? WHERE username=?',(mask,name))
            else:
                self.db.execute('DELETE FROM profiles WHERE username=?',(name,))
        return mask

    def meta(self, key, default='0'):
        row = self.db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key, value):
        with self.db:
            self.db.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, str(value)))

    def due(self, now):
        if now < float(self.meta('next_request')):
            return None
        return self.db.execute('SELECT * FROM profiles WHERE next_at<=? ORDER BY next_at,username LIMIT 1', (now,)).fetchone()

    def record(self, name, obs, now, interval):
        row = self.get(name)
        if not row:
            return None
        old = row['stable']
        stable, misses = old, 0
        if obs.state == 'visible':
            stable = 'visible'
        elif obs.state == 'unavailable':
            misses = row['misses'] + 1
            if misses >= 2:
                stable = 'unavailable'
        reason = obs.reason
        if obs.state == 'unavailable' and misses < 2:
            reason += ' Awaiting a second scheduled confirmation.'
        next_at = now + max(interval, obs.backoff)
        messages = []
        mask = row['watch_mask']
        if stable != old and stable != 'pending':
            if old == 'pending':
                messages.append(f'Initial result • @{name}\n{STATUS_TEXT[stable]}')
            elif stable == 'unavailable' and mask & WATCHES['banwatch']:
                messages.append(f'BanWatch • @{name}\nPublic URL unavailable (two scheduled observations). Not proof of a ban.')
            elif stable == 'visible' and mask & WATCHES['unbanwatch']:
                messages.append(f'UnbanWatch • @{name}\nPublic visibility returned. Not proof of an account unban.')
        post_baseline, badge_baseline = row['post_baseline'], row['badge_baseline']
        seen_links=json.loads(row['seen_links'])
        if obs.state == 'visible':
            if obs.posts:
                if post_baseline and obs.posts.replace(',', '') != post_baseline.replace(',', '') and mask & WATCHES['postwatch']:
                    messages.append(f'PostWatch • @{name}\nPublic post count: {post_baseline} → {obs.posts}. This may reflect posting, removal or rounded counts.')
                post_baseline = obs.posts
            if obs.post_links:
                fresh=[x for x in obs.post_links if x not in seen_links]
                if seen_links and fresh and mask & WATCHES['postwatch']:
                    messages.append(f'PostWatch • @{name}\n{len(fresh)} newly observed public grid link(s):\n'+'\n'.join('https://www.instagram.com'+x for x in fresh[:4])+'\nVisibility or pinning changes may also reveal older posts.')
                seen_links=list(dict.fromkeys([*obs.post_links,*seen_links]))[:100]
            if obs.badge in ('shown','not_shown'):
                if badge_baseline in ('shown','not_shown') and badge_baseline != obs.badge and mask & WATCHES['verifywatch']:
                    messages.append(f'VerifyWatch • @{name}\nVerification badge is now ' + ('visible.' if obs.badge=='shown' else 'not shown in the visible profile header.') + ' This is a public observation, not official verification status.')
                badge_baseline = obs.badge
        with self.db:
            self.db.execute('UPDATE profiles SET stable=?, observed=?, reason=?, misses=?, checked=?, next_at=? WHERE username=?',
                            (stable, obs.state, reason, misses, now, next_at, name))
            if obs.state == 'visible':
                self.db.execute('UPDATE profiles SET display_name=?,posts=?,followers=?,following=?,badge=?,avatar=?,profile_at=?,post_baseline=?,badge_baseline=?,seen_links=? WHERE username=?',
                                (obs.display_name,obs.posts,obs.followers,obs.following,obs.badge,obs.avatar,now,post_baseline,badge_baseline,json.dumps(seen_links),name))
            self.db.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                            ('next_request', str(now + max(GLOBAL_GAP, obs.backoff))))
            if messages:
                card=profile_card(dict(self.get(name)))
                for message in messages:
                    self.db.execute('INSERT INTO outbox(message,card) VALUES(?,?)', (message,card))
        return messages[0] if messages else None

    def pending_alert(self):
        return self.db.execute('SELECT * FROM outbox WHERE next_at<=? ORDER BY id LIMIT 1', (time.time(),)).fetchone()

    def alert_sent(self, alert_id):
        with self.db:
            self.db.execute('DELETE FROM outbox WHERE id=?', (alert_id,))

    def alert_retry(self, alert_id, delay):
        with self.db:
            self.db.execute('UPDATE outbox SET next_at=? WHERE id=?', (time.time() + delay, alert_id))


class Browser:
    def __init__(self):
        self.driver = self.browser = self.context = None

    async def start(self):
        if self.browser and self.browser.is_connected() and self.context:
            return
        await self.close()
        from playwright.async_api import async_playwright
        self.driver = await async_playwright().start()
        options = {'headless': True}
        executable = os.environ.get('CHROMIUM_EXECUTABLE')
        if executable:
            options['executable_path'] = executable
        try:
            self.browser = await self.driver.chromium.launch(**options)
            self.context = await self.browser.new_context(accept_downloads=False)
        except Exception:
            await self.close()
            raise

    async def close(self):
        if self.context:
            with contextlib.suppress(Exception):
                await self.context.close()
        if self.browser:
            with contextlib.suppress(Exception):
                await self.browser.close()
        if self.driver:
            with contextlib.suppress(Exception):
                await self.driver.stop()
        self.browser = self.driver = self.context = None

    async def probe(self, username):
        page = None
        try:
            await self.start()
            page = await self.context.new_page()
            response = await page.goto(f'https://www.instagram.com/{username}/', wait_until='domcontentloaded', timeout=BROWSER_TIMEOUT)
            if response is None:
                return Observation('unknown', 'Navigation did not return a response.', MIN_INTERVAL)
            if response.status != 200 or not profile_path(page.url, username):
                return classify(username, response.status, page.url, retry_after=response.headers.get('retry-after', ''))
            await page.wait_for_timeout(1200)
            metadata = await page.evaluate('''username => {
                const header = [...document.querySelectorAll('main header')].find(h =>
                    [...h.querySelectorAll('h1,h2')].some(e => e.textContent.trim().toLowerCase() === username));
                const complete = header && ['posts','followers','following'].every(word => header.innerText.toLowerCase().includes(word));
                const badge = header?.querySelector('svg[aria-label="Verified"]') ? 'shown' : complete ? 'not_shown' : 'unknown';
                const img = header ? [...header.querySelectorAll('img')].find(i => i.alt.toLowerCase().includes('profile picture')) : null;
                const post_links = header ? [...document.querySelectorAll('main article a[href]')]
                    .map(a => {try {const u=new URL(a.href); return u.hostname==='www.instagram.com' ? u.pathname : '';}catch{return '';}})
                    .filter(x => /^\\/(p|reel)\\/[A-Za-z0-9_-]+\\/$/.test(x)).slice(0,12) : [];
                return {post_links,og_url:document.querySelector('meta[property="og:url"]')?.content || '',
                    canonical:document.querySelector('link[rel="canonical"]')?.href || '',
                    og_title:document.querySelector('meta[property="og:title"]')?.content || '',
                    og_description:document.querySelector('meta[property="og:description"]')?.content || '',
                    heading:document.title || '', badge,
                    avatar_url:img?.currentSrc || document.querySelector('meta[property="og:image"]')?.content || ''};
            }''',username)
            fields={k:metadata[k] for k in ('og_url','canonical','og_title','og_description','heading')}
            obs=classify(username,response.status,page.url,**fields)
            obs=parse_profile_metadata(username,metadata,obs)
            if obs.state=='visible' and metadata.get('avatar_url'):
                obs=replace(obs,avatar=await asyncio.to_thread(avatar_bytes,metadata['avatar_url']))
            return obs
        except Exception as exc:
            LOG.warning('Chromium check failed: %s', type(exc).__name__)
            return Observation('unknown', 'Browser or network check failed.', MIN_INTERVAL)
        finally:
            if page:
                with contextlib.suppress(Exception):
                    await page.close()


class TelegramError(Exception):
    def __init__(self, status=0, delay=0, description=""):
        self.status, self.delay, self.description = status, delay, str(description)
        super().__init__(f'Telegram API error ({status})')


class Telegram:
    def __init__(self, token):
        self.base = f'https://api.telegram.org/bot{token}/'

    def _request(self, method, payload, timeout, photo=None):
        if photo is None:
            data,content_type=json.dumps(payload).encode(),'application/json'
        else:
            boundary='beax'+token_hex(16)
            parts=[]
            for key,value in payload.items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{json.dumps(value) if isinstance(value,(list,dict)) else value}\r\n'.encode())
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="profile.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode()+photo+b'\r\n')
            parts.append(f'--{boundary}--\r\n'.encode())
            data,content_type=b''.join(parts),'multipart/form-data; boundary='+boundary
        request = Request(self.base + method, data=data, headers={'Content-Type':content_type})
        try:
            with urlopen(request, timeout=timeout) as response:
                result = json.load(response)
        except HTTPError as exc:
            delay,description=0,''
            with contextlib.suppress(Exception):
                result=json.load(exc)
                delay=int(result.get('parameters',{}).get('retry_after',0))
                description=result.get('description','')
            raise TelegramError(exc.code,delay,description) from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise TelegramError() from None
        if not result.get('ok'):
            raise TelegramError(int(result.get('error_code',0)),int(result.get('parameters',{}).get('retry_after',0)),result.get('description',''))
        return result['result']

    async def call(self, method, payload=None, timeout=15):
        return await asyncio.to_thread(self._request, method, payload or {}, timeout)

    async def send(self, owner, message, photo=None, markup=None, formatted=False):
        payload={'chat_id':owner,'caption':message[:1024]} if photo else {'chat_id':owner,'text':message,'link_preview_options':{'is_disabled':True}}
        if formatted:
            payload['parse_mode']='HTML'
        if markup:
            payload['reply_markup']=markup
        return await self.ui_call('sendPhoto' if photo else 'sendMessage',payload,photo=photo)

    async def ui_call(self, method, payload, photo=None):
        async def request(parameters):
            return await asyncio.to_thread(self._request,method,parameters,30,photo)
        try:
            return await request(payload)
        except TelegramError as exc:
            # If the client's Telegram build/bot account rejects optional decorations,
            # retry once with plain, standard inline buttons; do not retry rate limits.
            if exc.status==400 and 'reply_markup' in payload and optional_decoration(payload['reply_markup']) and 'not modified' not in exc.description.lower():
                return await request({**payload,'reply_markup':plain_markup(payload['reply_markup'])})
            raise

    async def edit_screen(self,owner,message_id,screen):
        try:
            await self.ui_call('editMessageText',{'chat_id':owner,'message_id':message_id,'text':screen.text,'parse_mode':'HTML','reply_markup':screen.markup,'link_preview_options':{'is_disabled':True}})
            return message_id
        except TelegramError as exc:
            if exc.status==400 and 'not modified' in exc.description.lower():
                return message_id
            if exc.status!=400:
                raise
        # Telegram cannot transform a photo message into a text message.
        return None


def timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).strftime('%d %b %Y %H:%M UTC') if value else 'Never'


def command(store, message):
    text = message.strip()
    parts = text.split(maxsplit=1)
    if not parts:
        return None
    name = parts[0].split('@')[0].lower()
    if name in ('/start', '/help'):
        return HELP
    if name == '/list':
        rows = store.rows()
        if not rows:
            return 'No profiles yet. Use /add username.'
        return 'BEAX • Monitoring\n\n' + '\n'.join(f"@{r['username']} — {STATUS_TEXT[r['observed']]}" for r in rows)
    if name not in ('/add', '/remove', '/check', '/scan') and name.lstrip('/') not in WATCHES:
        return 'Use /help to view commands.'
    try:
        username = normalize_username(parts[1] if len(parts) > 1 else '')
        if name == '/add':
            return f'Added @{username}. All four watches enabled.' if store.add(username) else f'Already monitoring @{username}. All four watches enabled.'
        if name.lstrip('/') in WATCHES:
            watch=name.lstrip('/')
            store.add(username,WATCHES[watch])
            return f'{watch} enabled for @{username}. Checks continue on the regular schedule.'
        if name == '/remove':
            return f'Removed @{username}.' if store.remove(username) else 'That profile is not monitored.'
        row = store.get(username)
        if not row:
            return 'Add that profile first using /add username.'
        return (f'@{username}\nLatest: {STATUS_TEXT[row["observed"]]}\n'
                f'Last confirmed: {STATUS_TEXT[row["stable"]]}\n'
                f'{row["reason"] or "Waiting for scheduled check."}\nChecked: {timestamp(row["checked"])}\n'
                f'Next eligible: {timestamp(max(row["next_at"], float(store.meta("next_request")))) if row["next_at"] else "When scheduler permits"}')
    except ValueError as exc:
        return str(exc)


WATCH_LABELS={'banwatch':'BanWatch','unbanwatch':'UnbanWatch','postwatch':'PostWatch','verifywatch':'VerifyWatch'}
WATCH_ICONS={'banwatch':'🔴','unbanwatch':'🟢','postwatch':'🗂','verifywatch':'🔹'}
WATCH_STYLES={'banwatch':'danger','unbanwatch':'success','postwatch':'primary','verifywatch':'primary'}
SCREEN_KEYS={'scan','add',*WATCHES}


@dataclass(frozen=True)
class Screen:
    text: str
    markup: dict
    photo: bytes | None = None


def button(key,label,icon,callback=None,style=None,url=None):
    b={'text':f'{icon} {label}'.strip()}
    custom=os.environ.get('EMOJI_BTN_'+key.upper(),'').strip()
    if custom.isdigit():
        b['text']=label
        b['icon_custom_emoji_id']=custom
    if style and os.environ.get('BUTTON_STYLES','1').lower() not in ('0','false','off'):
        b['style']=style
    if callback is not None:
        b['callback_data']=callback
    elif url is not None:
        b['url']=url
    else:
        raise ValueError('Button needs an action.')
    return b


def keyboard(*rows):
    return {'inline_keyboard':[list(row) for row in rows]}


def optional_decoration(markup):
    return any('style' in b or 'icon_custom_emoji_id' in b for row in markup.get('inline_keyboard',[]) for b in row)


def plain_markup(markup):
    def plain(b):
        cleaned={k:v for k,v in b.items() if k not in ('style','icon_custom_emoji_id')}
        if 'icon_custom_emoji_id' in b:
            action=b.get('callback_data','')
            kind=action.split(':')[-1] if action.startswith('ask:') else action.split(':')[0]
            icon=WATCH_ICONS.get(kind,{'scan':'🔎','add':'➕','home':'⌂','list':'📋','settings':'⚙️','help':'❔','card':'🔎','manage':'⚙','confirm':'■','remove':'■','toggle':'○'}.get(kind,'•'))
            cleaned['text']=icon+' '+cleaned['text']
        return cleaned
    return keyboard(*[[plain(b) for b in row] for row in markup.get('inline_keyboard',[])])


def back_button():
    return button('HOME','Main menu','⌂','home')


def heading(title):
    return '<b>BEAX / '+html.escape(title)+'</b>\n'


def block(text):
    # Callers construct trusted markup from escaped data.
    return '<blockquote>'+text+'</blockquote>'


def owner_interval():
    try:
        return max(MIN_INTERVAL,int(os.environ.get('CHECK_INTERVAL_SECONDS',str(MIN_INTERVAL))))
    except ValueError:
        return MIN_INTERVAL


def home_screen(store):
    rows=store.rows()
    count=sum(r['watch_mask'].bit_count() for r in rows)
    text=heading('MONITORING')+'\n'+block('🟢 <b>Chromium engine</b>\n'+f'<b>{len(rows)}</b> profiles · <b>{count}</b> active watches\nScheduled checks: at least {owner_interval()//60} min per profile')+'\n\nChoose a watch or open a saved profile.'
    return Screen(text,keyboard(
        [button('SCAN','Profile scan','🔎','ask:scan','primary')],
        [button('BANWATCH','BanWatch','🔴','ask:banwatch','danger'),button('UNBANWATCH','UnbanWatch','🟢','ask:unbanwatch','success')],
        [button('POSTWATCH','PostWatch','🗂','ask:postwatch','primary'),button('VERIFYWATCH','VerifyWatch','🔹','ask:verifywatch','primary')],
        [button('ADD','All watches','➕','ask:add','success'),button('LIST','My watches','📋','list')],
        [button('SETTINGS','Settings','⚙️','settings'),button('HELP','Help','❔','help')]))


def prompt_screen(mode):
    title={'scan':'PROFILE SCAN','add':'ENABLE ALL WATCHES'}.get(mode,WATCH_LABELS.get(mode,'MONITOR').upper())
    detail={'scan':'Enter a monitored username to open its latest saved profile card. This does not bypass the normal check schedule.',
        'add':'Enable all four monitoring modes for an account you own or are authorized to monitor.',
        'banwatch':'Receive an alert after confirmed public URL unavailability. This is not proof of a ban.',
        'unbanwatch':'Receive an alert when public profile visibility returns.',
        'postwatch':'Watch observable post-count and public grid-link changes.',
        'verifywatch':'Watch changes in the publicly displayed verification badge.'}.get(mode,'')
    return Screen(heading(title)+'\n'+block(detail+'\n\nSend an Instagram username: <code>@username</code>'),keyboard([button('CANCEL','Cancel','✕','home','danger')]))


def list_screen(store,notice=''):
    rows=store.rows()
    text=heading('MY WATCHES')+'\n'
    if notice:
        text+=html.escape(notice)+'\n\n'
    if not rows:
        text+=block('No monitored profiles yet. Choose a watch to start.')
    else:
        text+=block('\n'.join(f"<b>@{html.escape(r['username'])}</b> · {html.escape(STATUS_TEXT[r['observed']])} · {r['watch_mask'].bit_count()} watches" for r in rows))
    buttons=[[button('PROFILE','@'+r['username'],'•','manage:'+r['username'])] for r in rows]
    buttons.append([button('REFRESH','Refresh','↻','list'),back_button()])
    return Screen(text,keyboard(*buttons))


def manage_screen(store,name,notice=''):
    r=store.get(name)
    if not r:
        return list_screen(store,'Profile is no longer monitored.')
    name=html.escape(name)
    active=[f"{'🟢' if r['watch_mask']&bit else '⚪'} {label}" for (watch,bit),label in zip(WATCHES.items(),WATCH_LABELS.values())]
    text=heading('@'+name)+'\n'+block(html.escape(STATUS_TEXT[r['observed']])+'\n'+'\n'.join(active)+'\nLast check: '+html.escape(timestamp(r['checked'])))
    if notice:
        text+='\n\n'+html.escape(notice)
    rows=[[button('CARD','View profile card','🔎','card:'+name,'primary')]]
    for i in range(0,4,2):
        rows.append([button(watch.upper(),WATCH_LABELS[watch], '✓' if r['watch_mask']&WATCHES[watch] else '○', 'toggle:'+watch+':'+name, 'success' if r['watch_mask']&WATCHES[watch] else None) for watch in list(WATCHES)[i:i+2]])
    rows.append([button('STOP','Remove profile','■','confirm:'+name,'danger')])
    rows.append([button('LIST','My watches','‹','list'),back_button()])
    return Screen(text,keyboard(*rows))


def settings_screen(store):
    buttons='Colored' if os.environ.get('BUTTON_STYLES','1').lower() not in ('0','false','off') else 'Standard'
    return Screen(heading('SETTINGS')+'\n'+block('Access: <b>Owner only</b>\nSource: <b>Public Chromium</b>\nProfile limit: <b>'+str(MAX_ACCOUNTS)+'</b>\nInterval: <b>'+str(owner_interval()//60)+' min minimum</b>\nButton style: <b>'+buttons+'</b>\nInstagram session: <b>Not required</b>')+'\n\nConfigure the interval and custom emoji IDs through your deployment environment.',keyboard([back_button()]))


def help_screen():
    return Screen(heading('HELP')+'\n'+block(html.escape(HELP))+'\n\nA public URL or badge observation may be inconclusive.',keyboard([back_button()]))


def card_screen(store,name):
    r=store.get(name)
    if not r:
        return Screen(heading('PROFILE SCAN')+'\n'+block('No saved result for <b>@'+html.escape(name)+'</b>. Enable a watch to schedule a check.'),keyboard([button('ADD','Enable all watches','➕','enable:'+name,'success')],[back_button()]))
    caption=heading('@'+name)+'\n'+block(html.escape(STATUS_TEXT[r['observed']])+'\n'+html.escape(r['reason'] or 'Waiting for scheduled check.')+'\nChecked: '+html.escape(timestamp(r['checked'])))
    return Screen(caption,keyboard([button('OPEN','Open public profile','↗',url='https://www.instagram.com/'+name+'/',style='primary')],[button('PROFILE','Manage watches','⚙','manage:'+name),back_button()]),profile_card(dict(r)))


def set_pending(store,mode=''):
    store.set_meta('ui_pending',mode)


def apply_input(store,mode,raw):
    try:
        name=normalize_username(raw)
        if mode=='scan':
            return card_screen(store,name)
        if mode=='add':
            store.add(name)
            return manage_screen(store,name,'All four watches enabled. A scheduled check will follow.')
        if mode in WATCHES:
            store.add(name,WATCHES[mode])
            return manage_screen(store,name,WATCH_LABELS[mode]+' enabled. A scheduled check will follow.')
        if mode=='remove':
            if not store.get(name):
                return list_screen(store,'Profile not found.')
            return confirm_screen(name)
        raise ValueError('Unknown action.')
    except ValueError as exc:
        return Screen(heading('INPUT REQUIRED')+'\n'+block(html.escape(str(exc))),keyboard([button('RETRY','Try again','↻','ask:'+mode) if mode in SCREEN_KEYS else back_button()],[back_button()]))


def confirm_screen(name):
    return Screen(heading('REMOVE PROFILE')+'\n'+block('Stop all watches for <b>@'+html.escape(name)+'</b>?'),keyboard([button('CONFIRM','Remove','■','remove:'+name,'danger')],[button('CANCEL','Cancel','‹','manage:'+name)]))


def callback_screen(store,data):
    action,_,arg=data.partition(':')
    set_pending(store)
    if action=='home':return home_screen(store)
    if action=='list':return list_screen(store)
    if action=='help':return help_screen()
    if action=='settings':return settings_screen(store)
    if action=='ask' and arg in SCREEN_KEYS:
        set_pending(store,arg);return prompt_screen(arg)
    try:
        if action=='toggle':
            watch,_,target=arg.partition(':')
            name=normalize_username(target)
            if watch not in WATCHES or not store.get(name):return list_screen(store,'Watch not found.')
            mask=store.toggle_watch(name,watch)
            return manage_screen(store,name,'Watch settings updated.') if mask else list_screen(store,'Last watch disabled; profile removed.')
        if action in ('manage','confirm','remove','card','enable'):
            name=normalize_username(arg)
            if action=='manage':return manage_screen(store,name)
            if action=='confirm':return confirm_screen(name) if store.get(name) else list_screen(store,'Profile not found.')
            if action=='remove':
                store.remove(name);return list_screen(store,'Profile removed.')
            if action=='card':return card_screen(store,name)
            if action=='enable':return apply_input(store,'add',name)
    except ValueError as exc:
        return Screen(heading('NOTICE')+'\n'+block(html.escape(str(exc))),keyboard([back_button()]))
    return home_screen(store)


def message_screen(store,text):
    text=text.strip()
    if not text:return home_screen(store)
    parts=text.split(maxsplit=1);cmd=parts[0].split('@')[0].lower() if parts[0].startswith('/') else ''
    pending=store.meta('ui_pending','')
    if cmd:
        set_pending(store)
        mode=cmd.lstrip('/')
        if mode=='check':mode='scan'
        if mode in SCREEN_KEYS:
            if len(parts)==1:
                set_pending(store,mode);return prompt_screen(mode)
            result=apply_input(store,mode,parts[1]);return result
        if mode=='remove' and len(parts)==2:return apply_input(store,'remove',parts[1])
        if mode=='list':return list_screen(store)
        if mode=='help':return help_screen()
        if mode in ('settings','admin'):return settings_screen(store)
        return home_screen(store)
    if pending in SCREEN_KEYS:
        set_pending(store);return apply_input(store,pending,text)
    # A bare username retrieves cached data only; it never starts surveillance.
    return apply_input(store,'scan',text)


def owner_callback(query,owner):
    message=query.get('message') or {}
    return (query.get('from',{}).get('id')==owner and message.get('chat',{}).get('id')==owner and message.get('chat',{}).get('type')=='private')


async def show_screen(bot,owner,store,screen,message_id=None,force_new=False):
    # Text menus are edited in place; a new photo card must be sent separately.
    if screen.photo:
        await bot.send(owner,screen.text,screen.photo,screen.markup,formatted=True)
        return
    current=0 if force_new else (message_id or int(store.meta('ui_message','0')))
    if current:
        current=await bot.edit_screen(owner,current,screen)
    if not current:
        msg=await bot.send(owner,screen.text,markup=screen.markup,formatted=True)
        current=msg['message_id']
    store.set_meta('ui_message',current)


def is_owner_message(message, owner):
    return (message.get('chat', {}).get('type') == 'private' and
            message.get('chat', {}).get('id') == owner and
            message.get('from', {}).get('id') == owner)


async def poll(bot, owner, store, stop):
    offset = int(store.meta('telegram_offset'))
    delay = 2
    while not stop.is_set():
        try:
            updates = await bot.call('getUpdates', {'offset': offset, 'timeout': 25, 'allowed_updates': ['message','callback_query']}, timeout=35)
            for update in updates:
                message = update.get('message', {})
                query=update.get('callback_query')
                if query and owner_callback(query,owner):
                    try:
                        await bot.call('answerCallbackQuery',{'callback_query_id':query['id']})
                    except TelegramError as exc:
                        # An expired callback cannot be answered; still consume it.
                        if exc.status!=400:raise
                    else:
                        screen=callback_screen(store,query.get('data',''))
                        from_photo=bool(query.get('message',{}).get('photo'))
                        mid=None if from_photo else query.get('message',{}).get('message_id')
                        # Commit this update before network delivery so a failed UI edit
                        # cannot run a watch toggle twice on the same callback.
                        offset=int(update['update_id'])+1
                        store.set_meta('telegram_offset',offset)
                        await show_screen(bot,owner,store,screen,mid,force_new=from_photo)
                elif is_owner_message(message,owner) and message.get('text'):
                    text=message['text'];screen=message_screen(store,text)
                    offset=int(update['update_id'])+1
                    store.set_meta('telegram_offset',offset)
                    start=bool(text.strip() and text.strip().split(maxsplit=1)[0].split('@')[0].lower()=='/start')
                    await show_screen(bot,owner,store,screen,force_new=start)
                offset = int(update['update_id']) + 1
                store.set_meta('telegram_offset', offset)
            delay = 2
        except TelegramError as exc:
            LOG.warning('Telegram polling: %s', exc)
            if exc.status in (401, 404):
                raise RuntimeError('Invalid Telegram bot token.') from None
            if exc.status == 409:
                LOG.error('Telegram conflict: disable any existing webhook or other bot instance.')
            await asyncio.sleep(max(delay, exc.delay))
            delay = min(delay * 2, 60)


async def monitor(browser, store, interval, stop, health):
    while not stop.is_set():
        health['heartbeat'] = time.monotonic()
        row = store.due(time.time())
        if row:
            # Reserve globally before any network access, including across a restart.
            store.set_meta('next_request', time.time() + GLOBAL_GAP)
            obs = await browser.probe(row['username'])
            store.record(row['username'], obs, time.time(), interval)
            LOG.info('Scheduled observation: %s', obs.state)
        await asyncio.sleep(3)


async def dispatch(bot, owner, store, stop):
    while not stop.is_set():
        row = store.pending_alert()
        if row:
            try:
                await bot.send(owner, row['message'], row['card'], keyboard([button('LIST','My watches','📋','list'),back_button()]))
                store.alert_sent(row['id'])
            except TelegramError as exc:
                store.alert_retry(row['id'], max(60, exc.delay))
        await asyncio.sleep(3)


def health_server(port, health):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.split('?')[0] not in ('/', '/health'):
                self.send_error(404)
                return
            fresh = time.monotonic() - health.get('heartbeat', 0) < 120
            body = json.dumps({'status': 'ok' if fresh else 'starting_or_stalled'}).encode()
            self.send_response(200 if fresh else 503)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(('0.0.0.0', port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


async def run():
    token = os.environ.get('BOT_TOKEN', '').strip()
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+', token):
        raise RuntimeError('Set BOT_TOKEN in environment variables.')
    owner = int(os.environ.get('OWNER_ID', '0'))
    if owner <= 0:
        raise RuntimeError('Set OWNER_ID to your numeric Telegram user ID.')
    interval = max(MIN_INTERVAL, int(os.environ.get('CHECK_INTERVAL_SECONDS', str(MIN_INTERVAL))))
    store = Store(os.environ.get('DB_PATH', 'data/monitor.sqlite3'))
    browser = Browser()
    bot = Telegram(token)
    stop = asyncio.Event()
    health = {}
    server = health_server(int(os.environ.get('PORT', '10000')), health)
    tasks = []
    try:
        # Fail early for missing Chromium rather than silently running a broken monitor.
        await browser.start()
        # Register the available slash commands without exposing an owner panel to strangers.
        with contextlib.suppress(TelegramError):
            await bot.call('setMyCommands',{'scope':{'type':'chat','chat_id':owner},'commands':[{'command':c,'description':d} for c,d in [('start','Main menu'),('scan','Saved profile card'),('add','Enable all watches'),('banwatch','Availability loss'),('unbanwatch','Visibility return'),('postwatch','Post changes'),('verifywatch','Badge changes'),('list','My watches'),('remove','Remove profile'),('help','Help')]]})
        health['heartbeat'] = time.monotonic()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, stop.set)
        tasks = [asyncio.create_task(poll(bot, owner, store, stop)),
                 asyncio.create_task(monitor(browser, store, interval, stop, health)),
                 asyncio.create_task(dispatch(bot, owner, store, stop)),
                 asyncio.create_task(stop.wait())]
        LOG.info('Chromium monitor started; minimum per-profile interval: %ss', interval)
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        stop.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await browser.close()
        await asyncio.to_thread(server.shutdown)
        server.server_close()
        store.close()


class SelfTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(':memory:')
        self.url = 'https://www.instagram.com/example/'

    def tearDown(self):
        self.store.close()

    def test_validators(self):
        self.assertEqual(normalize_username('@Example'), 'example')
        for bad in ('a/b', 'https://instagram.com/example', '..', '', '.a', 'a..b'):
            with self.assertRaises(ValueError):
                normalize_username(bad)

    def test_visible(self):
        self.assertEqual(classify('example', 200, self.url, canonical=self.url, og_title='Example (@example)').state, 'visible')

    def test_login_wall(self):
        self.assertEqual(classify('example', 200, 'https://www.instagram.com/accounts/login/').state, 'unknown')
        self.assertEqual(classify('example', 200, self.url, canonical=self.url, og_title='Instagram').state, 'unknown')

    def test_rate_limits(self):
        self.assertEqual(classify('example', 429, self.url).backoff, 3600)
        self.assertEqual(classify('example', 429, self.url, retry_after='7200').backoff, 7200)
        self.assertEqual(classify('example', 403, self.url).state, 'unknown')

    def test_status_and_confirmation(self):
        self.store.add('example')
        self.assertEqual(classify('example', 404, self.url).state, 'unavailable')
        self.store.record('example', Observation('visible', 'ok'), 100, MIN_INTERVAL)
        self.assertEqual(self.store.get('example')['stable'], 'visible')
        self.store.record('example', Observation('unavailable', '404'), 1900, MIN_INTERVAL)
        self.assertEqual(self.store.get('example')['stable'], 'visible')
        self.store.record('example', Observation('unknown', 'blocked'), 3700, MIN_INTERVAL)
        self.store.record('example', Observation('unavailable', '404'), 5500, MIN_INTERVAL)
        self.assertEqual(self.store.get('example')['stable'], 'visible')
        self.store.record('example', Observation('unavailable', '404'), 7300, MIN_INTERVAL)
        self.assertEqual(self.store.get('example')['stable'], 'unavailable')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0], 2)
        self.store.record('example', Observation('visible', 'ok'), 9100, MIN_INTERVAL)
        self.assertEqual(self.store.get('example')['stable'], 'visible')

    def test_global_backoff(self):
        self.store.add('example')
        self.store.add('other')
        self.store.record('example', Observation('unknown', '429', 3600), 100, MIN_INTERVAL)
        self.assertIsNone(self.store.due(3699))
        self.assertEqual(self.store.due(3700)['username'], 'other')

    def test_owner_gate(self):
        self.assertTrue(is_owner_message({'chat': {'type': 'private', 'id': 42}, 'from': {'id': 42}}, 42))
        self.assertFalse(is_owner_message({'chat': {'type': 'private', 'id': 12}, 'from': {'id': 12}}, 42))
        self.assertFalse(is_owner_message({'chat': {'type': 'group', 'id': 42}, 'from': {'id': 42}}, 42))

    def test_persist(self):
        with TemporaryDirectory() as directory:
            path = str(Path(directory) / 'tests.sqlite3')
            first = Store(path)
            first.add('example')
            first.record('example', Observation('visible', 'ok'), 100, MIN_INTERVAL)
            first.close()
            second = Store(path)
            try:
                self.assertEqual(second.get('example')['stable'], 'visible')
                self.assertEqual(second.meta('next_request'), '160')
                self.assertIsNotNone(second.pending_alert())
            finally:
                second.close()

    def test_telegram_retry_after(self):
        error = HTTPError('https://api.telegram.org/', 429, 'limited', {}, BytesIO(b'{"ok":false,"parameters":{"retry_after":90}}'))
        with patch(__name__ + '.urlopen', side_effect=error):
            with self.assertRaises(TelegramError) as raised:
                Telegram('123:fake')._request('getUpdates', {}, 1)
        self.assertEqual(raised.exception.delay, 90)
        self.assertEqual(raised.exception.status, 429)

    def test_health_endpoint(self):
        state = {'heartbeat': time.monotonic()}
        server = health_server(0, state)
        try:
            with urlopen(f'http://127.0.0.1:{server.server_port}/health', timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(json.load(response), {'status': 'ok'})
        finally:
            server.shutdown()
            server.server_close()

    def test_public_metadata(self):
        base=Observation('visible','ok')
        obs=parse_profile_metadata('example',{'og_title':'Example (@example) • Instagram','og_description':'1,234 Followers, 163 Following, 45 Posts - See Instagram photos','badge':'shown'},base)
        self.assertEqual((obs.display_name,obs.posts,obs.followers,obs.following,obs.badge),('Example','45','1,234','163','shown'))
        self.assertEqual(extract_metrics('unavailable')['followers'],'')
        self.assertFalse(allowed_avatar_url('https://cdninstagram.com.evil.test/a.jpg'))
        self.assertTrue(allowed_avatar_url('https://scontent.cdninstagram.com/a.jpg'))

    def test_watches_and_unknown(self):
        self.store.add('example',WATCHES['postwatch']|WATCHES['verifywatch'])
        self.store.record('example',Observation('visible','ok',posts='12',badge='shown'),100,MIN_INTERVAL)
        self.store.record('example',Observation('unknown','blocked'),1900,MIN_INTERVAL)
        self.store.record('example',Observation('visible','ok',posts='13',badge='not_shown'),3700,MIN_INTERVAL)
        alerts=self.store.db.execute('SELECT message,card FROM outbox ORDER BY id').fetchall()
        self.assertEqual(len(alerts),3)
        self.assertIn('PostWatch',alerts[1]['message'])
        self.assertIn('VerifyWatch',alerts[2]['message'])
        self.assertTrue(alerts[1]['card'].startswith(b'\xff\xd8'))
        self.store.record('example',Observation('visible','ok',posts='13',badge='unknown'),5500,MIN_INTERVAL)
        self.assertEqual(self.store.get('example')['badge_baseline'],'not_shown')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0],3)

    def test_post_links(self):
        self.store.add('example', WATCHES['postwatch'])
        self.store.record('example',Observation('visible','ok',post_links=('/p/first/',)),100,MIN_INTERVAL)
        self.store.record('example',Observation('visible','ok',post_links=('/p/second/','/p/first/')),1900,MIN_INTERVAL)
        rows=self.store.db.execute('SELECT message FROM outbox ORDER BY id').fetchall()
        self.assertEqual(len(rows),2)
        self.assertIn('/p/second/',rows[1]['message'])
        self.store.record('example',Observation('visible','ok',post_links=('/p/first/',)),3700,MIN_INTERVAL)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0],2)

    def test_existing_database_migration(self):
        with TemporaryDirectory() as directory:
            path=str(Path(directory)/'prior.sqlite3')
            conn=sqlite3.connect(path)
            conn.executescript("CREATE TABLE profiles(username TEXT PRIMARY KEY,stable TEXT DEFAULT 'pending', observed TEXT DEFAULT 'pending',reason TEXT DEFAULT '',misses INTEGER DEFAULT 0,checked REAL DEFAULT 0,next_at REAL DEFAULT 0); INSERT INTO profiles(username) VALUES('example');")
            conn.close()
            upgraded=Store(path)
            try:
                self.assertEqual(upgraded.get('example')['watch_mask'],15)
                self.assertEqual(upgraded.get('example')['seen_links'],'[]')
            finally:
                upgraded.close()

    def test_multipart_photo(self):
        class Reply(BytesIO):
            pass
        with patch(__name__+'.urlopen',return_value=Reply(b'{"ok":true,"result":{}}')) as request:
            Telegram('123:fake')._request('sendPhoto',{'chat_id':42,'caption':'test'},5,b'photo-example')
            req=request.call_args.args[0]
            self.assertIn('multipart/form-data',req.headers['Content-type'])
            self.assertIn(b'photo-example',req.data)

    def test_ui_keyboard_and_modes(self):
        screen=home_screen(self.store)
        data=[b.get('callback_data') for row in screen.markup['inline_keyboard'] for b in row]
        for key in ('scan','add',*WATCHES):self.assertIn('ask:'+key,data)
        self.assertIn('list',data)
        callback_screen(self.store,'ask:banwatch')
        self.assertEqual(self.store.meta('ui_pending',''),'banwatch')
        result=message_screen(self.store,'@example')
        self.assertIn('BanWatch enabled',result.text)
        self.assertEqual(self.store.get('example')['watch_mask'],1)
        callback_screen(self.store,'toggle:postwatch:example')
        self.assertEqual(self.store.get('example')['watch_mask'],5)
        callback_screen(self.store,'confirm:example')
        self.assertIsNotNone(self.store.get('example'))
        callback_screen(self.store,'remove:example')
        self.assertIsNone(self.store.get('example'))

    def test_ui_owner_and_fallback(self):
        self.assertTrue(owner_callback({'from':{'id':42},'message':{'chat':{'id':42,'type':'private'}}},42))
        self.assertFalse(owner_callback({'from':{'id':12},'message':{'chat':{'id':42,'type':'private'}}},42))
        with patch.dict(os.environ,{'EMOJI_BTN_SCAN':'12345','BUTTON_STYLES':'1'}):
            kb=home_screen(self.store).markup
            self.assertTrue(optional_decoration(kb))
            fallback=plain_markup(kb)
            self.assertFalse(optional_decoration(fallback))
            self.assertEqual(fallback['inline_keyboard'][0][0]['callback_data'],'ask:scan')

    def test_ui_photo_and_html(self):
        self.store.add('example')
        self.store.record('example',Observation('visible','<bad>',posts='12'),100,MIN_INTERVAL)
        screen=callback_screen(self.store,'card:example')
        self.assertTrue(screen.photo.startswith(b'\xff\xd8'))
        self.assertIn('&lt;bad&gt;',screen.text)
        self.assertNotIn('<bad>',screen.text)
        self.assertIn('https://www.instagram.com/example/',screen.markup['inline_keyboard'][0][0]['url'])

    def test_ui_message_edit(self):
        from unittest.mock import AsyncMock
        mock=AsyncMock()
        mock.edit_screen.return_value=100
        self.store.set_meta('ui_message',100)
        asyncio.run(show_screen(mock,42,self.store,home_screen(self.store)))
        mock.edit_screen.assert_awaited_once()
        mock.send.assert_not_awaited()
        mock.reset_mock();mock.edit_screen.return_value=None;mock.send.return_value={'message_id':101}
        asyncio.run(show_screen(mock,42,self.store,home_screen(self.store)))
        mock.send.assert_awaited_once()
        self.assertEqual(self.store.meta('ui_message'),'101')
        mock.reset_mock();mock.send.return_value={'message_id':102}
        asyncio.run(show_screen(mock,42,self.store,home_screen(self.store),force_new=True))
        mock.edit_screen.assert_not_awaited()
        self.assertEqual(self.store.meta('ui_message'),'102')

    def test_commands(self):
        self.assertIn('Added', command(self.store, '/add @Example'))
        self.assertIn('Already', command(self.store, '/add example'))
        self.assertIn('@example', command(self.store, '/list'))
        self.assertIn('Waiting', command(self.store, '/check example'))
        self.assertIn('Removed', command(self.store, '/remove example'))
        self.assertIn('No profiles', command(self.store, '/list'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--preview', metavar='PATH', help='Render a fictional demo profile card')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    if args.self_test:
        unittest.main(argv=['mahi.py'], verbosity=2)
    elif args.preview:
        from PIL import Image, ImageDraw, ImageFont
        demo=Image.new('RGB',(256,256),'#173039'); dd=ImageDraw.Draw(demo)
        dd.rounded_rectangle((25,25,231,231),radius=54,fill='#397b70',outline='#87ddc5',width=3)
        dd.polygon([(28,186),(179,26),(231,26),(231,80),(80,231),(28,231)],fill='#236054')
        try: demi=ImageFont.truetype('DejaVuSans-Bold.ttf',132)
        except OSError: demi=ImageFont.load_default(size=132)
        dd.text((128,128),'B',font=demi,anchor='mm',fill='#d7f8eb')
        demo_bytes=BytesIO();demo.save(demo_bytes,'JPEG',quality=92)
        Path(args.preview).write_bytes(profile_card({'avatar':demo_bytes.getvalue(),'username':'beax_studio','display_name':'BEAX Studio','observed':'visible','posts':'148', 'followers':'24.8K','following':'312','badge':'shown','checked':time.time(),'profile_at':time.time(),'demo':True}))
    else:
        try:
            asyncio.run(run())
        except KeyboardInterrupt:
            pass
        except Exception as exc:
            # No token-bearing URLs, stack traces, or secrets in runtime logs.
            LOG.error('Startup/runtime failure: %s', str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__)
            raise SystemExit(1) from None
