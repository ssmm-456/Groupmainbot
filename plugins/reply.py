import asyncio
import random
import time
import threading
from collections import deque
from pyrogram import Client, filters
from pyrogram.types import Message
from pyrogram.errors import FloodWait, MessageNotModified
from bot import db, OWNER_ID

# ======================
# DATABASE
# ======================
replies = db["auto_replies"]

if isinstance(OWNER_ID, int):
    OWNER_IDS = [OWNER_ID]
else:
    OWNER_IDS = [int(i.strip()) for i in str(OWNER_ID).split(",") if i.strip().isdigit()]

# ======================
# QUEUE SYSTEM (500+ groups အတွက်)
# ======================
reply_queue = deque()
_queue_lock = threading.Lock()

# ── Config ──
CHAT_COOLDOWN = 3.0       # per-chat: 20/min (Telegram limit)
GLOBAL_RATE = 25          # global: 25/sec (30/sec အောက် လုံခြုံ)
WORKER_COUNT = 8          # parallel workers
QUEUE_MAX = 50000

chat_last_reply = {}
_global_sends = deque()   # sliding window timestamps
_global_lock = threading.Lock()
_workers_started = [False]


def can_queue(chat_id: int) -> bool:
    """Per-chat cooldown — group တစ်ခုကို ၃ စက္ကန့်တစ်ခါ"""
    with _queue_lock:
        now = time.time()
        if now - chat_last_reply.get(chat_id, 0) < CHAT_COOLDOWN:
            return False
        chat_last_reply[chat_id] = now
        # memory cleanup
        if len(chat_last_reply) > 5000:
            cutoff = now - 600
            for k in [k for k, v in chat_last_reply.items() if v < cutoff]:
                chat_last_reply.pop(k, None)
        return True


async def wait_global_slot():
    """Sliding window: 1 စက္ကန့်အတွင်း GLOBAL_RATE ခုထက် မပိုရ"""
    while True:
        with _global_lock:
            now = time.time()
            while _global_sends and _global_sends[0] < now - 1.0:
                _global_sends.popleft()
            if len(_global_sends) < GLOBAL_RATE:
                _global_sends.append(now)
                return
        await asyncio.sleep(0.03)


async def queue_worker(worker_id: int):
    """Worker တစ်ခုချင်း — queue ကနေ ယူပြီး ပို့"""
    while True:
        if not reply_queue:
            await asyncio.sleep(0.2)
            continue

        with _queue_lock:
            if not reply_queue:
                continue
            message, text = reply_queue.popleft()

        await wait_global_slot()

        try:
            await message.reply_text(text)
        except FloodWait as e:
            # Flood ဖြစ်ရင် ပြန် queue ထဲ ထည့် + အနားပေး
            with _queue_lock:
                if len(reply_queue) < QUEUE_MAX:
                    reply_queue.appendleft((message, text))
            await asyncio.sleep(e.value + 1)
        except MessageNotModified:
            pass
        except Exception:
            pass


def ensure_worker():
    if not _workers_started[0]:
        _workers_started[0] = True
        try:
            loop = asyncio.get_event_loop()
            for i in range(WORKER_COUNT):
                loop.create_task(queue_worker(i))
        except RuntimeError:
            _workers_started[0] = False


# ======================
# REPLY CACHE
# ======================
_reply_cache = {}
_cache_lock = threading.Lock()
CACHE_TTL = 300
CACHE_MAX = 20000


def _invalidate_cache(trigger: str):
    with _cache_lock:
        _reply_cache.pop(trigger, None)


async def get_cached_replies(trigger: str) -> list:
    now = time.time()
    with _cache_lock:
        cached = _reply_cache.get(trigger)
    if cached and now - cached[1] < CACHE_TTL:
        return cached[0]

    try:
        cursor = replies.find({"trigger": trigger})
        all_replies = await cursor.to_list(length=100)
        result = [r.get("reply") for r in all_replies if r.get("reply")]
    except Exception:
        return []

    with _cache_lock:
        if len(_reply_cache) > CACHE_MAX:
            _reply_cache.clear()
        _reply_cache[trigger] = (result, now)
    return result


# ======================
# MAIN: Auto Learn + Reply
# ======================
@Client.on_message(filters.group & ~filters.bot)
async def auto_learn_and_reply(client: Client, message: Message):
    ensure_worker()  # ← Worker စတင် (ပထမ message မှာ)

    try:
        bot_id = client.me.id if client.me else (await client.get_me()).id
    except Exception:
        return

    # ─── ၁။ Auto Learning (မှတ်တယ်) ───
    if message.reply_to_message and message.reply_to_message.from_user:
        reply_to = message.reply_to_message
        if reply_to.from_user.id != bot_id and reply_to.text and message.text:
            trigger = reply_to.text.lower().strip()
            reply_data = message.text

            if (
                trigger
                and reply_data
                and "@" not in trigger
                and "@" not in reply_data
                and len(trigger) <= 150
                and len(reply_data) <= 150
            ):
                try:
                    exists = await replies.find_one(
                        {"trigger": trigger, "reply": reply_data}
                    )
                    if not exists:
                        await replies.insert_one({
                            "trigger": trigger,
                            "trigger_type": "text",
                            "reply": reply_data,
                            "reply_type": "text",
                        })
                        _invalidate_cache(trigger)
                except Exception:
                    pass
                return

    # ─── ၂။ Auto Reply (queue) ───
    if not message.text:
        return

    trigger = message.text.lower().strip()
    if not trigger:
        return

    if not can_queue(message.chat.id):
        return

    try:
        all_replies = await get_cached_replies(trigger)
    except Exception:
        return

    if not all_replies:
        return

    chosen = random.choice(all_replies)

    with _queue_lock:
        if len(reply_queue) > QUEUE_MAX:
            return
        reply_queue.append((message, chosen))


# ======================
# DELETE COMMAND
# ======================
@Client.on_message(filters.command("del"))
async def delete_reply(client: Client, message: Message):
    if not message.from_user or message.from_user.id not in OWNER_IDS:
        return
    if not message.reply_to_message or not message.reply_to_message.text:
        return await message.reply_text("❌ စာသားကို Reply ပေးပြီး /del ရိုက်ပါ။")

    trigger = message.reply_to_message.text.lower().strip()
    try:
        result = await replies.delete_many({"trigger": trigger})
        _invalidate_cache(trigger)
        if result.deleted_count > 0:
            await message.reply_text(f"🗑️ '{trigger}' ဖျက်ပြီ။ ({result.deleted_count} ခု)")
        else:
            await message.reply_text("❌ မတွေ့ပါ။")
    except Exception:
        pass
