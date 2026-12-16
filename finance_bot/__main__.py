"""Entry point for local use and Docker Compose."""

import argparse
import logging
import os
import re
import sys
from pathlib import Path
from uuid import UUID

from .api import ApiError
from .bot import Bot, Telegram
from .domain import InputError
from .notion import SCHEMAS, Notion
from .storage import State


def configured(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"{name} muhit o‘zgaruvchisini sozlang.")
    return value


def parent_id(value):
    clean = value.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    match = re.search(r"([0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$", clean, re.I)
    if not match:
        raise ValueError("NOTION_PARENT_PAGE ichida Notion sahifasi havolasi yoki ID bo‘lishi kerak.")
    return str(UUID(match[1]))


def main():
    parser = argparse.ArgumentParser(description="Telegram moliya boti")
    parser.add_argument("--setup-only", action="store_true", help="Notion bazalarini tayyorlash")
    parser.add_argument("--retry-notion-create", metavar="KEY",
                        help="Notion’da yozuv yo‘qligi qo‘lda tekshirilgandan keyin kutish belgisini ochish")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    state = None
    try:
        # Validate credentials and the parent before making any remote changes.
        if args.retry_notion_create is None:
            notion_token = configured("NOTION_TOKEN")
            parent = parent_id(configured("NOTION_PARENT_PAGE"))
            if not args.setup_only:
                token = configured("TELEGRAM_BOT_TOKEN")
                owner_value = configured("TELEGRAM_OWNER_ID")
                if not owner_value.isdecimal() or int(owner_value) <= 0:
                    raise ValueError("TELEGRAM_OWNER_ID musbat raqam bo‘lishi kerak.")
        state = State(Path(os.environ.get("BOT_STATE_DIR", ".bot-state")) / "state.sqlite3")
        if args.retry_notion_create is not None:
            key = args.retry_notion_create
            if not key.isdecimal() and key not in {f"database:{title}" for title in SCHEMAS}:
                raise ValueError("Bot xabaridagi raqamli kalit yoki database:<baza nomi> kerak.")
            if not state.get(f"create:{key}"):
                raise ValueError("Bu kalit uchun kutilayotgan yozuv topilmadi.")
            state.delete(f"create:{key}")
            print("Qayta urinishga ruxsat berildi.")
            return 0
        notion = Notion(notion_token, parent, state)
        telegram = None
        if not args.setup_only:
            telegram = Telegram(token, int(owner_value))
            telegram.call("getMe", {})
        notion.setup()
        if telegram:
            logging.info("Bot ishga tushdi.")
            Bot(telegram, notion, state).run()
        else:
            print("Notion bazalari tayyor.")
        return 0
    except (ApiError, InputError, ValueError, RuntimeError) as error:
        logging.error("%s", error)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        if state is not None:
            state.close()


if __name__ == "__main__":
    sys.exit(main())
