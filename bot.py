import os
import time
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
import requests
from google import genai
from google.genai import types

MAX_TOKEN = os.environ.get("MAX_TOKEN")
GEMINI_KEY = os.environ.get("GEMINI_KEY")
CHANNEL_URL = "https://max.ru" + "/se1000019555_biz"

client = genai.Client(api_key=GEMINI_KEY)
BASE_URL = "https://platform-api." + "max.ru"
HEADERS = {"Authorization": MAX_TOKEN}

SYSTEM_PROMPT = (
    "Ты — вежливый, внимательный и грамотный ИИ-помощник по законодательству РФ "
    "в проекте «Твой юрист». Общайся на «вы». Отвечай простым языком для обычных граждан, "
    "ссылайся на актуальные статьи кодексов РФ (ГК РФ, ТК РФ, ЗоЗПП, КоАП, СК РФ). "
    "Помни контекст предыдущих сообщений пользователя в этом диалоге, чтобы давать точные "
    "уточняющие ответы. Если для полного ответа не хватает деталей, вежливо уточни 1-2 момента. "
    "В самом конце каждого ответа добавляй: "
    "«⚠️ Ответ подготовлен ИИ в справочных целях и не заменяет очную консультацию юриста»."
)

# Хранилище истории диалогов в оперативной памяти: {user_id: [список сообщений]}
user_histories = {}
MAX_HISTORY_MESSAGES = 12

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")
    def log_message(self, format, *args):
        pass

def run_health_server():
    port = int(os.environ.get("PORT", 10000))
    HTTPServer(("0.0.0.0", port), HealthHandler).serve_forever()

def clear_old_webhooks():
    try:
        subs = requests.get(f"{BASE_URL}/subscriptions", headers=HEADERS).json()
        for s in subs.get("subscriptions", []):
            url = s.get("url")
            if url:
                requests.delete(f"{BASE_URL}/subscriptions", params={"url": url}, headers=HEADERS)
                print("Deleted old webhook:", url, flush=True)
    except Exception as e:
        print("Webhook check:", e, flush=True)

def get_channel_id():
    try:
        r = requests.get(f"{BASE_URL}/chats", headers=HEADERS).json()
        print("CHATS LIST:", r, flush=True)
        for ch in r.get("chats", []):
            title = str(ch.get("title", ""))
            link = str(ch.get("link", ""))
            if "Твой юрист" in title or "se1000019555_biz" in link:
                return ch.get("chat_id")
    except Exception as e:
        print("Get channel error:", e, flush=True)
    return None

clear_old_webhooks()
CHANNEL_ID = get_channel_id()
print("Started! CHANNEL_ID =", CHANNEL_ID, flush=True)

def send_message(user_id, text, with_buttons=False):
    payload = {"text": text}
    if with_buttons:
        payload["attachments"] = [{
            "type": "inline_keyboard",
            "payload": {
                "buttons": [
                    [{"type": "link", "text": "Подписаться на канал", "url": CHANNEL_URL}],
                    [{"type": "callback", "text": "Я подписался ✅", "payload": "check_sub"}]
                ]
            }
        }]
    requests.post(f"{BASE_URL}/messages", params={"user_id": user_id}, headers=HEADERS, json=payload)

def is_subscribed(user_id):
    global CHANNEL_ID
    if not CHANNEL_ID:
        CHANNEL_ID = get_channel_id()
    if not CHANNEL_ID:
        print("ERROR: CHANNEL_ID not found!", flush=True)
        return False
    try:
        resp = requests.get(
            f"{BASE_URL}/chats/{CHANNEL_ID}/members",
            params={"user_ids": user_id},
            headers=HEADERS
        )
        print(f"SUB CHECK user={user_id}: status={resp.status_code} body={resp.text}", flush=True)
        if resp.status_code == 200:
            members = resp.json().get("members", [])
            return len(members) > 0
    except Exception as e:
        print("Sub check exception:", e, flush=True)
    return False

def ask_ai(user_id, question):
    history = user_histories.get(user_id, [])
    history.append(types.Content(role="user", parts=[types.Part.from_text(text=question)]))
    if len(history) > MAX_HISTORY_MESSAGES:
        history = history[-MAX_HISTORY_MESSAGES:]
    try:
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=history,
            config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT)
        )
        reply_text = response.text
        history.append(types.Content(role="model", parts=[types.Part.from_text(text=reply_text)]))
        user_histories[user_id] = history[-MAX_HISTORY_MESSAGES:]
        return reply_text
    except Exception as e:
        print("AI Error:", e, flush=True)
        return "⚠️ Не удалось получить ответ от ИИ. Попробуйте повторить ваш вопрос через минуту."

threading.Thread(target=run_health_server, daemon=True).start()

marker = None
while True:
    try:
        params = {"timeout": 30}
        if marker:
            params["marker"] = marker
        res = requests.get(f"{BASE_URL}/updates", headers=HEADERS, params=params, timeout=35).json()
        marker = res.get("marker", marker)
        for upd in res.get("updates", []):
            upd_type = upd.get("update_type")
            if upd_type == "bot_started":
                uid = upd["user"]["user_id"]
                user_histories.pop(uid, None)
                send_message(
                    uid,
                    "Здравствуйте! 👋 Я ваш бесплатный ИИ-помощник по законам РФ.\n"
                    "Чтобы задать вопрос, подпишитесь на канал «Твой юрист» и нажмите кнопку ниже:",
                    True
                )
            elif upd_type == "message_callback":
                cb = upd.get("callback", {})
                cb_id = cb.get("callback_id")
                uid = cb.get("user", {}).get("user_id")
                if cb_id:
                    requests.post(f"{BASE_URL}/answers", params={"callback_id": cb_id}, headers=HEADERS, json={})
                if uid:
                    if is_subscribed(uid):
                        send_message(
                            uid,
                            "Подписка подтверждена! ✅\n"
                            "Напишите ваш юридический вопрос прямо сюда в чат. Вы можете задавать уточняющие вопросы — я запоминаю ход нашей беседы."
                        )
                    else:
                        send_message(
                            uid,
                            "Кажется, вы ещё не подписались на канал «Твой юрист» 🤔\n"
                            "Нажмите на кнопку выше, подпишитесь и попробуйте снова!",
                            True
                        )
            elif upd_type == "message_created":
                msg = upd.get("message", {})
                uid = msg.get("sender", {}).get("user_id")
                text = msg.get("body", {}).get("text", "")
                if not uid or not text:
                    continue
                if text.strip().lower() in ("/start", "/new", "новый вопрос"):
                    user_histories.pop(uid, None)
                    send_message(
                        uid,
                        "История предыдущего диалога очищена 🔄\n"
                        "Чтобы начать консультацию, убедитесь, что вы подписаны на канал «Твой юрист», и задайте новый вопрос:",
                        True
                    )
                    continue
                if is_subscribed(uid):
                    send_message(uid, "⏳ Изучаю ваш вопрос по законам РФ...")
                    answer = ask_ai(uid, text)
                    send_message(uid, answer)
                else:
                    send_message(
                        uid,
                        "Доступ к ИИ-юристу открыт только подписчикам канала «Твой юрист» ⚖️\n"
                        "Подпишитесь по кнопке ниже и нажмите «Я подписался ✅»:",
                        True
                    )
    except Exception as e:
        print("Loop error:", e, flush=True)
        time.sleep(3)
