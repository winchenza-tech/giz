import os
import re
import datetime
import pytz
import asyncio
import json
import random
import io
import html
from collections import OrderedDict, deque
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    ContextTypes, ConversationHandler, MessageHandler, filters,
    PollAnswerHandler, MessageReactionHandler
)
from google import genai
from google.genai import types
from pyrogram import Client
from pyrogram.raw import functions
from pyrogram.raw.functions.phone import CreateGroupCall, LeaveGroupCall, DiscardGroupCall
from pyrogram.raw.functions.channels import GetFullChannel

# ==================== ÇEVRE DEĞİŞKENLERİ & AYARLAR ====================
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
ALLOWED_GROUP_ID = os.getenv("ALLOWED_GROUP_ID")
PYROGRAM_API_ID = os.getenv("PYROGRAM_API_ID")
PYROGRAM_API_HASH = os.getenv("PYROGRAM_API_HASH")
PYROGRAM_SESSION_STRING = os.getenv("PYROGRAM_SESSION_STRING")

if not all([TELEGRAM_TOKEN, GEMINI_API_KEY, ALLOWED_GROUP_ID]):
    raise ValueError("Lütfen Railway Variables kısmına TELEGRAM_TOKEN, GEMINI_API_KEY ve ALLOWED_GROUP_ID ekleyin.")

IMAGE_URL_1 = "https://i.ibb.co/S4yWQrHg/MG-0345.jpg"
IMAGE_URL_2 = "https://i.ibb.co/Y748qgsP/MG-0346.jpg"
SORU_IMAGE_URL = "https://i.ibb.co/5Xcrbv87/MG-0398.jpg"
RULE_IMAGE_URL = "https://i.ibb.co/r2s2dYhb/MG-0987.png"
IMAGE_URL_KIZLARBAKINBI = "https://i.ibb.co/V0MdBHPy/MG-1001.jpg"
IMAGE_URL_ADMIN = "https://i.ibb.co/pBKcW67K/MG-1014.jpg"

GEMINI_MODEL = "gemini-3.5-flash-lite"
gemini_client = genai.Client(api_key=GEMINI_API_KEY)

WAITING_FOR_TIME = 1
WAITING_FOR_IMPORTANCE = 2

ALLOWED_DUYURU_USERS = ["6781642262", "8639720888", "9083009890", "8242824985", "9144612842", "1568435220"]
ALLOWED_KONTROL_USERS = ALLOWED_DUYURU_USERS

DUYURU_GROUP_ID = "-1003297262036"
ADMIN_LOG_GROUP_ID = "-5199865415"
DAILY_REPORT_GROUP_ID = "-1004446419487"
SOURCE_CHANNEL_ID = "-1003613910089"
TARGET_CHANNEL_ID = "-1005756115012"

RULES_SENT_FILE = "rules_sent.json"
KONTROL_FILE = "kontrol_listesi.json"
FILTRE_FILE = "filtreler.json"
REKLAM_FILE = "reklam_listesi.json"
DAILY_STATS_FILE = "gunluk_istatistik.json"

TR_TZ = datetime.timezone(datetime.timedelta(hours=3))
DAILY_STATS_CACHE = {}

RECENT_MESSAGE_AUTHORS = OrderedDict()
MAX_CACHE_SIZE = 2500

# Zenith & Berat Takip Sistemi Hafızası
GROUP_MESSAGE_BUFFERS = {}
PENDING_ZENITH_TRACKERS = []

# ==================== PYROGRAM USERBOT ====================
userbot = None
if PYROGRAM_API_ID and PYROGRAM_API_HASH and PYROGRAM_SESSION_STRING:
    userbot = Client(
        "userbot_session",
        api_id=int(PYROGRAM_API_ID),
        api_hash=PYROGRAM_API_HASH,
        session_string=PYROGRAM_SESSION_STRING,
        in_memory=True
    )

async def start_userbot(app: Application):
    if userbot:
        print("Userbot başlatılıyor...")
        try:
            await userbot.start()
        except Exception as e:
            print(f"❌ Userbot başlatılamadı: {e}")

async def stop_userbot(app: Application):
    if userbot:
        print("Userbot durduruluyor...")
        try:
            if userbot.is_connected:
                await userbot.stop()
        except Exception as e:
            print(f"Userbot kapanırken beklenen bir hata oluştu (yoksayılıyor): {e}")

# ==================== YARDIMCI FONKSİYONLAR ====================
def get_user_mention(user):
    return f"@{user.username}" if user.username else user.first_name

def update_message_cache(message):
    if message and message.from_user:
        RECENT_MESSAGE_AUTHORS[message.message_id] = message.from_user.id
        if len(RECENT_MESSAGE_AUTHORS) > MAX_CACHE_SIZE:
            RECENT_MESSAGE_AUTHORS.popitem(last=False)

async def cache_message_author(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message:
        update_message_cache(update.message)
    if update.edited_message:
        update_message_cache(update.edited_message)

def load_json(file_path, default_val):
    if os.path.exists(file_path):
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default_val

def save_json(file_path, data):
    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def init_default_filters():
    data = load_json(FILTRE_FILE, {})
    updated = False
    if "kızlarbakinbi" not in data:
        data["kızlarbakinbi"] = [{"id": "citpitbot", "display_name": "@citpitbot"}]
        updated = True
        print("Varsayılan 'kızlarbakinbi' filtresi oluşturuldu.")
    if "@admin" not in data:
        data["@admin"] = [{"id": "eskidenyesil", "display_name": "@eskidenyesil"}]
        updated = True
        print("Varsayılan '@admin' filtresi oluşturuldu.")
        
    if updated:
        save_json(FILTRE_FILE, data)

def init_daily_stats():
    global DAILY_STATS_CACHE
    DAILY_STATS_CACHE = load_json(DAILY_STATS_FILE, {})

async def log_to_admin(context: ContextTypes.DEFAULT_TYPE, text: str):
    try:
        await context.bot.send_message(
            chat_id=int(ADMIN_LOG_GROUP_ID),
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=True
        )
    except Exception as e:
        print(f"Admin log gönderilemedi: {e}")

def load_kontrol_listesi():
    return load_json(KONTROL_FILE, {"pairs": [], "next_pair_id": 1})

def get_violation_pair(user1_id, user2_id):
    data = load_kontrol_listesi()
    for pair in data["pairs"]:
        try:
            p1_id = int(pair["user1"]["id"])
            p2_id = int(pair["user2"]["id"])
            u1_id = int(user1_id)
            u2_id = int(user2_id)
            if (u1_id == p1_id and u2_id == p2_id) or (u1_id == p2_id and u2_id == p1_id):
                return pair
        except (ValueError, KeyError, TypeError):
            continue
    return None

async def trigger_userbot_warn(context: ContextTypes.DEFAULT_TYPE, chat_id, message_id, violator_id, p1_name, p2_name, reason, reply=True):
    chat_id_str = str(chat_id)
    link_chat_id = chat_id_str.replace("-100", "")
    msg_link = f"https://t.me/c/{link_chat_id}/{message_id}"
    
    if userbot and userbot.is_connected:
        try:
            warn_text = f"/warn {violator_id} İletişim İhlali: Karşılıklı muhatap olmama kararına uyulmadı.\nSebep: {reason}"
            
            if reply:
                await userbot.send_message(chat_id=int(chat_id), text=warn_text, reply_to_message_id=message_id)
            else:
                await userbot.send_message(chat_id=int(chat_id), text=warn_text)
                
            log_text = (f"⚠️ <b>İhlal Tespit Edildi ve Warn Atıldı!</b> ✅\n"
                        f"👤 Kişiler: {p1_name} ↔ {p2_name}\n"
                        f"📌 Sebep: {reason}\n"
                        f"🆔 Mesaj ID: <code>{message_id}</code>\n"
                        f"🔗 <a href='{msg_link}'>Mesaja Git</a>")
            await log_to_admin(context, log_text)
        except Exception as e:
            log_text = (f"❌ <b>İhlal tespit edildi ama Warn ATILAMADI!</b>\n"
                        f"👤 Kişiler: {p1_name} ↔ {p2_name}\n"
                        f"📌 Sebep: {reason}\n"
                        f"🆔 Mesaj ID: <code>{message_id}</code>\n"
                        f"🔗 <a href='{msg_link}'>Mesaja Git</a>\n"
                        f"⚠️ Hata Kodu: <code>{e}</code>")
            await log_to_admin(context, log_text)
    else:
        log_text = (f"❌ <b>İhlal tespit edildi ancak Userbot BAĞLI DEĞİL!</b>\n"
                    f"👤 Kişiler: {p1_name} ↔ {p2_name}\n"
                    f"🆔 Mesaj ID: <code>{message_id}</code>\n"
                    f"🔗 <a href='{msg_link}'>Mesaja Git</a>")
        await log_to_admin(context, log_text)

# ==================== GÜNLÜK İSTATİSTİK RAPORU ====================
async def daily_stats_tracker(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg or str(msg.chat.id) != str(ALLOWED_GROUP_ID).strip():
        return

    user = msg.from_user
    if not user or user.is_bot:
        return

    has_content = any([
        msg.text, msg.caption, msg.photo, msg.video, msg.voice,
        msg.audio, msg.document, msg.sticker, msg.animation,
        msg.video_note, msg.poll, msg.location, msg.contact, msg.dice
    ])
    if not has_content:
        return

    msg_dt = msg.date.astimezone(TR_TZ) if msg.date else datetime.datetime.now(TR_TZ)
    day_key = msg_dt.strftime("%Y-%m-%d")

    day_data = DAILY_STATS_CACHE.setdefault(day_key, {"total_messages": 0, "users": {}, "hours": {}})
    day_data["total_messages"] += 1

    hours_dict = day_data.setdefault("hours", {})
    hour_key = f"{msg_dt.hour:02d}"
    hours_dict[hour_key] = hours_dict.get(hour_key, 0) + 1

    uid_str = str(user.id)
    full_name = user.first_name or ""
    if user.last_name:
        full_name = f"{full_name} {user.last_name}".strip()
    full_name = full_name.strip() or (f"@{user.username}" if user.username else f"Kullanıcı {uid_str}")

    user_entry = day_data["users"].get(uid_str)
    if user_entry:
        user_entry["count"] += 1
        user_entry["name"] = full_name
        user_entry["username"] = user.username or ""
    else:
        day_data["users"][uid_str] = {
            "name": full_name,
            "username": user.username or "",
            "count": 1
        }

    save_json(DAILY_STATS_FILE, DAILY_STATS_CACHE)

async def send_daily_stats_report(context: ContextTypes.DEFAULT_TYPE):
    now_tr = datetime.datetime.now(TR_TZ)
    yesterday = now_tr - datetime.timedelta(days=1)
    day_key = yesterday.strftime("%Y-%m-%d")
    display_date = yesterday.strftime("%d.%m.%Y")

    day_data = DAILY_STATS_CACHE.get(day_key, {"total_messages": 0, "users": {}, "hours": {}})
    total_messages = day_data.get("total_messages", 0)
    users_dict = day_data.get("users", {})
    hours_dict = day_data.get("hours", {})
    active_users_count = len(users_dict)
    avg_per_user = (total_messages / active_users_count) if active_users_count > 0 else 0.0

    if hours_dict:
        peak_hour_key, peak_hour_count = max(hours_dict.items(), key=lambda item: item[1])
        start_h = int(peak_hour_key)
        end_h = (start_h + 1) % 24
        peak_count_fmt = f"{peak_hour_count:,}".replace(",", ".")
        peak_hour_str = f"{start_h:02d}:00 - {end_h:02d}:00 ({peak_count_fmt} mesaj)"
    else:
        peak_hour_str = "-"

    sorted_users = sorted(
        users_dict.items(),
        key=lambda item: item[1].get("count", 0),
        reverse=True
    )[:15]

    rank_emojis = {1: "👑", 2: "🥈", 3: "🥉"}
    total_fmt = f"{total_messages:,}".replace(",", ".")

    lines = [
        "📊 <b>ES JUSTO GÜNLÜK RAPOR</b>",
        f"📅 <b>Tarih:</b> {display_date}",
        "━━━━━━━━━━━━━━",
        "",
        f"💬 <b>Toplam Mesaj Sayısı:</b> {total_fmt}",
        "",
        "🏆 <b>Günün En Aktif 15 Üyesi</b>",
        ""
    ]

    if sorted_users:
        for rank, (_, info) in enumerate(sorted_users, 1):
            safe_name = html.escape(info.get("name", "Bilinmeyen"))
            username = info.get("username", "")
            uname_part = f" (@{html.escape(username)})" if username else ""
            msg_count_fmt = f"{info.get('count', 0):,}".replace(",", ".")

            if rank in rank_emojis:
                prefix = f"{rank_emojis[rank]} <b>{rank}.</b>"
            else:
                prefix = f"▫️ <b>{rank}.</b>"

            lines.append(f"{prefix} {safe_name}{uname_part} — <b>{msg_count_fmt}</b>")
    else:
        lines.append("<i>Bu gün içerisinde gruba mesaj gönderilmedi.</i>")

    lines.extend([
        "",
        "━━━━━━━━━━━━━━",
        "📈 <b>Genel Özet</b>",
        f"👥 <b>Aktif Kullanıcı Sayısı:</b> {active_users_count} kişi",
        f"📊 <b>Kişi Başı Ortalama Mesaj:</b> {avg_per_user:.2f} mesaj",
        f"⏰ <b>En Yoğun Saat:</b> {peak_hour_str}",
        "━━━━━━━━━━━━━━",
        "—ZenTech—"
    ])

    report_text = "\n".join(lines)

    try:
        await context.bot.send_message(
            chat_id=int(DAILY_REPORT_GROUP_ID),
            text=report_text,
            parse_mode="HTML",
            disable_web_page_preview=True
        )
    except Exception as e:
        print(f"Günlük rapor gönderilemedi: {e}")

    cutoff_key = (now_tr - datetime.timedelta(days=10)).strftime("%Y-%m-%d")
    old_keys = [k for k in list(DAILY_STATS_CACHE.keys()) if k < cutoff_key]
    if old_keys:
        for k in old_keys:
            DAILY_STATS_CACHE.pop(k, None)
        save_json(DAILY_STATS_FILE, DAILY_STATS_CACHE)

async def send_weekly_stats_report(context: ContextTypes.DEFAULT_TYPE):
    now_tr = datetime.datetime.now(TR_TZ)
    end_day = now_tr - datetime.timedelta(days=1)
    start_day = now_tr - datetime.timedelta(days=7)
    display_range = f"{start_day.strftime('%d.%m.%Y')} - {end_day.strftime('%d.%m.%Y')}"

    total_messages = 0
    weekly_users = {}

    for i in range(7, 0, -1):
        day_key = (now_tr - datetime.timedelta(days=i)).strftime("%Y-%m-%d")
        day_data = DAILY_STATS_CACHE.get(day_key)
        if not day_data:
            continue
        total_messages += day_data.get("total_messages", 0)
        for uid_str, info in day_data.get("users", {}).items():
            if uid_str in weekly_users:
                weekly_users[uid_str]["count"] += info.get("count", 0)
                weekly_users[uid_str]["name"] = info.get("name", weekly_users[uid_str]["name"])
                weekly_users[uid_str]["username"] = info.get("username", weekly_users[uid_str]["username"])
            else:
                weekly_users[uid_str] = {
                    "name": info.get("name", "Bilinmeyen"),
                    "username": info.get("username", ""),
                    "count": info.get("count", 0)
                }

    active_users_count = len(weekly_users)
    avg_per_user = (total_messages / active_users_count) if active_users_count > 0 else 0.0

    sorted_users = sorted(
        weekly_users.items(),
        key=lambda item: item[1].get("count", 0),
        reverse=True
    )[:15]

    rank_emojis = {1: "👑", 2: "🥈", 3: "🥉"}
    total_fmt = f"{total_messages:,}".replace(",", ".")

    lines = [
        "📊 <b>ES JUSTO HAFTALIK RAPOR</b>",
        f"📅 <b>Tarih:</b> {display_range}",
        "━━━━━━━━━━━━━━",
        "",
        f"💬 <b>Toplam Mesaj Sayısı:</b> {total_fmt}",
        "",
        "🏆 <b>Haftanın En Aktif 15 Üyesi</b>",
        ""
    ]

    if sorted_users:
        for rank, (_, info) in enumerate(sorted_users, 1):
            safe_name = html.escape(info.get("name", "Bilinmeyen"))
            username = info.get("username", "")
            uname_part = f" (@{html.escape(username)})" if username else ""
            msg_count_fmt = f"{info.get('count', 0):,}".replace(",", ".")

            if rank in rank_emojis:
                prefix = f"{rank_emojis[rank]} <b>{rank}.</b>"
            else:
                prefix = f"▫️ <b>{rank}.</b>"

            lines.append(f"{prefix} {safe_name}{uname_part} — <b>{msg_count_fmt}</b>")
    else:
        lines.append("<i>Bu hafta içerisinde gruba mesaj gönderilmedi.</i>")

    lines.extend([
        "",
        "━━━━━━━━━━━━━━",
        "📈 <b>Genel Özet</b>",
        f"👥 <b>Aktif Kullanıcı Sayısı:</b> {active_users_count} kişi",
        f"📊 <b>Kişi Başı Ortalama Mesaj:</b> {avg_per_user:.2f} mesaj",
        "━━━━━━━━━━━━━━",
        "—ZenTech—"
    ])

    report_text = "\n".join(lines)

    try:
        await context.bot.send_message(
            chat_id=int(DAILY_REPORT_GROUP_ID),
            text=report_text,
            parse_mode="HTML",
            disable_web_page_preview=True
        )
    except Exception as e:
        print(f"Haftalık rapor gönderilemedi: {e}")

# ==================== KURALLAR ====================
RULES = [
    "📌Kişisel verilerin ifşası uyarılmaksızın ban sebebidir.",
    "📌Şahısa küfür yasaktır. Onun haricinde küfür serbesttir. Karşılıklı atışmalarda küfür kullanımında her iki taraf da uyarılacaktır.",
    "📌Tartışma yaşadığınız kişiye sizinle muhatap olmamasını söyledikten sonra chatte ya da seste laf atması ve herhangi bir gönderinizi yanıtlaması ve mesajınıza emoji bırakması yasaktır. İhlali durumunda şikayet gerekmeksizin kuralı ihlal eden kişi yönetici olsa dahi uyarı yapılır.",
    "📌Gruba yeni katılan üyelerle henüz gerekli samimiyet oluşmadan; isimleri, kullanıcı adları (nick), profil fotoğrafları veya yaşları gibi kişisel unsurlar üzerinden mizah yapılması, rapor edilmesine gerek duyulmaksızın doğrudan uyarı sebebidir. Bu kural yöneticiler dahil tüm üyeler için istisnasız geçerlidir.",
    "📌Yöneticilere bildirmek istediğiniz bir mesajı alıntılayarak /Report ya da @admin komutunu yazabilirsiniz. Gereksiz kullananlar uyarılacaktır.",
    "📌İftira, milli ve kutsal değerlere hakaret yasaktır. Sohbet akışını bozacak şekilde kişisel tartışmaları devam ettirmek yasaktır.",
    "📌Herhangi bir terör örgütünü, illegal oluşumu vs. övmek uyarılmaksızın ban sebebidir.",
    "📌Pornografik ve ileri şiddet içeren görsel içerikler kesinlikle yasaktır.",
    "📌Çıkmadan önce geçerli bir neden belirtmeksizin gruptan ayrılan üyeler 15 günden önce gruba tekrar dahil olamazlar.",
    "📌Grup üyesi olmayan yanınızdaki arkadaşlarınızın grup seslisindeki sohbete katılması yasaktır.",
    "📌Başka grubun reklamını yapmak ve reklam olabilecek şekilde başka grupla ilgili konuşmak ban sebebidir.",
]

async def post_random_rule(context: ContextTypes.DEFAULT_TYPE):
    tz = pytz.timezone("Europe/Istanbul")
    now = datetime.datetime.now(tz)
    if not (now.hour >= 8 or now.hour < 1):
        return
    
    today_str = now.strftime("%Y-%m-%d")
    data = load_json(RULES_SENT_FILE, {"date": today_str, "sent": []})
    
    if data.get("date") != today_str:
        data = {"date": today_str, "sent": []}
        
    sent = set(data.get("sent", []))
    available = [i for i in range(len(RULES)) if i not in sent]
    
    if not available:
        return
        
    idx = random.choice(available)
    await context.bot.send_photo(chat_id=ALLOWED_GROUP_ID, photo=RULE_IMAGE_URL, caption=RULES[idx])
    
    sent.add(idx)
    data["sent"] = list(sent)
    save_json(RULES_SENT_FILE, data)

# ==================== FİLTRE ÖZELLİĞİ ====================
async def filtreekle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    args = context.args
    if len(args) < 2:
        await update.message.reply_text("Kullanım: /filtreekle kelime @tayyip @ozgur ... ")
        return
    
    kelime = args[0].lower()
    user_args = args[1:]
    
    if not userbot or not userbot.is_connected:
        await update.message.reply_text("❌ Userbot bağlı değil. @eskidenyesil .")
        return
    
    members = []
    for u_arg in user_args:
        try:
            if str(u_arg).lstrip("-").isdigit():
                u = await userbot.get_users(int(u_arg))
            else:
                u = await userbot.get_users(u_arg)
            
            display = u.first_name or ""
            if u.last_name:
                display += " " + u.last_name
            if u.username:
                display += f" (@{u.username})"
            members.append({"id": u.id, "display_name": display.strip() or str(u.id)})
        except Exception as e:
            await update.message.reply_text(f"❌ '{u_arg}' id alamadım :( {e}")
            return
    
    data = load_json(FILTRE_FILE, {})
    data[kelime] = members
    save_json(FILTRE_FILE, data)
    
    names_str = ", ".join([m["display_name"] for m in members])
    await update.message.reply_text(
        f" Filtre eklendi.\n"
        f"'{kelime}' yazıldığında etiketlenecekler:\n{names_str}"
    )

async def filtresil(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    if not context.args:
        await update.message.reply_text("Kullanım: /filtresil kelime [@kisi]")
        return
    
    kelime = context.args[0].lower()
    data = load_json(FILTRE_FILE, {})
    
    if kelime not in data:
        await update.message.reply_text(f"❌ '{kelime}' kelimesine ait filtre yok ki ne yazdığına dikkat et.")
        return
    
    if len(context.args) == 1:
        del data[kelime]
        save_json(FILTRE_FILE, data)
        await update.message.reply_text(f"✅ '{kelime}' filtresi tamamen silindi. Canıma değsin")
        return
    
    target = context.args[1].lower()
    
    if target in ["all", "hepsi", "temizle"]:
        del data[kelime]
        save_json(FILTRE_FILE, data)
        await update.message.reply_text(f"✅ '{kelime}' filtresi  temizlendi.")
        return
    
    if not isinstance(data[kelime], list):
        await update.message.reply_text("Gizem sen misin? Bu filtre eski formatta. Önce /filtresil ile tamamen silip yeniden ekle bakalım.")
        return
    
    if not userbot or not userbot.is_connected:
        await update.message.reply_text("❌ Userbot bağlı değil.")
        return
    
    try:
        target_user = await userbot.get_users(context.args[1])
        target_id = int(target_user.id)
    except Exception:
        await update.message.reply_text(f"❌ '{context.args[1]}' kullanıcısı bulunamadı.")
        return
    
    original_len = len(data[kelime])
    data[kelime] = [item for item in data[kelime] if int(item.get("id", 0)) != target_id]
    
    if len(data[kelime]) < original_len:
        if not data[kelime]:
            del data[kelime]
        save_json(FILTRE_FILE, data)
        await update.message.reply_text(f"✅ '{context.args[1]}' '{kelime}' filtresinden kaldırıldı.")
    else:
        await update.message.reply_text("Kullanıcı bu filtrede yok.")

async def filtreliste(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = load_json(FILTRE_FILE, {})
    if not data:
        await update.message.reply_text("Aktif filtre yok ki.")
        return
    
    text = "📝 Aktif Filtreler (Numaralı Liste):\n\n"
    for k, v in data.items():
        if isinstance(v, list):
            text += f"🔹 {k}\n"
            for idx, m in enumerate(v, 1):
                text += f" {idx}. {m.get('display_name', 'İsimsiz')} (ID: {m.get('id')})\n"
            text += "\n"
        else:
            text += f"🔹 {k} → {v}\n\n"
    
    text += "_Kişi silmek için:_ `/filtrekisisil kelime numara`"
    await update.message.reply_text(text, parse_mode="Markdown")

async def filtrekisiekle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    
    kelime = None
    target_user = None
    
    if update.message.reply_to_message and update.message.reply_to_message.from_user:
        target_user = update.message.reply_to_message.from_user
        if context.args:
            kelime = context.args[0].lower()
        else:
            await update.message.reply_text("Kullanım (reply ile): /filtrekisiekle kelime")
            return
    else:
        if len(context.args) < 2:
            await update.message.reply_text("Kullanım: /filtrekisiekle kelime @kisi veya bir mesaja reply atıp /filtrekisiekle kelime yazabilirsin.")
            return
        kelime = context.args[0].lower()
    
    data = load_json(FILTRE_FILE, {})
    
    if kelime not in data:
        await update.message.reply_text(f"❌ '{kelime}' diye bir filtre bulunamadı. Önce /filtreekle ile oluştur bakalım.")
        return
    
    if not isinstance(data[kelime], list):
        await update.message.reply_text("⚠️ Bu filtre eski formatta. Silip yeniden oluşturun.")
        return
    
    if not userbot or not userbot.is_connected:
        await update.message.reply_text("❌ Userbot bağlı değil.Acil zenithara haber ver")
        return
    
    try:
        if target_user:
            u = target_user
        else:
            if str(context.args[1]).lstrip("-").isdigit():
                u = await userbot.get_users(int(context.args[1]))
            else:
                u = await userbot.get_users(context.args[1])
        
        display = u.first_name or ""
        if u.last_name:
            display += " " + u.last_name
        if u.username:
            display += f" (@{u.username})"
        
        if any(int(m.get("id", 0)) == u.id for m in data[kelime]):
            await update.message.reply_text("Bu kullanıcı zaten bu filtrede kayıtlı.")
            return
        
        data[kelime].append({"id": u.id, "display_name": display.strip() or str(u.id)})
        save_json(FILTRE_FILE, data)
        await update.message.reply_text(f"✅ {display.strip()} başarıyla '{kelime}' filtresine eklendi. (ID: {u.id})")
    except Exception as e:
        await update.message.reply_text(f"❌ Kullanıcıyı ekleyemedim :( {e}")

async def filtrekisisil(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    if len(context.args) < 2:
        await update.message.reply_text("Kullanım: /filtrekisisil kelime numara\nÖrnek: /filtrekisisil kural 2")
        return
    
    kelime = context.args[0].lower()
    try:
        num = int(context.args[1])
    except ValueError:
        await update.message.reply_text("❌ Numara geçerli bir sayı olmalı daha dikkatli ol allah aşkına.")
        return
    
    data = load_json(FILTRE_FILE, {})
    if kelime not in data or not isinstance(data[kelime], list):
        await update.message.reply_text("❌ Filtre bulunamadı veya eski formatta pfff.")
        return
    
    members = data[kelime]
    if num < 1 or num > len(members):
        await update.message.reply_text(f"❌ Geçersiz numara. 1 ile {len(members)} arasında olmalı.")
        return
    
    removed = members.pop(num - 1)
    if not members:
        del data[kelime]
    else:
        data[kelime] = members
    
    save_json(FILTRE_FILE, data)
    await update.message.reply_text(f"✅ {removed.get('display_name', 'Kişi')} filtreden kaldırıldı.")

async def filtre_dinleyici(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    if str(update.message.chat.id) != ALLOWED_GROUP_ID:
        return
    
    text = update.message.text.lower()
    data = load_json(FILTRE_FILE, {})
    
    for kelime, val in data.items():
        if kelime.startswith("@"):
            match = re.search(r'(?:^|\s)' + re.escape(kelime) + r'(?:\s|$|[.,!?])', text)
        else:
            match = re.search(r'\b' + re.escape(kelime) + r'\b', text)
            
        if match:
            if isinstance(val, list):
                mentions = []
                for member in val:
                    uid = member.get("id")
                    dname = member.get("display_name", str(uid))
                    if str(uid).lstrip("-").isdigit():
                        mentions.append(f'<a href="tg://user?id={uid}">{dname}</a>')
                    else:
                        mentions.append(f'{dname}')
                
                mention_text = " ".join(mentions)
                
                if kelime == "kızlarbakınbi" or kelime == "kızlarbakinbi":
                    try:
                        await update.message.reply_photo(
                            photo=IMAGE_URL_KIZLARBAKINBI,
                            caption=f"\n{mention_text}",
                            parse_mode="HTML"
                        )
                    except Exception as e:
                        print(f"Kızlarbakinbi görseli gönderilemeditühhh: {e}")
                        await update.message.reply_text(mention_text, parse_mode="HTML")
                elif kelime == "@admin":
                    try:
                        await update.message.reply_photo(
                            photo=IMAGE_URL_ADMIN,
                            caption=f"\n{mention_text}",
                            parse_mode="HTML"
                        )
                    except Exception as e:
                        print(f"@admin görseli gönderilemedi: {e}")
                        await update.message.reply_text(mention_text, parse_mode="HTML")
                else:
                    try:
                        await update.message.reply_text(mention_text, parse_mode="HTML")
                    except Exception:
                        fallback = " ".join([m.get("display_name", "") for m in val])
                        await update.message.reply_text(fallback)
            else:
                await update.message.reply_text(val)
            break

# ==================== KONTROL (İLETİŞİM YASAĞI) ====================
MUHATAP_REGEX = re.compile(r'(?i)\b(benimle muhatap olma|muhatap olma|muhatap olmayalım)\b(?!ma)')

async def muhatap_olma_anket(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.chat.id) != ALLOWED_GROUP_ID or not update.message.reply_to_message:
        return
    if update.message.from_user.is_bot:
        return
    
    text = update.message.text or update.message.caption or ""
    if text.startswith("/"):
        return
    if not MUHATAP_REGEX.search(text):
        return
    
    sender = update.message.from_user
    target = update.message.reply_to_message.from_user
    
    if not sender or not target or sender.id == target.id:
        return
    if get_violation_pair(sender.id, target.id):
        return
    
    active_polls = context.bot_data.get("active_polls", set())
    pair_key = tuple(sorted([sender.id, target.id]))
    if pair_key in active_polls:
        return
    
    poll = await context.bot.send_poll(
        chat_id=update.message.chat_id,
        question="Bu kişinin seninle muhatap olmasını istemediğini belirtiyorsun. Aynı şekilde sen de bu kişiye cevap, laf ve hatta emoji dahi atmayacaksın. Kabul ediyor musun?",
        options=["✅ Evet, kabul ediyorum", "❌ Hayır"],
        is_anonymous=False,
        reply_to_message_id=update.message.message_id
    )
    
    active_polls.add(pair_key)
    context.bot_data["active_polls"] = active_polls
    context.bot_data[f"muhatap_poll_{poll.poll.id}"] = {
        "chat_id": update.message.chat_id,
        "sender_id": sender.id,
        "target_id": target.id,
        "sender_name": get_user_mention(sender),
        "target_name": get_user_mention(target),
        "pair_key": pair_key
    }

async def muhatap_poll_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    poll_answer = update.poll_answer
    poll_id = poll_answer.poll_id
    poll_data = context.bot_data.get(f"muhatap_poll_{poll_id}")
    
    if not poll_data:
        return
    
    if "active_polls" in context.bot_data:
        context.bot_data["active_polls"].discard(poll_data["pair_key"])
    
    if poll_answer.user.id != poll_data["sender_id"]:
        return
    
    if poll_answer.option_ids[0] == 0:
        data = load_kontrol_listesi()
        
        if not get_violation_pair(poll_data["sender_id"], poll_data["target_id"]):
            new_pair = {
                "pair_id": data["next_pair_id"],
                "user1": {"id": poll_data["sender_id"], "name": poll_data["sender_name"]},
                "user2": {"id": poll_data["target_id"], "name": poll_data["target_name"]}
            }
            data["pairs"].append(new_pair)
            data["next_pair_id"] += 1
            save_json(KONTROL_FILE, data)
            
            await context.bot.send_message(
                chat_id=poll_data["chat_id"],
                text=f"✅ İletişim yasağı otomatik eklendi!\n{poll_data['sender_name']} ↔ {poll_data['target_name']}\nArtık birbirinize reply veya emoji atamazsınız."
            )
            await log_to_admin(context, f"✅ <b>Yeni İletişim Yasağı, takipteyim. </b>\n{poll_data['sender_name']} ↔ {poll_data['target_name']}")
    
    del context.bot_data[f"muhatap_poll_{poll_id}"]


async def combined_poll_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Hem muhatap hem duyuru poll cevaplarını tek handler'da işle (sırayla kontrol et)"""
    poll_answer = update.poll_answer
    poll_id = poll_answer.poll_id

    # 1) Muhatap (iletişim yasağı) poll'u mu?
    muhatap_data = context.bot_data.get(f"muhatap_poll_{poll_id}")
    if muhatap_data:
        await muhatap_poll_answer(update, context)
        return

    # 2) Duyuru poll'u mu?
    duyuru_data = context.bot_data.get(f"duyuru_poll_{poll_id}")
    if duyuru_data:
        await duyuru_poll_answer(update, context)
        return

async def kontrolet(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    
    users_to_add = []

    if update.message.reply_to_message and update.message.reply_to_message.from_user:
        users_to_add.append(update.message.reply_to_message.from_user)

    if update.message.entities:
        for ent in update.message.entities:
            if ent.type == "text_mention":
                users_to_add.append(ent.user)
            elif ent.type == "mention":
                uname = update.message.text[ent.offset:ent.offset+ent.length]
                users_to_add.append(uname)
    
    if len(users_to_add) < 2:
        await update.message.reply_text("Kullanım: /kontrolet @kisi1 @kisi2\nVeya bir mesaja reply atıp /kontrolet @kisi1 yazabilirsin.")
        return

    u1 = None
    u2 = None

    try:
        u1_raw = users_to_add[0]
        if hasattr(u1_raw, 'id'):
            u1 = u1_raw
        else:
            u1 = await userbot.get_users(u1_raw)
            
        u2_raw = users_to_add[1]
        if hasattr(u2_raw, 'id'):
            u2 = u2_raw
        else:
            u2 = await userbot.get_users(u2_raw)
    except Exception as e:
        await update.message.reply_text(f"Kullanıcıları ekleyemedim @eskidenyesil bir bak bakalım: {e}")
        return
    
    try:
        data = load_kontrol_listesi()
        if get_violation_pair(u1.id, u2.id):
            await update.message.reply_text("Bu iki kullanıcı zaten listede.")
            return
        
        new_pair = {
            "pair_id": data["next_pair_id"],
            "user1": {"id": u1.id, "name": get_user_mention(u1)},
            "user2": {"id": u2.id, "name": get_user_mention(u2)}
        }
        data["pairs"].append(new_pair)
        data["next_pair_id"] += 1
        save_json(KONTROL_FILE, data)
        
        await update.message.reply_text(f"✅ Liste güncellendi. {get_user_mention(u1)} ↔ {get_user_mention(u2)} artık birbirleriyle muhatap olamazlar.")
        await log_to_admin(context, f"✅ <b>Yeni İletişim Yasağı (Yönetici komutu ile):</b>\n{get_user_mention(u1)} ↔ {get_user_mention(u2)}")
    except Exception as e:
        await update.message.reply_text(f"Hata: {e}")

async def kontrolliste(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    data = load_kontrol_listesi()
    pairs = data.get("pairs", [])
    if not pairs:
        await update.message.reply_text("Kontrol listesi şu an boş.")
        return

    lines = ["🚫 <b>Muhatap Olmama Listesi (ID Tabanlı)</b>\n"]
    for p in pairs:
        u1_name = html.escape(str(p.get("user1", {}).get("name", "Bilinmeyen")))
        u1_id = html.escape(str(p.get("user1", {}).get("id", "?")))
        u2_name = html.escape(str(p.get("user2", {}).get("name", "Bilinmeyen")))
        u2_id = html.escape(str(p.get("user2", {}).get("id", "?")))
        pid = p.get("pair_id", "?")
        lines.append(f"ID: <code>{pid}</code> | {u1_name} (ID: <code>{u1_id}</code>) ↔ {u2_name} (ID: <code>{u2_id}</code>)")

    chunk = ""
    for line in lines:
        if len(chunk) + len(line) + 1 > 4000:
            await update.message.reply_text(chunk, parse_mode="HTML")
            chunk = line + "\n"
        else:
            chunk += line + "\n"
    if chunk:
        await update.message.reply_text(chunk, parse_mode="HTML")

async def kontrolsil(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    
    if not context.args:
        await update.message.reply_text("Kullanım: /kontrolsil 2")
        return
    
    try:
        pair_id = int(context.args[0])
    except ValueError:
        return await update.message.reply_text(" geçerli bir ID gir.")
    
    data = load_kontrol_listesi()
    original_len = len(data["pairs"])
    data["pairs"] = [p for p in data["pairs"] if p["pair_id"] != pair_id]
    
    if len(data["pairs"]) < original_len:
        save_json(KONTROL_FILE, data)
        await update.message.reply_text(f"✅ {pair_id} ID'li kural başarıyla silindi.Barıştılar galiba.")
        await log_to_admin(context, f"🗑️ <b>İletişim Yasağı Kaldırıldı:</b> ID {pair_id}")
    else:
        await update.message.reply_text("Belirtilen ID bulunamadı.")

async def kontrol_ihlal_kontrol(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg or not msg.reply_to_message:
        return
    
    sender = msg.from_user
    target = msg.reply_to_message.from_user
    if not sender or not target:
        return
    
    pair = get_violation_pair(sender.id, target.id)
    if pair:
        await trigger_userbot_warn(
            context,
            msg.chat_id,
            msg.message_id,
            sender.id,
            pair["user1"]["name"],
            pair["user2"]["name"],
            "Yasaklı olduğu mesaja Yanıt (Reply) attı.",
            reply=True
        )

async def kontrol_reaction(update: Update, context: ContextTypes.DEFAULT_TYPE):
    reaction = update.message_reaction
    if not reaction:
        return
    
    actor_id = reaction.user.id if reaction.user else None
    if not actor_id:
        return
    
    msg_id = reaction.message_id
    author_id = RECENT_MESSAGE_AUTHORS.get(msg_id)
    
    if not author_id and userbot and userbot.is_connected:
        try:
            m = await userbot.get_messages(reaction.chat.id, msg_id)
            if m and m.from_user:
                author_id = m.from_user.id
                RECENT_MESSAGE_AUTHORS[msg_id] = author_id
        except Exception:
            pass

    if not author_id or actor_id == author_id:
        return
    
    pair = get_violation_pair(actor_id, author_id)
    if pair:
        await trigger_userbot_warn(
            context,
            reaction.chat.id,
            msg_id,
            actor_id,
            pair["user1"]["name"],
            pair["user2"]["name"],
            "Yasaklı olduğu mesaja Tepki bıraktı. Bastım uyarıyı.",
            reply=False
        )

# ==================== MENTION İHLAL KONTROLÜ ====================
async def kontrol_mention_check(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg or (not msg.text and not msg.caption):
        return
    if str(msg.chat.id) != ALLOWED_GROUP_ID:
        return
    
    sender = msg.from_user
    if not sender:
        return
    sender_id = sender.id
    
    data = load_kontrol_listesi()
    forbidden_ids = set()
    for pair in data.get("pairs", []):
        try:
            p1 = int(pair["user1"]["id"])
            p2 = int(pair["user2"]["id"])
            if p1 == sender_id:
                forbidden_ids.add(p2)
            elif p2 == sender_id:
                forbidden_ids.add(p1)
        except (KeyError, ValueError, TypeError):
            continue
    
    if not forbidden_ids:
        return
    
    mentions_dict = {}
    if msg.text:
        mentions_dict = msg.parse_entities(["mention", "text_mention"])
    if msg.caption:
        mentions_dict.update(msg.parse_caption_entities(["mention", "text_mention"]))
        
    mentioned_ids = set()
    
    for ent, text in mentions_dict.items():
        if ent.type == "text_mention" and getattr(ent, "user", None):
            mentioned_ids.add(ent.user.id)
        elif ent.type == "mention":
            try:
                uname = text.lstrip("@")
                if uname and userbot and userbot.is_connected:
                    u = await userbot.get_users(uname)
                    if u and u.id:
                        mentioned_ids.add(u.id)
            except Exception:
                pass
    
    for fid in forbidden_ids:
        if fid in mentioned_ids:
            pair = get_violation_pair(sender_id, fid)
            if pair:
                await trigger_userbot_warn(
                    context,
                    msg.chat_id,
                    msg.message_id,
                    sender_id,
                    pair["user1"]["name"],
                    pair["user2"]["name"],
                    "Yasaklı olduğu kişiyi mesajında etiketledi. Bastım uyarıyı.",
                    reply=True
                )
                return

# ==================== ZENITHAR & BERAT GİZLİ TAKİP SİSTEMİ ====================
def extract_message_content(msg):
    """Mesajın metnini veya medya türünü çıkarır."""
    text = msg.text or msg.caption or ""
    if not text:
        if msg.sticker:
            text = f"[Çıkartma: {msg.sticker.emoji or ''}]"
        elif msg.photo:
            text = "[Fotoğraf]"
        elif msg.video:
            text = "[Video]"
        elif msg.voice:
            text = "[Sesli Mesaj]"
        elif msg.audio:
            text = "[Ses Dosyası]"
        elif msg.document:
            text = "[Dosya]"
        elif msg.animation:
            text = "[GIF]"
    return text

def contains_tracked_variant(text: str) -> bool:
    """Metinde 'zenit', 'zenith', 'zenithar', 'berat' veya bunlarla başlayan/ek alan kelimeler olup olmadığını kontrol eder."""
    if not text:
        return False
    normalized = text.replace("İ", "i").replace("I", "ı").lower()
    return bool(re.search(r'\b(zenit|berat)', normalized))

async def send_zenith_report(bot, tracker):
    if tracker.get("sent"):
        return
    tracker["sent"] = True
    
    if tracker in PENDING_ZENITH_TRACKERS:
        PENDING_ZENITH_TRACKERS.remove(tracker)
        
    job = tracker.get("job")
    if job:
        try:
            job.schedule_removal()
        except Exception:
            pass

    target_user = 1568435220
    before_msgs = tracker["before"]
    trigger_msg = tracker["trigger"]
    after_msgs = tracker["after"]

    lines = ["🔍 Takip Edilen Kelime (Zenith / Berat) Tespit Edildi!\n"]

    lines.append(f"🔼 Önceki {len(before_msgs)} Mesaj:")
    if before_msgs:
        for m in before_msgs:
            lines.append(f"👤 {m['sender']}: {m['text']}")
    else:
        lines.append("(Önceki mesaj yok)")

    lines.append("\n🎯 Tetikleyici Mesaj:")
    lines.append(f"👤 {trigger_msg['sender']}: {trigger_msg['text']}")

    lines.append(f"\n🔽 Sonraki {len(after_msgs)} Mesaj:")
    if after_msgs:
        for m in after_msgs:
            lines.append(f"👤 {m['sender']}: {m['text']}")
    else:
        lines.append("(Sonraki mesaj yok)")

    report_text = "\n".join(lines)

    if len(report_text) > 4000:
        report_text = report_text[:4000] + "\n\n...(Metin çok uzun olduğu için kırpıldı)"

    try:
        await bot.send_message(
            chat_id=target_user,
            text=report_text
        )
    except Exception as e:
        print(f"Zenith/Berat raporlama hatası: {e}")

async def zenith_timeout_job(context: ContextTypes.DEFAULT_TYPE):
    tracker = context.job.data
    await send_zenith_report(context.bot, tracker)

async def zenith_dinleyici(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg or not msg.chat:
        return
        
    if msg.chat.type not in ["group", "supergroup"]:
        return

    text_content = extract_message_content(msg)
    if not text_content:
        return

    chat_id = msg.chat.id
    sender_name = msg.from_user.first_name if msg.from_user else (msg.sender_chat.title if msg.sender_chat else "Bilinmeyen")
    
    msg_entry = {
        "id": msg.message_id,
        "sender": sender_name,
        "text": text_content
    }

    if chat_id not in GROUP_MESSAGE_BUFFERS:
        GROUP_MESSAGE_BUFFERS[chat_id] = deque(maxlen=5)

    for tracker in list(PENDING_ZENITH_TRACKERS):
        if tracker["chat_id"] == chat_id and not tracker["sent"]:
            tracker["after"].append(msg_entry)
            if len(tracker["after"]) >= 5:
                await send_zenith_report(context.bot, tracker)

    raw_text = msg.text or msg.caption or ""
    if contains_tracked_variant(raw_text):
        before_msgs = list(GROUP_MESSAGE_BUFFERS[chat_id])
        
        tracker = {
            "chat_id": chat_id,
            "before": before_msgs,
            "trigger": msg_entry,
            "after": [],
            "sent": False,
            "job": None
        }
        PENDING_ZENITH_TRACKERS.append(tracker)
        
        if context.job_queue:
            job = context.job_queue.run_once(
                zenith_timeout_job,
                when=60,
                data=tracker,
                name=f"zenith_{chat_id}_{msg.message_id}"
            )
            tracker["job"] = job

    GROUP_MESSAGE_BUFFERS[chat_id].append(msg_entry)

# ==================== YEDEK / YÜKLE ====================
async def kontrolyedekle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    data = load_kontrol_listesi()
    json_bytes = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    bio = io.BytesIO(json_bytes)
    bio.name = "kontrol_listesi_yedek.json"
    await update.message.reply_document(
        document=bio,
        filename="kontrol_listesi_yedek.json",
        caption="✅ Kontrol listesi yedeği alındı.\nGüncellemeden sonra bu dosyayı reply + /kontrolyukle ile geri yükleyebilirsin. Yapamam deme yaparsın Gizem."
    )

async def kontrolyukle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("Kullanım: Yedek JSON dosyasına veya ```json bloğuna reply atıp /kontrolyukle yaz.")
        return
    
    replied = update.message.reply_to_message
    json_text = None
    
    if replied.document:
        try:
            file = await context.bot.get_file(replied.document.file_id)
            content = await file.download_as_bytearray()
            json_text = content.decode("utf-8")
        except Exception as e:
            await update.message.reply_text(f"❌ Dosya indirilemedi: {e}")
            return
    elif replied.text:
        txt = replied.text.strip()
        if "```json" in txt:
            parts = txt.split("```json", 1)
            if len(parts) > 1:
                json_text = parts[1].split("```", 1)[0].strip()
        elif "```" in txt:
            parts = txt.split("```", 1)
            if len(parts) > 1:
                json_text = parts[1].split("```", 1)[0].strip()
        else:
            json_text = txt
    else:
        await update.message.reply_text("Reply edilen mesajda kayıt bloğu bulunamadım :(")
        return
    
    if not json_text:
        await update.message.reply_text("JSON içeriği çıkarılamadı.")
        return
    
    try:
        new_data = json.loads(json_text)
        if not isinstance(new_data, dict) or "pairs" not in new_data or "next_pair_id" not in new_data:
            await update.message.reply_text("❌ Geçersiz kontrol listesi formatı.")
            return
        save_json(KONTROL_FILE, new_data)
        await update.message.reply_text(f"✅ Kontrol listesi başarıyla yüklendi! Aferin ({len(new_data.get('pairs', []))} çift)")
        await log_to_admin(context, "📥 <b>Kontrol listesi manuel yedekten geri yüklendi. Aferin. </b>")
    except json.JSONDecodeError as e:
        await update.message.reply_text(f"❌ JSON hatası: {e}")
    except Exception as e:
        await update.message.reply_text(f"Hata oluştu: {e}")

async def filtreyedekle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    data = load_json(FILTRE_FILE, {})
    json_bytes = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    bio = io.BytesIO(json_bytes)
    bio.name = "filtreler_yedek.json"
    await update.message.reply_document(
        document=bio,
        filename="filtreler_yedek.json",
        caption="✅ Filtreler yedeği alındı.\nGüncellemeden sonra bu dosyayı reply + /filtreyukle ile geri yükleyebilirsin. Yapamam deme yapabilirsin."
    )

async def filtreyukle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("Kullanım: Kayıt bloğuna reply atıp /filtreyukle yaz.")
        return
    
    replied = update.message.reply_to_message
    json_text = None
    
    if replied.document:
        try:
            file = await context.bot.get_file(replied.document.file_id)
            content = await file.download_as_bytearray()
            json_text = content.decode("utf-8")
        except Exception as e:
            await update.message.reply_text(f"❌ Dosya indirilemedi: {e}")
            return
    elif replied.text:
        txt = replied.text.strip()
        if "```json" in txt:
            parts = txt.split("```json", 1)
            if len(parts) > 1:
                json_text = parts[1].split("```", 1)[0].strip()
        elif "```" in txt:
            parts = txt.split("```", 1)
            if len(parts) > 1:
                json_text = parts[1].split("```", 1)[0].strip()
        else:
            json_text = txt
    else:
        await update.message.reply_text("Reply edilen mesajda JSON bulunamadı.")
        return
    
    if not json_text:
        await update.message.reply_text("JSON içeriği çıkarılamadı.Zenithara danış")
        return
    
    try:
        new_data = json.loads(json_text)
        if not isinstance(new_data, dict):
            await update.message.reply_text("❌ Filtre verisi dict (sözlük) formatında olmalı.")
            return
        save_json(FILTRE_FILE, new_data)
        await update.message.reply_text(f"✅ Filtreler başarıyla yüklendi! Good girl. ({len(new_data)} filtre)")
        await log_to_admin(context, "📥 <b>Filtre listesi manuel yedekten geri yüklendi.</b>")
    except json.JSONDecodeError as e:
        await update.message.reply_text(f"❌ JSON hatası: {e}")
    except Exception as e:
        await update.message.reply_text(f"Hata oluştu: {e}")

# ==================== /SORU ====================
async def soru(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    if update.message.chat.type == "private" or str(update.message.chat.id) != str(ALLOWED_GROUP_ID).strip():
        return
    
    text = update.message.text or update.message.caption or ""
    question_text = re.sub(r'(?i)^/soru(?:@\w+)?\s*', '', text).strip()
    
    if not question_text and update.message.reply_to_message:
        question_text = (update.message.reply_to_message.text or update.message.reply_to_message.caption or "").strip()
    
    photo_obj = None
    if update.message.photo:
        photo_obj = update.message.photo[-1]
    elif update.message.reply_to_message and update.message.reply_to_message.photo:
        photo_obj = update.message.reply_to_message.photo[-1]
    
    image_data = None
    if photo_obj:
        try:
            file = await context.bot.get_file(photo_obj.file_id)
            image_bytes = bytes(await file.download_as_bytearray())
            image_data = types.Part.from_bytes(data=image_bytes, mime_type='image/jpeg')
        except Exception as e:
            print(f"/soru fotoğraf indirme hatası: {e}")
            await update.message.reply_text("Fotoğrafı işleyemedim, tekrar dener misin?")
            return
    
    if not question_text and not image_data:
        try:
            await update.message.reply_photo(photo=SORU_IMAGE_URL, caption="Bir soru girsene.")
        except Exception:
            await update.message.reply_text("Bir soru girsene.")
        return
    
    user_id = str(update.message.from_user.id) if update.message.from_user else ""
    dynamic_instruction = "Kullanıcının sorusunu maksimum 75 kelime ile cevapla. Samimi ol, kalın yazmaya çalışma tüm yazılar aynı fontta olacak."
    if user_id == "8639720888":
        dynamic_instruction += " Kullanıcıya 'ablam' diye hitap et."
    
    status_msg = await update.message.reply_text("☕ Gizem düşünüyor...")
    
    try:
        contents = []
        if question_text:
            contents.append(question_text)
        elif image_data:
            contents.append("Bu görseli incele ve açıkla.")
        if image_data:
            contents.append(image_data)
        
        last_error = None
        response = None
        for model_name in [GEMINI_MODEL, "gemini-2.5-flash-lite"]:
            try:
                response = await asyncio.to_thread(
                    gemini_client.models.generate_content,
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=dynamic_instruction
                    )
                )
                break
            except Exception as model_err:
                last_error = model_err
                print(f"/soru {model_name} hatası: {model_err}")

        if response is None:
            raise last_error or RuntimeError("Gemini yanıt döndürmedi.")
        
        try:
            await status_msg.delete()
        except Exception:
            pass
        
        answer_text = ""
        try:
            answer_text = (response.text or "").strip()
        except Exception:
            if getattr(response, "candidates", None):
                parts = getattr(response.candidates[0].content, "parts", None) or []
                answer_text = "\n".join(
                    p.text for p in parts if getattr(p, "text", None)
                ).strip()

        if answer_text:
            if len(answer_text) <= 1024:
                try:
                    await update.message.reply_photo(photo=SORU_IMAGE_URL, caption=answer_text)
                except Exception as photo_err:
                    print(f"/soru fotoğraf gönderim hatası (metin olarak gönderiliyor): {photo_err}")
                    await update.message.reply_text(answer_text)
            else:
                await update.message.reply_text(answer_text[:4096])
        else:
            await update.message.reply_text("Cevap bulamadım ya.")
    except Exception as e:
        print(f"/soru Gemini hatası: {e}")
        try:
            await status_msg.delete()
        except Exception:
            pass
        await log_to_admin(context, f"❌ <b>/soru Hatası:</b>\n<code>{html.escape(str(e))}</code>")
        await update.message.reply_text("Şu an cevap veremiyorum, birazdan tekrar dene.")

# ==================== DUYURU (GÜÇLENDİRİLMİŞ) ====================
async def duyuru_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.chat.type != "private":
        return
    if str(update.message.from_user.id) not in ALLOWED_DUYURU_USERS:
        await update.message.reply_text("Yetkiniz yok.")
        return
    
    text = update.message.text or update.message.caption or ""
    duyuru_text = re.sub(r'^/duyuru\s*', '', text, flags=re.IGNORECASE).strip()
    
    if not duyuru_text:
        await update.message.reply_text("Duyuru metnini yaz.")
        return
    
    context.user_data["duyuru_text"] = duyuru_text
    
    message = await update.message.reply_poll(
        question="Duyuru nasıl paylaşılsın?",
        options=["📢 Bildirimli Sabitle", "📌 Bildirimsiz Sabitle"],
        is_anonymous=False,
    )
    context.bot_data[f"duyuru_poll_{message.poll.id}"] = {
        "chat_id": update.message.chat_id,
        "duyuru_text": duyuru_text,
    }

async def duyuru_poll_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    poll_answer = update.poll_answer
    poll_id = poll_answer.poll_id
    poll_data = context.bot_data.get(f"duyuru_poll_{poll_id}")
    
    if not poll_data:
        return
    
    selected = poll_answer.option_ids[0]
    duyuru_text = poll_data["duyuru_text"]
    
    try:
        msg = await context.bot.send_message(
            chat_id=int(DUYURU_GROUP_ID),
            text=duyuru_text,
            disable_notification=(selected == 1)
        )
        # Pin
        await context.bot.pin_chat_message(
            chat_id=int(DUYURU_GROUP_ID),
            message_id=msg.message_id,
            disable_notification=(selected == 1)
        )
        await context.bot.send_message(
            chat_id=poll_data["chat_id"],
            text="✅ Duyuru gruba gönderildi ve sabitlendi."
        )
    except Exception as e:
        try:
            await context.bot.send_message(
                chat_id=poll_data["chat_id"],
                text=f"❌ Duyuru hatası:\n<code>{e}</code>\n\nBotun grupta 'Mesajları sabitleme' yetkisi olduğundan emin ol.",
                parse_mode="HTML"
            )
        except:
            pass
        print(f"Duyuru hatası: {e}")
    
    del context.bot_data[f"duyuru_poll_{poll_id}"]

# ==================== HATIRLATMA ====================
async def hatirlat_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.chat.type != "private":
        return ConversationHandler.END
    
    chat_id = update.message.chat_id
    active_reminders = 0
    if context.job_queue:
        for job in context.job_queue.jobs():
            if job.name and f"_{chat_id}_" in job.name:
                active_reminders += 1
    
    if active_reminders >= 3:
        await update.message.reply_text("Şu anda aktif 3 hatırlatıcın var.")
        return ConversationHandler.END
    
    args = context.args
    if not args:
        await update.message.reply_text("Örnek: /hatirlat toplantı 15:40")
        return ConversationHandler.END
    
    possible_time = args[-1]
    if re.match(r"^([0-1]?[0-9]|2[0-3]):[0-5][0-9]$", possible_time):
        time_text = possible_time
        reminder_text = " ".join(args[:-1])
        context.user_data["reminder_text"] = reminder_text
        context.user_data["reminder_time"] = time_text
        
        keyboard = [
            [InlineKeyboardButton("Çok Önemli", callback_data="imp_high")],
            [InlineKeyboardButton("Normal", callback_data="imp_normal")]
        ]
        await update.message.reply_text(f"Saat {time_text} için önem?", reply_markup=InlineKeyboardMarkup(keyboard))
        return WAITING_FOR_IMPORTANCE
    else:
        context.user_data["reminder_text"] = " ".join(args)
        await update.message.reply_text("Saati SS:DD formatında gir:")
        return WAITING_FOR_TIME

async def receive_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    time_text = update.message.text.strip()
    if not re.match(r"^([0-1]?[0-9]|2[0-3]):[0-5][0-9]$", time_text):
        await update.message.reply_text("Hatalı format. SS:DD gir.")
        return WAITING_FOR_TIME
    
    context.user_data["reminder_time"] = time_text
    keyboard = [
        [InlineKeyboardButton("Çok Önemli", callback_data="imp_high")],
        [InlineKeyboardButton("Normal", callback_data="imp_normal")]
    ]
    await update.message.reply_text("Önem derecesi?", reply_markup=InlineKeyboardMarkup(keyboard))
    return WAITING_FOR_IMPORTANCE

async def receive_importance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    importance = "high" if query.data == "imp_high" else "normal"
    reminder_text = context.user_data.get("reminder_text")
    time_text = context.user_data.get("reminder_time")
    chat_id = query.message.chat_id
    
    final_text = f"{reminder_text} ({time_text})"
    
    tz = pytz.timezone("Europe/Istanbul")
    now = datetime.datetime.now(tz)
    hour, minute = map(int, time_text.split(":"))
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    
    if target < now:
        target += datetime.timedelta(days=1)
    
    delay = (target - now).total_seconds()
    job_data = {"chat_id": chat_id, "text": final_text, "count": 0}
    job_id = f"rem_{chat_id}_{target.timestamp()}"
    
    if importance == "high":
        context.job_queue.run_repeating(send_high_importance_alert, interval=120, first=delay, data=job_data, name=f"high_{job_id}")
    else:
        context.job_queue.run_repeating(send_normal_importance_alert, interval=300, first=delay, data=job_data, name=f"normal_{job_id}")
    
    await query.edit_message_text(f"Hatırlatıcı kuruldu! Saat {time_text}")
    return ConversationHandler.END

async def send_high_importance_alert(context: ContextTypes.DEFAULT_TYPE):
    job = context.job
    data = job.data
    if data["count"] >= 5:
        job.schedule_removal()
        return
    data["count"] += 1
    keyboard = [[InlineKeyboardButton("Okudum", callback_data=f"read_{job.name}")]]
    await context.bot.send_message(chat_id=data["chat_id"], text=f"Hatırlatma: {data['text']}", reply_markup=InlineKeyboardMarkup(keyboard))

async def send_normal_importance_alert(context: ContextTypes.DEFAULT_TYPE):
    job = context.job
    data = job.data
    if data["count"] >= 4:
        job.schedule_removal()
        return
    data["count"] += 1
    keyboard = [[InlineKeyboardButton("Okudum", callback_data=f"read_{job.name}")]]
    await context.bot.send_message(chat_id=data["chat_id"], text=f"Hatırlatma: {data['text']}", reply_markup=InlineKeyboardMarkup(keyboard))

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data.startswith("read_"):
        job_name = query.data.split("read_", 1)[1]
        for job in context.job_queue.get_jobs_by_name(job_name):
            job.schedule_removal()
        await query.edit_message_text("Tamamlandı.")

async def cancel_all(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.message.chat_id
    removed = 0
    for job in context.job_queue.jobs():
        if job.name and f"_{chat_id}_" in job.name:
            job.schedule_removal()
            removed += 1
    await update.message.reply_text(f"{removed} hatırlatıcı silindi." if removed else "Aktif hatırlatıcı yok.")

# ==================== ANTI SPAM ====================
async def anti_spam_octopus(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    user = update.message.from_user
    if not user:
        return
        
    text = update.message.text or update.message.caption or ""
    
    if user.username and user.username.lower() == "octopusgame_bot":
        if re.search(r'(?i)(t\.me|telegram\.me|katıl|aramıza)', text):
            try:
                await update.message.delete()
            except:
                pass
        return

    reklam_data = load_json(REKLAM_FILE, [])
    if str(user.id) in reklam_data:
        if re.search(r'(?i)(http[s]?://|t\.me|telegram\.me|katıl|aramıza|reklam)', text):
            try:
                await update.message.delete()
            except:
                pass

async def send_guide(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Bot aktif ve çalışıyor.")

# ==================== YÖNETİCİ KOMUTLARI ====================
async def gizhelp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    if update.message.chat.type != "private":
        return
        
    help_text = """
🛠 YÖNETİCİ KILAVUZU

Filtre İşlemleri:
- Yeni filtre eklemek için `/filtreekle kelime @kullanici` yaz.
- Filtreyi silmek için `/filtresil kelime` yaz.
- Filtreye kişi eklemek için mesaja yanıt verip `/filtrekisiekle kelime` yaz.
- Filtreden kişi silmek için `/filtrekisisil kelime numara` yaz.

İletişim Yasağı (Kontrol):
- Yasak eklemek için `/kontrolet @kisi1 @kisi2` yaz.
- Yasak silmek için `/kontrolsil numara` yaz.

Reklam Engelleme:
- Yeni bir botu/kişiyi retklam engellemek için ana grupta onun mesajına yanıt verip `/reklamengelle` yaz veya botun içinde `/reklamengelle ID` yaz.
- Engellenenleri görmek için `/reklamliste` yaz.
- Listeden çıkarmak için `/reklamcikar numara` yaz.

Grup Yönetimi:
- Gruba uyarı, ban veya mute atmak için botun özel mesajında `/warn ID sebep`, `/ban ID sebep` veya `/mute ID sebep` yaz. (Ana grupta çalışmaz, sessiz kalır).
- Gruptaki son 20 mesajı ID'leriyle görmek için botun özel mesajında `/son` yaz.
- Herkesi tek mesajda etiketlemek için ana gruba `@all` yaz.
"""
    await update.message.reply_text(help_text, parse_mode="Markdown")

async def admin_group_actions(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    if update.message.chat.type != "private":
        return
        
    command = update.message.text.split()[0].lower()
    args = context.args
    if len(args) < 1:
        await update.message.reply_text(f"Kullanım: {command} [telegram_id] [açıklama]")
        return
        
    target_id = args[0]
    reason = " ".join(args[1:])
    
    if not userbot or not userbot.is_connected:
        await update.message.reply_text("❌ Userbot bağlı değil.")
        return
        
    try:
        action_text = f"{command} {target_id} {reason}".strip()
        await userbot.send_message(chat_id=int(ALLOWED_GROUP_ID), text=action_text)
        await update.message.reply_text(f"✅ Userbot üzerinden ana gruba {command} mesajı gönderildi.")
    except Exception as e:
        await update.message.reply_text(f"❌ Gönderilemedi: {e}")

async def son_mesajlar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    if update.message.chat.type != "private":
        return
        
    if not userbot or not userbot.is_connected:
        await update.message.reply_text("❌ Userbot bağlı değil.")
        return
        
    status_msg = await update.message.reply_text("🔄 Son 20 mesaj getiriliyor...")
    try:
        authors = []
        async for msg in userbot.get_chat_history(int(ALLOWED_GROUP_ID), limit=20):
            if msg.from_user:
                name = msg.from_user.first_name or ""
                if msg.from_user.last_name:
                    name += f" {msg.from_user.last_name}"
                authors.append(f"👤 {name.strip()} (ID: <code>{msg.from_user.id}</code>)")
        
        if authors:
            authors.reverse()
            text = "📜 <b>Ana Gruptaki Son 20 Mesajın Sahipleri:</b>\n\n" + "\n".join(authors)
            await status_msg.edit_text(text, parse_mode="HTML")
        else:
            await status_msg.edit_text("Mesaj bulunamadı.")
    except Exception as e:
        await status_msg.edit_text(f"❌ Hata oluştu: {e}")

async def reklamengelle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    
    target_id = None
    if update.message.reply_to_message and update.message.reply_to_message.from_user:
        target_id = update.message.reply_to_message.from_user.id
    elif context.args:
        target_id = context.args[0]
    
    if not target_id:
        await update.message.reply_text("Reklamcının mesajına reply at veya ID'sini yaz.")
        return
        
    data = load_json(REKLAM_FILE, [])
    if str(target_id) not in data:
        data.append(str(target_id))
        save_json(REKLAM_FILE, data)
        await update.message.reply_text(f"✅ {target_id} ID'li kullanıcı reklam kara listesine eklendi.")
    else:
        await update.message.reply_text("Bu zaten listede.")

async def reklamliste(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    data = load_json(REKLAM_FILE, [])
    if not data:
        await update.message.reply_text("Reklam listesi boş.")
        return
    
    text = "🚫 **Reklamcı Listesi:**\n\n"
    for idx, user_id in enumerate(data, 1):
        text += f"{idx}. <code>{user_id}</code>\n"
    await update.message.reply_text(text, parse_mode="HTML")

async def reklamcikar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    if not context.args:
        await update.message.reply_text("Listeden çıkarmak için sıra numarası yaz. Örn: /reklamcikar 1")
        return
    
    try:
        num = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Numara gir.")
        return
        
    data = load_json(REKLAM_FILE, [])
    if num < 1 or num > len(data):
        await update.message.reply_text("Geçersiz numara.")
        return
        
    removed = data.pop(num - 1)
    save_json(REKLAM_FILE, data)
    await update.message.reply_text(f"✅ {removed} listeden çıkarıldı.")

async def tag_all(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    if str(update.message.chat.id) != ALLOWED_GROUP_ID:
        return
    if str(update.message.from_user.id) not in ALLOWED_KONTROL_USERS:
        return
    
    text = update.message.text.strip().lower()
    if text != "@all":
        return
        
    if not userbot or not userbot.is_connected:
        await update.message.reply_text("❌ Userbot bağlı değil.")
        return

    status_msg = await update.message.reply_text("🔄 Üyeler toplanıyor...")
    try:
        members = []
        async for member in userbot.get_chat_members(int(ALLOWED_GROUP_ID)):
            if not member.user.is_bot and not member.user.is_deleted:
                name = member.user.first_name or "Üye"
                uid = member.user.id
                members.append(f'<a href="tg://user?id={uid}">{name}</a>')
        
        if not members:
            await status_msg.edit_text("Kimseyi bulamadım.")
            return
        
        chunks = [members[i:i + 5] for i in range(0, len(members), 5)]
        await status_msg.edit_text("⏳ Etiketleme başlıyor...")
        
        for chunk in chunks:
            mention_text = " ".join(chunk)
            try:
                await status_msg.edit_text(f"🔔 {mention_text}", parse_mode="HTML")
                await asyncio.sleep(5.5)
            except Exception as e:
                print(f"Edit hatası: {e}")
        
        await status_msg.edit_text("✅ Etiketleme tamamlandı.")
    except Exception as e:
        await status_msg.edit_text(f"❌ Hata: {e}")

async def channel_forwarder(update: Update, context: ContextTypes.DEFAULT_TYPE):
    post = update.channel_post
    if not post:
        return
    chat_id_str = str(post.chat.id)
    if chat_id_str != str(SOURCE_CHANNEL_ID) and "3613910089" not in chat_id_str:
        return

    target_chat_id = int(TARGET_CHANNEL_ID)
    try:
        if post.text:
            await context.bot.send_message(
                chat_id=target_chat_id,
                text=post.text,
                entities=post.entities
            )
        elif post.photo:
            try:
                await context.bot.send_photo(
                    chat_id=target_chat_id,
                    photo=post.photo[-1].file_id,
                    caption=post.caption,
                    caption_entities=post.caption_entities
                )
            except Exception:
                file = await context.bot.get_file(post.photo[-1].file_id)
                data = io.BytesIO(await file.download_as_bytearray())
                data.name = "photo.jpg"
                await context.bot.send_photo(
                    chat_id=target_chat_id,
                    photo=data,
                    caption=post.caption,
                    caption_entities=post.caption_entities
                )
        elif post.video:
            try:
                await context.bot.send_video(
                    chat_id=target_chat_id,
                    video=post.video.file_id,
                    caption=post.caption,
                    caption_entities=post.caption_entities
                )
            except Exception:
                file = await context.bot.get_file(post.video.file_id)
                data = io.BytesIO(await file.download_as_bytearray())
                data.name = post.video.file_name or "video.mp4"
                await context.bot.send_video(
                    chat_id=target_chat_id,
                    video=data,
                    caption=post.caption,
                    caption_entities=post.caption_entities
                )
        elif post.animation:
            try:
                await context.bot.send_animation(
                    chat_id=target_chat_id,
                    animation=post.animation.file_id,
                    caption=post.caption,
                    caption_entities=post.caption_entities
                )
            except Exception:
                file = await context.bot.get_file(post.animation.file_id)
                data = io.BytesIO(await file.download_as_bytearray())
                data.name = post.animation.file_name or "animation.mp4"
                await context.bot.send_animation(
                    chat_id=target_chat_id,
                    animation=data,
                    caption=post.caption,
                    caption_entities=post.caption_entities
                )
        elif post.document:
            try:
                await context.bot.send_document(
                    chat_id=target_chat_id,
                    document=post.document.file_id,
                    caption=post.caption,
                    caption_entities=post.caption_entities
                )
            except Exception:
                file = await context.bot.get_file(post.document.file_id)
                data = io.BytesIO(await file.download_as_bytearray())
                data.name = post.document.file_name or "document"
                await context.bot.send_document(
                    chat_id=target_chat_id,
                    document=data,
                    caption=post.caption,
                    caption_entities=post.caption_entities
                )
        elif post.audio:
            try:
                await context.bot.send_audio(
                    chat_id=target_chat_id,
                    audio=post.audio.file_id,
                    caption=post.caption,
                    caption_entities=post.caption_entities
                )
            except Exception:
                file = await context.bot.get_file(post.audio.file_id)
                data = io.BytesIO(await file.download_as_bytearray())
                data.name = post.audio.file_name or "audio.mp3"
                await context.bot.send_audio(
                    chat_id=target_chat_id,
                    audio=data,
                    caption=post.caption,
                    caption_entities=post.caption_entities
                )
        elif post.voice:
            try:
                await context.bot.send_voice(
                    chat_id=target_chat_id,
                    voice=post.voice.file_id,
                    caption=post.caption,
                    caption_entities=post.caption_entities
                )
            except Exception:
                file = await context.bot.get_file(post.voice.file_id)
                data = io.BytesIO(await file.download_as_bytearray())
                data.name = "voice.ogg"
                await context.bot.send_voice(
                    chat_id=target_chat_id,
                    voice=data,
                    caption=post.caption,
                    caption_entities=post.caption_entities
                )
        elif post.video_note:
            try:
                await context.bot.send_video_note(
                    chat_id=target_chat_id,
                    video_note=post.video_note.file_id
                )
            except Exception:
                file = await context.bot.get_file(post.video_note.file_id)
                data = io.BytesIO(await file.download_as_bytearray())
                data.name = "video_note.mp4"
                await context.bot.send_video_note(
                    chat_id=target_chat_id,
                    video_note=data
                )
        elif post.sticker:
            await context.bot.send_sticker(
                chat_id=target_chat_id,
                sticker=post.sticker.file_id
            )
        elif post.poll:
            await context.bot.send_poll(
                chat_id=target_chat_id,
                question=post.poll.question,
                options=[opt.text for opt in post.poll.options],
                is_anonymous=post.poll.is_anonymous,
                type=post.poll.type,
                allows_multiple_answers=post.poll.allows_multiple_answers
            )
        else:
            await post.copy(chat_id=target_chat_id)
    except Exception as e:
        print(f"Kanal mesajı gönderilemedi: {e}")

# ==================== SESLİ SOHBET (DOĞRU MANTIK) ====================
async def sesliac(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Sesli sohbet aç → başarıyla açıldıktan sonra 10-15 sn userbot orada kalsın → LeaveGroupCall (sesli açık kalır)"""
    if str(update.message.chat.id) != ALLOWED_GROUP_ID:
        return
    if not userbot or not userbot.is_connected:
        await update.message.reply_text("❌ Userbot bağlı değil.")
        return

    chat_id = int(ALLOWED_GROUP_ID)

    try:
        await userbot.send_message(chat_id, "Zenithar uzaktan sesli sohbeti aktif ediyor…")
        
        peer = await userbot.resolve_peer(chat_id)
        full = await userbot.invoke(GetFullChannel(channel=peer))
        call_info = full.full_chat.call if hasattr(full.full_chat, "call") else None

        if call_info:
            await userbot.send_message(chat_id, "⚠️ Sesli sohbet zaten açık.")
            return

        # Aç
        await userbot.invoke(CreateGroupCall(peer=peer, random_id=random.randint(100000, 999999)))
        
        # Başarıyla açıldıktan sonra 12 saniye orada kalsın, sonra çıksın
        await asyncio.sleep(12)

        # Userbot çıksın ama sesli sohbet açık kalsın
        new_full = await userbot.invoke(GetFullChannel(channel=peer))
        if hasattr(new_full.full_chat, "call") and new_full.full_chat.call:
            await userbot.invoke(LeaveGroupCall(call=new_full.full_chat.call, source=0))

        await userbot.send_message(chat_id, "Sesli sohbet aktif üyeler katılabilir")

    except Exception as e:
        try:
            await userbot.send_message(chat_id, f"❌ Hata: {e}")
        except:
            pass
        print(f"sesliac hata: {e}")


async def seslireset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Mevcut sesliyi tamamen kapat → 5 sn bekle → /sesliac gibi yeniden aç → 12 sn kal → Leave"""
    if str(update.message.chat.id) != ALLOWED_GROUP_ID:
        return
    if not userbot or not userbot.is_connected:
        await update.message.reply_text("❌ Userbot bağlı değil.")
        return

    chat_id = int(ALLOWED_GROUP_ID)

    try:
        await userbot.send_message(chat_id, "Zenithar uzaktan sesli sohbeti resetliyor…")
        
        peer = await userbot.resolve_peer(chat_id)
        full = await userbot.invoke(GetFullChannel(channel=peer))
        call_info = full.full_chat.call if hasattr(full.full_chat, "call") else None

        # Varsa tamamen kapat
        if call_info:
            await userbot.invoke(DiscardGroupCall(call=call_info))
            await asyncio.sleep(5)

        # Yeniden aç (sesliac mantığı)
        await userbot.invoke(CreateGroupCall(peer=peer, random_id=random.randint(100000, 999999)))
        
        # Başarıyla açıldıktan sonra 12 saniye orada kalsın, sonra çıksın
        await asyncio.sleep(12)

        # Userbot çıksın, sesli açık kalsın
        new_full = await userbot.invoke(GetFullChannel(channel=peer))
        if hasattr(new_full.full_chat, "call") and new_full.full_chat.call:
            await userbot.invoke(LeaveGroupCall(call=new_full.full_chat.call, source=0))

        await userbot.send_message(chat_id, "Sesli sohbet aktif üyeler katılabilir")

    except Exception as e:
        try:
            await userbot.send_message(chat_id, f"❌ Hata: {e}")
        except:
            pass
        print(f"seslireset hata: {e}")

# ==================== ANA YAPI ====================
def main():
    init_default_filters()
    init_daily_stats()
    
    app = Application.builder().token(TELEGRAM_TOKEN).post_init(start_userbot).post_shutdown(stop_userbot).build()
    
    app.add_handler(MessageHandler(filters.Chat(chat_id=int(ALLOWED_GROUP_ID)), cache_message_author), group=-2)
    app.add_handler(MessageHandler(filters.ALL, anti_spam_octopus), group=-1)
    app.add_handler(MessageHandler(filters.ChatType.CHANNEL, channel_forwarder), group=-3)
    app.add_handler(MessageHandler(filters.Chat(chat_id=int(ALLOWED_GROUP_ID)) & filters.TEXT & ~filters.COMMAND, filtre_dinleyici), group=3)
    app.add_handler(MessageHandler(filters.Chat(chat_id=int(ALLOWED_GROUP_ID)) & filters.REPLY, kontrol_ihlal_kontrol), group=1)
    app.add_handler(MessageHandler(filters.Chat(chat_id=int(ALLOWED_GROUP_ID)) & (filters.TEXT | filters.CAPTION) & ~filters.COMMAND, kontrol_mention_check), group=4)
    app.add_handler(MessageReactionHandler(kontrol_reaction))
    app.add_handler(MessageHandler(filters.Regex(r'(?i)^@all$'), tag_all), group=5)
    app.add_handler(MessageHandler(filters.Chat(chat_id=int(ALLOWED_GROUP_ID)) & filters.REPLY, muhatap_olma_anket), group=2)
    app.add_handler(MessageHandler(filters.ALL, zenith_dinleyici), group=6)
    app.add_handler(MessageHandler(filters.Chat(chat_id=int(ALLOWED_GROUP_ID)) & filters.UpdateType.MESSAGE, daily_stats_tracker), group=7)
    
    # Tek PollAnswerHandler: hem muhatap hem duyuru poll'larını işler
    app.add_handler(PollAnswerHandler(combined_poll_answer))
    
    app.add_handler(CommandHandler("start", send_guide))
    app.add_handler(CommandHandler("yardim", send_guide))
    app.add_handler(CommandHandler("iptal", cancel_all))
    app.add_handler(MessageHandler(
        filters.UpdateType.MESSAGE & (
            filters.Regex(r'(?i)^/soru(?:@\w+)?(?:\s|$)') |
            filters.CaptionRegex(r'(?i)^/soru(?:@\w+)?(?:\s|$)')
        ),
        soru
    ))
    
    app.add_handler(CommandHandler("filtreekle", filtreekle))
    app.add_handler(CommandHandler("filtresil", filtresil))
    app.add_handler(CommandHandler("filtreliste", filtreliste))
    app.add_handler(CommandHandler("filtrekisiekle", filtrekisiekle))
    app.add_handler(CommandHandler("filtrekisisil", filtrekisisil))
    app.add_handler(CommandHandler("filtreyedekle", filtreyedekle))
    app.add_handler(CommandHandler("filtreyukle", filtreyukle))
    
    app.add_handler(CommandHandler("kontrolet", kontrolet))
    app.add_handler(CommandHandler("kontrolliste", kontrolliste))
    app.add_handler(CommandHandler("kontrolsil", kontrolsil))
    app.add_handler(CommandHandler("kontrolyedekle", kontrolyedekle))
    app.add_handler(CommandHandler("kontrolyukle", kontrolyukle))
    
    app.add_handler(CommandHandler("reklamengelle", reklamengelle))
    app.add_handler(CommandHandler("reklamliste", reklamliste))
    app.add_handler(CommandHandler("reklamcikar", reklamcikar))
    
    app.add_handler(CommandHandler("duyuru", duyuru_start))
    
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("hatirlat", hatirlat_start)],
        states={
            WAITING_FOR_TIME: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_time)],
            WAITING_FOR_IMPORTANCE: [CallbackQueryHandler(receive_importance, pattern="^imp_")],
        },
        fallbacks=[CommandHandler("iptal", cancel_all)],
        allow_reentry=True
    )
    app.add_handler(conv_handler)
    app.add_handler(CallbackQueryHandler(button_handler, pattern="^read_"))

    app.add_handler(CommandHandler("gizhelp", gizhelp))
    app.add_handler(CommandHandler("son", son_mesajlar))
    app.add_handler(CommandHandler(["warn", "ban", "mute"], admin_group_actions))
    
    # Sesli sohbet
    app.add_handler(CommandHandler("sesliac", sesliac))
    app.add_handler(CommandHandler("seslireset", seslireset))
    
    if app.job_queue:
        app.job_queue.run_repeating(post_random_rule, interval=155 * 60, first=60)
        app.job_queue.run_daily(
            send_daily_stats_report,
            time=datetime.time(hour=0, minute=1, second=0, tzinfo=TR_TZ),
            name="daily_stats_report"
        )
        app.job_queue.run_daily(
            send_weekly_stats_report,
            time=datetime.time(hour=0, minute=2, second=0, tzinfo=TR_TZ),
            days=(1,),
            name="weekly_stats_report"
        )
    
    print("Bot başlatılıyor...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()