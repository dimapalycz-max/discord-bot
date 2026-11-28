"""
Точка входа — запускает Discord-бот И веб-дашборд одновременно.

Запуск:
    python main.py

Дашборд:  http://localhost:8080
"""

import os
import asyncio
import threading
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
PORT = int(os.getenv("PORT", 8080))


def run_bot():
    """Запускает Discord-бот в отдельном потоке."""
    from bot import bot

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(bot.start(TOKEN))
    except Exception as exc:
        print(f"❌ Бот упал: {exc}")
    finally:
        loop.close()


if __name__ == "__main__":
    if TOKEN:
        # Бот в фоновом потоке
        bot_thread = threading.Thread(target=run_bot, daemon=True, name="discord-bot")
        bot_thread.start()
        print("🤖  Discord-бот запускается...")
    else:
        print("⚠️  DISCORD_TOKEN не найден — бот будет офлайн.")
        print("    Добавь токен в .env и перезапусти main.py")

    # Flask в главном потоке (нужен для хостинга Render/Railway)
    from keep_alive import app

    print(f"🌐  Дашборд: http://localhost:{PORT}")
    app.run(host="0.0.0.0", port=PORT, debug=False, use_reloader=False)
