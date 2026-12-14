"""Premium League — standalone Telegram referral giveaway bot.
Python 3.10+; install: pip install 'Pillow>=10.1,<13' 'Flask>=3.1,<4' 'waitress>=3.0.2,<4'
BOT_TOKEN is required from the environment; no token is stored in this file.
OWNER_ID defaults to the configured owner; override via environment if needed.
Start: python premium_league.py | Health check: /health
Optional DB_PATH=/var/data/giveaway.sqlite3 with a persistent Render disk.
Use a single instance; free hosting may sleep and lose local SQLite data.
"""
from pathlib import Path


# DATABASE
import sqlite3, secrets, time, tempfile, hashlib

DURATION = 7 * 24 * 3600
PRIZE = "6 Months Telegram Premium"
LEADERBOARD_PAGE_SIZE = 10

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
        if 'mode' not in {r[1] for r in self.db.execute('PRAGMA table_info(channels)')}:
            self.db.execute("ALTER TABLE channels ADD COLUMN mode TEXT NOT NULL DEFAULT 'direct'")
        if 'public_identity' not in {r[1] for r in self.db.execute('PRAGMA table_info(players)')}:
            self.db.execute('ALTER TABLE players ADD COLUMN public_identity INTEGER NOT NULL DEFAULT 0')
        for field in ('telegram_name', 'telegram_username'):
            if field not in {r[1] for r in self.db.execute('PRAGMA table_info(players)')}:
                self.db.execute(f'ALTER TABLE players ADD COLUMN {field} TEXT')
        self.db.execute('CREATE TABLE IF NOT EXISTS backup_meta (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL)')
        self.db.execute('INSERT OR IGNORE INTO backup_meta VALUES(1,0)')
        for table in ('channels','events','players'):
            for op in ('INSERT','UPDATE','DELETE'):
                self.db.execute(f'CREATE TRIGGER IF NOT EXISTS backup_{table}_{op.lower()} AFTER {op} ON {table} BEGIN UPDATE backup_meta SET revision=revision+1 WHERE id=1; END')
        self.db.commit()
    def revision(self):
        return self.db.execute('SELECT revision FROM backup_meta WHERE id=1').fetchone()[0]
    def snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'snapshot.sqlite3'
            target=sqlite3.connect(path)
            try: self.db.backup(target)
            finally: target.close()
            return path.read_bytes()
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
    def add_channel(self, cid,title,url,mode='direct'):
        with self.db: self.db.execute('INSERT OR REPLACE INTO channels(id,title,url,mode) VALUES(?,?,?,?)',(str(cid),title,url,mode))
        return True
    def remove_channel(self,cid):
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
    def share_identity(self,event,uid,enabled):
        with self.db: self.db.execute('UPDATE players SET public_identity=? WHERE event=? AND uid=?',(int(enabled),event,uid))
    def update_identity(self,event,uid,person):
        name=' '.join(str(person.get(k) or '').strip() for k in ('first_name','last_name')).strip()[:128] or None
        username=str(person.get('username') or '').strip()[:64] or None
        with self.db:
            self.db.execute('UPDATE players SET telegram_name=?,telegram_username=? WHERE event=? AND uid=? AND (telegram_name IS NOT ? OR telegram_username IS NOT ?)',(name,username,event,uid,name,username))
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
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps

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
    liquid_panel(im,(42,34,878,y0-18),34,(190,223,255,26)); d=ImageDraw.Draw(im)
    d.polygon([(76,69),(87,58),(98,69),(87,85)],fill=ACCENT)
    d.text((112,55),'PREMIUM  /  LEAGUE',font=font(22,True),fill=ACCENT)
    for j,t in enumerate(title): d.text((72,104+57*j),t,font=hf,fill=INK)
    y=y0
    for kind,value,chunks,height in items:
        first=kind=='rank' and value[1]=='1'
        liquid_panel(im,(42,y,878,y+height),25,(255,206,115,37) if first else (180,220,255,24)); d=ImageDraw.Draw(im)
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



def fit_text(draw, xy, value, size, width, bold=False, fill=INK, anchor=None):
    value = str(value).replace('\n',' ').replace('\r',' ')
    f = font(size,bold)
    while size > 18 and f.getlength(value)>width:
        size -= 1; f=font(size,bold)
    if f.getlength(value)>width:
        while value and f.getlength(value+'…')>width: value=value[:-1]
        value += '…'
    draw.text(xy,value,font=f,fill=fill,anchor=anchor)


def liquid_panel(im, rect, radius=36, tint=(105,142,210,32)):
    x,y,r,b=rect; w,h=r-x,b-y
    mask=Image.new('L',(w,h)); ImageDraw.Draw(mask).rounded_rectangle((0,0,w-1,h-1),radius,fill=255)
    shade=Image.new('RGBA',im.size); sd=ImageDraw.Draw(shade)
    sd.rounded_rectangle((x,y+9,r,b+9),radius,fill=(2,7,29,125))
    im.alpha_composite(shade.filter(ImageFilter.GaussianBlur(16)))
    pane=im.crop(rect).filter(ImageFilter.GaussianBlur(15))
    pane=Image.alpha_composite(pane,Image.new('RGBA',(w,h),tint))
    highlights=Image.new('RGBA',(w,h)); hd=ImageDraw.Draw(highlights)
    hd.ellipse((-w*.18,-h*.60,w*1.1,h*.35),fill=(215,235,255,52))
    hd.ellipse((w*.6,h*.68,w*1.2,h*1.3),fill=(133,116,255,65))
    pane=Image.alpha_composite(pane,highlights.filter(ImageFilter.GaussianBlur(30)))
    im.paste(pane,(x,y),mask)
    edge=Image.new('RGBA',im.size); ed=ImageDraw.Draw(edge)
    ed.rounded_rectangle(rect,radius,outline=(188,218,255,150),width=2)
    ed.rounded_rectangle((x+2,y+2,r-2,b-2),radius-2,outline=(240,249,255,30),width=2)
    ed.arc((x,y,x+2*radius,y+2*radius),180,270,fill=(242,252,255,230),width=3)
    ed.line((x+radius,y+1,r-radius,y+1),fill=(220,238,255,165),width=2)
    im.alpha_composite(edge)


def profile_card(data, avatar=None):
    """Render a standalone Liquid Glass-inspired profile JPEG using real stats."""
    h=1040; im=background(h).copy()
    lights=Image.new('RGBA',im.size); ld=ImageDraw.Draw(lights)
    ld.ellipse((-460,-240,550,500),outline=(90,208,255,170),width=80)
    ld.ellipse((480,-230,1260,500),outline=(168,106,255,190),width=78)
    ld.ellipse((-250,610,1060,1460),outline=(76,109,240,150),width=76)
    im.alpha_composite(lights.filter(ImageFilter.GaussianBlur(35)))
    liquid_panel(im,(32,32,888,1008),60,(81,115,188,26))
    liquid_panel(im,(65,65,855,165),32)
    d=ImageDraw.Draw(im)
    d.rounded_rectangle((85,83,149,147),21,fill=(54,155,235,255))
    d.polygon([(98,113),(136,97),(126,134),(114,121),(108,127),(108,118)],fill=INK)
    fit_text(d,(165,86),'Telegram Premium',36,480,True)
    d.text((166,130),'G I V E A W A Y',font=font(17,True),fill=MUTED)
    d.ellipse((737,100,750,113),fill=(102,236,181,255))
    d.text((762,106),'LIVE' if data['live'] else 'ENDED',font=font(20,True),fill=INK,anchor='lm')
    liquid_panel(im,(65,185,855,465),42)
    d=ImageDraw.Draw(im)
    ax,ay,diam=98,223,202
    aura=Image.new('RGBA',im.size); ad=ImageDraw.Draw(aura)
    ad.ellipse((ax-10,ay-10,ax+diam+10,ay+diam+10),outline=(105,198,255,220),width=10)
    im.alpha_composite(aura.filter(ImageFilter.GaussianBlur(14)))
    d=ImageDraw.Draw(im); d.ellipse((ax-4,ay-4,ax+diam+4,ay+diam+4),fill=(190,224,255,255))
    crop=Image.new('RGB',(diam,diam),(47,65,114))
    if avatar:
        try:
            with Image.open(io.BytesIO(avatar)) as source:
                if source.width*source.height>16_000_000: raise ValueError('Profile image too large')
                crop=ImageOps.fit(ImageOps.exif_transpose(source).convert('RGB'),(diam,diam),method=Image.Resampling.LANCZOS)
        except Exception:
            avatar=None
    if not avatar:
        cd=ImageDraw.Draw(crop); cd.ellipse((70,40,132,102),fill=(157,185,235)); cd.rounded_rectangle((40,110,162,195),42,fill=(157,185,235))
    mask=Image.new('L',(diam,diam)); ImageDraw.Draw(mask).ellipse((0,0,diam-1,diam-1),fill=255)
    im.paste(crop,(ax,ay),mask)
    d=ImageDraw.Draw(im)
    fit_text(d,(329,241),data['alias'],46,480,True)
    fit_text(d,(331,306),data.get('username') or ('No username' if data['identity'] else 'Private participant'),28,480,False,ACCENT)
    liquid_panel(im,(322,354,821,410),26,(133,171,239,35)); d=ImageDraw.Draw(im)
    fit_text(d,(343,382),'ID: '+str(data['uid']) if data.get('uid') is not None else 'ID: private',25,454,False,INK,'lm')
    for i,(label,value) in enumerate((('Valid referrals',data['score']),('Current rank',data['rank']),('Total invites',data['invites']))):
        x=65+i*267
        liquid_panel(im,(x,486,x+256,668),34,(133,100,230,45) if i==1 else (87,155,223,36))
        d=ImageDraw.Draw(im); cx=x+128
        if i==0 or i==2:
            d.ellipse((cx-12,507,cx+12,531),fill=ACCENT); d.rounded_rectangle((cx-22,535,cx+22,553),8,fill=ACCENT)
        else:
            d.polygon([(cx-22,513),(cx-12,527),(cx,510),(cx+12,527),(cx+22,513),(cx+16,548),(cx-16,548)],fill=(210,187,255,255))
        fit_text(d,(cx,588),value,47,230,True,INK,'mm')
        fit_text(d,(cx,639),label,23,235,False,MUTED,'mm')
    liquid_panel(im,(65,689,855,832),37,(144,93,235,46)); d=ImageDraw.Draw(im)
    fit_text(d,(460,725),'GIVEAWAY WINNER' if data['winner'] else 'LEADERBOARD POSITION',22,690,True,MUTED,'mm')
    fit_text(d,(460,781),'Rank '+data['rank'] if data['rank']!='—' else 'Awaiting verification',48,680,True,INK,'mm')
    liquid_panel(im,(65,851,855,977),37,(88,158,230,32)); d=ImageDraw.Draw(im)
    fit_text(d,(95,875),data['remaining'],23,725,True,ACCENT)
    fit_text(d,(95,924),'Prize: '+PRIZE,32,725,True,INK)
    out=io.BytesIO(); im.convert('RGB').save(out,'JPEG',quality=93,optimize=True); return out.getvalue()


def leaderboard_card(entries, page, pages, total, remaining, closed=False):
    """Ten ranked rows per page, matching the profile's Liquid Glass-inspired theme."""
    h=282+max(1,len(entries))*112+102
    im=background(h).copy()
    liquid_panel(im,(24,24,896,h-24),50,(81,115,188,26))
    liquid_panel(im,(48,48,872,236),38,(112,155,235,32))
    d=ImageDraw.Draw(im)
    d.text((76,71),'PREMIUM LEAGUE  /  RANKINGS',font=font(19,True),fill=ACCENT)
    fit_text(d,(76,107),'Final leaderboard' if closed else 'Live leaderboard',44,760,True)
    fit_text(d,(76,177),f'{total} verified participants  ·  {remaining}',23,760,False,MUTED)
    for j,entry in enumerate(entries):
        y=256+j*112
        rank=entry['rank']; accent={1:(255,218,141,255),2:(218,232,250,255),3:(239,184,152,255)}.get(rank,ACCENT)
        tint={1:(202,158,90,47),2:(177,200,237,37),3:(195,128,96,37)}.get(rank,(108,145,222,30))
        liquid_panel(im,(48,y,872,y+100),30,tint)
        d=ImageDraw.Draw(im)
        d.rounded_rectangle((65,y+17,144,y+83),22,fill=(68,84,132,255),outline=accent,width=2)
        fit_text(d,(104,y+50),'#'+str(rank),29,70,True,accent,'mm')
        fit_text(d,(162,y+17),entry['name'],29,510,True)
        fit_text(d,(163,y+58),entry['username'] or 'Private / no public username',21,510,False,MUTED)
        fit_text(d,(844,y+36),entry['score'],32,130,True,INK,'rm')
        d.text((844,y+68),'referrals',font=font(18),fill=MUTED,anchor='rm')
    if not entries:
        liquid_panel(im,(48,256,872,356),30)
        d=ImageDraw.Draw(im); d.text((460,306),'No verified participants yet',font=font(28),fill=MUTED,anchor='mm')
    d=ImageDraw.Draw(im)
    label=f'Ranks {entries[0]["rank"]}–{entries[-1]["rank"]}' if entries else 'No rankings yet'
    fit_text(d,(70,h-68),label,24,430,True,ACCENT,'lm')
    fit_text(d,(850,h-68),f'Page {page+1} of {pages}',24,330,False,MUTED,'rm')
    out=io.BytesIO(); im.convert('RGB').save(out,'JPEG',quality=93,optimize=True); return out.getvalue()

# TELEGRAM BOT
import uuid, os, json, urllib.request, urllib.parse, urllib.error, time, logging, re, html, math
from datetime import datetime, timezone

logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
def safe_error(exc):
    return re.sub(r'\d{6,}:[A-Za-z0-9_-]{15,}', '[redacted]', str(exc))
ESC=html.escape
class APIError(Exception):
    def __init__(self,code,message): super().__init__(message); self.code=code
class Telegram:
    def __init__(self,token):
        self.base='https://api.telegram.org/bot'+token+'/'
        self.file_base='https://api.telegram.org/file/bot'+token+'/'
    def download(self,file_id):
        path=self.call('getFile',file_id=file_id)['file_path']
        if not re.fullmatch(r'[A-Za-z0-9_./-]+',path) or '..' in path.split('/'):
            raise ValueError('Invalid Telegram file path')
        try:
            with urllib.request.urlopen(self.file_base+path,timeout=30) as response:
                raw=response.read(20*1024*1024+1)
        except OSError as exc: raise APIError(0,'Backup download failed: '+type(exc).__name__) from None
        if len(raw)>20*1024*1024: raise ValueError('Backup exceeds Telegram download limit')
        return raw
    def call(self,method,**data):
        photo=data.pop('_photo',None)
        document=data.pop('_document',None)
        if photo is None and document is None:
            body=json.dumps(data).encode(); headers={'Content-Type':'application/json'}
        else:
            boundary=uuid.uuid4().hex; chunks=[]
            file_field = ('document' if method=='sendDocument' else 'backup') if document is not None else ('photo' if method=='sendPhoto' else 'card')
            filename, mime, payload = ('premium_league_backup.sqlite3','application/octet-stream',document) if document is not None else ('card.jpg','image/jpeg',photo)
            if method == 'sendPhoto': data.pop('photo', None)
            for key,value in data.items():
                value=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)
                chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
            chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'.encode(),payload,f'\r\n--{boundary}--\r\n'.encode()])
            body=b''.join(chunks); headers={'Content-Type':'multipart/form-data; boundary='+boundary}
        req=urllib.request.Request(self.base+method,body,headers)
        try:
            with urllib.request.urlopen(req,timeout=35 if method == 'getUpdates' else 12) as response: result=json.load(response)
        except urllib.error.HTTPError as exc:
            try: result=json.loads(exc.read())
            except Exception: raise APIError(exc.code,'HTTP request failed') from None
        except (OSError,ValueError) as exc: raise APIError(0, method+': '+type(exc).__name__+': '+safe_error(exc)) from None
        if not result.get('ok'): raise APIError(result.get('error_code',0),method+': '+result.get('description','Telegram error'))
        return result['result']

BACKUP_NAME='premium_league_backup.sqlite3'
BACKUP_LIMIT=20*1024*1024
BACKUP_TAG='Premium League backup v1'

def backup_info(message, bot_id, owner):
    if not message or message.get('from',{}).get('id')!=bot_id or message.get('chat',{}).get('id')!=owner:
        return None
    doc=message.get('document',{})
    if doc.get('file_name')!=BACKUP_NAME or not doc.get('file_id'): return None
    m=re.fullmatch(r'Premium League backup v1\nRevision: (\d+)\nSHA256: ([0-9a-f]{64})',message.get('caption',''))
    if not m: return None
    return int(m[1]),m[2],doc['file_id'],message['message_id']

def restore_backup(api,bot_id,owner,path):
    """Restore before opening SQLite; never replace a newer or legacy nonempty local DB."""
    path=Path(path)
    exists=path.exists() and path.stat().st_size>0
    try: pinned=api.call('getChat',chat_id=owner).get('pinned_message')
    except APIError as exc:
        if exists or (exc.code==400 and 'chat not found' in str(exc).lower()):
            logging.warning('Pinned backup unavailable (%s); using local storage',exc.code)
            return None
        raise
    info=backup_info(pinned,bot_id,owner)
    if not info:
        logging.info('No recognized pinned backup; using local storage')
        return None
    revision,digest,file_id,mid=info
    if exists:
        try:
            with sqlite3.connect(path) as local:
                tables={r[0] for r in local.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if 'backup_meta' in tables:
                    current=local.execute('SELECT revision FROM backup_meta WHERE id=1').fetchone()[0]
                    if current>=revision: return (revision,mid)
                elif any(t in tables and local.execute('SELECT 1 FROM '+t+' LIMIT 1').fetchone() for t in ('events','players','channels')):
                    logging.info('Preserving existing legacy giveaway database')
                    return None
        except sqlite3.Error:
            logging.warning('Local database unreadable; checking pinned backup')
    raw=api.download(file_id)
    if len(raw)>BACKUP_LIMIT or hashlib.sha256(raw).hexdigest()!=digest or not raw.startswith(b'SQLite format 3\x00'):
        raise ValueError('Pinned backup failed integrity check; local database untouched')
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        candidate=Path(temp)/'restore.sqlite3'; candidate.write_bytes(raw)
        db=sqlite3.connect(candidate)
        try:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or db.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('Backup SQLite integrity check failed')
            for table,columns in {'events':'id,start,end,closed,winner,owner_sent,winner_sent','players':'event,uid,code,alias,referrer,registered,verified,score,score_at','channels':'id,title,url,mode','backup_meta':'id,revision'}.items():
                db.execute(f'SELECT {columns} FROM {table} LIMIT 0')
            if db.execute('SELECT revision FROM backup_meta WHERE id=1').fetchone()[0]!=revision:
                raise ValueError('Backup revision mismatch')
        finally: db.close()
        # This bot uses SQLite rollback journaling; refuse ambiguous WAL state.
        if Path(str(path)+'-wal').exists(): raise ValueError('Local WAL exists; use persistent disk recovery first')
        os.replace(candidate,path)
    logging.info('Restored pinned giveaway backup, revision %s',revision)
    return (revision,mid)


def btn(text,data=None,url=None):
    return {'text':text, **({'url':url} if url else {'callback_data':data})}
def back(): return [btn('‹ Main menu','home')]
def stamp(ts): return datetime.fromtimestamp(ts,timezone.utc).strftime('%d %b %Y · %H:%M UTC')
def left(ts):
    n=max(0,ts-int(time.time())); d,n=divmod(n,86400); h,n=divmod(n,3600); m=n//60
    return f'{d}d {h:02}h {m:02}m'

class Bot:
    def __init__(self,api,store,owner,glass=True,backup_state=None):
        self.api,self.s,self.owner=api,store,owner
        self.glass=glass
        me=api.call('getMe'); self.username=me['username']; self.bot_id=me['id']; self.pending={}; self.last_text={}; self.backup_revision,self.backup_message=backup_state or (-1,None); self.backup_retry=0; self.backup_error=None
    def send(self,uid,text,rows=None,message=None,card=None):
        self.last_text[uid]=text
        if self.glass:
            try:
                photo=card() if card else render(text)
                # Keep the full text accessible for long screens; the card contains every line.
                caption=text if len(plain(text).encode('utf-16-le'))//2<=1024 else ESC(plain(text).splitlines()[0])+'\nFull details on the card. Use /text for the text version.'
                self.last_text[uid]=text
                markup={'inline_keyboard':rows or []}
                if message:
                    try: return self.api.call('editMessageMedia',chat_id=uid,message_id=message,media={'type':'photo','media':'attach://card','caption':caption,'parse_mode':'HTML'},reply_markup=markup,_photo=photo)
                    except APIError as e:
                        if 'message is not modified' in str(e).lower(): return
                        raise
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
            rows=[[btn(('📝 Request · ' if c['mode']!='direct' else '➕ Join · ')+c['title'][:40],url=c['url'])] for c in missing]
            rows.extend([[btn('✅ I joined · Verify','verify')],back()])
            self.send(uid,'🔒 <b>Unlock your entry</b>\n\nJoin the required channels or groups, then tap Verify. For approval links, wait until your request is accepted. Your invitation only counts after membership verification.',rows,message); return False
        return True
    def enter(self,uid,ref=None,message=None,person=None):
        if uid==self.owner: return self.home(uid,message)
        p=self.s.register(uid,ref)
        if p:
            if person: self.s.update_identity(p['event'],uid,person)
            if not self.gate(uid,message): return
            if p['verified'] is None: self.s.verify(uid)
        return self.home(uid,message)
    def home(self,uid,message=None):
        e=self.s.current(); active=self.s.active(); p=self.s.player(e['id'],uid) if e else None
        title='💎 <b>PREMIUM LEAGUE</b>\n━━━━━━━━━━━━━━━━━━━━\n🎁 <b>6 Months Telegram Premium</b>\n'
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
        if not self.gate(uid,message): return
        link=f'https://t.me/{self.username}?start={p["code"]}'
        share='https://t.me/share/url?'+urllib.parse.urlencode({'url':link,'text':'Join the free Premium League giveaway!'})
        self.send(uid,f'🔗 <b>YOUR INVITATION</b>\n━━━━━━━━━━━━━━━━━━━━\nCode: <code>{p["code"]}</code>\n\n<code>{link}</code>\n\n✅ Verified invites: <b>{p["score"]}</b>\nShare only with friends who want to participate.',[[btn('📤 Share referral',url=share)],[{'text':'📋 Copy link','copy_text':{'text':link}}],back()],message)
    def display_identity(self,viewer,p):
        visible=viewer in (self.owner,p['uid']) or bool(p['public_identity'])
        name=(p['telegram_name'] or p['alias']) if visible else p['alias']
        username=('@'+p['telegram_username']) if visible and p['telegram_username'] else None
        return name,username
    def leaderboard(self,uid,page,message=None):
        e=self.s.current()
        if not e: return self.home(uid,message)
        ranks=self.s.ranked(e['id']); size=LEADERBOARD_PAGE_SIZE
        pages=max(1,math.ceil(len(ranks)/size)); page=max(0,min(page,pages-1)); rows=[]; entries=[]
        text='🏆 <b>LEADERBOARD</b>\n'+('Final results' if e['closed'] else 'Live rankings · tap a player to view profile')+'\n'
        for i,p in enumerate(ranks[page*size:page*size+size],page*size+1):
            name,username=self.display_identity(uid,p)
            entries.append(dict(rank=i,name=name,username=username,score=p['score']))
            label=name[:36]+(' · '+username[:33] if username else '')
            text+=f'<b>#{i}</b> {ESC(name)}'+(f' · {ESC(username)}' if username else '')+f' — <b>{p["score"]}</b>\n'
            rows.append([btn(f'#{i} · {label[:42]} · {p["score"]}',f'p:{p["code"]}:{page}')])
        if not ranks: text+='No verified participants yet.'
        else: text+=f'\nRanks {entries[0]["rank"]}–{entries[-1]["rank"]} of {len(ranks)}'
        nav=[]
        if page: nav.append(btn('‹ Previous 10',f'lb:{page-1}'))
        if page+1<pages: nav.append(btn('Next 10 ›',f'lb:{page+1}'))
        if nav: rows.append(nav)
        rows.extend([[btn(f'↻ Refresh · {page+1}/{pages}',f'lb:{page}')],back()])
        self.send(uid,text,rows,message,card=lambda:leaderboard_card(entries,page,pages,len(ranks),'Event ended' if e['closed'] else left(e['end'])+' left',bool(e['closed'])))
    def profile_data(self,viewer,p,e):
        private = viewer==p['uid'] or viewer==self.owner
        identity = private or bool(p['public_identity'])
        name,username=self.display_identity(viewer,p); avatar=None
        if identity:
            try:
                chat=self.api.call('getChat',chat_id=p['uid'])
                if chat.get('first_name'):
                    self.s.update_identity(e['id'],p['uid'],chat)
                    p=self.s.player(e['id'],p['uid'])
                    name,username=self.display_identity(viewer,p)
            except (APIError,ValueError,KeyError,TypeError) as exc:
                logging.info('Profile username unavailable: %s',safe_error(exc))
            if self.glass:
                try:
                    photos=self.api.call('getUserProfilePhotos',user_id=p['uid'],limit=1).get('photos',[])
                    if photos and photos[0]:
                        sizes=sorted(photos[0],key=lambda x:x.get('width',0)*x.get('height',0))
                        photo=next((x for x in sizes if x.get('width',0)>=202),sizes[-1])
                        avatar=self.api.download(photo['file_id'])
                except Exception as exc:
                    logging.info('Profile avatar unavailable: %s',safe_error(exc))
        rank=next((i for i,r in enumerate(self.s.ranked(e['id']),1) if r['code']==p['code']),None)
        invites=self.s.db.execute('SELECT count(*) FROM players WHERE event=? AND referrer=?',(e['id'],p['code'])).fetchone()[0]
        live=bool(self.s.active())
        return dict(alias=name,username=username,uid=p['uid'] if private else None,identity=identity,score=p['score'],rank='#'+str(rank) if rank else '—',invites=invites,live=live,winner=e['winner']==p['code'],remaining=left(e['end'])+' remaining' if live else 'Giveaway ended'),avatar
    def profile(self,uid,code=None,page=0,message=None):
        e=self.s.current()
        if not e: return self.home(uid,message)
        p=self.s.by_code(e['id'],code) if code else self.s.player(e['id'],uid)
        if not p or p['verified'] is None: return self.home(uid,message)
        data,avatar=self.profile_data(uid,p,e)
        text=f'👤 <b>PLAYER PROFILE</b>\n<b>{ESC(data["alias"])}</b>\n'
        if data['identity']: text+=f'Username: {ESC(data["username"] or "Unavailable / none")}\n'
        if data['uid'] is not None: text+=f'Telegram ID: <code>{data["uid"]}</code>\n'
        text+=f'🏅 Position: <b>{data["rank"]}</b>\n✅ Valid referrals: <b>{data["score"]}</b>\nTotal registered invites: {data["invites"]}\n📅 Joined: {stamp(p["verified"])}\n🎁 Prize: {PRIZE}\n⏳ {data["remaining"]}'
        if data['winner']: text+='\n👑 <b>GIVEAWAY WINNER</b>'
        rows=[[btn('‹ Leaderboard',f'lb:{page}')],back()]
        if p['uid']==uid:
            rows.insert(0,[btn('🔒 Hide name/username/photo' if p['public_identity'] else '👁 Share name/username/photo','identity_off' if p['public_identity'] else 'identity_ask')])
            rows.insert(0,[btn('↻ Refresh profile','me')])
            if self.s.active(): rows.insert(0,[btn('✏️ Change nickname','rename'),btn('🔗 My referral','ref')])
        self.send(uid,text,rows,message,card=lambda:profile_card(data,avatar))
    def rules(self,uid,message=None):
        self.send(uid,'📜 <b>EVENT RULES</b>\n━━━━━━━━━━━━━━━━━━━━\n• Free entry; no purchase required.\n• Event lasts exactly 7 days from launch.\n• Invite new event participants through your personal link.\n• Each distinct Telegram account counts once after joining required channels and verifying. Self-referrals and repeated starts do not count.\n• Highest valid referral count wins; ties go to the earliest time that score was reached, then earliest verification, then referral code order. At least one invite is required.\n• Membership is checked at entry and when accessing your referral link. Required chats may change during the event; earned referrals are preserved. Fake or abusive accounts may require organizer review.\n• Public profiles show your nickname, rank and stats. You can opt in to showing your Telegram display name, username and avatar to other participants. Your numeric Telegram ID is visible only to you and the organizer. Previously sent cards may remain in chats. The organizer can inspect entries; the bot stores a private database backup in the organizer’s bot chat.\n• No spam, passwords, OTPs or entry fees. Prize: 6 months of Telegram Premium, delivered manually by the organizer.',[back()],message)
    def owner_panel(self,uid,message=None):
        if uid!=self.owner: return
        e=self.s.current(); active=self.s.active(); n=len(self.s.ranked(e['id'])) if e else 0
        text=f'⚙️ <b>OWNER CONTROL CENTER</b>\n━━━━━━━━━━━━━━━━━━━━\nStatus: <b>{"Running" if active else "Ended" if e else "Not started"}</b>\n👥 Verified: {n}\n🔒 Required chats: {len(self.s.channels())}'
        if e: text+=f'\nStart: {stamp(e["start"])}\nEnd: {stamp(e["end"])}'
        rows=[[btn('🔒 Force-join settings','channels'),btn('🏆 Leaderboard','lb:0')],[btn('👥 Participants','users:0'),btn('💾 Backups','backup_menu')]]
        if e:
            total=self.s.db.execute('SELECT count(*) FROM players WHERE event=?',(e['id'],)).fetchone()[0]
            text+=f'\nPending verification: {total-n}\nValid invites: {sum(r["score"] for r in self.s.ranked(e["id"]))}'
        if not active: rows.insert(0,[btn('🚀 Start 7-day event','start_confirm')])
        rows.append(back()); self.send(uid,text,rows,message)
    def channels(self,uid,message=None):
        if uid!=self.owner: return
        rows=[]; text='🔒 <b>FORCE-JOIN SETTINGS</b>\n━━━━━━━━━━━━━━━━━━━━\n'
        for c in self.s.channels():
            mode={'direct':'Join','request':'Manual approval','auto':'Auto approve'}[c['mode']]
            text+=f'• {ESC(c["title"][:64])} · {mode}\n'
            rows.append([btn('➖ Remove '+c['title'][:35],f'rc:{c["id"]}')])
        if not self.s.channels(): text+='No required channels or groups configured.\n'
        text+='\nEditable during the event. Existing referral scores are retained.'
        rows.extend([[btn('➕ Add channel / group','addchannel')],[btn('‹ Owner panel','owner')]])
        self.send(uid,text,rows,message)
    def add_channel(self,uid,value,mode='direct'):
        if uid!=self.owner: return
        if mode not in ('direct','request','auto'): raise ValueError('Invalid join mode')
        parts=value.strip().split(maxsplit=1); cid=parts[0] if parts else ''
        if not (re.fullmatch(r'@[A-Za-z0-9_]{5,}',cid) or re.fullmatch(r'-\d+',cid)):
            raise ValueError('Use @username or a negative numeric chat ID.')
        chat=self.api.call('getChat',chat_id=cid)
        if chat.get('type') not in ('channel','supergroup','group'): raise ValueError('Only channels and groups are supported.')
        if len(self.s.channels())>=15 and not any(c['id']==str(chat['id']) for c in self.s.channels()): raise ValueError('Maximum 15 required chats. Remove one first.')
        member=self.api.call('getChatMember',chat_id=chat['id'],user_id=self.bot_id)
        if member['status'] not in ('creator','administrator'): raise ValueError('Make the bot an administrator first.')
        supplied=parts[1] if len(parts)>1 else ''
        if mode!='direct' or (not supplied and not chat.get('username')):
            if member['status']!='creator' and not member.get('can_invite_users'): raise ValueError('Enable the bot’s Invite Users permission to create private links or approve requests.')
            url=self.api.call('createChatInviteLink',chat_id=chat['id'],name='Premium League',creates_join_request=mode!='direct')['invite_link']
        else: url=supplied or 'https://t.me/'+chat['username']
        if not re.fullmatch(r'https://t\.me/(?:\+[A-Za-z0-9_-]+|joinchat/[A-Za-z0-9_-]+|[A-Za-z0-9_]+)',url): raise ValueError('Use a valid Telegram invite link.')
        self.s.add_channel(chat['id'],chat.get('title','Required chat'),url,mode); self.pending.pop(uid,None); self.channels(uid)
    def join_request(self,request):
        cid=str(request['chat']['id']); person=request['from']; uid=person['id']
        c=next((c for c in self.s.channels() if c['id']==cid),None)
        e=self.s.active()
        # Approve only active event participants using this bot's specific auto-approval link.
        if not c or c['mode']!='auto' or not e or person.get('is_bot') or not self.s.player(e['id'],uid): return
        if request.get('invite_link',{}).get('invite_link')!=c['url']: return
        try: self.api.call('approveChatJoinRequest',chat_id=cid,user_id=uid)
        except APIError as exc:
            if not self.is_member(cid,uid): raise exc
        # Do not award a referral here; the normal Verify path checks every required chat.
        try: self.api.call('sendMessage',chat_id=uid,text='✅ Your join request was approved. Open /start or tap Verify to complete membership verification.')
        except APIError as exc: logging.info('Join approval notification failed (%s)',exc.code)
    def backup(self,force=False):
        revision=self.s.revision()
        if not force and (revision<=self.backup_revision or (revision==0 and not self.s.current() and not self.s.channels()) or time.monotonic()<self.backup_retry): return False
        try:
            raw=self.s.snapshot()
            if len(raw)>BACKUP_LIMIT: raise ValueError('Snapshot exceeds 20 MB; use persistent storage')
            caption=f'{BACKUP_TAG}\nRevision: {revision}\nSHA256: {hashlib.sha256(raw).hexdigest()}'
            current=self.api.call('getChat',chat_id=self.owner).get('pinned_message')
            old=backup_info(current,self.bot_id,self.owner)
            # Refuse to overwrite a newer snapshot (e.g. a second running instance).
            if old and old[0]>revision: raise ValueError('Pinned backup is newer than local data; restart/recover before writing')
            if old and old[0]==revision and not force:
                self.backup_revision,self.backup_message=revision,old[3]; self.backup_error=None; return True
            result=self.api.call('sendDocument',chat_id=self.owner,caption=caption,disable_notification=True,protect_content=True,_document=raw)
            mid=result['message_id']
            self.api.call('pinChatMessage',chat_id=self.owner,message_id=mid,disable_notification=True)
            self.backup_revision,self.backup_message=revision,mid; self.backup_error=None
            if old and old[3]!=mid:
                try: self.api.call('unpinChatMessage',chat_id=self.owner,message_id=old[3])
                except APIError: pass
                try: self.api.call('deleteMessage',chat_id=self.owner,message_id=old[3])
                except APIError: pass
            return True
        except (APIError,ValueError,OSError,sqlite3.Error) as exc:
            self.backup_error=safe_error(exc); self.backup_retry=time.monotonic()+30
            logging.warning('Backup failed; will retry: %s',self.backup_error)
            return False
    def backup_menu(self,uid,message=None):
        if uid!=self.owner: return
        text=f'💾 <b>DATABASE BACKUPS</b>\nLocal revision: {self.s.revision()}\nPinned revision: {self.backup_revision if self.backup_revision>=0 else "None"}\nAutomatic after changed update batches. Restored on startup when newer or local data is missing.'
        if self.backup_error: text+='\nLast error: '+ESC(self.backup_error[:250])
        self.send(uid,text,[[btn('💾 Backup now','backup_now')],[btn('‹ Owner panel','owner')]],message)
    def users(self,uid,page=0,message=None):
        if uid!=self.owner: return
        e=self.s.current()
        if not e: return self.owner_panel(uid,message)
        people=self.s.db.execute('SELECT * FROM players WHERE event=? ORDER BY verified IS NULL,score DESC,score_at ASC,uid',(e['id'],)).fetchall()
        pages=max(1,math.ceil(len(people)/8)); page=max(0,min(page,pages-1)); rows=[]
        text='👥 <b>PARTICIPANTS · OWNER</b>\n'
        for p in people[page*8:page*8+8]:
            text+=f'{ESC(p["alias"])} · {p["score"]} · {"Verified" if p["verified"] is not None else "Pending"}\n'
            rows.append([btn(p['alias'][:28]+' · '+str(p['uid']),f'adminp:{p["code"]}:{page}')])
        nav=[]
        if page: nav.append(btn('‹ Previous',f'users:{page-1}'))
        if page+1<pages: nav.append(btn('Next ›',f'users:{page+1}'))
        if nav: rows.append(nav)
        rows.append([btn('‹ Owner panel','owner')]); self.send(uid,text,rows,message)
    def admin_profile(self,uid,code,page,message=None):
        if uid!=self.owner: return
        e=self.s.current(); p=self.s.by_code(e['id'],code) if e else None
        if not p: return self.users(uid,page,message)
        ref=self.s.by_code(e['id'],p['referrer']) if p['referrer'] else None
        invited=self.s.db.execute('SELECT count(*) FROM players WHERE event=? AND referrer=?',(e['id'],code)).fetchone()[0]
        text=f'👤 <b>OWNER PLAYER INSPECTION</b>\n{ESC(p["alias"])}\nTelegram ID: <code>{p["uid"]}</code>\nCode: <code>{code}</code>\nStatus: {"Verified" if p["verified"] is not None else "Pending"}\nValid referrals: {p["score"]}\nTotal registered invites: {invited}\nReferred by: {ESC(ref["alias"]) if ref else "None"}\nRegistered: {stamp(p["registered"])}'
        data,avatar=self.profile_data(uid,p,e)
        text+=f'\nUsername: {ESC(data["username"] or "Unavailable / none")}\nRank: {data["rank"]}\nPrize: {PRIZE}'
        self.send(uid,text,[[btn('‹ Participants',f'users:{page}')],[btn('‹ Owner panel','owner')]],message,card=lambda:profile_card(data,avatar))
    def finish(self):
        self.s.close_due(); e=self.s.current()
        if not e or not e['closed']: return
        p=self.s.by_code(e['id'],e['winner']) if e['winner'] else None
        if not e['owner_sent']:
            try:
                text='🏁 <b>EVENT COMPLETE</b>\n'+(f'Winner: {ESC(p["alias"])}\nTelegram ID: <code>{p["uid"]}</code>\nValid invites: {p["score"]}\nPlease review and manually gift 6 months Premium.' if p else 'No qualifying winner.')
                if p: text += '\n<a href="tg://user?id='+str(p['uid'])+'">Open winner profile (if available)</a>'
                self.send(self.owner,text,[[btn('🏆 Results','lb:0')]]); self.s.mark_sent(e['id'],'owner')
            except APIError as exc:
                if exc.code==403: self.s.mark_sent(e['id'],'owner')
                else: logging.warning('Owner notification will retry (%s)',exc.code)
        if p and not e['winner_sent']:
            try:
                self.send(p['uid'],'👑 <b>You won Premium League!</b>\nYou ranked #1. The organizer will review the result and arrange your 6-month Telegram Premium gift. Never send passwords, OTPs or payment.',[[btn('🏆 Results','lb:0')]]); self.s.mark_sent(e['id'],'winner')
            except APIError as exc:
                if exc.code==403: self.s.mark_sent(e['id'],'winner')
                else: logging.warning('Winner notification will retry (%s)',exc.code)
    def acknowledge(self, uid):
        result = self.api.call('sendMessage', chat_id=uid, text='💎 Premium League · Opening your dashboard…')
        return result.get('message_id') if isinstance(result, dict) else None
    def handle(self,u):
        if 'chat_join_request' in u: return self.join_request(u['chat_join_request'])
        q=u.get('callback_query'); msg=q.get('message',{}) if q else u.get('message',{})
        if msg.get('chat',{}).get('type')!='private':
            if q: self.api.call('answerCallbackQuery',callback_query_id=q['id'],text='Open the bot privately.')
            return
        person=q['from'] if q else msg.get('from',{}); uid=person.get('id'); mid=msg.get('message_id') if q else None
        if not uid or person.get('is_bot'): return
        e=self.s.current()
        if e and self.s.player(e['id'],uid): self.s.update_identity(e['id'],uid,person)
        if q:
            try: self.api.call('answerCallbackQuery',callback_query_id=q['id'])
            except APIError as exc: logging.warning('Callback acknowledgement failed: %s',safe_error(exc))
            d=q.get('data',''); self.pending.pop(uid,None)
            if d in ('owner','channels','addchannel','start_confirm','start_yes','backup_menu','backup_now') or d.startswith(('rc:','addmode:','users:','adminp:')):
                if uid!=self.owner: return
                if d=='owner': return self.owner_panel(uid,mid)
                if d=='channels': return self.channels(uid,mid)
                if d=='backup_menu': return self.backup_menu(uid,mid)
                if d=='backup_now':
                    self.backup(force=True); return self.backup_menu(uid,mid)
                if d.startswith('users:'): return self.users(uid,int(d.split(':')[1]),mid)
                if d.startswith('adminp:'):
                    _,code,page=d.split(':'); return self.admin_profile(uid,code,int(page),mid)
                if d=='addchannel':
                    return self.send(uid,'➕ <b>Choose join mode</b>\nDirect: normal join.\nManual: admins approve requests.\nAuto: bot approves registered event participants using its invite link.',[[btn('Direct join','addmode:direct')],[btn('Request · manual approval','addmode:request')],[btn('Request · auto approval','addmode:auto')],[btn('Cancel','channels')]],mid)
                if d.startswith('addmode:'):
                    mode=d.split(':')[1]
                    if mode not in ('direct','request','auto'): return
                    self.pending[uid]='channel:'+mode
                    return self.send(uid,'➕ <b>Add required chat</b>\nMake the bot an admin first. Send <code>@username</code> or a negative chat ID such as <code>-1001234567890</code>. For direct private joins you may append an existing invite URL; otherwise the bot creates one. For request modes, the bot creates its own approval link; enable Invite Users.',[[btn('Cancel','channels')]],mid)
                if d.startswith('rc:'): self.s.remove_channel(d[3:]); return self.channels(uid,mid)
                if d=='start_confirm': return self.send(uid,'Start a new 7-day event? The new event replaces the previous public leaderboard.',[[btn('✅ Confirm start','start_yes')],[btn('Cancel','owner')]],mid)
                if d=='start_yes':
                    if self.s.start() is None: return self.send(uid,'Cannot start: event already running or previous notifications are pending.',[[btn('‹ Owner panel','owner')]],mid)
                    return self.owner_panel(uid,mid)
            if d=='home': return self.home(uid,mid)
            if d=='verify': return self.enter(uid,message=mid,person=person)
            if d=='ref': return self.referral(uid,mid)
            if d=='me': return self.profile(uid,message=mid)
            if d in ('identity_ask','identity_on','identity_off'):
                e=self.s.current(); p=self.s.player(e['id'],uid) if e else None
                if not p or p['verified'] is None: return self.home(uid,mid)
                if d=='identity_ask':
                    return self.send(uid,'Show your Telegram display name, username and profile picture on leaderboard profiles? Other participants may save cards they receive. Your numeric ID stays private.',[[btn('Share name, username and photo','identity_on')],[btn('Cancel','me')]],mid)
                self.s.share_identity(e['id'],uid,d=='identity_on')
                return self.profile(uid,message=mid)
            if d=='rules': return self.rules(uid,mid)
            if d.startswith('lb:'): return self.leaderboard(uid,int(d[3:]),mid)
            if d.startswith('p:'):
                _,code,page=d.split(':'); return self.profile(uid,code,int(page),mid)
            if d=='rename':
                e=self.s.active(); p=self.s.player(e['id'],uid) if e else None
                if p and p['verified'] is not None:
                    self.pending[uid]='name'; return self.send(uid,'✏️ Send a nickname (2–24 characters). It will be visible to other participants. Avoid personal information.',[back()],mid)
            return
        if 'text' not in msg: return
        t=msg.get('text','').strip(); cmd=t.split(maxsplit=1)[0].split('@')[0] if t else ''
        if cmd=='/text' and uid in self.last_text:
            return self.api.call('sendMessage',chat_id=uid,text=self.last_text[uid],parse_mode='HTML',link_preview_options={'is_disabled':True})
        if cmd in ('/start', '/owner', '/ping'):
            logging.info('Received %s command',cmd)
        if cmd=='/ping':
            return self.api.call('sendMessage',chat_id=uid,text='✅ Premium League is online. Polling and text replies are working.')
        if cmd=='/start':
            self.pending.pop(uid,None); parts=t.split(maxsplit=1)
            mid=self.acknowledge(uid)
            return self.enter(uid,parts[1] if len(parts)>1 else None,message=mid,person=person)
        if cmd=='/owner' and uid==self.owner:
            self.pending.pop(uid,None); return self.owner_panel(uid,self.acknowledge(uid))
        if cmd=='/backup' and uid==self.owner:
            self.backup(force=True); return self.backup_menu(uid)
        if cmd=='/cancel': self.pending.pop(uid,None); return self.home(uid)
        if self.pending.get(uid,'').startswith('channel:') and uid==self.owner:
            try: return self.add_channel(uid,t,self.pending[uid].split(':')[1])
            except (ValueError,APIError) as exc: return self.send(uid,'⚠️ '+ESC(str(exc))+'\nTry again or /cancel.')
        if self.pending.get(uid)=='name':
            if not (2<=len(t)<=24 and all(c.isprintable() for c in t) and not any(c in t for c in '@<>')): return self.send(uid,'Choose a nickname of 2–24 printable characters without @ or angle brackets.')
            e=self.s.active()
            if e: self.s.rename(e['id'],uid,t)
            self.pending.pop(uid,None); return self.profile(uid)
        return self.home(uid)
    def run(self, heartbeat=None):
        self.api.call('deleteWebhook',drop_pending_updates=False); offset=None; first_poll=True
        logging.info('Webhook cleared; pending updates preserved')
        logging.info('Connected as @%s; polling startup', self.username)
        try: self.api.call('setMyCommands',commands=[{'command':'start','description':'Open Premium League'},{'command':'ping','description':'Check bot connection'},{'command':'text','description':'Read current card as text'},{'command':'cancel','description':'Cancel current input'}])
        except APIError as exc: logging.warning('Default command menu unavailable: %s',safe_error(exc))
        try:
            self.api.call('setMyCommands',scope={'type':'chat','chat_id':self.owner},commands=[{'command':'start','description':'Open Premium League'},{'command':'ping','description':'Check bot connection'},{'command':'owner','description':'Owner control panel'},{'command':'backup','description':'Save database to pinned chat'},{'command':'text','description':'Read current card as text'},{'command':'cancel','description':'Cancel current input'}])
        except APIError as exc: logging.warning('Owner command menu unavailable (%s); /owner still works',exc.code)
        self.backup()
        while True:
            try:
                args={'timeout':20,'allowed_updates':['message','callback_query','chat_join_request']}
                if offset is not None: args['offset']=offset
                updates=self.api.call('getUpdates',**args)
                if heartbeat: heartbeat()
                if first_poll:
                    logging.info('Polling connected successfully')
                    first_poll=False
                if updates: logging.info('Received %d Telegram update(s)',len(updates))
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
                try: self.finish()
                except Exception as exc: logging.error('Event maintenance failed: %s',safe_error(exc))
                self.backup()
                if heartbeat: heartbeat()
            except APIError as exc:
                logging.warning('Polling failed (%s): %s',exc.code,safe_error(exc))
                if exc.code in (401,404): raise
                if exc.code==409: logging.warning('Another polling process or webhook is active. Stop other copies of this bot.')
                time.sleep(5)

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

    def beat(self):
        with self._lock:
            self._last = self.clock()

    def ready(self):
        with self._lock:
            return self._last is not None and self.clock() - self._last <= self.max_age


def create_app(health):
    from flask import Flask, jsonify
    app = Flask(__name__)
    @app.get('/')
    @app.get('/health')
    def status():
        ready = health.ready()
        return jsonify(status='ok' if ready else 'unavailable'), 200 if ready else 503
    return app


def start_server(health):
    from waitress import create_server
    server = create_server(create_app(health), host='0.0.0.0', port=int(os.environ.get('PORT', '10000')), threads=2)
    thread = threading.Thread(target=server.run, name='health-http', daemon=True)
    thread.start()
    logging.info('HTTP health service listening on port %s', os.environ.get('PORT', '10000'))
    return server

# ENTRY POINT
def main():
    token = os.environ.get('BOT_TOKEN', '').strip()
    owner = os.environ.get('OWNER_ID', '8404630327').strip()
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+', token) or not owner.isdigit():
        raise SystemExit('Set BOT_TOKEN and numeric OWNER_ID environment variables first.')
    db_path = os.environ.get('DB_PATH', 'giveaway.sqlite3')
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    health = Health()
    server = start_server(health)
    store = None
    try:
        # SQLite is opened and used only by the main polling thread.
        api=Telegram(token)
        while True:
            try:
                me=api.call('getMe')
                state=restore_backup(api,me['id'],int(owner),db_path)
                break
            except APIError as exc:
                if exc.code in (401,404): raise SystemExit('Invalid or revoked BOT_TOKEN') from None
                logging.warning('Startup recovery retry: %s',safe_error(exc)); time.sleep(5)
            except (ValueError,sqlite3.Error,OSError) as exc:
                raise SystemExit('Startup backup recovery stopped: '+safe_error(exc)) from None
        store = Store(db_path)
        while True:
            try:
                bot = Bot(api, store, int(owner), glass=os.environ.get('GLASS_UI', '1') != '0',backup_state=state)
                bot.run(heartbeat=health.beat)
            except APIError as exc:
                if 'bot' in locals(): state=(bot.backup_revision,bot.backup_message)
                logging.error('Telegram startup/polling failure (%s): %s',exc.code,safe_error(exc))
                if exc.code in (401,404):
                    raise SystemExit('Invalid or revoked bot token. Set BOT_TOKEN in Render.') from None
                time.sleep(5)
    finally:
        if store is not None:
            store.db.close()
        server.close()


if __name__ == '__main__':
    main()
