#!/usr/bin/env python3
"""
Разовый помощник: определяет chat_id пользователей Telegram по их username.

Как пользоваться:
1. Попросите @maxgamlet и @ollboss написать вашему боту любое сообщение
   (например "/start") в личных сообщениях.
2. Запустите этот скрипт: python3 get_chat_id.py
3. Скрипт выведет username и chat_id каждого, кто написал боту.
4. Впишите нужные chat_id (через запятую) в config.env -> TELEGRAM_CHAT_IDS
"""

import os
import sys
import requests

# Читаем токен из config.env, если он рядом; иначе - из переменной окружения
def load_env(path="config.env"):
    env = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def main():
    env = load_env()
    token = env.get("TELEGRAM_BOT_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        print("Не найден TELEGRAM_BOT_TOKEN. Укажите его в config.env.")
        sys.exit(1)

    url = f"https://api.telegram.org/bot{token}/getUpdates"
    resp = requests.get(url, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    if not data.get("ok"):
        print("Ошибка Telegram API:", data)
        sys.exit(1)

    results = data.get("result", [])
    if not results:
        print("Пока никто не писал боту. Попросите получателей отправить")
        print("боту любое сообщение (например /start), затем запустите скрипт снова.")
        return

    seen = {}
    for update in results:
        msg = update.get("message") or update.get("channel_post")
        if not msg:
            continue
        chat = msg.get("chat", {})
        chat_id = chat.get("id")
        username = chat.get("username", "(нет username)")
        first_name = chat.get("first_name", "")
        seen[chat_id] = f"@{username} ({first_name})"

    print("Найденные chat_id:")
    for chat_id, label in seen.items():
        print(f"  {chat_id}  ->  {label}")

    print("\nСкопируйте нужные chat_id через запятую в config.env -> TELEGRAM_CHAT_IDS")


if __name__ == "__main__":
    main()
