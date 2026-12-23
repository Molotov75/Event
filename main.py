import os
import time
from threading import Thread

from flask import Flask
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes

# --- Flask Keep-Alive Server ---
web_app = Flask(__name__)


@web_app.route("/")
def home():
    return "write whatever u want or create a web page❗️😼", 200


@web_app.route("/health")
def health():
    return "OK", 200


def run_web():
    port = int(os.environ.get("PORT", 10000))
    web_app.run(host="0.0.0.0", port=port, use_reloader=False)


def keep_alive():
    server = Thread(target=run_web, daemon=True)
    server.start()


# --- Telegram Bot ---
TOKEN = os.environ.get("8862522609:AAESsbwR3yHDf5_5fS9QfH5sygvw6H1158s")
if not TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable set nahi hai.")

START_TIME = time.time()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message:
        await update.message.reply_text(
            "Bot alive hai! /ping bhejo uptime dekhne ke liye."
        )


async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message:
        uptime = int(time.time() - START_TIME)
        minutes, seconds = divmod(uptime, 60)
        hours, minutes = divmod(minutes, 60)
        await update.message.reply_text(
            f"Pong! ✅\nUptime: {hours}h {minutes}m {seconds}s ({uptime}s)"
        )


def main():
    keep_alive()

    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("ping", ping))

    print("Bot started...")
    app.run_polling()


if __name__ == "__main__":
    main()
