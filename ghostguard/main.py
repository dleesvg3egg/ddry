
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
    await query('CREATE TABLE IF NOT EXISTS archive_settings (owner INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1)')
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
    'h_media': '📎 <b>Медиа</b>\n\nОбычные медиа не сохраняются. Исчезающие и защищённые медиа недоступны для сохранения.',
    'h_commands': '⌨️ <b>Команды</b>\n\n<b>В боте</b>\n/start — меню\n/help — помощь\n/mutelist — активные муты\n\n<b>В подключённом чате</b>\n/mute — заглушить\n/unmute — снять мут\n/archive_on — согласованный архив\n/archive_off — отключить архив',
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
    elif c.data=='archive_toggle':
        await query('INSERT INTO archive_settings VALUES (?,0) ON CONFLICT(owner) DO UPDATE SET enabled=1-enabled',(owner,))
        return await c.message.edit_text('Настройка архива изменена.',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='‹ Настройки',callback_data='settings')]]))
    elif c.data=='settings':
        text='⚙️ <b>Настройки</b>\n\nДанные доступны только владельцу подключения. Управление подключением и разрешениями — в настройках Telegram Business.'
    elif c.data=='help':
        return await c.message.edit_text(HELP_TITLE,reply_markup=help_keyboard())
    elif c.data in HELP_PAGES:
        return await c.message.edit_text(HELP_PAGES[c.data],reply_markup=back_help())
    elif c.data=='clear_archive':
        return await c.message.edit_text('Удалить все сохранённые записи ваших подключений? Действие необратимо.',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='Удалить',callback_data='confirm_clear')],[InlineKeyboardButton(text='Отмена',callback_data='settings')]]))



⋮⋮⋮⋮
