import os
import json
import base64
import urllib.parse
import urllib.request
import telebot
from telebot import types

# ==========================================
# CONFIGURATION
# ==========================================
BOT_TOKEN = os.getenv(
    "BOT_TOKEN",
    "9010761268:AAFajz753y4OiRWbZ9Je_XAavTLIBMY7CPQ",
).strip()

FIREBASE_DB_URL = os.getenv(
    "FIREBASE_DB_URL",
    "https://hodama-ewa-default-rtdb.firebaseio.com",
).strip().rstrip("/")

IMGBB_API_KEY = os.getenv(
    "IMGBB_API_KEY",
    "5b5f18bf52c2a1992fb13aab28e47153",
).strip()

# Site base URL (#watch=<key> will be appended)
SITE_BASE_URL = os.getenv(
    "SITE_BASE_URL",
    "https://hodamaewaaa.github.io/HodamaEwa/",
).strip().rstrip("/") + "/"

BOT_USERNAME = os.getenv("BOT_USERNAME", "NOTIFYPhotohub_BOT").strip().lstrip("@")
GROUP_URL = os.getenv("GROUP_URL", "https://t.me/Hodamaewa").strip()

# 1. Private group where you upload/send videos & photos (int chat ID, e.g. -1001234567890)
# Set to None temporarily if you want to check incoming chat IDs from terminal logs
PRIVATE_SOURCE_CHAT_ID = None  # Example: -1001234567890

# 2. Public group or channel where post announcements are sent (with photo + caption + buttons)
# Example: "@Hodamaewa" or -1009876543210
PUBLIC_ANNOUNCE_CHAT_ID = "@Hodamaewa"

# Optional: restrict uploader user IDs (leave empty [] to allow any member in private group)
ADMIN_USER_IDS = []  # Example: [123456789]

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")


# ==========================================
# FIREBASE & IMGBB HELPERS
# ==========================================
def fb_request(path: str, method: str = "GET", payload: dict | None = None):
    url = f"{FIREBASE_DB_URL}/{path.lstrip('/')}.json"
    data = None
    headers = {"Content-Type": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else None


def upload_telegram_file_to_imgbb(file_id: str) -> str:
    if not IMGBB_API_KEY or not file_id:
        return ""

    file_info = bot.get_file(file_id)
    file_bytes = bot.download_file(file_info.file_path)
    if not file_bytes:
        return ""

    encoded_image = base64.b64encode(file_bytes).decode("utf-8")
    payload = urllib.parse.urlencode({
        "key": IMGBB_API_KEY,
        "image": encoded_image,
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://api.imgbb.com/1/upload",
        data=payload,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read().decode("utf-8"))

    if result.get("success") and isinstance(result.get("data"), dict):
        return (
            result["data"].get("display_url")
            or result["data"].get("url")
            or ""
        ).strip()
    return ""


def get_all_videos() -> dict:
    data = fb_request("videos", "GET")
    return data if isinstance(data, dict) else {}


def find_video_by_key(lookup_key: str) -> tuple[str | None, dict | None]:
    clean_key = (lookup_key or "").strip()
    if clean_key.startswith("vid_"):
        clean_key = clean_key[4:]
    if not clean_key:
        return None, None

    videos = get_all_videos()

    if clean_key in videos and isinstance(videos[clean_key], dict):
        return clean_key, videos[clean_key]

    for vid_key, vid_obj in videos.items():
        if not isinstance(vid_obj, dict):
            continue
        if (
            str(vid_obj.get("file_unique_id", "")).strip() == clean_key
            or str(vid_obj.get("file_id", "")).strip() == clean_key
        ):
            return vid_key, vid_obj

    return None, None


def save_new_video(video_key: str, video_data: dict):
    fb_request(f"videos/{urllib.parse.quote(video_key, safe='')}", "PUT", video_data)


def increment_unlocked_count(video_key: str, current_unlocked: int):
    next_val = int(current_unlocked or 0) + 1
    fb_request(
        f"videos/{urllib.parse.quote(video_key, safe='')}",
        "PATCH",
        {"unlocked": next_val},
    )
    return next_val


# ==========================================
# LINK & MESSAGE BUILDERS
# ==========================================
def build_watch_url(video_key: str) -> str:
    return f"{SITE_BASE_URL}#watch={urllib.parse.quote(str(video_key).strip())}"


def build_bot_start_link(video_key: str) -> str:
    return f"https://t.me/{BOT_USERNAME}?start=vid_{urllib.parse.quote(str(video_key).strip())}"


def build_post_caption(title: str, watch_url: str, media_label: str = "NEW VIDEO POST") -> str:
    safe_title = (
        str(title or "Untitled Video")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    return (
        f"✨ <b>{media_label}!</b> ✨\n"
        "අලුත් Post එකක් Site එකට ආවා!\n"
        "====================\n"
        f"🎥 Title:\n<b>{safe_title}</b>\n"
        "🔑 Access: Unlock කරලා බලන්න\n"
        "⚡ Delivery: Instant Telegram Bot\n"
        f"🔗 Post Link: {watch_url}\n"
        "====================\n"
        "👇 පහළ Buttons Click කරලා Video එක හෝ Site එක බලන්න!"
    )


def build_post_keyboard(watch_url: str) -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(
        types.InlineKeyboardButton(text="🔓 Unlock & Watch", url=watch_url),
        types.InlineKeyboardButton(text="🌐 PhotoHub Vault", url=f"{SITE_BASE_URL}#home"),
    )
    return kb


def is_allowed_source(message) -> bool:
    print(f"[DEBUG] Incoming chat_id={message.chat.id} type={message.chat.type} user_id={getattr(message.from_user, 'id', None)}")
    if PRIVATE_SOURCE_CHAT_ID is not None and int(message.chat.id) != int(PRIVATE_SOURCE_CHAT_ID):
        return False
    if ADMIN_USER_IDS and message.from_user and message.from_user.id not in ADMIN_USER_IDS:
        return False
    return True


def announce_to_public(
    title: str,
    watch_url: str,
    media_label: str = "NEW VIDEO POST",
    photo_source: str | None = None,
):
    if not PUBLIC_ANNOUNCE_CHAT_ID:
        return
    caption_text = build_post_caption(title, watch_url, media_label)
    keyboard_markup = build_post_keyboard(watch_url)

    if photo_source:
        try:
            bot.send_photo(
                chat_id=PUBLIC_ANNOUNCE_CHAT_ID,
                photo=photo_source,
                caption=caption_text,
                reply_markup=keyboard_markup,
            )
            return
        except Exception as e:
            print(f"[WARN] send_photo failed ({e}), falling back to text message...")

    bot.send_message(
        chat_id=PUBLIC_ANNOUNCE_CHAT_ID,
        text=caption_text,
        reply_markup=keyboard_markup,
        disable_web_page_preview=False,
    )


# ==========================================
# BOT COMMANDS & MEDIA INGESTION
# ==========================================
@bot.message_handler(commands=["start"])
def handle_start(message):
    parts = (message.text or "").split(maxsplit=1)
    payload = parts[1].strip() if len(parts) > 1 else ""

    if not payload:
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton(text="🌐 Open PhotoHub Vault", url=f"{SITE_BASE_URL}#home"))
        if GROUP_URL:
            kb.add(types.InlineKeyboardButton(text="📣 Join Hodamaewa", url=GROUP_URL))
        bot.reply_to(
            message,
            "👋 <b>PhotoHub Vault Bot</b> වෙත සාදරයෙන් පිළිගන්නවා!\n\n"
            "Site එකේ Videos unlock කරලා මෙතනින් ලබාගන්න පුළුවන්.",
            reply_markup=kb,
        )
        return

    vid_key, vid_obj = find_video_by_key(payload)
    if not vid_key or not vid_obj:
        bot.reply_to(
            message,
            "⚠️ මෙම Video එක සොයාගත නොහැක (Link එක කල් ඉකුත් වී හෝ ඉවත් කර ඇත).",
        )
        return

    file_id = vid_obj.get("file_id")
    title = vid_obj.get("title") or "Untitled Video"
    if not file_id:
        bot.reply_to(message, "⚠️ මෙම Video එකේ Telegram file_id එක සොයාගත නොහැක.")
        return

    try:
        if vid_obj.get("media_type") == "photo":
            bot.send_photo(
                chat_id=message.chat.id,
                photo=file_id,
                caption=f"🖼️ <b>{title}</b>\n\n⚡ Powered by <b>@{BOT_USERNAME}</b>",
            )
        else:
            bot.send_video(
                chat_id=message.chat.id,
                video=file_id,
                caption=f"🎬 <b>{title}</b>\n\n⚡ Powered by <b>@{BOT_USERNAME}</b>",
            )
        try:
            increment_unlocked_count(vid_key, vid_obj.get("unlocked", 0))
        except Exception as e:
            print("Unlocked counter update warning:", e)
    except Exception as e:
        print("Send media error:", e)
        bot.reply_to(message, "⚠️ Media එක යැවීමේදී දෝෂයක් ඇති විය. පසුව නැවත උත්සාහ කරන්න.")


@bot.message_handler(content_types=["video"])
def handle_incoming_video(message):
    if not is_allowed_source(message):
        return

    video = message.video
    if not video:
        return

    video_key = str(video.file_unique_id or f"vid_{message.message_id}").strip()
    title = (message.caption or "").strip() or f"{video.file_name or 'Video'}_{video_key[:6]}"
    watch_url = build_watch_url(video_key)
    bot_link = build_bot_start_link(video_key)

    thumb_url = ""
    thumb_file_id = video.thumbnail.file_id if video.thumbnail else ""
    if thumb_file_id:
        try:
            thumb_url = upload_telegram_file_to_imgbb(thumb_file_id)
        except Exception as e:
            print("ImgBB thumbnail upload warning:", e)

    video_record = {
        "title": title,
        "media_type": "video",
        "file_id": video.file_id,
        "file_unique_id": video.file_unique_id or video_key,
        "thumb_url": thumb_url,
        "bot_link": bot_link,
        "views": 0,
        "unlocked": 0,
        "created_at": int(message.date or 0),
    }

    # Prefer ImgBB URL for public post photo; fallback to Telegram thumbnail file_id
    public_photo = thumb_url or thumb_file_id or None

    try:
        save_new_video(video_key, video_record)
        announce_to_public(title, watch_url, "NEW VIDEO POST", photo_source=public_photo)
        bot.reply_to(
            message,
            f"✅ Site එකට upload වුණා & photo එකත් එක්ක <b>{PUBLIC_ANNOUNCE_CHAT_ID}</b> වෙත post කළා!\n🔗 {watch_url}",
        )
        print(f"[VIDEO PUBLISHED] key={video_key} -> {PUBLIC_ANNOUNCE_CHAT_ID}")
    except Exception as e:
        print("Save/announce video error:", e)
        bot.reply_to(message, "⚠️ Video එක save/announce කිරීමේදී දෝෂයක් ඇති විය.")


@bot.message_handler(content_types=["photo"])
def handle_incoming_photo(message):
    if not is_allowed_source(message):
        return

    photos = message.photo or []
    if not photos:
        return

    best_photo = photos[-1]
    media_key = str(best_photo.file_unique_id or f"pic_{message.message_id}").strip()
    title = (message.caption or "").strip() or f"Photo_{media_key[:6]}"
    watch_url = build_watch_url(media_key)
    bot_link = build_bot_start_link(media_key)

    thumb_url = ""
    try:
        thumb_url = upload_telegram_file_to_imgbb(best_photo.file_id)
    except Exception as e:
        print("ImgBB photo upload warning:", e)

    media_record = {
        "title": title,
        "media_type": "photo",
        "file_id": best_photo.file_id,
        "file_unique_id": best_photo.file_unique_id or media_key,
        "thumb_url": thumb_url,
        "bot_link": bot_link,
        "views": 0,
        "unlocked": 0,
        "created_at": int(message.date or 0),
    }

    public_photo = best_photo.file_id or thumb_url or None

    try:
        save_new_video(media_key, media_record)
        announce_to_public(title, watch_url, "NEW PHOTO POST", photo_source=public_photo)
        bot.reply_to(
            message,
            f"✅ Photo එක save වුණා & photo එකත් එක්ක <b>{PUBLIC_ANNOUNCE_CHAT_ID}</b> වෙත post කළා!\n🔗 {watch_url}",
        )
        print(f"[PHOTO PUBLISHED] key={media_key} -> {PUBLIC_ANNOUNCE_CHAT_ID}")
    except Exception as e:
        print("Save/announce photo error:", e)
        bot.reply_to(message, "⚠️ Photo එක save/announce කිරීමේදී දෝෂයක් ඇති විය.")


if __name__ == "__main__":
    print(f"🤖 @{BOT_USERNAME} started. Source={PRIVATE_SOURCE_CHAT_ID} -> Public={PUBLIC_ANNOUNCE_CHAT_ID}")
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=25)