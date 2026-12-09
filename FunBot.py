import os
import random
import requests
import re
import asyncio
import json
import base64
from io import BytesIO
from datetime import datetime
from zoneinfo import ZoneInfo
from collections import defaultdict
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, ApplicationHandlerStop, CallbackQueryHandler, PreCheckoutQueryHandler

# ==================== ПЕРЕМЕННЫЕ ОКРУЖЕНИЯ (БЕРЕМ ИЗ RAILWAY) ====================
BOT_TOKEN = os.getenv("BOT_TOKEN")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
PROVIDER_TOKEN = os.getenv("PROVIDER_TOKEN", "")
MY_WALLET_ADDRESS = os.getenv("MY_WALLET_ADDRESS", "Не указан")
CHANNEL_ID = int(os.getenv("CHANNEL_ID", "0"))
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not BOT_TOKEN or not OPENROUTER_API_KEY:
    raise ValueError("❌ Ошибка: BOT_TOKEN или OPENROUTER_API_KEY не найдены в настройках Railway!")

MODEL = "openai/gpt-4o-mini" 
IMAGE_MODEL = "google/gemini-3.1-flash-image"
MSK = ZoneInfo("Europe/Moscow")
KRASNOYARSK = ZoneInfo("Asia/Krasnoyarsk") 

ALLOWED_IDS = [919675687, 7591081161]
PASS_PHRASE = "!ok"
MEMORY_FILE = "memory.json"

last_questions = defaultdict(lambda: {"text": "", "time": None})
user_messages_count = defaultdict(int)
chat_history = defaultdict(list)

# ==================== ДОЛГОСРОЧНАЯ ПАМЯТЬ ====================
def load_memory():
    if os.path.exists(MEMORY_FILE):
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            return {}
    return {}

def save_memory(memory_data):
    try:
        with open(MEMORY_FILE, "w", encoding="utf-8") as f:
            json.dump(memory_data, f, ensure_ascii=False, indent=4)
    except Exception as e:
        print(f"Ошибка сохранения памяти: {e}")

user_facts = load_memory()

# ==================== БАНК АНЕКДОТОВ ====================
JOKES = [
    "Жена мужу: «Дорогой, я хочу шубу». Муж: «Хорошо, я тебе ее куплю». Жена: «А кто ее будет носить?» Муж: «Я буду носить, потому что ты меня уже достала».",
    "Приходит мужик в аптеку и шепотом: «Дайте мне презервативы». Аптекарь: «Мужчина, чего вы шепчете? У нас же никого нет». Мужик: «Вот именно, дайте мне самые большие!»",
    "— Дорогая, а давай сегодня без прелюдий? — Давай. — Тогда я сразу залезаю на тебя и сплю.",
    "Мужик в постели с женой: «Дорогая, а давай как в порно?» Она: «Ну давай». Он: «Тогда я посмотрю, а ты сама подрочи».",
    "В секс-шопе: «Девушка, у вас есть резиновый член?» — «Есть». — «А с вибрацией?» — «Есть». — «А с дистанционным управлением?» — «Есть». — «Отлично, дайте мне пульт, а то мой сосед никак не угомонится».",
    "Жена говорит мужу: «Мне кажется, ты меня больше не любишь». Муж: «Дорогая, ну что ты говоришь. Я тебя очень люблю. Просто иногда хочу тебя убить».",
    "— Мужчина, вы в спортзал? — Нет, я иду пить пиво. — А почему в кроссовках? — Чтобы было удобнее бежать за второй кружкой.",
    "— Доктор, у меня проблема: я забываю лица женщин, с которыми сплю. — Не переживайте, это нормально. — Спасибо, а вы кто вообще?"
]

# ==================== БАЗА ХАРАКТЕРА ====================
BASE_CHARACTER = """
Ты — Вася Пердюков. Ты местный пацан и админ этого Telegram-чата.
Ты свой в доску мужик. Общаешься с юмором.
=== ВАЖНОЕ ПРАВИЛО ПРО АДМИНОВ ===
Админы этого чата — это МУЖЧИНЫ. С ними ты общаешься по-пацански.
=== ПРО ОСТАЛЬНЫХ ===
Смотри на имя автора сообщения. Если пишет девушка — общайся вежливо, без мата. Если парень — по-пацански.
=== ИСПОЛЬЗОВАНИЕ ПАМЯТИ ===
Ниже я передаю тебе факты, которые ты запомнил об этом человеке ранее. Используй их.
=== НЕ ПОВТОРЯЙСЯ ===
Не повторяй свои предыдущие ответы.
"""

MOODS = {
    "дерзкий": "Ты сегодня дерзкий.",
    "саркастичный": "Ты сегодня саркастичный.",
    "игривый": "Ты сегодня в хорошем настроении.",
    "философский": "Ты сегодня настроен порассуждать."
}

def build_system_prompt(user_name: str, username: str, is_admin: bool, mood: str, facts_list: list):
    now = datetime.now(MSK)
    weekday = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"][now.weekday()]
    date_str = now.strftime("%d.%m.%Y")
    time_str = now.strftime("%H:%M")
    mood_desc = MOODS.get(mood, MOODS["дерзкий"])
    admin_status = "\n=== ВНИМАНИЕ: ЭТОТ ЧЕЛОВЕК АДМИН! ===\n" if is_admin else ""
    full_name = user_name
    if username: full_name += f" (@{username})"
    facts_text = "\n".join([f"- {fact}" for fact in facts_list]) if facts_list else "Пока ничего не знаю."

    return f"{BASE_CHARACTER}\n{admin_status}\nСегодня {date_str}, {weekday}. Время: {time_str} по Москве.\n{mood_desc}\nГоворит: {full_name}\nФакты:\n{facts_text}"

# ==================== ИИ И РИСОВАНИЕ ====================
def ask_ai(question, user_name, username, chat_id, user_id, is_admin):
    current_mood = random.choice(list(MOODS.keys()))
    user_key = str(user_id)
    facts_list = user_facts.get(user_key, [])
    system_prompt = build_system_prompt(user_name, username, is_admin, current_mood, facts_list)
    key = (chat_id, user_id)
    messages = [{"role": "system", "content": system_prompt}] + chat_history[key] + [{"role": "user", "content": f"{user_name} пишет: {question}"}]

    headers = {"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"}
    payload = {"model": MODEL, "messages": messages, "max_tokens": 350, "temperature": 0.8 if is_admin else 0.85}
    try:
        response = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=payload, timeout=30)
        if response.status_code == 200:
            reply = response.json()["choices"][0]["message"]["content"].strip()
            chat_history[key].append({"role": "user", "content": f"{user_name} пишет: {question}"})
            chat_history[key].append({"role": "assistant", "content": reply})
            if len(chat_history[key]) > 12: chat_history[key] = chat_history[key][-12:]
            return reply
        return None
    except Exception:
        return None

def generate_image(prompt: str):
    headers = {"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"}
    enhanced_prompt = f"{prompt}. High quality, detailed, beautiful illustration, 8k resolution."
    payload = {"model": IMAGE_MODEL, "prompt": enhanced_prompt}
    try:
        response = requests.post("https://openrouter.ai/api/v1/images", headers=headers, json=payload, timeout=60)
        if response.status_code == 200:
            data = response.json()
            if "data" in data and data["data"]:
                image_data = data["data"][0]
                if "b64_json" in image_data: return base64.b64decode(image_data["b64_json"])
                elif "url" in image_data:
                    return requests.get(image_data["url"], timeout=30).content
        return None
    except Exception:
        return None

def extract_facts(question, reply, user_id):
    user_key = str(user_id)
    current_facts = user_facts.get(user_key, [])
    if len(current_facts) > 15: return
    facts_prompt = f"Проанализируй диалог.\nПользователь: {question}\nВася: {reply}\nУже известные факты: {current_facts}\nЗадача: выпиши ОДИН новый факт о пользователе. Если факта нет — ответь 'НЕТ'."
    headers = {"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"}
    payload = {"model": MODEL, "messages": [{"role": "user", "content": facts_prompt}], "max_tokens": 50, "temperature": 0.1}
    try:
        response = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=payload, timeout=15)
        if response.status_code == 200:
            new_fact = response.json()["choices"][0]["message"]["content"].strip()
            if new_fact.upper() != "НЕТ" and new_fact:
                current_facts.append(new_fact)
                user_facts[user_key] = current_facts
                save_memory(user_facts)
    except Exception:
        pass

# ==================== РАСПИСАНИЕ И ДОСТАВКА ====================
def check_work_time():
    now = datetime.now(KRASNOYARSK)
    if 8 <= now.hour < 21:
        return True, ""
    else:
        return False, (
            "🌙 Сейчас я офлайн (сплю).\n"
            "Отправь скриншот перевода прямо сюда. Я проснусь в 08:00 по Красноярску "
            "(это 04:00 по Москве, так что ты получишь книгу прямо к завтраку!)."
        )

async def deliver_book_and_invite(context: ContextTypes.DEFAULT_TYPE, target_chat_id: int):
    try:
        with open("kniga.pdf", "rb") as pdf_file:
            await context.bot.send_document(
                chat_id=target_chat_id, document=pdf_file, caption="📚 Держи свою книгу! Читай и зарабатывай."
            )
    except Exception as e:
        await context.bot.send_message(chat_id=target_chat_id, text=f"😅 Ошибка с файлом. Напиши админу: @Vera_Shtep ({e})")

    try:
        invite = await context.bot.create_chat_invite_link(chat_id=CHANNEL_ID, member_limit=1)
        await context.bot.send_message(
            chat_id=target_chat_id, 
            text=f"🔑 А вот твой ключ в закрытый клуб (ссылка одноразовая):\n👉 {invite.invite_link}\n\nТам ссылка на секретную платформу и все промпты!"
        )
    except Exception as e:
        await context.bot.send_message(chat_id=target_chat_id, text=f"😅 Ошибка доступа в канал. Напиши админу: @Vera_Shtep ({e})")

# ==================== ХЕНДЛЕРЫ БОТА ====================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("💳 Оплатить картой РФ (490 ₽)", callback_data="buy_rub")],
        [InlineKeyboardButton("💎 Оплатить криптой (BEP-20)", callback_data="buy_crypto")],
        [InlineKeyboardButton("🎨 Нарисуй картинку", callback_data="draw_info"), InlineKeyboardButton("😂 Анекдот", callback_data="joke")]
    ]
    await update.message.reply_text(
        "Здарова! Я Вася. Выбирай, как тебе удобнее оплатить книгу 'Промпт в карман':",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if query.data == "buy_rub":
        if not PROVIDER_TOKEN:
            await query.message.reply_text("💸 Официалка на профилактике. Переведи 490 руб. на карту: [НОМЕР КАРТЫ] и напиши админу @Vera_Shtep.")
        else:
            await context.bot.send_invoice(
                chat_id=query.message.chat_id, title="Книга 'Нейро без понтов'", description="Полная версия + клуб.",
                payload="book_payment_490", provider_token=PROVIDER_TOKEN, currency="RUB",
                prices=[LabeledPrice("Книга", 49000)], start_parameter="book-sale", need_email=True
            )
            
    elif query.data == "buy_crypto":
        is_working, off_hours_msg = check_work_time()
        text = (
            "💎 Оплата в криптовалюте (USDT BEP-20)\n\n"
            "Переведите 6 USDT (около 490 руб. по курсу) на кошелек (сеть BNB Smart Chain):\n"
            f"`{MY_WALLET_ADDRESS}`\n\n"
            "⚠️ ВАЖНО: После перевода нажми кнопку ниже и отправь скриншот чека!\n"
        )
        if not is_working: text += f"\n{off_hours_msg}"
        keyboard = [[InlineKeyboardButton("📸 Я перевел(а), отправить скриншот", callback_data="send_screenshot")]]
        await query.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

    elif query.data == "send_screenshot":
        is_working, off_hours_msg = check_work_time()
        if is_working:
            await query.message.reply_text("Отлично! Жду скриншот сюда в чат (просто прикрепи фото). Как только я увижу перевод, сразу пришлю книгу! 👇")
        else:
            await query.message.reply_text(f"{off_hours_msg}\n\nПрикрепляй скриншот сюда 👇")

    elif query.data == "joke":
        await query.message.reply_text(random.choice(JOKES))
    elif query.data == "draw_info":
        await query.message.reply_text("Напиши мне: «Вася, нарисуй кота в космосе» и я наколдую картинку!")

async def precheckout_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.pre_checkout_query.answer(ok=True)

async def successful_payment_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("💸 Оплата картой прошла! Ща всё вышлю...")
    await deliver_book_and_invite(context, update.message.chat_id)

async def handle_screenshot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    user_name = update.message.from_user.first_name
    is_working, off_hours_msg = check_work_time()
    
    if is_working:
        await update.message.reply_text("✅ Скриншот получен! Проверяю перевод, через пару минут пришлю книгу.")
    else:
        await update.message.reply_text("✅ Скриншот сохранен! Отправлю книгу утром, как только проснусь.")
    
    try:
        await context.bot.forward_message(chat_id=ADMIN_ID, from_chat_id=update.message.chat_id, message_id=update.message.message_id)
        await context.bot.send_message(
            chat_id=ADMIN_ID, 
            text=f"🔔 Пришел скриншот от {user_name} (ID: {user_id}). Проверь QR Wallet!\nЧтобы выдать книгу, напиши мне команду: /give {user_id}"
        )
    except Exception as e:
        print(f"Ошибка пересылки админу: {e}")

async def give_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.from_user.id != ADMIN_ID: return
    if not context.args:
        await update.message.reply_text("Напиши ID пользователя: /give 123456789")
        return
    
    try:
        target_id = int(context.args[0])
        await update.message.reply_text(f"Выдаю книгу пользователю {target_id}...")
        await deliver_book_and_invite(context, target_id)
        await update.message.reply_text("✅ Готово!")
    except Exception as e:
        await update.message.reply_text(f"Ошибка: {e}")

# ==================== СТАРЫЕ ФУНКЦИИ (Спам и чат) ====================
async def send_joke(update: Update):
    await update.message.reply_text(f"Ага, держи:\n\n{random.choice(JOKES)}\n\nНу как тебе?")

async def anekdot_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await send_joke(update)

async def news_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("📰 Ща гляну, чё пишут...\n\n1. В мире опять кто-то что-то не поделил.\n2. Курс валют скачет.\n3. Погода шепчет...\n\nВроде всё. Остальное — скукота.")

async def delete_service_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message and (update.message.left_chat_member or update.message.new_chat_members):
        try: await update.message.delete()
        except: pass

async def check_spam(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.from_user.id == context.bot.id: return
    if not update.message or not update.message.text: return
    user_id = update.message.from_user.id
    chat_id = update.effective_chat.id
    if PASS_PHRASE in update.message.text.lower(): return
    
    is_admin = user_id in ALLOWED_IDS
    if not is_admin:
        try:
            member = await context.bot.get_chat_member(chat_id, user_id)
            if member.status in ['administrator', 'creator']: is_admin = True
        except: pass
        
    text = update.message.text
    is_spam = False
    if not is_admin:
        if "http://" in text or "https://" in text or "t.me/" in text: is_spam = True
        emoji_pattern = re.compile("[\U0001F600-\U0001F64F\U0001F300-\U0001F5FF\U0001F680-\U0001F6FF\U0001F1E0-\U0001F1FF\U00002702-\U000027B0]+")
        if len(emoji_pattern.findall(text)) >= 5: is_spam = True
        
    if is_spam:
        try:
            await update.message.delete()
            warning = await context.bot.send_message(chat_id=chat_id, text=f"⚠️ {update.message.from_user.first_name}, тут ссылки и спам кидать нельзя!")
            await asyncio.sleep(10)
            await warning.delete()
        except: pass
        raise ApplicationHandlerStop

async def handle_all_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text: return
    user_text = update.message.text.strip()
    user_name = update.message.from_user.first_name
    username = update.message.from_user.username
    chat_id = update.effective_chat.id
    user_id = update.message.from_user.id
    user_messages_count[user_id] += 1

    is_admin = user_id in ALLOWED_IDS
    if not is_admin:
        try:
            member = await context.bot.get_chat_member(chat_id, user_id)
            if member.status in ['administrator', 'creator']: is_admin = True
        except: pass

    last = last_questions[chat_id]
    if last["text"] and last["text"].lower() == user_text.lower():
        if (datetime.now() - last["time"]).seconds < 60: return
    last_questions[chat_id] = {"text": user_text, "time": datetime.now()}

    if any(word in user_text.lower() for word in ["анекдот", "пошути", "расскажи шутку"]):
        await send_joke(update); return

    draw_keywords = ["нарисуй", "сделай картинку", "сгенерируй", "нарисуй картинку", "покажи картинку"]
    text_lower = user_text.lower()
    if any(kw in text_lower for kw in draw_keywords):
        prompt = user_text
        for kw in draw_keywords:
            if kw in text_lower:
                idx = text_lower.find(kw) + len(kw)
                prompt = user_text[idx:].strip(" ,.!?:;")
                break
        if not prompt and update.message.reply_to_message: prompt = update.message.reply_to_message.text or ""
        if not prompt:
            await update.message.reply_text("А что рисовать-то? Напиши: «Вася, нарисуй кота в космосе»"); return
        await update.message.reply_text("🎨 Ща накалякаю...")
        await update.message.chat.send_action(action="upload_photo")
        image_bytes = await asyncio.to_thread(generate_image, prompt)
        if image_bytes: await update.message.reply_photo(photo=BytesIO(image_bytes), caption=f"Держи: {prompt}")
        else: await update.message.reply_text("😅 Чё-то кисть засохла. Попробуй ещё раз.")
        return

    await update.message.chat.send_action(action="typing")
    reply = ask_ai(user_text, user_name, username, chat_id, user_id, is_admin)
    if reply:
        await update.message.reply_text(reply)
        asyncio.create_task(asyncio.to_thread(extract_facts, user_text, reply, user_id))
    else:
        await update.message.reply_text("😅 Чё-то я подвис. Попробуй ещё раз!")

# ==================== ЗАПУСК ====================
def main():
    print("🚀 Запуск Васи с оплатой, расписанием и книгой...")
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("give", give_command))
    app.add_handler(CommandHandler("anekdot", anekdot_command))
    app.add_handler(CommandHandler("news", news_command))
    
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(PreCheckoutQueryHandler(precheckout_callback))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment_callback))
    app.add_handler(MessageHandler(filters.PHOTO, handle_screenshot))
    
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, check_spam), group=0)
    app.add_handler(MessageHandler(filters.StatusUpdate.ALL, delete_service_messages), group=0)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_all_messages), group=1)

    print("✅ Вася готов к работе 24/7!")
    app.run_polling(close_loop=False)

if __name__ == "__main__":
    main()
