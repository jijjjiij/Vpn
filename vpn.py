import asyncio
import sqlite3
import datetime
import time
import logging
from typing import Optional, Tuple, List

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

import requests

# =====================================================
# КОНФИГУРАЦИЯ
# =====================================================

BOT_TOKEN = "8731889904:AAH9bjm07c4LNos0PbZV34d3cm7Tfg78d5U"
ADMIN_IDS = [8944641597]

# Platega (замените на свой ключ)
PLATEGA_API_KEY = "YOUR_PLATEGA_API_KEY"
PLATEGA_API_URL = "https://api.platega.io/v1"

# CryptoBot
CRYPTO_BOT_TOKEN = "627629:AA3qDjZ8zHNuOJrETVPCKq7yFFPPvD3omqx"

# Тарифы
TARIFFS = {
    "forever": {
        "name": "🔥 Навсегда",
        "price": 500,
        "days": 36500
    }
}

# Ссылка для подключения (ЗАМЕНИТЕ НА СВОЮ)
VPN_LINK = "https://happ.cloud/connect?config=your_delta_config_here"

# Контакты поддержки
SUPPORT_EMAIL = "support@delta.vpn"
SUPPORT_USERNAME = "@delta_support"

# =====================================================
# БАЗА ДАННЫХ (SQLite)
# =====================================================

DB_PATH = "delta.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            tariff TEXT,
            until_date TEXT,
            paid INTEGER DEFAULT 0,
            manual_granted INTEGER DEFAULT 0
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            order_id TEXT,
            amount INTEGER,
            status TEXT,
            created_at TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS admin_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER,
            action TEXT,
            target_id INTEGER,
            timestamp TEXT
        )
    """)
    conn.commit()
    conn.close()

def get_user(user_id: int) -> Optional[Tuple]:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return row

def create_user(user_id: int, username: str):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("INSERT OR IGNORE INTO users (user_id, username, paid) VALUES (?, ?, 0)", (user_id, username))
    conn.commit()
    conn.close()

def set_subscription(user_id: int, tariff_key: str, days: int, source: str = "auto"):
    until = (datetime.datetime.now() + datetime.timedelta(days=days)).isoformat()
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "UPDATE users SET tariff = ?, until_date = ?, paid = 1, manual_granted = ? WHERE user_id = ?",
        (tariff_key, until, 1 if source == "manual" else 0, user_id)
    )
    conn.commit()
    conn.close()

def revoke_subscription(user_id: int):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("UPDATE users SET paid = 0, until_date = NULL, manual_granted = 0 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def save_payment(user_id: int, order_id: str, amount: int, status: str = "pending"):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO payments (user_id, order_id, amount, status, created_at) VALUES (?, ?, ?, ?, ?)",
        (user_id, order_id, amount, status, datetime.datetime.now().isoformat())
    )
    conn.commit()
    conn.close()

def update_payment_status(order_id: str, status: str):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("UPDATE payments SET status = ? WHERE order_id = ?", (status, order_id))
    conn.commit()
    conn.close()

def log_admin_action(admin_id: int, action: str, target_id: int):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO admin_logs (admin_id, action, target_id, timestamp) VALUES (?, ?, ?, ?)",
        (admin_id, action, target_id, datetime.datetime.now().isoformat())
    )
    conn.commit()
    conn.close()

def get_all_users() -> List[Tuple]:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT user_id, username, tariff, until_date, paid, manual_granted FROM users ORDER BY user_id")
    rows = cur.fetchall()
    conn.close()
    return rows

def get_active_subscriptions() -> List[Tuple]:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    now = datetime.datetime.now().isoformat()
    cur.execute("""
        SELECT user_id, username, tariff, until_date, manual_granted 
        FROM users 
        WHERE paid = 1 AND until_date > ?
        ORDER BY until_date
    """, (now,))
    rows = cur.fetchall()
    conn.close()
    return rows

def is_subscription_active(user_id: int) -> bool:
    user = get_user(user_id)
    if user and user[3]:
        until = datetime.datetime.fromisoformat(user[3])
        return until > datetime.datetime.now()
    return False

# =====================================================
# ПЛАТЕЖИ
# =====================================================

def create_platega_payment(amount: int, user_id: int) -> dict:
    order_id = f"order_{user_id}_{int(time.time())}"
    payload = {
        "amount": amount,
        "currency": "RUB",
        "description": f"Delta VPN подписка навсегда для {user_id}",
        "order_id": order_id,
        "success_url": "https://t.me/delta_bot?start=success",
        "fail_url": "https://t.me/delta_bot?start=fail",
        "callback_url": "https://your-server.com/webhook/platega"
    }
    headers = {
        "Authorization": f"Bearer {PLATEGA_API_KEY}",
        "Content-Type": "application/json"
    }
    response = requests.post(
        f"{PLATEGA_API_URL}/payments",
        json=payload,
        headers=headers,
        timeout=30
    )
    if response.status_code == 200:
        data = response.json()
        return {
            "payment_url": data.get("payment_url"),
            "order_id": order_id
        }
    else:
        raise Exception(f"Platega ошибка: {response.status_code} - {response.text}")

def create_crypto_payment(amount_rub: int, user_id: int) -> dict:
    order_id = f"crypto_{user_id}_{int(time.time())}"
    usdt_amount = round(amount_rub / 100, 2)
    if usdt_amount < 1:
        usdt_amount = 1
    payload = {
        "asset": "USDT",
        "amount": str(usdt_amount),
        "description": "Delta VPN подписка навсегда",
        "payload": order_id,
        "paid_btn_name": "openBot",
        "paid_btn_url": "https://t.me/delta_bot"
    }
    headers = {
        "Crypto-Pay-API-Token": CRYPTO_BOT_TOKEN,
        "Content-Type": "application/json"
    }
    response = requests.post(
        "https://pay.crypt.bot/api/createInvoice",
        json=payload,
        headers=headers,
        timeout=30
    )
    if response.status_code == 200:
        data = response.json()
        if data.get("ok"):
            invoice = data["result"]
            save_payment(user_id, order_id, amount_rub, "pending_crypto")
            return {
                "payment_url": invoice.get("pay_url"),
                "order_id": order_id,
                "invoice_id": invoice.get("invoice_id")
            }
        else:
            raise Exception(f"CryptoBot ошибка: {data}")
    else:
        raise Exception(f"CryptoBot ошибка: {response.status_code} - {response.text}")

def check_crypto_payment(invoice_id: int) -> str:
    headers = {"Crypto-Pay-API-Token": CRYPTO_BOT_TOKEN}
    params = {"invoice_ids": invoice_id}
    response = requests.get(
        "https://pay.crypt.bot/api/getInvoices",
        params=params,
        headers=headers,
        timeout=30
    )
    if response.status_code == 200:
        data = response.json()
        if data.get("ok") and data["result"]["items"]:
            invoice = data["result"]["items"][0]
            status = invoice.get("status")
            if status == "paid":
                return "paid"
            elif status in ["expired", "cancelled"]:
                return "failed"
            else:
                return "pending"
    return "pending"

# =====================================================
# FSM СОСТОЯНИЯ ДЛЯ АДМИНА
# =====================================================

class AdminStates(StatesGroup):
    awaiting_grant_id = State()
    awaiting_revoke_id = State()

# =====================================================
# КЛАВИАТУРЫ
# =====================================================

def main_menu_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(
        InlineKeyboardButton(text="🚀 Ускорить интернет — 500 ₽", callback_data="buy"),
        InlineKeyboardButton(text="ℹ️ О Delta", callback_data="about"),
        InlineKeyboardButton(text="📄 Политика конфиденциальности", callback_data="privacy"),
        InlineKeyboardButton(text="🆘 Поддержка", callback_data="support"),
        InlineKeyboardButton(text="✅ Проверить подписку", callback_data="check_sub")
    )
    return kb

def payment_methods_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(
        InlineKeyboardButton(text="💳 Карта / СБП", callback_data="pay_card"),
        InlineKeyboardButton(text="🪙 Крипто (USDT)", callback_data="pay_crypto")
    )
    kb.add(InlineKeyboardButton(text="🔙 Назад", callback_data="back"))
    return kb

def admin_menu_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(
        InlineKeyboardButton(text="👥 Все пользователи", callback_data="admin_users"),
        InlineKeyboardButton(text="✅ Активные подписки", callback_data="admin_active"),
        InlineKeyboardButton(text="➕ Выдать подписку", callback_data="admin_grant"),
        InlineKeyboardButton(text="❌ Отозвать подписку", callback_data="admin_revoke"),
        InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats"),
        InlineKeyboardButton(text="📋 Логи", callback_data="admin_logs")
    )
    kb.add(InlineKeyboardButton(text="🔙 Выход", callback_data="back"))
    return kb

def admin_users_keyboard(users: list, page: int = 0) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=2)
    per_page = 10
    start = page * per_page
    end = min(start + per_page, len(users))
    for user in users[start:end]:
        user_id, username, tariff, until, paid, manual = user
        status = "✅" if paid and until and until > datetime.datetime.now().isoformat() else "❌"
        kb.add(InlineKeyboardButton(
            text=f"{status} {user_id} (@{username or 'no_name'})",
            callback_data=f"admin_user_{user_id}"
        ))
    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton(text="◀️ Назад", callback_data=f"admin_users_page_{page-1}"))
    if end < len(users):
        nav_buttons.append(InlineKeyboardButton(text="Вперед ▶️", callback_data=f"admin_users_page_{page+1}"))
    if nav_buttons:
        kb.add(*nav_buttons)
    kb.add(InlineKeyboardButton(text="🔙 Назад", callback_data="admin"))
    return kb

def copy_link_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(
        InlineKeyboardButton(text="📋 Скопировать ссылку", callback_data="copy_link"),
        InlineKeyboardButton(text="ℹ️ О Delta", callback_data="about")
    )
    return kb

# =====================================================
# БОТ
# =====================================================

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# =====================================================
# ХЕНДЛЕРЫ КОМАНД
# =====================================================

@dp.message(Command("start"))
async def cmd_start(message: Message):
    user_id = message.from_user.id
    username = message.from_user.username or "unknown"
    create_user(user_id, username)
    
    if is_subscription_active(user_id):
        text = (
            "🚀 **Delta — ускоритель интернета**\n\n"
            "✅ У вас активная подписка **навсегда**!\n\n"
            "📌 **Инструкция по подключению:**\n"
            "1️⃣ Скачайте HAPP: https://happ.cloud/\n"
            "2️⃣ Нажмите **+** в приложении\n"
            "3️⃣ Вставьте ссылку из буфера обмена\n\n"
            "🔗 **Ваша ссылка:**\n"
            f"`{VPN_LINK}`\n\n"
            "👇 Нажмите кнопку, чтобы скопировать:"
        )
        await message.answer(text, parse_mode="Markdown", reply_markup=copy_link_keyboard())
    else:
        text = (
            "🚀 **Delta — ускоритель интернета**\n\n"
            "Добро пожаловать! Здесь можно купить доступ к суперскоростному интернету **навсегда**.\n"
            "💰 Стоимость: **500 ₽**\n\n"
            "После оплаты вы получите ссылку для подключения в HAPP.\n"
            "📌 Все документы доступны по кнопкам ниже.\n\n"
            "🔻 Выберите действие:"
        )
        await message.answer(text, parse_mode="Markdown", reply_markup=main_menu_keyboard())

@dp.message(Command("admin"))
async def cmd_admin(message: Message):
    user_id = message.from_user.id
    if user_id not in ADMIN_IDS:
        await message.answer("⛔ У вас нет доступа к админ-панели.")
        return
    text = "🔧 **Админ-панель Delta**\n\nВыберите действие:"
    await message.answer(text, parse_mode="Markdown", reply_markup=admin_menu_keyboard())

@dp.message(Command("check"))
async def cmd_check(message: Message):
    user_id = message.from_user.id
    if is_subscription_active(user_id):
        user = get_user(user_id)
        until = datetime.datetime.fromisoformat(user[3])
        remaining = (until - datetime.datetime.now()).days
        await message.answer(f"✅ Ваша подписка активна. Осталось {remaining} дней.")
    else:
        await message.answer("❌ У вас нет активной подписки. Купите за 500 ₽.")

@dp.message(Command("privacy"))
@dp.message(Command("policy"))
async def cmd_privacy(message: Message):
    await message.answer(get_privacy_policy_text(), parse_mode="Markdown", disable_web_page_preview=False)

# =====================================================
# ПОЛИТИКА КОНФИДЕНЦИАЛЬНОСТИ
# =====================================================

def get_privacy_policy_text() -> str:
    return """
📄 **Политика конфиденциальности Delta**

**1. Общие положения**
1.1. Настоящая Политика конфиденциальности (далее — Политика) регулирует порядок сбора, обработки и хранения персональных данных пользователей сервиса Delta (далее — Сервис).
1.2. Используя Сервис, вы даете согласие на обработку ваших данных в соответствии с настоящей Политикой.

**2. Какие данные мы собираем**
2.1. Мы собираем следующие данные:
- Telegram ID
- Имя пользователя (username)
- Данные о платежах (сумма, дата, статус)
- История подписок

2.2. Мы НЕ собираем:
- Данные о вашем интернет-трафике
- Пароли и личную переписку
- Геолокацию (без вашего согласия)

**3. Как мы используем данные**
3.1. Ваши данные используются исключительно для:
- Идентификации пользователя
- Обработки платежей
- Управления подпиской
- Связи с поддержкой

3.2. Мы не передаем ваши данные третьим лицам, за исключением случаев, предусмотренных законодательством РФ.

**4. Платежные данные**
4.1. Все платежи обрабатываются через платежных провайдеров (Platega, CryptoBot). Мы не храним данные ваших банковских карт.
4.2. Платежные провайдеры имеют собственные политики конфиденциальности, с которыми вы можете ознакомиться на их сайтах.

**5. Хранение данных**
5.1. Ваши данные хранятся в зашифрованном виде на серверах в РФ.
5.2. Срок хранения — до момента удаления аккаунта или в течение 3 лет после последней активности.

**6. Удаление данных**
6.1. Вы можете запросить удаление всех ваших данных, написав в поддержку: {SUPPORT_EMAIL}
6.2. Ваши данные будут удалены в течение 72 часов.

**7. Изменения в Политике**
7.1. Мы оставляем за собой право изменять настоящую Политику. Обновления публикуются в канале @delta_news.

**8. Контакты**
По всем вопросам, связанным с политикой конфиденциальности, обращайтесь:
📧 {SUPPORT_EMAIL}
📱 {SUPPORT_USERNAME}

*Дата последнего обновления: 23 августа 2026 г.*
""".format(SUPPORT_EMAIL=SUPPORT_EMAIL, SUPPORT_USERNAME=SUPPORT_USERNAME)

# =====================================================
# КОЛБЭКИ
# =====================================================

@dp.callback_query(F.data == "back")
async def back_to_main(callback: CallbackQuery):
    await callback.message.edit_text(
        "🚀 **Delta — ускоритель интернета**\n\nВыберите действие:",
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "about")
async def about_delta(callback: CallbackQuery):
    text = (
        "🚀 **О Delta**\n\n"
        "Delta — это инновационный ускоритель интернета, который позволяет:\n"
        "✅ Обходить региональные ограничения\n"
        "✅ Увеличивать скорость доступа\n"
        "✅ Обеспечивать безопасное соединение\n\n"
        "🔒 Без логов, высокая скорость, серверы в 10 странах.\n"
        "💳 Оплата разовая — доступ **навсегда**.\n\n"
        "📱 Работает с HAPP: https://happ.cloud/"
    )
    await callback.message.edit_text(
        text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(row_width=1).add(
            InlineKeyboardButton(text="🔙 Назад", callback_data="back")
        )
    )
    await callback.answer()

@dp.callback_query(F.data == "privacy")
async def privacy_policy(callback: CallbackQuery):
    await callback.message.edit_text(
        get_privacy_policy_text(),
        parse_mode="Markdown",
        disable_web_page_preview=False,
        reply_markup=InlineKeyboardMarkup(row_width=1).add(
            InlineKeyboardButton(text="🔙 Назад", callback_data="back")
        )
    )
    await callback.answer()

@dp.callback_query(F.data == "support")
async def support_delta(callback: CallbackQuery):
    text = (
        "🆘 **Поддержка Delta**\n\n"
        f"📧 Email: {SUPPORT_EMAIL}\n"
        f"📱 Telegram: {SUPPORT_USERNAME}\n"
        "📌 Канал новостей: @delta_news\n\n"
        "⏱️ Время ответа: 1-2 часа (в будни)\n\n"
        "Часто задаваемые вопросы:\n"
        "❓ Как подключиться? → /start\n"
        "❓ Проверить подписку → /check\n"
        "❓ Политика → /privacy"
    )
    await callback.message.edit_text(
        text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(row_width=1).add(
            InlineKeyboardButton(text="🔙 Назад", callback_data="back")
        )
    )
    await callback.answer()

@dp.callback_query(F.data == "check_sub")
async def check_subscription(callback: CallbackQuery):
    user_id = callback.from_user.id
    if is_subscription_active(user_id):
        user = get_user(user_id)
        until = datetime.datetime.fromisoformat(user[3])
        remaining = (until - datetime.datetime.now()).days
        text = f"✅ Подписка активна. Осталось {remaining} дней."
    else:
        text = "❌ Нет активной подписки. Купите за 500 ₽."
    await callback.answer(text, show_alert=True)

@dp.callback_query(F.data == "buy")
async def buy_subscription(callback: CallbackQuery):
    text = (
        "🚀 **Покупка доступа Delta**\n\n"
        f"💰 Стоимость: {TARIFFS['forever']['price']} ₽\n"
        "📅 Срок: **навсегда**\n"
        "📱 Работает через HAPP\n\n"
        "Выберите способ оплаты:"
    )
    await callback.message.edit_text(
        text,
        parse_mode="Markdown",
        reply_markup=payment_methods_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "pay_card")
async def pay_card(callback: CallbackQuery):
    user_id = callback.from_user.id
    try:
        result = create_platega_payment(TARIFFS["forever"]["price"], user_id)
        payment_url = result.get("payment_url")
        order_id = result.get("order_id")
        
        save_payment(user_id, order_id, TARIFFS["forever"]["price"], "pending")
        
        text = (
            f"💳 **Оплата картой / СБП**\n\n"
            f"📦 Тариф: {TARIFFS['forever']['name']}\n"
            f"💰 Сумма: {TARIFFS['forever']['price']} ₽\n\n"
            f"🔗 [Перейти к оплате]({payment_url})\n\n"
            "✅ После оплаты подписка активируется автоматически.\n"
            "⏱️ Обычно занимает 1-2 минуты.\n\n"
            "📌 Если оплата не отобразилась, нажмите кнопку проверки."
        )
        kb = InlineKeyboardMarkup(row_width=1)
        kb.add(
            InlineKeyboardButton(text="🔄 Проверить оплату", callback_data=f"check_payment_{order_id}"),
            InlineKeyboardButton(text="🔙 Назад", callback_data="buy")
        )
        await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=kb)
    except Exception as e:
        await callback.message.answer(f"❌ Ошибка: {str(e)}")
        logging.error(f"Payment error: {e}")
    await callback.answer()

@dp.callback_query(F.data == "pay_crypto")
async def pay_crypto(callback: CallbackQuery):
    user_id = callback.from_user.id
    try:
        result = create_crypto_payment(TARIFFS["forever"]["price"], user_id)
        payment_url = result.get("payment_url")
        invoice_id = result.get("invoice_id")
        
        text = (
            f"🪙 **Оплата криптовалютой (USDT)**\n\n"
            f"📦 Тариф: {TARIFFS['forever']['name']}\n"
            f"💰 Сумма: ~{round(TARIFFS['forever']['price']/100, 2)} USDT\n\n"
            f"🔗 [Перейти к оплате]({payment_url})\n\n"
            "✅ Оплата автоматически подтвердится после 3 подтверждений в сети.\n"
            "⏱️ Обычно занимает 5-15 минут.\n\n"
            "📌 Если оплата не отобразилась, нажмите кнопку проверки."
        )
        kb = InlineKeyboardMarkup(row_width=1)
        kb.add(
            InlineKeyboardButton(text="🔄 Проверить оплату", callback_data=f"check_crypto_{invoice_id}"),
            InlineKeyboardButton(text="🔙 Назад", callback_data="buy")
        )
        await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=kb)
        save_payment(user_id, f"crypto_{user_id}_{int(time.time())}", TARIFFS["forever"]["price"], "pending_crypto")
    except Exception as e:
        await callback.message.answer(f"❌ Ошибка: {str(e)}")
        logging.error(f"Crypto payment error: {e}")
    await callback.answer()

@dp.callback_query(F.data.startswith("check_payment_"))
async def check_payment(callback: CallbackQuery):
    user_id = callback.from_user.id
    order_id = callback.data.replace("check_payment_", "")
    try:
        headers = {"Authorization": f"Bearer {PLATEGA_API_KEY}"}
        resp = requests.get(f"{PLATEGA_API_URL}/payments/{order_id}", headers=headers, timeout=30)
        
        if resp.status_code == 200:
            status = resp.json().get("status")
            update_payment_status(order_id, status)
            
            if status == "paid":
                set_subscription(user_id, "forever", TARIFFS["forever"]["days"], "auto")
                text = (
                    f"✅ **Оплата подтверждена!**\n\n"
                    f"Подписка **{TARIFFS['forever']['name']}** активирована.\n\n"
                    "📌 **Инструкция по подключению:**\n"
                    "1️⃣ Скачайте HAPP: https://happ.cloud/\n"
                    "2️⃣ Нажмите **+** в приложении\n"
                    "3️⃣ Вставьте ссылку из буфера обмена\n\n"
                    f"🔗 **Ваша ссылка:**\n`{VPN_LINK}`"
                )
                kb = InlineKeyboardMarkup(row_width=1)
                kb.add(InlineKeyboardButton(text="📋 Скопировать ссылку", callback_data="copy_link"))
                await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=kb)
            elif status == "pending":
                await callback.answer("⏳ Платеж еще обрабатывается. Подождите 1-2 минуты.", show_alert=True)
            else:
                await callback.answer(f"❌ Платеж не прошел. Статус: {status}", show_alert=True)
        else:
            await callback.answer("❌ Не удалось проверить платеж.", show_alert=True)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {str(e)}", show_alert=True)

@dp.callback_query(F.data.startswith("check_crypto_"))
async def check_crypto(callback: CallbackQuery):
    user_id = callback.from_user.id
    invoice_id = int(callback.data.replace("check_crypto_", ""))
    try:
        status = check_crypto_payment(invoice_id)
        if status == "paid":
            set_subscription(user_id, "forever", TARIFFS["forever"]["days"], "auto")
            text = (
                f"✅ **Оплата криптовалютой подтверждена!**\n\n"
                f"Подписка **{TARIFFS['forever']['name']}** активирована.\n\n"
                "📌 **Инструкция по подключению:**\n"
                "1️⃣ Скачайте HAPP: https://happ.cloud/\n"
                "2️⃣ Нажмите **+** в приложении\n"
                "3️⃣ Вставьте ссылку из буфера обмена\n\n"
                f"🔗 **Ваша ссылка:**\n`{VPN_LINK}`"
            )
            kb = InlineKeyboardMarkup(row_width=1)
            kb.add(InlineKeyboardButton(text="📋 Скопировать ссылку", callback_data="copy_link"))
            await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=kb)
        elif status == "pending":
            await callback.answer("⏳ Платеж еще обрабатывается. Проверьте через 5-10 минут.", show_alert=True)
        else:
            await callback.answer("❌ Платеж не прошел или истек.", show_alert=True)
    except Exception as e:
        await callback.answer(f"❌ Ошибка: {str(e)}", show_alert=True)

@dp.callback_query(F.data == "copy_link")
async def copy_link(callback: CallbackQuery):
    user_id = callback.from_user.id
    if not is_subscription_active(user_id):
        await callback.answer("❌ У вас нет активной подписки.", show_alert=True)
        return
    
    text = (
        f"🔗 **Ваша ссылка для подключения:**\n\n"
        f"`{VPN_LINK}`\n\n"
        "📌 **Инструкция:**\n"
        "1️⃣ Скопируйте ссылку\n"
        "2️⃣ Откройте HAPP\n"
        "3️⃣ Нажмите **+** в приложении\n"
        "4️⃣ Вставьте ссылку из буфера обмена\n\n"
        "✅ Готово! Вы подключены к Delta!"
    )
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(InlineKeyboardButton(text="📋 Копировать", callback_data="copy_link_action"))
    await callback.message.answer(text, parse_mode="Markdown", reply_markup=kb)
    await callback.answer("📋 Ссылка отправлена")

@dp.callback_query(F.data == "copy_link_action")
async def copy_link_action(callback: CallbackQuery):
    await callback.answer(f"🔗 Ссылка скопирована!\n{VPN_LINK}", show_alert=True)

# =====================================================
# АДМИН-ПАНЕЛЬ
# =====================================================

@dp.callback_query(F.data == "admin")
async def admin_panel(callback: CallbackQuery):
    user_id = callback.from_user.id
    if user_id not in ADMIN_IDS:
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    text = "🔧 **Админ-панель Delta**\n\nВыберите действие:"
    await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=admin_menu_keyboard())
    await callback.answer()

@dp.callback_query(F.data == "admin_users")
async def admin_users(callback: CallbackQuery):
    user_id = callback.from_user.id
    if user_id not in ADMIN_IDS:
        return
    users = get_all_users()
    if not users:
        await callback.answer("👥 Пользователей нет", show_alert=True)
        return
    text = f"👥 **Все пользователи:** {len(users)}\n\nНажмите на пользователя для управления:"
    await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=admin_users_keyboard(users, 0))
    await callback.answer()

@dp.callback_query(F.data.startswith("admin_users_page_"))
async def admin_users_page(callback: CallbackQuery):
    user_id = callback.from_user.id
    if user_id not in ADMIN_IDS:
        return
    page = int(callback.data.replace("admin_users_page_", ""))
    users = get_all_users()
    if users:
        text = f"👥 **Все пользователи:** {len(users)}\n\nНажмите на пользователя для управления:"
        await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=admin_users_keyboard(users, page))
    await callback.answer()

@dp.callback_query(F.data.startswith("admin_user_"))
async def admin_user_detail(callback: CallbackQuery):
    user_id = callback.from_user.id
    if user_id not in ADMIN_IDS:
        return
    target_id = int(callback.data.replace("admin_user_", ""))
    user = get_user(target_id)
    if not user:
        await callback.answer("❌ Пользователь не найден", show_alert=True)
        return
    
    username = user[1] or "нет"
    tariff = user[2] or "нет"
    until = user[3] or "нет"
    paid = "✅" if user[4] else "❌"
    manual = "✅" if user[5] else "❌"
    
    if until != "нет":
        until_date = datetime.datetime.fromisoformat(until)
        if until_date > datetime.datetime.now():
            remaining = (until_date - datetime.datetime.now()).days
            status_text = f"✅ Активна (осталось {remaining} дн.)"
        else:
            status_text = "❌ Истекла"
    else:
        status_text = "❌ Нет подписки"
    
    text = (
        f"👤 **Информация о пользователе**\n\n"
        f"🆔 ID: {target_id}\n"
        f"👤 Username: @{username}\n"
        f"📦 Тариф: {tariff}\n"
        f"📅 До: {until}\n"
        f"📊 Статус: {status_text}\n"
        f"💳 Оплачено: {paid}\n"
        f"✋ Выдано вручную: {manual}\n\n"
        "Выберите действие:"
    )
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(
        InlineKeyboardButton(text="➕ Выдать подписку", callback_data=f"admin_grant_{target_id}"),
        InlineKeyboardButton(text="❌ Отозвать", callback_data=f"admin_revoke_{target_id}")
    )
    kb.add(InlineKeyboardButton(text="🔙 Назад", callback_data="admin_users"))
    await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=kb)
    await callback.answer()

@dp.callback_query(F.data == "admin_active")
async def admin_active(callback: CallbackQuery):
    user_id = callback.from_user.id
    if user_id not in ADMIN_IDS:
        return
    subs = get_active_subscriptions()
    if not subs:
        text = "📊 **Активных подписок:** 0"
    else:
        text = f"📊 **Активных подписок:** {len(subs)}\n\n"
        for sub in subs[:20]:
            uid, username, tariff, until, manual = sub
            until_date = datetime.datetime.fromisoformat(until)
            remaining = (until_date - datetime.datetime.now()).days
            source = "🔹 Ручная" if manual else "🔹 Авто"
            text += f"👤 {uid} (@{username or 'no_name'}) — {remaining} дн. {source}\n"
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(InlineKeyboardButton(text="🔙 Назад", callback_data="admin"))
    await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=kb)
    await callback.answer()

@dp.callback_query(F.data == "admin_stats")
async def admin_stats(callback: CallbackQuery):
    user_id = callback.from_user.id
    if user_id not in ADMIN_IDS:
        return
    users = get_all_users()
    active = get_active_subscriptions()
    paid_users = [u for u in users if u[4] == 1]
    manual_users = [u for u in users if u[5] == 1]
    
    text = (
        "📊 **Статистика Delta:**\n\n"
        f"👥 Всего пользователей: {len(users)}\n"
        f"✅ Активных подписок: {len(active)}\n"
        f"💳 Оплатило: {len(paid_users)}\n"
        f"✋ Выдано вручную: {len(manual_users)}\n"
        f"💰 Доход (при 500 ₽): {len(paid_users) * 500} ₽"
    )
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(InlineKeyboardButton(text="🔙 Назад", callback_data="admin"))
    await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=kb)
    await callback.answer()

@dp.callback_query(F.data == "admin_logs")
async def admin_logs(callback: CallbackQuery):
    user_id = callback.from_user.id
    if user_id not in ADMIN_IDS:
        return
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT admin_id, action, target_id, timestamp FROM admin_logs ORDER BY id DESC LIMIT 20")
    logs = cur.fetchall()
    conn.close()
    
    if not logs:
        text = "📋 **Логи:** Пусто"
    else:
        text = "📋 **Последние логи:**\n\n"
        for log in logs:
            admin_id, action, target, ts = log
            text += f"🕐 {ts[:16]} | Админ {admin_id} | {action} | ID {target}\n"
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(InlineKeyboardButton(text="🔙 Назад", callback_data="admin"))
    await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=kb)
    await callback.answer()

@dp.callback_query(F.data == "admin_grant")
async def admin_grant(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if user_id not in ADMIN_IDS:
        return
    await callback.message.answer("➕ **Введите ID пользователя для выдачи подписки:**\n\nПример: `123456789`")
    await state.set_state(AdminStates.awaiting_grant_id)
    await callback.answer()

@dp.callback_query(F.data.startswith("admin_grant_"))
async def admin_grant_quick(callback: CallbackQuery):
    user_id = callback.from_user.id
    if user_id not in ADMIN_IDS:
        return
    target_id = int(callback.data.replace("admin_grant_", ""))
    set_subscription(target_id, "forever", TARIFFS["forever"]["days"], "manual")
    log_admin_action(user_id, "grant_subscription", target_id)
    await callback.answer(f"✅ Подписка выдана пользователю {target_id}", show_alert=True)
    
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(InlineKeyboardButton(text="🔙 Назад", callback_data="admin_users"))
    await callback.message.edit_text(
        f"✅ Подписка успешно выдана пользователю {target_id}!",
        reply_markup=kb
    )
    
    try:
        text = (
            "🎉 **Вам была выдана подписка Delta навсегда!**\n\n"
            "📌 **Инструкция по подключению:**\n"
            "1️⃣ Скачайте HAPP: https://happ.cloud/\n"
            "2️⃣ Нажмите **+** в приложении\n"
            "3️⃣ Вставьте ссылку из буфера обмена\n\n"
            f"🔗 **Ваша ссылка:**\n`{VPN_LINK}`"
        )
        kb_user = InlineKeyboardMarkup(row_width=1)
        kb_user.add(InlineKeyboardButton(text="📋 Скопировать ссылку", callback_data="copy_link"))
        await bot.send_message(target_id, text, parse_mode="Markdown", reply_markup=kb_user)
    except:
        pass

@dp.callback_query(F.data == "admin_revoke")
async def admin_revoke(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if user_id not in ADMIN_IDS:
        return
    await callback.message.answer("❌ **Введите ID пользователя для отзыва подписки:**\n\nПример: `123456789`")
    await state.set_state(AdminStates.awaiting_revoke_id)
    await callback.answer()

@dp.callback_query(F.data.startswith("admin_revoke_"))
async def admin_revoke_quick(callback: CallbackQuery):
    user_id = callback.from_user.id
    if user_id not in ADMIN_IDS:
        return
    target_id = int(callback.data.replace("admin_revoke_", ""))
    revoke_subscription(target_id)
    log_admin_action(user_id, "revoke_subscription", target_id)
    await callback.answer(f"❌ Подписка отозвана у {target_id}", show_alert=True)
    
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(InlineKeyboardButton(text="🔙 Назад", callback_data="admin_users"))
    await callback.message.edit_text(
        f"❌ Подписка отозвана у пользователя {target_id}.",
        reply_markup=kb
    )
    try:
        await bot.send_message(target_id, "❌ Ваша подписка Delta была отозвана администратором.")
    except:
        pass

# =====================================================
# ОБРАБОТКА СООБЩЕНИЙ ДЛЯ АДМИН-ДЕЙСТВИЙ (FSM)
# =====================================================

@dp.message(AdminStates.awaiting_grant_id)
async def process_grant_id(message: Message, state: FSMContext):
    user_id = message.from_user.id
    if user_id not in ADMIN_IDS:
        return
    try:
        target_id = int(message.text.strip())
        user = get_user(target_id)
        if not user:
            await message.answer("❌ Пользователь с таким ID не найден.")
            return
        set_subscription(target_id, "forever", TARIFFS["forever"]["days"], "manual")
        log_admin_action(user_id, "grant_subscription", target_id)
        await message.answer(f"✅ Подписка выдана пользователю {target_id}!")
        try:
            text = (
                "🎉 **Вам была выдана подписка Delta навсегда!**\n\n"
                "📌 **Инструкция по подключению:**\n"
                "1️⃣ Скачайте HAPP: https://happ.cloud/\n"
                "2️⃣ Нажмите **+** в приложении\n"
                "3️⃣ Вставьте ссылку из буфера обмена\n\n"
                f"🔗 **Ваша ссылка:**\n`{VPN_LINK}`"
            )
            kb = InlineKeyboardMarkup(row_width=1)
            kb.add(InlineKeyboardButton(text="📋 Скопировать ссылку", callback_data="copy_link"))
            await bot.send_message(target_id, text, parse_mode="Markdown", reply_markup=kb)
        except:
            pass
    except ValueError:
        await message.answer("❌ Некорректный ID. Введите число.")
    await state.clear()

@dp.message(AdminStates.awaiting_revoke_id)
async def process_revoke_id(message: Message, state: FSMContext):
    user_id = message.from_user.id
    if user_id not in ADMIN_IDS:
        return
    try:
        target_id = int(message.text.strip())
        revoke_subscription(target_id)
        log_admin_action(user_id, "revoke_subscription", target_id)
        await message.answer(f"❌ Подписка отозвана у пользователя {target_id}!")
        try:
            await bot.send_message(target_id, "❌ Ваша подписка Delta была отозвана администратором.")
        except:
            pass
    except ValueError:
        await message.answer("❌ Некорректный ID. Введите число.")
    await state.clear()

# =====================================================
# ЗАПУСК
# =====================================================

async def main():
    init_db()
    logging.basicConfig(level=logging.INFO)
    print("🚀 Бот Delta запущен!")
    print(f"👤 Администраторы: {ADMIN_IDS}")
    print(f"💰 Тариф: {TARIFFS['forever']['name']} — {TARIFFS['forever']['price']} ₽")
    print("📄 Политика конфиденциальности доступна по команде /privacy")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())