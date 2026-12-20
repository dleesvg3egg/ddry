import asyncio, os, time, html, logging
import aiosqlite
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, CallbackQuery, BusinessConnection, InlineKeyboardMarkup, InlineKeyboardButton, BotCommand
from aiogram.filters import CommandStart, Command
from aiogram.client.default import DefaultBotProperties
load_dotenv()
dp=Dispatcher()
DB=os.getenv('DB_PATH','ghostguard_v3.db')

def keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='🔇 Муты',callback_data='mutes'),InlineKeyboardButton(text='📊 Статистика',callback_data='stats')],[InlineKeyboardButton(text='⚙️ Настройки',callback_data='settings'),InlineKeyboardButton(text='❔ Помощь',callback_data='help')]])

async def query(sql,args=(),read=False):
    async with aiosqlite.connect(DB) as db:
        cur=await db.execute(sql,args)
        result=await cur.fetchall() if read else None
        await db.commit()
        return result

async def init():
    await query('CREATE TABLE IF NOT EXISTS connections (id TEXT PRIMARY KEY, enabled INTEGER, owner INTEGER NOT NULL)')
    await query('CREATE TABLE IF NOT EXISTS mutes (connection TEXT, chat INTEGER, until REAL, PRIMARY KEY(connection,chat))')
    await query('CREATE TABLE IF NOT EXISTS archive_chats (connection TEXT, chat INTEGER, PRIMARY KEY(connection,chat))')
    await query('CREATE TABLE IF NOT EXISTS archive (connection TEXT, chat INTEGER, message INTEGER, body TEXT, sender TEXT, updated REAL, PRIMARY KEY(connection,chat,message))')
    columns = {row[1] for row in await query('PRAGMA table_info(archive)', read=True)}
    if 'username' not in columns:
        await query('ALTER TABLE archive ADD COLUMN username TEXT')
    if 'sent_at' not in columns:
        await query('ALTER TABLE archive ADD COLUMN sent_at REAL')
    await query('CREATE TABLE IF NOT EXISTS counters (owner INTEGER, name TEXT, n INTEGER, PRIMARY KEY(owner,name))')

async def count(owner,name):
    await query('INSERT INTO counters VALUES (?,?,1) ON CONFLICT(owner,name) DO UPDATE SET n=n+1',(owner,name))

async def menu(owner):
    active=await query('SELECT COUNT(*) FROM connections WHERE enabled=1 AND owner=?',(owner,),True)
    return '✦ <b>GHOSTGUARD</b>\n\nПерсональный помощник для переписок.\n\n'+('🟢 Подключён' if active[0][0] else '⚪ Не подключён')+'\n\nВыберите раздел.'

@dp.message(CommandStart())
async def start(m:Message):
    if m.chat.type != "private": return
    await m.answer(await menu(m.from_user.id)+'\n\nДля подключения: Настройки Telegram → Business → Чат-боты. Затем выберите этого бота и разрешённые чаты.',reply_markup=keyboard())

HELP_TITLE = '❔ <b>Центр помощи</b>\n\nВыберите тему. В каждом разделе — короткая инструкция.'
HELP_PAGES = {
    'h_connect': '🔌 <b>Подключение</b>\n\n1. Откройте настройки Telegram Business.\n2. Выберите чат-ботов и добавьте GhostGuard.\n3. Выдайте нужные разрешения.',
    'h_archive': '📁 <b>Архив</b>\n\n/archive_on — включить архивирование с согласия участников.\n/archive_off — отключить и удалить записи чата.\n\nСрок хранения бессрочный. Очистка доступна в настройках. Защищённые сообщения не сохраняются.',
    'h_mute': '🔇 <b>Муты</b>\n\n/mute — бессрочно\n/mute 10m — 10 минут\n/mute 2h — 2 часа\n/mute 7d — 7 дней\n/unmute — снять мут\n\nВведите команду в подключённом чате.',
    'h_media': '📎 <b>Медиа</b>\n\nОтветьте /save на обычный доступный файл. Исчезающие и защищённые медиа не поддерживаются.',
    'h_commands': '⌨️ <b>Команды</b>\n\n<b>В боте</b>\n/start — меню\n/help — помощь\n/mutelist — активные муты\n\n<b>В подключённом чате</b>\n/mute — заглушить\n/unmute — снять мут\n/save — сохранить медиа\n/archive_on — согласованный архив\n/archive_off — отключить архив',
    'h_faq': '❓ <b>Частые вопросы</b>\n\nНет уведомлений? Проверьте подключение и разрешения.\n\nНет подсказок в обычном чате? Telegram показывает меню команд в чате с ботом, не в личной переписке.'
}
def help_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=a,callback_data=b) for a,b in row] for row in [[('🔌 Подключение','h_connect'),('📁 Архив','h_archive')],[('🔇 Муты','h_mute'),('📎 Медиа','h_media')],[('⌨️ Команды','h_commands'),('❓ Вопросы','h_faq')],[('‹ Главное меню','home')]]])
def back_help():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='‹ Помощь',callback_data='help'),InlineKeyboardButton(text='Главное меню',callback_data='home')]])

@dp.message(Command('help'))
async def help_command(m:Message):
    if m.chat.type=='private': await m.answer(HELP_TITLE,reply_markup=help_keyboard())

@dp.message(Command('mutelist'))
async def mute_list(m:Message):
    if m.chat.type!='private': return
    rows=await query('SELECT chat FROM mutes WHERE until>? AND connection IN (SELECT id FROM connections WHERE owner=? AND enabled=1)',(time.time(),m.from_user.id),True)
    await m.answer('🔇 <b>Активные муты</b>\n\n'+('\n'.join(str(r[0]) for r in rows) or 'Нет активных мутов.'))

@dp.message(Command('mute','unmute','save','archive_on','archive_off'))
async def command_hint(m:Message):
    if m.chat.type=='private': await m.answer('Эта команда используется в подключённом чате. Подробнее в /help.')

@dp.callback_query()
async def callback(c:CallbackQuery):
    if not c.message or c.message.chat.id != c.from_user.id: return await c.answer('Нет доступа',show_alert=True)
    owner=c.from_user.id
    await c.answer()
    if c.data=='mutes':
        rows=await query('SELECT chat,until FROM mutes WHERE until>? AND connection IN (SELECT id FROM connections WHERE owner=? AND enabled=1)',(time.time(),owner),True)
        text='🔇 <b>Активные муты</b>\n\n'+('\n'.join(f'Чат {x[0]}' for x in rows) or 'Нет активных мутов.')
    elif c.data=='stats':
        rows=await query('SELECT name,n FROM counters WHERE owner=?',(owner,),True)
        text='📊 <b>Статистика</b>\n\n'+('\n'.join(f'{html.escape(x[0])}: {x[1]}' for x in rows) or 'Пока нет событий.')
    elif c.data=='settings':
        text='⚙️ <b>Настройки</b>\n\nДанные доступны только владельцу подключения. Управление подключением и разрешениями — в настройках Telegram Business.'
    elif c.data=='help':
        return await c.message.edit_text(HELP_TITLE,reply_markup=help_keyboard())
    elif c.data in HELP_PAGES:
        return await c.message.edit_text(HELP_PAGES[c.data],reply_markup=back_help())
    elif c.data=='clear_archive':
        return await c.message.edit_text('Удалить все сохранённые записи ваших подключений? Действие необратимо.',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='Удалить',callback_data='confirm_clear')],[InlineKeyboardButton(text='Отмена',callback_data='settings')]]))
    elif c.data=='confirm_clear':
        await query('DELETE FROM archive WHERE connection IN (SELECT id FROM connections WHERE owner=?)',(owner,))
        text='Архив очищен. Настройки архивирования не изменены.'
    elif c.data=='legacy_help':
        text='❔ <b>Помощь</b>\n\nПодключите бота в Telegram Business. В подключённом чате отправьте /mute 10m, /mute 2h, /mute 7d или /unmute. Для обычного доступного медиа ответьте /save. /archive_on — включить архив с согласия участников; /archive_off — отключить и очистить архив. Удаление зависит от разрешений Telegram.'
    else:
        return await c.message.edit_text(await menu(owner),reply_markup=keyboard())
    if c.data=='settings':
        return await c.message.edit_text(text+'\n\nСрок хранения: бессрочно, до очистки или отключения.',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='🗑 Очистить архив',callback_data='clear_archive')],[InlineKeyboardButton(text='‹ Главное меню',callback_data='home')]]))
    await c.message.edit_text(text,reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='‹ Главное меню',callback_data='home')]]))

@dp.business_connection()
async def connection(c:BusinessConnection,bot:Bot):
    await query('INSERT INTO connections VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled WHERE owner=excluded.owner',(c.id,int(c.is_enabled),c.user.id))
    if not c.is_enabled:
        for table in ('archive','archive_chats','mutes'):
            await query(f'DELETE FROM {table} WHERE connection=?',(c.id,))
    try:
        await bot.send_message(c.user.id,'🟢 Подключение активно' if c.is_enabled else '⚪ Подключение отключено')
    except Exception:
        logging.warning('Connection notification unavailable')

async def get_owner(cid):
    rows=await query('SELECT owner FROM connections WHERE id=? AND enabled=1',(cid,),True)
    return rows[0][0] if rows else None

async def archive_enabled(cid, chat):
    return bool(await query('SELECT 1 FROM archive_chats WHERE connection=? AND chat=?',(cid,chat),True))


async def archive_message(m):
    if m.has_protected_content or getattr(m,'is_paid_post',False): return
    body=m.text or m.caption
    if not body: return
    sender=m.from_user.full_name if m.from_user else 'Неизвестный отправитель'
    await query('INSERT OR REPLACE INTO archive (connection,chat,message,body,sender,updated,username,sent_at) VALUES (?,?,?,?,?,?,?,?)',(m.business_connection_id,m.chat.id,m.message_id,body,sender,time.time(),m.from_user.username if m.from_user else None,m.date.timestamp()))

async def previous(cid,chat,mid):
    rows=await query('SELECT body,sender,username,sent_at FROM archive WHERE connection=? AND chat=? AND message=?',(cid,chat,mid),True)
    return rows[0] if rows else None

def stamp(value):
    return time.strftime('%d.%m.%Y %H:%M:%S UTC', time.gmtime(value)) if value is not None else 'Нет данных'

def author_info(old):
    username = '@' + safe(old[2]) if old[2] else 'Не указан или не сохранён'
    return f'👤 Имя: {safe(old[1])}\n🔗 Username: {username}\n🕒 Отправлено: {stamp(old[3])}'

def safe(value):
    return html.escape(str(value)[:1500])

@dp.business_message()
async def business(m:Message,bot:Bot):
    cid=m.business_connection_id
    owner=await get_owner(cid)
    if owner is None: return
    await count(owner,'Сообщения')
    if await archive_enabled(cid,m.chat.id) and not (m.from_user and m.from_user.id==owner and (m.text or '').split(' ')[0] in ('/mute','/unmute','/save','/archive_on','/archive_off')):
        await archive_message(m)
    if m.from_user and m.from_user.id==owner:
        parts=(m.text or '').split()
        if not parts:return
        cmd=parts[0]
        if cmd in ('/mute','/unmute','/save'):
            try:
                await bot.delete_business_messages(business_connection_id=cid,message_ids=[m.message_id])
            except Exception:
                await bot.send_message(owner,'⚠️ Не удалось удалить служебную команду: проверьте разрешения.')
        if cmd=='/archive_on':
            await query('INSERT OR IGNORE INTO archive_chats VALUES (?,?)',(cid,m.chat.id))
            await bot.send_message(owner,'Архив включён без автоматического срока удаления. Используйте только с согласия участников.')
        elif cmd=='/archive_off':
            await query('DELETE FROM archive_chats WHERE connection=? AND chat=?',(cid,m.chat.id))
            await query('DELETE FROM archive WHERE connection=? AND chat=?',(cid,m.chat.id))
            await bot.send_message(owner,'Архив отключён, сохранённые данные чата удалены.')
        elif cmd=='/mute':
            duration=parts[1] if len(parts)>1 else '36500d'
            try:
                seconds=int(duration[:-1])*{'m':60,'h':3600,'d':86400}[duration[-1]]
                if seconds<=0:raise ValueError()
            except (ValueError,KeyError,IndexError):
                return await bot.send_message(owner,'Укажите срок: 10m, 2h или 7d.')
            await query('INSERT OR REPLACE INTO mutes VALUES (?,?,?)',(cid,m.chat.id,time.time()+seconds))
            await bot.send_message(owner,'🔇 Мут установлен.')
        elif cmd=='/unmute':
            await query('DELETE FROM mutes WHERE connection=? AND chat=?',(cid,m.chat.id))
            await bot.send_message(owner,'🔔 Мут снят.')
        elif cmd=='/save' and m.reply_to_message:
            r=m.reply_to_message
            if r.has_protected_content: return await bot.send_message(owner,'Защищённое медиа не сохраняется.')
            try:
                if r.photo: await bot.send_photo(owner,r.photo[-1].file_id)
                elif r.video: await bot.send_video(owner,r.video.file_id)
                elif r.document: await bot.send_document(owner,r.document.file_id)
                elif r.voice: await bot.send_voice(owner,r.voice.file_id)
                else: await bot.send_message(owner,'Этот тип медиа не поддерживается.')
            except Exception: await bot.send_message(owner,'Медиа недоступно через API.')
        return
    if await query('SELECT 1 FROM mutes WHERE connection=? AND chat=? AND until>?',(cid,m.chat.id,time.time()),True):
        try:
            await bot.delete_business_messages(business_connection_id=cid,message_ids=[m.message_id])
            await count(owner,'Удалено по муту')
        except Exception: logging.exception('Mute deletion failed')

@dp.edited_business_message()
async def edited(m:Message,bot:Bot):
    cid=m.business_connection_id
    owner=await get_owner(cid)
    if owner is None: return
    await count(owner,'Редактирования')
    if not await archive_enabled(cid,m.chat.id): return
    old=await previous(cid,m.chat.id,m.message_id)
    if m.has_protected_content: return
    await archive_message(m)
    if old:
        await bot.send_message(owner,f'✏️ <b>Сообщение изменено</b>\n\n{author_info(old)}\n✏️ Изменено: {stamp(m.edit_date.timestamp() if m.edit_date else time.time())}\n\n<b>До:</b>\n{safe(old[0])}\n\n<b>После:</b>\n{safe(m.text or m.caption or "Нет текста")}')
    else:
        await bot.send_message(owner,'✏️ Сообщение изменено. Предыдущая версия отсутствует в архиве.')

@dp.deleted_business_messages()
async def deleted(event,bot:Bot):
    cid=event.business_connection_id
    owner=await get_owner(cid)
    if owner is None: return
    await count(owner,'События удаления')
    if not await archive_enabled(cid,event.chat.id): return
    for mid in event.message_ids:
        old=await previous(cid,event.chat.id,mid)
        if old:
            await bot.send_message(owner,f'🗑 <b>Сообщение удалено</b>\n\n{author_info(old)}\n🗑 Удаление получено: {stamp(time.time())}\n\n<b>Содержимое:</b>\n{safe(old[0])}')
        else:
            await bot.send_message(owner,'🗑 Сообщение удалено. Содержимое отсутствует в архиве.')

async def main():
    logging.basicConfig(level=logging.INFO)
    await init()
    async with Bot(os.environ['BOT_TOKEN'],default=DefaultBotProperties(parse_mode='HTML')) as bot:
        await bot.set_my_commands([BotCommand(command=c,description=d) for c,d in [('start','Главное меню'),('help','Помощь и инструкции'),('mutelist','Активные муты'),('mute','Заглушить собеседника в подключённом чате'),('unmute','Снять мут в подключённом чате'),('save','Сохранить доступное медиа'),('archive_on','Включить согласованный архив'),('archive_off','Отключить и очистить архив')]])
        await dp.start_polling(bot, handle_as_tasks=False)

async def web_main():
    from aiohttp import web
    polling = asyncio.create_task(main())
    async def health(request):
        if polling.done():
            return web.Response(text='Bot stopped', status=503)
        return web.Response(text='GhostGuard service running')
    app = web.Application()
    app.router.add_get('/', health)
    app.router.add_get('/health', health)
    runner = web.AppRunner(app)
    try:
        await runner.setup()
        await web.TCPSite(runner, '0.0.0.0', int(os.getenv('PORT', '10000'))).start()
        await polling
    finally:
        if not polling.done():
            polling.cancel()
            await asyncio.gather(polling, return_exceptions=True)
        await runner.cleanup()

if __name__=='__main__': asyncio.run(web_main() if os.getenv('PORT') else main())
