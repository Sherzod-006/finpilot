# FinPilot — Telegram moliya boti

Bot shaxsiy kirim-chiqim, filial bo‘yicha ish hisobotlari, ish haqi va qarzlarni Notion’da saqlaydi. Oylik xulosa va ish haqi eslatmalari Telegram’da keladi.

## Ishlash usullari

- [Python](finance_bot/) versiyasi Telegram xabarlarini polling orqali oladi va xizmat holatini SQLite’da saqlaydi. Quyidagi yo‘riqnoma shu versiya uchun.
- [Cloudflare Worker](cloud/worker.mjs) versiyasi Telegram webhook, SQLite Durable Object va soatlik Cron Trigger bilan ishlaydi. U oldindan tayyorlangan Notion bazalaridan foydalanadi.

Bitta Telegram tokeni uchun bir vaqtda bitta usulni ishlating. Webhook faol bo‘lsa, mahalliy polling ishlamaydi.

## Sozlash

1. Telegram’da [BotFather](https://t.me/BotFather) orqali `/newbot` buyrug‘i bilan bot oching.
2. [Notion integratsiyalari](https://www.notion.so/my-integrations) sahifasida ichki integratsiya yarating. Unga kontentni o‘qish, qo‘shish va yangilash huquqlarini bering. Notion’da kerakli sahifani ochib, sahifa menyusidagi **Connections** orqali shu integratsiyani ulang.
3. `.env.example` faylidan `.env` nusxasini yarating va to‘ldiring. `NOTION_PARENT_PAGE` uchun ulangan Notion sahifasining havolasi yoki ID sini ishlating. `TELEGRAM_OWNER_ID` uchun Telegram’dagi raqamli foydalanuvchi ID ingizni yozing. Tokenlar `.env` faylida saqlanadi.

Telegram ID ingizni bilmasangiz, yangi botingizga o‘z akkauntingizdan `/start` yuboring. Bot xizmati ishga tushmasidan oldin `.env` fayliga bot tokenini yozib, quyidagi buyruqni ishga tushiring. Buyruq oxirgi yangilanishlardagi shaxsiy chat ID larini chiqaradi. O‘z xabaringizga tegishli ID ni tanlang.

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

## Ishga tushirish

Docker va Compose o‘rnatilgan serverda loyiha papkasidan ishga tushiring.

```sh
docker compose up -d --build
docker compose logs -f bot
```

Bot Notion sahifasida **Kirim va chiqimlar**, **Ish hisobotlari** va **Qarzlar** bazalarini tayyorlaydi. Shu sahifada mazkur nomdagi bazalar mavjud bo‘lsa, ularning ustunlari va bog‘lanishlarini tekshiradi. Ishga tushgach, botga `/start` yuboring.

Mahalliy sinov uchun Python 3.9 yoki yangiroq versiya yetarli. Python standart kutubxonasi va tizimdagi vaqt zonasi ma’lumotlari ishlatiladi.

```sh
set -a
. ./.env
set +a
python3 -m finance_bot
```

Faqat Notion bazalarini sozlash uchun mahalliy buyruqqa `--setup-only` qo‘shing. Serverda `bot_state` Docker volume’ini saqlang. Unda tasdiqlashlar, rejalangan xabarlar va Telegram yangilanishlarining holati turadi. Bir bot tokeni bilan bitta xizmat nusxasini ishlating.

## Telegram’da foydalanish

| Amal | Yuboriladigan xabar yoki menyu |
| --- | --- |
| Chiqim | `chiqim 12,50 taksi` |
| Oldingi sanadagi kirim | `kirim 15/12/2026 100 sovg‘a` |
| Kunlik hisobotni ko‘rish | `/kun 15/12/2026` |
| Joriy kun hisoboti | `/kun` |
| Ish haqi keyin olindi | `ishhaqi 15/12/2026 20 03/01/2027` |
| Qarz kiritish | **Qarzlar** → yo‘nalish → **Yangi qarz** → `Ali \| 100 \| 15/12/2026` |
| Eski qarzni kiritish | **Qarzlar** → yo‘nalish → **Boshlang‘ich qoldiq** |
| Qarz to‘lash yoki qaytarib olish | **Qarzlar** → yo‘nalish → **To‘lov qo‘shish** → qarzni tanlang → `30 03/01/2027` |
| Oylik xulosa | **Xulosa** yoki `/summary 2026-12` |

Sana ixtiyoriy bo‘lgan amallarda Riga vaqti bo‘yicha bugungi sana olinadi. Yozuvlar EUR’da hisoblanadi. Har bir yozuvni yuborgach, **Saqlash** tugmasi bilan tasdiqlang.

Ish hisobotini bitta xabar qilib yuboring.

```text
15/12/2026
Filial Imanta
Nal 165
Karta 69,35
Kopa 234,35
Sherzod 50-30
```

Filial yozilmasa, bot tanlash tugmalarini chiqaradi. Ish haqidagi birinchi raqam olish kerak bo‘lgan summa, ikkinchisi o‘sha kuni olingan pul. `Sherzod 50` yozuvida bot olingan summani 0 EUR deb oladi. Notion va Telegram to‘lovlarni **Money not get**, **Partially paid** yoki **Money get** deb ko‘rsatadi.

Dushanba 19:00 da ochiq ish haqlari bo‘yicha eslatma keladi. Har oyning 1-kuni 09:00 da yakunlangan oy xulosasi yuboriladi. Qarz qoldig‘i oy yakunidagi holati bo‘yicha hisoblanadi. Boshlang‘ich qarz qoldig‘i qarz summasida aks etadi. Qarz bo‘yicha yangi pul harakati sof pul harakatiga qo‘shiladi.

## Uzilishdan keyin tekshirish

Aloqa uzilib, Notion yozuvining natijasi noma’lum bo‘lsa, Telegram’da o‘sha yozuvning **Saqlash** tugmasini yana bosing. Bot Notion’da yozuv kalitini qidiradi. Topilgan yozuv qayta yaratilmaydi.

Bot yozuvni topolmasa va noma’lum natija haqida ogohlantirsa, avval Notion jadvalidagi **Bot kaliti** ustunidan kalitni qidiring. Yozuv yaratilmagani aniq bo‘lgach, xizmatni to‘xtatib shu kalit bo‘yicha qayta urinishni oching.

```sh
docker compose stop bot
docker compose run --rm bot python -m finance_bot --retry-notion-create 42
docker compose up -d
```

Baza yaratishdagi noma’lum natija uchun kalit `database:Qarzlar` shaklida bo‘ladi. Xizmat qayta yoqilgach, o‘sha **Saqlash** tugmasini bosing yoki baza sozlanishini kuting.

Telegram’da xabar yetib borgani tasdiqlanmagan holat server jurnalida ko‘rinadi. Bunday avtomatik xabar takror yuborilmaydi. Oylik natijani `/summary YYYY-MM` orqali olish mumkin.

## Sinov

```sh
python3 -m unittest discover -s tests -v
```
