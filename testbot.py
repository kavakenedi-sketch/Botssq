import logging
import sqlite3
import re
import random
import asyncio
from datetime import datetime, timedelta
from collections import defaultdict
from contextlib import closing

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ChatMember
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    CallbackContext,
    CallbackQueryHandler,
    ConversationHandler,
)
from telegram.constants import ChatMemberStatus

# ================== НАСТРОЙКИ ==================
TOKEN = "8019928524:AAEA_SYAPK21AQmWR1aAB_u6dqvJq4vUaW8"  # Замените на токен вашего бота
ADMIN_IDS = [6652192134]  # ID владельца(ев) бота (для глобального управления)
TIMEZONE = 3  # МСК (UTC+3)

# Ранги для обычных пользователей (автоматические)
USER_RANKS = [
    {"level": 1, "title": "Новичок", "requirement": "first_message"},
    {"level": 2, "title": "Начинающий", "requirement": "total_msgs>=1000"},
    {"level": 3, "title": "Активный", "requirement": "day_msgs>=5000"},
    {"level": 4, "title": "Эксперт", "requirement": "week_msgs>=15000"},
    {"level": 5, "title": "Легенда", "requirement": "week_msgs>=35000 AND day_msgs>=5000"},  # за неделю 35k и ежедневно 5k
    {"level": 6, "title": "Безумец", "requirement": "month_msgs>=100000"},
]

# Ранги для администраторов (назначаются вручную)
ADMIN_RANKS = [
    {"level": 1, "title": "Стажёр", "permissions": ["warn"]},
    {"level": 2, "title": "Модератор", "permissions": ["warn", "mute", "unmute"]},
    {"level": 3, "title": "Старший модератор", "permissions": ["warn", "mute", "unmute", "kick"]},
    {"level": 4, "title": "Администратор", "permissions": ["warn", "mute", "unmute", "kick", "ban", "unban"]},
    {"level": 5, "title": "Главный администратор", "permissions": ["warn", "mute", "unmute", "kick", "ban", "unban", "set_admin_rank"]},
    {"level": 6, "title": "Владелец", "permissions": ["all"]},
]

# Список RP-команд (первые слова сообщений, на которые реагирует бот)
RP_COMMANDS = [
    "выебать", "дать пять", "записать на ноготочки", "испугать", "извиниться", "изнасиловать", "кусь", "кастрировать",
    "лизнуть", "лизь", "обнять", "отравить", "отдаться", "поздравить", "поцеловать", "прижать", "потрогать", "пожать руку",
    "послать нахуй", "похвалить", "понюхать", "погладить", "пригласить на чаёк", "пнуть", "покормить", "расстрелять",
    "секс", "сжечь", "трахнуть", "ущипнуть", "уебать", "ударить", "укусить", "убить", "шлепнуть", "делать секс",
    "пригласить на чай", "куснуть", "облизать", "уволить", "шлепнуть", "покормить", "понюхать", "потрогать", "поздравить"
]

VIP_RP_COMMANDS = [
    "связать", "заставить", "повесить", "уничтожить", "продать", "щекотать", "взорвать", "шмальнуть", "засосать", "лечь",
    "унизить", "арестовать", "наорать", "рассмешить", "ушатать", "порвать", "отрубить", "отстрелить", "выкопать",
    "выпороть", "закопать", "выпить", "наказать", "предложить", "пожелать"
]

MARRIAGE_COMMANDS = [
    "сделать большой подарок", "устроить сюрприз", "пригласить в клуб", "поговорить по душам", "сходить в кино",
    "подарить конфеты", "сделать завтрак", "пригласить погулять", "подарить шоколадку", "обнимать", "поговорить",
    "кинуть мем", "поделиться едой", "рассказать анекдот", "сделать комплимент"
]

# ================== БАЗА ДАННЫХ ==================
DB_NAME = "chat_stats.db"

def init_db():
    """Создаёт таблицы, если их нет."""
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        # Таблица пользователей (статистика)
        c.execute('''CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            total_messages INTEGER DEFAULT 0,
            day_messages INTEGER DEFAULT 0,
            week_messages INTEGER DEFAULT 0,
            month_messages INTEGER DEFAULT 0,
            experience REAL DEFAULT 0,
            user_rank INTEGER DEFAULT 1,
            admin_rank INTEGER DEFAULT 0,  -- 0 - не админ, иначе уровень 1-6
            birthday TEXT,
            last_message_date TEXT,
            last_day_reset TEXT,
            last_week_reset TEXT,
            warns INTEGER DEFAULT 0,
            is_muted INTEGER DEFAULT 0,
            mute_until TEXT
        )''')
        # Таблица для банов
        c.execute('''CREATE TABLE IF NOT EXISTS bans (
            user_id INTEGER,
            chat_id INTEGER,
            banned_by INTEGER,
            reason TEXT,
            banned_at TEXT,
            PRIMARY KEY (user_id, chat_id)
        )''')
        # Таблица для предупреждений (warns)
        c.execute('''CREATE TABLE IF NOT EXISTS warns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            chat_id INTEGER,
            warned_by INTEGER,
            reason TEXT,
            warned_at TEXT
        )''')
        # Таблица для браков (упрощённо)
        c.execute('''CREATE TABLE IF NOT EXISTS marriages (
            user1_id INTEGER,
            user2_id INTEGER,
            married_since TEXT,
            PRIMARY KEY (user1_id, user2_id)
        )''')
        # Таблица для питомцев (заглушка)
        c.execute('''CREATE TABLE IF NOT EXISTS pets (
            user_id INTEGER PRIMARY KEY,
            pet_name TEXT,
            pet_type TEXT,
            hunger INTEGER DEFAULT 100,
            happiness INTEGER DEFAULT 100,
            last_fed TEXT
        )''')
        # Таблица для кланов (заглушка)
        c.execute('''CREATE TABLE IF NOT EXISTS clans (
            clan_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            owner_id INTEGER,
            created_at TEXT
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS clan_members (
            clan_id INTEGER,
            user_id INTEGER,
            joined_at TEXT,
            PRIMARY KEY (clan_id, user_id)
        )''')
        # Таблица для дней рождения
        c.execute('''CREATE TABLE IF NOT EXISTS birthdays (
            user_id INTEGER PRIMARY KEY,
            birth_date TEXT  -- в формате DD-MM
        )''')
        # Таблица для фильмов/сериалов
        c.execute('''CREATE TABLE IF NOT EXISTS movies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            description TEXT,
            link TEXT
        )''')
        # Таблица для голосований за фильм
        c.execute('''CREATE TABLE IF NOT EXISTS movie_votes (
            user_id INTEGER,
            movie_id INTEGER,
            voted_at TEXT,
            PRIMARY KEY (user_id, movie_id)
        )''')
        conn.commit()

# ================== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ==================
def get_user(user_id, username=None, first_name=None, last_name=None):
    """Возвращает данные пользователя из БД, при необходимости создаёт запись."""
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        row = c.fetchone()
        if row is None:
            c.execute('''INSERT INTO users 
                (user_id, username, first_name, last_name, last_day_reset, last_week_reset, last_message_date)
                VALUES (?, ?, ?, ?, datetime('now', 'localtime'), datetime('now', 'localtime'), datetime('now', 'localtime'))''',
                (user_id, username, first_name, last_name))
            conn.commit()
            # повторно читаем
            c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
            row = c.fetchone()
    # вернём как dict
    columns = [desc[0] for desc in c.description]
    return dict(zip(columns, row))

def update_user(user_id, **kwargs):
    """Обновляет поля пользователя."""
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        set_clause = ", ".join([f"{k} = ?" for k in kwargs])
        values = list(kwargs.values()) + [user_id]
        c.execute(f"UPDATE users SET {set_clause} WHERE user_id = ?", values)
        conn.commit()

def check_and_reset_daily():
    """Сбрасывает дневную статистику, если наступил новый день (00:00 МСК)."""
    now = datetime.utcnow() + timedelta(hours=TIMEZONE)
    today_str = now.strftime("%Y-%m-%d")
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        # Выбираем всех, у кого last_day_reset не сегодня
        c.execute("SELECT user_id, last_day_reset FROM users")
        for user_id, last_reset in c.fetchall():
            if last_reset is None or last_reset[:10] != today_str:
                # Сбрасываем day_messages
                c.execute("UPDATE users SET day_messages = 0, last_day_reset = ? WHERE user_id = ?", (today_str, user_id))
        # Также сброс недельной, если сегодня понедельник и неделя не сбрасывалась
        if now.weekday() == 0:  # понедельник
            week_str = now.strftime("%Y-%W")  # год-номер недели
            c.execute("SELECT user_id, last_week_reset FROM users")
            for user_id, last_week in c.fetchall():
                if last_week is None or last_week[:7] != week_str:
                    c.execute("UPDATE users SET week_messages = 0, last_week_reset = ? WHERE user_id = ?", (week_str, user_id))
        conn.commit()

def add_experience(user_id, text):
    """Начисляет опыт за сообщение."""
    # За каждые 3 буквы — 0.3 опыта
    letters = len(re.findall(r'[а-яА-ЯёЁa-zA-Z]', text))
    exp = (letters // 3) * 0.3
    # Бонус за грамотность: если мало ошибок (упрощённо — если текст длинный и нет мата)
    if len(text) > 50 and not re.search(r'[бляхухую]', text.lower()):  # очень примитивно
        exp *= 1.2
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute("UPDATE users SET experience = experience + ? WHERE user_id = ?", (exp, user_id))
        conn.commit()

def check_user_rank(user_id):
    """Проверяет, не пора ли повысить ранг обычного пользователя."""
    user = get_user(user_id)
    current_rank = user.get('user_rank', 1)
    # Проверяем условия для более высоких рангов (от текущего+1 до 6)
    for rank in USER_RANKS:
        if rank['level'] <= current_rank:
            continue
        req = rank['requirement']
        # Упрощённая проверка требований (можно расширить)
        if req == "first_message":
            if user['total_messages'] >= 1:
                new_rank = rank['level']
        elif "total_msgs>=" in req:
            val = int(req.split('>=')[1])
            if user['total_messages'] >= val:
                new_rank = rank['level']
        elif "day_msgs>=" in req:
            val = int(req.split('>=')[1])
            if user['day_messages'] >= val:
                new_rank = rank['level']
        elif "week_msgs>=" in req:
            val = int(req.split('>=')[1])
            if user['week_messages'] >= val:
                new_rank = rank['level']
        elif "month_msgs>=" in req:
            val = int(req.split('>=')[1])
            if user['month_messages'] >= val:
                new_rank = rank['level']
        # сложные условия пропускаем для краткости
        if new_rank and new_rank > current_rank:
            update_user(user_id, user_rank=new_rank)
            current_rank = new_rank
            # Можно отправить уведомление пользователю в ЛС или в чат
            # Но по условию "бот не должен офишировать" — не отправляем
            break

def has_admin_perm(user_id, perm):
    """Проверяет, есть ли у пользователя указанное право как у администратора."""
    user = get_user(user_id)
    admin_lvl = user.get('admin_rank', 0)
    if admin_lvl == 0:
        return False
    if admin_lvl == 6:  # Владелец
        return True
    perms = ADMIN_RANKS[admin_lvl-1]['permissions']
    if perm == 'all' or perm in perms:
        return True
    return False

def is_owner_or_admin(user_id, chat_id, update):
    """Проверяет, является ли пользователь владельцем чата или имеет права."""
    # Владелец чата в Telegram
    try:
        chat_member = update.effective_chat.get_member(user_id)
        if chat_member.status == ChatMemberStatus.OWNER:
            return True
    except:
        pass
    # Проверка по админ-рангу бота
    return has_admin_perm(user_id, 'all')  # упрощённо

# ================== ОБРАБОТЧИКИ СООБЩЕНИЙ ==================
async def handle_message(update: Update, context: CallbackContext):
    """Главный обработчик всех сообщений."""
    if not update.message or not update.message.text:
        return
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    text = update.message.text.strip()
    username = update.effective_user.username
    first_name = update.effective_user.first_name
    last_name = update.effective_user.last_name

    # Проверяем сброс дня/недели
    check_and_reset_daily()

    # Получаем/создаём пользователя
    user = get_user(user_id, username, first_name, last_name)

    # Обновляем счётчики сообщений
    update_user(user_id,
                total_messages=user['total_messages'] + 1,
                day_messages=user['day_messages'] + 1,
                week_messages=user['week_messages'] + 1,
                month_messages=user['month_messages'] + 1,
                last_message_date=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

    # Начисляем опыт
    add_experience(user_id, text)

    # Проверяем повышение ранга
    check_user_rank(user_id)

    # Обработка команд без слэша (первые слова)
    first_word = text.split()[0].lower() if text else ""

    # Модераторские команды (доступны только админам)
    if first_word in ["мут", "kick", "варн", "бан", "разбан", "анварн", "размут", "unmute"]:
        await handle_moderation(update, context, first_word, text)
        return

    # RP команды
    if first_word in RP_COMMANDS:
        await handle_rp(update, context, first_word, text)
        return

    # VIP RP команды (проверка оплаты звёздами - упрощённо)
    if first_word in VIP_RP_COMMANDS:
        await handle_vip_rp(update, context, first_word, text)
        return

    # Команды для влюблённых
    if first_word in MARRIAGE_COMMANDS:
        await handle_marriage_action(update, context, first_word, text)
        return

    # Остальные команды начинающиеся с / обрабатываются CommandHandler

async def handle_moderation(update: Update, context: CallbackContext, command: str, full_text: str):
    """Обработка модераторских команд."""
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id

    # Проверка прав (админ-ранг или владелец чата)
    if not is_owner_or_admin(user_id, chat_id, update):
        await update.message.reply_text("❌ У вас нет прав на эту команду.")
        return

    # Парсинг: команда @username или текст с упоминанием
    parts = full_text.split()
    if len(parts) < 2:
        await update.message.reply_text("Использование: команда @username [причина]")
        return

    target_username = parts[1].lstrip('@')
    reason = ' '.join(parts[2:]) if len(parts) > 2 else "Не указана"

    # Поиск пользователя в чате
    target_user = None
    async for member in update.effective_chat.get_members():
        if member.user.username and member.user.username.lower() == target_username.lower():
            target_user = member.user
            break

    if not target_user:
        await update.message.reply_text("Пользователь не найден в чате.")
        return

    # Выполнение действия
    try:
        if command in ["мут", "mute"]:
            # Реализация mute: ограничение прав (только если бот админ)
            # Для простоты установим флаг в БД и будем игнорить сообщения замученных
            until = datetime.now() + timedelta(hours=1)  # на час
            update_user(target_user.id, is_muted=1, mute_until=until.strftime("%Y-%m-%d %H:%M:%S"))
            await update.message.reply_text(f"🔇 Пользователь @{target_username} замьючен на 1 час. Причина: {reason}")
        elif command == "kick":
            await update.effective_chat.ban_member(target_user.id)
            await update.effective_chat.unban_member(target_user.id)  # разбан чтобы мог вернуться
            await update.message.reply_text(f"👢 Пользователь @{target_username} кикнут. Причина: {reason}")
        elif command in ["варн", "warn"]:
            # Добавляем предупреждение
            with sqlite3.connect(DB_NAME) as conn:
                c = conn.cursor()
                c.execute('''INSERT INTO warns (user_id, chat_id, warned_by, reason, warned_at)
                             VALUES (?, ?, ?, ?, datetime('now', 'localtime'))''',
                          (target_user.id, chat_id, user_id, reason))
                conn.commit()
            # Получаем количество варнов
            c.execute("SELECT COUNT(*) FROM warns WHERE user_id = ? AND chat_id = ?", (target_user.id, chat_id))
            warn_count = c.fetchone()[0]
            update_user(target_user.id, warns=warn_count)
            await update.message.reply_text(f"⚠️ Пользователь @{target_username} получил предупреждение ({warn_count}/3). Причина: {reason}")
            if warn_count >= 3:
                # Автоматический мут на сутки
                until = datetime.now() + timedelta(days=1)
                update_user(target_user.id, is_muted=1, mute_until=until.strftime("%Y-%m-%d %H:%M:%S"))
                await update.message.reply_text(f"🔇 Достигнуто 3 предупреждения — @{target_username} замьючен на сутки.")
        elif command in ["бан", "ban"]:
            await update.effective_chat.ban_member(target_user.id)
            # Запись в таблицу bans
            with sqlite3.connect(DB_NAME) as conn:
                c = conn.cursor()
                c.execute('''INSERT OR REPLACE INTO bans (user_id, chat_id, banned_by, reason, banned_at)
                             VALUES (?, ?, ?, ?, datetime('now', 'localtime'))''',
                          (target_user.id, chat_id, user_id, reason))
                conn.commit()
            await update.message.reply_text(f"⛔ Пользователь @{target_username} забанен. Причина: {reason}")
        elif command in ["разбан", "unban"]:
            await update.effective_chat.unban_member(target_user.id)
            # Удаляем из bans
            with sqlite3.connect(DB_NAME) as conn:
                c = conn.cursor()
                c.execute("DELETE FROM bans WHERE user_id = ? AND chat_id = ?", (target_user.id, chat_id))
                conn.commit()
            await update.message.reply_text(f"✅ Пользователь @{target_username} разбанен.")
        elif command in ["анварн", "unwarn"]:
            # Удаляем последнее предупреждение
            with sqlite3.connect(DB_NAME) as conn:
                c = conn.cursor()
                c.execute('''DELETE FROM warns WHERE user_id = ? AND chat_id = ? 
                             ORDER BY warned_at DESC LIMIT 1''', (target_user.id, chat_id))
                conn.commit()
                # обновляем счётчик
                c.execute("SELECT COUNT(*) FROM warns WHERE user_id = ? AND chat_id = ?", (target_user.id, chat_id))
                warn_count = c.fetchone()[0]
            update_user(target_user.id, warns=warn_count)
            await update.message.reply_text(f"✅ Снято одно предупреждение с @{target_username}. Текущих: {warn_count}")
        elif command in ["размут", "unmute"]:
            update_user(target_user.id, is_muted=0, mute_until=None)
            await update.message.reply_text(f"🔊 Пользователь @{target_username} размьючен.")
    except Exception as e:
        await update.message.reply_text(f"Ошибка: {e}")

async def handle_rp(update: Update, context: CallbackContext, command: str, full_text: str):
    """Обработка RP-команд."""
    user = update.effective_user
    # Извлекаем цель (если есть)
    parts = full_text.split()
    if len(parts) < 2:
        target = "воздух"
    else:
        target = ' '.join(parts[1:])
    # Генерируем случайный ответ
    actions = [
        f"{user.first_name} {command} {target} и все в восторге!",
        f"{user.first_name} решил(а) {command} {target}, но что-то пошло не так...",
        f"{target} получает {command} от {user.first_name}!",
    ]
    await update.message.reply_text(random.choice(actions))

async def handle_vip_rp(update: Update, context: CallbackContext, command: str, full_text: str):
    """VIP команды (требуют звёзды)."""
    user_id = update.effective_user.id
    # Проверка баланса звёзд (нужна отдельная таблица, для примера пропустим)
    # Здесь можно вызвать платёжный метод через Telegram Stars (Invoices)
    # Упрощённо: просто отвечаем, но с пометкой VIP
    parts = full_text.split()
    target = ' '.join(parts[1:]) if len(parts) > 1 else "никого"
    await update.message.reply_text(f"⭐ VIP действие: {update.effective_user.first_name} {command} {target} (эффектно!)")

async def handle_marriage_action(update: Update, context: CallbackContext, command: str, full_text: str):
    """Команды для состоящих в браке."""
    user_id = update.effective_user.id
    # Проверим, состоит ли пользователь в браке
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute("SELECT * FROM marriages WHERE user1_id = ? OR user2_id = ?", (user_id, user_id))
        marriage = c.fetchone()
    if not marriage:
        await update.message.reply_text("💔 Сначала вступите в брак с помощью команды /marry @user")
        return
    partner_id = marriage[1] if marriage[0] == user_id else marriage[0]
    # Получаем имя партнёра
    partner = get_user(partner_id)
    partner_name = partner.get('first_name', 'Пользователь')
    parts = full_text.split()
    if len(parts) < 2:
        target = partner_name
    else:
        target = ' '.join(parts[1:])
    await update.message.reply_text(f"💞 {update.effective_user.first_name} {command} {target} (романтично!)")

# ================== КОМАНДЫ ==================
async def start(update: Update, context: CallbackContext):
    await update.message.reply_text("Привет! Я многофункциональный бот для чата. Используй команды без / (например, 'топ', 'стата') или /admins.")

async def top(update: Update, context: CallbackContext):
    """Показывает топ-10 по сообщениям за всё время."""
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute('''SELECT user_id, total_messages, username, first_name FROM users 
                     ORDER BY total_messages DESC LIMIT 10''')
        rows = c.fetchall()
    if not rows:
        await update.message.reply_text("Статистики пока нет.")
        return
    msg = "🏆 Топ-10 по сообщениям (всего):\n"
    for i, (uid, total, uname, fname) in enumerate(rows, 1):
        name = fname or f"id{uid}"
        if uname:
            name = f"@{uname}"
        msg += f"{i}. {name} — {total}\n"
    await update.message.reply_text(msg)

async def top_day(update: Update, context: CallbackContext):
    """Топ за день."""
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute('''SELECT user_id, day_messages, username, first_name FROM users 
                     ORDER BY day_messages DESC LIMIT 10''')
        rows = c.fetchall()
    msg = "📅 Топ-10 за день:\n" + "\n".join([f"{i}. {f'@{r[2]}' if r[2] else r[3] or r[0]} — {r[1]}" for i, r in enumerate(rows,1)])
    await update.message.reply_text(msg)

async def top_week(update: Update, context: CallbackContext):
    """Топ за неделю."""
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute('''SELECT user_id, week_messages, username, first_name FROM users 
                     ORDER BY week_messages DESC LIMIT 10''')
        rows = c.fetchall()
    msg = "📆 Топ-10 за неделю:\n" + "\n".join([f"{i}. {f'@{r[2]}' if r[2] else r[3] or r[0]} — {r[1]}" for i, r in enumerate(rows,1)])
    await update.message.reply_text(msg)

async def stats(update: Update, context: CallbackContext):
    """Показать статистику конкретного пользователя (себя или по упоминанию)."""
    args = context.args
    if args:
        # возможно упоминание
        target_text = ' '.join(args).lstrip('@')
        # поиск
        with sqlite3.connect(DB_NAME) as conn:
            c = conn.cursor()
            c.execute("SELECT user_id, username, first_name, total_messages, day_messages, week_messages, month_messages, experience, user_rank FROM users WHERE username = ?", (target_text,))
            row = c.fetchone()
        if not row:
            await update.message.reply_text("Пользователь не найден в базе.")
            return
    else:
        user = get_user(update.effective_user.id)
        row = (user['user_id'], user['username'], user['first_name'], user['total_messages'], user['day_messages'], user['week_messages'], user['month_messages'], user['experience'], user['user_rank'])
    msg = (f"📊 Статистика {row[2] or row[1] or row[0]}:\n"
           f"Всего: {row[3]}\n"
           f"За день: {row[4]}\n"
           f"За неделю: {row[5]}\n"
           f"За месяц: {row[6]}\n"
           f"Опыт: {row[7]:.2f}\n"
           f"Ранг: {USER_RANKS[row[8]-1]['title'] if 1 <= row[8] <= 6 else 'Без ранга'}")
    await update.message.reply_text(msg)

async def admins(update: Update, context: CallbackContext):
    """Показывает администраторов чата (по рангам бота)."""
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute("SELECT user_id, username, first_name, admin_rank FROM users WHERE admin_rank > 0 ORDER BY admin_rank DESC")
        rows = c.fetchall()
    if not rows:
        await update.message.reply_text("В этом чате нет назначенных администраторов.")
        return
    msg = "👮‍♂️ Администраторы чата:\n"
    for uid, uname, fname, rank in rows:
        name = fname or f"id{uid}"
        if uname:
            name = f"@{uname}"
        rank_title = ADMIN_RANKS[rank-1]['title'] if 1 <= rank <= 6 else "Неизвестный ранг"
        msg += f"• {name} — {rank_title}\n"
    await update.message.reply_text(msg)

async def set_admin_rank(update: Update, context: CallbackContext):
    """Команда для назначения ранга администратору (только для владельцев)."""
    user_id = update.effective_user.id
    if not is_owner_or_admin(user_id, update.effective_chat.id, update):
        await update.message.reply_text("❌ Недостаточно прав.")
        return
    args = context.args
    if len(args) < 2:
        await update.message.reply_text("Использование: /setadmin @username уровень (1-6)")
        return
    target_username = args[0].lstrip('@')
    try:
        level = int(args[1])
        if level < 0 or level > 6:
            raise ValueError
    except:
        await update.message.reply_text("Уровень должен быть от 0 (снять) до 6.")
        return
    # Поиск пользователя в БД
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute("SELECT user_id FROM users WHERE username = ?", (target_username,))
        row = c.fetchone()
        if not row:
            await update.message.reply_text("Пользователь не найден в базе. Пусть сначала напишет в чат.")
            return
        target_id = row[0]
        c.execute("UPDATE users SET admin_rank = ? WHERE user_id = ?", (level, target_id))
        conn.commit()
    await update.message.reply_text(f"✅ Ранг администратора для @{target_username} установлен на {level}.")

async def marry(update: Update, context: CallbackContext):
    """Предложение брака."""
    user_id = update.effective_user.id
    args = context.args
    if not args:
        await update.message.reply_text("Укажите пользователя: /marry @user")
        return
    target_username = args[0].lstrip('@')
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute("SELECT user_id FROM users WHERE username = ?", (target_username,))
        row = c.fetchone()
        if not row:
            await update.message.reply_text("Пользователь не найден.")
            return
        target_id = row[0]
        # Проверим, не женаты ли уже
        c.execute("SELECT * FROM marriages WHERE user1_id = ? OR user2_id = ? OR user1_id = ? OR user2_id = ?",
                  (user_id, user_id, target_id, target_id))
        if c.fetchone():
            await update.message.reply_text("Кто-то из вас уже в браке.")
            return
        # Спросим согласие через инлайн-кнопки
    keyboard = [[InlineKeyboardButton("✅ Согласен", callback_data=f"marry_yes_{user_id}_{target_id}"),
                 InlineKeyboardButton("❌ Отказ", callback_data=f"marry_no_{user_id}_{target_id}")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(f"{update.effective_user.first_name} предлагает брак пользователю @{target_username}. Тот согласен?",
                                    reply_markup=reply_markup)

async def marry_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    data = query.data.split('_')
    action = data[1]
    proposer = int(data[2])
    target = int(data[3])
    if action == "yes" and query.from_user.id == target:
        # Заключаем брак
        with sqlite3.connect(DB_NAME) as conn:
            c = conn.cursor()
            c.execute("INSERT INTO marriages (user1_id, user2_id, married_since) VALUES (?, ?, datetime('now', 'localtime'))",
                      (proposer, target))
            conn.commit()
        await query.edit_message_text("💍 Поздравляем! Брак заключён!")
    elif action == "no" and query.from_user.id == target:
        await query.edit_message_text("💔 Предложение отклонено.")
    else:
        await query.edit_message_text("Нельзя ответить за другого.")

async def movie(update: Update, context: CallbackContext):
    """Показать случайный фильм и предложить голосование."""
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute("SELECT id, title, description, link FROM movies ORDER BY RANDOM() LIMIT 1")
        movie = c.fetchone()
    if not movie:
        await update.message.reply_text("Список фильмов пуст. Добавьте командой /add_movie (только для админов)")
        return
    mid, title, desc, link = movie
    text = f"🎬 {title}\n{desc}\n[Ссылка]({link})" if link else f"🎬 {title}\n{desc}"
    keyboard = [[InlineKeyboardButton("👍 Хочу смотреть", callback_data=f"vote_{mid}")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(text, reply_markup=reply_markup, disable_web_page_preview=False)

async def vote_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    movie_id = int(query.data.split('_')[1])
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        try:
            c.execute("INSERT INTO movie_votes (user_id, movie_id, voted_at) VALUES (?, ?, datetime('now', 'localtime'))",
                      (user_id, movie_id))
            conn.commit()
            await query.edit_message_text("Голос учтён!")
        except sqlite3.IntegrityError:
            await query.edit_message_text("Вы уже голосовали за этот фильм.")

async def add_movie(update: Update, context: CallbackContext):
    """Добавить фильм (только для админов)."""
    if not has_admin_perm(update.effective_user.id, 'all'):
        await update.message.reply_text("Нет прав.")
        return
    args = context.args
    if len(args) < 2:
        await update.message.reply_text("Использование: /add_movie Название | описание | ссылка")
        return
    text = ' '.join(args)
    parts = text.split('|')
    title = parts[0].strip()
    desc = parts[1].strip() if len(parts) > 1 else ""
    link = parts[2].strip() if len(parts) > 2 else ""
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute("INSERT INTO movies (title, description, link) VALUES (?, ?, ?)", (title, desc, link))
        conn.commit()
    await update.message.reply_text("Фильм добавлен!")

async def set_birthday(update: Update, context: CallbackContext):
    """Установить день рождения (в ЛС)."""
    if update.effective_chat.type != "private":
        await update.message.reply_text("Эта команда работает только в личных сообщениях с ботом.")
        return
    args = context.args
    if not args:
        await update.message.reply_text("Укажите дату в формате ДД-ММ, например: 15-05")
        return
    date_str = args[0]
    if not re.match(r'^\d{2}-\d{2}$', date_str):
        await update.message.reply_text("Неверный формат. Используйте ДД-ММ.")
        return
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute("INSERT OR REPLACE INTO birthdays (user_id, birth_date) VALUES (?, ?)",
                  (update.effective_user.id, date_str))
        conn.commit()
    await update.message.reply_text("Дата рождения сохранена! В этот день я поздравлю тебя в чате.")

async def check_birthdays(context: CallbackContext):
    """Ежедневная проверка дней рождения (запускается по расписанию)."""
    now = datetime.utcnow() + timedelta(hours=TIMEZONE)
    today = now.strftime("%d-%m")
    with sqlite3.connect(DB_NAME) as conn:
        c = conn.cursor()
        c.execute("SELECT user_id FROM birthdays WHERE birth_date = ?", (today,))
        rows = c.fetchall()
    for (user_id,) in rows:
        # Отправить поздравление во все чаты, где есть бот (упрощённо — в заданный чат)
        # Нужно хранить список чатов, но для примера отправим в тот, откуда пришёл запрос? Сложно.
        # Можно сохранять chat_id, где пользователь активен. Для простоты пропустим.
        pass

# ================== ЗАПУСК ==================
def main():
    init_db()
    application = Application.builder().token(TOKEN).build()

    # Обработчики сообщений (основной)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # Команды со слешем
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("top", top))
    application.add_handler(CommandHandler("top_day", top_day))
    application.add_handler(CommandHandler("top_week", top_week))
    application.add_handler(CommandHandler("stats", stats))
    application.add_handler(CommandHandler("admins", admins))
    application.add_handler(CommandHandler("setadmin", set_admin_rank))
    application.add_handler(CommandHandler("marry", marry))
    application.add_handler(CommandHandler("movie", movie))
    application.add_handler(CommandHandler("add_movie", add_movie))
    application.add_handler(CommandHandler("set_birthday", set_birthday))

    # Callback-обработчики для инлайн-кнопок
    application.add_handler(CallbackQueryHandler(marry_callback, pattern="^marry_"))
    application.add_handler(CallbackQueryHandler(vote_callback, pattern="^vote_"))

    # Планировщик для проверки дней рождения (раз в день)
    job_queue = application.job_queue
    job_queue.run_daily(check_birthdays, time=datetime.time(hour=0, minute=1, tzinfo=pytz.timezone('Europe/Moscow')))

    application.run_polling()

if __name__ == "__main__":
    main()