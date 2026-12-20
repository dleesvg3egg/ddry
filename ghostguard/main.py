import asyncio
import html
import logging
import os
import time

import aiosqlite
from aiohttp import web
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    BusinessConnection,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")
DB = os.getenv("DB_PATH", "ghostguard_v3.db")
PORT = int(os.getenv("PORT", "10000"))

dp = Dispatcher()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)


# ==================== DATABASE ====================

async def query(sql, args=(), read=False):
    async with aiosqlite.connect(DB) as db:
        cursor = await db.execute(sql, args)
        result = await cursor.fetchall() if read else None
        await db.commit()
        return result


async def init_db():
    await query("""
        CREATE TABLE IF NOT EXISTS connections (
            id TEXT PRIMARY KEY,
            enabled INTEGER,
            owner INTEGER NOT NULL
        )
    """)

    await query("""
        CREATE TABLE IF NOT EXISTS mutes (
            connection TEXT,
            chat INTEGER,
            until REAL,
            PRIMARY KEY(connection, chat)
        )
    """)

    await query("""
        CREATE TABLE IF NOT EXISTS counters (
            owner INTEGER,
            name TEXT,
            n INTEGER,
            PRIMARY KEY(owner, name)
        )
    """)

    await query("""
        CREATE TABLE IF NOT EXISTS archive (
            connection TEXT,
            chat INTEGER,
            message INTEGER,
            body TEXT,
            sender TEXT,
            updated REAL,
            PRIMARY KEY(connection, chat, message)
        )
    """)

    await query("""
        CREATE TABLE IF NOT EXISTS archive_settings (
            owner INTEGER PRIMARY KEY,
            enabled INTEGER NOT NULL DEFAULT 0
        )
    """)

    logging.info("Database initialized")


async def count(owner, name):
    await query("""
        INSERT INTO counters (owner, name, n)
        VALUES (?, ?, 1)
        ON CONFLICT(owner, name)
        DO UPDATE SET n = n + 1
    """, (owner, name))


# ==================== DELETION ====================

async def delete_business_message(bot, connection_id, message_id):
    try:
        await bot.delete_business_messages(
            business_connection_id=connection_id,
            message_ids=[message_id],
        )
        logging.info(
            "Deleted business message: chat_message_id=%s",
            message_id,
        )
        return True
    except Exception:
        logging.exception(
            "Could not delete business message: message_id=%s",
            message_id,
        )
        return False


# ==================== KEYBOARDS ====================

def button(text, data):
    return InlineKeyboardButton(text=text, callback_data=data)


def keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            button("🔇 Муты", "mutes"),
            button("📊 Статистика", "stats"),
        ],
        [
            button("⚙️ Настройки", "settings"),
            button("❔ Помощь", "help"),
        ],
    ])


def back_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [button("‹ Главное меню", "home")]
    ])


def settings_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [button("🗑 Очистить архив", "clear_archive")],
        [button("‹ Главное меню", "home")],
    ])


def help_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            button("🔌 Подключение", "h_connect"),
            button("📁 Архив", "h_archive"),
        ],
        [
            button("🔇 Муты", "h_mute"),
            button("📎 Медиа", "h_media"),
        ],
        [
            button("⌨️ Команды", "h_commands"),
            button("❓ Вопросы", "h_faq"),
        ],
        [button("‹ Главное меню", "home")],
    ])


def back_help():
    return InlineKeyboardMarkup(inline_keyboard=[
        [button("‹ Помощь", "help")],
        [button("Главное меню", "home")],
    ])


# ==================== MENUS ====================

async def menu(owner):
    rows = await query("""
        SELECT COUNT(*) FROM connections
        WHERE owner = ? AND enabled = 1
    """, (owner,), True)

    status = "🟢 Подключён" if rows[0][0] else "⚪ Не подключён"

    return (
        "✦ <b>GHOSTGUARD</b>\n\n"
        "Персональный помощник для переписок.\n\n"
        f"Статус: {status}\n\n"
        "Выберите раздел."
    )


HELP_TITLE = (
    "❔ <b>Центр помощи</b>\n\n"
    "Выберите интересующую тему."
)

HELP_PAGES = {
    "h_connect": (
        "🔌 <b>Подключение</b>\n\n"
        "1. Откройте настройки Telegram.\n"
        "2. Перейдите в Telegram Business.\n"
        "3. Откройте раздел чат-ботов.\n"
        "4. Добавьте GhostGuard.\n"
        "5. Разрешите нужные чаты и выдайте боту необходимые права."
    ),
    "h_archive": (
        "📁 <b>Архив</b>\n\n"
        "Сохранение переписок в этой версии не реализовано."
    ),
    "h_mute": (
        "🔇 <b>Муты</b>\n\n"
        "/mute — бессрочно\n"
        "/mute 30s — 30 секунд\n"
        "/mute 10m — 10 минут\n"
        "/mute 2h — 2 часа\n"
        "/mute 7d — 7 дней\n"
        "/unmute — снять мут\n\n"
        "Пока мут активен, бот удаляет новые сообщения "
        "собеседника в этом чате. Это не блокирует отправку "
        "сообщений в Telegram."
    ),
    "h_media": (
        "📎 <b>Медиа</b>\n\n"
        "Медиафайлы не сохраняются. Если чат заглушён, "
        "сообщения с медиа также удаляются."
    ),
    "h_commands": (
        "⌨️ <b>Команды</b>\n\n"
        "<b>В боте:</b>\n"
        "/start — главное меню\n"
        "/help — помощь\n"
        "/mutelist — список мутов\n\n"
        "<b>В подключённом Business-чате:</b>\n"
        "/mute — включить мут\n"
        "/mute 10m — мут на 10 минут\n"
        "/unmute — снять мут"
    ),
    "h_faq": (
        "❓ <b>Частые вопросы</b>\n\n"
        "Бот не удаляет сообщения? Проверьте подключение "
        "нужного чата и право бота удалять сообщения.\n\n"
        "Бот не отвечает? Проверьте логи сервиса."
    ),
}


# ==================== MUTES ====================

async def get_mutes(owner):
    return await query("""
        SELECT m.chat, m.until
        FROM mutes AS m
        JOIN connections AS c ON c.id = m.connection
        WHERE m.until > ?
          AND c.owner = ?
          AND c.enabled = 1
        ORDER BY m.until
    """, (time.time(), owner), True)


def format_remaining(until):
    if until > 10**11:
        return "бессрочно"

    seconds = max(0, int(until - time.time()))

    if seconds < 60:
        return f"{seconds} сек."

    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} мин."

    hours = minutes // 60
    if hours < 24:
        remaining_minutes = minutes % 60
        if remaining_minutes:
            return f"{hours} ч. {remaining_minutes} мин."
        return f"{hours} ч."

    days = hours // 24
    remaining_hours = hours % 24
    if remaining_hours:
        return f"{days} д. {remaining_hours} ч."
    return f"{days} д."


def format_mutes(rows):
    if not rows:
        return "Нет активных мутов."

    return "\n".join(
        f"Чат <code>{chat_id}</code> — {format_remaining(until)}"
        for chat_id, until in rows
    )


def parse_duration(value):
    # Команда без времени означает бессрочный мут.
    if not value:
        return 10**12

    units = {
        "s": 1,
        "m": 60,
        "h": 3600,
        "d": 86400,
    }

    try:
        unit = value[-1].lower()
        number = int(value[:-1])

        if number <= 0 or unit not in units:
            return None

        return time.time() + number * units[unit]
    except (ValueError, IndexError):
        return None


# ==================== PRIVATE BOT COMMANDS ====================

@dp.message(CommandStart())
async def start(message: Message):
    if message.chat.type != "private":
        return

    await message.answer(
        await menu(message.from_user.id),
        reply_markup=keyboard(),
    )


@dp.message(Command("help"))
async def help_command(message: Message):
    if message.chat.type != "private":
        return

    await message.answer(
        HELP_TITLE,
        reply_markup=help_keyboard(),
    )


@dp.message(Command("mutelist"))
async def mute_list(message: Message):
    if message.chat.type != "private":
        return

    rows = await get_mutes(message.from_user.id)

    await message.answer(
        "🔇 <b>Активные муты</b>\n\n" + format_mutes(rows),
        reply_markup=back_keyboard(),
    )


@dp.message(Command("mute", "unmute"))
async def command_hint(message: Message):
    if message.chat.type == "private":
        await message.answer(
            "Команды /mute и /unmute используй "
            "в подключённом Business-чате."
        )


# ==================== BUSINESS CONNECTION ====================

@dp.business_connection()
async def business_connection(
    connection: BusinessConnection,
    bot: Bot,
):
    owner = connection.user.id

    await query("""
        INSERT INTO connections (id, enabled, owner)
        VALUES (?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            enabled = excluded.enabled,
            owner = excluded.owner
    """, (
        connection.id,
        int(connection.is_enabled),
        owner,
    ))

    logging.info(
        "Business connection updated: enabled=%s owner=%s",
        connection.is_enabled,
        owner,
    )

    status = (
        "🟢 GhostGuard успешно подключён!"
        if connection.is_enabled
        else "⚪ GhostGuard отключён."
    )

    try:
        await bot.send_message(
            connection.user_chat_id,
            status,
            reply_markup=keyboard(),
        )
    except Exception:
        logging.exception("Cannot send connection notification")


# ==================== BUSINESS MESSAGES ====================

@dp.business_message()
async def business_message(message: Message, bot: Bot):
    connection_id = message.business_connection_id
    sender_id = message.from_user.id if message.from_user else None

    # Не записываем текст сообщения в логи.
    logging.info(
        "BUSINESS MESSAGE received: connection=%s chat=%s sender=%s",
        connection_id,
        message.chat.id,
        sender_id,
    )

    if not connection_id:
        logging.warning("Business message has no connection_id")
        return

    rows = await query("""
        SELECT owner FROM connections
        WHERE id = ? AND enabled = 1
    """, (connection_id,), True)

    if not rows:
        logging.warning(
            "Business connection not found or disabled: %s",
            connection_id,
        )
        return

    owner = rows[0][0]
    chat_id = message.chat.id
    text = (message.text or "").strip()
    parts = text.split()

    # Поддерживает команды и в виде /mute@ИмяБота.
    command = parts[0].split("@")[0].lower() if parts else ""

    logging.info(
        "BUSINESS CHECK: owner=%s sender=%s chat=%s command=%s",
        owner,
        sender_id,
        chat_id,
        command or "(none)",
    )

    # /mute и /unmute обрабатываются только от владельца подключения.
    if sender_id == owner and command == "/mute":
        duration_text = parts[1] if len(parts) > 1 else ""
        until = parse_duration(duration_text)

        if until is None:
            logging.warning("Invalid mute duration: %r", duration_text)
            try:
                await bot.send_message(
                    owner,
                    "Неверный формат времени. Примеры: "
                    "/mute 30s, /mute 10m, /mute 2h, /mute 7d. "
                    "Просто /mute — бессрочно.",
                )
            except Exception:
                logging.exception("Could not send duration help to owner")
            return

        await query("""
            INSERT INTO mutes (connection, chat, until)
            VALUES (?, ?, ?)
            ON CONFLICT(connection, chat)
            DO UPDATE SET until = excluded.until
        """, (connection_id, chat_id, until))

        await count(owner, "Муты")

        logging.info(
            "MUTE SAVED: owner=%s chat=%s until=%s",
            owner,
            chat_id,
            until,
        )

        # Сначала сохраняем мут, затем удаляем команду.
        await delete_business_message(
            bot,
            connection_id,
            message.message_id,
        )
        return

    if sender_id == owner and command == "/unmute":
        await query("""
            DELETE FROM mutes
            WHERE connection = ? AND chat = ?
        """, (connection_id, chat_id))

        logging.info(
            "MUTE REMOVED: owner=%s chat=%s",
            owner,
            chat_id,
        )

        await delete_business_message(
            bot,
            connection_id,
            message.message_id,
        )
        return

    muted = await query("""
        SELECT 1 FROM mutes
        WHERE connection = ?
          AND chat = ?
          AND until > ?
    """, (connection_id, chat_id, time.time()), True)

    if muted:
        # Удаляем сообщения собеседника, но оставляем сообщения владельца.
        if sender_id != owner:
            await delete_business_message(
                bot,
                connection_id,
                message.message_id,
            )
        return

    await count(owner, "Сообщения")


@dp.edited_business_message()
async def edited_business_message(message: Message, bot: Bot):
    connection_id = message.business_connection_id

    if not connection_id:
        return

    rows = await query("""
        SELECT owner FROM connections
        WHERE id = ? AND enabled = 1
    """, (connection_id,), True)

    if not rows:
        return

    owner = rows[0][0]
    sender_id = message.from_user.id if message.from_user else None

    muted = await query("""
        SELECT 1 FROM mutes
        WHERE connection = ?
          AND chat = ?
          AND until > ?
    """, (connection_id, message.chat.id, time.time()), True)

    if muted and sender_id != owner:
        await delete_business_message(
            bot,
            connection_id,
            message.message_id,
        )
        return

    await count(owner, "Редактирования")


# ==================== CALLBACKS ====================

@dp.callback_query()
async def callback(call: CallbackQuery):
    if (
        not call.message
        or call.message.chat.id != call.from_user.id
    ):
        await call.answer("Нет доступа", show_alert=True)
        return

    owner = call.from_user.id
    data = call.data

    await call.answer()

    if data == "home":
        await call.message.edit_text(
            await menu(owner),
            reply_markup=keyboard(),
        )

    elif data == "mutes":
        rows = await get_mutes(owner)
        await call.message.edit_text(
            "🔇 <b>Активные муты</b>\n\n" + format_mutes(rows),
            reply_markup=back_keyboard(),
        )

    elif data == "stats":
        rows = await query("""
            SELECT name, n FROM counters
            WHERE owner = ?
        """, (owner,), True)

        stats = "\n".join(
            f"{html.escape(name)}: {number}"
            for name, number in rows
        )

        await call.message.edit_text(
            "📊 <b>Статистика</b>\n\n"
            + (stats or "Пока нет событий."),
            reply_markup=back_keyboard(),
        )

    elif data == "settings":
        await call.message.edit_text(
            "⚙️ <b>Настройки</b>\n\n"
            "Права подключения меняются в Telegram Business.",
            reply_markup=settings_keyboard(),
        )

    elif data == "help":
        await call.message.edit_text(
            HELP_TITLE,
            reply_markup=help_keyboard(),
        )

    elif data in HELP_PAGES:
        await call.message.edit_text(
            HELP_PAGES[data],
            reply_markup=back_help(),
        )

    elif data == "clear_archive":
        await call.message.edit_text(
            "⚠️ Удалить все сохранённые записи?\n\n"
            "Это действие необратимо.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [button("🗑 Удалить", "confirm_clear")],
                    [button("Отмена", "settings")],
                ]
            ),
        )

    elif data == "confirm_clear":
        await query("""
            DELETE FROM archive
            WHERE connection IN (
                SELECT id FROM connections
                WHERE owner = ?
            )
        """, (owner,))

        await call.message.edit_text(
            "✅ Архив очищен.",
            reply_markup=settings_keyboard(),
        )


# ==================== HTTP HEALTH CHECK ====================

async def health(request):
    return web.Response(
        text="GhostGuard is running",
        status=200,
    )


async def start_server():
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    runner = web.AppRunner(app)
    await runner.setup()

    site = web.TCPSite(
        runner,
        host="0.0.0.0",
        port=PORT,
    )
    await site.start()

    logging.info("HTTP server started on port %s", PORT)
    return runner


# ==================== STARTUP ====================

async def main():
    if not TOKEN:
        raise RuntimeError(
            "BOT_TOKEN is missing. "
            "Add it to the environment variables."
        )

    await init_db()

    bot = Bot(
        token=TOKEN,
        default=DefaultBotProperties(parse_mode="HTML"),
    )

    runner = None

    try:
        runner = await start_server()

        await bot.delete_webhook(drop_pending_updates=False)

        await bot.set_my_commands([
            BotCommand(
                command="start",
                description="Главное меню",
            ),
            BotCommand(
                command="help",
                description="Помощь",
            ),
            BotCommand(
                command="mutelist",
                description="Список мутов",
            ),
        ])

        me = await bot.get_me()
        logging.info("GHOSTGUARD STARTED: @%s", me.username)

        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
            close_bot_session=False,
        )

    finally:
        if runner:
            await runner.cleanup()

        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
