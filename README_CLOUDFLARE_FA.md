# Nurseyar — Cloudflare Python Worker

این نسخه برای Cloudflare Python Workers آماده شده و فایل‌های قبلی Render را تغییر نمی‌دهد.

## قابلیت‌ها
- منوی شروع، راهنما و دریافت فایل
- ثبت و ارسال گزارش باگ برای مدیر
- پشتیبانی: پیام کاربر برای مدیر ارسال می‌شود و مدیر با دستور `/reply CHAT_ID متن` پاسخ می‌دهد
- مدیر می‌تواند فایل APK را به‌صورت Document بفرستد؛ شناسه فایل در Cloudflare KV ذخیره می‌شود
- محافظت Webhook با هدر `X-Telegram-Bot-Api-Secret-Token`

## ساختار
- `src/entry.py`: کد Worker
- `wrangler.jsonc`: تنظیمات Cloudflare و KV
- `pyproject.toml`: وابستگی‌های Python Workers

## تنظیمات موردنیاز Cloudflare
در Worker این Secrets را تعریف کنید:
- `BOT_TOKEN`: توکن ربات از BotFather
- `ADMIN_ID`: شناسه عددی تلگرام مدیر
- `WEBHOOK_SECRET`: یک رشته تصادفی امن (حداقل 32 کاراکتر؛ فقط حروف انگلیسی و اعداد و `_` و `-`)

اختیاری:
- `APK_FILE_ID`: اگر از قبل file_id فایل APK را دارید؛ در غیر این صورت مدیر فایل را داخل ربات ارسال کند.

## KV
یک KV namespace با نام دلخواه بسازید و شناسه آن را در `wrangler.jsonc` جایگزین
`REPLACE_WITH_YOUR_KV_NAMESPACE_ID` کنید. نام binding باید دقیقاً `BOT_STATE` باشد.

## استقرار
Cloudflare Python Workers طبق مستندات با `pywrangler` مستقر می‌شود. از محیطی که `uv` و Node.js دارد:
```bash
uv run pywrangler deploy
```
برای توسعه محلی:
```bash
uv run pywrangler dev
```

## Webhook تلگرام
پس از استقرار، آدرس Worker را یادداشت کنید. سپس webhook را با آدرس زیر تنظیم کنید:
`https://api.telegram.org/bot<BOT_TOKEN>/setWebhook?url=<WORKER_URL>/webhook&secret_token=<WEBHOOK_SECRET>`

این URL حاوی توکن ربات است؛ آن را برای کسی نفرستید و در GitHub قرار ندهید. پس از تنظیم، تست کنید:
- باز کردن `https://<WORKER_URL>/` باید پیام `Nurseyar Telegram bot is running.` نشان دهد.
- در تلگرام `/start` را به ربات بفرستید.

## دستورات مدیر
- ارسال فایل APK به ربات به‌صورت Document: ذخیره فایل جدید
- پاسخ به کاربر: `/reply شناسه_کاربر متن پاسخ`

## نکته
برای جلوگیری از افشای اطلاعات کاربران، پیام‌های پشتیبانی/باگ به مدیر فوروارد می‌شوند. پاسخ مدیر با دستور بالا از طریق ربات ارسال می‌شود.
