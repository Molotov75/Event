# BEAX Monitoring — standalone v1.4 build
# Python 3.10+; install: python -m pip install -r requirements.txt
# Run: python hg.py
# Live mode by default: lookups run logged out first; a shared session in Admin Panel > Session is an optional backup.
# IG_MODE=session uses only that session. DEMO_MODE=1 enables simulated data.
# Fresh registration is closed; owner can grant access using /grant.
# Runtime SQLite database and webhook encryption key are generated locally.
import os, json, time, re, sqlite3, html, logging, threading, urllib.request, urllib.parse, urllib.error, io
import http.client, traceback, contextvars, socket, ipaddress, hashlib, base64
from zoneinfo import ZoneInfo, available_timezones
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from pathlib import Path
from flask import Flask
"""Authorized Meta Graph profile provider (no user sessions here; see SessionProvider below)."""
import json, time, threading, urllib.parse, urllib.error

FIELDS='id,username,name,followers_count,follows_count,media_count,profile_picture_url'
RATE_CODES={4,17,32,613,80002,80004}
AUTH_CODES={102,190}

def error_result(category, message):
    return {'state':'UNKNOWN','health':category,'reason':message,'observed_at':time.time()}

def classify_error(code=None, status=None):
    if code in AUTH_CODES or status==401:
        return error_result('AUTH_ERROR','Meta access token is invalid or expired.')
    if code in RATE_CODES or status==429:
        return error_result('RATE_LIMIT','Meta API rate limit reached; checks temporarily delayed.')
    if code in {10,200,294} or status==403:
        return error_result('PERMISSION_ERROR','Meta denied the requested access.')
    if status and status>=500:
        return error_result('PROVIDER_ERROR','Meta API is temporarily unavailable.')
    return error_result('QUERY_ERROR','Meta could not return this profile. Account ban status is unknown.')

class GraphProvider:
    def __init__(self):
        self.lock=threading.RLock(); self.cache={}; self.blocked_until=0; self.blocked_result=None

    def observe(self, username, account_id, token, version, request):
        if not token: return error_result('AUTH_ERROR','Meta access token is not configured.')
        if not str(account_id).isdigit(): return error_result('CONFIG_ERROR','Configured Instagram account ID must be numeric.')
        key=(username,account_id,token,version)
        with self.lock:
            now=time.time()
            previous=self.cache.get(key)
            if previous and now-previous['observed_at']<60: return dict(previous)
            if now<self.blocked_until:
                return dict(self.blocked_result)
            url=f'https://graph.facebook.com/{version}/{account_id}?'+urllib.parse.urlencode({'fields':FIELDS})
            try:
                raw=request(url,headers={'Authorization':'Bearer '+token})
                if not isinstance(raw,dict): raise ValueError('unexpected response')
                if 'error' in raw:
                    err=raw['error']; result=classify_error(err.get('code') if isinstance(err,dict) else None)
                elif str(raw.get('id','')) != str(account_id) or str(raw.get('username','')).lower()!=username:
                    result=error_result('IDENTITY_MISMATCH','Provider returned no matching authorized profile; check configured account ID or username.')
                else:
                    result={k:raw[k] for k in ('id','username','name','profile_picture_url') if isinstance(raw.get(k),str)}
                    result.update({k:raw[k] for k in ('followers_count','follows_count','media_count') if type(raw.get(k)) is int and raw[k]>=0})
                    result.update(state='ACTIVE',health='OK',observed_at=time.time())
            except urllib.error.HTTPError as exc:
                try: code=json.loads(exc.read(65536)).get('error',{}).get('code')
                except (ValueError,AttributeError,TypeError,OSError,http.client.HTTPException): code=None
                result=classify_error(code,exc.code)
            except (OSError,ValueError,http.client.HTTPException): result=error_result('NETWORK_ERROR','Could not reach Meta or decode its response.')
            if result['health'] in ('RATE_LIMIT','AUTH_ERROR'):
                self.blocked_until=time.time()+300; self.blocked_result=result
            self.cache[key]=result
            return dict(result)

from cryptography.fernet import Fernet, InvalidToken
from urllib.parse import urlsplit
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageColor, ImageFilter, ImageChops

ROOT=Path(__file__).resolve().parent
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
LOG=logging.getLogger('beax')

def load_env():
    p=ROOT/'.env'
    if p.exists():
        for line in p.read_text(encoding='utf-8-sig').splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                k,v=line.split('=',1); os.environ.setdefault(k.strip(),v.strip().strip('"\''))
load_env()
TOKEN=os.getenv('BOT_TOKEN','9083148577:AAFqURzqDMvJcNitvYw_wsMfkD6bKZdXBHY'); ADMINS={int(x) for x in os.getenv('ADMIN_IDS','8404630327').split(',') if x.strip()}
OWNERS=frozenset(ADMINS)  # set by ADMIN_IDS; only owners manage other admins
DEMO=os.getenv('DEMO_MODE','0')=='1'; META_TOKEN=os.getenv('META_TOKEN',''); VERSION=os.getenv('META_API_VERSION','v27.0')
ACCOUNTS=json.loads(os.getenv('AUTHORIZED_ACCOUNTS','{}')); ACCOUNTS={k.lower():str(v) for k,v in ACCOUNTS.items()}
if DEMO: ACCOUNTS={'beax_demo':'demo'}
DB=Path(os.getenv('DB_PATH',str(Path(os.getenv('DB_DIR',str(ROOT)))/('beax-demo.sqlite3' if DEMO else 'beax.sqlite3')))); LOCK=threading.RLock()
DEFAULTS={'brand':'BEAX Monitoring bot','subtitle':'Instagram Monitor','welcome':'Check profiles. Follow changes.\nManage your watches and alerts.','interval':'300','limit':'10','maintenance':'0','registration':'0','trial_hours':'24','cards':'1','colors':'1','custom_emoji':'1','confirmations':'2','accent':'#26CDBB'}
ICONS={'check':'🔎','unban':'✅','ban':'⛔','verify':'✨','post':'🗂','list':'📋','stats':'📊','discord':'📣','panel':'👤','commands':'📖','home':'🏠','open':'🔗','refresh':'🔄','stop':'✖','admin':'⚙','history':'🕒','settings':'🎛','users':'👥','broadcast':'📢','remove':'🗑','resume':'▶','back':'⬅','logo':'🛡','status':'🟢','alert':'🔔','unban_list':'📋','ban_list':'📋'}
LABELS={'check':'Check Account','unban':'Unban Watch','ban':'Ban Watch','verify':'Verify Watch','post':'Post Watch','list':'Watch List','stats':'Live Stats','discord':'Discord Alerts','panel':'My Panel','commands':'Commands','home':'Cancel','admin':'Admin Panel','history':'Event History','settings':'Settings','users':'Users','broadcast':'Broadcast','open':'Open Profile','refresh':'Re-check','stop':'Stop Watch','remove':'Remove','resume':'Resume Watch','back':'Back','unban_list':'Unban List','ban_list':'Ban List'}
# BEAX premium theme: IDs supplied by the bot owner. Strings preserve 64-bit IDs.
EMOJI_THEME = {'logo': ('5251203410396458957', '🛡'), 'status': ('5416081784641168838', '🟢'), 'verify': ('4951938928253863071', '✅'), 'check': ('5429571366384842791', '🔎'), 'resume': ('5416117059207572332', '➡️'), 'ban': ('5240241223632954241', '🚫'), 'post': ('5282843764451195532', '🖥'), 'alert': ('5253742260054409879', '✉️'), 'attachment': ('5305265301917549162', '📎'), 'stats': ('5231200819986047254', '📊'), 'activity': ('5424972470023104089', '🔥'), 'panel': ('4945047803551286330', '👤'), 'refresh': ('4945028854155576688', '💱'), 'open': ('5271604874419647061', '🔗'), 'robot': ('5258093637450866522', '🤖'), 'stop': ('5416076321442777828', '❌'), 'remove': ('5258130763148172425', '🗑'), 'messages': ('5258215846450305872', '💬'), 'admin': ('5258096772776991776', '⚙'), 'add_user': ('5258362837411045098', '👤'), 'users': ('5258011929993026890', '👤'), 'settings': ('4967490064234840998', '⚙️'), 'broadcast': ('5424818078833715060', '📣'), 'history': ('5258419835922030550', '🕔'), 'switch': ('5260687681733533075', '🔃'), 'discord': ('4947660299013456953', '📱'), 'unban': ('5416117059207572332', '➡️'), 'unban_list': ('5282843764451195532', '🖥'), 'ban_list': ('5282843764451195532', '🖥'), 'list': ('5282843764451195532', '🖥'), 'commands': ('5258093637450866522', '🤖'), 'home': ('5416076321442777828', '❌'), 'back': ('4945028854155576688', '💱')}
LABELS.update({'followers':'Follower Watch','following':'Following Watch','health':'API Health Watch','recovery':'API Recovery Watch'})
ICONS.update({'followers':'👥','following':'👤','health':'🖥','recovery':'🔄'})
ICONS.update({k: alt for k, (_, alt) in EMOJI_THEME.items()})
DEFAULTS.update({"emoji:"+k: eid for k, (eid, _) in EMOJI_THEME.items()})
DEFAULTS.update({'ref_enabled':'0','ref_trigger':'paid','ref_credits':'1','ref_needed':'1','ref_bonus':'0','ref_max':'0',
                 'ref_text':'Invite friends and earn monitor credits.','fj_enabled':'0','fj_channels':'[]',
                 'fj_text':'Join our channels to use this bot, then tap I Joined.'})

for slot, source in [('followers','users'),('following','panel'),('health','post'),('recovery','refresh')]:
    EMOJI_THEME[slot]=EMOJI_THEME[source]; DEFAULTS['emoji:'+slot]=EMOJI_THEME[source][0]
PROVIDER=GraphProvider()
VIEWER=contextvars.ContextVar('viewer',default=None)
VIEW=contextvars.ContextVar('view',default=None)
LIVE_KINDS={'post','followers','following','health','recovery'}
DEMO_KINDS=LIVE_KINDS|{'ban','unban','verify'}

@contextmanager
def conn():
    with LOCK:
        with closing(sqlite3.connect(DB,timeout=15)) as c:
            with c:
                c.row_factory=sqlite3.Row; yield c

def init():
    DB.parent.mkdir(parents=True,exist_ok=True)
    with conn() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, joined REAL, blocked INTEGER DEFAULT 0, alerts INTEGER DEFAULT 1, discord INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS watches(id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER, username TEXT, kind TEXT, active INTEGER DEFAULT 1, baseline TEXT, candidate TEXT, hits INTEGER DEFAULT 0, started REAL, checked REAL DEFAULT 0, observation TEXT, UNIQUE(owner,username,kind));
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,owner INTEGER,watch INTEGER,ts REAL,detail TEXT);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT,actor INTEGER,ts REAL,detail TEXT);''')
        c.executemany('INSERT OR IGNORE INTO settings VALUES(?,?)',DEFAULTS.items())
        c.execute("UPDATE settings SET v=? WHERE k='ref_text' AND v='Invite friends and earn extra access time.'",(DEFAULTS['ref_text'],))
        c.execute('CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, channel TEXT NOT NULL, detail TEXT NOT NULL, attempts INTEGER DEFAULT 0, due REAL NOT NULL, delivered REAL, failed INTEGER DEFAULT 0)')
        c.execute('CREATE INDEX IF NOT EXISTS outbox_due ON outbox(failed,delivered,due)')
        c.execute('CREATE INDEX IF NOT EXISTS watches_due ON watches(active,checked)')
        if 'sample_at' not in [r[1] for r in c.execute('PRAGMA table_info(watches)')]:
            c.execute('ALTER TABLE watches ADD COLUMN sample_at REAL DEFAULT 0')
        cols={r[1] for r in c.execute('PRAGMA table_info(users)')}
        if 'expires' not in cols:
            c.execute('ALTER TABLE users ADD COLUMN expires REAL')
            # Existing admitted users retain their original access until explicitly revoked.
        if 'hook_cipher' not in cols:c.execute('ALTER TABLE users ADD COLUMN hook_cipher TEXT')
        for column in ('ig_cipher','proxy_cipher','tz','timefmt','username'):
            if column not in cols:c.execute(f'ALTER TABLE users ADD COLUMN {column} TEXT')
        c.execute('CREATE TABLE IF NOT EXISTS authorized_profiles(username TEXT PRIMARY KEY, ig_id TEXT NOT NULL)')
        c.execute('CREATE INDEX IF NOT EXISTS users_expiry ON users(expires,blocked)')
        c.execute('CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY, added_by INTEGER NOT NULL, ts REAL NOT NULL, had_user INTEGER NOT NULL, old_expires REAL, old_blocked INTEGER DEFAULT 0)')
        ADMINS.update(r[0] for r in c.execute('SELECT id FROM admins'))
        if 'credits' not in {r[1] for r in c.execute('PRAGMA table_info(users)')}:c.execute('ALTER TABLE users ADD COLUMN credits INTEGER NOT NULL DEFAULT 0')
        # Sessions and proxies that users saved earlier were for their own checks only: erase them, never share them.
        c.execute('PRAGMA secure_delete=ON')
        if c.execute('SELECT 1 FROM users WHERE ig_cipher IS NOT NULL LIMIT 1').fetchone():
            c.execute('UPDATE watches SET baseline=NULL,candidate=NULL,hits=0,observation=NULL,sample_at=0,checked=0 WHERE owner IN (SELECT id FROM users WHERE ig_cipher IS NOT NULL)')
        c.execute('UPDATE users SET ig_cipher=NULL,proxy_cipher=NULL WHERE ig_cipher IS NOT NULL OR proxy_cipher IS NOT NULL')
        c.execute('CREATE TABLE IF NOT EXISTS referrals(referred INTEGER PRIMARY KEY, referrer INTEGER NOT NULL, created REAL NOT NULL, joined REAL, qualified REAL, consumed INTEGER DEFAULT 0)')
        c.execute('CREATE TABLE IF NOT EXISTS referral_rewards(id INTEGER PRIMARY KEY AUTOINCREMENT, referrer INTEGER NOT NULL, ts REAL NOT NULL, reward TEXT NOT NULL)')
    if not DEMO:
        with conn() as c:
            for r in c.execute('SELECT * FROM authorized_profiles'):ACCOUNTS[r['username']]=r['ig_id']


def get(k,default=''):
    with conn() as c: r=c.execute('SELECT v FROM settings WHERE k=?',(k,)).fetchone()
    return r['v'] if r else default

def setval(k,v):
    with conn() as c: c.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(k,str(v)))

def audit(uid,detail):
    with conn() as c: c.execute('INSERT INTO audit(actor,ts,detail) VALUES(?,?,?)',(uid,time.time(),detail))

def esc(x): return html.escape(str(x))
def time_prefs(uid):
    u=user(uid) if uid is not None else None
    return ((u['tz'] if u else None) or 'UTC', (u['timefmt'] if u else None) or '24')

def stamp(t=None,uid=None):
    zone,style=time_prefs(VIEWER.get() if uid is None else uid)
    try:tz=ZoneInfo(zone) if zone!='UTC' else timezone.utc
    except (KeyError,ValueError,OSError):tz=timezone.utc
    return datetime.fromtimestamp(time.time() if t is None else t,tz).strftime('%Y-%m-%d %I:%M %p %Z' if style=='12' else '%Y-%m-%d %H:%M %Z')
def emoji_html(key):
    alt=esc(ICONS.get(key,'')); eid=get('emoji:'+key) if get('custom_emoji')=='1' else ''
    return f'<tg-emoji emoji-id="{esc(eid)}">{alt}</tg-emoji>' if eid and alt else alt

def header(title,body=''):
    upper=title.upper()
    key={'ADMIN CONTROL CENTER':'admin','CUSTOM EMOJI STUDIO':'settings','SYSTEM OVERVIEW':'stats','BOT SETTINGS':'settings','BRANDING STUDIO':'settings','CHECK ACCOUNT':'check','UNBAN WATCH':'unban','BAN WATCH':'ban','VERIFY WATCH':'verify','POST WATCH':'post','LIVE STATS':'stats','MY PANEL':'panel','DISCORD ALERTS':'discord','COMMANDS':'robot','MAINTENANCE':'stop','ACCESS RESTRICTED':'ban','CONFIRM BROADCAST':'broadcast','EMOJI ID EXTRACTOR':'attachment','EMOJI IDS':'attachment'}.get(upper,'post' if 'WATCH' in upper else 'robot')
    return f'{emoji_html("logo")} <b>{esc(get("brand"))}</b>\n<code>━━━━━━━━━━━━━━━━━━━━</code>\n{emoji_html(key)} <b>{esc(title)}</b>\n\n{body}' 
def button(key,cb=None,style=None,label=None,url=None):
    emoji=get('emoji:'+key) if get('custom_emoji')=='1' else ''
    name=label or get('label:'+key,LABELS.get(key,key.title()))
    b={'text':name if emoji else (ICONS.get(key,'')+' '+name).strip()}
    if emoji: b['icon_custom_emoji_id']=emoji
    if style and get('colors')=='1': b['style']=style
    b.update({'url':url} if url else {'callback_data':cb or key}); return b

def home(): return [button('home','home','danger')]
def menu(uid):
    rows=[[button('check','ask:check','primary')],[button('unban','ask:unban','success'),button('ban','ask:ban','danger')],[button('verify','ask:verify'),button('post','ask:post')],[button('unban_list','list:unban:0'),button('ban_list','list:ban:0')],[button('stats'),button('discord')],[button('panel'),button('commands')]]
    if uid in ADMINS: rows.append([button('admin','admin','primary')])
    return rows

class APIError(Exception): pass

def request(url,data=None,headers=None,timeout=15):
    req=urllib.request.Request(url,data=data,headers=headers or {})
    with urllib.request.urlopen(req,timeout=timeout) as r: return json.load(r)

def tg(method,payload=None,photo=None):
    payload=payload or {}; url=f'https://api.telegram.org/bot{TOKEN}/{method}'
    try:
        if photo is None: result=request(url,json.dumps(payload).encode(),{'Content-Type':'application/json'})
        else:
            boundary='BEAX'+os.urandom(12).hex(); buf=bytearray()
            for k,v in payload.items():
                v=json.dumps(v) if isinstance(v,(dict,list)) else str(v)
                buf.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
            buf.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="profile.png"\r\nContent-Type: image/png\r\n\r\n'.encode()+photo+f'\r\n--{boundary}--\r\n'.encode())
            result=request(url,bytes(buf),{'Content-Type':'multipart/form-data; boundary='+boundary})
    except urllib.error.HTTPError as e:
        try: msg=json.load(e).get('description','HTTP error')
        except Exception: msg='HTTP error'
        raise APIError(f'{method}: {e.code} {msg}') from None
    except (OSError,ValueError,http.client.HTTPException): raise APIError(f'{method}: network or response error') from None
    if not result.get('ok'): raise APIError(method+' failed')
    return result.get('result')

def has_custom_icons(text,rows):
    return '<tg-emoji ' in text or any('icon_custom_emoji_id' in b for row in (rows or []) for b in row)

def plain_icons(text,rows):
    fallback={get('emoji:'+k): alt for k,alt in ICONS.items() if get('emoji:'+k)}
    clean=[[dict(b) for b in row] for row in (rows or [])]
    for row in clean:
        for b in row:
            eid=b.pop('icon_custom_emoji_id',None)
            if eid: b['text']=(fallback.get(eid,'')+' '+b['text']).strip()
    return re.sub(r'<tg-emoji emoji-id="[0-9]+">(.*?)</tg-emoji>',r'\1',text),clean

def send_new(uid,text,rows=None,photo=None):
    p={'chat_id':uid,'parse_mode':'HTML','reply_markup':{'inline_keyboard':rows or []}}
    p['caption' if photo else 'text']=text
    if not photo: p['link_preview_options']={'is_disabled':True}
    return tg('sendPhoto' if photo else 'sendMessage',p,photo)

def edit_message(uid,message_id,was_photo,text,rows=None,photo=None):
    p={'chat_id':uid,'message_id':message_id,'reply_markup':{'inline_keyboard':rows or []}}
    if photo:
        p['media']={'type':'photo','media':'attach://photo','caption':text,'parse_mode':'HTML'}
        return tg('editMessageMedia',p,photo)
    p.update(text=text,parse_mode='HTML',link_preview_options={'is_disabled':True})
    return tg('editMessageText',p)

def visible_length(text):
    return len(html.unescape(re.sub(r'<[^>]+>','',text)).encode('utf-16-le'))//2

def with_icon_fallback(action,text,rows):
    try:return action(text,rows)
    except APIError as e:
        # Custom icons are optional; retry without them only for a rejected request.
        if ': 400 ' not in str(e) or 'not modified' in str(e) or not has_custom_icons(text,rows):raise
        return action(*plain_icons(text,rows))

def send(uid,text,rows=None,photo=None):
    view=VIEW.get()
    if not view or view['chat']!=uid or view['used']:
        return with_icon_fallback(lambda t,r:send_new(uid,t,r,photo),text,rows)
    view['used']=True
    # Telegram cannot turn a photo message back into text, so a photo message gets a banner image instead.
    image=photo
    replace=False
    if image is None and view['photo']:
        if visible_length(text)<=1024:image=banner_card()
        else:replace=True
    if not replace:
        try:return with_icon_fallback(lambda t,r:edit_message(uid,view['message_id'],view['photo'],t,r,image),text,rows)
        except APIError as e:
            if 'not modified' in str(e):return None
            if ': 400 ' not in str(e):raise
            LOG.warning('Edit rejected, sending a new message: %s',e)
    result=with_icon_fallback(lambda t,r:send_new(uid,t,r,photo),text,rows)
    try:tg('deleteMessage',{'chat_id':uid,'message_id':view['message_id']})
    except APIError:pass
    return result

def show_home(uid): send(uid,header(get('subtitle'),esc(get('welcome'))+'\n\n<i>Choose an option below.</i>'),menu(uid))

def normalize(s):
    s=s.strip(); m=re.fullmatch(r'(?:https?://)?(?:www\.)?instagram\.com/([A-Za-z0-9._]+)/?(?:\?[^\s]*)?',s,re.I)
    if m:s=m.group(1)
    s=s.removeprefix('@').lower()
    if not re.fullmatch(r'[a-z0-9._]{1,30}',s): raise ValueError('Enter a valid Instagram username or profile URL.')
    return s

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):return None

def graph_request(url,data=None,headers=None,timeout=15):
    # One administrator-managed egress proxy, not a rotating proxy pool.
    proxy=os.getenv('META_EGRESS_PROXY','').strip()
    if proxy:
        u=urlsplit(proxy)
        if u.scheme not in ('http','https') or not u.hostname or u.path not in ('','/') or u.query or u.fragment:raise ValueError('Invalid configured egress proxy')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({'https':proxy} if proxy else {}),NoRedirect())
    with opener.open(urllib.request.Request(url,data=data,headers=headers or {}),timeout=timeout) as r:return json.load(r)

# Undocumented Instagram web endpoint. Values come from public third-party documentation (checked Dec 2026)
# and have not been verified live. Instagram can change or block them at any time.
IG_WEB={'url':'https://i.instagram.com/api/v1/users/web_profile_info/',
        'app_id':os.getenv('IG_APP_ID','936619743392459'),
        'user_agent':os.getenv('IG_USER_AGENT','Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36'),
        'control':'instagram'}
IG_GAP=3
IG_COOLDOWN=900
IG_BLOCKING={'AUTH_ERROR','RATE_LIMIT','PERMISSION_ERROR'}
IG_SESSION_FAULTS={'AUTH_ERROR','PERMISSION_ERROR'}  # these belong to one session, so the next one takes over
MAX_SESSIONS=10

def clean_session(raw):
    value=raw.strip().removeprefix('sessionid=').rstrip(';').strip().strip('"').replace(':','%3A').replace('%3a','%3A')
    if not re.fullmatch(r'[0-9]{3,20}%3A[A-Za-z0-9%_.\-]{10,500}',value):raise ValueError('That is not a valid Instagram sessionid value.')
    return value

def parse_proxy(raw):
    value=raw.strip()
    if '://' not in value:
        parts=value.split(':',3)
        if len(parts)==4 and parts[1].isdigit() and '@' not in parts[0]:value=f'{urllib.parse.quote(parts[2],safe="")}:{urllib.parse.quote(parts[3],safe="")}@{parts[0]}:{parts[1]}'
        value='http://'+value
    try:
        u=urlsplit(value);port=u.port
    except ValueError:raise ValueError('Invalid proxy address or port.') from None
    if u.scheme!='http':raise ValueError('Only HTTP proxies with CONNECT support work here. SOCKS and https:// proxy URLs are not supported.')
    if not u.hostname or not port or u.path not in ('','/') or u.query or u.fragment or any(ch.isspace() for ch in value):raise ValueError('Use host:port, host:port:user:pass or http://user:pass@host:port.')
    return u

def public_address(host,port):
    # Users supply this host, so it must never reach the server's own or internal network.
    try:found=socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)
    except (OSError,UnicodeError):raise ValueError('Proxy host could not be resolved.') from None
    addresses=sorted({item[4][0] for item in found},key=lambda a:':' in a)
    if not addresses or not all(ipaddress.ip_address(a.split('%')[0]).is_global and not ipaddress.ip_address(a.split('%')[0]).is_multicast for a in addresses):
        raise ValueError('Proxy must be a public internet address.')
    return addresses[0]

def pinned_proxy(raw):
    u=parse_proxy(raw);address=public_address(u.hostname,u.port)
    auth=u.netloc.rsplit('@',1)[0]+'@' if '@' in u.netloc else ''
    return f'http://{auth}{"["+address+"]" if ":" in address else address}:{u.port}'

def instagram_fetch(url,headers,proxy,timeout=15,limit=4*1024*1024):
    # A configured proxy is mandatory: failures never fall back to a direct connection.
    handler=urllib.request.ProxyHandler({'https':pinned_proxy(proxy)} if proxy else {})
    opener=urllib.request.build_opener(handler,NoRedirect())
    with opener.open(urllib.request.Request(url,headers=headers),timeout=timeout) as r:
        raw=r.read(limit+1)
    if len(raw)>limit:raise ValueError('response too large')
    return raw.decode('utf-8','replace')

def instagram_request(url,headers,proxy):
    return json.loads(instagram_fetch(url,headers,proxy,limit=2*1024*1024))

def parse_web_profile(username,payload):
    data=payload.get('data') if isinstance(payload,dict) else None
    if not isinstance(data,dict) or 'user' not in data:return error_result('QUERY_ERROR','Instagram returned an unexpected response. Account status is unknown.')
    found=data['user']
    if found is None:return None
    if not isinstance(found,dict) or str(found.get('username','')).lower()!=username:return error_result('IDENTITY_MISMATCH','Instagram returned a different or incomplete profile.')
    result={'username':username,'state':'ACTIVE','health':'OK','observed_at':time.time(),'source':'session'}
    if isinstance(found.get('id'),str):result['id']=found['id']
    if isinstance(found.get('full_name'),str):result['name']=found['full_name']
    picture=found.get('profile_pic_url_hd') or found.get('profile_pic_url')
    if isinstance(picture,str):result['profile_picture_url']=picture
    for source,target in (('is_verified','verified'),('is_private','private')):
        if isinstance(found.get(source),bool):result[target]=found[source]
    for source,target in (('edge_followed_by','followers_count'),('edge_follow','follows_count'),('edge_owner_to_timeline_media','media_count')):
        count=found[source].get('count') if isinstance(found.get(source),dict) else None
        if type(count) is int and count>=0:result[target]=count
    return result

def log_lookup(username,source,result):
    # Sessions and proxy logins are never part of these values.
    if result is None:outcome='not found (unconfirmed)'
    elif result.get('health')=='OK':outcome=result.get('state','OK')
    else:outcome=f'{result.get("health")}: {result.get("reason","")}'
    LOG.info('Lookup @%s via %s -> %s',username,source,outcome)

class SessionProvider:
    """Read-only profile lookups with the admin's shared sessions and proxy. Sessions take turns at one shared pace."""
    def __init__(self):
        self.guard=threading.Lock();self.states={}

    def reset(self,uid):
        with self.guard:self.states.pop(uid,None)

    def _state(self,uid):
        with self.guard:return self.states.setdefault(uid,{'lock':threading.RLock(),'cache':{},'last':0.0,'until':0.0,'blocked':None,'turn':0,'rest':{},'warned':set()})

    def _lookup(self,state,username,session,proxy):
        wait=state['last']+IG_GAP-time.monotonic()
        if wait>0:time.sleep(wait)
        headers={'User-Agent':IG_WEB['user_agent'],'x-ig-app-id':IG_WEB['app_id'],'Accept':'application/json','Cookie':'sessionid='+session}
        try:return parse_web_profile(username,instagram_request(IG_WEB['url']+'?'+urllib.parse.urlencode({'username':username}),headers,proxy))
        except urllib.error.HTTPError as e:
            try:body=e.read(65536).decode('utf-8','replace').lower()
            except (OSError,ValueError,AttributeError,http.client.HTTPException):body=''
            if 'checkpoint' in body or 'challenge' in body:return error_result('PERMISSION_ERROR','Instagram requires a security check on this account. Complete it in Instagram, then add the session again.')
            if e.code==404:return None
            if e.code in (301,302,303,307,308,401):return error_result('AUTH_ERROR','Instagram rejected this session. Log in again and add a new session.')
            if e.code==403:return error_result('PERMISSION_ERROR','Instagram denied the request.')
            if e.code==429:return error_result('RATE_LIMIT','Instagram is rate limiting this session or IP. Checks are paused.')
            if e.code==407:return error_result('PROXY_ERROR','The proxy rejected its username or password.')
            if e.code>=500:return error_result('PROVIDER_ERROR','Instagram is temporarily unavailable.')
            return error_result('QUERY_ERROR',f'Instagram returned HTTP {e.code}. Account status is unknown.')
        except ValueError as e:
            text=str(e) if str(e).startswith(('Proxy','Only HTTP','Invalid proxy','Use host')) else ''
            return error_result('PROXY_ERROR' if text else 'QUERY_ERROR',text or 'Instagram returned an unreadable response. Account status is unknown.')
        except (OSError,http.client.HTTPException):
            return error_result('PROXY_ERROR' if proxy else 'NETWORK_ERROR','Could not connect through your proxy.' if proxy else 'Could not reach Instagram.')
        finally:state['last']=time.monotonic()

    def _try(self,state,username,session,proxy):
        result=self._lookup(state,username,session,proxy)
        if result is not None:return result
        # "Not found" only counts when a known account still resolves with the same session.
        control=None if username==IG_WEB['control'] else self._lookup(state,IG_WEB['control'],session,proxy)
        if control and control.get('health')=='OK':
            return {'username':username,'state':'UNAVAILABLE','health':'OK','observed_at':time.time(),'source':'session',
                    'reason':'Profile not found. It may be banned, disabled, deleted or renamed; Instagram does not say which.'}
        return control if control else error_result('QUERY_ERROR','Could not confirm the lookup. Account status is unknown.')

    def _note(self,state,session,result):
        if result['health'] in IG_SESSION_FAULTS:state['rest'][session]=(time.time()+IG_COOLDOWN,result)
        elif result['health']=='RATE_LIMIT':
            # The limit may belong to the IP or proxy, so another session must not carry on through it.
            state['until']=time.time()+IG_COOLDOWN;state['blocked']=result
        elif result['health']=='OK':state['rest'].pop(session,None);state['warned'].discard(session)

    def resting(self,uid,session):
        entry=self._state(uid)['rest'].get(session)
        return entry[1] if entry and time.time()<entry[0] else None

    def probe(self,uid,username,session,proxy):
        """One uncached lookup with one chosen session, for the admin's test button."""
        state=self._state(uid)
        with state['lock']:
            result=self._try(state,username,session,proxy);self._note(state,session,result)
            log_lookup(username,'session test',result)
            return dict(result)

    def observe(self,uid,username,sessions,proxy,on_fault=None):
        if isinstance(sessions,str):sessions=[sessions]
        if not sessions:return error_result('NO_SESSION','No Instagram session is saved.')
        state=self._state(uid)
        with state['lock']:
            now=time.time();old=state['cache'].get(username)
            if old and now-old['observed_at']<60:return dict(old)
            if now<state['until']:return dict(state['blocked'])
            ready=[x for x in sessions if not self.resting(uid,x)]
            result=None
            if ready:
                start=state['turn']%len(ready);state['turn']+=1
                for session in ready[start:]+ready[:start]:
                    result=self._try(state,username,session,proxy);self._note(state,session,result)
                    log_lookup(username,f'session #{sessions.index(session)+1}',result)
                    if result['health'] not in IG_SESSION_FAULTS:break
                    if on_fault and len(sessions)>1 and session not in state['warned']:
                        state['warned'].add(session);on_fault(sessions.index(session)+1,result)
                    if time.time()<state['until']:break
            if all(self.resting(uid,x) for x in sessions):
                # Nothing left to rotate to: wait for the first session to finish resting.
                until,blocked=min((state['rest'][x] for x in sessions),key=lambda r:r[0])
                state['until']=until;state['blocked']=blocked
                if result is None:result=blocked
            if result is None:return error_result('PROVIDER_ERROR','A resting session just became ready. Try again.')
            if len(state['cache'])>500:state['cache'].clear()
            state['cache'][username]=result
            return dict(result)

SESSIONS=SessionProvider()

# Logged-out lookups. No account, cookie or session is sent. These pages are undocumented and unverified live.
IG_MODE='session' if os.getenv('IG_MODE','public').strip().lower()=='session' else 'public'
PUBLIC_SOURCES={'web':'https://www.instagram.com/api/v1/users/web_profile_info/?username={}',
                'api':'https://i.instagram.com/api/v1/users/web_profile_info/?username={}',
                'page':'https://www.instagram.com/{}/',
                'embed':'https://www.instagram.com/{}/embed/'}
PUBLIC_TIMEOUT=8
SESSION_RETRY=600  # background checks use the backup session at most this often per username

def public_result(username,**fields):
    return {'username':username,'state':'ACTIVE','health':'OK','observed_at':time.time(),'source':'public',**fields}

def exact_count(text):
    # Rounded values such as 12.5K are dropped: they would look like follower changes.
    return int(text.replace(',','')) if re.fullmatch(r'\d{1,3}(?:,\d{3})+|\d+',text) else None

def meta_content(body,prop):
    for tag in re.findall(r'<meta\s[^>]*>',body,re.I):
        if re.search(r'(?:property|name)="'+re.escape(prop)+'"',tag,re.I):
            found=re.search(r'\scontent="([^"]*)"',tag,re.I)
            if found:return html.unescape(found.group(1))
    return ''

def parse_public_page(username,body):
    """Profile page: a result for the requested user, None for an explicit not-found page, else unknown."""
    title=meta_content(body,'og:title');summary=meta_content(body,'og:description')
    if re.search(r'@'+re.escape(username)+r'(?![a-z0-9_]|\.[a-z0-9_])',title+' '+summary,re.I):
        result=public_result(username)
        name=title.split(' (@',1)[0].strip() if ' (@' in title else ''
        if name:result['name']=name
        picture=meta_content(body,'og:image')
        if picture:result['profile_picture_url']=picture
        for word,key in (('Followers','followers_count'),('Following','follows_count'),('Posts','media_count')):
            found=re.search(r'(?<![\d.,])([\d.,]+[KMB]?)\s+'+word,summary,re.I)
            value=exact_count(found.group(1)) if found else None
            if value is not None:result[key]=value
        return result
    heading=re.search(r'<title[^>]*>(.*?)</title>',body,re.I|re.S)
    if '"pageID":"httpErrorPage"' in body or (heading and re.search(r"page not found|page isn(?:'|\u2019|&#39;|&#x27;)t available",heading.group(1),re.I)):return None
    return error_result('QUERY_ERROR','The profile page had no readable profile data (often a login wall).')

def parse_embed(username,body):
    text=body.replace('\\"','"').replace('\\/','/')
    found=re.search(r'"username"\s*:\s*"'+re.escape(username)+'"',text,re.I)
    window=text[max(0,found.start()-4000):found.end()+4000] if found else ''
    followers=re.search(r'(?:"followers_count"|"edge_followed_by"\s*:\s*\{\s*"count")\s*:\s*(\d+)',window)
    if not followers:return error_result('QUERY_ERROR','The embed page had no readable profile data.')
    result=public_result(username,followers_count=int(followers.group(1)))
    posts=re.search(r'(?:"posts_count"|"media_count"|"edge_owner_to_timeline_media"\s*:\s*\{\s*"count")\s*:\s*(\d+)',window)
    if posts:result['media_count']=int(posts.group(1))
    verified=re.search(r'"is_verified"\s*:\s*(true|false)',window)
    if verified:result['verified']=verified.group(1)=='true'
    for field,key in (('full_name','name'),('profile_pic_url','profile_picture_url')):
        value=re.search(r'"'+field+r'"\s*:\s*"((?:[^"\\]|\\.)*)"',window)
        if value and value.group(1):
            try:result[key]=json.loads('"'+value.group(1)+'"')
            except ValueError:pass
    return result

class PublicProvider:
    """Tries each logged-out source in turn. A source that blocks or fails is left alone for a while."""
    def __init__(self):
        self.lock=threading.RLock();self.last=0.0;self.reset()

    def reset(self):
        with self.lock:self.cache={};self.until={};self.strikes={};self.controls={}

    def _pause(self,source,seconds):self.until[source]=time.time()+seconds

    def _ask(self,source,username,proxy):
        wait=self.last+IG_GAP-time.monotonic()
        if wait>0:time.sleep(wait)
        api=source in ('web','api')
        headers={'User-Agent':IG_WEB['user_agent'],'Accept':'application/json' if api else 'text/html','Accept-Language':'en-US,en;q=0.9'}
        if api:headers['x-ig-app-id']=IG_WEB['app_id']
        try:
            body=instagram_fetch(PUBLIC_SOURCES[source].format(urllib.parse.quote(username)),headers,proxy,PUBLIC_TIMEOUT)
            if api:
                payload=json.loads(body)
                if isinstance(payload,dict) and (payload.get('require_login') or payload.get('status','ok')!='ok'):
                    self._pause(source,300);return error_result('PERMISSION_ERROR','Instagram asked for a login.')
                result=parse_web_profile(username,payload)
                if result and result.get('health')=='OK':result['source']='public'
            else:result=(parse_public_page if source=='page' else parse_embed)(username,body)
            if result is None or result.get('health')=='OK':self.strikes.pop(source,None)
            return result
        except urllib.error.HTTPError as e:
            if e.code==404:return None
            if e.code==429:
                hits=self.strikes[source]=self.strikes.get(source,0)+1
                self._pause(source,min(1800,300*2**(hits-1)));return error_result('RATE_LIMIT','Instagram is rate limiting this IP.')
            if e.code==407:self._pause(source,120);return error_result('PROXY_ERROR','The proxy rejected its username or password.')
            if e.code in (301,302,303,307,308,401,403):self._pause(source,300);return error_result('PERMISSION_ERROR',f'Instagram required a login or denied the request (HTTP {e.code}).')
            self._pause(source,120);return error_result('PROVIDER_ERROR',f'Instagram returned HTTP {e.code}.')
        except ValueError as e:
            text=str(e) if str(e).startswith(('Proxy','Only HTTP','Invalid proxy','Use host')) else ''
            return error_result('PROXY_ERROR' if text else 'QUERY_ERROR',text or 'Instagram returned an unreadable response.')
        except (OSError,http.client.HTTPException):
            self._pause(source,120)
            return error_result('PROXY_ERROR' if proxy else 'NETWORK_ERROR','Could not connect through the proxy.' if proxy else 'Could not reach Instagram.')
        finally:self.last=time.monotonic()

    def _control_works(self,source,proxy):
        # "Not found" is believed only if the same source can still show an account that is known to exist.
        if time.time()-self.controls.get(source,0)<60:return True
        result=self._ask(source,IG_WEB['control'],proxy)
        works=bool(result) and result.get('health')=='OK'
        if works:self.controls[source]=time.time()
        return works

    def observe(self,username,proxy):
        with self.lock:
            old=self.cache.get(username)
            if old and time.time()-old['observed_at']<60:return dict(old)
            missing=0;failures=[];tried=False
            for source in PUBLIC_SOURCES:
                if time.time()<self.until.get(source,0):continue
                tried=True;result=self._ask(source,username,proxy)
                log_lookup(username,source,result)
                if result is None:
                    if username!=IG_WEB['control'] and self._control_works(source,proxy):
                        missing+=1
                        if missing==2:break
                    else:failures.append(error_result('QUERY_ERROR','A "not found" answer could not be confirmed. Account status is unknown.'))
                elif result.get('health')=='OK':
                    self.cache[username]=result;return dict(result)
                else:failures.append(result)
            if not tried:
                minutes=max(1,int((min(self.until.values())-time.time()+59)//60))
                return {**error_result('RATE_LIMIT',f'Logged-out checks are paused. Try again in about {minutes} minute(s).'),'health':'DEFERRED'}
            if missing:
                result={'username':username,'state':'UNAVAILABLE','health':'OK','observed_at':time.time(),'source':'public',
                        'reason':'Profile not found while logged out. It may be banned, disabled, deleted, renamed or hidden from logged-out visitors; Instagram does not say which.'}
            else:
                order=('PROXY_ERROR','RATE_LIMIT','PERMISSION_ERROR','NETWORK_ERROR','PROVIDER_ERROR','QUERY_ERROR')
                result=min(failures,key=lambda f:order.index(f['health']) if f['health'] in order else len(order))
            if len(self.cache)>500:self.cache.clear()
            self.cache[username]=result
            return dict(result)

PUBLIC=PublicProvider()
LAST_BACKUP={}

SHARED=0  # one pacing, cache and cooldown state for the shared session

def shared_secret(column):
    cipher=get(column)
    if not cipher:return ''
    try:return secret_box().decrypt(cipher.encode()).decode()
    except (ValueError,InvalidToken):return ''

def session_list():return [x for x in shared_secret('ig_cipher').split('\n') if x]

def has_session():return bool(session_list())

def session_id(session):return hashlib.sha256(session.encode()).hexdigest()[:10]

def add_sessions(text):
    """Adds one or more sessionid values. A new value for a saved account replaces its old one."""
    new=[clean_session(x) for x in (text.split() or [''])]
    sessions=session_list()
    for value in new:
        account=value.split('%3A',1)[0]
        spot=next((i for i,x in enumerate(sessions) if x.split('%3A',1)[0]==account),None)
        if spot is None:sessions.append(value)
        else:sessions[spot]=value
    if len(sessions)>MAX_SESSIONS:raise ValueError(f'You can save up to {MAX_SESSIONS} sessions. Remove one first.')
    store_secret('ig_cipher','\n'.join(sessions))
    return [x for x in sessions if x in new]

def warn_session(number,o):
    for admin_id in list(ADMINS):
        try:send_new(admin_id,f'Instagram session #{number} was rejected ({esc(o.get("health"))}) and is resting. Other sessions are used meanwhile.\nCheck Admin Panel &gt; Account Session.')
        except APIError:pass

def public_mode():return IG_MODE=='public' and not DEMO

def lookups_ready():return public_mode() or has_session()

def store_secret(column,value):
    assert column in ('ig_cipher','proxy_cipher')
    before=has_session()
    setval(column,secret_box().encrypt(value.encode()).decode() if value else '')
    if column=='ig_cipher' and before!=bool(value) and not public_mode():
        # A new data source must not be compared with values from the old one.
        with conn() as c:c.execute('UPDATE watches SET baseline=NULL,candidate=NULL,hits=0,observation=NULL,sample_at=0,checked=0')
    SESSIONS.reset(SHARED);PUBLIC.reset();LAST_BACKUP.clear()

def allowed_kinds(uid):
    return DEMO_KINDS if DEMO or lookups_ready() else LIVE_KINDS

def can_view(uid,username):
    return lookups_ready() or username in ACCOUNTS

LOOKUP_ALERT=[-10000.0]
def alert_admins(o):
    if time.monotonic()-LOOKUP_ALERT[0]<3600:return
    LOOKUP_ALERT[0]=time.monotonic()
    for admin_id in list(ADMINS):
        try:send_new(admin_id,f'Instagram lookups need attention ({esc(o.get("health"))}).\n{esc(o.get("reason",""))}\nCheck Admin Panel &gt; Session or Proxy.')
        except APIError:pass

def finish_lookup(o,uid):
    if o.get('health') in IG_BLOCKING or o.get('health')=='PROXY_ERROR':alert_admins(o)
    if o.get('health')!='OK' and uid is not None and uid not in ADMINS:o={**o,'reason':'Lookups are temporarily unavailable. Please try again later.'}
    return o

def observe(username,uid=None,background=False):
    session=session_list();proxy=shared_secret('proxy_cipher')
    use_meta=not session and bool(META_TOKEN) and username in ACCOUNTS
    if session or (public_mode() and not use_meta):
        if get('proxy_cipher') and not proxy:return finish_lookup(error_result('PROXY_ERROR','The saved proxy cannot be read. Add it again.'),uid)
        if not public_mode():return finish_lookup(SESSIONS.observe(SHARED,username,session,proxy,warn_session),uid)
        o=PUBLIC.observe(username,proxy)
        if o.get('health')!='OK' and session:
            # The backup session is for answers the logged-out sources could not give.
            if not background or time.monotonic()-LAST_BACKUP.get(username,-SESSION_RETRY)>=SESSION_RETRY:
                if len(LAST_BACKUP)>2000:LAST_BACKUP.clear()
                LAST_BACKUP[username]=time.monotonic();o=SESSIONS.observe(SHARED,username,session,proxy,warn_session)
            else:o={**o,'health':'DEFERRED'}
        return finish_lookup(o,uid)
    if username not in ACCOUNTS: return error_result('NO_SESSION','Instagram lookups are not set up yet. Please contact the admin.')
    if DEMO:
        state=get('demo_state','ACTIVE'); common={'state':state,'health':'OK' if state=='ACTIVE' else 'PROVIDER_ERROR','observed_at':time.time(),'demo':True}
        return {**common,'username':username,'name':'BEAX Demo','followers_count':int(get('demo_followers','1200')),'follows_count':int(get('demo_following','35')),'media_count':int(get('demo_posts','24')),'verified':get('demo_verified','0')=='1'} if state=='ACTIVE' else {**common,'reason':'Simulated provider state'}
    return PROVIDER.observe(username,ACCOUNTS[username],META_TOKEN,VERSION,graph_request)

def metric(kind,o):
    if kind in ('ban','unban'): return o['state'] if o['state'] in ('ACTIVE','UNAVAILABLE') else None
    if kind in ('health','recovery'):
        health=o.get('health')
        return ('OK' if health=='OK' else 'ERROR') if health and health not in ('NOT_AUTHORIZED','CONFIG_ERROR','NO_SESSION','DEFERRED') else None
    if o['state']!='ACTIVE': return None
    key={'verify':'verified','post':'media_count','followers':'followers_count','following':'follows_count'}.get(kind)
    return o.get(key) if key else None

def transition(kind,baseline,candidate,hits,value,needed):
    if value is None: return baseline,None,0,None
    val=json.dumps(value)
    if baseline is None: return val,None,0,None
    if val==baseline: return baseline,None,0,None
    hits=hits+1 if candidate==val else 1
    if hits<needed: return baseline,val,hits,None
    old=json.loads(baseline); change=None
    if kind=='ban' and value=='UNAVAILABLE': change='Profile unavailable (not proof of a ban)'
    elif kind=='unban' and value=='ACTIVE' and old=='UNAVAILABLE': change='Profile reachable again'
    elif kind=='health' and value=='ERROR': change='API check failed repeatedly (not evidence of an account ban)'
    elif kind=='recovery' and value=='OK' and old=='ERROR': change='API profile checks recovered'
    elif kind in ('verify','post','followers','following'): change=f'{kind.title()} changed: {old} → {value}'
    return val,None,0,change

def avatar_url_allowed(url):
    try:
        u=urllib.parse.urlsplit(url); h=(u.hostname or '').lower()
        return u.scheme=='https' and not u.username and not u.password and u.port in (None,443) and any(h==root or h.endswith('.'+root) for root in ('cdninstagram.com','fbcdn.net'))
    except (TypeError,ValueError): return False

class AvatarRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not avatar_url_allowed(newurl): raise ValueError('Unapproved image redirect')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def fetch_avatar(url):
    if not avatar_url_allowed(url): return None
    try:
        opener=urllib.request.build_opener(AvatarRedirect())
        with opener.open(urllib.request.Request(url,headers={'Accept':'image/*'}),timeout=5) as r:
            if not avatar_url_allowed(r.geturl()) or not r.headers.get('Content-Type','').startswith('image/'): return None
            raw=r.read(4*1024*1024+1)
        if len(raw)>4*1024*1024: return None
        with Image.open(io.BytesIO(raw)) as im:
            if im.width*im.height>16_000_000: return None
            return ImageOps.fit(ImageOps.exif_transpose(im).convert('RGB'),(180,180),method=Image.Resampling.LANCZOS)
    except (OSError,ValueError,http.client.HTTPException,Image.DecompressionBombError): return None

def card_font(n,bold=False):
    for p in (ROOT/'fonts'/('bold.ttf' if bold else 'regular.ttf'),Path('/usr/share/fonts/truetype/dejavu')/('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'),Path('C:/Windows/Fonts')/('arialbd.ttf' if bold else 'arial.ttf')):
        try:return ImageFont.truetype(str(p),n),0
        except OSError: pass
    return ImageFont.load_default(size=n),(max(1,n//40) if bold else 0)

def card_text(d,xy,value,size,fill='#FFFFFF',bold=False,anchor='lm',max_width=None):
    value=str(value);f,stroke=card_font(size,bold)
    if max_width:
        while size>18 and d.textlength(value,font=f)>max_width: size-=2; f,stroke=card_font(size,bold)
        if d.textlength(value,font=f)>max_width:
            while value and d.textlength(value+'...',font=f)>max_width: value=value[:-1]
            value+='...'
    d.text(xy,value,font=f,fill=fill,anchor=anchor,stroke_width=stroke,stroke_fill=fill)
    return d.textlength(value,font=f)

def gradient(size,colors):
    strip=Image.new('RGB',(len(colors),1))
    strip.putdata([ImageColor.getrgb(c) if isinstance(c,str) else c for c in colors])
    return strip.resize(size,Image.Resampling.BILINEAR)

def accent_color():
    try:return ImageColor.getrgb(get('accent'))
    except ValueError:return (38,205,187)

def aurora(width,height,glows):
    base=gradient((height,width),['#0B0718','#140C2E','#071A2B']).rotate(90,expand=True).resize((width,height))
    small=(width//8,height//8)
    for x,y,r,color,strength in glows:
        mask=Image.new('L',small,0)
        ImageDraw.Draw(mask).ellipse(((x-r)//8,(y-r)//8,(x+r)//8,(y+r)//8),fill=strength)
        mask=mask.filter(ImageFilter.GaussianBlur(r//18)).resize((width,height),Image.Resampling.BILINEAR)
        base=Image.composite(Image.new('RGB',(width,height),color),base,mask)
    return base.convert('RGBA')

def glass(img,box,radius,fill=(255,255,255,16),outline=(255,255,255,46)):
    layer=Image.new('RGBA',img.size,(0,0,0,0))
    ImageDraw.Draw(layer).rounded_rectangle(box,radius=radius,fill=fill,outline=outline,width=2)
    img.alpha_composite(layer)

def gradient_shape(img,box,colors,radius):
    w,h=box[2]-box[0],box[3]-box[1]
    mask=Image.new('L',(w*3,h*3),0)
    ImageDraw.Draw(mask).rounded_rectangle((0,0,w*3-1,h*3-1),radius=radius*3,fill=255)
    img.paste(gradient((w,h),colors),box[:2],mask.resize((w,h),Image.Resampling.LANCZOS))

def circle_mask(size):
    mask=Image.new('L',(size*3,size*3),0);ImageDraw.Draw(mask).ellipse((0,0,size*3-1,size*3-1),fill=255)
    return mask.resize((size,size),Image.Resampling.LANCZOS)

def png_bytes(img):
    buf=io.BytesIO(); img.convert('RGB').save(buf,format='PNG',optimize=True); return buf.getvalue()

CARD_COLORS={'green':(13,148,103),'red':(214,52,86),'grey':(103,99,122),'violet':(105,76,214),'amber':(196,104,8)}
INK=(24,20,43)
PAPER=(248,245,238)

def card_status(o,watch):
    state=o.get('state','UNKNOWN')
    if watch is not None and not watch['active']:return 'WATCH PAUSED','grey'
    if state not in ('ACTIVE','UNAVAILABLE'):return 'COULD NOT CONFIRM','grey'
    kind=watch['kind'] if watch is not None else None
    if kind=='unban':return ('WAITING FOR RETURN','violet') if state=='UNAVAILABLE' else ('REACHABLE NOW','green')
    if kind=='ban':return ('BAN WATCH ON','amber') if state=='ACTIVE' else ('UNAVAILABLE NOW','red')
    if state=='UNAVAILABLE':return 'ACCOUNT UNAVAILABLE','red'
    return (f'{LABELS.get(kind,kind).upper()} ON','violet') if kind else ('ACCOUNT ACTIVE','green')

def duration_label(seconds):
    minutes=max(0,int(seconds//60));days,minutes=divmod(minutes,1440);hours,minutes=divmod(minutes,60)
    if days:return f'{days}d {hours}h'
    return f'{hours}h {minutes}m' if hours else f'{minutes}m'

def card_reference(uid,username,o,watch):
    seed=f'{uid}:{username}:'+(f'w{watch["id"]}' if watch is not None else str(o.get('observed_at')))
    return 'BX-'+base64.b32encode(hashlib.sha256(seed.encode()).digest()).decode()[:6]

def requester_label(uid):
    u=user(uid) if uid is not None else None
    if u and u['username']:return '@'+u['username']
    return f'ID {uid}' if uid is not None else 'N/A'

def mix(color,other,amount):return tuple(int(a+(b-a)*amount) for a,b in zip(color,other))

def profile_card(username,o,watch=None,uid=None):
    uid=VIEWER.get() if uid is None else uid
    W,H,SPLIT=1200,700,836
    title,tone=card_status(o,watch);color=CARD_COLORS[tone]
    img=gradient((W,H),[mix(color,(10,8,22),.35),mix(color,(10,8,22),.82),(12,10,28)]).convert('RGBA')
    # Soft shadow, then a paper ticket with two notches at the tear line.
    shadow=Image.new('RGBA',(W,H),(0,0,0,0));ImageDraw.Draw(shadow).rounded_rectangle((44,58,1164,674),radius=40,fill=(0,0,0,150))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(18)))
    ticket=Image.new('RGB',(W,H),PAPER);td=ImageDraw.Draw(ticket);td.rectangle((SPLIT,0,W,H),fill=INK)
    mask=Image.new('L',(W*2,H*2),0);md=ImageDraw.Draw(mask)
    md.rounded_rectangle((80,80,2319,1319),radius=80,fill=255)
    for y in (40,660):md.ellipse(((SPLIT-28)*2,(y-28)*2,(SPLIT+28)*2,(y+28)*2),fill=0)
    img.paste(ticket,(0,0),mask.resize((W,H),Image.Resampling.LANCZOS))
    d=ImageDraw.Draw(img)
    for y in range(90,614,24):d.rounded_rectangle((SPLIT-2,y,SPLIT+2,y+11),radius=2,fill=mix(color,PAPER,.45))
    # Header
    mode='ACCOUNT CHECK' if watch is None else LABELS.get(watch['kind'],watch['kind']).upper()
    f,_=card_font(19,True);tag=int(d.textlength(mode,font=f))+44
    gradient_shape(img,(788-tag,76,788,120),[color,mix(color,INK,.35)],22)
    d=ImageDraw.Draw(img);card_text(d,(788-tag/2,98),mode,19,'#FFFFFF',True,'mm')
    card_text(d,(84,98),get('brand'),30,INK,True,max_width=670-tag)
    # Avatar in a rounded square
    gradient_shape(img,(84,152,272,340),[mix(color,PAPER,.1),mix(color,INK,.25)],52)
    avatar=fetch_avatar(o.get('profile_picture_url')) if o.get('profile_picture_url') else None
    inner=Image.new('L',(528,528),0);ImageDraw.Draw(inner).rounded_rectangle((0,0,527,527),radius=135,fill=255);inner=inner.resize((176,176),Image.Resampling.LANCZOS)
    face=avatar.resize((176,176),Image.Resampling.LANCZOS) if avatar is not None else Image.new('RGB',(176,176),mix(color,PAPER,.82))
    img.paste(face,(90,158),inner)
    d=ImageDraw.Draw(img)
    if avatar is None:card_text(d,(178,246),(username[:1] or '?').upper(),86,color,True,'mm')
    # Identity
    card_text(d,(304,192),'@'+username,50,INK,True,max_width=484)
    name=o.get('name') or ('Profile not found' if o.get('state')=='UNAVAILABLE' else 'Instagram profile')
    card_text(d,(306,248),name,28,(103,99,122),max_width=482)
    chips=[]
    if o.get('verified') is True:chips.append(('VERIFIED',(24,119,242),(255,255,255)))
    if o.get('private') is True:chips.append(('PRIVATE',(229,225,216),INK))
    elif o.get('private') is False:chips.append(('PUBLIC',(229,225,216),INK))
    x=306
    for label,fill,ink in chips:
        f,_=card_font(19,True);check_space=30 if label=='VERIFIED' else 0;w=int(d.textlength(label,font=f))+40+check_space
        d.rounded_rectangle((x,290,x+w,332),radius=12,fill=fill)
        if check_space:d.line([(x+18,311),(x+25,318),(x+37,303)],fill=ink,width=5,joint='curve')
        card_text(d,(x+20+check_space,311),label,19,ink,True);x+=w+12
    # Status banner
    gradient_shape(img,(84,372,788,456),[color,mix(color,INK,.3)],22)
    d=ImageDraw.Draw(img)
    d.ellipse((112,400,140,428),fill=mix(color,(255,255,255),.55));d.ellipse((119,407,133,421),fill=(255,255,255))
    card_text(d,(162,414),title,34,'#FFFFFF',True,max_width=600)
    # Stats
    for i,(key,caption) in enumerate([('followers_count','FOLLOWERS'),('follows_count','FOLLOWING'),('media_count','POSTS')]):
        x=84+i*240
        d.rounded_rectangle((x,482,x+224,624),radius=22,fill=mix(color,PAPER,.9))
        v=o.get(key);card_text(d,(x+112,536),f'{v:,}' if type(v) is int and v>=0 else 'N/A',48,INK,True,'mm',max_width=200)
        card_text(d,(x+112,592),caption,19,mix(color,INK,.2),True,'mm')
    # Stub
    muted=(158,150,190)
    def field(y,label,value,size=27,fill='#FFFFFF',bold=False):
        card_text(d,(878,y),label,17,muted,True);card_text(d,(878,y+38),value,size,fill,bold,max_width=244)
    field(90,'REFERENCE',card_reference(uid,username,o,watch),38,mix(color,(255,255,255),.5),True)
    field(188,'REQUESTED BY',requester_label(uid))
    full=stamp(o.get('observed_at'),uid).split(' ',1)
    field(286,'CHECKED ON',full[0]);card_text(d,(878,362),full[1],25,'#FFFFFF',max_width=244)
    if watch is not None:field(414,'MONITORING FOR',duration_label(time.time()-watch['started']),34,bold=True)
    else:field(414,'SCAN TYPE','One-time check',27)
    return png_bytes(img)

def banner_card():
    img=aurora(1200,420,[(150,20,380,(124,58,237),190),(1080,80,340,(236,72,153),150),(820,470,360,accent_color(),150)])
    glass(img,(36,36,1164,384),40,fill=(10,8,24,110))
    gradient_shape(img,(560,100,640,110),['#F97316','#EC4899','#8B5CF6'],5)
    d=ImageDraw.Draw(img)
    card_text(d,(600,200),get('brand'),66,bold=True,anchor='mm',max_width=1040)
    card_text(d,(600,290),get('subtitle'),34,'#C9C2E8',anchor='mm',max_width=1000)
    return png_bytes(img)

def profile_text(username,o):
    verified=o.get('verified'); v='Unavailable from provider' if verified is None else str(verified)
    return f'{emoji_html("status" if o["state"]=="ACTIVE" else "ban" if o["state"]=="UNAVAILABLE" else "activity")} <b>{esc(o["state"])}</b> · @{esc(username)}\nVerified: {esc(v)}\n{esc(o.get("reason",o.get("name","")))}\n<i>{stamp(o.get("observed_at"))}</i>'+ ('\n<b>SIMULATED DATA</b>' if o.get('demo') else '')

def watch_row(uid,wid):
    with conn() as c:return c.execute('SELECT * FROM watches WHERE id=? AND owner=?',(wid,uid)).fetchone()

def watch_buttons(w):
    return [[button('open',url='https://www.instagram.com/'+w['username']+'/',style='primary')],[button('refresh',f'recheck:{w["id"]}'),button('stop' if w['active'] else 'resume',f'toggle:{w["id"]}','danger' if w['active'] else 'success')],[button('history',f'history:{w["id"]}'),button('remove',f'deleteask:{w["id"]}')],home()]

def display_watch(uid,w,o=None):
    if not can_view(uid,w['username']):return send(uid,header('SESSION REQUIRED','Instagram lookups are not set up yet. Please contact the admin.'),watch_buttons(w))
    o=o or (json.loads(w['observation']) if w['observation'] else observe(w['username'],uid)); body=profile_text(w['username'],o)+f'\n\n<b>{"Watching" if w["active"] else "Paused"}</b> · {esc(w["kind"].upper())}\nStarted: {stamp(w["started"])}\nLast checked: {stamp(w["checked"]) if w["checked"] else "Not yet"}\n<i>Alerts require confirmed observations.</i>'
    send(uid,header('WATCH DETAILS',body),watch_buttons(w),profile_card(w['username'],o,w,uid) if get('cards')=='1' else None)

def valid_hook(hook):
    return bool(re.fullmatch(r'https://discord\.com/api/webhooks/[0-9]{15,22}/[A-Za-z0-9_-]{20,150}',hook))

def secret_box():
    key=os.getenv('WEBHOOK_ENCRYPTION_KEY','')
    if key:return Fernet(key.encode())
    path=DB.with_name(DB.name+'.webhook.key')
    with LOCK:
        if not path.exists():
            path.parent.mkdir(parents=True,exist_ok=True)
            try:
                fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,'wb') as f:f.write(Fernet.generate_key())
            except FileExistsError:pass
        return Fernet(path.read_bytes().strip())

def discord_hook(uid=None):
    u=user(uid) if uid is not None else None
    if u and u['hook_cipher']:
        try:
            h=secret_box().decrypt(u['hook_cipher'].encode()).decode()
            return h if valid_hook(h) else ''
        except (ValueError,InvalidToken):return ''
    hook=os.getenv('DISCORD_WEBHOOK','') if uid in OWNERS else ''
    return hook if valid_hook(hook) else ''

def store_hook(uid,hook):
    if not valid_hook(hook):raise ValueError('Use a Discord-generated HTTPS webhook URL.')
    cipher=secret_box().encrypt(hook.encode()).decode()
    with conn() as c:
        c.execute('UPDATE users SET hook_cipher=?,discord=1 WHERE id=?',(cipher,uid))
        c.execute("UPDATE outbox SET failed=1 WHERE owner=? AND channel='discord' AND delivered IS NULL",(uid,))

def access_ok(uid,u=None):
    if uid in ADMINS:return True
    u=u if u is not None else user(uid)
    return bool(u and not u['blocked'] and (u['expires'] is None or u['expires']>time.time()))

def expire_sweep():
    with conn() as c:
        ids=[r[0] for r in c.execute('SELECT id FROM users WHERE expires IS NOT NULL AND expires<=?',(time.time(),)) if r[0] not in ADMINS]
        for uid in ids:
            c.execute('UPDATE watches SET active=0 WHERE owner=? AND active=1',(uid,))
            c.execute('UPDATE outbox SET failed=1 WHERE owner=? AND delivered IS NULL',(uid,))

def queue_alert(c,uid,detail):
    u=c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
    if not u or not access_ok(uid,u):return
    channels=[]
    if u['alerts']:channels.append('telegram')
    if u['discord'] and (u['hook_cipher'] or (uid in OWNERS and valid_hook(os.getenv('DISCORD_WEBHOOK','')))):channels.append('discord')
    c.executemany('INSERT INTO outbox(owner,channel,detail,due) VALUES(?,?,?,?)',[(uid,ch,detail,time.time()) for ch in channels])

def deliver_pending():
    with conn() as c:rows=c.execute('SELECT * FROM outbox WHERE delivered IS NULL AND failed=0 AND due<=? ORDER BY due,id LIMIT 20',(time.time(),)).fetchall()
    for r in rows:
        u=user(r['owner']); hook=discord_hook(r['owner']) if r['channel']=='discord' else ''
        permitted=u and access_ok(r['owner'],u) and ((r['channel']=='telegram' and u['alerts']) or (r['channel']=='discord' and u['discord'] and hook))
        if not permitted:
            with conn() as c:c.execute('UPDATE outbox SET failed=1 WHERE id=?',(r['id'],))
            continue
        try:
            if r['channel']=='telegram':send(r['owner'],header('MONITOR ALERT',esc(r['detail'])),[home()])
            else:
                req=urllib.request.Request(hook,data=json.dumps({'content':r['detail'],'allowed_mentions':{'parse':[]}}).encode(),headers={'Content-Type':'application/json','User-Agent':'BEAX Monitoring'})
                with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(req,timeout=10):pass
        except (APIError,OSError,http.client.HTTPException):
            attempts=r['attempts']+1
            with conn() as c:c.execute('UPDATE outbox SET attempts=?,due=?,failed=? WHERE id=?',(attempts,time.time()+min(3600,30*2**attempts),int(attempts>=8),r['id']))
        else:
            with conn() as c:c.execute('UPDATE outbox SET delivered=? WHERE id=?',(time.time(),r['id']))
        time.sleep(.08)

def check_watch(w,o=None,alert=True):
    if not access_ok(w['owner']):return
    o=o or observe(w['username'],w['owner']); value=metric(w['kind'],o); sample=o.get('observed_at',time.time())
    with conn() as c:
        cur=c.execute('SELECT * FROM watches WHERE id=? AND active=1',(w['id'],)).fetchone()
        if not cur or not access_ok(cur['owner'],c.execute('SELECT * FROM users WHERE id=?',(cur['owner'],)).fetchone()):return
        if o.get('health')=='DEFERRED' or (not o.get('demo') and sample<=cur['sample_at']):  # no new answer: keep the last one
            c.execute('UPDATE watches SET checked=? WHERE id=?',(time.time(),w['id']));return
        base,cand,hits,change=transition(cur['kind'],cur['baseline'],cur['candidate'],cur['hits'],value,int(get('confirmations')))
        c.execute('UPDATE watches SET baseline=?,candidate=?,hits=?,checked=?,observation=?,sample_at=? WHERE id=?',(base,cand,hits,time.time(),json.dumps(o),sample,w['id']))
        if change:
            detail=f'@{w["username"]}: {change}'+(' [DEMO]' if o.get('demo') else '')
            c.execute('INSERT INTO events(owner,watch,ts,detail) VALUES(?,?,?,?)',(w['owner'],w['id'],time.time(),detail))
            if alert:queue_alert(c,w['owner'],detail)

def scheduler():
    while True:
        try:
            expire_sweep()
            if get('maintenance')!='1':
                with conn() as c: rows=c.execute('SELECT w.* FROM watches w JOIN users u ON u.id=w.owner WHERE w.active=1 AND u.blocked=0 AND w.checked<=? ORDER BY w.checked LIMIT 100',(time.time()-int(get('interval')),)).fetchall()
                cache={}
                for w in rows:
                    if not access_ok(w['owner']):continue
                    try:
                        if not can_view(w['owner'],w['username']) or w['kind'] not in allowed_kinds(w['owner']):
                            with conn() as c:c.execute('UPDATE watches SET checked=? WHERE id=?',(time.time(),w['id']))
                            continue
                        key=(w['owner'],w['username'])
                        if key not in cache:
                            time.sleep(.5)  # lets button and command lookups use the shared session between checks
                            cache[key]=observe(w['username'],w['owner'],background=True)
                        check_watch(w,cache[key])
                    except Exception as e:log_failure('Watch check',e)
                deliver_pending()
        except Exception:LOG.exception('Scheduler iteration failed')
        time.sleep(10)

PENDING={}
def user(uid):
    with conn() as c:return c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
def admit(uid):
    u=user(uid)
    if not u and (get('registration')=='1' or uid in ADMINS):
        now=time.time(); expiry=None if uid in ADMINS else now+int(get('trial_hours','24'))*3600
        with conn() as c:c.execute('INSERT OR IGNORE INTO users(id,joined,expires) VALUES(?,?,?)',(uid,now,expiry))
        u=user(uid)
    return access_ok(uid,u)

def duration_seconds(text):
    m=re.fullmatch(r'([1-9][0-9]{0,5})([mhdw])',text.lower())
    if not m:raise ValueError('Use a duration such as 30m, 12h, 7d or 4w.')
    seconds=int(m[1])*{'m':60,'h':3600,'d':86400,'w':604800}[m[2]]
    if seconds>366*86400:raise ValueError('Maximum grant is 366 days.')
    return seconds

def grant(actor,target,period):
    if actor not in ADMINS or target in ADMINS or not 0<target<2**63:raise ValueError('Cannot change this user.')
    now=time.time(); expires=None if period=='forever' else now+duration_seconds(period)
    expire_sweep()
    with conn() as c:c.execute('INSERT INTO users(id,joined,expires) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET expires=excluded.expires,blocked=0',(target,now,expires))
    audit(actor,f'Granted access to {target}: {period}')
    qualify_referral(target)
    return expires

def revoke(actor,target):
    if actor not in ADMINS or target in ADMINS:raise ValueError('Cannot change this user.')
    with conn() as c:
        c.execute('UPDATE users SET blocked=1,expires=? WHERE id=?',(time.time(),target))
        c.execute('UPDATE watches SET active=0 WHERE owner=?',(target,))
        c.execute('UPDATE outbox SET failed=1 WHERE owner=? AND delivered IS NULL',(target,))
    audit(actor,f'Revoked access from {target}')

def add_admin(actor,target):
    if actor not in OWNERS:raise ValueError('Only the owner can manage admins.')
    if not 0<target<2**63:raise ValueError('Use a numeric Telegram user ID.')
    if target in ADMINS:raise ValueError('That user is already an admin.')
    with conn() as c:
        u=c.execute('SELECT * FROM users WHERE id=?',(target,)).fetchone()
        c.execute('INSERT INTO admins VALUES(?,?,?,?,?,?)',(target,actor,time.time(),int(u is not None),u['expires'] if u else None,u['blocked'] if u else 0))
        if u:c.execute('UPDATE users SET blocked=0 WHERE id=?',(target,))
    ADMINS.add(target);audit(actor,f'Added admin {target}')

def remove_admin(actor,target):
    if actor not in OWNERS:raise ValueError('Only the owner can manage admins.')
    if target in OWNERS:raise ValueError('Owners come from ADMIN_IDS and cannot be removed here.')
    with conn() as c:
        saved=c.execute('SELECT * FROM admins WHERE id=?',(target,)).fetchone()
        if not saved:raise ValueError('That user is not an added admin.')
        # Restore the access held before promotion; someone who had none gets none.
        expires=saved['old_expires'] if saved['had_user'] else time.time()
        c.execute('UPDATE users SET expires=?,blocked=? WHERE id=?',(expires,saved['old_blocked'],target))
        c.execute('DELETE FROM admins WHERE id=?',(target,))
        if saved['old_blocked']:
            c.execute('UPDATE watches SET active=0 WHERE owner=?',(target,))
            c.execute('UPDATE outbox SET failed=1 WHERE owner=? AND delivered IS NULL',(target,))
    ADMINS.discard(target);PENDING.pop(target,None);expire_sweep();audit(actor,f'Removed admin {target}')

def admin_command(uid,command,parts):
    try:
        if uid not in OWNERS:raise ValueError('Only the owner can manage admins.')
        if len(parts)!=2 or not re.fullmatch(r'[0-9]{1,19}',parts[1]):
            added=sorted(ADMINS-OWNERS)
            return send(uid,f'Usage: {command} 123456789\nAdded admins: '+(', '.join(f'<code>{i}</code>' for i in added) or 'none'))
        target=int(parts[1])
        if command=='/addadmin':add_admin(uid,target);return send(uid,f'Admin added: <code>{target}</code>\nThey can open /admin now.')
        remove_admin(uid,target);return send(uid,f'Admin removed: <code>{target}</code>')
    except ValueError as e:return send(uid,esc(e))

def remember_username(uid,sender):
    name=str(sender.get('username') or '')[:32]
    with conn() as c:c.execute("UPDATE users SET username=? WHERE id=? AND coalesce(username,'')<>?",(name,uid,name))

def access_label(uid,u):
    if uid in ADMINS:return 'Administrator'
    if not access_ok(uid,u):return 'Expired or revoked'
    return stamp(u['expires']) if u['expires'] is not None else 'Unlimited'


def list_watches(uid,kind,page=0):
    page=max(0,page); where='owner=?'; args=[uid]
    if kind!='all':where+=' AND kind=?';args.append(kind)
    with conn() as c:
        total=c.execute('SELECT count(*) FROM watches WHERE '+where,args).fetchone()[0]
        rows=c.execute('SELECT * FROM watches WHERE '+where+' ORDER BY id DESC LIMIT 5 OFFSET ?',args+[page*5]).fetchall()
    kb=[[button('open',f'watch:{w["id"]}',label=f'@{w["username"]} · {w["kind"]} · '+('ON' if w['active'] else 'OFF'))] for w in rows]
    nav=[]
    if page:nav.append(button('back',f'list:{kind}:{page-1}',label='Previous'))
    if (page+1)*5<total:nav.append(button('resume',f'list:{kind}:{page+1}',label='Next'))
    if nav:kb.append(nav)
    kb.extend([[button('history','history:0')],home()]); send(uid,header(f'{kind.upper()} WATCHES',f'{total} saved · Page {page+1}'),kb)

def admin(uid):
    if uid not in ADMINS:return
    rows=[[button('stats','astats','primary'),button('users','ausers:0')],[button('settings','aset'),button('broadcast','abroadcast')],[button('history','aaudit',label='Audit Log'),button('list','awatches',label='Watch Overview')],[button('admin','atheme',label='Branding Studio'),button('switch','aemoji',label='Emoji Studio')],[button('stop','amaint','danger',label='Maintenance'),button('resume','areg','success',label='Registration')]]
    if DEMO:rows.append([button('activity','ademo','primary',label='Demo simulator')])
    else:rows.append([button('settings','providerhealth',label='Provider diagnostics')])
    rows.append([button('users','agrants',label='Access Grants'),button('settings','aprofiles',label='Authorized Accounts')])
    rows.append([button('add_user','aref',label='Referrals'),button('broadcast','afj',label='Force Join')])
    rows.append([button('panel','asess',label='Account Session'),button('open','aproxy',label='Proxy')])
    send(uid,header('ADMIN CONTROL CENTER',f'Provider: {"DEMO" if DEMO else "PUBLIC" if public_mode() else "SESSION" if has_session() else "META"}\nMaintenance: {get("maintenance")} · Registration: {get("registration")}'),rows+[home()])

def stats(uid,all_users=False):
    where='' if all_users else ' WHERE owner=?'; args=[] if all_users else [uid]
    with conn() as c:
        total=c.execute('SELECT count(*) FROM watches'+where,args).fetchone()[0]
        active=c.execute('SELECT count(*) FROM watches'+where+(' AND ' if where else ' WHERE ')+'active=1',args).fetchone()[0]
        events=c.execute('SELECT count(*) FROM events'+where,args).fetchone()[0]
        users=c.execute('SELECT count(*) FROM users').fetchone()[0]
    return f'<b>{total}</b> saved watches\n<b>{active}</b> running · <b>{total-active}</b> paused\n<b>{events}</b> recorded changes\nCheck interval: {get("interval")}s'+(f'\nRegistered users: {users}' if all_users else '')

def credit_balance(uid):
    u=user(uid);return u['credits'] if u else 0

def credit_label(uid):return 'Unlimited (admin)' if uid in ADMINS else str(credit_balance(uid))

def watch_limit(uid):return send(uid,header('WATCH LIMIT','Remove a saved watch before creating another.'),[home()])

def no_credits(uid):
    rows=[[button('add_user','ref',label='Referral')]] if get('ref_enabled')=='1' else []
    return send(uid,header('NO CREDITS','A new monitor costs 1 credit and your balance is 0.'+('\nInvite friends to earn credits, or contact the admin.' if rows else '\nContact the admin to get credits.')),rows+[home()])

def add_credits(actor,target,amount):
    if actor not in ADMINS:raise ValueError('Administrator access required.')
    with conn() as c:
        # Never create a user row here: a row without an expiry would grant unlimited access.
        if c.execute('UPDATE users SET credits=max(0,credits+?) WHERE id=?',(amount,target)).rowcount!=1:raise ValueError('That user is not registered. Use /grant first.')
        balance=c.execute('SELECT credits FROM users WHERE id=?',(target,)).fetchone()[0]
    audit(actor,f'Credits {amount:+d} for {target}')
    return balance

def start_watch(uid,kind,name):
    if not access_ok(uid):return
    if not can_view(uid,name):return session_required(uid)
    if kind!='check' and kind not in allowed_kinds(uid):return session_required(uid)
    fresh=False
    if kind!='check':
        with conn() as c:
            fresh=not c.execute('SELECT 1 FROM watches WHERE owner=? AND username=? AND kind=?',(uid,name,kind)).fetchone()
            count=c.execute('SELECT count(*) FROM watches WHERE owner=?',(uid,)).fetchone()[0]
        # Refuse before looking up, so refused requests do not use the shared session.
        if fresh and count>=int(get('limit')):return watch_limit(uid)
        if fresh and uid not in ADMINS and credit_balance(uid)<1:return no_credits(uid)
    o=observe(name,uid)
    if fresh and o.get('health')!='OK' and kind not in ('health','recovery'):
        return send(uid,header('WATCH NOT STARTED','The profile could not be checked, so no credit was used.\n'+esc(o.get('reason',''))),[home()])
    if kind=='check':
        with conn() as c:active=c.execute('SELECT count(*) FROM watches WHERE owner=? AND username=? AND active=1',(uid,name)).fetchone()[0]
        body=profile_text(name,o)+f'\nMonitoring: {active} active watch(es)\nUser ID: {esc(o.get("id","Unavailable"))}'
        return send(uid,header('CHECK ACCOUNT',body),[[button('open',url='https://www.instagram.com/'+name+'/',style='primary')],[button('refresh','profile:'+name,'primary',label='Check'),button('post','watchpick:'+name,'success',label='Monitor')],[button('stats','metrics:'+name,label='Stats'),button('settings','actions:'+name,label='Actions')],home()],profile_card(name,o) if get('cards')=='1' else None)
    with conn() as c:
        old=c.execute('SELECT * FROM watches WHERE owner=? AND username=? AND kind=?',(uid,name,kind)).fetchone()
        count=c.execute('SELECT count(*) FROM watches WHERE owner=?',(uid,)).fetchone()[0]
        if not old and count>=int(get('limit')):wid=None
        elif old:
            wid=old['id'];c.execute('UPDATE watches SET active=1 WHERE id=?',(wid,))
        elif uid not in ADMINS and c.execute('UPDATE users SET credits=credits-1 WHERE id=? AND credits>=1',(uid,)).rowcount!=1:wid=0
        else:
            # The charge above and this insert commit together or not at all.
            v=metric(kind,o);wid=c.execute('INSERT INTO watches(owner,username,kind,baseline,started,checked,observation,sample_at) VALUES(?,?,?,?,?,?,?,?)',(uid,name,kind,json.dumps(v) if v is not None else None,time.time(),time.time(),json.dumps(o),o.get('observed_at',0))).lastrowid
    if wid is None:return watch_limit(uid)
    if wid==0:return no_credits(uid)
    display_watch(uid,watch_row(uid,wid),o)

SETTINGS={'trial_hours':(1,720),'interval':(60,86400),'limit':(1,100),'confirmations':(1,10)}
TOGGLES={'cards','colors','custom_emoji','maintenance','registration'}
THEME={'brand':80,'subtitle':80,'welcome':500,'accent':7}
def setting_panel(uid):
    rows=[[button('settings','edit:'+k,label=f'{k.title()} · {get(k)}')] for k in SETTINGS]
    rows.extend([[button('settings','flip:'+k,label=f'{k.replace("_"," ").title()} · '+('ON' if get(k)=='1' else 'OFF'))] for k in ('cards','colors','custom_emoji')]); rows.append([button('back','admin')]);send(uid,header('BOT SETTINGS','Configure limits, scheduling and appearance.'),rows)
def theme_panel(uid):
    rows=[[button('settings','edit:'+k,label=k.title())] for k in THEME];rows.extend([[button('settings','alabel',label='Button labels'),button('alert','aemoji',label='Custom emojis')],[button('back','admin')]])
    send(uid,header('BRANDING STUDIO','Change the displayed name, menu subtitle, welcome text, card accent and button labels.'),rows)
def emoji_panel(uid):
    rows=[]; keys=list(ICONS)
    for i in range(0,len(keys),2):rows.append([button(k,'emoji:'+k,label=k.replace('_',' ').title()+(' ✓' if get('emoji:'+k) else '')) for k in keys[i:i+2]])
    send(uid,header('CUSTOM EMOJI STUDIO','BEAX premium pack is preloaded. Choose a slot to customize it. Send /clear to use its Unicode fallback or /default to restore its pack icon. The master switch is in Settings.'),rows+[[button('back','admin')]])

ZONES=['UTC','Asia/Kolkata','Asia/Dubai','Asia/Karachi','Asia/Dhaka','Asia/Singapore','Asia/Tokyo','Australia/Sydney','Europe/London','Europe/Berlin','Europe/Moscow','Africa/Cairo','America/New_York','America/Chicago','America/Los_Angeles','America/Sao_Paulo']

def session_required(uid):
    rows=[[button('settings','asess',label='Account Session')]] if uid in ADMINS else []
    return send(uid,header('SERVICE NOT READY','Instagram lookups are not set up yet.'+('\nAdd the session in Admin Panel.' if uid in ADMINS else '\nPlease contact the admin.')),rows+[home()])

def back_settings():return [button('back','usettings')]

def user_settings(uid,notice=''):
    zone,style=time_prefs(uid)
    body=(notice+'\n\n' if notice else '')+f'Timezone: {esc(zone)}\nTime format: {style}-hour\nNow: {stamp(uid=uid)}'
    rows=[[button('history','tz',label='Timezone'),button('switch','tfmt',label=f'Time format: {style}h')],[button('back','panel')],home()]
    return send(uid,header('MY SETTINGS',body),rows)

def back_admin():return [button('back','admin')]

def session_panel(uid,notice=''):
    saved=bool(get('ig_cipher'));sessions=session_list()
    states=[SESSIONS.resting(SHARED,x) for x in sessions]
    if len(sessions)>1:status=f'{len(sessions)} added\n'+'\n'.join(f'#{n}: '+(f'resting ({esc(r["health"])})' if r else 'in rotation') for n,r in enumerate(states,1))
    elif sessions:status='Added'+(f' · resting ({esc(states[0]["health"])})' if states[0] else '')
    else:status='Saved but unreadable' if saved else 'Not added'
    body=(notice+'\n\n' if notice else '')+f'Status: {status}\n\n{"Optional backup: lookups run logged out first, and sessions are used only when they get no clear answer." if public_mode() else "These sessions serve every user."} Sessions take turns. A rejected one rests for {IG_COOLDOWN//60} minutes while the others continue; a rate limit pauses all of them. Each gives access to its Instagram account, is stored encrypted and is never displayed. Use separate accounts: shared automated lookups can get them challenged or restricted. To end a session, log it out in Instagram.'
    rows=[[button('settings','asessset',label='Add session')]]
    if saved:rows.append([button('check','asesstest',label='Test session' if len(sessions)<2 else 'Test sessions'),button('remove','asessdel','danger',label='Remove session' if len(sessions)<2 else 'Remove all')])
    if len(sessions)>1:
        removers=[button('remove','asessrm:'+session_id(x),'danger',label=f'Remove #{n}') for n,x in enumerate(sessions,1)]
        rows.extend(removers[i:i+2] for i in range(0,len(removers),2))
    return send(uid,header('ACCOUNT SESSION',body),rows+[back_admin(),home()])

def proxy_panel(uid,notice=''):
    saved=shared_secret('proxy_cipher');stored=bool(get('proxy_cipher'))
    shown='Not added (direct connection)'
    if saved:
        u=parse_proxy(saved);shown=f'{u.hostname}:{u.port}'+(' with login' if u.username else '')
    elif stored:shown='Saved proxy cannot be read; add it again'
    body=(notice+'\n\n' if notice else '')+f'Proxy: <code>{esc(shown)}</code>\nUsed for every {"Instagram" if public_mode() else "session"} lookup. HTTP proxies only.'
    rows=[[button('settings','aproxyset',label='Replace proxy' if stored else 'Add proxy')]]
    if stored:rows.append([button('remove','aproxydel','danger',label='Remove proxy')])
    return send(uid,header('PROXY',body),rows+[back_admin(),home()])

def session_status(only=None):
    SESSIONS.reset(SHARED)
    sessions=session_list();proxy=shared_secret('proxy_cipher')
    if get('proxy_cipher') and not proxy:return 'Test failed (PROXY_ERROR): The saved proxy cannot be read. Add it again.'
    lines=[]
    for number,session in enumerate(sessions,1):
        if only is not None and session not in only:continue
        # This tests the session itself, never the logged-out sources.
        o=SESSIONS.probe(SHARED,IG_WEB['control'],session,proxy)
        result='Test passed: Instagram returned profile data.' if o.get('health')=='OK' else f'Test failed ({esc(o.get("health"))}): {esc(o.get("reason",""))}'
        lines.append(result if len(sessions)==1 else f'#{number} {result}')
        if o.get('health')=='RATE_LIMIT':
            if number<len(sessions):lines.append('Testing stopped because of the rate limit.')
            break
    return '\n'.join(lines)

def credential_callback(uid,data):
    if uid not in ADMINS:return
    if data=='asess':return session_panel(uid)
    if data=='asessset':
        PENDING[uid]=('session','');return send(uid,header('ADD SESSION',f'Send one or more Instagram <code>sessionid</code> cookie values in this private chat, one per line (up to {MAX_SESSIONS}). A new value for a saved account replaces its old one. The bot deletes your message after reading it.'),[[button('back','asess')],home()])
    if data=='asesstest':return session_panel(uid,session_status() if has_session() else '')
    if data=='asessdel':store_secret('ig_cipher','');audit(uid,'Removed shared session');return session_panel(uid,'Session removed.')
    if data.startswith('asessrm:'):
        sessions=session_list();kept=[x for x in sessions if session_id(x)!=data.split(':',1)[1]]
        if len(kept)==len(sessions):return session_panel(uid,'That session is already gone.')
        store_secret('ig_cipher','\n'.join(kept));audit(uid,'Removed one shared session');return session_panel(uid,'Session removed.')
    if data=='aproxy':return proxy_panel(uid)
    if data=='aproxyset':
        PENDING[uid]=('proxy','');return send(uid,header('ADD PROXY','Send your HTTP proxy in one of these forms:\n<code>host:port</code>\n<code>host:port:user:pass</code>\n<code>http://user:pass@host:port</code>\nThe bot deletes your message after reading it.'),[[button('back','aproxy')],home()])
    if data=='aproxydel':store_secret('proxy_cipher','');audit(uid,'Removed shared proxy');return proxy_panel(uid,'Proxy removed. Lookups now connect directly.')

def set_pref(uid,column,value):
    assert column in ('tz','timefmt')
    with conn() as c:c.execute(f'UPDATE users SET {column}=? WHERE id=?',(value,uid))

def settings_callback(uid,data):
    if data=='usettings':return user_settings(uid)
    if data=='tz':
        current=time_prefs(uid)[0]
        rows=[[button('history','tzset:'+z,label=('✓ ' if z==current else '')+z) for z in ZONES[i:i+2]] for i in range(0,len(ZONES),2)]
        return send(uid,header('TIMEZONE',f'Current: {esc(current)}'),rows+[[button('settings','tzcustom',label='Other timezone')],back_settings()])
    if data=='tzcustom':
        PENDING[uid]=('zone','');return send(uid,header('OTHER TIMEZONE','Send a timezone name such as <code>Asia/Kathmandu</code>.'),[[button('back','tz')]])
    if data.startswith('tzset:'):
        zone=data.split(':',1)[1]
        if zone in ZONES:set_pref(uid,'tz',zone)
        return user_settings(uid)
    if data=='tfmt':set_pref(uid,'timefmt','24' if time_prefs(uid)[1]=='12' else '12');return user_settings(uid)

def delete_input(uid,m):
    try:tg('deleteMessage',{'chat_id':uid,'message_id':m['message_id']});return True
    except (APIError,KeyError):return False

def settings_input(uid,m,action,text):
    if action=='zone':
        match={z.lower():z for z in available_timezones()}.get(text.strip().lower())
        if not match:return send(uid,'Unknown timezone. Use a name such as Asia/Kolkata.',[[button('back','tz')]])
        PENDING.pop(uid,None);set_pref(uid,'tz',match);return user_settings(uid,'Timezone saved.')
    deleted=delete_input(uid,m)
    warning='' if deleted else '\nDelete your last message yourself; the bot could not.'
    try:
        added=None
        if action=='session':added=add_sessions(text)
        else:
            value=text.strip();u=parse_proxy(value);public_address(u.hostname,u.port)
            if '://' not in value:value=u.geturl()
            store_secret('proxy_cipher',value)
        audit(uid,'Saved shared '+action)
    except ValueError as e:return send(uid,esc(e)+warning,[[button('back','asess' if action=='session' else 'aproxy')]])
    PENDING.pop(uid,None)
    notice=('Session saved. ' if action=='session' else 'Proxy saved. ')+(session_status(added) if has_session() else 'It is used for lookups from now on.' if public_mode() else 'Add a session to use it.')+warning
    return (session_panel if action=='session' else proxy_panel)(uid,notice)

REF_FIELDS={'ref_credits':'Reward credits','ref_needed':'Referrals per reward','ref_bonus':'Welcome bonus','ref_max':'Maximum rewards','ref_text':'Referral message'}
REF_HELP={'ref_credits':'Send the credits paid per reward, from 1 to 1000. 1 credit = 1 monitor.','ref_needed':'Send a number from 1 to 1000.','ref_bonus':'Send a duration such as 1d for invited new users, or 0 for none.',
          'ref_max':'Send the most rewards one user can earn, or 0 for no limit.','ref_text':'Send the text shown on the user referral screen (up to 500 characters).'}

def record_referral(uid,payload):
    m=re.fullmatch(r'ref_([0-9]{1,19})',payload)
    if get('ref_enabled')!='1' or not m or uid in ADMINS:return False
    referrer=int(m[1])
    if referrer==uid or not 0<referrer<2**63:return False
    inviter=user(referrer)
    if not inviter or not access_ok(referrer,inviter):return False
    with conn() as c:
        # Only people who have never been registered count, and the first inviter wins.
        if c.execute('SELECT 1 FROM users WHERE id=?',(uid,)).fetchone():return False
        return c.execute('INSERT OR IGNORE INTO referrals(referred,referrer,created) VALUES(?,?,?)',(uid,referrer,time.time())).rowcount==1

def complete_join(uid):
    # Runs once, after an invited user has passed Force Join.
    if get('ref_enabled')!='1':return
    with conn() as c:
        row=c.execute('SELECT * FROM referrals WHERE referred=? AND joined IS NULL',(uid,)).fetchone()
        if not row:return
        now=time.time();c.execute('UPDATE referrals SET joined=? WHERE referred=?',(now,uid))
        if get('ref_bonus')!='0' and not c.execute('SELECT 1 FROM users WHERE id=?',(uid,)).fetchone():
            c.execute('INSERT INTO users(id,joined,expires) VALUES(?,?,?)',(uid,now,now+duration_seconds(get('ref_bonus'))))
    if get('ref_trigger')=='join':qualify_referral(uid)

def qualify_referral(uid):
    if get('ref_enabled')!='1':return
    with conn() as c:
        row=c.execute('SELECT * FROM referrals WHERE referred=? AND qualified IS NULL',(uid,)).fetchone()
        if not row:return
        c.execute('UPDATE referrals SET qualified=? WHERE referred=?',(time.time(),uid))
    pay_rewards(row['referrer'])

def pay_rewards(referrer):
    needed=int(get('ref_needed'));limit=int(get('ref_max'));reward=int(get('ref_credits'));paid=0
    with conn() as c:
        while True:
            u=c.execute('SELECT * FROM users WHERE id=?',(referrer,)).fetchone()
            # Revoked users and admins get nothing; their referrals stay unspent.
            if not u or u['blocked'] or referrer in ADMINS:break
            if limit and c.execute('SELECT count(*) FROM referral_rewards WHERE referrer=?',(referrer,)).fetchone()[0]>=limit:break
            ready=[r[0] for r in c.execute('SELECT referred FROM referrals WHERE referrer=? AND qualified IS NOT NULL AND consumed=0 ORDER BY qualified LIMIT ?',(referrer,needed))]
            if len(ready)<needed:break
            c.execute('UPDATE users SET credits=credits+? WHERE id=?',(reward,referrer))
            c.executemany('UPDATE referrals SET consumed=1 WHERE referred=?',[(r,) for r in ready])
            c.execute('INSERT INTO referral_rewards(referrer,ts,reward) VALUES(?,?,?)',(referrer,time.time(),f'{reward} credits'));paid+=1
    if paid:
        try:send(referrer,header('REFERRAL REWARD',f'You earned {paid*reward} credit(s).\nBalance: {credit_balance(referrer)}'),[home()])
        except APIError as e:LOG.warning('Referral notice not delivered: %s',e)

def referral_counts(referrer=None):
    where,args=('',()) if referrer is None else (' WHERE referrer=?',(referrer,))
    with conn() as c:
        row=c.execute('SELECT count(*),count(qualified),coalesce(sum(qualified IS NOT NULL AND consumed=0),0) FROM referrals'+where,args).fetchone()
        rewards=c.execute('SELECT count(*) FROM referral_rewards'+where,args).fetchone()[0]
    return row[0],row[1],row[2],rewards

def referral_rule():
    event='joins' if get('ref_trigger')=='join' else 'is granted access (paid)'
    return f'Reward: {get("ref_credits")} credit(s) for every {get("ref_needed")} invited user(s). 1 credit = 1 monitor. An invite counts when the new user {event}.'

def referral_screen(uid):
    if get('ref_enabled')!='1':return send(uid,header('REFERRAL','The referral program is currently off.'),[[button('back','panel')],home()])
    total,qualified,unspent,rewards=referral_counts(uid);link=f'https://t.me/{BOT_USERNAME}?start=ref_{uid}'
    body=f'{esc(get("ref_text"))}\n\n{esc(referral_rule())}'
    if get('ref_bonus')!='0':body+=f'\nNew invited users get {esc(get("ref_bonus"))} of access.'
    if get('ref_max')!='0':body+=f'\nMaximum rewards: {esc(get("ref_max"))}'
    body+=f'\n\nYour link:\n<code>{esc(link)}</code>\n\nInvited: {total} · Counted: {qualified}\nToward next reward: {min(unspent,int(get("ref_needed")))}/{esc(get("ref_needed"))}\nRewards earned: {rewards}\nCredit balance: {credit_label(uid)}'
    return send(uid,header('REFERRAL',body),[[button('open',url='https://t.me/share/url?'+urllib.parse.urlencode({'url':link}),label='Share link')],[button('refresh','ref',label='Refresh'),button('back','panel')],home()])

def referral_admin(uid,notice=''):
    on=get('ref_enabled')=='1';total,qualified,_,rewards=referral_counts()
    body=(notice+'\n\n' if notice else '')+f'Status: {"ON" if on else "OFF"}\nCounts when: {"user joins" if get("ref_trigger")=="join" else "user is granted access"}\n'+'\n'.join(f'{label}: {esc(get(k))}' for k,label in REF_FIELDS.items())+f'\n\nInvited: {total} · Counted: {qualified} · Rewards paid: {rewards}'
    if get('ref_trigger')=='join':body+='\n\n<i>Join counting can be farmed with extra Telegram accounts. A reward limit helps.</i>'
    rows=[[button('resume','arefflip',label='Turn off' if on else 'Turn on'),button('switch','areftrigger',label='Count on: '+('Join' if get('ref_trigger')=='join' else 'Paid'))]]
    keys=list(REF_FIELDS)
    rows+=[[button('settings','arefedit:'+k,label=REF_FIELDS[k]) for k in keys[i:i+2]] for i in range(0,len(keys),2)]
    return send(uid,header('REFERRAL SETTINGS',body),rows+[[button('back','admin')]])

def channels():
    try:
        value=json.loads(get('fj_channels','[]'))
        return [x for x in value if isinstance(x,dict) and all(isinstance(x.get(k),str) for k in ('chat','title','link'))]
    except (ValueError,TypeError):return []

MEMBER_CACHE={}
GATE_ALERT=[0.0]
def is_member(chat,uid):
    cached=MEMBER_CACHE.get((chat,uid))
    if cached and time.monotonic()-cached<60:return True
    try:found=tg('getChatMember',{'chat_id':chat,'user_id':uid})
    except APIError as e:
        LOG.warning('Force join check failed: %s',e)
        # Fails closed. Anything other than an unknown user means the setup needs the admin.
        if not re.search(r'user not found|participant_id_invalid|member not found',str(e),re.I) and time.monotonic()-GATE_ALERT[0]>3600:
            GATE_ALERT[0]=time.monotonic()
            for admin_id in ADMINS:
                try:send_new(admin_id,f'Force Join cannot check <code>{esc(chat)}</code>. Keep the bot as an admin there, or remove the channel in Admin Panel &gt; Force Join.')
                except APIError:pass
        return False
    status=(found or {}).get('status')
    if status in ('creator','administrator','member') or (status=='restricted' and found.get('is_member') is True):
        if len(MEMBER_CACHE)>20000:MEMBER_CACHE.clear()
        MEMBER_CACHE[(chat,uid)]=time.monotonic();return True
    MEMBER_CACHE.pop((chat,uid),None);return False

def missing_channels(uid):
    if get('fj_enabled')!='1' or uid in ADMINS:return []
    return [x for x in channels() if not is_member(x['chat'],uid)]

def join_screen(uid,missing,notice=''):
    rows=[[button('open',url=x['link'],label='Join '+x['title'][:40],style='primary')] for x in missing]
    rows.append([button('verify','fjcheck','success',label='I Joined')])
    return send(uid,header('JOIN REQUIRED',(notice+'\n\n' if notice else '')+esc(get('fj_text'))),rows)

def add_channel(raw):
    parts=raw.split()
    if not 1<=len(parts)<=2:raise ValueError('Send @channelusername, or a -100 ID followed by its invite link.')
    chat=parts[0];link=parts[1] if len(parts)==2 else ''
    m=re.fullmatch(r'(?:https?://)?t\.me/([A-Za-z][A-Za-z0-9_]{3,31})/?',chat)
    if m:chat='@'+m[1]
    if not re.fullmatch(r'@[A-Za-z][A-Za-z0-9_]{3,31}|-100[0-9]{5,20}',chat):raise ValueError('Use @channelusername or a numeric ID starting with -100.')
    if link and not re.fullmatch(r'https://t\.me/[A-Za-z0-9_+/\-]{3,100}',link):raise ValueError('The invite link must start with https://t.me/')
    try:
        info=tg('getChat',{'chat_id':chat});me=tg('getMe')
        mine=tg('getChatMember',{'chat_id':chat,'user_id':me['id']})
    except APIError:raise ValueError('The bot cannot access that chat. Add it there as an admin first.') from None
    if mine.get('status') not in ('administrator','creator'):raise ValueError('Make the bot an admin of that chat first.')
    if info.get('type') not in ('channel','supergroup','group'):raise ValueError('That is not a channel or group.')
    link=link or (f'https://t.me/{info["username"]}' if info.get('username') else info.get('invite_link',''))
    if not link:raise ValueError('This private chat needs an invite link: send the ID, a space, then the link.')
    key=str(info.get('id') or chat);items=[x for x in channels() if x['chat']!=key]
    if len(items)>=5:raise ValueError('You can require at most 5 chats.')
    items.append({'chat':key,'title':str(info.get('title') or chat)[:64],'link':link})
    setval('fj_channels',json.dumps(items));MEMBER_CACHE.clear()

def force_join_admin(uid,notice=''):
    on=get('fj_enabled')=='1';items=channels()
    listed='\n'.join(f'{i+1}. {esc(x["title"])} (<code>{esc(x["chat"])}</code>)' for i,x in enumerate(items)) or 'No chats added.'
    body=(notice+'\n\n' if notice else '')+f'Status: {"ON" if on else "OFF"}\n\n{listed}\n\nMessage: {esc(get("fj_text"))}\n\n<i>The bot must stay an admin in every chat. Admins skip this check.</i>'
    rows=[[button('resume','afjflip',label='Turn off' if on else 'Turn on'),button('add_user','afjadd',label='Add channel')],[button('settings','afjtext',label='Edit message')]]
    rows+=[[button('remove','afjdel:'+x['chat'],'danger',label='Remove '+x['title'][:30])] for x in items]
    return send(uid,header('FORCE JOIN',body),rows+[[button('back','admin')]])

def growth_callback(uid,data):
    if data=='aref':return referral_admin(uid)
    if data=='arefflip':setval('ref_enabled','0' if get('ref_enabled')=='1' else '1');audit(uid,'Toggled referrals');return referral_admin(uid)
    if data=='areftrigger':setval('ref_trigger','paid' if get('ref_trigger')=='join' else 'join');audit(uid,'Changed referral trigger');return referral_admin(uid)
    if data.startswith('arefedit:'):
        k=data.split(':',1)[1]
        if k not in REF_FIELDS:return
        PENDING[uid]=('refedit',k);return send(uid,header(REF_FIELDS[k].upper(),REF_HELP[k]),[[button('back','aref')]])
    if data=='afj':return force_join_admin(uid)
    if data=='afjflip':
        if get('fj_enabled')!='1' and not channels():return force_join_admin(uid,'Add a channel first.')
        setval('fj_enabled','0' if get('fj_enabled')=='1' else '1');MEMBER_CACHE.clear();audit(uid,'Toggled force join');return force_join_admin(uid)
    if data=='afjadd':
        PENDING[uid]=('fjadd','');return send(uid,header('ADD CHANNEL','Make the bot an admin in the chat, then send <code>@channelusername</code>.\nFor a private chat send its ID and invite link:\n<code>-1001234567890 https://t.me/+invite</code>'),[[button('back','afj')]])
    if data=='afjtext':
        PENDING[uid]=('fjtext','');return send(uid,header('JOIN MESSAGE','Send the text shown to users who have not joined (up to 500 characters).'),[[button('back','afj')]])
    if data.startswith('afjdel:'):
        key=data.split(':',1)[1];items=[x for x in channels() if x['chat']!=key]
        setval('fj_channels',json.dumps(items));MEMBER_CACHE.clear()
        if not items:setval('fj_enabled','0')
        audit(uid,'Removed force join chat '+key);return force_join_admin(uid,'Channel removed.')

def growth_input(uid,action,k,text):
    value=text.strip()
    if action=='fjadd':
        try:add_channel(value)
        except ValueError as e:return send(uid,esc(e),[[button('back','afj')]])
        PENDING.pop(uid,None);audit(uid,'Added force join chat');return force_join_admin(uid,'Channel added.')
    if action=='fjtext':
        if not 1<=len(value)<=500:return send(uid,'Text must contain 1–500 characters.',[[button('back','afj')]])
        setval('fj_text',value);PENDING.pop(uid,None);audit(uid,'Edited join message');return force_join_admin(uid,'Message saved.')
    try:
        if k=='ref_text':
            if not 1<=len(value)<=500:raise ValueError('Text must contain 1–500 characters.')
        elif k in ('ref_credits','ref_needed','ref_max'):
            low=0 if k=='ref_max' else 1
            if not re.fullmatch(r'[0-9]{1,4}',value) or not low<=int(value)<=1000:raise ValueError(f'Enter a number from {low} to 1000.')
            value=str(int(value))
        elif not (k=='ref_bonus' and value=='0'):
            value=value.lower();duration_seconds(value)
    except ValueError as e:return send(uid,esc(e),[[button('back','aref')]])
    setval(k,value);PENDING.pop(uid,None);audit(uid,'Edited '+k);return referral_admin(uid,'Saved.')

def callback(uid,data):
    if not access_ok(uid):return
    # Leaving a prompt by button cancels it, so later text is never saved by mistake.
    if data!='abcastconfirm':PENDING.pop(uid,None)
    if data in ('usettings','tz','tzcustom','tfmt') or data.startswith('tzset:'):return settings_callback(uid,data)
    if data in ('home','fjcheck'):return show_home(uid)
    if data=='ref':return referral_screen(uid)
    if data.startswith('ask:'):
        kind=data.split(':')[1]
        if kind not in LABELS:return
        if (kind!='check' and kind not in allowed_kinds(uid)) or (not lookups_ready() and not ACCOUNTS):return session_required(uid)
        PENDING[uid]=('account',kind);return send(uid,header(LABELS[kind].upper(),'Send the Instagram username or profile URL.'+('' if lookups_ready() else '\n\n<i>Only authorized accounts are supported right now.</i>')+('\nDemo account: <code>beax_demo</code>' if DEMO and not has_session() else '')),[home()])
    if data.startswith(('profile:','watchpick:','metrics:','actions:','create:')):
        parts=data.split(':'); action=parts[0]; name=parts[-1]
        if not re.fullmatch(r'[a-z0-9._]{1,30}',name) or not can_view(uid,name):return session_required(uid)
        if action=='profile':return start_watch(uid,'check',name)
        if action=='create' and len(parts)==3:return start_watch(uid,parts[1],name)
        if action=='watchpick':
            kinds=[k for k in ('post','followers','following','health','recovery','ban','unban','verify') if k in allowed_kinds(uid)]
            return send(uid,header('CREATE WATCH',f'Choose a metric for @{esc(name)}.'),[[button(k,'create:'+k+':'+name)] for k in kinds]+[home()])
        if action=='metrics':
            o=observe(name,uid);body=profile_text(name,o)+'\n\n'+'\n'.join(f'{label}: {esc(o.get(k,"Unavailable"))}' for k,label in [('followers_count','Followers'),('follows_count','Following'),('media_count','Posts')])
            return send(uid,header('PROFILE STATS',body),[[button('back','profile:'+name)],home()])
        return send(uid,header('PROFILE ACTIONS',f'@{esc(name)}'),[[button('open',url='https://www.instagram.com/'+name+'/',style='primary')],[button('post','watchpick:'+name,'success',label='Create watch')],[button('list','list:all:0',label='My watches')],[button('back','profile:'+name)],home()])
    if data.startswith('list:'):
        _,k,p=data.split(':');return list_watches(uid,k,int(p))
    if data=='stats':return send(uid,header('LIVE STATS',stats(uid)),[home()])
    if data=='panel':
        u=user(uid);return send(uid,header('MY PANEL',f'User ID: <code>{uid}</code>\nJoined: {stamp(u["joined"])}\nAccess: {access_label(uid,u)}\nCredits: {credit_label(uid)}\n'+stats(uid)),[[button('list','list:all:0',style='primary',label='All Watches'),button('settings','usettings')],[button('messages','alerts',label='Telegram alerts: '+('ON' if u['alerts'] else 'OFF')),button('history','history:0')],[button('add_user','ref',label='Referral')],home()])
    if data=='alerts':
        with conn() as c:c.execute('UPDATE users SET alerts=1-alerts WHERE id=?',(uid,))
        return callback(uid,'panel')
    if data=='discord':
        u=user(uid); configured=bool(discord_hook(uid))
        return send(uid,header('DISCORD ALERTS',f'Personal webhook: {"Configured" if configured else "Not configured"}\nForwarding: {"ON" if u["discord"] and configured else "OFF"}\nOnly your own watch changes are sent. Webhook URLs are never displayed.'),[[button('settings','discordset',label='Set webhook')],[button('discord','discordtoggle',label='Toggle forwarding'),button('remove','discordclear','danger',label='Remove webhook')],home()])
    if data=='discordset':
        PENDING[uid]=('webhook','');return send(uid,header('SET WEBHOOK','Send your Discord webhook in this private chat. Do not post it in a group.'),[home()])
    if data=='discordtoggle' and discord_hook(uid):
        with conn() as c:c.execute('UPDATE users SET discord=1-discord WHERE id=?',(uid,))
        return callback(uid,'discord')
    if data=='discordclear':
        with conn() as c:
            c.execute('UPDATE users SET hook_cipher=NULL,discord=0 WHERE id=?',(uid,))
            c.execute("UPDATE outbox SET failed=1 WHERE owner=? AND channel='discord' AND delivered IS NULL",(uid,))
        return callback(uid,'discord')
    if data=='commands':return send(uid,header('COMMANDS','/start — main menu\n/check username — account lookup\n/chkban and /chkunban — ban and unban watches\n/chkpost username — post watch\n/discord — personal webhook\n/watches — saved watches\n/stats — live stats\n/panel — user settings\n/id — your Telegram ID\n/cancel — cancel input'+ ('\n/admin — control center\n/grant ID 7d — timed access\n/revoke ID — revoke access\n/access ID — access status\n/addcredits ID 5 — give monitor credits\n/addaccount username IG_ID — authorized profile\n/emojiid — capture an emoji ID' if uid in ADMINS else '')+('\n/addadmin ID — add an admin\n/removeadmin ID — remove an added admin' if uid in OWNERS else '')),[home()])
    if data.startswith(('watch:','recheck:','toggle:','deleteask:','delete:','history:')):
        action,idstr=data.split(':');wid=int(idstr);w=watch_row(uid,wid) if wid else None
        if action=='history' and (w or wid==0):
            with conn() as c:rows=c.execute('SELECT * FROM events WHERE owner=?'+(' AND watch=?' if wid else '')+' ORDER BY id DESC LIMIT 15',([uid,wid] if wid else [uid])).fetchall()
            return send(uid,header('EVENT HISTORY','\n\n'.join(f'<i>{stamp(r["ts"])}</i>\n{esc(r["detail"])}' for r in rows) or 'No confirmed changes yet.'),[home()])
        if not w:return send(uid,header('WATCH NOT FOUND','This watch does not belong to you or has been removed.'),[home()])
        if action=='deleteask':return send(uid,header('REMOVE WATCH',f'Remove @{esc(w["username"])} from your saved watches?\nThe credit used for it is not refunded.'),[[button('remove',f'delete:{wid}','danger'),button('back',f'watch:{wid}')]])
        if action=='delete':
            with conn() as c:c.execute('DELETE FROM watches WHERE id=? AND owner=?',(wid,uid))
            return list_watches(uid,'all')
        if action=='toggle':
            if not w['active'] and (not can_view(uid,w['username']) or w['kind'] not in allowed_kinds(uid)):return send(uid,header('UNSUPPORTED WATCH','This watch can no longer run.'),watch_buttons(w))
            with conn() as c:c.execute('UPDATE watches SET active=1-active,candidate=NULL,hits=0 WHERE id=? AND owner=?',(wid,uid))
        o=None
        if action=='recheck':
            if not can_view(uid,w['username']) or w['kind'] not in allowed_kinds(uid):return session_required(uid)
            if (has_session() or not DEMO) and time.time()-w['checked']<60:return send(uid,header('RE-CHECK','Please allow 60 seconds between live checks.'),watch_buttons(w))
            o=observe(w['username'],uid);check_watch(w,o)
        return display_watch(uid,watch_row(uid,wid),o)
    # All remaining actions require an admin ID on every callback.
    if uid not in ADMINS:return
    if data=='admin':return admin(uid)
    if data in ('asess','asessset','asesstest','asessdel','aproxy','aproxyset','aproxydel') or data.startswith('asessrm:'):return credential_callback(uid,data)
    if data.startswith(('aref','afj')):return growth_callback(uid,data)
    if data=='agrants':return send(uid,header('ACCESS GRANTS','/grant &lt;Telegram ID&gt; &lt;30m|12h|7d|4w|forever&gt;\n/revoke &lt;Telegram ID&gt;\n/access &lt;Telegram ID&gt;\nExpired watches pause automatically. Renewals do not restart old watches.'),[[button('users','ausers:0',label='Manage users')],[button('back','admin')]])
    if data=='aprofiles':return send(uid,header('AUTHORIZED ACCOUNTS',f'{len(ACCOUNTS)} configured profiles.\nUse /addaccount &lt;username&gt; &lt;authorized numeric IG ID&gt; in private chat.\nRequires the server Meta access token.\nEgress proxy: {"Configured" if os.getenv("META_EGRESS_PROXY") else "Direct"}'),[[button('back','admin')]])

    if data=='astats':
        with conn() as c:
            queued=c.execute('SELECT count(*) FROM outbox WHERE delivered IS NULL AND failed=0').fetchone()[0];failed=c.execute('SELECT count(*) FROM outbox WHERE failed=1').fetchone()[0]
        return send(uid,header('SYSTEM OVERVIEW',stats(uid,True)+f'\nAlert queue: {queued} pending · {failed} failed\nConfigured profiles: {len(ACCOUNTS)}'),[[button('settings','providerhealth',label='Provider diagnostics')],[button('back','admin')]])
    if data=='providerhealth':
        rows=[]
        for name in list(ACCOUNTS)[:5]:
            o=observe(name);rows.append(f'@{esc(name)}: {esc(o.get("health","UNKNOWN"))}')
        return send(uid,header('PROVIDER DIAGNOSTICS','\n'.join(rows) or 'No configured profiles.'),[[button('back','astats')]])
    if data=='aset':return setting_panel(uid)
    if data=='atheme':return theme_panel(uid)
    if data=='aemoji':return emoji_panel(uid)
    if data=='alabel':
        keys=list(LABELS);return send(uid,header('BUTTON LABELS','Select a button to rename.'),[[button('settings','label:'+k,label=LABELS[k]) for k in keys[i:i+2]] for i in range(0,len(keys),2)]+[[button('back','admin')]])
    if data in ('amaint','areg'):data='flip:'+('maintenance' if data=='amaint' else 'registration')
    if data.startswith('flip:'):
        k=data.split(':')[1]
        if k in TOGGLES:setval(k,'0' if get(k)=='1' else '1');audit(uid,'Toggled '+k)
        return admin(uid) if k in ('maintenance','registration') else setting_panel(uid)
    if data.startswith(('edit:','label:','emoji:')):
        action,k=data.split(':',1)
        if not ((action=='edit' and (k in SETTINGS or k in THEME)) or (action=='label' and k in LABELS) or (action=='emoji' and k in ICONS)):return
        PENDING[uid]=(action,k);return send(uid,header('EDIT '+k.upper(),'Send the new value.'+ (' Use a numeric ID or a custom emoji; /clear removes it, /default restores the BEAX icon.' if action=='emoji' else '')),[[button('back','home')]])
    if data.startswith('ausers:'):
        page=max(0,int(data.split(':')[1]));
        with conn() as c:rows=c.execute('SELECT * FROM users ORDER BY joined DESC LIMIT 8 OFFSET ?',(page*8,)).fetchall()
        kb=[[button('users','au:'+str(r['id']),label=f'{r["id"]} · '+('BLOCKED' if r['blocked'] else 'ACTIVE' if access_ok(r['id'],r) else 'EXPIRED'))] for r in rows];nav=[]
        if page:nav.append(button('back',f'ausers:{page-1}',label='Previous'))
        if len(rows)==8:nav.append(button('resume',f'ausers:{page+1}',label='Next'))
        if nav:kb.append(nav)
        return send(uid,header('USER MANAGEMENT',f'Page {page+1}'),kb+[[button('back','admin')]])
    if data.startswith(('au:','ablock:')):
        action,target=data.split(':');target=int(target);u=user(target)
        if not u:return
        if action=='ablock' and target not in ADMINS:
            with conn() as c:c.execute('UPDATE users SET blocked=1-blocked WHERE id=?',(target,))
            audit(uid,f'Toggled block for {target}');u=user(target)
        return send(uid,header('USER DETAILS',f'ID: <code>{target}</code>\nJoined: {stamp(u["joined"])}\nBlocked: {bool(u["blocked"])}\nAccess: {access_label(target,u)}\nCredits: {credit_label(target)}'),([[button('stop','ablock:'+str(target),'danger' if not u['blocked'] else 'success',label='Unblock' if u['blocked'] else 'Block')]] if target not in ADMINS else [])+[[button('back','ausers:0')]])
    if data=='aaudit':
        with conn() as c:rows=c.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 15').fetchall()
        return send(uid,header('ADMIN AUDIT','\n\n'.join(f'{stamp(r["ts"])} · {r["actor"]}\n{esc(r["detail"])}' for r in rows) or 'No admin actions recorded.'),[[button('back','admin')]])
    if data=='awatches':return send(uid,header('WATCH OVERVIEW',stats(uid,True)+'\n\nIndividual watch details remain private to their owners.'),[[button('back','admin')]])
    if data=='abroadcast':PENDING[uid]=('broadcast','');return send(uid,header('BROADCAST','Send an announcement, then confirm delivery. Only registered, non-blocked users with alerts enabled receive it.'),[home()])
    if data=='abcastconfirm':
        p=PENDING.pop(uid,None)
        if not p or p[0]!='confirmbroadcast':return
        with conn() as c:targets=[r[0] for r in c.execute('SELECT id FROM users WHERE blocked=0 AND alerts=1')]
        def deliver():
            success=0
            for target in targets:
                if not access_ok(target):continue
                try:send(target,header('ANNOUNCEMENT',esc(p[1])));success+=1
                except APIError:pass
                time.sleep(.08)
            audit(uid,f'Broadcast delivered to {success}/{len(targets)}');
            try:send(uid,header('BROADCAST COMPLETE',f'Delivered: {success}/{len(targets)}'),[[button('back','admin')]])
            except APIError:pass
        threading.Thread(target=deliver,daemon=True).start();return send(uid,header('BROADCAST QUEUED',f'{len(targets)} eligible recipients.'),[[button('back','admin')]])
    if DEMO and data=='ademo':return send(uid,header('DEMO SIMULATOR','All values are simulated. Change a state, then use Re-check twice or let scheduled checks run.'),[[button('check','ds:ACTIVE','success',label='Active'),button('stop','ds:UNAVAILABLE','danger',label='Unavailable')],[button('verify','dv',label='Toggle verified'),button('post','dp',label='Add a post')],[button('followers','df',label='Add follower'),button('following','dfl',label='Add following')],[button('back','admin')]])
    if DEMO and (data in ('dv','dp','df','dfl') or data in ('ds:ACTIVE','ds:UNAVAILABLE')):
        if data=='dv':setval('demo_verified','0' if get('demo_verified')=='1' else '1')
        elif data=='dp':setval('demo_posts',int(get('demo_posts','24'))+1)
        elif data=='df':setval('demo_followers',int(get('demo_followers','1200'))+1)
        elif data=='dfl':setval('demo_following',int(get('demo_following','35'))+1)
        else:setval('demo_state',data.split(':')[1])
        audit(uid,'Changed demo state');return callback(uid,'ademo')

BOT_USERNAME=''
LAST_REQUEST={}
def allow_request(uid,gap=1):
    now=time.monotonic()
    if len(LAST_REQUEST)>10000:
        for k,v in list(LAST_REQUEST.items()):
            if now-v>60:LAST_REQUEST.pop(k,None)
        if len(LAST_REQUEST)>10000:LAST_REQUEST.clear()
    if now-LAST_REQUEST.get(uid,-100)<gap:return False
    LAST_REQUEST[uid]=now;return True
WATCH_COMMANDS={'/check':'check','/chkban':'ban','/chkunban':'unban','/chkverify':'verify','/chkpost':'post','/followers':'followers','/following':'following','/health':'health','/recovery':'recovery'}

def incoming(uid,m):
    text=m.get('text',''); parts=text.split(); command=parts[0].split('@')[0].lower() if parts else ''
    if command.startswith('/') and '@' in parts[0] and parts[0].split('@',1)[1].lower()!=BOT_USERNAME.lower():return
    if command=='/addcredits':
        if uid not in ADMINS:return send(uid,'Administrator access required.')
        PENDING.pop(uid,None)
        if len(parts)!=3 or not re.fullmatch(r'[0-9]{1,19}',parts[1]) or not re.fullmatch(r'[+-]?[0-9]{1,5}',parts[2]) or int(parts[2])==0 or int(parts[1])>=2**63:
            return send(uid,'Usage: /addcredits 123456789 5 (use a negative number to take credits away)')
        try:return send(uid,f'Credits for <code>{int(parts[1])}</code>: {add_credits(uid,int(parts[1]),int(parts[2]))}')
        except ValueError as e:return send(uid,esc(e))
    if command in ('/addadmin','/removeadmin'):
        if uid not in ADMINS:return send(uid,'Administrator access required.')
        PENDING.pop(uid,None);return admin_command(uid,command,parts)
    if command in ('/grant','/revoke','/access','/addaccount'):
        if uid not in ADMINS:return send(uid,'Administrator access required.')
        try:
            if command=='/addaccount':
                if DEMO:raise ValueError('Account registration is only available in live mode.')
                if len(parts)!=3:raise ValueError('Usage: /addaccount username numeric_authorized_ig_id')
                name=normalize(parts[1]); ig_id=parts[2]
                if not re.fullmatch(r'[0-9]{1,30}',ig_id):raise ValueError('Use the numeric authorized Instagram account ID, not a session credential.')
                o=PROVIDER.observe(name,ig_id,META_TOKEN,VERSION,graph_request)
                if o.get('health')!='OK':raise ValueError('Could not verify the account with the configured Meta token.')
                with conn() as c:c.execute('INSERT OR REPLACE INTO authorized_profiles VALUES(?,?)',(name,ig_id))
                ACCOUNTS[name]=ig_id;audit(uid,'Registered authorized profile '+name);return send(uid,'Authorized profile added: @'+esc(name))
            if len(parts)!=(3 if command=='/grant' else 2):raise ValueError('Usage: /grant ID 7d, /revoke ID or /access ID')
            if not re.fullmatch(r'[0-9]{1,19}',parts[1]):raise ValueError('Use a numeric Telegram user ID.')
            target=int(parts[1])
            if command=='/grant':
                e=grant(uid,target,parts[2].lower());return send(uid,f'Access granted to {target} until '+(stamp(e) if e else 'unlimited'))
            if command=='/revoke':revoke(uid,target);return send(uid,f'Access revoked for {target}.')
            u=user(target);return send(uid,access_label(target,u) if u else 'User not registered.')
        except (ValueError,OverflowError) as e:return send(uid,esc(str(e)) if not isinstance(e,OverflowError) else 'Invalid user ID.')
    if command in WATCH_COMMANDS:
        PENDING.pop(uid,None);kind=WATCH_COMMANDS[command]
        if len(parts)==1:return callback(uid,'ask:'+kind)
        try:name=normalize(parts[1])
        except ValueError as e:return send(uid,esc(e),[home()])
        return start_watch(uid,kind,name)
    if command=='/discord':return callback(uid,'discord')

    routes={'/start':'home','/cancel':'home','/check':'ask:check','/watches':'list:all:0','/stats':'stats','/panel':'panel','/admin':'admin','/help':'commands'}
    if command=='/id':return send(uid,f'<code>{uid}</code>')
    if command in routes:PENDING.pop(uid,None);return callback(uid,routes[command])
    if command=='/emojiid' and uid in ADMINS:PENDING[uid]=('capture','');return send(uid,header('EMOJI ID EXTRACTOR','Send a message containing custom Telegram emojis.'),[home()])
    p=PENDING.get(uid)
    if not p:return show_home(uid)
    action,k=p
    if action=='webhook':
        try:store_hook(uid,text.strip())
        except (ValueError,TypeError):return send(uid,'Webhook not saved. Check the Discord URL or server encryption configuration.',[home()])
        PENDING.pop(uid,None)
        if m.get('message_id'):
            try:tg('deleteMessage',{'chat_id':uid,'message_id':m['message_id']})
            except APIError:pass
        return callback(uid,'discord')
    if action=='zone':return settings_input(uid,m,action,text)
    if action=='account':
        try:name=normalize(text)
        except ValueError as e:return send(uid,esc(e),[home()])
        PENDING.pop(uid,None);return start_watch(uid,k,name)
    if uid not in ADMINS:PENDING.pop(uid,None);return
    if action in ('session','proxy'):return settings_input(uid,m,action,text)
    if action in ('refedit','fjadd','fjtext'):return growth_input(uid,action,k,text)
    if action in ('emoji','capture'):
        ids=[e['custom_emoji_id'] for e in m.get('entities',[]) if e.get('type')=='custom_emoji' and 'custom_emoji_id' in e]
        if action=='capture':return send(uid,header('EMOJI IDS','\n'.join(f'<code>{esc(i)}</code>' for i in ids) or 'No custom emoji entity found.'),[home()])
        v=ids[0] if ids else text.strip()
        if v=='/clear':v=''
        elif v=='/default':v=EMOJI_THEME.get(k,('',''))[0]
        elif not re.fullmatch(r'[0-9]{1,24}',v):return send(uid,'Send one custom emoji or numeric ID.',[home()])
        setval('emoji:'+k,v);audit(uid,'Edited emoji '+k);PENDING.pop(uid,None);return emoji_panel(uid)
    if action=='edit':
        v=text.strip()
        if k in SETTINGS:
            lo,hi=SETTINGS[k]
            if not v.isdigit() or not lo<=int(v)<=hi:return send(uid,f'Enter a number from {lo} to {hi}.',[home()])
        elif not v or len(v)>THEME[k] or (k=='accent' and not re.fullmatch(r'#[0-9a-fA-F]{6}',v)):return send(uid,'Invalid value. Accent must be #RRGGBB; text must fit the field.',[home()])
        setval(k,v);audit(uid,'Edited '+k);PENDING.pop(uid,None);return setting_panel(uid) if k in SETTINGS else theme_panel(uid)
    if action=='label':
        if not 1<=len(text.strip())<=32:return send(uid,'Label must contain 1–32 characters.',[home()])
        setval('label:'+k,text.strip());audit(uid,'Edited label '+k);PENDING.pop(uid,None);return theme_panel(uid)
    if action=='broadcast':
        if not 1<=len(text)<=2000:return send(uid,'Announcement must contain 1–2000 characters.',[home()])
        PENDING[uid]=('confirmbroadcast',text);return send(uid,header('CONFIRM BROADCAST',esc(text)),[[button('broadcast','abcastconfirm','success',label='Confirm send')],home()])

def handle(update):
    tokens=None
    q=update.get('callback_query')
    if q:
        m=q.get('message') or {};sender=q.get('from',{}).get('id')
        view={'chat':m.get('chat',{}).get('id'),'message_id':m.get('message_id'),'photo':'photo' in m,'used':False} if m.get('message_id') else None
    else:sender=update.get('message',{}).get('from',{}).get('id');view=None
    tokens=(VIEWER.set(sender),VIEW.set(view))
    try:return route_update(update)
    finally:VIEWER.reset(tokens[0]);VIEW.reset(tokens[1])

def route_update(update):
    q=update.get('callback_query');m=q.get('message',{}) if q else update.get('message',{})
    if q:
        try:tg('answerCallbackQuery',{'callback_query_id':q['id']})
        except APIError:pass
    uid=(q or m).get('from',{}).get('id')
    if not uid or (q or m).get('from',{}).get('is_bot'):return
    if not allow_request(uid,0.3 if q else 1):return
    chat=m.get('chat',{});private=chat.get('type')=='private'
    if not private:
        if q or chat.get('type') not in ('group','supergroup'):return
        parts=m.get('text','').split()
        if not parts:return
        if BOT_USERNAME and parts[0].lower()=='@'+BOT_USERNAME.lower():parts=parts[1:]
        if not parts:return
        command=parts[0].split('@')[0].lower()
        if '@' in parts[0] and parts[0].split('@',1)[1].lower()!=BOT_USERNAME.lower():return
        if command not in WATCH_COMMANDS and command not in ('/stats','/watches','/panel','/help','/grant','/revoke','/access'):return
        if command in ('/grant','/revoke','/access') and uid not in ADMINS:return
        # Do not enroll group users or publish private monitoring results in shared chats.
        if not access_ok(uid) or (get('maintenance')=='1' and uid not in ADMINS) or missing_channels(uid):return
        try:
            incoming(uid,{**m,'text':' '.join(parts)})
            tg('sendMessage',{'chat_id':chat['id'],'text':'BEAX: response sent in private chat.'})
        except APIError:
            tg('sendMessage',{'chat_id':chat['id'],'text':'BEAX: open the bot in private and send /start first.'})
        return
    text='' if q else m.get('text','').strip()
    words=text.split()
    if len(words)==2 and words[0].split('@')[0].lower()=='/start':record_referral(uid,words[1])
    if text!='/id':
        missing=missing_channels(uid)
        if missing:
            PENDING.pop(uid,None)
            return join_screen(uid,missing,'You have not joined every chat yet.' if q and q.get('data')=='fjcheck' else '')
    if text!='/id':complete_join(uid)
    if not admit(uid):
        if not q and m.get('text','').strip()=='/id':return send(uid,f'<code>{uid}</code>')
        return send(uid,header('ACCESS RESTRICTED','Registration is closed or your access has been disabled.'))
    remember_username(uid,(q or m).get('from',{}))
    if get('maintenance')=='1' and uid not in ADMINS:return send(uid,header('MAINTENANCE','The service is temporarily paused.'))
    if q:callback(uid,q.get('data',''))
    else:incoming(uid,m)

def retry_delay(error,default=5):
    m=re.search(r'retry after (\d+)',str(error),re.I)
    return int(m[1])+1 if m else default

def required_call(method,payload=None):
    while True:
        try:return tg(method,payload)
        except APIError as e:
            if re.search(r': (401|404) ',str(e)):
                raise SystemExit(f'Telegram rejected the bot token ({e}). Get a valid token from @BotFather and set BOT_TOKEN.') from None
            delay=retry_delay(e);LOG.warning('%s; retrying in %ss',e,delay);time.sleep(delay)

def optional_call(method,payload):
    try:tg(method,payload)
    except APIError as e:LOG.warning('Optional startup step skipped: %s',e)

def log_failure(where,error):
    # Exception text can hold user input or secrets, so only APIError text is printed.
    detail=str(error) if isinstance(error,APIError) else type(error).__name__
    trail=' > '.join(f'{f.name}:{f.lineno}' for f in traceback.extract_tb(error.__traceback__))
    LOG.error('%s failed: %s [%s]',where,detail,trail)

def main():
    global BOT_USERNAME
    if not TOKEN or not ADMINS:raise SystemExit('Set BOT_TOKEN and ADMIN_IDS in .env before running.')
    if not DEMO and META_TOKEN and (not all(re.fullmatch(r'[a-z0-9._]{1,30}',k) and v.isdigit() for k,v in ACCOUNTS.items()) or not re.fullmatch(r'v\d+\.\d+',VERSION)):raise SystemExit('Check META_API_VERSION and AUTHORIZED_ACCOUNTS.')
    init();BOT_USERNAME=required_call('getMe')['username'];LOG.info('Connected to Telegram as @%s',BOT_USERNAME)
    required_call('deleteWebhook',{'drop_pending_updates':False});optional_call('setMyName',{'name':get('brand')});optional_call('setMyCommands',{'commands':[{'command':c,'description':d} for c,d in [('start','Main menu'),('check','Check account'),('chkban','Ban watch'),('chkunban','Unban watch'),('chkpost','Post watch'),('discord','Personal Discord alerts'),('watches','My watches'),('stats','Live stats'),('panel','My panel'),('id','My Telegram ID'),('cancel','Cancel')]]})
    threading.Thread(target=scheduler,daemon=True).start();offset=0;LOG.info('BEAX started in %s mode','demo' if DEMO else 'live')
    if not DEMO:LOG.info('Instagram lookups: %s','logged out first, admin session as backup' if IG_MODE=='public' else 'admin session only')
    while True:
        try:
            # request timeout is 15 seconds; long poll waits at most 10.
            for u in tg('getUpdates',{'offset':offset,'timeout':10,'allowed_updates':['message','callback_query']}) or []:
                offset=u['update_id']+1
                LOG.info('Update %s received',offset-1)
                try:handle(u)
                except Exception as e:log_failure('Update handler',e)
        except APIError as e:
            delay=retry_delay(e);LOG.warning('Polling failed: %s; retrying in %ss',e,delay)
            if ': 409 ' in str(e):
                if 'webhook' in str(e).lower():optional_call('deleteWebhook',{'drop_pending_updates':False})
                else:LOG.warning('Another process is polling this bot token. Stop the other copy or revoke the token in @BotFather.')
            time.sleep(delay)
# Lightweight web server for hosting-platform liveness checks.
app = Flask(__name__)

@app.route("/")
def web_home():
    return "BEAX Monitoring bot | Web server online", 200

@app.route("/health")
def health():
    return "OK", 200

def run():
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "10000")), use_reloader=False)

def keep_alive():
    server = threading.Thread(target=run, daemon=True, name="beax-web")
    server.start()
    return server

if __name__=='__main__':
    keep_alive()
    main()
