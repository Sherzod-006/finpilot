![FinPilot — a personal finance assistant built with Telegram, Notion and Cloudflare](docs/images/finpilot.jpg)

<p align="center">
  <img alt="Telegram Bot API" src="https://img.shields.io/badge/Telegram-Bot_API-229ED9?logo=telegram&logoColor=white">
  <img alt="Notion" src="https://img.shields.io/badge/Notion-111827?logo=notion&logoColor=white">
  <img alt="Cloudflare Workers" src="https://img.shields.io/badge/Cloudflare-Workers-F38020?logo=cloudflare&logoColor=white">
  <img alt="Python 3.9+" src="https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white">
  <img alt="JavaScript" src="https://img.shields.io/badge/JavaScript-172033?logo=javascript">
  <img alt="Docker Compose" src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white">
</p>

# FinPilot

FinPilot is a single-user Telegram bot that tracks spending, wages and personal debts in Notion. I built it to answer two questions after a shift. **How much did I earn? How much have I actually received?**

The bot speaks Uzbek, records amounts in euros and uses Riga time. The English illustrations show sample data. The hosting cost shown reflects my deployment within Cloudflare’s free allowance.

[Try the workflow](#a-shift-paid-in-two-parts) · [Architecture](#architecture) · [Quick start](#quick-start) · [Cloudflare setup](#cloudflare-setup)

## A shift paid in two parts

Send a shift report as one Telegram message. FinPilot checks that cash and card sales add up to the reported total. If the branch is missing, it offers Imanta, Āgenskalns and Pļavnieki as buttons.

```text
15/12/2026
Filial Imanta
Nal 165
Karta 69,35
Kopa 234,35
Sherzod 50-30
```

The branch took in €234.35. The last line records €50 earned and €30 received. Tap **Saqlash** to save. When the remaining €20 arrives on January 3, send `ishhaqi 15/12/2026 20 03/01/2027`.

| Report | Cash received | Wages outstanding at month-end |
| --- | ---: | ---: |
| December | €30 | €20 |
| January | €20 | €0 |

The original shift now shows **Money get**. December’s report still shows the €20 that was outstanding on December 31.

## Everyday commands

| Task | Telegram input |
| --- | --- |
| Log a taxi ride | `chiqim 12,50 taksi` |
| Record a gift on a specific date | `kirim 15/12/2026 100 sovg‘a` |
| Check a shift and its current payment status | `/kun 15/12/2026` |
| See a monthly breakdown | `/summary 2026-12` |
| Record money borrowed or lent | **Qarzlar** → choose a direction → **Yangi qarz** → `Ali &#124; 100 &#124; 15/12/2026` |
| Import an existing debt | **Qarzlar** → choose a direction → **Boshlang‘ich qoldiq** |
| Record a repayment | **To‘lov qo‘shish** → choose a debt → `30 03/01/2027` |

Opening balances count toward outstanding debt. New loans and repayments affect net cash flow and appear separately from ordinary income and expenses.

FinPilot sends an unpaid wage reminder on Mondays at **19:00** when a balance is open. The previous month’s report arrives on the first day of each month at **09:00**. Both use `Europe/Riga`.

## Architecture

![Telegram sends webhook updates to a Cloudflare Worker. The Worker uses Notion for financial records and a Durable Object for bot state.](docs/images/architecture.jpg)

Both implementations use the same three Notion databases. **Kirim va chiqimlar** holds transactions, **Ish hisobotlari** stores shifts and **Qarzlar** tracks debts. Relations connect later payments to their original records.

| Runtime | Telegram delivery | Conversation and delivery state |
| --- | --- | --- |
| [Python](finance_bot/) on a local machine or Docker host | Long polling | SQLite file |
| [JavaScript](cloud/worker.mjs) on Cloudflare Workers | Authenticated webhook | SQLite-backed Durable Object |

Choose one delivery method per bot token. Telegram polling requires an inactive webhook.

## Quick start

1. Create a Telegram bot with [BotFather](https://t.me/BotFather) using `/newbot`.
2. Create an [internal Notion integration](https://www.notion.so/my-integrations) with read, insert and update content permissions. Connect it to a dedicated Notion page using **Connections**.
3. Clone the repository and prepare the local configuration.

```sh
git clone https://github.com/Sherzod-006/finpilot.git
cd finpilot
cp .env.example .env
```

Fill in the four values in [the example configuration](.env.example) using your local `.env` file. Quote each value. Keep this file private.

| Variable | Value |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Token issued by BotFather |
| `TELEGRAM_OWNER_ID` | Numeric Telegram user ID allowed to use the bot in private chat |
| `NOTION_TOKEN` | Notion integration secret |
| `NOTION_PARENT_PAGE` | URL or ID of the connected parent page |

<details>
<summary>Find your Telegram user ID with Python</summary>

Send `/start` to your new bot. Before starting polling or registering a webhook, run the following command and identify your own message.

```sh
set -a
. ./.env
set +a
python3 - <<'PY'
import os
from finance_bot.bot import Telegram

telegram = Telegram(os.environ["TELEGRAM_BOT_TOKEN"], 0)
for update in telegram.call("getUpdates", {"allowed_updates": ["message"]}):
    message = update.get("message", {})
    chat = message.get("chat", {})
    if chat.get("type") == "private" and message.get("text", "").startswith("/start"):
        print(chat.get("first_name", ""), message["from"]["id"])
PY
```

</details>

### Run with Docker Compose

```sh
docker compose up -d --build
docker compose logs -f bot
```

Keep the `bot_state` volume across restarts. On startup, the bot prepares the Notion databases and checks their properties. Send `/start` in your private chat to activate scheduled reports.

### Run locally with Python

Use Python 3.9+ with system time zone data. The Python implementation uses the standard library.

```sh
set -a
. ./.env
set +a
python3 -m finance_bot
```

## Cloudflare setup

1. Load the environment variables as above and run `python3 -m finance_bot --setup-only` to prepare Notion. Stop any running polling process.
2. Deploy [worker.mjs](cloud/worker.mjs) as an ES module. Create a SQLite-backed Durable Object migration for the exported `Finance` class and bind it as `FINANCE`.
3. Configure Worker secrets for `TELEGRAM_BOT_TOKEN`, `TELEGRAM_OWNER_ID`, `NOTION_TOKEN`, `HOOK_SECRET` and `SOURCES`. Use a random webhook secret. Set `SOURCES` to a JSON object mapping the three exact Notion database names above to their **data source IDs**.
4. Register the Worker’s `/telegram` URL with Telegram’s [setWebhook](https://core.telegram.org/bots/api#setwebhook) method. Set `secret_token` to the same `HOOK_SECRET` and `max_connections` to 1.
5. Configure an hourly Cron Trigger using `0 * * * *`. The Worker checks local time in Riga to determine which reports are due.

## Tests and recovery

```sh
python3 -m unittest discover -s tests -v
node --check cloud/worker.mjs
```

The Python tests cover shift parsing, partial payments, month boundaries, debt balances and duplicate delivery. The Node command checks Worker syntax.

If a Notion write times out, tap **Saqlash** again. FinPilot looks for the original **Bot kaliti** key before creating a record. If the result remains uncertain, check that key in Notion.

<details>
<summary>Retry a confirmed missing write on the Python deployment</summary>

Only after verifying the record is absent, replace `42` with the affected key. For database creation, use a key such as `database:Qarzlar`.

```sh
docker compose stop bot
docker compose run --rm bot python -m finance_bot --retry-notion-create 42
docker compose up -d
```

Tap the original save button again or wait for database setup to finish. If delivery of an automatic report was uncertain, retrieve it with `/summary YYYY-MM`.

</details>
