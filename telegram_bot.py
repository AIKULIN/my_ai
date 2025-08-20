import os
import logging
import aiohttp
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, ContextTypes, filters
from dotenv import load_dotenv
load_dotenv()

API_BASE = os.getenv("API_BASE", "http://api:8080")  # docker-compose 內部可用的 Flask API 位址
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

logging.basicConfig(level=logging.INFO)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("嗨，我是你助理，直接傳訊息給我就行！")

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    text = update.message.text.strip()
    chat_id = update.effective_chat.id
    # 允許名單過濾
    TELEGRAM_ALLOWED = set([s.strip() for s in os.getenv("TELEGRAM_ALLOWED_CHATS", "").split(",") if s.strip()])
    if chat_id is None or (TELEGRAM_ALLOWED and str(chat_id) not in TELEGRAM_ALLOWED):
        return

    payload = {
        "conversation_id": chat_id,
        "message": text
    }

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=600)) as session:
            async with session.post(f"{API_BASE}/chat", json=payload) as resp:
                data = await resp.json()
        if "assistant" in data:
            reply = data["assistant"]
        else:
            reply = f"API 錯誤：{data}"
    except Exception as e:
        reply = f"呼叫 API 失敗：{e}"

    # 傳回 Telegram
    await update.message.reply_text(reply[:4000], disable_web_page_preview=True)

def main():
    if not BOT_TOKEN:
        raise RuntimeError("請設定 TELEGRAM_BOT_TOKEN 環境變數")
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
