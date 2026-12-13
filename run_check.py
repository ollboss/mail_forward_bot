#!/usr/bin/env python3
"""
Проверяет почту (IMAP) на новые письма и пересылает их текст в Telegram.

Запуск разово (для cron, раз в 10 минут):
    python3 run_check.py

Запуск в режиме демона (бесконечный цикл со сном между проверками):
    python3 run_check.py --loop

Настройки - в файле config.env рядом со скриптом.
Состояние (какие письма уже обработаны) хранится в last_uid.txt.
"""

import argparse
import email
import imaplib
import logging
import os
import sys
import time
from email.header import decode_header
from email.utils import parseaddr

import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.env")
STATE_PATH = os.path.join(BASE_DIR, "last_uid.txt")
LOG_PATH = os.path.join(BASE_DIR, "bot.log")

DEFAULT_INTERVAL_SECONDS = 600  # 10 минут

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8"), logging.StreamHandler()],
)
log = logging.getLogger("mail2tg")


def load_env(path=CONFIG_PATH):
    env = {}
    if not os.path.exists(path):
        log.error("Не найден файл конфигурации: %s", path)
        sys.exit(1)
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def decode_mime_words(s):
    if not s:
        return ""
    parts = decode_header(s)
    decoded = ""
    for text, enc in parts:
        if isinstance(text, bytes):
            decoded += text.decode(enc or "utf-8", errors="replace")
        else:
            decoded += text
    return decoded


def get_plain_text(msg):
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "")
            if ctype == "text/plain" and "attachment" not in disp:
                charset = part.get_content_charset() or "utf-8"
                try:
                    return part.get_payload(decode=True).decode(charset, errors="replace")
                except Exception:
                    return part.get_payload(decode=True).decode("utf-8", errors="replace")
        # fallback: первая text/html часть, грубо очищенная от тегов
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                charset = part.get_content_charset() or "utf-8"
                html = part.get_payload(decode=True).decode(charset, errors="replace")
                import re
                text = re.sub("<[^<]+?>", "", html)
                return text
        return "(письмо без текстового содержимого)"
    else:
        charset = msg.get_content_charset() or "utf-8"
        try:
            return msg.get_payload(decode=True).decode(charset, errors="replace")
        except Exception:
            return msg.get_payload(decode=True).decode("utf-8", errors="replace")


def read_last_uid():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, encoding="utf-8") as f:
            val = f.read().strip()
            return int(val) if val.isdigit() else 0
    return 0


def write_last_uid(uid):
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        f.write(str(uid))


def send_telegram(token, chat_id, text):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    # Telegram ограничивает сообщение 4096 символами
    chunks = [text[i:i + 4000] for i in range(0, len(text), 4000)] or [text]
    for chunk in chunks:
        resp = requests.post(url, data={"chat_id": chat_id, "text": chunk}, timeout=15)
        if resp.status_code != 200:
            log.error("Ошибка отправки в Telegram (chat_id=%s): %s", chat_id, resp.text)


def check_once(env):
    host = env["IMAP_HOST"]
    port = int(env.get("IMAP_PORT", 993))
    user = env["EMAIL_USER"]
    password = env["EMAIL_PASS"]
    token = env["TELEGRAM_BOT_TOKEN"]
    chat_ids = [c.strip() for c in env.get("TELEGRAM_CHAT_IDS", "").split(",") if c.strip()]

    if not chat_ids:
        log.error("TELEGRAM_CHAT_IDS пуст. Запустите get_chat_id.py и заполните config.env")
        return

    log.info("Подключение к %s:%s ...", host, port)
    M = imaplib.IMAP4_SSL(host, port, timeout=60)
    M.login(user, password)
    M.select("INBOX")

    last_uid = read_last_uid()
    status, data = M.uid("search", None, "ALL")
    if status != "OK":
        log.error("Ошибка поиска писем: %s", data)
        M.logout()
        return

    all_uids = [int(u) for u in data[0].split()]
    new_uids = sorted(u for u in all_uids if u > last_uid)

    if not new_uids:
        log.info("Новых писем нет.")
    else:
        log.info("Найдено новых писем: %d", len(new_uids))

    max_uid_seen = last_uid
    for uid in new_uids:
        status, msg_data = M.uid("fetch", str(uid), "(RFC822)")
        if status != "OK" or not msg_data or msg_data[0] is None:
            log.warning("Не удалось получить письмо UID=%s", uid)
            continue
        raw = msg_data[0][1]
        msg = email.message_from_bytes(raw)

        subject = decode_mime_words(msg.get("Subject", "(без темы)"))
        from_name, from_addr = parseaddr(msg.get("From", ""))
        from_name = decode_mime_words(from_name)
        date = msg.get("Date", "")
        body = get_plain_text(msg).strip()

        text = (
            f"Новое письмо\n"
            f"От: {from_name} <{from_addr}>\n"
            f"Тема: {subject}\n"
            f"Дата: {date}\n"
            f"{'-' * 30}\n"
            f"{body}"
        )

        for chat_id in chat_ids:
            send_telegram(token, chat_id, text)

        log.info("Переслано письмо UID=%s (тема: %s)", uid, subject)
        max_uid_seen = max(max_uid_seen, uid)

    write_last_uid(max_uid_seen)
    M.logout()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--loop", action="store_true", help="Работать в бесконечном цикле")
    parser.add_argument(
        "--interval", type=int, default=DEFAULT_INTERVAL_SECONDS,
        help="Интервал между проверками в секундах (по умолчанию 600 = 10 минут)",
    )
    args = parser.parse_args()

    env = load_env()

    if args.loop:
        log.info("Запуск в режиме демона, интервал %s сек.", args.interval)
        while True:
            try:
                check_once(env)
            except Exception:
                log.exception("Ошибка при проверке почты")
            time.sleep(args.interval)
    else:
        check_once(env)


if __name__ == "__main__":
    main()
