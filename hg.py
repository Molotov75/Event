import os, sqlite3, re, secrets
from flask import Flask
from threading import Thread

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
    server = Thread(target=run, daemon=True)
    server.start()

from telegram import Update, InlineKeyboardButton as B, InlineKeyboardMarkup as K, ChatPermissions
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters
OWNER=int(os.environ['OWNER_ID']); GROUP=os.getenv('GROUP','@TensionArea'); CHANNEL=os.getenv('CHANNEL','@Fuctuals')
db=sqlite3.connect('event_v3.db'); db.row_factory=sqlite3.Row
db.executescript('''CREATE TABLE IF NOT EXISTS admins(uid INTEGER PRIMARY KEY); CREATE TABLE IF NOT EXISTS users(uid INTEGER PRIMARY KEY, ref INTEGER); CREATE TABLE IF NOT EXISTS teams(id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE, channel TEXT UNIQUE COLLATE NOCASE, leader INTEGER, status TEXT DEFAULT 'pending'); CREATE TABLE IF NOT EXISTS members(uid INTEGER PRIMARY KEY, team INTEGER); CREATE TABLE IF NOT EXISTS memes(id INTEGER PRIMARY KEY, uid INTEGER, team INTEGER, file TEXT, fingerprint TEXT UNIQUE, status TEXT DEFAULT 'pending', reviewer INTEGER); CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY,v TEXT);''')
def rows(q,*a): return db.execute(q,a).fetchall()
def one(q,*a): return db.execute(q,a).fetchone()
def put(q,*a):
 with db: return db.execute(q,a).lastrowid
def state(k,default=''): 
 r=one('SELECT v FROM state WHERE k=?',k); return r[0] if r else default
def setstate(k,v): put('INSERT OR REPLACE INTO state VALUES(?,?)',k,v)
def admins(): return {OWNER}|{r[0] for r in rows('SELECT uid FROM admins')}
def team(uid): return one('SELECT t.* FROM teams t JOIN members m ON m.team=t.id WHERE m.uid=?',uid)
def members(t): return [r[0] for r in rows('SELECT uid FROM members WHERE team=?',t)]
async def verified(bot,uid):
 try:
  for chat in (GROUP,CHANNEL):
   m=await bot.get_chat_member(chat,uid)
   if m.status not in ('member','administrator','creator') and not (m.status=='restricted' and m.is_member): return False
  return True
 except Exception: return False
async def eligible(bot,t):
 ids=members(t['id']); return t['status']=='approved' and len(ids)==4 and all([await verified(bot,i) for i in ids])
async def notify(bot,uid,text,**kw):
 try: await bot.send_message(uid,text,**kw)
 except Exception: pass
async def menu(m):
 await m.reply_text('Fuctuals — Meme Event',reply_markup=K([[B('Verify membership',callback_data='verify')],[B('Register team',callback_data='register'),B('Join team',callback_data='join')],[B('My team',callback_data='team'),B('Referrals',callback_data='ref')],[B('Submit meme',callback_data='submit'),B('Rules',callback_data='rules')]]))
async def start(u,c):
 uid=u.effective_user.id; m=u.effective_message
 if m.chat.type!='private': return
 arg=c.args[0] if c.args else ''; ref=None
 if arg.startswith('r_') and arg[2:].isdigit():
  x=int(arg[2:]); ref=x if x!=uid and team(x) else None
 put('INSERT OR IGNORE INTO users VALUES(?,?)',uid,ref)
 if arg.startswith('t_') and arg[2:].isdigit(): c.user_data['join']=arg[2:]
 await menu(m)
async def require(m,c,uid):
 if await verified(c.bot,uid): return True
 await m.reply_text('Join @Fuctuals and @TensionArea, then verify.',reply_markup=K([[B('Join Fuctuals',url='https://t.me/Fuctuals'),B('Join TensionArea',url='https://t.me/TensionArea')],[B('Verify',callback_data='verify')]])); return False
async def join(m,c,uid,key):
 if state('phase','waiting')!='waiting': return await m.reply_text('Registration closed.')
 t=one('SELECT * FROM teams WHERE id=?',key) if key.isdigit() else one('SELECT * FROM teams WHERE name=?',key)
 if not t or t['status']=='rejected' or team(uid) or len(members(t['id']))>=4: return await m.reply_text('Cannot join: invalid/full team or already registered.')
 put('INSERT INTO members VALUES(?,?)',uid,t['id']); await m.reply_text('Joined '+t['name'])
async def refcount(bot,t):
 ids=members(t); n=0
 for r in rows('SELECT uid,ref FROM users WHERE ref IS NOT NULL'):
  if r['ref'] in ids and r['uid'] not in ids and await verified(bot,r['uid']): n+=1
 return n
async def review_team(bot,t):
 for a in admins(): await notify(bot,a,f"Team {t['name']} {t['channel']} — leader {t['leader']}",reply_markup=K([[B('Approve',callback_data=f"ta:{t['id']}"),B('Reject',callback_data=f"tr:{t['id']}")]]))
async def review_meme(bot,a,r):
 t=one('SELECT * FROM teams WHERE id=?',r['team'])
 try: await bot.send_photo(a,r['file'],caption=f"Submission #{r['id']} via {t['channel']}",reply_markup=K([[B('Approve',callback_data=f"ma:{r['id']}"),B('Reject',callback_data=f"mr:{r['id']}")]]))
 except Exception: pass
async def callback(u,c):
 q=u.callback_query; await q.answer(); uid=q.from_user.id; m=q.message; action=q.data
 if ':' in action:
  if uid not in admins(): return
  op,key=action.split(':'); key=int(key)
  if op in ('ta','tr'):
   t=one('SELECT * FROM teams WHERE id=?',key)
   if not t or t['status']!='pending': return await m.reply_text('Already reviewed.')
   status='approved' if op=='ta' else 'rejected'; put('UPDATE teams SET status=? WHERE id=?',status,key); await notify(c.bot,t['leader'],'Team '+status); await q.edit_message_reply_markup(None); return
  r=one('SELECT * FROM memes WHERE id=?',key)
  if not r or r['status']!='pending': return await m.reply_text('Already reviewed.')
  t=one('SELECT * FROM teams WHERE id=?',r['team'])
  if op=='ma':
   if state('phase')!='active' or not await eligible(c.bot,t): return await m.reply_text('Event or team not eligible.')
   await c.bot.send_photo(GROUP,r['file'],caption='via '+t['channel'])
  status='approved' if op=='ma' else 'rejected'; put('UPDATE memes SET status=?,reviewer=? WHERE id=?',status,uid,key); await notify(c.bot,r['uid'],f'Meme #{key}: {status}'); await q.edit_message_reply_markup(None); return
 if action=='rules': return await m.reply_text('Four members per team. Join both communities. Submit images privately. Approved memes only. Two verified referrals = one extra team entry. Prize: 3 months Premium for winning team.')
 if not await require(m,c,uid): return
 put('INSERT OR IGNORE INTO users VALUES(?,NULL)',uid)
 if action=='verify':
  await m.reply_text('Membership verified.')
  if 'join' in c.user_data: await join(m,c,uid,c.user_data.pop('join'))
 elif action=='register':
  if team(uid) or state('phase','waiting')!='waiting': return await m.reply_text('Already registered or registration closed.')
  c.user_data['step']='name'; await m.reply_text('Enter team name (letters, numbers, spaces, up to 32 characters).')
 elif action=='join': c.user_data['step']='join'; await m.reply_text('Enter team name or invitation code.')
 elif action=='submit': await m.reply_text('Send your meme as a photo in this chat.')
 elif action in ('team','ref'):
  t=team(uid)
  if not t: return await m.reply_text('Register or join a team first.')
  botname=(await c.bot.get_me()).username
  if action=='team': await m.reply_text(f"{t['name']} {t['channel']} — {len(members(t['id']))}/4 — {t['status']}\nInvite: https://t.me/{botname}?start=t_{t['id']}")
  else:
   n=await refcount(c.bot,t); await m.reply_text(f'https://t.me/{botname}?start=r_{uid}\nTeam valid referrals: {n}\nEntries: {1+n//2}')
async def incoming(u,c):
 m=u.effective_message; uid=u.effective_user.id
 if m.chat.type!='private' or not await require(m,c,uid): return
 if m.photo:
  t=team(uid)
  if state('phase')!='active' or not t or not await eligible(c.bot,t): return await m.reply_text('Only complete approved teams can submit during the active event.')
  p=m.photo[-1]
  try: key=put('INSERT INTO memes(uid,team,file,fingerprint) VALUES(?,?,?,?)',uid,t['id'],p.file_id,p.file_unique_id)
  except sqlite3.IntegrityError: return await m.reply_text('Duplicate image.')
  r=one('SELECT * FROM memes WHERE id=?',key)
  for a in admins(): await review_meme(c.bot,a,r)
  return await m.reply_text(f'Submission #{key} queued for review.')
 step=c.user_data.get('step'); val=(m.text or '').strip()
 if step=='join': c.user_data.pop('step'); return await join(m,c,uid,val)
 if step=='name':
  if not re.fullmatch(r'[A-Za-z0-9 _-]{1,32}',val): return await m.reply_text('Invalid name. Try again.')
  c.user_data.update(step='channel',name=val); return await m.reply_text('Enter your public team channel @username. Add this bot as a channel admin for verification.')
 if step=='channel':
  if team(uid) or state('phase','waiting')!='waiting': return await m.reply_text('Registration unavailable.')
  try:
   ch=await c.bot.get_chat(val); cm=await c.bot.get_chat_member(ch.id,uid)
   if ch.type!='channel' or not ch.username or cm.status not in ('creator','administrator'): raise ValueError()
  except Exception: return await m.reply_text('Cannot verify channel ownership/admin status. Try again.')
  try:
   with db:
    key=db.execute('INSERT INTO teams(name,channel,leader) VALUES(?,?,?)',(c.user_data['name'],'@'+ch.username,uid)).lastrowid; db.execute('INSERT INTO members VALUES(?,?)',(uid,key))
  except sqlite3.IntegrityError: return await m.reply_text('Team name or channel already used. Restart registration.')
  c.user_data.clear(); await review_team(c.bot,one('SELECT * FROM teams WHERE id=?',key)); await m.reply_text('Team registered, pending approval. Use My Team for invite link.')
async def admin(u,c):
 m=u.effective_message; uid=u.effective_user.id
 if m.chat.type!='private' or uid not in admins(): return
 cmd=m.text.split()[0].split('@')[0]; args=c.args
 if cmd in ('/addadmin','/removeadmin'):
  if uid!=OWNER or len(args)!=1 or not args[0].isdigit(): return await m.reply_text('Owner only; supply numeric user ID.')
  put('INSERT OR IGNORE INTO admins VALUES(?)' if cmd=='/addadmin' else 'DELETE FROM admins WHERE uid=?',int(args[0])); return await m.reply_text('Admin list updated. Admin must start the bot.')
 if cmd=='/admins': return await m.reply_text(', '.join(map(str,admins())))
 if cmd=='/lock': await c.bot.set_chat_permissions(GROUP,ChatPermissions.no_permissions()); return await m.reply_text('Group locked.')
 if cmd=='/pending':
  for t in rows("SELECT * FROM teams WHERE status='pending'"): await review_team(c.bot,t)
  for r in rows("SELECT * FROM memes WHERE status='pending'"): await review_meme(c.bot,uid,r)
  return
 if cmd=='/stats':
  report=rows("SELECT t.name,COUNT(m.id) AS n FROM teams t LEFT JOIN memes m ON m.team=t.id AND m.status='approved' GROUP BY t.id")
  return await m.reply_text('\n'.join(f"{r['name']}: {r['n']} approved" for r in report) or 'No teams')
 if cmd in ('/pause','/resume','/end'):
  phase=state('phase','waiting'); target={'/pause':'paused','/resume':'active','/end':'ended'}[cmd]
  if phase not in ('active','paused'): return await m.reply_text('Event not running.')
  setstate('phase',target); return await m.reply_text(target)
 if cmd in ('/draw','/winner'):
  if state('phase')!='ended' or state('winner'): return await m.reply_text('End event first; winner must not already exist.')
  pool=[]
  for t in rows('SELECT * FROM teams'):
   if await eligible(c.bot,t) and one("SELECT 1 FROM memes WHERE team=? AND status='approved'",t['id']): pool.append((t,1+await refcount(c.bot,t)//2))
  if not pool: return await m.reply_text('No eligible teams.')
  if cmd=='/winner':
   t=next((t for t,w in pool if t['name'].casefold()==' '.join(args).casefold()),None)
   if not t: return await m.reply_text('Unknown or ineligible team.')
  else:
   n=secrets.randbelow(sum(w for t,w in pool))
   for t,w in pool:
    if n<w: break
    n-=w
  await c.bot.send_message(GROUP,f"🏆 Winner: {t['name']} — {t['channel']}\nPrize: 3 months Telegram Premium!"); setstate('winner',str(t['id'])); await m.reply_text('Winner announced. Gift Premium manually.')
async def tick(c):
 if state('phase','waiting')=='waiting' and await c.bot.get_chat_member_count(GROUP)>=40:
  await c.bot.send_message(GROUP,'🏆 Meme event started! Submit memes privately to the bot.'); setstate('phase','active')
app=Application.builder().token(os.environ['BOT_TOKEN']).concurrent_updates(False).build()
app.add_handler(CommandHandler('start',start)); app.add_handler(CommandHandler(['addadmin','removeadmin','admins','lock','pending','stats','pause','resume','end','draw','winner'],admin)); app.add_handler(CallbackQueryHandler(callback)); app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (filters.PHOTO|filters.TEXT) & ~filters.COMMAND,incoming)); app.job_queue.run_repeating(tick,60,first=5)
if __name__ == "__main__":
    keep_alive()
    app.run_polling()
