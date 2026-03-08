# -*- coding: utf-8 -*-
import logging
import asyncio
import requests
from datetime import datetime, time as dt_time
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, CallbackQueryHandler
from config import Config
from database import MetricsDatabase
from yc_client import YCClient
from report_generator import (
    save_html_report, 
    save_resources_file, 
    generate_daily_recommendations, 
    AIAdvisor
)

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=getattr(logging, Config.LOG_LEVEL),
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('/app/logs/bot.log', encoding='utf-8')
    ]
)
logger = logging.getLogger(__name__)

Config.validate()
db = MetricsDatabase(Config.DATABASE_PATH)
yc = YCClient(Config.YC_KEY_FILE, Config.YC_CLOUD_ID)

AI_TIMEOUT = 20

# Главное меню (кнопки внизу экрана)
MAIN_KEYBOARD = ReplyKeyboardMarkup(
    [
        [KeyboardButton("📊 Отчёт"), KeyboardButton("🤖 Рекомендации")],
        [KeyboardButton("📋 Список ресурсов"), KeyboardButton("📈 Статус")],
        [KeyboardButton("❓ Помощь")]
    ],
    resize_keyboard=True
)


class OllamaAI:
    def __init__(self, host: str, model: str):
        self.host = host
        self.model = model
        self.url = f"{host}/api/generate"
    
    def ask(self, prompt: str) -> str:
        try:
            response = requests.post(
                self.url,
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {"temperature": 0.5, "num_predict": 200}
                },
                timeout=AI_TIMEOUT
            )
            if response.status_code == 200:
                return response.json().get('response', 'Нет ответа от AI')
            return f"Ошибка AI: {response.status_code}"
        except requests.exceptions.Timeout:
            return "⏱️ Превышено время ожидания. Попробуйте ещё раз."
        except Exception as e:
            return f"Ошибка AI: {str(e)[:100]}"


ai = OllamaAI(Config.OLLAMA_HOST, Config.OLLAMA_MODEL)


def split_message(text: str, max_length: int = 4000) -> list:
    """Разбить длинный текст на части"""
    if len(text) <= max_length:
        return [text]
    
    parts = []
    current = ""
    
    for line in text.split('\n'):
        if len(current) + len(line) + 1 <= max_length:
            current += line + '\n'
        else:
            if current:
                parts.append(current)
            current = line + '\n'
    
    if current:
        parts.append(current)
    
    return parts

def get_resources_context() -> str:
    try:
        resources = db.get_all_resources()
        
        if not resources:
            return "В базе данных нет информации о ресурсах."
        
        context = f"📊 Ресурсы в облаке (всего: {len(resources)}):\n\n"
        
        folders_dict = {}
        for r in resources:
            fname = r.get('folder_name', 'Unknown')
            if fname not in folders_dict:
                folders_dict[fname] = []
            folders_dict[fname].append(r)
        
        for folder_name, res_list in folders_dict.items():
            context += f"📁 {folder_name}: {len(res_list)} ресурсов\n"
        
        return context
        
    except Exception as e:
        logger.error(f"Ошибка получения контекста: {e}")
        return "Не удалось получить информацию о ресурсах."


async def post_init(application):
    """Отправка уведомления после запуска"""
    try:
        msg = (
            "✅ Бот успешно перезапущен!\n\n"
            "Используйте кнопки внизу экрана или команды:\n"
            "/report - Отчёт (HTML файл)\n"
            "/recommendations - AI рекомендации\n"
            "/resources - Список ресурсов\n"
            "/status - Статус\n"
            "/help - Помощь\n\n"
            "Ежедневные рекомендации: 9:00 МСК\n"
            "Еженедельный отчёт: Понедельник 10:00 МСК"
        )
        await application.bot.send_message(
            chat_id=Config.TELEGRAM_CHAT_ID,
            text=msg,
            reply_markup=MAIN_KEYBOARD
        )
        logger.info("Уведомление о запуске отправлено")
    except Exception as e:
        logger.error(f"Не удалось отправить уведомление: {e}")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /start"""
    msg = (
        "👋 Привет! Я бот мониторинга Яндекс Облака с AI-анализом.\n\n"
        "📋 Используйте кнопки внизу экрана или команды:\n"
        "/report - Получить отчёт (HTML файл)\n"
        "/recommendations - AI рекомендации\n"
        "/resources - Список ресурсов\n"
        "/status - Статус системы\n"
        "/help - Помощь\n\n"
        "Ежедневные рекомендации в 9:00 МСК!\n"
        "Еженедельный отчёт в Понедельник 10:00 МСК!"
    )
    await update.message.reply_text(msg, reply_markup=MAIN_KEYBOARD)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /help"""
    msg = (
        "📖 Помощь\n\n"
        "🔹 Мониторинг:\n"
        "Метрики собираются каждые 60 секунд.\n"
        "Анализ на основе данных за 7 дней.\n\n"
        "🔹 Удаление ресурса:\n"
        "Команда: /confirm_delete <VM_ID> <FOLDER_ID> <КОДОВОЕ_СЛОВО>\n"
        "Доступно только администратору.\n\n"
        "⚠️ Удаление необратимо!"
    )
    await update.message.reply_text(msg, reply_markup=MAIN_KEYBOARD)


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /status"""
    msg = (
        "✅ Статус системы:\n\n"
        f"🤖 Бот: работает\n"
        f"📊 Сборщик: {Config.COLLECTOR_INTERVAL}с\n"
        f"🧠 AI: {Config.OLLAMA_MODEL}\n"
        f"📈 Период: {Config.ANALYSIS_DAYS} дней\n"
        f"👤 Админ: {Config.ADMIN_USER_ID}\n"
        f"📉 Низкая нагрузка: <{Config.LOW_LOAD_THRESHOLD}%\n"
        f"🔥 Перегрузка: >{Config.HIGH_LOAD_THRESHOLD}%"
    )
    await update.message.reply_text(msg, reply_markup=MAIN_KEYBOARD)


async def metrics_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /metrics"""
    try:
        resources = db.get_all_resources()
        
        import sqlite3
        conn = sqlite3.connect(Config.DATABASE_PATH)
        cursor = conn.cursor()
        
        cursor.execute("SELECT COUNT(*) FROM vm_metrics")
        total_metrics = cursor.fetchone()[0]
        
        cursor.execute("SELECT MIN(timestamp), MAX(timestamp) FROM vm_metrics")
        time_range = cursor.fetchone()
        
        conn.close()
        
        msg = "📊 Статистика БД:\n\n"
        msg += f"• Ресурсов: {len(resources)}\n"
        msg += f"• Метрик: {total_metrics}\n"
        
        if time_range and time_range[0] and time_range[1]:
            msg += f"• Период: {str(time_range[0])[:19]} — {str(time_range[1])[:19]}\n"
        
        await update.message.reply_text(msg, reply_markup=MAIN_KEYBOARD)
        
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {e}", reply_markup=MAIN_KEYBOARD)


async def resources_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /resources"""
    await update.message.reply_text("⏳ Генерация списка ресурсов...", reply_markup=MAIN_KEYBOARD)
    
    try:
        file_path = save_resources_file(db)
        
        with open(file_path, 'rb') as f:
            await context.bot.send_document(
                chat_id=update.effective_chat.id,
                document=f,
                filename=f"yc-resources-{datetime.now().strftime('%Y-%m-%d')}.txt",
                caption="📊 Список всех ресурсов в облаке"
            )
        
        logger.info("Список ресурсов отправлен")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {e}", reply_markup=MAIN_KEYBOARD)
        logger.error(f"Ошибка ресурсов: {e}", exc_info=True)


async def report_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /report"""
    await update.message.reply_text("⏳ Генерация HTML отчёта...", reply_markup=MAIN_KEYBOARD)
    
    try:
        report_path = save_html_report(db)
        
        with open(report_path, 'rb') as f:
            await context.bot.send_document(
                chat_id=update.effective_chat.id,
                document=f,
                filename=f"yc-report-{datetime.now().strftime('%Y-%m-%d')}.html",
                caption="📊 Отчёт по инфраструктуре"
            )
        
        logger.info("HTML отчёт отправлен")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {e}", reply_markup=MAIN_KEYBOARD)
        logger.error(f"Ошибка отчёта: {e}", exc_info=True)


async def recommendations_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /recommendations"""
    await update.message.reply_text("🤔 Анализирую инфраструктуру...", reply_markup=MAIN_KEYBOARD)
    
    try:
        ai_advisor = AIAdvisor(Config.OLLAMA_HOST, Config.OLLAMA_MODEL)
        text_message, filepath = generate_daily_recommendations(db, ai_advisor)
        
        # Проверяем длину текста
        if len(text_message) > 4000:
            # Если всё ещё длинно — отправляем только файл
            logger.warning(f"Текст рекомендаций слишком длинный ({len(text_message)} символов), отправляем только файл")
            await update.message.reply_text(
                "📊 Рекомендации слишком объёмные для чата.\n\n"
                "📄 Полный отчёт в файле ниже ⬇️",
                reply_markup=MAIN_KEYBOARD
            )
        else:
            # Отправляем текст (одним сообщением, БЕЗ Markdown)
            msg = f"📊 AI Рекомендации по оптимизации\n\n{text_message}"
            await update.message.reply_text(msg, reply_markup=MAIN_KEYBOARD)
        
        # Затем отправляем ФАЙЛ
        if filepath:
            with open(filepath, 'rb') as f:
                await context.bot.send_document(
                    chat_id=update.effective_chat.id,
                    document=f,
                    filename=f"recommendations-{datetime.now().strftime('%Y-%m-%d')}.txt",
                    caption="📄 Полный список всех ресурсов"
                )
        
        logger.info("Рекомендации отправлены по команде")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {e}", reply_markup=MAIN_KEYBOARD)
        logger.error(f"Ошибка рекомендаций: {e}", exc_info=True)


async def confirm_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /confirm_delete"""
    user_id = update.effective_user.id
    
    if user_id != Config.ADMIN_USER_ID:
        await update.message.reply_text("❌ Нет прав.", reply_markup=MAIN_KEYBOARD)
        return

    args = context.args
    if len(args) < 3:
        await update.message.reply_text(
            "❌ Формат:\n`/confirm_delete <VM_ID> <FOLDER_ID> <КОДОВОЕ_СЛОВО>`\n\n"
            f"Пример:\n`/confirm_delete fhmitqauuuotrtmv1b9e b1gasno1ul8hg6ebdtos {Config.CONFIRMATION_WORD}`",
            parse_mode='Markdown',
            reply_markup=MAIN_KEYBOARD
        )
        return

    resource_id, folder_id, word = args[0], args[1], args[2]

    if word != Config.CONFIRMATION_WORD:
        await update.message.reply_text("❌ Неверное кодовое слово.", reply_markup=MAIN_KEYBOARD)
        return

    try:
        yc.delete_instance(resource_id, folder_id)
        await update.message.reply_text(
            f"✅ Запрос на удаление ВМ `{resource_id[:16]}...` отправлен.",
            reply_markup=MAIN_KEYBOARD
        )
        logger.info(f"ВМ {resource_id} удалена пользователем {user_id}")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {e}", reply_markup=MAIN_KEYBOARD)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка текстовых сообщений и кнопок меню"""
    user_message = update.message.text
    logger.info(f"Сообщение от {update.effective_user.id}: {user_message}")
    
    # Обработка кнопок меню
    if user_message == "📊 Отчёт":
        await report_command(update, context)
        return
    elif user_message == "🤖 Рекомендации":
        await recommendations_command(update, context)
        return
    elif user_message == "📋 Список ресурсов":
        await resources_command(update, context)
        return
    elif user_message == "📈 Статус":
        await status(update, context)
        return
    elif user_message == "❓ Помощь":
        await help_command(update, context)
        return
    
    # AI ответ на обычные сообщения
    resources = db.get_all_resources()
    context_text = f"Всего ресурсов: {len(resources)}\n"
    if resources:
        context_text += "Ресурсы: " + ", ".join([r.get('resource_name', 'N/A') for r in resources[:10]])
    
    prompt = f"""Ты помощник по Яндекс Облаку. Отвечай ОЧЕНЬ КРАТКО (1-2 предложения).

Контекст: {context_text}
Вопрос: {user_message}
Ответ:"""
    
    await update.message.reply_text("🤔 Думаю...", reply_markup=MAIN_KEYBOARD)
    
    try:
        ai_response = await asyncio.get_event_loop().run_in_executor(None, ai.ask, prompt)
        await update.message.reply_text(ai_response, reply_markup=MAIN_KEYBOARD)
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка AI: {e}", reply_markup=MAIN_KEYBOARD)


async def delete_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка нажатия на кнопку удаления"""
    query = update.callback_query
    await query.answer()
    
    user_id = update.effective_user.id
    if user_id != Config.ADMIN_USER_ID:
        await query.edit_message_text("❌ Нет прав на удаление.")
        return
    
    vm_id = query.data.replace("delete_", "")
    
    resources = db.get_all_resources()
    folder_id = None
    for r in resources:
        if r.get('resource_id') == vm_id:
            folder_id = r.get('folder_id')
            break
    
    if not folder_id:
        await query.edit_message_text(f"❌ Не найден фолдер для ВМ {vm_id[:16]}...")
        return
    
    keyboard = [
        [KeyboardButton("✅ Подтвердить"), KeyboardButton("❌ Отмена")],
    ]
    reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True, one_time_keyboard=True)
    
    await query.edit_message_text(
        f"⚠️ **Подтверждение удаления**\n\n"
        f"ВМ: `{vm_id}`\n"
        f"Фолдер: `{folder_id}`\n\n"
        f"Нажмите ✅ для подтверждения или введите:\n"
        f"`/confirm_delete {vm_id} {folder_id} {Config.CONFIRMATION_WORD}`",
        parse_mode='Markdown'
    )


async def send_daily_recommendations(context: ContextTypes.DEFAULT_TYPE):
    """Ежедневная отправка рекомендаций (9:00 МСК = 6:00 UTC)"""
    try:
        logger.info("=" * 50)
        logger.info("Запуск ежедневных рекомендаций...")
        
        ai_advisor = AIAdvisor(Config.OLLAMA_HOST, Config.OLLAMA_MODEL)
        text_message, filepath = generate_daily_recommendations(db, ai_advisor)
        
        # Разбиваем текст на части
        parts = split_message(text_message, max_length=4000)
        
        # Отправляем текст частями
        for i, part in enumerate(parts):
            if i == 0:
                msg = f"📊 **Ежедневные рекомендации по оптимизации** (часть {i+1}/{len(parts)})\n\n{part}\n\n"
                msg += f"_Полный отчёт: /report_"
            else:
                msg = f"(часть {i+1}/{len(parts)})\n\n{part}"
            
            await context.bot.send_message(
                chat_id=Config.TELEGRAM_CHAT_ID,
                text=msg,
                parse_mode='Markdown'
            )
        
        # Затем ФАЙЛ
        if filepath:
            with open(filepath, 'rb') as f:
                await context.bot.send_document(
                    chat_id=Config.TELEGRAM_CHAT_ID,
                    document=f,
                    filename=f"recommendations-{datetime.now().strftime('%Y-%m-%d')}.txt",
                    caption="📄 Полный список всех ресурсов"
                )
            logger.info(f"Ежедневные рекомендации отправлены (файл: {filepath})")
        else:
            logger.info("Ежедневные рекомендации отправлены (без файла)")
        
        logger.info("=" * 50)
    except Exception as e:
        logger.error(f"Ошибка ежедневных рекомендаций: {e}", exc_info=True)
        
        

async def send_weekly_report(context: ContextTypes.DEFAULT_TYPE):
    """Еженедельный HTML отчёт (каждый день в 10:00 МСК, но отправляем только в понедельник)"""
    try:
        # Проверяем день недели (0 = понедельник)
        if datetime.utcnow().weekday() != 0:
            logger.info(f"Не понедельник ({datetime.utcnow().weekday()}), пропускаем еженедельный отчёт")
            return
        
        logger.info("=" * 50)
        logger.info("Запуск еженедельного отчёта...")
        
        report_path = save_html_report(db)
        with open(report_path, 'rb') as f:
            await context.bot.send_document(
                chat_id=Config.TELEGRAM_CHAT_ID,
                document=f,
                filename=f"yc-weekly-{datetime.now().strftime('%Y-%m-%d')}.html",
                caption="📊 Еженедельный отчёт по инфраструктуре"
            )
        logger.info("Еженедельный отчёт отправлен")
        logger.info("=" * 50)
    except Exception as e:
        logger.error(f"Ошибка еженедельного отчёта: {e}", exc_info=True)


def main():
    """Точка входа"""
    logger.info("=" * 50)
    logger.info("Запуск Telegram-бота...")
    logger.info(f"ADMIN_USER_ID: {Config.ADMIN_USER_ID}")
    logger.info(f"TELEGRAM_CHAT_ID: {Config.TELEGRAM_CHAT_ID}")
    logger.info(f"OLLAMA_HOST: {Config.OLLAMA_HOST}")
    logger.info(f"OLLAMA_MODEL: {Config.OLLAMA_MODEL}")
    logger.info("=" * 50)
    
    application = Application.builder() \
        .token(Config.TELEGRAM_TOKEN) \
        .post_init(post_init) \
        .build()
    
    # Обработчики команд
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("status", status))
    application.add_handler(CommandHandler("metrics", metrics_stats))
    application.add_handler(CommandHandler("resources", resources_command))
    application.add_handler(CommandHandler("report", report_command))
    application.add_handler(CommandHandler("recommendations", recommendations_command))
    application.add_handler(CommandHandler("confirm_delete", confirm_delete))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    # Callback для кнопок удаления
    application.add_handler(CallbackQueryHandler(delete_callback, pattern="^delete_"))
    
    # Проверка и настройка JobQueue
    if application.job_queue:
        logger.info("✅ JobQueue доступен")
        
        # Еженедельный отчёт: каждый день в 10:00 МСК, но отправляем только в понедельник
        application.job_queue.run_daily(
            send_weekly_report,
            time=dt_time(7, 0, 0),
            name="weekly_report"
        )
        logger.info("✅ Запланирован еженедельный отчёт: понедельник 10:00 МСК (7:00 UTC)")
        
        # Показать запланированные задачи
        for job in application.job_queue.jobs():
        
            logger.info("=" * 50)
        else:
            logger.error("❌ JobQueue НЕ доступен! Проверьте установку python-telegram-bot[job-queue]")
            logger.error("=" * 50)

    logger.info("Бот запущен и ожидает сообщения...")
    logger.info("=" * 50)
    
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()