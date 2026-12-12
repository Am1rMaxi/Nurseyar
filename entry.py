import hmac
import json
import logging

import httpx
from workers import Response, WorkerEntrypoint

logging.basicConfig(level=logging.INFO)


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        method = request.method.upper()
        path = request.url.split("?", 1)[0].rstrip("/") or "/"

        if method == "GET" and path == "/":
            return Response("Nurseyar Telegram bot is running.")

        if method != "POST" or path != "/webhook":
            return Response("Not found", status=404)

        secret = self.env.WEBHOOK_SECRET
        supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not secret or not hmac.compare_digest(str(supplied), str(secret)):
            return Response("Unauthorized", status=401)

        try:
            update = await request.json()
            message = update.get("message")
            if message:
                await self.handle_message(message)
            return Response.json({"ok": True})
        except Exception:
            logging.exception("Failed to process Telegram update")
            # Return 200 to avoid Telegram retry storms for a malformed/problematic update.
            return Response.json({"ok": True})

    async def telegram(self, method, data=None):
        token = self.env.BOT_TOKEN
        url = f"https://api.telegram.org/bot{token}/{method}"
        async with httpx.AsyncClient(timeout=25.0) as client:
            response = await client.post(url, json=data or {})
            response.raise_for_status()
            payload = response.json()
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram API error: {payload}")
        return payload.get("result")

    async def send_text(self, chat_id, text, keyboard=None):
        data = {"chat_id": chat_id, "text": text}
        if keyboard:
            data["reply_markup"] = keyboard
        return await self.telegram("sendMessage", data)

    def main_keyboard(self):
        return {
            "keyboard": [
                [{"text": "📥 دریافت فایل"}, {"text": "🐞 ارسال باگ"}],
                [{"text": "ℹ️ راهنما"}, {"text": "☎️ پشتیبانی"}],
            ],
            "resize_keyboard": True,
        }

    async def state_key(self, chat_id):
        return f"mode:{chat_id}"

    async def set_mode(self, chat_id, mode):
        await self.env.BOT_STATE.put(await self.state_key(chat_id), mode)

    async def get_mode(self, chat_id):
        return await self.env.BOT_STATE.get(await self.state_key(chat_id))

    async def clear_mode(self, chat_id):
        await self.env.BOT_STATE.delete(await self.state_key(chat_id))

    async def handle_message(self, msg):
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        if not chat_id:
            return

        text = (msg.get("text") or msg.get("caption") or "").strip()
        admin_id = int(self.env.ADMIN_ID)

        # Admin can upload/replace the APK. Its file_id is stored in KV.
        if chat_id == admin_id and msg.get("document"):
            file_id = msg["document"].get("file_id")
            if file_id:
                await self.env.BOT_STATE.put("apk_file_id", file_id)
                await self.send_text(
                    chat_id,
                    "✅ فایل برنامه ذخیره شد و از این پس کاربران می‌توانند آن را دریافت کنند.",
                )
            return

        # Admin reply format: /reply CHAT_ID message
        if chat_id == admin_id and text.startswith("/reply "):
            parts = text.split(maxsplit=2)
            if len(parts) < 3 or not parts[1].isdigit():
                await self.send_text(chat_id, "فرمت صحیح:\n/reply شناسه_کاربر متن پاسخ")
                return
            target_id = int(parts[1])
            try:
                await self.send_text(target_id, "💬 پاسخ پشتیبانی:\n\n" + parts[2])
                await self.send_text(chat_id, "✅ پاسخ برای کاربر ارسال شد.")
            except Exception:
                logging.exception("Admin reply failed")
                await self.send_text(chat_id, "❌ ارسال پاسخ انجام نشد. شناسه کاربر را بررسی کن.")
            return

        if text in ("/cancel", "لغو"):
            await self.clear_mode(chat_id)
            await self.send_text(chat_id, "عملیات لغو شد.", self.main_keyboard())
            return

        if text in ("/start", "شروع"):
            await self.clear_mode(chat_id)
            await self.send_text(
                chat_id,
                "سلام! به Nurseyar خوش آمدی 👋\nیکی از گزینه‌های زیر را انتخاب کن.",
                self.main_keyboard(),
            )
            return

        if text == "📥 دریافت فایل":
            file_id = await self.env.BOT_STATE.get("apk_file_id")
            if not file_id:
                file_id = getattr(self.env, "APK_FILE_ID", "")
            if not file_id:
                await self.send_text(chat_id, "هنوز فایل برنامه توسط مدیر ثبت نشده است.")
            else:
                await self.telegram(
                    "sendDocument",
                    {
                        "chat_id": chat_id,
                        "document": file_id,
                        "caption": "📦 فایل برنامه Nurseyar",
                    },
                )
            return

        if text == "🐞 ارسال باگ":
            await self.set_mode(chat_id, "bug")
            await self.send_text(chat_id, "لطفاً توضیح مشکل یا باگ را در پیام بعدی بفرست.\nبرای لغو، /cancel را بزن.")
            return

        if text == "☎️ پشتیبانی":
            await self.set_mode(chat_id, "support")
            await self.send_text(chat_id, "پیامت را بفرست تا برای پشتیبانی ارسال کنم.\nبرای لغو، /cancel را بزن.")
            return

        if text == "ℹ️ راهنما":
            await self.send_text(
                chat_id,
                "📥 دریافت فایل: دریافت آخرین فایل برنامه\n"
                "🐞 ارسال باگ: گزارش مشکل برای مدیر\n"
                "☎️ پشتیبانی: ارسال پیام به پشتیبانی و دریافت پاسخ از همین ربات\n"
                "برای بازگشت به منوی اصلی /start را بزن.",
                self.main_keyboard(),
            )
            return

        mode = await self.get_mode(chat_id)
        if mode in ("bug", "support"):
            kind = "🐞 گزارش باگ" if mode == "bug" else "☎️ پیام پشتیبانی"
            username = (msg.get("from") or {}).get("username")
            first_name = (msg.get("from") or {}).get("first_name", "")
            user_info = f"کاربر: {first_name}\nشناسه کاربر: {chat_id}"
            if username:
                user_info += f"\nنام کاربری: @{username}"
            await self.send_text(admin_id, f"{kind}\n{user_info}\n\nبرای پاسخ:\n/reply {chat_id} متن پاسخ")
            try:
                await self.telegram(
                    "forwardMessage",
                    {
                        "chat_id": admin_id,
                        "from_chat_id": chat_id,
                        "message_id": msg["message_id"],
                    },
                )
                await self.send_text(
                    chat_id,
                    "✅ پیام تو برای مدیر ارسال شد." if mode == "bug"
                    else "✅ پیام تو برای پشتیبانی ارسال شد. پاسخ مدیر از همین ربات به دستت می‌رسد.",
                    self.main_keyboard(),
                )
            except Exception:
                logging.exception("Could not forward user message")
                await self.send_text(chat_id, "❌ ارسال پیام انجام نشد. لطفاً دوباره تلاش کن.")
            await self.clear_mode(chat_id)
            return

        if chat_id == admin_id:
            await self.send_text(
                chat_id,
                "برای ثبت یا تغییر فایل، APK را به‌صورت Document بفرست.\n"
                "برای پاسخ به کاربر:\n/reply شناسه_کاربر متن پاسخ",
            )
        else:
            await self.send_text(chat_id, "پیامت دریافت شد. برای نمایش منو /start را بزن.", self.main_keyboard())
