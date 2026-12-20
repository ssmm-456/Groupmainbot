# Copyright (c) 2026 khithlainhtet
# PANDAMusic / Telegram Bot Plugin

import re
from pyrogram import Client, filters
from pyrogram.types import Message
from pyrogram.enums import ChatMemberStatus


# -------------------------------------------------------------------------
# Anti-Link status သိမ်းဆည်းရန် (memory ထဲမှာ)
# -------------------------------------------------------------------------
ANTILINK_STATUS = {}

# Admin status များ (Pyrogram v2 အလိုက်)
ADMIN_STATUSES = {
    ChatMemberStatus.OWNER,
    ChatMemberStatus.ADMINISTRATOR,
}


# -------------------------------------------------------------------------
# Link ရှိ/မရှိ စစ်ဆေးရန် Helper Function
# -------------------------------------------------------------------------
def has_link(text: str) -> bool:
    if not text:
        return False
    url_pattern = r"(https?://\S+|www\.\S+|t\.me/\S+|telegram\.dog/\S+)"
    return bool(re.search(url_pattern, text))


# -------------------------------------------------------------------------
# /antilink on | off | (status) — Command Handler
# -------------------------------------------------------------------------
@Client.on_message(filters.command(["antilink"]) & filters.group)
async def toggle_antilink(client: Client, message: Message):
    chat_id = message.chat.id

    # Admin/Owner ဟုတ်/မဟုတ် စစ်ဆေးခြင်း
    try:
        user = await client.get_chat_member(chat_id, message.from_user.id)
    except Exception as e:
        return await message.reply_text(f"⚠️ Error: {e}")

    if user.status not in ADMIN_STATUSES:
        return await message.reply_text(
            "❌ ဒီ Command ကို Admin တွေမှသာ အသုံးပြုနိုင်ပါတယ်။"
        )

    # Argument မပါလျှင် လက်ရှိ status ပြရန်
    if len(message.command) < 2:
        current = ANTILINK_STATUS.get(chat_id, False)
        status_text = "ဖွင့်ထားသည် 🟢" if current else "ပိတ်ထားသည် 🔴"
        return await message.reply_text(
            f"ℹ️ လက်ရှိ Anti-Link အခြေအနေ: **{status_text}**\n\n"
            "သုံးစွဲရန်: `/antilink on` သို့မဟုတ် `/antilink off`"
        )

    arg = message.command[1].lower()
    if arg == "on":
        ANTILINK_STATUS[chat_id] = True
        await message.reply_text(
            "✅ ဤဂရုအတွက် **Anti-Link** စနစ်ကို **ဖွင့်လိုက်ပါပြီ**။"
        )
    elif arg == "off":
        ANTILINK_STATUS[chat_id] = False
        await message.reply_text(
            "❌ ဤဂရုအတွက် **Anti-Link** စနစ်ကို **ပိတ်လိုက်ပါပြီ**။"
        )
    else:
        await message.reply_text(
            "⚠️ မှားယွင်းနေပါသည်။ `/antilink on` (သို့) `/antilink off` ဟု ရေးပါ။"
        )


# -------------------------------------------------------------------------
# ဂရုအတွင်း Link များကို စောင့်ကြည့်ဖျက်ခြင်း
# -------------------------------------------------------------------------
@Client.on_message(filters.group & ~filters.service, group=6)
async def check_links(client: Client, message: Message):
    chat_id = message.chat.id

    # Anti-Link ပိတ်ထားလျှင် ဘာမှမလုပ်ပါ
    if not ANTILINK_STATUS.get(chat_id, False):
        return

    # Admin/Owner ဆိုလျှင် ခွင့်ပြုပါ
    if message.from_user:
        try:
            member = await client.get_chat_member(chat_id, message.from_user.id)
            if member.status in ADMIN_STATUSES:
                return
        except Exception:
            pass

    # စစ်ဆေးရန် text/caption ယူခြင်း
    text_to_check = message.text or message.caption or ""

    if has_link(text_to_check):
        try:
            # မူလမက်ဆေ့ချ်ကို ဖျက်ခြင်း
            await message.delete()

            # သတိပေးချက် ပို့ခြင်း
            mention = (
                message.from_user.mention
                if message.from_user
                else "User"
            )
            await message.reply_text(
                f"⚠️ **{mention}**၊ ဤဂရုအတွင်း လင့်ခ် (Links) တင်ခွင့်မပြုပါ။ "
                "ကျေးဇူးပြု၍ လင့်ခ်များ မတင်ပါနဲ့။"
            )
        except Exception as e:
            print(f"Error deleting link message: {e}")
