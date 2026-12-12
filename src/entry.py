import hashlib
import hmac
import html
import json
import logging
import re
import secrets
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlsplit

from workers import Response, WorkerEntrypoint, fetch

logging.basicConfig(level=logging.INFO)

# صفحه Mini App مدیریت
PANEL_HTML = r"""<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Nurseyar</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Lalezar&display=swap">
<style>
*{box-sizing:border-box}body{margin:0;background:#101822;color:#fff;font:17px/1.8 Lalezar,Tahoma,sans-serif;padding:14px 14px 90px}
h1{font-weight:400;margin:4px 0 12px}.c{background:#1c2836;border-radius:16px;padding:14px;margin-bottom:10px;white-space:pre-wrap;overflow-wrap:anywhere}
.g{display:grid;grid-template-columns:1fr 1fr;gap:10px}.g b{display:block;font-size:30px;font-weight:400}
button{font:inherit;color:#fff;background:#1769aa;border:0;border-radius:12px;padding:8px 12px;min-height:44px;width:100%;margin-bottom:8px}
.ok{background:#2e7d32}.no{background:#c62828}textarea,input{font:inherit;width:100%;border-radius:12px;border:0;padding:10px;margin-bottom:8px}
nav{position:fixed;bottom:0;right:0;left:0;display:flex;gap:6px;padding:8px;background:#101822}nav button{margin:0;background:#2b3a4b}
.me{margin-right:36px;background:#173f5f}
</style></head><body><main id="m">در حال بارگذاری…</main>
<nav><button data-v="home">داشبورد</button><button data-v="tickets">تیکت‌ها</button><button data-v="send">ارسال</button><button data-v="feedback">بازخورد</button></nav>
<script>
const tg=window.Telegram.WebApp;tg.ready();tg.expand();
const m=document.getElementById('m');let D;
function el(tag,text,cls,parent){const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;(parent||m).appendChild(e);return e}
async function api(action,data){
  const r=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json','X-Init-Data':tg.initData},body:JSON.stringify({action,...data})});
  const j=await r.json();if(!j.ok)throw new Error(j.error||'خطا');return j}
function btn(text,fn,cls){const b=el('button',text,cls);b.onclick=async()=>{b.disabled=true;try{await fn()}catch(e){tg.showAlert(e.message)}b.disabled=false};return b}
async function show(v){
  try{D=await api('load')}catch(e){m.textContent=e.message;return}
  m.textContent='';
  if(v==='home'){el('h1','مرکز مدیریت');const g=el('div',null,'g');
    for(const[n,l]of[[D.users,'کاربران'],[D.open,'تیکت باز'],[D.closed,'تیکت بسته'],[D.average,'میانگین امتیاز']]){const c=el('div',l,'c',g);const b=el('b',n,'',c);c.prepend(b)}
    el('div','نسخه فعلی: '+D.version,'c');const t=el('textarea');t.value=D.notes;t.rows=4;t.setAttribute('aria-label','توضیحات نسخه');
    btn('ذخیره توضیحات نسخه',async()=>{await api('notes',{text:t.value});tg.showAlert('ذخیره شد')},'ok')}
  if(v==='tickets'){el('h1','تیکت‌های باز');if(!D.tickets.length)el('div','تیکت بازی نیست.','c');
    for(const t of D.tickets)btn(t.name+' ('+t.id+')\n'+t.preview,()=>ticket(t.id))}
  if(v==='send'){el('h1','پیام همگانی');const t=el('textarea');t.rows=6;t.setAttribute('aria-label','متن پیام');
    const out=el('div','','c');
    const report=r=>{out.textContent='موفق: '+r.sent+' | ناموفق: '+r.failed+' | باقی‌مانده: '+r.left;more.hidden=!r.left};
    btn('ارسال به همه',async()=>{if(t.value.trim()&&confirm('ارسال شود؟')){report(await api('broadcast',{text:t.value}));t.value=''}},'ok');
    const more=btn('ادامه ارسال',async()=>report(await api('broadcast_next')));more.hidden=!D.pending}
  if(v==='feedback'){el('h1','بازخوردها');if(!D.feedback.length)el('div','هنوز بازخوردی نیست.','c');
    for(const f of D.feedback)el('div',f.user_id+': '+(f.suggestion||('امتیاز '+f.rating+' از ۵')),'c')}
}
async function ticket(id){
  const t=(await api('ticket',{id})).ticket;m.textContent='';el('h1','تیکت '+id);
  for(const x of t.messages)el('div',x.text||'[فایل؛ در چت ربات ببینید]',x.from==='admin'?'c me':'c');
  const a=el('textarea');a.rows=3;a.setAttribute('aria-label','پاسخ');
  btn('ارسال پاسخ',async()=>{if(a.value.trim()){await api('reply',{id,text:a.value});await ticket(id)}},'ok');
  btn('بستن تیکت',async()=>{if(confirm('بسته شود؟')){await api('close',{id});await show('tickets')}},'no')}
for(const b of document.querySelectorAll('nav button'))b.onclick=()=>show(b.dataset.v);
show('home');
</script></body></html>"""


class Default(WorkerEntrypoint):

    async def fetch(self, request):
        method = request.method.upper()
        parts = urlsplit(request.url)
        path = parts.path.rstrip("/") or "/"
        self.origin = f"https://{parts.netloc}"
        if method == "GET" and path == "/panel":
            return Response(PANEL_HTML, headers={"Content-Type": "text/html; charset=utf-8"})
        if method == "POST" and path == "/api":
            return await self.handle_api(request)
        if method != "POST" or path != "/webhook":
            return Response("Not found", status=404)

        secret = self.env.WEBHOOK_SECRET
        supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not secret or not hmac.compare_digest(str(supplied), str(secret)):
            return Response("Unauthorized", status=401)

        try:
            update = await request.json()
            if update.get("callback_query"):
                await self.handle_callback(update["callback_query"])
            elif update.get("message"):
                await self.handle_message(update["message"])
            return Response.json({"ok": True})
        except Exception:
            logging.exception("Failed to process Telegram update")
            return Response.json({"ok": True})

    def is_admin_request(self, init_data):
        try:
            fields = dict(parse_qsl(init_data, keep_blank_values=True))
            received = fields.pop("hash", "")
            check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
            key = hmac.new(b"WebAppData", str(self.env.BOT_TOKEN).encode(), hashlib.sha256).digest()
            expected = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
            age = datetime.now(timezone.utc).timestamp() - int(fields.get("auth_date", "0"))
            user = json.loads(fields.get("user", "{}"))
            return (hmac.compare_digest(expected.encode(), received.encode())
                    and age < 86400 and user.get("id") == int(self.env.ADMIN_ID))
        except Exception:
            return False

    async def kv_json(self, key, default):
        try:
            raw = await self.env.BOT_STATE.get(key)
            return json.loads(raw) if raw else default
        except Exception:
            return default

    async def handle_api(self, request):
        if not self.is_admin_request(str(request.headers.get("X-Init-Data") or "")):
            return Response.json({"ok": False, "error": "دسترسی مجاز نیست. پنل را از داخل ربات باز کن."}, status=403)
        try:
            body = await request.json()
            return Response.json({"ok": True, **await self.panel_action(body)})
        except Exception:
            logging.exception("Panel action failed")
            return Response.json({"ok": False, "error": "عملیات انجام نشد."}, status=400)

    async def panel_action(self, body):
        action = body.get("action")
        text = str(body.get("text") or "").strip()[:3000]
        if action == "load":
            ids = await self.kv_json("all_tickets", [])
            ids += [i for i in await self.kv_json("open_tickets", []) if i not in ids]
            tickets, closed = [], 0
            for tid in reversed(ids):
                t = await self.load_ticket(tid)
                if not t:
                    continue
                if t.get("status") == "open":
                    last = (t.get("messages") or [{}])[-1]
                    tickets.append({"id": tid, "name": t.get("name") or "کاربر", "preview": (last.get("text") or "پیام غیرمتنی")[:60]})
                else:
                    closed += 1
            feedback = await self.kv_json("user_feedback", [])
            ratings = [f["rating"] for f in feedback if f.get("rating")]
            release = await self.kv_json("current_release", {})
            pending = await self.kv_json("pending_broadcast", {})
            users = await self.get_users()
            return {"users": len(users), "open": len(tickets), "closed": closed, "tickets": tickets,
                    "average": round(sum(ratings) / len(ratings), 1) if ratings else 0,
                    "feedback": feedback[-20:][::-1], "version": release.get("version", "ثبت نشده"),
                    "notes": release.get("notes", ""), "pending": pending.get("offset", 0) < len(users) and bool(pending)}
        if action == "notes":
            release = await self.kv_json("current_release", {})
            if not release:
                raise ValueError("no release")
            release["notes"] = text
            await self.env.BOT_STATE.put("current_release", json.dumps(release, ensure_ascii=False))
            return {}
        if action in ("broadcast", "broadcast_next"):
            if action == "broadcast":
                if not text:
                    raise ValueError("empty")
                pending = {"text": "📣 اطلاعیه Nurseyar\n\n" + text, "offset": 0}
            else:
                pending = await self.kv_json("pending_broadcast", None)
                if not pending:
                    raise ValueError("nothing pending")
            sent, failed, total, offset = await self.broadcast_batch(pending["text"], pending["offset"], pending.get("keyboard"))
            pending["offset"] = offset
            if offset < total:
                await self.env.BOT_STATE.put("pending_broadcast", json.dumps(pending, ensure_ascii=False))
            else:
                await self.env.BOT_STATE.delete("pending_broadcast")
            return {"sent": sent, "failed": failed, "left": max(0, total - offset)}
        tid = str(body.get("id"))
        ticket = await self.load_ticket(tid)
        if not ticket:
            raise ValueError("no ticket")
        if action == "ticket":
            return {"ticket": ticket}
        if ticket.get("status") != "open":
            raise ValueError("closed")
        if action == "reply" and text:
            await self.send_text(int(ticket["user_id"]), f"💬 پاسخ پشتیبانی Nurseyar\n🎫 تیکت: {tid}\n\n{text}", self.user_ticket_keyboard(tid))
            ticket.setdefault("messages", []).append(self.ticket_message_record("admin", text=text))
            await self.save_ticket(tid, ticket)
        elif action == "close":
            ticket["status"] = "closed"
            await self.save_ticket(tid, ticket)
            await self.env.BOT_STATE.delete(f"user_ticket:{ticket['user_id']}")
            await self.safe_send(int(ticket["user_id"]), f"✅ تیکت {tid} توسط پشتیبانی بسته شد.")
        else:
            raise ValueError("bad action")
        return {}

    def style_keyboard(self, markup):
        for row in (markup or {}).get("inline_keyboard", []):
            for b in row:
                d = b.get("callback_data", "")
                if d.startswith("ticket:close:"):
                    b["style"] = "danger"
                elif d == "user:bug":
                    b["style"] = "danger"
                elif d in ("user:download", "panel:release"):
                    b["style"] = "success"
                elif d.startswith(("user:support", "ticket:reply", "ticket:user_reply", "panel:tickets", "panel:broadcast")) or "web_app" in b:
                    b["style"] = "primary"

    def format_text(self, text):
        """تیتر پررنگ، متن در کادر نقل‌قول و کد تیکت قابل کپی."""
        title, _, rest = text.partition("\n")
        out = f"<b>{html.escape(title, quote=False)}</b>"
        rest = rest.strip("\n")
        if not rest:
            body = out
        else:
            safe = html.escape(rest, quote=False)
            if re.search(r"\b[0-9A-F]{8}\b", safe):
                body = out + "\n\n" + safe
            else:
                body = out + "\n<blockquote>" + safe + "</blockquote>"
        return re.sub(r"\b([0-9A-F]{8})\b", r"<code>\1</code>", body)

    async def telegram(self, method, data=None):
        data = dict(data or {})
        self.style_keyboard(data.get("reply_markup"))
        for field in ("text", "caption"):
            if method != "answerCallbackQuery" and data.get(field):
                data[field] = self.format_text(data[field])
                data["parse_mode"] = "HTML"
        target = getattr(self, "edit_target", None)
        if target and method in ("sendMessage", "sendPhoto") and data.get("chat_id") == target["chat"]["id"]:
            self.edit_target = None  # فقط اولین پیام هر کلیک
            edit = {k: v for k, v in data.items() if k != "photo"}
            edit["message_id"] = target["message_id"]
            name = None
            if target.get("photo"):
                text = edit.pop("text", None) or edit.get("caption", "")
                if len(text) <= 1000:
                    edit["caption"], name = text, "editMessageCaption"
            elif method == "sendMessage":
                name = "editMessageText"
            if name:
                try:
                    return await self.call_api(name, edit)
                except Exception as error:
                    if "not modified" in str(error):
                        return None
                    logging.exception("Edit failed, sending a new message")
        return await self.call_api(method, data)

    async def call_api(self, method, data=None):
        token = self.env.BOT_TOKEN
        url = f"https://api.telegram.org/bot{token}/{method}"
        response = await fetch(
            url,
            method="POST",
            headers={"Content-Type": "application/json"},
            body=json.dumps(data or {}, ensure_ascii=False),
        )
        payload = await response.json()
        if not response.ok or not payload.get("ok"):
            raise RuntimeError(f"Telegram API error: {payload}")
        return payload.get("result")

    async def send_text(self, chat_id, text, keyboard=None):
        data = {"chat_id": chat_id, "text": text}
        if keyboard:
            data["reply_markup"] = keyboard
        return await self.telegram("sendMessage", data)

    async def safe_send(self, chat_id, text, keyboard=None):
        try:
            await self.send_text(chat_id, text, keyboard)
            return True
        except Exception:
            logging.exception("Could not send message to %s", chat_id)
            return False

    async def register_user(self, chat_id, user=None):
        """Register a user and preserve basic profile metadata in KV."""
        key = "registered_users"
        raw = await self.env.BOT_STATE.get(key)
        try:
            users = json.loads(raw) if raw else []
        except Exception:
            users = []
        user_id = str(chat_id)
        if user_id not in users:
            users.append(user_id)
            await self.env.BOT_STATE.put(key, json.dumps(users))
        profile_key = f"profile:{user_id}"
        profile_raw = await self.env.BOT_STATE.get(profile_key)
        try:
            profile = json.loads(profile_raw) if profile_raw else {}
        except Exception:
            profile = {}
        user = user or {}
        profile.setdefault("joined_at", datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        profile["name"] = user.get("first_name") or profile.get("name") or "کاربر"
        profile["username"] = user.get("username") or profile.get("username") or ""
        profile["last_seen"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        await self.env.BOT_STATE.put(profile_key, json.dumps(profile, ensure_ascii=False))

    async def save_feedback(self, chat_id, rating=None, suggestion=None):
        key = "user_feedback"
        raw = await self.env.BOT_STATE.get(key)
        try:
            items = json.loads(raw) if raw else []
        except Exception:
            items = []
        items.append({
            "user_id": str(chat_id),
            "rating": rating,
            "suggestion": (suggestion or "")[:2000],
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        })
        await self.env.BOT_STATE.put(key, json.dumps(items[-500:], ensure_ascii=False))

    async def get_users(self):
        raw = await self.env.BOT_STATE.get("registered_users")
        try:
            users = json.loads(raw) if raw else []
            return users if isinstance(users, list) else []
        except Exception:
            return []

    def main_inline_keyboard(self):
        return {"inline_keyboard": [
            [
                {"text": "🐞 ارسال باگ", "callback_data": "user:bug"},
                {"text": "☎️ پشتیبانی", "callback_data": "user:support"},
            ],
            [
                {"text": "ℹ️ راهنما", "callback_data": "user:help"},
                {"text": "📥 دریافت فایل", "callback_data": "user:download"},
            ],
            [
                {"text": "👤 پروفایل من", "callback_data": "user:profile"},
                {"text": "⭐ نظر و پیشنهاد", "callback_data": "user:feedback"},
            ],
        ]}

    def back_to_menu_keyboard(self):
        return {"inline_keyboard": [[
            {"text": "↩️ بازگشت به منوی اصلی", "callback_data": "user:home"}
        ]]}

    def admin_panel_keyboard(self):
        # داشبورد دسته‌بندی‌شده؛ همه عملیات همچنان با callbackهای فعلی اجرا می‌شوند.
        return {"inline_keyboard": [
            [{"text": "🖥 باز کردن پنل گرافیکی", "web_app": {"url": self.origin + "/panel"}}],
            [{"text": "📊 نمای کلی و آمار", "callback_data": "panel:stats"}],
            [
                {"text": "🎫 تیکت‌های باز", "callback_data": "panel:tickets"},
                {"text": "🗂 آرشیو تیکت‌ها", "callback_data": "panel:closed:0"},
            ],
            [
                {"text": "📦 مدیریت نسخه و آپدیت", "callback_data": "panel:release_info"},
                {"text": "📣 پیام همگانی", "callback_data": "panel:broadcast"},
            ],
            [{"text": "⭐ بازخورد کاربران", "callback_data": "panel:feedback"}],
            [{"text": "🔄 تازه‌سازی داشبورد", "callback_data": "panel:refresh"}],
        ]}

    async def send_main_menu(self, chat_id):
        photo_id = await self.env.BOT_STATE.get("menu_photo_file_id")
        caption = (
            "سلام! به Nurseyar خوش آمدی 👋\n"
            "برای ادامه، یکی از گزینه‌های زیر را انتخاب کن."
        )
        keyboard = self.main_inline_keyboard()
        if photo_id:
            await self.telegram("sendPhoto", {
                "chat_id": chat_id,
                "photo": photo_id,
                "caption": caption,
                "reply_markup": keyboard,
            })
        else:
            await self.send_text(chat_id, caption, keyboard)

    async def state_key(self, chat_id):
        return f"mode:{chat_id}"

    async def set_mode(self, chat_id, mode):
        await self.env.BOT_STATE.put(await self.state_key(chat_id), mode)

    async def get_mode(self, chat_id):
        return await self.env.BOT_STATE.get(await self.state_key(chat_id))

    async def clear_mode(self, chat_id):
        await self.env.BOT_STATE.delete(await self.state_key(chat_id))

    async def load_ticket(self, ticket_id):
        raw = await self.env.BOT_STATE.get(f"ticket:{ticket_id}")
        if not raw:
            return None
        try:
            return json.loads(raw)
        except Exception:
            return None

    async def save_ticket(self, ticket_id, ticket):
        await self.env.BOT_STATE.put(
            f"ticket:{ticket_id}", json.dumps(ticket, ensure_ascii=False)
        )

    async def create_ticket(self, chat_id, mode, msg):
        ticket_id = secrets.token_hex(4).upper()
        user = msg.get("from") or {}
        ticket = {
            "id": ticket_id,
            "user_id": str(chat_id),
            "type": "bug" if mode == "bug" else "support",
            "status": "open",
            "username": user.get("username", ""),
            "name": user.get("first_name", ""),
            "messages": [self.ticket_message_record("user", msg=msg)],
        }
        await self.save_ticket(ticket_id, ticket)
        await self.env.BOT_STATE.put(f"user_ticket:{chat_id}", ticket_id)
        # فهرست دائمی همه تیکت‌ها؛ تیکت‌های بسته‌شده نیز در این فهرست می‌مانند.
        raw_all = await self.env.BOT_STATE.get("all_tickets")
        try:
            all_ids = json.loads(raw_all) if raw_all else []
        except Exception:
            all_ids = []
        if ticket_id not in all_ids:
            all_ids.append(ticket_id)
            await self.env.BOT_STATE.put("all_tickets", json.dumps(all_ids))
        return ticket

    def ticket_keyboard(self, ticket_id, status="open"):
        if status == "closed":
            return {"inline_keyboard": [[
                {"text": "🔒 این تیکت بسته شده است", "callback_data": f"ticket:view:{ticket_id}"}
            ], [
                {"text": "🗂 بازگشت به تیکت‌های بسته‌شده", "callback_data": "panel:closed:0"}
            ]]}
        return {"inline_keyboard": [[
            {"text": "💬 پاسخ به تیکت", "callback_data": f"ticket:reply:{ticket_id}"},
            {"text": "✅ بستن تیکت", "callback_data": f"ticket:close:{ticket_id}"},
        ]]}

    def user_ticket_keyboard(self, ticket_id):
        return {"inline_keyboard": [[
            {"text": "💬 پاسخ به همین تیکت", "callback_data": f"ticket:user_reply:{ticket_id}"}
        ]]}

    def ticket_message_record(self, sender, msg=None, text=None):
        msg = msg or {}
        content_type = "text"
        for candidate in ("photo", "document", "video", "voice", "audio", "sticker"):
            if msg.get(candidate):
                content_type = candidate
                break
        body = text if text is not None else (msg.get("text") or msg.get("caption") or "")
        return {
            "from": sender,
            "text": str(body)[:3000],
            "message_id": msg.get("message_id"),
            "date": msg.get("date"),
            "content_type": content_type,
        }

    def ticket_summary(self, ticket):
        messages = ticket.get("messages", [])
        last = messages[-1] if messages else {}
        preview = (last.get("text") or "پیام غیرمتنی").replace("\n", " ")[:42]
        kind = "🐞 باگ" if ticket.get("type") == "bug" else "☎️ پشتیبانی"
        name = ticket.get("name") or "کاربر"
        return f"{kind} · {name} · {len(messages)} پیام\nآخرین پیام: {preview}"

    async def list_tickets(self, chat_id, status="open", offset=0):
        raw = await self.env.BOT_STATE.get("all_tickets")
        try:
            ids = json.loads(raw) if raw else []
        except Exception:
            ids = []
        legacy = await self.env.BOT_STATE.get("open_tickets")
        try:
            legacy_ids = json.loads(legacy) if legacy else []
        except Exception:
            legacy_ids = []
        for tid in legacy_ids:
            if tid not in ids:
                ids.append(tid)
        if ids:
            await self.env.BOT_STATE.put("all_tickets", json.dumps(ids))
        matches = []
        for tid in reversed(ids):
            ticket = await self.load_ticket(tid)
            if ticket and ticket.get("status") == status:
                matches.append((tid, ticket))
        page_size = 10
        page = matches[offset:offset + page_size]
        rows = []
        for tid, ticket in page:
            rows.append([{"text": f"{'🎫' if status == 'open' else '🗂'} {tid} · {ticket.get('name') or 'کاربر'}", "callback_data": f"ticket:view:{tid}"}])
        nav = []
        if offset > 0:
            nav.append({"text": "⬅️ قبلی", "callback_data": f"panel:{'tickets' if status == 'open' else 'closed'}:{max(0, offset-page_size)}"})
        if offset + page_size < len(matches):
            nav.append({"text": "بعدی ➡️", "callback_data": f"panel:{'tickets' if status == 'open' else 'closed'}:{offset+page_size}"})
        if nav:
            rows.append(nav)
        rows.append([{"text": "↩️ بازگشت به پنل", "callback_data": "panel:home"}])
        title = "🎫 تیکت‌های باز" if status == "open" else "🗂 آرشیو تیکت‌های بسته‌شده"
        if not matches:
            await self.send_text(chat_id, f"{title}\n\nموردی برای نمایش وجود ندارد.", self.admin_panel_keyboard())
        else:
            await self.send_text(chat_id, f"{title}\nتعداد: {len(matches)}\nصفحه: {offset // page_size + 1}\n\nبرای مشاهده جزئیات، یک تیکت را انتخاب کن.", {"inline_keyboard": rows})

    async def show_release_details(self, chat_id):
        raw = await self.env.BOT_STATE.get("current_release")
        if not raw:
            keyboard = {"inline_keyboard": [
                [{"text": "⬆️ ثبت اولین نسخه", "callback_data": "panel:release"}],
                [{"text": "↩️ بازگشت به پنل", "callback_data": "panel:home"}],
            ]}
            await self.send_text(chat_id, "📦 هنوز نسخه‌ای برای برنامه ثبت نشده است.\nبرای شروع، اولین فایل APK را ثبت کن.", keyboard)
            return
        try:
            release = json.loads(raw)
        except Exception:
            release = {}
        version = release.get("version", "نامشخص")
        notes = release.get("notes", "توضیحی ثبت نشده است")
        published = release.get("published_at", "تاریخ ثبت نشده")
        file_id = release.get("file_id") or await self.env.BOT_STATE.get("apk_file_id")
        text = (
            "📦 مدیریت نسخه منتشرشده\n\n"
            f"🔖 نسخه: {version}\n"
            f"🗓 تاریخ انتشار: {published}\n\n"
            "📝 تغییرات نسخه:\n"
            f"{notes}\n\n"
            f"📎 فایل APK: {'ثبت شده' if file_id else 'ثبت نشده'}"
        )
        keyboard = {"inline_keyboard": [
            [{"text": "📥 دریافت فایل فعلی", "callback_data": "user:download"}],
            [{"text": "⬆️ انتشار نسخه جدید", "callback_data": "panel:release"}],
            [{"text": "↩️ بازگشت به پنل", "callback_data": "panel:home"}],
        ]}
        await self.send_text(chat_id, text, keyboard)

    async def broadcast_batch(self, text, offset=0, keyboard=None):
        users = await self.get_users()
        sent = 0
        failed = 0
        # Keep each invocation below common Cloudflare Free subrequest limits.
        batch = users[offset:offset + 35]
        for user_id in batch:
            try:
                await self.send_text(int(user_id), text, keyboard)
                sent += 1
            except Exception:
                failed += 1
                logging.exception("Broadcast failed for user %s", user_id)
        next_offset = offset + len(batch)
        return sent, failed, len(users), next_offset

    async def broadcast_progress_message(self, chat_id, title, sent, failed, total, next_offset):
        text = f"{title}\n\n📨 ارسال موفق در این مرحله: {sent}\n⚠️ ناموفق: {failed}\n👥 کل کاربران ثبت‌شده: {total}"
        if next_offset < total:
            text += f"\n\nهنوز {total - next_offset} کاربر باقی مانده‌اند. برای ادامه ارسال بزن:"
            keyboard = {"inline_keyboard": [[{"text": "ادامه ارسال به کاربران باقی‌مانده", "callback_data": "panel:broadcast_next"}]]}
        else:
            text += "\n\n✅ ارسال به همه کاربران ثبت‌شده به پایان رسید."
            keyboard = self.admin_panel_keyboard()
            await self.env.BOT_STATE.delete("pending_broadcast")
        await self.send_text(chat_id, text, keyboard)

    async def get_ticket_counts(self):
        raw = await self.env.BOT_STATE.get("all_tickets")
        try:
            ids = json.loads(raw) if raw else []
        except Exception:
            ids = []
        # سازگاری با تیکت‌های قدیمی که فقط در open_tickets ثبت شده‌اند.
        legacy = await self.env.BOT_STATE.get("open_tickets")
        try:
            old_ids = json.loads(legacy) if legacy else []
        except Exception:
            old_ids = []
        for ticket_id in old_ids:
            if ticket_id not in ids:
                ids.append(ticket_id)
        opened = closed = 0
        for ticket_id in ids:
            ticket = await self.load_ticket(ticket_id)
            if not ticket:
                continue
            if ticket.get("status") == "closed":
                closed += 1
            elif ticket.get("status") == "open":
                opened += 1
        return opened, closed

    async def show_admin_panel(self, chat_id):
        users = await self.get_users()
        open_count, closed_count = await self.get_ticket_counts()
        release_raw = await self.env.BOT_STATE.get("current_release")
        version = "ثبت نشده"
        if release_raw:
            try:
                version = json.loads(release_raw).get("version", "ثبت نشده")
            except Exception:
                version = "ثبت نشده"
        text = (
            "╭━━━━━━━━━━━━━━━━━━━━╮\n"
            "       🩺 NURSEYAR\n"
            "       مرکز مدیریت\n"
            "╰━━━━━━━━━━━━━━━━━━━━╯\n\n"
            "👋 خوش آمدی، مدیر عزیز!\n"
            "از داشبورد زیر برای مدیریت ربات استفاده کن.\n\n"
            "┏━━ 📈 وضعیت سامانه ━━┓\n"
            f"┃ 👥 کاربران ثبت‌شده: {len(users)}\n"
            f"┃ 🎫 تیکت‌های باز: {open_count}\n"
            f"┃ 🗂 تیکت‌های بسته: {closed_count}\n"
            f"┃ 📦 آخرین نسخه: {version}\n"
            "┗━━━━━━━━━━━━━━━━━━┛\n\n"
            "🧭 بخش موردنظر را انتخاب کن:"
        )
        await self.send_text(chat_id, text, self.admin_panel_keyboard())

    async def handle_callback(self, query):
        data = query.get("data", "")
        message = query.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id")
        user_id = (query.get("from") or {}).get("id")
        admin_id = int(self.env.ADMIN_ID)
        # منوها به جای پیام جدید، همان پیام را عوض می‌کنند.
        menu = data.startswith("panel:") or data in ("user:home", "user:help", "user:profile", "user:feedback", "user:bug", "user:support")
        self.edit_target = message if menu and message.get("message_id") else None

        if data.startswith("user:"):
            await self.telegram("answerCallbackQuery", {"callback_query_id": query["id"]})
            if not chat_id:
                return
            await self.register_user(chat_id, query.get("from") or {})
            action = data.split(":", 1)[1]
            if action == "home":
                await self.send_main_menu(chat_id)
            elif action in ("bug", "support"):
                await self.set_mode(chat_id, action)
                prompt = "🐞 لطفاً مشکل را در پیام بعدی توضیح بده." if action == "bug" else "☎️ لطفاً پیام خود را بنویس تا به پشتیبانی ارسال شود."
                await self.send_text(chat_id, prompt + "\nبرای لغو /cancel را بفرست.")
            elif action == "help":
                await self.send_text(
                    chat_id,
                    "📘 راهنمای Nurseyar\n\n"
                    "📥 دریافت فایل: دریافت آخرین نسخه برنامه\n"
                    "🐞 ارسال باگ: ثبت و پیگیری گزارش مشکل\n"
                    "☎️ پشتیبانی: ایجاد تیکت و دریافت پاسخ\n"
                    "👤 پروفایل من: مشاهده اطلاعات حساب\n"
                    "⭐ نظر و پیشنهاد: ثبت امتیاز یا پیشنهاد\n\n"
                    "برای بازگشت، دکمه زیر را بزن.",
                    self.back_to_menu_keyboard(),
                )
            elif action == "profile":
                raw_profile = await self.env.BOT_STATE.get(f"profile:{chat_id}")
                try:
                    profile = json.loads(raw_profile) if raw_profile else {}
                except Exception:
                    profile = {}
                ticket_id = await self.env.BOT_STATE.get(f"user_ticket:{chat_id}")
                ticket_status = "تیکت فعال: " + ticket_id if ticket_id else "تیکت فعال: ندارد"
                release_raw = await self.env.BOT_STATE.get("current_release")
                version = "نامشخص"
                if release_raw:
                    try:
                        version = json.loads(release_raw).get("version", "نامشخص")
                    except Exception:
                        pass
                await self.send_text(
                    chat_id,
                    "👤 پروفایل کاربری Nurseyar\n\n"
                    f"نام: {profile.get('name', 'کاربر')}\n"
                    f"شناسه: {chat_id}\n"
                    f"نام کاربری: @{profile.get('username') or 'ثبت نشده'}\n"
                    f"تاریخ عضویت: {profile.get('joined_at', 'از این نسخه ثبت می‌شود')}\n"
                    f"آخرین فعالیت: {profile.get('last_seen', 'نامشخص')}\n"
                    f"{ticket_status}\n"
                    f"آخرین نسخه Nurseyar: {version}",
                    self.back_to_menu_keyboard(),
                )
            elif action == "feedback":
                await self.send_text(
                    chat_id,
                    "⭐ به Nurseyar چه امتیازی می‌دهی؟",
                    {"inline_keyboard": [[
                        {"text": "⭐ ۱", "callback_data": "feedback:1"},
                        {"text": "⭐ ۲", "callback_data": "feedback:2"},
                        {"text": "⭐ ۳", "callback_data": "feedback:3"},
                        {"text": "⭐ ۴", "callback_data": "feedback:4"},
                        {"text": "⭐ ۵", "callback_data": "feedback:5"},
                    ], [{"text": "💡 فقط ارسال پیشنهاد", "callback_data": "feedback:suggest"}]]},
                )
            elif action == "download":
                file_id = await self.env.BOT_STATE.get("apk_file_id")
                if not file_id:
                    file_id = getattr(self.env, "APK_FILE_ID", "")
                if file_id:
                    release_raw = await self.env.BOT_STATE.get("current_release")
                    caption = "📦 فایل برنامه Nurseyar"
                    if release_raw:
                        try:
                            release = json.loads(release_raw)
                            caption += f"\nنسخه: {release.get('version', 'نامشخص')}"
                        except Exception:
                            pass
                    await self.telegram("sendDocument", {"chat_id": chat_id, "document": file_id, "caption": caption})
                else:
                    await self.send_text(chat_id, "هنوز فایل برنامه توسط مدیر ثبت نشده است.")
            return

        if data.startswith("feedback:"):
            if not chat_id or str(chat_id) != str(user_id):
                return
            value = data.split(":", 1)[1]
            if value == "suggest":
                await self.set_mode(chat_id, "user_suggestion")
                await self.telegram("answerCallbackQuery", {"callback_query_id": query["id"]})
                await self.send_text(chat_id, "💡 پیشنهادت را در پیام بعدی بنویس. برای لغو /cancel را بفرست.")
                return
            if value.isdigit() and 1 <= int(value) <= 5:
                await self.save_feedback(chat_id, rating=int(value))
                await self.telegram("answerCallbackQuery", {"callback_query_id": query["id"], "text": "ممنون از امتیازت! ⭐"})
                await self.send_text(chat_id, "🙏 ممنون که برای بهتر شدن Nurseyar وقت گذاشتی.", self.back_to_menu_keyboard())
                return

        if data == "panel:feedback":
            if user_id != admin_id:
                await self.telegram("answerCallbackQuery", {"callback_query_id": query["id"], "text": "دسترسی مجاز نیست.", "show_alert": True})
                return
            raw_feedback = await self.env.BOT_STATE.get("user_feedback")
            try:
                feedback_items = json.loads(raw_feedback) if raw_feedback else []
            except Exception:
                feedback_items = []
            ratings = [x.get("rating") for x in feedback_items if x.get("rating")]
            average = round(sum(ratings) / len(ratings), 2) if ratings else 0
            suggestions = [x for x in feedback_items if x.get("suggestion")]
            lines = [f"⭐ تعداد امتیازها: {len(ratings)}", f"📊 میانگین امتیاز: {average}/5", f"💡 تعداد پیشنهادها: {len(suggestions)}", "", "آخرین بازخوردها:"]
            for item in feedback_items[-8:][::-1]:
                if item.get("suggestion"):
                    lines.append(f"• {item.get('user_id')}: {item['suggestion'][:180]}")
                elif item.get("rating"):
                    lines.append(f"• {item.get('user_id')}: امتیاز {item['rating']}/5")
            await self.telegram("answerCallbackQuery", {"callback_query_id": query["id"]})
            await self.send_text(chat_id or admin_id, "\n".join(lines), self.admin_panel_keyboard())
            return

        # کاربر می‌تواند از روی پاسخ مدیر، به همان تیکت ادامه دهد.
        if data.startswith("ticket:user_reply:"):
            ticket_id = data.split(":", 2)[2]
            ticket = await self.load_ticket(ticket_id)
            if not ticket or str(ticket.get("user_id")) != str(user_id):
                await self.telegram("answerCallbackQuery", {
                    "callback_query_id": query["id"],
                    "text": "این تیکت متعلق به شما نیست.",
                    "show_alert": True,
                })
                return
            if ticket.get("status") != "open":
                await self.telegram("answerCallbackQuery", {
                    "callback_query_id": query["id"],
                    "text": "این تیکت بسته شده است.",
                    "show_alert": True,
                })
                return
            await self.telegram("answerCallbackQuery", {
                "callback_query_id": query["id"],
                "text": "پاسخ شما به همین تیکت اضافه می‌شود.",
            })
            await self.send_text(
                chat_id,
                f"✍️ پیام بعدی‌ات را بفرست تا به تیکت {ticket_id} اضافه شود.\n"
                "سوابق گفت‌وگو در همین تیکت باقی می‌ماند. برای لغو /cancel را بفرست.",
                self.user_ticket_keyboard(ticket_id),
            )
            return

        if user_id != admin_id:
            await self.telegram("answerCallbackQuery", {
                "callback_query_id": query["id"],
                "text": "شما اجازه استفاده از این بخش را ندارید.",
                "show_alert": True,
            })
            return

        admin_chat_id = chat_id or admin_id
        await self.telegram("answerCallbackQuery", {"callback_query_id": query["id"]})

        if data == "panel:broadcast_next":
            raw = await self.env.BOT_STATE.get("pending_broadcast")
            if not raw:
                await self.send_text(admin_chat_id, "ارسال معوقی برای ادامه وجود ندارد.", self.admin_panel_keyboard())
                return
            pending = json.loads(raw)
            sent, failed, total, next_offset = await self.broadcast_batch(
                pending.get("text", ""), int(pending.get("offset", 0)), pending.get("keyboard")
            )
            pending["offset"] = next_offset
            await self.env.BOT_STATE.put("pending_broadcast", json.dumps(pending, ensure_ascii=False))
            await self.broadcast_progress_message(admin_chat_id, "📣 ادامه ارسال همگانی", sent, failed, total, next_offset)
            return

        if data in ("panel:stats", "panel:refresh"):
            await self.show_admin_panel(admin_chat_id)
            return

        if data == "panel:broadcast":
            await self.set_mode(admin_id, "admin_broadcast")
            await self.send_text(admin_chat_id, "📣 متن پیام همگانی را بفرست.\nاین پیام برای کاربران ثبت‌شده ارسال می‌شود.\nبرای لغو /cancel را بفرست.")
            return

        if data == "panel:release_info":
            await self.show_release_details(admin_chat_id)
            return

        if data == "panel:release":
            await self.send_text(admin_chat_id, "📦 برای ثبت نسخه جدید، فایل APK را به‌صورت Document همین‌جا ارسال کن. سپس شماره نسخه و توضیحات تغییرات را می‌پرسم.")
            return

        if data.startswith("panel:closed:"):
            try:
                offset = max(0, int(data.split(":", 2)[2]))
            except Exception:
                offset = 0
            await self.list_tickets(admin_chat_id, "closed", offset)
            return

        if data == "panel:tickets" or data.startswith("panel:tickets:"):
            try:
                offset = max(0, int(data.split(":", 2)[2])) if data.count(":") > 1 else 0
            except Exception:
                offset = 0
            await self.list_tickets(admin_chat_id, "open", offset)
            return

        if data == "panel:home":
            await self.show_admin_panel(admin_chat_id)
            return

        if data.startswith("ticket:"):
            parts = data.split(":")
            if len(parts) != 3:
                return
            action, ticket_id = parts[1], parts[2]
            ticket = await self.load_ticket(ticket_id)
            if not ticket:
                await self.send_text(admin_chat_id, "این تیکت پیدا نشد.")
                return
            if action == "view":
                history = ticket.get("messages", [])
                history_lines = []
                for item in history[-15:]:
                    sender = "👤 کاربر" if item.get("from") == "user" else "🛠 پشتیبانی"
                    body = item.get("text") or f"[پیام غیرمتنی: {item.get('content_type', 'media')}]"
                    history_lines.append(f"{sender}: {body[:500]}")
                history_text = "\n\n".join(history_lines) if history_lines else "هنوز سابقه‌ای ثبت نشده است."
                await self.send_text(
                    admin_chat_id,
                    f"🎫 تیکت {ticket_id}\nوضعیت: {'باز 🟢' if ticket['status'] == 'open' else 'بسته 🔒'}\nکاربر: {ticket['user_id']}\nنام: {ticket.get('name') or 'ثبت نشده'}\nنوع: {ticket['type']}\nتعداد کل پیام‌ها: {len(history)}\n\n📚 تاریخچه گفت‌وگو (۱۵ پیام آخر):\n\n{history_text}",
                    self.ticket_keyboard(ticket_id, ticket.get("status", "open")),
                )
            elif action == "reply":
                if ticket.get("status") != "open":
                    await self.send_text(admin_chat_id, "این تیکت بسته شده است.")
                    return
                await self.env.BOT_STATE.put("admin_reply_ticket", ticket_id)
                await self.send_text(admin_chat_id, f"✍️ پاسخ تیکت {ticket_id} را بنویس.\nبرای لغو /cancel را بفرست.")
            elif action == "close":
                ticket["status"] = "closed"
                await self.save_ticket(ticket_id, ticket)
                await self.env.BOT_STATE.delete(f"user_ticket:{ticket['user_id']}")
                await self.safe_send(int(ticket["user_id"]), f"✅ تیکت {ticket_id} توسط پشتیبانی بسته شد. اگر سؤال دیگری داری، تیکت جدیدی ثبت کن.")
                await self.send_text(admin_chat_id, f"تیکت {ticket_id} بسته شد.", self.admin_panel_keyboard())
            return

        # سازگاری با دکمه پاسخ قدیمی گزارش‌ها
        if data.startswith("reply:"):
            target = data.split(":", 1)[1]
            await self.env.BOT_STATE.put("admin_reply_target", target)
            await self.send_text(admin_chat_id, f"✍️ پاسخ خود را برای کاربر {target} بنویس. برای لغو /cancel را بفرست.")
            return
        if data.startswith("done:"):
            await self.send_text(admin_chat_id, "✅ گزارش بررسی شد.")
            return

    async def handle_message(self, msg):
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        if not chat_id:
            return
        text = (msg.get("text") or msg.get("caption") or "").strip()
        admin_id = int(self.env.ADMIN_ID)
        is_admin = chat_id == admin_id

        if not is_admin:
            await self.register_user(chat_id, msg.get("from") or {})

        # مدیر می‌تواند عکس منوی تصویری را جایگزین کند.
        if is_admin and msg.get("photo"):
            photo_id = (msg.get("photo") or [])[-1].get("file_id")
            if photo_id:
                await self.env.BOT_STATE.put("menu_photo_file_id", photo_id)
                await self.send_text(chat_id, "✅ تصویر منوی Nurseyar ذخیره شد.")
            return

        # مدیر APK جدید را می‌فرستد؛ سپس فرایند انتشار آغاز می‌شود.
        if is_admin and msg.get("document"):
            document = msg["document"]
            filename = document.get("file_name", "").lower()
            if filename and not filename.endswith(".apk"):
                await self.send_text(chat_id, "⚠️ فایل ارسالی پسوند APK ندارد. لطفاً فایل نصب اندروید را به‌صورت Document بفرست.")
                return
            file_id = document.get("file_id")
            if file_id:
                await self.env.BOT_STATE.put("pending_apk_file_id", file_id)
                await self.set_mode(admin_id, "release_version")
                await self.send_text(chat_id, "✅ فایل دریافت شد.\nحالا شماره نسخه را بفرست؛ مثلاً 1.2.0\nبرای لغو /cancel را بفرست.")
            return

        if is_admin and text == "/panel":
            await self.clear_mode(admin_id)
            await self.show_admin_panel(chat_id)
            return

        if is_admin and text == "/cancel":
            await self.clear_mode(admin_id)
            await self.env.BOT_STATE.delete("admin_reply_target")
            await self.env.BOT_STATE.delete("admin_reply_ticket")
            await self.env.BOT_STATE.delete("pending_apk_file_id")
            await self.send_text(chat_id, "عملیات لغو شد.", self.admin_panel_keyboard())
            return

        # مرحله دریافت شماره نسخه جدید
        if is_admin and await self.get_mode(admin_id) == "release_version":
            if not text:
                await self.send_text(chat_id, "لطفاً شماره نسخه را به‌صورت متن بفرست.")
                return
            await self.env.BOT_STATE.put("pending_release_version", text[:40])
            await self.set_mode(admin_id, "release_notes")
            await self.send_text(chat_id, "📝 حالا توضیحات تغییرات این نسخه را بفرست. اگر توضیحی نداری، یک خط تیره بفرست.")
            return

        # مرحله توضیحات و انتشار نسخه
        if is_admin and await self.get_mode(admin_id) == "release_notes":
            version = await self.env.BOT_STATE.get("pending_release_version") or "نامشخص"
            file_id = await self.env.BOT_STATE.get("pending_apk_file_id")
            if not file_id:
                await self.send_text(chat_id, "فایل APK موقت پیدا نشد. دوباره فایل را ارسال کن.")
                await self.clear_mode(admin_id)
                return
            notes = text if text and text != "-" else "بهبود عملکرد و رفع اشکالات"
            release = {"version": version, "notes": notes, "file_id": file_id, "published_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
            await self.env.BOT_STATE.put("apk_file_id", file_id)
            await self.env.BOT_STATE.put("current_release", json.dumps(release, ensure_ascii=False))
            await self.env.BOT_STATE.delete("pending_apk_file_id")
            await self.env.BOT_STATE.delete("pending_release_version")
            await self.clear_mode(admin_id)
            announcement = f"🚀 نسخه جدید Nurseyar منتشر شد!\n\n📦 نسخه: {version}\n📝 تغییرات:\n{notes}\n\nبرای دریافت آخرین نسخه، دکمه زیر را بزن."
            release_keyboard = {"inline_keyboard": [[{"text": "📥 دریافت نسخه جدید", "callback_data": "user:download"}]]}
            sent, failed, total, next_offset = await self.broadcast_batch(announcement, 0, release_keyboard)
            await self.env.BOT_STATE.put("pending_broadcast", json.dumps({"text": announcement, "offset": next_offset, "keyboard": release_keyboard}, ensure_ascii=False))
            await self.broadcast_progress_message(chat_id, f"✅ نسخه {version} ثبت شد و اطلاع‌رسانی آغاز شد.", sent, failed, total, next_offset)
            return

        # پاسخ مدیر به یک تیکت
        if is_admin:
            ticket_id = await self.env.BOT_STATE.get("admin_reply_ticket")
            if ticket_id and text:
                ticket = await self.load_ticket(ticket_id)
                if ticket and ticket.get("status") == "open":
                    ok = await self.safe_send(
                        int(ticket["user_id"]),
                        f"💬 پاسخ پشتیبانی Nurseyar\n🎫 تیکت: {ticket_id}\n\n{text}",
                        self.user_ticket_keyboard(ticket_id),
                    )
                    if ok:
                        ticket.setdefault("messages", []).append(self.ticket_message_record("admin", text=text))
                        await self.save_ticket(ticket_id, ticket)
                        await self.send_text(chat_id, f"✅ پاسخ تیکت {ticket_id} ارسال شد و به تاریخچه آن اضافه شد.", self.ticket_keyboard(ticket_id))
                    else:
                        await self.send_text(chat_id, "❌ ارسال پاسخ انجام نشد. دوباره تلاش کن.")
                await self.env.BOT_STATE.delete("admin_reply_ticket")
                return

            target = await self.env.BOT_STATE.get("admin_reply_target")
            if target and text:
                ok = await self.safe_send(int(target), "💬 پاسخ پشتیبانی Nurseyar:\n\n" + text)
                await self.send_text(chat_id, "✅ پاسخ ارسال شد." if ok else "❌ ارسال پاسخ انجام نشد.")
                await self.env.BOT_STATE.delete("admin_reply_target")
                return

            if await self.get_mode(admin_id) == "admin_broadcast" and text:
                await self.clear_mode(admin_id)
                announcement = "📣 اطلاعیه Nurseyar\n\n" + text
                sent, failed, total, next_offset = await self.broadcast_batch(announcement)
                await self.env.BOT_STATE.put("pending_broadcast", json.dumps({"text": announcement, "offset": next_offset}, ensure_ascii=False))
                await self.broadcast_progress_message(chat_id, "📣 ارسال پیام همگانی", sent, failed, total, next_offset)
                return

        # لغو حالت کاربر
        if text in ("/cancel", "لغو"):
            await self.clear_mode(chat_id)
            await self.send_main_menu(chat_id)
            return

        if text in ("/start", "شروع"):
            await self.clear_mode(chat_id)
            await self.send_main_menu(chat_id)
            return

        if text == "/panel" and is_admin:
            await self.show_admin_panel(chat_id)
            return

        if not is_admin and await self.get_mode(chat_id) == "user_suggestion":
            if text:
                await self.save_feedback(chat_id, suggestion=text)
                await self.safe_send(admin_id, f"💡 پیشنهاد جدید از کاربر {chat_id}:\n\n{text}")
                await self.send_text(chat_id, "✅ پیشنهادت ثبت شد. ممنون از همراهی‌ات!", self.back_to_menu_keyboard())
            else:
                await self.send_text(chat_id, "لطفاً پیشنهادت را به‌صورت متن ارسال کن.")
            await self.clear_mode(chat_id)
            return

        # دریافت پیام برای تیکت باز؛ ادامه مکالمه به همان تیکت وصل می‌شود.
        if not is_admin:
            active_ticket_id = await self.env.BOT_STATE.get(f"user_ticket:{chat_id}")
            if active_ticket_id:
                ticket = await self.load_ticket(active_ticket_id)
                if ticket and ticket.get("status") == "open":
                    ticket.setdefault("messages", []).append(self.ticket_message_record("user", msg=msg))
                    await self.save_ticket(active_ticket_id, ticket)
                    await self.safe_send(
                        admin_id,
                        f"📩 پیام جدید در تیکت {active_ticket_id}\nکاربر: {chat_id}\n\n{text or '[پیام غیرمتنی؛ پیام اصلی نیز ارسال می‌شود.]'}",
                        self.ticket_keyboard(active_ticket_id),
                    )
                    if msg.get("message_id"):
                        try:
                            await self.telegram("forwardMessage", {
                                "chat_id": admin_id,
                                "from_chat_id": chat_id,
                                "message_id": msg["message_id"],
                            })
                        except Exception:
                            logging.exception("Could not forward ticket attachment/message")
                    await self.send_text(
                        chat_id,
                        f"✅ پیام شما به تاریخچه تیکت {active_ticket_id} اضافه شد. پاسخ پشتیبانی را همین‌جا دریافت می‌کنی.",
                        self.user_ticket_keyboard(active_ticket_id),
                    )
                    return

        mode = await self.get_mode(chat_id)
        if mode in ("bug", "support"):
            ticket = await self.create_ticket(chat_id, mode, msg)
            kind = "گزارش باگ" if mode == "bug" else "درخواست پشتیبانی"
            user_label = ticket.get("name") or "کاربر"
            if ticket.get("username"):
                user_label += " (@" + ticket["username"] + ")"
            admin_text = f"🎫 تیکت جدید {ticket['id']}\nنوع: {kind}\nکاربر: {user_label}\nشناسه: {chat_id}\n\nپیام اولیه کاربر در پیام بعدی ارسال می‌شود."
            await self.send_text(admin_id, admin_text, self.ticket_keyboard(ticket["id"]))
            try:
                await self.telegram("forwardMessage", {"chat_id": admin_id, "from_chat_id": chat_id, "message_id": msg["message_id"]})
                await self.send_text(
                    chat_id,
                    f"✅ تیکت شما ثبت شد.\n🎫 کد پیگیری: {ticket['id']}\nتمام پیام‌ها و پاسخ‌ها در همین تیکت نگهداری می‌شوند.",
                    self.user_ticket_keyboard(ticket["id"]),
                )
                await self.send_main_menu(chat_id)
            except Exception:
                logging.exception("Could not forward ticket message")
                await self.send_text(chat_id, f"تیکت {ticket['id']} ثبت شد، اما ارسال پیام اولیه برای مدیر با خطا روبه‌رو شد.")
            await self.clear_mode(chat_id)
            raw_ids = await self.env.BOT_STATE.get("open_tickets")
            try:
                ids = json.loads(raw_ids) if raw_ids else []
            except Exception:
                ids = []
            if ticket["id"] not in ids:
                ids.append(ticket["id"])
                await self.env.BOT_STATE.put("open_tickets", json.dumps(ids))
            return

        if is_admin:
            await self.send_text(chat_id, "برای باز کردن پنل مدیریت /panel را بزن.\nبرای ثبت نسخه جدید، از پنل اقدام کن. برای جایگزینی تصویر منو، عکس را به‌صورت Photo بفرست.")
        else:
            await self.send_main_menu(chat_id)
