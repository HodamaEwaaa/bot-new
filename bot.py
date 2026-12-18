import os
import json
import time
import base64
import threading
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
GROUP_URL = os.getenv("GROUP_URL", "https://t.me/HodamaEwaa").strip()

# 1. Private group where you upload/send videos & photos
PRIVATE_SOURCE_CHAT_ID = -5325520328

# 2. Public group or channel where post announcements are sent (with photo + caption + buttons)
PUBLIC_ANNOUNCE_CHAT_ID = -1005630751169

# Restrict /adminallpost & /broadcast_channel (and uploads) to your Telegram user ID(s)
ADMIN_USER_IDS = [8587134530]

# Delay (in seconds) between posts when sending all posts via /adminallpost
BULK_POST_DELAY_SECONDS = 1.5

# Delay (in seconds) between broadcast messages to avoid Telegram flood limits
BROADCAST_DELAY_SECONDS = 0.08

# Auto-delete delivered media after 60 minutes (3600 seconds)
AUTO_DELETE_SECONDS = 60 * 60

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
bulk_post_lock = threading.Lock()
bulk_post_running = False
broadcast_lock = threading.Lock()
broadcast_running = False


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


def track_bot_user(message):
    user = getattr(message, "from_user", None)
    chat = getattr(message, "chat", None)
    if not chat or getattr(chat, "type", "") != "private":
        return

    user_id = str(chat.id)
    payload = {
        "user_id": chat.id,
        "username": getattr(user, "username", "") or "",
        "first_name": getattr(user, "first_name", "") or "",
        "last_seen": int(time.time()),
    }
    try:
        fb_request(f"users/{urllib.parse.quote(user_id, safe='')}", "PATCH", payload)
    except Exception as e:
        print(f"[USER TRACK WARN] {user_id}: {e}")


def get_all_tracked_users() -> list[int]:
    data = fb_request("users", "GET")
    if not isinstance(data, dict):
        return []

    user_ids = []
    for key, val in data.items():
        uid = None
        if isinstance(val, dict) and val.get("user_id") is not None:
            uid = val.get("user_id")
        else:
            uid = key
        try:
            user_ids.append(int(uid))
        except (TypeError, ValueError):
            continue
    return list(dict.fromkeys(user_ids))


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


def schedule_message_delete(chat_id: int, message_id: int, delay_seconds: int = AUTO_DELETE_SECONDS):
    def _delete_job():
        try:
            bot.delete_message(chat_id=chat_id, message_id=message_id)
            bot.send_message(
                chat_id=chat_id,
                text="⏳ මෙම Media එක විනාඩි 60කට පසු ස්වයංක්‍රීයව ඉවත් කරන ලදී. නැවත අවශ්‍ය නම් Site එකෙන් Unlock කරන්න.",
            )
        except Exception as e:
            print(f"[AUTO-DELETE WARN] chat_id={chat_id} msg_id={message_id}: {e}")

    timer = threading.Timer(delay_seconds, _delete_job)
    timer.daemon = True
    timer.start()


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
        f"🔥 <b>{media_label}</b> 🔥\n"
        "අලුත් Post එකක් Site එකට ආවා!\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🎬 <b>Title:</b> <code>{safe_title}</code>\n"
        "🔐 <b>Unlock:</b> 6 Steps • පියවර 6ක්\n"
        "⚡ <b>Bot:</b> Instant Delivery\n"
        f"🔗 <b>Link:</b> {watch_url}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "👇 පහළ Button එක Click කරලා දැන්ම බලන්න!"
    )


def build_post_keyboard(watch_url: str) -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(
        types.InlineKeyboardButton(text="🔴 🔓 Unlock & Watch Now", url=watch_url),
        types.InlineKeyboardButton(text="🔵 🌐 Hodamaewa Vault", url=f"{SITE_BASE_URL}#home"),
    )
    return kb


def is_admin_user(message) -> bool:
    if not ADMIN_USER_IDS:
        return False
    user_id = getattr(getattr(message, "from_user", None), "id", None)
    return user_id in ADMIN_USER_IDS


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
) -> bool:
    if not PUBLIC_ANNOUNCE_CHAT_ID:
        return False

    if not photo_source:
        print(f"[SKIP PUBLIC] No photo available for '{title}'")
        return False

    caption_text = build_post_caption(title, watch_url, media_label)
    keyboard_markup = build_post_keyboard(watch_url)

    try:
        bot.send_photo(
            chat_id=PUBLIC_ANNOUNCE_CHAT_ID,
            photo=photo_source,
            caption=caption_text,
            reply_markup=keyboard_markup,
        )
        return True
    except Exception as e:
        print(f"[WARN] send_photo to {PUBLIC_ANNOUNCE_CHAT_ID} failed: {e}")
        return False


def run_broadcast_channel_link(notify_chat_id: int, reply_to_msg_id: int):
    global broadcast_running
    try:
        user_ids = get_all_tracked_users()
        if not user_ids:
            bot.send_message(
                notify_chat_id,
                "ℹ️ Firebase `users` node එකේ තවම users කිසිවෙක් save වෙලා නැහැ. "
                "දැන් ඉඳන් bot එකට message/start කරන අය auto save වෙයි.",
                reply_to_message_id=reply_to_msg_id,
            )
            return

        bot.send_message(
            notify_chat_id,
            f"📣 Users <b>{len(user_ids)}</b> දෙනෙකුට Channel join link එක යැවීම ආරම්භ කළා...",
            reply_to_message_id=reply_to_msg_id,
        )

        kb = types.InlineKeyboardMarkup(row_width=1)
        kb.add(types.InlineKeyboardButton(text="📣 Join HodamaEwaa Channel", url=GROUP_URL))
        kb.add(types.InlineKeyboardButton(text="🌐 Open Vault", url=f"{SITE_BASE_URL}#home"))

        text = (
            "👋 <b>HodamaEwaa Channel</b> එකට Join වෙන්න!\n\n"
            "අලුත් videos, updates සහ instant links සඳහා පහළ button එක click කරන්න:\n"
            f"🔗 {GROUP_URL}"
        )

        sent = 0
        failed = 0
        for uid in user_ids:
            try:
                bot.send_message(uid, text, reply_markup=kb, disable_web_page_preview=False)
                sent += 1
            except Exception as e:
                failed += 1
                print(f"[BROADCAST FAIL] uid={uid}: {e}")
            time.sleep(BROADCAST_DELAY_SECONDS)

        bot.send_message(
            notify_chat_id,
            f"✅ <b>Broadcast සම්පූර්ණයි!</b>\n"
            f"📤 Sent: <b>{sent}</b>\n"
            f"⚠️ Failed / Blocked: <b>{failed}</b>",
            reply_to_message_id=reply_to_msg_id,
        )
    except Exception as e:
        print("run_broadcast_channel_link error:", e)
        try:
            bot.send_message(
                notify_chat_id,
                f"⚠️ Broadcast දෝෂයක්: <code>{e}</code>",
                reply_to_message_id=reply_to_msg_id,
            )
        except Exception:
            pass
    finally:
        with broadcast_lock:
            broadcast_running = False


def run_admin_all_posts(notify_chat_id: int, reply_to_msg_id: int):
    global bulk_post_running
    try:
        videos = get_all_videos()
        entries = []
        for vid_key, vid_obj in videos.items():
            if isinstance(vid_obj, dict):
                entries.append((int(vid_obj.get("created_at") or 0), str(vid_key), vid_obj))

        entries.sort(key=lambda x: x[0])

        if not entries:
            bot.send_message(
                notify_chat_id,
                "ℹ️ Firebase database එකේ යවන්න posts කිසිවක් හමු වුණේ නැහැ.",
                reply_to_message_id=reply_to_msg_id,
            )
            return

        bot.send_message(
            notify_chat_id,
            f"🚀 Posts <b>{len(entries)}</b>ක් <b>{PUBLIC_ANNOUNCE_CHAT_ID}</b> වෙත යැවීම ආරම්භ කළා...",
            reply_to_message_id=reply_to_msg_id,
        )

        sent_count = 0
        skipped_no_photo = 0
        failed_count = 0

        for _, vid_key, vid_obj in entries:
            title = vid_obj.get("title") or "Untitled Video"
            media_type = vid_obj.get("media_type") or "video"
            media_label = "NEW PHOTO POST" if media_type == "photo" else "NEW VIDEO POST"
            watch_url = build_watch_url(vid_key)

            thumb_url = (vid_obj.get("thumb_url") or "").strip()
            file_id = (vid_obj.get("file_id") or "").strip()
            photo_source = thumb_url if thumb_url.startswith(("http://", "https://")) else (
                file_id if media_type == "photo" and file_id else None
            )

            if not photo_source:
                skipped_no_photo += 1
                print(f"[ADMINALLPOST SKIP] No photo for key={vid_key} ({title})")
                continue

            ok = announce_to_public(title, watch_url, media_label, photo_source=photo_source)
            if ok:
                sent_count += 1
            else:
                failed_count += 1

            time.sleep(BULK_POST_DELAY_SECONDS)

        bot.send_message(
            notify_chat_id,
            f"✅ <b>/adminallpost සම්පූර්ණයි!</b>\n"
            f"📤 යැවූ posts: <b>{sent_count}</b>\n"
            f"🖼️ Photo නොමැති නිසා skip වූ ඒවා: <b>{skipped_no_photo}</b>\n"
            f"⚠️ Failed: <b>{failed_count}</b>",
            reply_to_message_id=reply_to_msg_id,
        )
    except Exception as e:
        print("run_admin_all_posts error:", e)
        try:
            bot.send_message(
                notify_chat_id,
                f"⚠️ Posts යැවීමේදී දෝෂයක් ඇති විය: <code>{e}</code>",
                reply_to_message_id=reply_to_msg_id,
            )
        except Exception:
            pass
    finally:
        with bulk_post_lock:
            bulk_post_running = False


# ==========================================
# BOT COMMANDS & MEDIA INGESTION
# ==========================================
@bot.message_handler(commands=["broadcast_channel"])
def handle_broadcast_channel(message):
    global broadcast_running

    if not is_admin_user(message):
        bot.reply_to(message, "⛔ මෙම command එක භාවිතා කළ හැක්කේ Admin වරුන්ට පමණි.")
        return

    with broadcast_lock:
        if broadcast_running:
            bot.reply_to(message, "⏳ දැනටමත් broadcast එකක් ක්‍රියාත්මක වෙමින් පවතී.")
            return
        broadcast_running = True

    threading.Thread(
        target=run_broadcast_channel_link,
        args=(message.chat.id, message.message_id),
        daemon=True,
    ).start()


@bot.message_handler(commands=["adminallpost"])
def handle_admin_all_post(message):
    global bulk_post_running

    if not is_admin_user(message):
        bot.reply_to(message, "⛔ මෙම command එක භාවිතා කළ හැක්කේ Admin වරුන්ට පමණි.")
        return

    with bulk_post_lock:
        if bulk_post_running:
            bot.reply_to(message, "⏳ දැනටමත් posts යැවීමක් ක්‍රියාත්මක වෙමින් පවතී. අවසන් වන තෙක් රැඳී සිටින්න.")
            return
        bulk_post_running = True

    worker = threading.Thread(
        target=run_admin_all_posts,
        args=(message.chat.id, message.message_id),
        daemon=True,
    )
    worker.start()


@bot.message_handler(commands=["start"])
def handle_start(message):
    track_bot_user(message)
    parts = (message.text or "").split(maxsplit=1)
    payload = parts[1].strip() if len(parts) > 1 else ""

    if not payload:
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton(text="🌐 Open Hodamaewa Vault", url=f"{SITE_BASE_URL}#home"))
        if GROUP_URL:
            kb.add(types.InlineKeyboardButton(text="📣 Join Hodamaewa", url=GROUP_URL))
        bot.reply_to(
            message,
            "👋 <b>Hodamaewa Vault Bot</b> වෙත සාදරයෙන් පිළිගන්නවා!\n\n"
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
            sent_msg = bot.send_photo(
                chat_id=message.chat.id,
                photo=file_id,
                caption=(
                    f"🖼️ <b>{title}</b>\n\n"
                    "🚫 Forward / Save කිරීම අවහිර කර ඇත.\n"
                    "⏳ මෙම Media එක <b>විනාඩි 60කින්</b> ස්වයංක්‍රීයව ඉවත් වේ.\n\n"
                    f"⚡ Powered by <b>@{BOT_USERNAME}</b>"
                ),
                protect_content=True,
            )
        else:
            sent_msg = bot.send_video(
                chat_id=message.chat.id,
                video=file_id,
                caption=(
                    f"🎬 <b>{title}</b>\n\n"
                    "🚫 Forward / Save කිරීම අවහිර කර ඇත.\n"
                    "⏳ මෙම Video එක <b>විනාඩි 60කින්</b> ස්වයංක්‍රීයව ඉවත් වේ.\n\n"
                    f"⚡ Powered by <b>@{BOT_USERNAME}</b>"
                ),
                protect_content=True,
            )

        if sent_msg and getattr(sent_msg, "message_id", None):
            schedule_message_delete(message.chat.id, sent_msg.message_id, AUTO_DELETE_SECONDS)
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

    public_photo = thumb_url or None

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

    public_photo = thumb_url or best_photo.file_id or None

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
