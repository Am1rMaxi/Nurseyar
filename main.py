import os
import logging
import requests
from flask import Flask, request, jsonify

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
APK_FILE_ID = os.environ.get("APK_FILE_ID", "").strip()
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "change-this-secret")

API = f"https://api.telegram.org/bot{TOKEN}"
app = Flask(__name__)
logging.basicConfig(level=logging.INFO)
awaiting_bug = set()

def tg(method, data=None, files=None):
    response = requests.post(f"{API}/{method}", data=data or {}, files=files, timeout=60)
    response.raise_for_status()
    result = response.json()
    if not result.get("ok"):
        raise RuntimeError(result)
    return result.get("result")

def send_message(chat_id, text, keyboard=None):
    data = {"chat_id": chat_id, "text": text}
    if keyboard:
        import json
        data["reply_markup"] = json.dumps(keyboard, ensure_ascii=False)
    return tg("sendMessage", data)

def main_keyboard():
    return {
        "keyboard": [
            [{"text": "📥 دریافت فایل"}, {"text": "🐞 ارسال باگ"}],
            [{"text": "ℹ️ راهنما"}, {"text": "☎️ پشتیبانی"}]
        ],
        "resize_keyboard": True
    }

def handle_message(msg):
    global APK_FILE_ID
    chat = msg.get("chat", {})
    chat_id = chat.get("id")
    text = (msg.get("text") or "").strip()

    if not chat_id:
        return

    # Admin can send an APK document to the bot; the bot returns its Telegram file_id.
    if chat_id == ADMIN_ID and msg.get("document"):
        doc = msg["document"]
        file_id = doc.get("file_id")
        send_message(
            chat_id,
            "فایل دریافت شد.\n\nشناسه فایل (file_id):\n" + str(file_id) +
            "\n\nبرای ثبت دائمی، این مقدار را در متغیر APK_FILE_ID هاست قرار بده و سرویس را راه‌اندازی مجدد کن."
        )
        return

    if text in ("/start", "شروع"):
        send_message(chat_id, "سلام! به ربات خوش آمدی 👋\nیکی از گزینه‌های زیر را انتخاب کن.", main_keyboard())

    elif text == "📥 دریافت فایل":
        if APK_FILE_ID:
            try:
                tg("sendDocument", {
                    "chat_id": chat_id,
                    "document": APK_FILE_ID,
                    "caption": "📦 فایل APK درخواستی شما"
                })
            except Exception:
                logging.exception("Could not send APK")
                send_message(chat_id, "فعلاً ارسال فایل ممکن نیست. لطفاً کمی بعد دوباره تلاش کن.")
        else:
            send_message(chat_id, "هنوز فایل APK توسط مدیر ربات تنظیم نشده است.")

    elif text == "🐞 ارسال باگ":
        awaiting_bug.add(chat_id)
        send_message(chat_id, "لطفاً توضیح باگ یا مشکل را در پیام بعدی بنویس.")
    elif text.startswith("/bug "):
        report = text[5:].strip()
        send_message(ADMIN_ID, f"🐞 گزارش باگ جدید\nاز کاربر: {chat_id}\n\n{report}")
        send_message(chat_id, "گزارش باگت برای مدیر ارسال شد. ممنون!")
    elif text == "ℹ️ راهنما":
        send_message(chat_id, "برای دریافت برنامه، دکمه «📥 دریافت فایل» را بزن.\nبرای گزارش مشکل، از «🐞 ارسال باگ» استفاده کن.", main_keyboard())
    elif text == "☎️ پشتیبانی":
        send_message(chat_id, "برای ارتباط با پشتیبانی، پیام خودت را به مدیر ربات ارسال کن.")
    else:
        if chat_id == ADMIN_ID:
            send_message(chat_id, "برای تنظیم فایل، فایل APK را همین‌جا به‌صورت Document برای ربات بفرست.")
        else:
            send_message(chat_id, "پیامت دریافت شد. برای دیدن گزینه‌ها /start را بزن.", main_keyboard())

@app.get("/")
def health():
    return "Telegram bot is running."

@app.post("/webhook/" + WEBHOOK_SECRET)
def webhook():
    update = request.get_json(silent=True) or {}
    msg = update.get("message")
    if msg:
        try:
            handle_message(msg)
        except Exception:
            logging.exception("Update handling failed")
    return jsonify({"ok": True})

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
