"""Premium League — standalone Telegram referral giveaway bot.
Python 3.10+; install: pip install 'Pillow>=10.1,<13' 'Flask>=3.1,<4' 'waitress>=3.0.2,<4'
Private copy: embedded bot token and owner ID. Do not commit or share publicly. Environment variables can override both.
OWNER_ID defaults to the configured owner; override via environment if needed.
Start: python premium_league.py | Health check: /health
Optional DB_PATH=/var/data/giveaway.sqlite3 with a persistent Render disk.
Use a single instance; free hosting may sleep and lose local SQLite data.
"""
from pathlib import Path


# DATABASE
import sqlite3, secrets, time

DURATION = 7 * 24 * 3600

class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS channels(id TEXT PRIMARY KEY,title TEXT NOT NULL,url TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,start INTEGER NOT NULL,end INTEGER NOT NULL,closed INTEGER NOT NULL DEFAULT 0,winner TEXT,owner_sent INTEGER NOT NULL DEFAULT 0,winner_sent INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS players(event INTEGER NOT NULL,uid INTEGER NOT NULL,code TEXT NOT NULL UNIQUE,alias TEXT NOT NULL,referrer TEXT,registered INTEGER NOT NULL,verified INTEGER,score INTEGER NOT NULL DEFAULT 0,score_at INTEGER,PRIMARY KEY(event,uid),FOREIGN KEY(event) REFERENCES events(id));
        ''')
    def current(self):
        return self.db.execute('SELECT * FROM events ORDER BY id DESC LIMIT 1').fetchone()
    def active(self, now=None):
        e=self.current(); now=int(time.time()) if now is None else now
        return e if e and not e['closed'] and e['start'] <= now < e['end'] else None
    def start(self, now=None):
        now=int(time.time()) if now is None else now
        with self.db:
            previous=self.current()
            if previous and (not previous['closed'] or not previous['owner_sent'] or (previous['winner'] and not previous['winner_sent'])): return None
            return self.db.execute('INSERT INTO events(start,end) VALUES(?,?)',(now,now+DURATION)).lastrowid
    def channels(self): return self.db.execute('SELECT * FROM channels ORDER BY title').fetchall()
    def add_channel(self, cid,title,url):
        if self.active(): return False
        with self.db: self.db.execute('INSERT OR REPLACE INTO channels VALUES(?,?,?)',(str(cid),title,url))
        return True
    def remove_channel(self,cid):
        if self.active(): return False
        with self.db: self.db.execute('DELETE FROM channels WHERE id=?',(str(cid),))
        return True
    def player(self,event,uid): return self.db.execute('SELECT * FROM players WHERE event=? AND uid=?',(event,uid)).fetchone()
    def by_code(self,event,code): return self.db.execute('SELECT * FROM players WHERE event=? AND code=?',(event,code)).fetchone()
    def register(self,uid,ref=None,now=None):
        now=int(time.time()) if now is None else now
        with self.db:
            e=self.active(now)
            if not e: return None
            p=self.player(e['id'],uid)
            if p: return p
            r=self.by_code(e['id'],ref) if ref else None
            if not r or r['uid']==uid or r['verified'] is None: ref=None
            code=secrets.token_hex(6)
            while self.db.execute('SELECT 1 FROM players WHERE code=?',(code,)).fetchone(): code=secrets.token_hex(6)
            self.db.execute('INSERT INTO players(event,uid,code,alias,referrer,registered) VALUES(?,?,?,?,?,?)',(e['id'],uid,code,'Player '+code[:6].upper(),ref,now))
            return self.player(e['id'],uid)
    def verify(self,uid,now=None):
        now=int(time.time()) if now is None else now
        with self.db:
            e=self.active(now)
            if not e: return False
            p=self.player(e['id'],uid)
            if not p or p['verified'] is not None: return False
            self.db.execute('UPDATE players SET verified=?,score_at=? WHERE event=? AND uid=?',(now,now,e['id'],uid))
            if p['referrer']:
                self.db.execute('UPDATE players SET score=score+1,score_at=? WHERE event=? AND code=? AND verified IS NOT NULL',(now,e['id'],p['referrer']))
            return True
    def rename(self,event,uid,alias):
        with self.db: self.db.execute('UPDATE players SET alias=? WHERE event=? AND uid=? AND verified IS NOT NULL',(alias,event,uid))
    def ranked(self,event):
        return self.db.execute('SELECT * FROM players WHERE event=? AND verified IS NOT NULL ORDER BY score DESC,score_at ASC,verified ASC,code ASC',(event,)).fetchall()
    def close_due(self,now=None):
        now=int(time.time()) if now is None else now
        with self.db:
            e=self.current()
            if not e or e['closed'] or now < e['end']: return False
            ranks=self.ranked(e['id']); winner=ranks[0]['code'] if ranks and ranks[0]['score']>0 else None
            self.db.execute('UPDATE events SET closed=1,winner=? WHERE id=?',(winner,e['id']))
            return True
    def mark_sent(self,event,kind):
        field={'owner':'owner_sent','winner':'winner_sent'}[kind]
        with self.db: self.db.execute(f'UPDATE events SET {field}=1 WHERE id=?',(event,))

# GLASS RENDERER
"""Server-rendered glass UI. No user data leaves the bot except via Telegram."""
import html, io, os, re
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W=920
INK=(241,247,255,255)
MUTED=(178,205,234,255)
ACCENT=(135,225,255,255)

@lru_cache(maxsize=32)
def font(size, bold=False):
    paths=[os.getenv('GLASS_FONT_BOLD' if bold else 'GLASS_FONT'),
           '/usr/share/fonts/truetype/dejavu/DejaVuSans'+('-Bold' if bold else '')+'.ttf',
           'C:/Windows/Fonts/'+('segoeuib.ttf' if bold else 'segoeui.ttf'),
           '/System/Library/Fonts/Supplemental/Arial'+(' Bold' if bold else '')+'.ttf']
    for p in paths:
        if p:
            try: return ImageFont.truetype(p,size)
            except OSError: pass
    try: return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError: pass
    try: return ImageFont.load_default(size=size)
    except TypeError: return ImageFont.load_default()

def plain(text):
    return html.unescape(re.sub(r'<[^>]*>', '', text))

def clean(line):
    # Native caption preserves emoji, links and all original Unicode text.
    return re.sub(r'^[\s\uFE0F\u200d\u2300-\u27ff\U0001f000-\U0001faff]+','',line).strip()

def wrap(line, f, width):
    result=[]; current=''
    for word in line.split():
        if f.getlength(word)>width:
            if current: result.append(current); current=''
            part=''
            for ch in word:
                if part and f.getlength(part+ch)>width: result.append(part); part=''
                part+=ch
            current=part
        elif current and f.getlength(current+' '+word)>width:
            result.append(current); current=word
        else: current=(current+' '+word).strip()
    if current: result.append(current)
    return result or ['']

@lru_cache(maxsize=8)
def background(height):
    im=Image.new('RGBA',(W,height),(10,19,42,255)); light=Image.new('RGBA',im.size); d=ImageDraw.Draw(light)
    d.ellipse((-300,-280,550,530),fill=(35,101,218,220)); d.ellipse((470,-220,1200,540),fill=(137,72,213,190)); d.ellipse((260,height-430,1130,height+390),fill=(0,141,175,170))
    im=Image.alpha_composite(im,light.filter(ImageFilter.GaussianBlur(140)))
    return im

def panel(im, rect, tint=(180,220,255,24), radius=28):
    shadow=Image.new('RGBA',im.size); d=ImageDraw.Draw(shadow); x,y,r,b=rect
    d.rounded_rectangle((x,y+8,r,b+8),radius,fill=(0,5,20,85)); im.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(12)))
    layer=Image.new('RGBA',im.size); d=ImageDraw.Draw(layer)
    d.rounded_rectangle(rect,radius,fill=tint,outline=(220,241,255,92),width=2)
    d.arc((x+2,y+2,x+radius*2,y+radius*2),180,270,fill=(255,255,255,180),width=2)
    d.line((x+radius,y+2,r-radius,y+2),fill=(255,255,255,105),width=2)
    im.alpha_composite(layer)

def render(text):
    lines=[clean(s) for s in plain(text).splitlines() if s.strip() and not set(s.strip())=={'━'}]
    lines=[s for s in lines if s] or ['Premium League']
    heading=lines[0]; rest=lines[1:]; mode=heading.upper()
    hf=font(46,True); bf=font(30); sf=font(23); rf=font(31,True)
    title=wrap(heading,hf,740)
    # A separate glass panel for every leaderboard entry / metric / rule.
    items=[]
    for line in rest:
        rank=re.match(r'^#(\d+)\s+(.+)\s+—\s+(\d+)$',line)
        if rank:
            name=wrap(rank[2],rf,475); items.append(('rank',rank,name,max(90,38*len(name)+38)))
        else:
            chunks=wrap(line,bf,744); items.append(('text',line,chunks,max(78,39*len(chunks)+36)))
    y0=108+len(title)*57+42
    h=max(400,y0+sum(i[3]+13 for i in items)+76)
    # Telegram limits dimensions; oversized cards remain readable in their caption or text fallback.
    im=background(h).copy(); d=ImageDraw.Draw(im)
    panel(im,(42,34,878,y0-18),(190,223,255,26),34); d=ImageDraw.Draw(im)
    d.polygon([(76,69),(87,58),(98,69),(87,85)],fill=ACCENT)
    d.text((112,55),'PREMIUM  /  LEAGUE',font=font(22,True),fill=ACCENT)
    for j,t in enumerate(title): d.text((72,104+57*j),t,font=hf,fill=INK)
    y=y0
    for kind,value,chunks,height in items:
        first=kind=='rank' and value[1]=='1'
        panel(im,(42,y,878,y+height),(255,206,115,37) if first else (180,220,255,24),25); d=ImageDraw.Draw(im)
        if kind=='rank':
            d.rounded_rectangle((61,y+18,155,y+height-18),19,fill=(255,213,133,215) if first else (79,126,189,170))
            d.text((108,y+height/2),'#'+value[1],font=font(26,True),fill=(30,35,54) if first else INK,anchor='mm')
            for j,t in enumerate(chunks): d.text((178,y+18+38*j),t,font=rf,fill=INK)
            d.text((848,y+height/2-7),value[3],font=font(34,True),fill=ACCENT,anchor='rm')
            d.text((848,y+height/2+24),'invites',font=font(18),fill=MUTED,anchor='rm')
        else:
            for j,t in enumerate(chunks): d.text((72,y+17+39*j),t,font=bf,fill=INK if j==0 else MUTED)
        y+=height+13
    d=ImageDraw.Draw(im); d.text((46,h-45),'PREMIUM LEAGUE  ·  EVENT INTERFACE',font=font(19,True),fill=MUTED)
    buf=io.BytesIO(); im.convert('RGB').save(buf,format='JPEG',quality=91,optimize=True); return buf.getvalue()

# TELEGRAM BOT
import uuid, os, json, urllib.request, urllib.parse, urllib.error, time, logging, re, html, math, signal
from datetime import datetime, timezone

logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
def safe_error(exc):
    return re.sub(r'\d{6,}:[A-Za-z0-9_-]{15,}', '[redacted]', str(exc))
ESC=html.escape
class APIError(Exception):
    def __init__(self,code,message): super().__init__(message); self.code=code
class Telegram:
    def __init__(self,token): self.base='https://api.telegram.org/bot'+token+'/'
    def call(self,method,**data):
        photo=data.pop('_photo',None)
        if photo is None:
            body=json.dumps(data).encode(); headers={'Content-Type':'application/json'}
        else:
            boundary=uuid.uuid4().hex; chunks=[]
            file_field = 'photo' if method == 'sendPhoto' else 'card'
            if method == 'sendPhoto': data.pop('photo', None)
            for key,value in data.items():
                value=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)
                chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
            chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="card.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode(),photo,f'\r\n--{boundary}--\r\n'.encode()])
            body=b''.join(chunks); headers={'Content-Type':'multipart/form-data; boundary='+boundary}
        req=urllib.request.Request(self.base+method,body,headers)
        try:
            with urllib.request.urlopen(req,timeout=40) as response: result=json.load(response)
        except urllib.error.HTTPError as exc:
            try: result=json.loads(exc.read())
            except Exception: raise APIError(exc.code,'HTTP request failed') from None
        except (OSError,ValueError): raise APIError(0,'Network request failed') from None
        if not result.get('ok'): raise APIError(result.get('error_code',0),method+': '+result.get('description','Telegram error'))
        return result['result']

def btn(text,data=None,url=None):
    return {'text':text, **({'url':url} if url else {'callback_data':data})}
def back(): return [btn('‹ Main menu','home')]
def stamp(ts): return datetime.fromtimestamp(ts,timezone.utc).strftime('%d %b %Y · %H:%M UTC')
def left(ts):
    n=max(0,ts-int(time.time())); d,n=divmod(n,86400); h,n=divmod(n,3600); m=n//60
    return f'{d}d {h:02}h {m:02}m'

class Bot:
    def __init__(self,api,store,owner,glass=True):
        self.api,self.s,self.owner=api,store,owner
        self.glass=glass
        me=api.call('getMe'); self.username=me['username']; self.bot_id=me['id']; self.pending={}; self.last_text={}
    def send(self,uid,text,rows=None,message=None):
        if self.glass:
            try:
                photo=render(text)
                # Keep the full text accessible for long screens; the card contains every line.
                caption=text if len(plain(text).encode('utf-16-le'))//2<=1024 else ESC(plain(text).splitlines()[0])+'\nFull details on the card. Use /text for the text version.'
                self.last_text[uid]=text
                markup={'inline_keyboard':rows or []}
                if message:
                    try: return self.api.call('editMessageMedia',chat_id=uid,message_id=message,media={'type':'photo','media':'attach://card','caption':caption,'parse_mode':'HTML'},reply_markup=markup,_photo=photo)
                    except APIError as e:
                        if 'message is not modified' in str(e).lower(): return
                        if e.code!=400: raise
                return self.api.call('sendPhoto',chat_id=uid,photo='attach://card',caption=caption,parse_mode='HTML',reply_markup=markup,_photo=photo)
            except Exception as e:
                logging.warning('Glass card unavailable: %s: %s; using text',type(e).__name__,safe_error(e))
        data={'chat_id':uid,'text':text,'parse_mode':'HTML','link_preview_options':{'is_disabled':True},'reply_markup':{'inline_keyboard':rows or []}}
        if message:
            try: return self.api.call('editMessageText',message_id=message,**data)
            except APIError as e:
                if 'message is not modified' in str(e).lower(): return
                if e.code!=400: raise
        return self.api.call('sendMessage',**data)
    def is_member(self,cid,uid):
        m=self.api.call('getChatMember',chat_id=cid,user_id=uid)
        return m['status'] in ('creator','administrator','member') or (m['status']=='restricted' and m.get('is_member',False))
    def gate(self,uid,message=None):
        missing=[]
        for c in self.s.channels():
            try:
                if not self.is_member(c['id'],uid): missing.append(c)
            except APIError:
                self.send(uid,'⚠️ <b>Membership check unavailable.</b> Please retry later or contact the organizer.',[ [btn('↻ Retry','verify')],back()],message); return False
        if missing:
            rows=[[btn('➕ '+c['title'][:48],url=c['url'])] for c in missing]
            rows.extend([[btn('✅ I joined · Verify','verify')],back()])
            self.send(uid,'🔒 <b>Unlock your entry</b>\n\nJoin the required channels, then tap Verify. Your invitation only counts after verification.',rows,message); return False
        return True
    def enter(self,uid,ref=None,message=None):
        if uid==self.owner: return self.home(uid,message)
        p=self.s.register(uid,ref)
        if p and p['verified'] is None:
            if not self.gate(uid,message): return
            self.s.verify(uid)
        return self.home(uid,message)
    def home(self,uid,message=None):
        e=self.s.current(); active=self.s.active(); p=self.s.player(e['id'],uid) if e else None
        title='💎 <b>PREMIUM LEAGUE</b>\n━━━━━━━━━━━━━━━━━━━━\n🎁 <b>3 Months Telegram Premium</b>\n'
        rows=[]
        if active:
            ranks=self.s.ranked(e['id']); rank=next((i for i,r in enumerate(ranks,1) if r['uid']==uid),None)
            title+=f'⏳ <b>{left(e["end"])}</b> remaining\n👥 {len(ranks)} verified participants\n\n'
            if rank: title+=f'🏅 Your position: <b>#{rank}</b>\n👤 Valid invites: <b>{p["score"]}</b>\n'
            elif uid!=self.owner: rows.append([btn('🚀 Join giveaway','verify')])
            rows.extend([[btn('🔗 My referral','ref'),btn('🏆 Leaderboard','lb:0')],[btn('👤 My profile','me'),btn('📜 Rules','rules')]])
        elif e and e['closed']:
            w=self.s.by_code(e['id'],e['winner']) if e['winner'] else None
            title+='🏁 <b>Event ended</b>\n\n'+(f'👑 Winner: <b>{ESC(w["alias"])}</b>\n✅ {w["score"]} valid invites' if w else 'No qualifying winner (at least one valid invite required).')
            rows.extend([[btn('🏆 Final leaderboard','lb:0')],[btn('👤 My profile','me'),btn('📜 Rules','rules')]])
        else: title+='\n⏳ Waiting for the organizer to start the event.'; rows.append([btn('📜 Rules','rules')])
        rows.append([btn('↻ Refresh','home')])
        if uid==self.owner: rows.append([btn('⚙️ Owner panel','owner')])
        self.send(uid,title,rows,message)
    def referral(self,uid,message=None):
        e=self.s.active(); p=self.s.player(e['id'],uid) if e else None
        if not p or p['verified'] is None: return self.enter(uid,message=message)
        link=f'https://t.me/{self.username}?start={p["code"]}'
        share='https://t.me/share/url?'+urllib.parse.urlencode({'url':link,'text':'Join the free Premium League giveaway!'})
        self.send(uid,f'🔗 <b>YOUR INVITATION</b>\n━━━━━━━━━━━━━━━━━━━━\nCode: <code>{p["code"]}</code>\n\n<code>{link}</code>\n\n✅ Verified invites: <b>{p["score"]}</b>\nShare only with friends who want to participate.',[[btn('📤 Share referral',url=share)],[{'text':'📋 Copy link','copy_text':{'text':link}}],back()],message)
    def leaderboard(self,uid,page,message=None):
        e=self.s.current()
        if not e: return self.home(uid,message)
        ranks=self.s.ranked(e['id']); pages=max(1,math.ceil(len(ranks)/8)); page=max(0,min(page,pages-1)); rows=[]
        text='🏆 <b>LEADERBOARD</b>\n━━━━━━━━━━━━━━━━━━━━\n'+('Final results' if e['closed'] else 'Live rankings · tap a player to view profile')+'\n\n'
        for i,p in enumerate(ranks[page*8:page*8+8],page*8+1):
            medal={1:'🥇',2:'🥈',3:'🥉'}.get(i,'▫️'); text+=f'{medal} <b>#{i}</b> {ESC(p["alias"])} — <b>{p["score"]}</b>\n'
            rows.append([btn(f'#{i} · {p["alias"][:24]} · {p["score"]} invites',f'p:{p["code"]}:{page}')])
        if not ranks: text+='No verified participants yet.'
        nav=[]
        if page: nav.append(btn('‹ Previous',f'lb:{page-1}'))
        if page+1<pages: nav.append(btn('Next ›',f'lb:{page+1}'))
        if nav: rows.append(nav)
        rows.extend([[btn(f'↻ Refresh · {page+1}/{pages}',f'lb:{page}')],back()]); self.send(uid,text,rows,message)
    def profile(self,uid,code=None,page=0,message=None):
        e=self.s.current()
        if not e: return self.home(uid,message)
        p=self.s.by_code(e['id'],code) if code else self.s.player(e['id'],uid)
        if not p or p['verified'] is None: return self.home(uid,message)
        rank=next(i for i,r in enumerate(self.s.ranked(e['id']),1) if r['code']==p['code'])
        text=f'👤 <b>PLAYER PROFILE</b>\n━━━━━━━━━━━━━━━━━━━━\n<b>{ESC(p["alias"])}</b>\n\n🏅 Position: <b>#{rank}</b>\n✅ Valid referrals: <b>{p["score"]}</b>\n📅 Joined: {stamp(p["verified"])}\n'
        if e['winner']==p['code']: text+='\n👑 <b>GIVEAWAY WINNER</b>'
        rows=[[btn('‹ Leaderboard',f'lb:{page}')],back()]
        if p['uid']==uid and self.s.active(): rows.insert(0,[btn('✏️ Change nickname','rename'),btn('🔗 My referral','ref')])
        self.send(uid,text,rows,message)
    def rules(self,uid,message=None):
        self.send(uid,'📜 <b>EVENT RULES</b>\n━━━━━━━━━━━━━━━━━━━━\n• Free entry; no purchase required.\n• Event lasts exactly 7 days from launch.\n• Invite new event participants through your personal link.\n• Each distinct Telegram account counts once after joining required channels and verifying. Self-referrals and repeated starts do not count.\n• Highest valid referral count wins; ties go to the earliest time that score was reached, then earliest verification, then referral code order. At least one invite is required.\n• Membership is checked at verification, not continuously. Fake or abusive accounts may require organizer review.\n• Public profiles show your chosen nickname, position, count and join time; your Telegram ID stays private.\n• No spam, passwords, OTPs or entry fees. Prize is delivered manually by the organizer.',[back()],message)
    def owner_panel(self,uid,message=None):
        if uid!=self.owner: return
        e=self.s.current(); active=self.s.active(); n=len(self.s.ranked(e['id'])) if e else 0
        text=f'⚙️ <b>OWNER CONTROL CENTER</b>\n━━━━━━━━━━━━━━━━━━━━\nStatus: <b>{"Running" if active else "Ended" if e else "Not started"}</b>\n👥 Verified: {n}\n🔒 Required channels: {len(self.s.channels())}'
        if e: text+=f'\nStart: {stamp(e["start"])}\nEnd: {stamp(e["end"])}'
        rows=[[btn('🔒 Force-join settings','channels'),btn('🏆 Leaderboard','lb:0')]]
        if not active: rows.insert(0,[btn('🚀 Start 7-day event','start_confirm')])
        rows.append(back()); self.send(uid,text,rows,message)
    def channels(self,uid,message=None):
        if uid!=self.owner: return
        locked=bool(self.s.active()); rows=[]; text='🔒 <b>FORCE-JOIN SETTINGS</b>\n━━━━━━━━━━━━━━━━━━━━\n'
        for c in self.s.channels():
            text+=f'• {ESC(c["title"])} (<code>{ESC(c["id"])}</code>)\n'
            if not locked: rows.append([btn('➖ Remove '+c['title'][:35],f'rc:{c["id"]}')])
        if not self.s.channels(): text+='No required channels configured.\n'
        if locked: text+='\nSettings are locked during a live event for fairness.'
        else: rows.append([btn('➕ Add channel','addchannel')])
        rows.append([btn('‹ Owner panel','owner')]); self.send(uid,text,rows,message)
    def add_channel(self,uid,value):
        if uid!=self.owner or self.s.active(): return self.channels(uid)
        if len(self.s.channels())>=15: raise ValueError('Maximum 15 required channels. Remove one first.')
        parts=value.strip().split(maxsplit=1); cid=parts[0] if parts else ''
        if not (re.fullmatch(r'@[A-Za-z0-9_]{5,}',cid) or re.fullmatch(r'-100\d+',cid)): raise ValueError('Use @channelusername or a numeric -100 channel ID.')
        chat=self.api.call('getChat',chat_id=cid)
        if chat.get('type')!='channel': raise ValueError('Only Telegram channels are supported.')
        member=self.api.call('getChatMember',chat_id=chat['id'],user_id=self.bot_id)
        if member['status'] not in ('creator','administrator'): raise ValueError('Make the bot an administrator of that channel first.')
        username=chat.get('username'); url='https://t.me/'+username if username else (parts[1] if len(parts)>1 else '')
        if not re.fullmatch(r'https://t\.me/(?:\+[A-Za-z0-9_-]+|joinchat/[A-Za-z0-9_-]+|[A-Za-z0-9_]+)',url): raise ValueError('Private channels need a valid https://t.me/+… invite link.')
        self.s.add_channel(chat['id'],chat.get('title','Channel'),url); self.pending.pop(uid,None); self.channels(uid)
    def finish(self):
        self.s.close_due(); e=self.s.current()
        if not e or not e['closed']: return
        p=self.s.by_code(e['id'],e['winner']) if e['winner'] else None
        if not e['owner_sent']:
            try:
                text='🏁 <b>EVENT COMPLETE</b>\n'+(f'Winner: {ESC(p["alias"])}\nTelegram ID: <code>{p["uid"]}</code>\nValid invites: {p["score"]}\nPlease review and manually gift 3 months Premium.' if p else 'No qualifying winner.')
                if p: text += '\n<a href="tg://user?id='+str(p['uid'])+'">Open winner profile (if available)</a>'
                self.send(self.owner,text,[[btn('🏆 Results','lb:0')]]); self.s.mark_sent(e['id'],'owner')
            except APIError as exc:
                if exc.code==403: self.s.mark_sent(e['id'],'owner')
                else: logging.warning('Owner notification will retry (%s)',exc.code)
        if p and not e['winner_sent']:
            try:
                self.send(p['uid'],'👑 <b>You won Premium League!</b>\nYou ranked #1. The organizer will review the result and arrange your 3-month Telegram Premium gift. Never send passwords, OTPs or payment.',[[btn('🏆 Results','lb:0')]]); self.s.mark_sent(e['id'],'winner')
            except APIError as exc:
                if exc.code==403: self.s.mark_sent(e['id'],'winner')
                else: logging.warning('Winner notification will retry (%s)',exc.code)
    def handle(self,u):
        q=u.get('callback_query'); msg=q.get('message',{}) if q else u.get('message',{})
        if msg.get('chat',{}).get('type')!='private':
            if q: self.api.call('answerCallbackQuery',callback_query_id=q['id'],text='Open the bot privately.')
            return
        person=q['from'] if q else msg.get('from',{}); uid=person.get('id'); mid=msg.get('message_id') if q else None
        if not uid or person.get('is_bot'): return
        self.finish()
        if q:
            self.api.call('answerCallbackQuery',callback_query_id=q['id']); d=q.get('data',''); self.pending.pop(uid,None)
            if d in ('owner','channels','addchannel','start_confirm','start_yes') or d.startswith('rc:'):
                if uid!=self.owner: return
                if d=='owner': return self.owner_panel(uid,mid)
                if d=='channels': return self.channels(uid,mid)
                if d=='addchannel':
                    if self.s.active(): return self.channels(uid,mid)
                    self.pending[uid]='channel'; return self.send(uid,'➕ <b>Add required channel</b>\nMake the bot an admin first. Send <code>@channelusername</code> or <code>-1001234567890 https://t.me/+invite</code> for a private channel.',[[btn('Cancel','channels')]],mid)
                if d.startswith('rc:'): self.s.remove_channel(d[3:]); return self.channels(uid,mid)
                if d=='start_confirm': return self.send(uid,'Start a new 7-day event? Channel settings will lock until it ends. The new event replaces the previous public leaderboard.',[[btn('✅ Confirm start','start_yes')],[btn('Cancel','owner')]],mid)
                if d=='start_yes':
                    if self.s.start() is None: return self.send(uid,'Cannot start: event already running or previous notifications are pending.',[[btn('‹ Owner panel','owner')]],mid)
                    return self.owner_panel(uid,mid)
            if d=='home': return self.home(uid,mid)
            if d=='verify': return self.enter(uid,message=mid)
            if d=='ref': return self.referral(uid,mid)
            if d=='me': return self.profile(uid,message=mid)
            if d=='rules': return self.rules(uid,mid)
            if d.startswith('lb:'): return self.leaderboard(uid,int(d[3:]),mid)
            if d.startswith('p:'):
                _,code,page=d.split(':'); return self.profile(uid,code,int(page),mid)
            if d=='rename':
                e=self.s.active(); p=self.s.player(e['id'],uid) if e else None
                if p and p['verified'] is not None:
                    self.pending[uid]='name'; return self.send(uid,'✏️ Send a nickname (2–24 characters). It will be visible to other participants. Avoid personal information.',[back()],mid)
            return
        t=(msg.get('text') or '').strip(); cmd=t.split(maxsplit=1)[0].split('@')[0] if t else ''
        if cmd=='/text' and uid in self.last_text:
            return self.api.call('sendMessage',chat_id=uid,text=self.last_text[uid],parse_mode='HTML',link_preview_options={'is_disabled':True})
        if cmd=='/start':
            self.pending.pop(uid,None); parts=t.split(maxsplit=1); return self.enter(uid,parts[1] if len(parts)>1 else None)
        if cmd=='/owner' and uid==self.owner: self.pending.pop(uid,None); return self.owner_panel(uid)
        if cmd=='/cancel': self.pending.pop(uid,None); return self.home(uid)
        if self.pending.get(uid)=='channel' and uid==self.owner:
            try: return self.add_channel(uid,t)
            except (ValueError,APIError) as exc: return self.send(uid,'⚠️ '+ESC(str(exc))+'\nTry again or /cancel.')
        if self.pending.get(uid)=='name':
            if not (2<=len(t)<=24 and all(c.isprintable() for c in t) and not any(c in t for c in '@<>')): return self.send(uid,'Choose a nickname of 2–24 printable characters without @ or angle brackets.')
            e=self.s.active()
            if e: self.s.rename(e['id'],uid,t)
            self.pending.pop(uid,None); return self.profile(uid)
        return self.home(uid)
    def run(self, heartbeat=None, stop=None):
        # deleteWebhook clears any webhook left behind by a previous deployment/config so
        # getUpdates (long polling) is not rejected with a 409 "terms conflict" error.
        self.api.call('deleteWebhook',drop_pending_updates=False); offset=None
        logging.info('Connected as @%s; polling startup', self.username)
        try: self.api.call('setMyCommands',commands=[{'command':'start','description':'Open Premium League'},{'command':'text','description':'Read current card as text'},{'command':'cancel','description':'Cancel current input'}])
        except APIError as exc: logging.warning('Default command menu unavailable: %s',safe_error(exc))
        try:
            self.api.call('setMyCommands',scope={'type':'chat','chat_id':self.owner},commands=[{'command':'start','description':'Open Premium League'},{'command':'owner','description':'Owner control panel'},{'command':'text','description':'Read current card as text'},{'command':'cancel','description':'Cancel current input'}])
        except APIError as exc: logging.warning('Owner command menu unavailable (%s); /owner still works',exc.code)
        poll_errors=0
        while stop is None or not stop.is_set():
            try:
                self.finish(); args={'timeout':20,'allowed_updates':['message','callback_query']}
                if offset is not None: args['offset']=offset
                updates=self.api.call('getUpdates',**args)
                poll_errors=0
                if heartbeat: heartbeat()
                for u in updates:
                    try: self.handle(u)
                    except Exception as exc:
                        logging.error('Update failed: %s: %s',type(exc).__name__,safe_error(exc))
                        msg=(u.get('callback_query') or {}).get('message') or u.get('message') or {}
                        chat=msg.get('chat',{})
                        if chat.get('type')=='private' and chat.get('id'):
                            try: self.api.call('sendMessage',chat_id=chat['id'],text='Something went wrong. Please try /start again.')
                            except APIError as reply_error: logging.warning('Error reply failed: %s',safe_error(reply_error))
                    offset=u['update_id']+1
                    if heartbeat: heartbeat()
                    if stop is not None and stop.is_set(): break
            except APIError as exc:
                logging.warning('Polling failed (%s): %s',exc.code,safe_error(exc))
                if exc.code in (401,404): raise
                if exc.code==409: logging.warning('Another polling process or webhook is active. Stop other copies of this bot (duplicate Render deploy, or a webhook still set elsewhere).')
                poll_errors+=1
                delay=min(5*poll_errors,30)
                if stop is not None:
                    if stop.wait(delay): break
                else:
                    time.sleep(delay)

# HTTP HEALTH SERVICE
"""Minimal public Flask health service; never exposes bot or participant data."""
import os
import threading
import time

class Health:
    def __init__(self, max_age=180, clock=time.monotonic):
        self.max_age, self.clock = max_age, clock
        self._last = None
        self._lock = threading.Lock()
        self.started_at = clock()

    def beat(self):
        with self._lock:
            self._last = self.clock()

    def ready(self):
        with self._lock:
            return self._last is not None and self.clock() - self._last <= self.max_age

    def status(self):
        with self._lock:
            if self._last is None:
                return 'starting', self.clock() - self.started_at
            return ('ok' if self.clock() - self._last <= self.max_age else 'stalled'), self.clock() - self._last


def create_app(health):
    from flask import Flask, jsonify
    app = Flask(__name__)
    @app.get('/')
    @app.get('/health')
    def status():
        state, age = health.status()
        body = {'status': state, 'polling_age_seconds': round(age, 1)}
        # 'starting' is expected for a short window right after boot (before the first
        # getUpdates round-trip completes) and must not be reported as failure.
        code = 200 if state in ('ok', 'starting') else 503
        return jsonify(**body), code
    return app


def start_server(health):
    from waitress import create_server
    port = int(os.environ.get('PORT', '10000'))
    server = create_server(create_app(health), host='0.0.0.0', port=port, threads=4)
    thread = threading.Thread(target=server.run, name='health-http', daemon=True)
    thread.start()
    logging.info('HTTP health service listening on 0.0.0.0:%s', port)
    return server

# ENTRY POINT
def main():
    token = os.environ.get('BOT_TOKEN')
    owner = os.environ.get('OWNER_ID', '8404630327')
    # No hardcoded token fallback: an embedded token that is ever pasted, committed, or
    # shared gets auto-revoked by Telegram's leak scanner, which silently kills the bot.
    if not token:
        raise SystemExit('BOT_TOKEN environment variable is not set. Set it in Render → Environment before deploying.')
    if not owner.isdigit():
        raise SystemExit('OWNER_ID must be a numeric Telegram user ID.')
    db_path = os.environ.get('DB_PATH', 'giveaway.sqlite3')
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    health = Health()
    server = start_server(health)
    store = None
    stop = threading.Event()

    def _handle_signal(signum, _frame):
        logging.info('Received signal %s; shutting down gracefully.', signum)
        stop.set()

    try:
        signal.signal(signal.SIGTERM, _handle_signal)
        signal.signal(signal.SIGINT, _handle_signal)
    except ValueError:
        pass  # signal() only works in the main thread of the main interpreter; ignore elsewhere.

    try:
        # SQLite is opened and used only by the main polling thread.
        store = Store(db_path)
        backoff = 5
        while not stop.is_set():
            try:
                bot = Bot(Telegram(token), store, int(owner), glass=os.environ.get('GLASS_UI', '1') != '0')
                backoff = 5  # reset after a successful connect
                bot.run(heartbeat=health.beat, stop=stop)
            except APIError as exc:
                logging.error('Telegram startup/polling failure (%s): %s', exc.code, safe_error(exc))
                if exc.code in (401, 404):
                    raise SystemExit('Invalid or revoked bot token. Set a fresh BOT_TOKEN in Render.') from None
                if stop.wait(backoff):
                    break
                backoff = min(backoff * 2, 60)
            except Exception as exc:
                # Last-resort guard: never let an unexpected error kill the whole process
                # silently without at least logging it and attempting recovery.
                logging.error('Unexpected failure in bot loop: %s: %s', type(exc).__name__, safe_error(exc))
                if stop.wait(backoff):
                    break
                backoff = min(backoff * 2, 60)
    finally:
        if store is not None:
            store.db.close()
        server.close()
        logging.info('Shutdown complete.')


if __name__ == '__main__':
    main()
