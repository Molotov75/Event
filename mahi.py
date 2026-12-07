"""Single-file Telegram link bot with SQLite and Render HTTP health checks.
Install: pip install -r requirements.txt
Environment: BOT_TOKEN, ADMIN_IDS, optional DB_PATH and PORT.
Run: python bot.py
"""
import logging
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from telegram import BotCommand, BotCommandScopeChat, InlineKeyboardButton as Button, InlineKeyboardMarkup as Keyboard
from telegram.error import TelegramError
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

from threading import Thread

import json
import secrets
import sqlite3

DEFAULTS = {
    'welcome': 'Welcome! Open a shared link to retrieve its content. Use /help for commands.',
    'join_text': 'Please join the required channels, then tap Verify membership.',
    'verify_button': '✅ Verify membership',
    'open_button': '🔗 Open destination',
    'missing_text': 'This link does not exist or has been removed.',
    'delivered_text': 'Here is your requested content:',
    'force_join': 'on',
}
CODE_RE = re.compile(r'[A-Za-z0-9_-]{3,48}\Z')


def validate_url(value):
    if not isinstance(value, str) or not value or len(value) > 1800 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value) or '\\' in value:
        raise ValueError('Enter one valid HTTP or HTTPS URL, up to 1800 characters.')
    try:
        p = urlsplit(value)
        if p.scheme not in ('http', 'https') or not p.hostname or p.username is not None or p.password is not None:
            raise ValueError()
        _ = p.port
        if any(c in p.hostname for c in '%/\\') or '.' not in p.hostname:
            raise ValueError()
    except ValueError:
        raise ValueError('Use an HTTP(S) URL with a valid domain and no embedded credentials.') from None
    return value


def validate_join_url(value):
    validate_url(value)
    p = urlsplit(value)
    if p.scheme != 'https' or p.netloc.lower() != 't.me' or p.query or p.fragment or not re.fullmatch(r'/(?:[A-Za-z0-9_]{5,}|\+[A-Za-z0-9_-]+|joinchat/[A-Za-z0-9_-]+)', p.path):
        raise ValueError('Use a Telegram public channel or invite link (https://t.me/...).')
    return value


def member_is_joined(member):
    return member.status in ('creator', 'administrator', 'member') or (member.status == 'restricted' and bool(getattr(member, 'is_member', False)))


class Store:
    def __init__(self, path):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript('''
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS channels(id INTEGER PRIMARY KEY,title TEXT NOT NULL,url TEXT NOT NULL,required INTEGER NOT NULL,source INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS links(code TEXT PRIMARY KEY,kind TEXT NOT NULL,payload TEXT NOT NULL,owner INTEGER NOT NULL,editable INTEGER NOT NULL,opens INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,banned INTEGER NOT NULL DEFAULT 0);
        ''')
        self.conn.commit()

    def close(self):
        self.conn.close()

    def setting(self, key):
        r = self.conn.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
        return r['value'] if r else DEFAULTS.get(key, '')

    def set(self, key, value):
        with self.conn:
            self.conn.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, str(value)))

    def reset(self, key):
        with self.conn:
            self.conn.execute('DELETE FROM settings WHERE key=?', (key,))

    def channels(self, role=None):
        clause = {'required': ' WHERE required=1', 'source': ' WHERE source=1', None: ''}[role]
        return self.conn.execute('SELECT * FROM channels' + clause + ' ORDER BY title,id').fetchall()

    def add_channel(self, chat_id, title, url, role):
        if role not in ('required', 'source'):
            raise ValueError('Invalid channel role.')
        with self.conn:
            old = self.conn.execute('SELECT * FROM channels WHERE id=?', (chat_id,)).fetchone()
            req = int(role == 'required' or bool(old and old['required']))
            src = int(role == 'source' or bool(old and old['source']))
            self.conn.execute('INSERT INTO channels VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,url=excluded.url,required=excluded.required,source=excluded.source', (chat_id,title,url,req,src))

    def remove_channel(self, chat_id, role):
        if role not in ('required','source','all'):
            raise ValueError('Invalid role.')
        with self.conn:
            if role == 'all':
                self.conn.execute('DELETE FROM channels WHERE id=?', (chat_id,))
            else:
                self.conn.execute('UPDATE channels SET '+role+'=0 WHERE id=?', (chat_id,))
                self.conn.execute('DELETE FROM channels WHERE required=0 AND source=0')

    def create(self, kind, payload, owner, editable=False, alias=None):
        if kind not in ('url','messages'):
            raise ValueError('Invalid link type.')
        if alias and not CODE_RE.fullmatch(alias):
            raise ValueError('Alias must contain 3–48 letters, numbers, underscores or hyphens.')
        for _ in range(10):
            code = alias or secrets.token_urlsafe(9)
            try:
                with self.conn:
                    self.conn.execute('INSERT INTO links(code,kind,payload,owner,editable) VALUES(?,?,?,?,?)', (code,kind,json.dumps(payload),owner,int(editable)))
                return code
            except sqlite3.IntegrityError:
                if alias:
                    raise ValueError('That alias is already taken.') from None
        raise RuntimeError('Could not generate a unique code.')

    def get(self, code):
        r = self.conn.execute('SELECT * FROM links WHERE code=?', (code,)).fetchone()
        return dict(r, payload=json.loads(r['payload'])) if r else None

    def replace(self, code, kind, payload):
        with self.conn:
            c = self.conn.execute('UPDATE links SET payload=? WHERE code=? AND kind=? AND editable=1', (json.dumps(payload),code,kind))
            return c.rowcount == 1

    def delete(self, code):
        with self.conn:
            return self.conn.execute('DELETE FROM links WHERE code=?', (code,)).rowcount == 1

    def opened(self, code):
        with self.conn:
            self.conn.execute('UPDATE links SET opens=opens+1 WHERE code=?', (code,))

    def recent(self, limit=15):
        return self.conn.execute('SELECT code,kind,editable,opens FROM links ORDER BY rowid DESC LIMIT ?', (limit,)).fetchall()

    def user(self, uid):
        with self.conn:
            self.conn.execute('INSERT OR IGNORE INTO users(id) VALUES(?)', (uid,))
        return bool(self.conn.execute('SELECT banned FROM users WHERE id=?', (uid,)).fetchone()['banned'])

    def ban(self, uid, banned):
        with self.conn:
            self.conn.execute('INSERT INTO users VALUES(?,?) ON CONFLICT(id) DO UPDATE SET banned=excluded.banned', (uid,int(banned)))

    def stats(self):
        return tuple(self.conn.execute(sql).fetchone()[0] for sql in ('SELECT count(*) FROM users','SELECT count(*) FROM users WHERE banned=1','SELECT count(*) FROM links','SELECT coalesce(sum(opens),0) FROM links'))


# HTTP health service




def create_health_app(is_ready):
    from flask import Flask, jsonify
    web = Flask(__name__)

    @web.get('/')
    @web.get('/health')
    def health():
        ready = bool(is_ready())
        return jsonify(status='ok' if ready else 'starting_or_stopping'), 200 if ready else 503

    return web


class HealthServer:
    def __init__(self, port, is_ready):
        from werkzeug.serving import make_server
        # Bind synchronously so a port conflict fails deployment visibly.
        self.server = make_server('0.0.0.0', port, create_health_app(is_ready), threaded=True)
        self.thread = Thread(target=self.server.serve_forever, name='health-http', daemon=True)

    def start(self):
        self.thread.start()
        LOG.info('HTTP health endpoint listening on port %s', self.server.server_port)

    def close(self):
        if self.thread.is_alive():
            self.server.shutdown()
            self.thread.join(timeout=5)
        self.server.server_close()


# Telegram handlers
load_dotenv()
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logging.getLogger('httpx').setLevel(logging.WARNING)  # Do not log token-bearing HTTP URLs.
LOG = logging.getLogger('linkbot')
MAX_MESSAGES = 30
MAX_REQUIRED = 10
USER_COMMANDS = [('start','Open bot or shared link'),('help','Show help')]
ADMIN_COMMANDS = [('admin','Open control panel'),('shortener','Create a short URL'),('genlink','Store one or more messages'),('universal_link','Create reusable message link'),('special_link','Create editable message link'),('batch','Store a range from a source channel'),('settings','Customize bot'),('channels','Manage channels'),('storage','Set archive channel'),('done','Finish storing messages'),('cancel','Cancel current task'),('links','Show recent links'),('editlink','Replace an editable link'),('delete','Remove a link'),('stats','Show statistics'),('ban','Block a user'),('unban','Unblock a user'),('brand','Customize Telegram branding'),('reset','Restore a default setting')]


def db(c): return c.application.bot_data['db']
def admins(c): return c.application.bot_data['admins']
def share(c, code): return f'https://t.me/{c.bot.username}?start={code}'
def markup(rows): return Keyboard(rows)
def chat_ref(s): return int(s) if re.fullmatch(r'-?\d+', s) else s


async def allowed(u,c,admin=False):
    if not u.effective_chat or u.effective_chat.type != 'private' or not u.effective_user:
        return False
    uid = u.effective_user.id
    m = u.effective_message
    if db(c).user(uid) and uid not in admins(c):
        await m.reply_text('Access denied.')
        return False
    if admin and uid not in admins(c):
        await m.reply_text('This command is restricted to administrators.')
        return False
    return True


async def reply(u,text,**kw):
    return await u.effective_message.reply_text(text, **kw)


async def missing_channels(c,uid):
    if db(c).setting('force_join') != 'on':
        return []
    missing = []
    for ch in db(c).channels('required'):
        try:
            member = await c.bot.get_chat_member(ch['id'],uid)
            if not member_is_joined(member):
                missing.append(ch)
        except TelegramError:
            # Fail closed: a permission or API error never unlocks content.
            LOG.warning('Membership check failed for channel %s',ch['id'])
            missing.append(ch)
    return missing


async def deliver(u,c,code):
    if not CODE_RE.fullmatch(code):
        await reply(u,db(c).setting('missing_text')); return
    link = db(c).get(code)
    if not link:
        await reply(u,db(c).setting('missing_text')); return
    missing = await missing_channels(c,u.effective_user.id)
    if missing:
        rows = [[Button('Join '+ch['title'][:55],url=ch['url'])] for ch in missing]
        rows.append([Button(db(c).setting('verify_button'),callback_data='v:'+code)])
        await reply(u,db(c).setting('join_text'),reply_markup=markup(rows)); return
    if link['kind'] == 'url':
        url = link['payload']
        await reply(u,f"{db(c).setting('delivered_text')}\n\nDestination: {url}",reply_markup=markup([[Button(db(c).setting('open_button'),url=url)]]),disable_web_page_preview=True)
    else:
        await reply(u,db(c).setting('delivered_text'))
        failed = 0
        for chat_id,msg_id in link['payload']:
            try:
                await c.bot.copy_message(u.effective_chat.id,chat_id,msg_id)
            except TelegramError:
                failed += 1
        if failed:
            await reply(u,f'{failed} stored message(s) could not be delivered. Contact the bot administrator.')
            if failed == len(link['payload']): return
    db(c).opened(code)


async def start(u,c):
    if not await allowed(u,c): return
    if c.args:
        await deliver(u,c,c.args[0]); return
    rows = [[Button('Help',callback_data='help')]]
    if u.effective_user.id in admins(c): rows.append([Button('Admin panel',callback_data='a:home')])
    await reply(u,db(c).setting('welcome'),reply_markup=markup(rows))


async def help_cmd(u,c):
    if not await allowed(u,c): return
    msg = 'Open a shared bot link, join any required channels, then verify membership. The bot displays the destination before you open it.'
    if u.effective_user.id in admins(c):
        msg += '\n\nAdmin commands:\n'+'\n'.join('/'+cmd+' — '+desc for cmd,desc in ADMIN_COMMANDS)
    await reply(u,msg)


async def panel(u,c,page='home'):
    if not await allowed(u,c,True): return
    s=db(c)
    if page=='home':
        rows=[[Button('🔗 Shorten URL',callback_data='a:short'),Button('📦 Store messages',callback_data='a:gen')],[Button('📢 Channels',callback_data='a:channels'),Button('⚙️ Settings',callback_data='a:settings')],[Button('📊 Stats',callback_data='a:stats'),Button('🗂 Links',callback_data='a:links')],[Button('🗄 Archive / batch',callback_data='a:storage'),Button('👤 Moderation',callback_data='a:moderation')]]
        await reply(u,'Admin control panel',reply_markup=markup(rows))
    elif page=='settings':
        rows=[[Button('Force join: '+s.setting('force_join').upper(),callback_data='a:toggle')]]
        rows += [[Button(k.replace('_',' ').title(),callback_data='a:set:'+k)] for k in DEFAULTS if k!='force_join']
        rows += [[Button('Bot branding',callback_data='a:brand'),Button('Back',callback_data='a:home')]]
        await reply(u,'Customize bot messages and buttons. Tap a setting to change it. Use /reset KEY to restore a default.',reply_markup=markup(rows))
    elif page=='channels':
        lines=['Required channels and source channels:']
        for ch in s.channels()[:40]:
            roles=', '.join(k for k in ('required','source') if ch[k])
            lines.append(f"{ch['id']} | {ch['title'][:60]} | {roles}")
        if len(lines)==1: lines.append('No channels configured.')
        rows=[[Button('Add required',callback_data='a:add:required'),Button('Add source',callback_data='a:add:source')],[Button('Remove channel role',callback_data='a:remove'),Button('Back',callback_data='a:home')]]
        await reply(u,'\n'.join(lines)[:3900],reply_markup=markup(rows))
    elif page=='stats':
        users,banned,links,opens=s.stats()
        await reply(u,f'Users: {users}\nBanned users: {banned}\nActive links: {links}\nSuccessful deliveries: {opens}')
    elif page=='links':
        lines=[f"{r['code']} | {r['kind']} | opens: {r['opens']} | {'editable' if r['editable'] else 'fixed'}\n{share(c,r['code'])}" for r in s.recent()]
        await reply(u,('\n\n'.join(lines) or 'No links yet.')[:4000],disable_web_page_preview=True)
    elif page=='storage':
        await reply(u,f"Archive channel: {s.setting('archive_id') or 'not configured'}\n\n/storage @channel_or_id\n/batch @source_or_id FIRST_ID LAST_ID\nAdd the source channel under Channels first. The bot must be an admin in both channels.")
    elif page=='moderation':
        await reply(u,'/ban USER_ID\n/unban USER_ID\nOnly configured administrators can use these commands.')
    elif page=='brand':
        await reply(u,'/brand name Your bot name\n/brand description Your full description\n/brand about Your short description\nChange profile photo and username using BotFather.')


async def create_short(u,c,text):
    parts=text.split()
    if len(parts) not in (1,2):
        await reply(u,'Usage: /shortener https://example.com [alias]'); return False
    try:
        url=validate_url(parts[0])
        code=db(c).create('url',url,u.effective_user.id,True,parts[1] if len(parts)==2 else None)
    except ValueError as e:
        await reply(u,str(e)); return False
    await reply(u,'Your short link:\n'+share(c,code),disable_web_page_preview=True); return True


async def shortener(u,c):
    if not await allowed(u,c,True): return
    if c.args: await create_short(u,c,' '.join(c.args))
    else:
        c.user_data['task']={'mode':'short'}
        await reply(u,'Send an HTTP(S) URL and optionally an alias separated by a space. /cancel to exit.')


async def resolve_channel(c,reference):
    ch=await c.bot.get_chat(chat_ref(reference))
    if ch.type!='channel': raise ValueError('Only Telegram channels are supported.')
    me=await c.bot.get_chat_member(ch.id,c.bot.id)
    if me.status not in ('administrator','creator'): raise ValueError('Add the bot as a channel administrator first.')
    return ch,me


async def add_channel(u,c,text,role):
    parts=text.split()
    if not 1<=len(parts)<=2:
        await reply(u,'Send @channel_or_numeric_id [https://t.me/invite].'); return False
    try:
        ch,_=await resolve_channel(c,parts[0])
        if role=='required' and len(db(c).channels('required'))>=MAX_REQUIRED and not any(r['id']==ch.id for r in db(c).channels('required')):
            raise ValueError(f'Maximum {MAX_REQUIRED} required channels.')
        url=validate_join_url(parts[1]) if len(parts)==2 else ('https://t.me/'+ch.username if ch.username else '')
        if role=='required' and not url:
            raise ValueError('For a private required channel, supply its invite link.')
        if ch.username and role=='required' and urlsplit(url).path.lstrip('/').lower()!=ch.username.lower() and not urlsplit(url).path.startswith(('/+','/joinchat/')):
            raise ValueError('The public join URL must match the channel username.')
        old=next((r for r in db(c).channels() if r['id']==ch.id),None)
        if role=='source' and old and old['required']:
            url=old['url']  # Adding a source role must not change its required invite link.
        db(c).add_channel(ch.id,ch.title or str(ch.id),url,role)
    except (TelegramError,ValueError) as e:
        await reply(u,str(e) if isinstance(e,ValueError) else 'Cannot access channel. Check ID, bot admin rights and invite link.'); return False
    await reply(u,f'Added {ch.title} as {role}. ID: {ch.id}'); return True


async def channel_cmd(u,c):
    if not await allowed(u,c,True): return
    if not c.args: await panel(u,c,'channels'); return
    action=c.args[0]
    if action in ('required','source'):
        await add_channel(u,c,' '.join(c.args[1:]),action)
    elif action=='remove': await remove_channel(u,c,' '.join(c.args[1:]))
    else: await reply(u,'/channels required @channel [invite]\n/channels source @channel\n/channels remove CHAT_ID required|source|all')


async def remove_channel(u,c,text):
    try:
        uid,role=text.split(); db(c).remove_channel(int(uid),role)
    except ValueError:
        await reply(u,'Send numeric CHAT_ID followed by required, source or all.'); return False
    await reply(u,'Channel role removed.'); return True


async def storage(u,c):
    if not await allowed(u,c,True): return
    if len(c.args)!=1:
        await panel(u,c,'storage'); return
    try:
        ch,me=await resolve_channel(c,c.args[0])
        if me.status!='creator' and not getattr(me,'can_post_messages',False):
            raise ValueError('Grant the bot permission to post messages in the archive.')
        if getattr(ch,'has_protected_content',False):
            raise ValueError('Choose an archive channel without protected content enabled.')
        db(c).set('archive_id',ch.id)
    except (TelegramError,ValueError) as e:
        await reply(u,str(e) if isinstance(e,ValueError) else 'Could not access the archive channel.'); return
    await reply(u,f'Archive configured: {ch.title} ({ch.id}). Keep this channel private and retain its stored posts.')


async def begin_messages(u,c,editable=False,replace=None):
    if not db(c).setting('archive_id'):
        await reply(u,'Configure a private archive with /storage first.'); return
    c.user_data['task']={'mode':'collect','items':[],'editable':editable,'replace':replace,'archive':int(db(c).setting('archive_id'))}
    await reply(u,f'Send or forward up to {MAX_MESSAGES} messages, files, or media. /done creates the link; /cancel exits. Only share content you have permission to distribute.')


async def genlink(u,c):
    if await allowed(u,c,True): await begin_messages(u,c,editable=u.effective_message.text.split()[0].split('@')[0]=='/special_link')


async def done(u,c):
    if not await allowed(u,c,True): return
    t=c.user_data.get('task',{})
    if t.get('mode')!='collect' or not t['items']:
        await reply(u,'No collected messages. Use /genlink first.'); return
    if t['replace']:
        code=t['replace']
        if not db(c).replace(code,'messages',t['items']):
            await reply(u,'Link no longer exists or is not editable.'); return
    else: code=db(c).create('messages',t['items'],u.effective_user.id,t['editable'])
    c.user_data.pop('task',None)
    await reply(u,'Message link:\n'+share(c,code),disable_web_page_preview=True)


async def batch(u,c):
    if not await allowed(u,c,True): return
    try:
        ref,first,last=c.args; first,last=int(first),int(last)
        if first<1 or not 1<=last-first+1<=MAX_MESSAGES: raise ValueError()
        archive=int(db(c).setting('archive_id'))
    except ValueError:
        await reply(u,f'Configure /storage, then /batch @source_or_id FIRST_ID LAST_ID (maximum {MAX_MESSAGES} posts).'); return
    try:
        ch,_=await resolve_channel(c,ref)
        if not any(r['id']==ch.id for r in db(c).channels('source')): raise ValueError('Add this channel as a source first.')
        if ch.id==archive: raise ValueError('Source and archive must be different channels.')
        if getattr(ch,'has_protected_content',False): raise ValueError('Protected source content is not supported.')
    except (ValueError,TelegramError) as e:
        await reply(u,str(e) if isinstance(e,ValueError) else 'Could not access source channel.'); return
    items=[]; skipped=0
    for i in range(first,last+1):
        try:
            m=await c.bot.copy_message(archive,ch.id,i); items.append([archive,m.message_id])
        except TelegramError: skipped+=1
    if not items:
        await reply(u,'No messages could be copied.'); return
    code=db(c).create('messages',items,u.effective_user.id)
    await reply(u,f'Copied {len(items)} messages; skipped {skipped} unavailable or unsupported posts.\n{share(c,code)}',disable_web_page_preview=True)


async def editlink(u,c):
    if not await allowed(u,c,True): return
    if not c.args:
        await reply(u,'/editlink CODE [NEW_URL] — omit NEW_URL for editable message links.'); return
    code=c.args[0]; link=db(c).get(code)
    if not link or not link['editable']:
        await reply(u,'Link not found or not editable.'); return
    if link['kind']=='messages':
        await begin_messages(u,c,True,code); return
    if len(c.args)!=2:
        await reply(u,'/editlink CODE NEW_URL'); return
    try: url=validate_url(c.args[1])
    except ValueError as e: await reply(u,str(e)); return
    db(c).replace(code,'url',url)
    await reply(u,'Updated: '+share(c,code),disable_web_page_preview=True)


async def delete(u,c):
    if not await allowed(u,c,True): return
    if len(c.args)!=1: await reply(u,'/delete CODE'); return
    await reply(u,'Link removed.' if db(c).delete(c.args[0]) else 'Link not found.')


async def moderation(u,c):
    if not await allowed(u,c,True): return
    cmd=u.effective_message.text.split()[0].split('@')[0]
    try:
        uid=int(c.args[0])
        if len(c.args)!=1 or uid<=0 or uid in admins(c): raise ValueError()
    except (IndexError,ValueError):
        await reply(u,f'{cmd} USER_ID (non-admin positive numeric ID)'); return
    db(c).ban(uid,cmd=='/ban'); await reply(u,'User blocked.' if cmd=='/ban' else 'User unblocked.')


async def cancel(u,c):
    if not await allowed(u,c,True): return
    c.user_data.pop('task',None); await reply(u,'Cancelled. Previously copied archive posts remain in the archive.')


async def reset(u,c):
    if not await allowed(u,c,True): return
    if len(c.args)!=1 or c.args[0] not in DEFAULTS:
        await reply(u,'/reset KEY\nKeys: '+', '.join(DEFAULTS)); return
    db(c).reset(c.args[0]); await reply(u,'Default restored.')


async def brand(u,c):
    if not await allowed(u,c,True): return
    if len(c.args)<2 or c.args[0] not in ('name','description','about'):
        await panel(u,c,'brand'); return
    key=c.args[0]; value=' '.join(c.args[1:]); limit={'name':64,'description':512,'about':120}[key]
    if len(value)>limit: await reply(u,f'Maximum {limit} characters.'); return
    try:
        if key=='name': await c.bot.set_my_name(value)
        elif key=='description': await c.bot.set_my_description(value)
        else: await c.bot.set_my_short_description(value)
    except TelegramError:
        await reply(u,'Telegram rejected the branding change.'); return
    await reply(u,'Bot branding updated.')


async def callback(u,c):
    q=u.callback_query
    await q.answer()
    data=q.data or ''
    if data=='help': await help_cmd(u,c); return
    if data.startswith('v:'):
        if await allowed(u,c): await deliver(u,c,data[2:])
        return
    if not data.startswith('a:') or not await allowed(u,c,True): return
    action=data[2:]
    if action in ('home','settings','channels','stats','links','storage','moderation','brand'):
        await panel(u,c,action)
    elif action=='toggle':
        s=db(c); s.set('force_join','off' if s.setting('force_join')=='on' else 'on'); await panel(u,c,'settings')
    elif action=='short':
        c.user_data['task']={'mode':'short'}; await reply(u,'Send URL [optional alias]. /cancel to exit.')
    elif action=='gen': await begin_messages(u,c)
    elif action.startswith('set:') and action[4:] in DEFAULTS and action[4:]!='force_join':
        key=action[4:]; c.user_data['task']={'mode':'setting','key':key}
        await reply(u,f"Current {key}:\n{db(c).setting(key)}\n\nSend the replacement text or /cancel.")
    elif action in ('add:source','add:required'):
        c.user_data['task']={'mode':'add','role':action.split(':')[1]}
        await reply(u,'Send @channel or numeric channel ID. For private required channels append the invite URL. /cancel to exit.')
    elif action=='remove':
        c.user_data['task']={'mode':'remove'}; await reply(u,'Send CHAT_ID required|source|all. /cancel to exit.')


async def receive(u,c):
    if not await allowed(u,c): return
    if u.effective_user.id not in admins(c): return
    t=c.user_data.get('task')
    if not t: return
    mode=t['mode']; m=u.effective_message; text=m.text or ''
    if mode=='collect':
        if len(t['items'])>=MAX_MESSAGES:
            await reply(u,'Limit reached. Use /done.'); return
        if getattr(m,'has_protected_content',False):
            await reply(u,'Protected messages are not supported.'); return
        try:
            copied=await c.bot.copy_message(t['archive'],m.chat_id,m.message_id)
        except TelegramError:
            await reply(u,'Could not copy this message. Check archive permissions or message type.'); return
        t['items'].append([t['archive'],copied.message_id])
        await reply(u,f"Stored {len(t['items'])}/{MAX_MESSAGES}. Send more or /done."); return
    if not text: await reply(u,'Please send text.'); return
    success=False
    if mode=='short': success=await create_short(u,c,text)
    elif mode=='add': success=await add_channel(u,c,text,t['role'])
    elif mode=='remove': success=await remove_channel(u,c,text)
    elif mode=='setting':
        key=t['key']; limit=60 if key.endswith('_button') else 1500
        if not text.strip() or len(text)>limit:
            await reply(u,f'Enter between 1 and {limit} characters.'); return
        db(c).set(key,text.strip()); await reply(u,'Setting saved.'); success=True
    if success: c.user_data.pop('task',None)


async def admin_panel(u,c): await panel(u,c)
async def settings_panel(u,c): await panel(u,c,'settings')
async def stats_panel(u,c): await panel(u,c,'stats')
async def links_panel(u,c): await panel(u,c,'links')


async def initialize(app):
    await app.bot.set_my_commands([BotCommand(*x) for x in USER_COMMANDS])
    for uid in app.bot_data['admins']:
        try:
            await app.bot.set_my_commands([BotCommand(*x) for x in USER_COMMANDS+ADMIN_COMMANDS],scope=BotCommandScopeChat(uid))
        except TelegramError:
            LOG.warning('Admin command menu could not be set for %s; start bot and restart, or use /admin.',uid)


async def errors(u,c):
    # Avoid emitting request details, tokens or user-provided URL contents.
    LOG.error('Update failed: %s',type(c.error).__name__)
    if u and getattr(u,'effective_message',None):
        try: await reply(u,'An unexpected error occurred. Please try again.')
        except TelegramError: pass


def main():
    token=os.getenv('BOT_TOKEN','').strip()
    try:
        ids={int(x.strip()) for x in os.getenv('ADMIN_IDS','').split(',') if x.strip()}
        if not ids or any(x<=0 for x in ids): raise ValueError()
    except ValueError: raise SystemExit('Set ADMIN_IDS to comma-separated positive Telegram numeric IDs.') from None
    if not token or ':' not in token: raise SystemExit('Set BOT_TOKEN in .env first.')
    path=Path(os.getenv('DB_PATH','data/bot.sqlite3')); path.parent.mkdir(parents=True,exist_ok=True)
    s=Store(path)
    health_server=None
    try:
        app=Application.builder().token(token).concurrent_updates(False).post_init(initialize).build()
        app.bot_data.update(db=s,admins=ids)
        commands={'start':start,'help':help_cmd,'admin':admin_panel,'settings':settings_panel,'stats':stats_panel,'links':links_panel,'shortener':shortener,'genlink':genlink,'universal_link':genlink,'special_link':genlink,'done':done,'cancel':cancel,'channels':channel_cmd,'storage':storage,'batch':batch,'editlink':editlink,'delete':delete,'ban':moderation,'unban':moderation,'brand':brand,'reset':reset}
        for name,fn in commands.items(): app.add_handler(CommandHandler(name,fn,filters=filters.ChatType.PRIVATE))
        app.add_handler(CallbackQueryHandler(callback))
        app.add_handler(MessageHandler(filters.ChatType.PRIVATE & ~filters.COMMAND,receive))
        app.add_error_handler(errors)
        # Render supplies PORT; local polling-only use needs no web server.
        port=os.getenv('PORT') or ('10000' if os.getenv('RENDER') else '')
        if port:
            health_server=HealthServer(int(port), lambda: app.running and app.updater is not None and app.updater.running)
            health_server.start()
        app.run_polling(allowed_updates=['message','callback_query'],drop_pending_updates=False)
    finally:
        try:
            if health_server is not None: health_server.close()
        finally: s.close()


if __name__=='__main__': main()
