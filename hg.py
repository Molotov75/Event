# BEAX Monitoring — standalone v1.4 build
# Python 3.10+; install: python -m pip install -r requirements.txt
# Run: python hg.py
# Starts in DEMO mode unless DEMO_MODE=0 and Meta settings are supplied.
# Fresh registration is closed; owner can grant access using /grant.
# Runtime SQLite database and webhook encryption key are generated locally.
import os, json, time, re, sqlite3, html, logging, threading, urllib.request, urllib.parse, urllib.error, io
import http.client, traceback
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from pathlib import Path
from flask import Flask
"""Authorized Meta Graph profile provider. No private endpoints or user sessions."""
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
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageColor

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
DEMO=os.getenv('DEMO_MODE','1')=='1'; META_TOKEN=os.getenv('META_TOKEN',''); VERSION=os.getenv('META_API_VERSION','v27.0')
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

for slot, source in [('followers','users'),('following','panel'),('health','post'),('recovery','refresh')]:
    EMOJI_THEME[slot]=EMOJI_THEME[source]; DEFAULTS['emoji:'+slot]=EMOJI_THEME[source][0]
PROVIDER=GraphProvider()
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
        c.execute('CREATE TABLE IF NOT EXISTS authorized_profiles(username TEXT PRIMARY KEY, ig_id TEXT NOT NULL)')
        c.execute('CREATE INDEX IF NOT EXISTS users_expiry ON users(expires,blocked)')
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
def stamp(t=None): return datetime.fromtimestamp(time.time() if t is None else t,timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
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
    if not DEMO:
        rows[1]=[button('recovery','ask:recovery','success'),button('health','ask:health','danger')]
        rows[2]=[button('followers','ask:followers'),button('post','ask:post')]
        rows[3]=[button('following','ask:following'),button('list','list:all:0')]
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

def send(uid,text,rows=None,photo=None):
    p={'chat_id':uid,'parse_mode':'HTML','reply_markup':{'inline_keyboard':rows or []}}
    p['caption' if photo else 'text']=text
    if not photo: p['link_preview_options']={'is_disabled':True}
    try: return tg('sendPhoto' if photo else 'sendMessage',p,photo)
    except APIError as e:
        # Custom icons are optional; retry without them only for a rejected request.
        if '400' not in str(e) or ('<tg-emoji ' not in text and not any('icon_custom_emoji_id' in b for row in (rows or []) for b in row)): raise
        fallback={get('emoji:'+k): alt for k,alt in ICONS.items() if get('emoji:'+k)}
        p['reply_markup']={'inline_keyboard':[[dict(b) for b in row] for row in (rows or [])]}
        for row in p['reply_markup']['inline_keyboard']:
            for b in row:
                eid=b.pop('icon_custom_emoji_id',None)
                if eid: b['text']=(fallback.get(eid,'')+' '+b['text']).strip()
        p['caption' if photo else 'text']=re.sub(r'<tg-emoji emoji-id="[0-9]+">(.*?)</tg-emoji>',r'\1',text)
        return tg('sendPhoto' if photo else 'sendMessage',p,photo)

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

def observe(username):
    if username not in ACCOUNTS: return error_result('NOT_AUTHORIZED','Account is not authorized in this installation.')
    if DEMO:
        state=get('demo_state','ACTIVE'); common={'state':state,'health':'OK' if state=='ACTIVE' else 'PROVIDER_ERROR','observed_at':time.time(),'demo':True}
        return {**common,'username':username,'name':'BEAX Demo','followers_count':int(get('demo_followers','1200')),'follows_count':int(get('demo_following','35')),'media_count':int(get('demo_posts','24')),'verified':get('demo_verified','0')=='1'} if state=='ACTIVE' else {**common,'reason':'Simulated provider state'}
    return PROVIDER.observe(username,ACCOUNTS[username],META_TOKEN,VERSION,graph_request)

def metric(kind,o):
    if kind in ('ban','unban'): return o['state'] if o['state'] in ('ACTIVE','UNAVAILABLE') else None
    if kind in ('health','recovery'):
        health=o.get('health')
        return ('OK' if health=='OK' else 'ERROR') if health and health not in ('NOT_AUTHORIZED','CONFIG_ERROR') else None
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

def profile_card(username,o):
    W,H=1000,600
    img=Image.new('RGB',(W,H),'#090F1B'); d=ImageDraw.Draw(img)
    def font(n,b=False):
        for p in (ROOT/'fonts'/('bold.ttf' if b else 'regular.ttf'),Path('/usr/share/fonts/truetype/dejavu')/('DejaVuSans-Bold.ttf' if b else 'DejaVuSans.ttf'),Path('C:/Windows/Fonts')/('arialbd.ttf' if b else 'arial.ttf')):
            try:return ImageFont.truetype(str(p),n)
            except OSError: pass
        return ImageFont.load_default(size=n)
    def text(x,y,s,n=24,fill='#F2F5FA',b=False,anchor='lt',max_width=None):
        s=str(s); f=font(n,b)
        if max_width:
            while n>17 and d.textlength(s,font=f)>max_width: n-=1; f=font(n,b)
            if d.textlength(s,font=f)>max_width:
                while s and d.textlength(s+'…',font=f)>max_width: s=s[:-1]
                s+='…'
        d.text((x,y),s,font=f,fill=fill,anchor=anchor)
    try: accent=ImageColor.getrgb(get('accent'))
    except ValueError: accent=(38,205,187)
    # Quiet gradient within a single, rounded card.
    for y in range(H):
        t=y/(H-1); d.line((0,y,W,y),fill=(int(12+5*t),int(20+9*t),int(34+10*t)))
    d.rounded_rectangle((24,24,976,576),radius=32,fill='#111C2B',outline='#2A394A',width=2)
    d.rounded_rectangle((48,48,54,88),radius=3,fill=accent)
    text(68,50,get('brand'),25,b=True,max_width=650)
    text(950,53,'DEMO DATA' if o.get('demo') or DEMO else 'INSTAGRAM',18,'#9BACBE',True,'rt')
    d.line((48,105,952,105),fill='#29384A',width=2)
    d.ellipse((54,130,250,326),fill=accent)
    d.ellipse((60,136,244,320),fill='#0D1522')
    avatar=fetch_avatar(o.get('profile_picture_url')) if o.get('profile_picture_url') else None
    if avatar is not None:
        mask=Image.new('L',(180,180)); ImageDraw.Draw(mask).ellipse((0,0,179,179),fill=255)
        img.paste(avatar,(62,138),mask)
    else:
        d.ellipse((111,169,193,251),fill='#20384B'); d.ellipse((91,251,213,309),fill='#20384B')
        text(152,209,(username[:1] or '?').upper(),38,accent,True,'mm')
    text(280,138,'@'+username,44,b=True,max_width=655)
    text(282,198,o.get('name') or 'Instagram profile',25,'#B0BFD0',max_width=650)
    state=o.get('state','UNKNOWN'); status={'ACTIVE':('PROFILE REACHABLE','#4EE2A1'),'UNAVAILABLE':('UNAVAILABLE','#F0B76B'),'UNKNOWN':('STATUS UNKNOWN','#F0B76B')}.get(state,('STATUS UNKNOWN','#F0B76B'))
    d.rounded_rectangle((280,239,595,288),radius=24,fill='#182B39'); d.ellipse((297,254,315,272),fill=status[1]); text(329,255,status[0],19,status[1],True)
    if o.get('verified') is True:
        text(618,253,'✓ Verified',21,'#72B9FF',True)
    text(282,303,'Profile photo' if avatar is not None else 'Profile photo unavailable · placeholder',17,'#9BACBE')
    for i,(key,label) in enumerate([('followers_count','FOLLOWERS'),('follows_count','FOLLOWING'),('media_count','POSTS')]):
        x=48+i*306; d.rounded_rectangle((x,354,x+292,477),radius=18,fill='#0C1523',outline='#27394B',width=2)
        v=o.get(key); text(x+146,379,f'{v:,}' if type(v) is int and v>=0 else '—',40,b=True,anchor='mt',max_width=260); text(x+146,438,label,19,'#A6B8CA',True,'mt')
    d.line((48,505,952,505),fill='#29384A',width=2)
    text(48,528,'LAST CHECK  ·  '+stamp(o.get('observed_at')),18,'#9BACBE',max_width=660)
    text(952,528,'BEAX / PROFILE',18,accent,True,'rt')
    buf=io.BytesIO(); img.save(buf,format='PNG'); return buf.getvalue()

def profile_text(username,o):
    verified=o.get('verified'); v='Unavailable from provider' if verified is None else str(verified)
    return f'{emoji_html("status" if o["state"]=="ACTIVE" else "ban" if o["state"]=="UNAVAILABLE" else "activity")} <b>{esc(o["state"])}</b> · @{esc(username)}\nVerified: {esc(v)}\n{esc(o.get("reason",o.get("name","")))}\n<i>{stamp(o.get("observed_at"))}</i>'+ ('\n<b>SIMULATED DATA</b>' if DEMO else '')

def watch_row(uid,wid):
    with conn() as c:return c.execute('SELECT * FROM watches WHERE id=? AND owner=?',(wid,uid)).fetchone()

def watch_buttons(w):
    return [[button('open',url='https://www.instagram.com/'+w['username']+'/',style='primary')],[button('refresh',f'recheck:{w["id"]}'),button('stop' if w['active'] else 'resume',f'toggle:{w["id"]}','danger' if w['active'] else 'success')],[button('history',f'history:{w["id"]}'),button('remove',f'deleteask:{w["id"]}')],home()]

def display_watch(uid,w,o=None):
    if w['username'] not in ACCOUNTS:return send(uid,header('ACCOUNT NOT AUTHORIZED','This profile is no longer configured.'),watch_buttons(w))
    o=o or (json.loads(w['observation']) if w['observation'] else observe(w['username'])); body=profile_text(w['username'],o)+f'\n\n<b>{"Watching" if w["active"] else "Paused"}</b> · {esc(w["kind"].upper())}\nStarted: {stamp(w["started"])}\nLast checked: {stamp(w["checked"]) if w["checked"] else "Not yet"}\n<i>Alerts require confirmed observations.</i>'
    send(uid,header('WATCH DETAILS',body),watch_buttons(w),profile_card(w['username'],o) if get('cards')=='1' else None)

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
    hook=os.getenv('DISCORD_WEBHOOK','') if uid in ADMINS else ''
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
    if u['discord'] and (u['hook_cipher'] or (uid in ADMINS and valid_hook(os.getenv('DISCORD_WEBHOOK','')))):channels.append('discord')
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
    o=o or observe(w['username']); value=metric(w['kind'],o); sample=o.get('observed_at',time.time())
    with conn() as c:
        cur=c.execute('SELECT * FROM watches WHERE id=? AND active=1',(w['id'],)).fetchone()
        if not cur or not access_ok(cur['owner'],c.execute('SELECT * FROM users WHERE id=?',(cur['owner'],)).fetchone()):return
        if not DEMO and sample<=cur['sample_at']:
            c.execute('UPDATE watches SET checked=? WHERE id=?',(time.time(),w['id']));return
        base,cand,hits,change=transition(cur['kind'],cur['baseline'],cur['candidate'],cur['hits'],value,int(get('confirmations')))
        c.execute('UPDATE watches SET baseline=?,candidate=?,hits=?,checked=?,observation=?,sample_at=? WHERE id=?',(base,cand,hits,time.time(),json.dumps(o),sample,w['id']))
        if change:
            detail=f'@{w["username"]}: {change}'+(' [DEMO]' if DEMO else '')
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
                    if w['username'] not in ACCOUNTS or (not DEMO and w['kind'] not in LIVE_KINDS):continue
                    if w['username'] not in cache:cache[w['username']]=observe(w['username'])
                    check_watch(w,cache[w['username']])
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
    return expires

def revoke(actor,target):
    if actor not in ADMINS or target in ADMINS:raise ValueError('Cannot change this user.')
    with conn() as c:
        c.execute('UPDATE users SET blocked=1,expires=? WHERE id=?',(time.time(),target))
        c.execute('UPDATE watches SET active=0 WHERE owner=?',(target,))
        c.execute('UPDATE outbox SET failed=1 WHERE owner=? AND delivered IS NULL',(target,))
    audit(actor,f'Revoked access from {target}')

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
    send(uid,header('ADMIN CONTROL CENTER',f'Provider: {"DEMO" if DEMO else "META"}\nMaintenance: {get("maintenance")} · Registration: {get("registration")}'),rows+[home()])

def stats(uid,all_users=False):
    where='' if all_users else ' WHERE owner=?'; args=[] if all_users else [uid]
    with conn() as c:
        total=c.execute('SELECT count(*) FROM watches'+where,args).fetchone()[0]
        active=c.execute('SELECT count(*) FROM watches'+where+(' AND ' if where else ' WHERE ')+'active=1',args).fetchone()[0]
        events=c.execute('SELECT count(*) FROM events'+where,args).fetchone()[0]
        users=c.execute('SELECT count(*) FROM users').fetchone()[0]
    return f'<b>{total}</b> saved watches\n<b>{active}</b> running · <b>{total-active}</b> paused\n<b>{events}</b> recorded changes\nCheck interval: {get("interval")}s'+(f'\nRegistered users: {users}' if all_users else '')

def start_watch(uid,kind,name):
    if not access_ok(uid):return
    if name not in ACCOUNTS:return send(uid,header('ACCOUNT NOT AUTHORIZED','Only accounts configured by the administrator can be checked.'),[home()])
    if kind!='check' and kind not in (DEMO_KINDS if DEMO else LIVE_KINDS):return send(uid,header('UNSUPPORTED WATCH','This provider cannot establish bans, unbans or verification badge status. Use API health or recovery watches instead.'),[home()])
    o=observe(name)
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
        else:
            v=metric(kind,o);wid=c.execute('INSERT INTO watches(owner,username,kind,baseline,started,checked,observation,sample_at) VALUES(?,?,?,?,?,?,?,?)',(uid,name,kind,json.dumps(v) if v is not None else None,time.time(),time.time(),json.dumps(o),o.get('observed_at',0))).lastrowid
    if wid is None:return send(uid,header('WATCH LIMIT','Remove a saved watch before creating another.'),[home()])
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

def callback(uid,data):
    if not access_ok(uid):return
    if data=='home':PENDING.pop(uid,None);return show_home(uid)
    if data.startswith('ask:'):
        kind=data.split(':')[1]
        if kind!='check' and kind not in (DEMO_KINDS if DEMO else LIVE_KINDS):return send(uid,header('UNSUPPORTED WATCH','This watch is not supported by the active provider.'),[home()])
        PENDING[uid]=('account',kind);return send(uid,header(LABELS[kind].upper(),'Send the Instagram username or profile URL.\n\n<i>Only authorized accounts are supported.</i>'+ ('\nDemo account: <code>beax_demo</code>' if DEMO else '')),[home()])
    if data.startswith(('profile:','watchpick:','metrics:','actions:','create:')):
        parts=data.split(':'); action=parts[0]; name=parts[-1]
        if name not in ACCOUNTS:return send(uid,header('ACCOUNT NOT AUTHORIZED','Account is not configured.'),[home()])
        if action=='profile':return start_watch(uid,'check',name)
        if action=='create' and len(parts)==3:return start_watch(uid,parts[1],name)
        if action=='watchpick':
            kinds=['post','followers','following','health','recovery']+(['ban','unban','verify'] if DEMO else [])
            return send(uid,header('CREATE WATCH',f'Choose a metric for @{esc(name)}.'),[[button(k,'create:'+k+':'+name)] for k in kinds]+[home()])
        if action=='metrics':
            o=observe(name);body=profile_text(name,o)+'\n\n'+'\n'.join(f'{label}: {esc(o.get(k,"Unavailable"))}' for k,label in [('followers_count','Followers'),('follows_count','Following'),('media_count','Posts')])
            return send(uid,header('PROFILE STATS',body),[[button('back','profile:'+name)],home()])
        return send(uid,header('PROFILE ACTIONS',f'@{esc(name)}'),[[button('open',url='https://www.instagram.com/'+name+'/',style='primary')],[button('post','watchpick:'+name,'success',label='Create watch')],[button('list','list:all:0',label='My watches')],[button('back','profile:'+name)],home()])
    if data.startswith('list:'):
        _,k,p=data.split(':');return list_watches(uid,k,int(p))
    if data=='stats':return send(uid,header('LIVE STATS',stats(uid)),[home()])
    if data=='panel':
        u=user(uid);return send(uid,header('MY PANEL',f'User ID: <code>{uid}</code>\nJoined: {stamp(u["joined"])}\nAccess: {access_label(uid,u)}\n'+stats(uid)),[[button('list','list:all:0',style='primary',label='All Watches')],[button('messages','alerts',label='Telegram alerts: '+('ON' if u['alerts'] else 'OFF')),button('history','history:0')],home()])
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
    if data=='commands':return send(uid,header('COMMANDS','/start — main menu\n/check username — account lookup\n/chkban and /chkunban — demo only\n/chkpost username — post watch\n/discord — personal webhook\n/watches — saved watches\n/stats — live stats\n/panel — user settings\n/id — your Telegram ID\n/cancel — cancel input'+ ('\n/admin — control center\n/grant ID 7d — timed access\n/revoke ID — revoke access\n/access ID — access status\n/addaccount username IG_ID — authorized profile\n/emojiid — capture an emoji ID' if uid in ADMINS else '')),[home()])
    if data.startswith(('watch:','recheck:','toggle:','deleteask:','delete:','history:')):
        action,idstr=data.split(':');wid=int(idstr);w=watch_row(uid,wid) if wid else None
        if action=='history' and (w or wid==0):
            with conn() as c:rows=c.execute('SELECT * FROM events WHERE owner=?'+(' AND watch=?' if wid else '')+' ORDER BY id DESC LIMIT 15',([uid,wid] if wid else [uid])).fetchall()
            return send(uid,header('EVENT HISTORY','\n\n'.join(f'<i>{stamp(r["ts"])}</i>\n{esc(r["detail"])}' for r in rows) or 'No confirmed changes yet.'),[home()])
        if not w:return send(uid,header('WATCH NOT FOUND','This watch does not belong to you or has been removed.'),[home()])
        if action=='deleteask':return send(uid,header('REMOVE WATCH',f'Remove @{esc(w["username"])} from your saved watches?'),[[button('remove',f'delete:{wid}','danger'),button('back',f'watch:{wid}')]])
        if action=='delete':
            with conn() as c:c.execute('DELETE FROM watches WHERE id=? AND owner=?',(wid,uid))
            return list_watches(uid,'all')
        if action=='toggle':
            if not w['active'] and (w['username'] not in ACCOUNTS or (not DEMO and w['kind'] not in LIVE_KINDS)):return send(uid,header('UNSUPPORTED WATCH','This watch can no longer run.'),watch_buttons(w))
            with conn() as c:c.execute('UPDATE watches SET active=1-active,candidate=NULL,hits=0 WHERE id=? AND owner=?',(wid,uid))
        o=None
        if action=='recheck':
            if not DEMO and w['kind'] not in LIVE_KINDS:return send(uid,header('UNSUPPORTED WATCH','This old watch cannot be checked by the active provider.'),watch_buttons(w))
            if not DEMO and time.time()-w['checked']<60:return send(uid,header('RE-CHECK','Please allow 60 seconds between live checks.'),watch_buttons(w))
            if w['username'] not in ACCOUNTS:return send(uid,header('ACCOUNT NOT AUTHORIZED','This profile is no longer configured.'),watch_buttons(w))
            o=observe(w['username']);check_watch(w,o)
        return display_watch(uid,watch_row(uid,wid),o)
    # All remaining actions require an admin ID on every callback.
    if uid not in ADMINS:return
    if data=='admin':return admin(uid)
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
        return send(uid,header('USER DETAILS',f'ID: <code>{target}</code>\nJoined: {stamp(u["joined"])}\nBlocked: {bool(u["blocked"])}\nAccess: {access_label(target,u)}'),([[button('stop','ablock:'+str(target),'danger' if not u['blocked'] else 'success',label='Unblock' if u['blocked'] else 'Block')]] if target not in ADMINS else [])+[[button('back','ausers:0')]])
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
def allow_request(uid):
    now=time.monotonic()
    if len(LAST_REQUEST)>10000:
        for k,v in list(LAST_REQUEST.items()):
            if now-v>60:LAST_REQUEST.pop(k,None)
        if len(LAST_REQUEST)>10000:LAST_REQUEST.clear()
    if now-LAST_REQUEST.get(uid,-100)<1:return False
    LAST_REQUEST[uid]=now;return True
WATCH_COMMANDS={'/check':'check','/chkban':'ban','/chkunban':'unban','/chkverify':'verify','/chkpost':'post','/followers':'followers','/following':'following','/health':'health','/recovery':'recovery'}

def incoming(uid,m):
    text=m.get('text',''); parts=text.split(); command=parts[0].split('@')[0].lower() if parts else ''
    if parts and '@' in parts[0] and parts[0].split('@',1)[1].lower()!=BOT_USERNAME.lower():return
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
    if action=='account':
        try:name=normalize(text)
        except ValueError as e:return send(uid,esc(e),[home()])
        PENDING.pop(uid,None);return start_watch(uid,k,name)
    if uid not in ADMINS:PENDING.pop(uid,None);return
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
    q=update.get('callback_query');m=q.get('message',{}) if q else update.get('message',{})
    if q:
        try:tg('answerCallbackQuery',{'callback_query_id':q['id']})
        except APIError:pass
    uid=(q or m).get('from',{}).get('id')
    if not uid or (q or m).get('from',{}).get('is_bot'):return
    if not allow_request(uid):return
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
        if not access_ok(uid) or (get('maintenance')=='1' and uid not in ADMINS):return
        try:
            incoming(uid,{**m,'text':' '.join(parts)})
            tg('sendMessage',{'chat_id':chat['id'],'text':'BEAX: response sent in private chat.'})
        except APIError:
            tg('sendMessage',{'chat_id':chat['id'],'text':'BEAX: open the bot in private and send /start first.'})
        return
    if not admit(uid):
        if not q and m.get('text','').strip()=='/id':return send(uid,f'<code>{uid}</code>')
        return send(uid,header('ACCESS RESTRICTED','Registration is closed or your access has been disabled.'))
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
    if not DEMO and (not META_TOKEN or not all(re.fullmatch(r'[a-z0-9._]{1,30}',k) and v.isdigit() for k,v in ACCOUNTS.items()) or not re.fullmatch(r'v\d+\.\d+',VERSION)):raise SystemExit('Live mode requires META_TOKEN, META_API_VERSION and AUTHORIZED_ACCOUNTS.')
    init();BOT_USERNAME=required_call('getMe')['username'];LOG.info('Connected to Telegram as @%s',BOT_USERNAME)
    required_call('deleteWebhook',{'drop_pending_updates':False});optional_call('setMyName',{'name':get('brand')});optional_call('setMyCommands',{'commands':[{'command':c,'description':d} for c,d in [('start','Main menu'),('check','Check account'),('chkban','Ban watch (demo only)'),('chkunban','Unban watch (demo only)'),('chkpost','Post watch'),('discord','Personal Discord alerts'),('watches','My watches'),('stats','Live stats'),('panel','My panel'),('id','My Telegram ID'),('cancel','Cancel')]]})
    threading.Thread(target=scheduler,daemon=True).start();offset=0;LOG.info('BEAX started in %s mode','demo' if DEMO else 'live')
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
