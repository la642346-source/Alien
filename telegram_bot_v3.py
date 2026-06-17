"""
╔══════════════════════════════════════════════════════════════╗
║          Telegram Media Bot v3 - النسخة الكاملة             ║
╠══════════════════════════════════════════════════════════════╣
║  تثبيت:                                                      ║
║  pip install python-telegram-bot yt-dlp Pillow               ║
║  sudo apt install ffmpeg                                     ║
╚══════════════════════════════════════════════════════════════╝
"""

import os, re, asyncio, subprocess, logging, time, json
from pathlib import Path
from typing import Optional
from datetime import datetime
from collections import defaultdict

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters, ConversationHandler
)
from telegram.constants import ParseMode, ChatAction
from PIL import Image, ImageDraw, ImageFont
import yt_dlp

# ══════════════════════════════════════════════════════════════
#  ⚙️  إعدادات
# ══════════════════════════════════════════════════════════════
import os
BOT_TOKEN    = os.environ.get("BOT_TOKEN", "8966167859:AAHmSYMszup5muKVT0w8gJInejEne2Tm60E")   # ← ضع توكنك هنا
ADMIN_IDS    = []                       # ← ضع ID المشرف هنا مثال: [123456789]
ALLOWED_IDS  = []                       # ← اتركها فارغة للسماح للجميع، أو ضع IDs محددة
MAX_FILE_MB  = 50
DOWNLOAD_DIR = Path("downloads")
STATS_FILE   = Path("stats.json")
DOWNLOAD_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    level=logging.INFO,
    handlers=[logging.FileHandler("bot.log"), logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

# ConversationHandler states
WAIT_TRIM_START, WAIT_TRIM_END = range(2)
WAIT_WATERMARK_TEXT            = 10
WAIT_PLAYLIST_CHOICE           = 20

# ══════════════════════════════════════════════════════════════
#  📊  إحصائيات
# ══════════════════════════════════════════════════════════════
def load_stats() -> dict:
    if STATS_FILE.exists():
        return json.loads(STATS_FILE.read_text())
    return {"downloads": 0, "conversions": 0, "users": [], "compressions": 0}

def save_stats(s: dict):
    STATS_FILE.write_text(json.dumps(s, ensure_ascii=False))

def bump(key: str, user_id: int = 0):
    s = load_stats()
    s[key] = s.get(key, 0) + 1
    if user_id and user_id not in s.get("users", []):
        s.setdefault("users", []).append(user_id)
    save_stats(s)

# ══════════════════════════════════════════════════════════════
#  🔒  حماية
# ══════════════════════════════════════════════════════════════
def is_allowed(user_id: int) -> bool:
    if not ALLOWED_IDS:
        return True
    return user_id in ALLOWED_IDS or user_id in ADMIN_IDS

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

# ══════════════════════════════════════════════════════════════
#  🛠️  دوال مساعدة
# ══════════════════════════════════════════════════════════════
def is_url(text: str) -> bool:
    return bool(re.match(r'https?://\S+', text.strip()))

def file_size_mb(path: Path) -> float:
    return path.stat().st_size / (1024 * 1024)

def fmt_size(mb: float) -> str:
    return f"{mb*1024:.0f} KB" if mb < 1 else f"{mb:.1f} MB"

def fmt_duration(sec: int) -> str:
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

def clean_dir():
    for f in DOWNLOAD_DIR.iterdir():
        try: f.unlink()
        except: pass

def find_latest_file() -> Optional[Path]:
    files = list(DOWNLOAD_DIR.iterdir())
    return max(files, key=lambda f: f.stat().st_mtime) if files else None

# ══════════════════════════════════════════════════════════════
#  📥  تنزيل
# ══════════════════════════════════════════════════════════════
def get_info(url: str) -> dict:
    with yt_dlp.YoutubeDL({"quiet": True, "noplaylist": True}) as ydl:
        return ydl.extract_info(url, download=False)

def get_playlist_info(url: str) -> dict:
    with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True}) as ydl:
        return ydl.extract_info(url, download=False)

def download_video(url: str, audio_only: bool = False) -> Path:
    clean_dir()
    opts = {
        "outtmpl": str(DOWNLOAD_DIR / "%(title).50s.%(ext)s"),
        "quiet": True,
        "noplaylist": True,
        "max_filesize": MAX_FILE_MB * 1024 * 1024,
        "format": "bestaudio/best" if audio_only else "bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
    }
    if audio_only:
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "320",
        }]
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = ydl.prepare_filename(info)
        if audio_only:
            filename = str(Path(filename).with_suffix(".mp3"))
        path = Path(filename)
        if not path.exists():
            path = find_latest_file()
        return path

def download_playlist(url: str, audio_only: bool = False, limit: int = 10) -> list[Path]:
    clean_dir()
    opts = {
        "outtmpl": str(DOWNLOAD_DIR / "%(playlist_index)02d - %(title).40s.%(ext)s"),
        "quiet": True,
        "playlistend": limit,
        "max_filesize": MAX_FILE_MB * 1024 * 1024,
        "format": "bestaudio/best" if audio_only else "bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
    }
    if audio_only:
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.extract_info(url, download=True)
    return sorted(DOWNLOAD_DIR.iterdir(), key=lambda f: f.stat().st_mtime)

# ══════════════════════════════════════════════════════════════
#  🎬  تحويل وتعديل
# ══════════════════════════════════════════════════════════════
def run_ffmpeg(args: list, timeout: int = 300) -> None:
    result = subprocess.run(["ffmpeg", "-y"] + args, capture_output=True, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", errors="ignore")[-600:])

def convert_video(src: Path, ext: str) -> Path:
    out = DOWNLOAD_DIR / f"out_{int(time.time())}.{ext}"
    try:
        run_ffmpeg(["-i", str(src), "-c:v", "copy", "-c:a", "copy", str(out)])
    except:
        run_ffmpeg(["-i", str(src), str(out)])
    return out

def convert_audio(src: Path, ext: str) -> Path:
    out = DOWNLOAD_DIR / f"out_{int(time.time())}.{ext}"
    run_ffmpeg(["-i", str(src), str(out)], timeout=180)
    return out

def compress_video(src: Path) -> Path:
    out = DOWNLOAD_DIR / f"compressed_{int(time.time())}.mp4"
    run_ffmpeg([
        "-i", str(src),
        "-vcodec", "libx264", "-crf", "28", "-preset", "fast",
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-acodec", "aac", "-b:a", "128k",
        str(out)
    ])
    return out

def compress_audio(src: Path) -> Path:
    out = DOWNLOAD_DIR / f"compressed_{int(time.time())}.mp3"
    run_ffmpeg(["-i", str(src), "-b:a", "64k", str(out)], timeout=120)
    return out

def extract_audio(src: Path) -> Path:
    out = DOWNLOAD_DIR / f"audio_{int(time.time())}.mp3"
    run_ffmpeg(["-i", str(src), "-vn", "-acodec", "libmp3lame", "-q:a", "2", str(out)])
    return out

def trim_video(src: Path, start: str, end: str) -> Path:
    out = DOWNLOAD_DIR / f"trim_{int(time.time())}.mp4"
    run_ffmpeg(["-i", str(src), "-ss", start, "-to", end, "-c", "copy", str(out)])
    return out

def add_watermark(src: Path, text: str) -> Path:
    out = DOWNLOAD_DIR / f"wm_{int(time.time())}.mp4"
    safe = text.replace("'", "\\'").replace(":", "\\:")
    run_ffmpeg([
        "-i", str(src),
        "-vf", f"drawtext=text='{safe}':fontcolor=white:fontsize=36:"
               f"box=1:boxcolor=black@0.5:boxborderw=5:"
               f"x=w-tw-20:y=20",
        "-codec:a", "copy",
        str(out)
    ])
    return out

def merge_video_audio(video: Path, audio: Path) -> Path:
    out = DOWNLOAD_DIR / f"merged_{int(time.time())}.mp4"
    run_ffmpeg([
        "-i", str(video), "-i", str(audio),
        "-c:v", "copy", "-c:a", "aac",
        "-map", "0:v:0", "-map", "1:a:0",
        "-shortest", str(out)
    ])
    return out

def convert_image(src: Path, ext: str) -> Path:
    out = DOWNLOAD_DIR / f"img_{int(time.time())}.{ext}"
    img = Image.open(src).convert("RGBA")
    if ext.lower() in ("jpg", "jpeg"):
        img = img.convert("RGB")
    img.save(out)
    return out

def resize_image(src: Path, width: int, height: int) -> Path:
    out = DOWNLOAD_DIR / f"resized_{int(time.time())}.png"
    img = Image.open(src)
    img = img.resize((width, height), Image.LANCZOS)
    img.save(out)
    return out

def convert_sticker(src: Path, ext: str) -> Path:
    return convert_image(src, ext)

def get_video_thumbnail(src: Path) -> Path:
    out = DOWNLOAD_DIR / f"thumb_{int(time.time())}.jpg"
    run_ffmpeg(["-i", str(src), "-ss", "00:00:01", "-vframes", "1", str(out)], timeout=30)
    return out

# ══════════════════════════════════════════════════════════════
#  ⌨️  لوحات مفاتيح
# ══════════════════════════════════════════════════════════════
def kb_download():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎬 فيديو (أعلى جودة)", callback_data="dl_video"),
            InlineKeyboardButton("🎵 صوت MP3 320k",      callback_data="dl_audio"),
        ],
        [InlineKeyboardButton("❌ إلغاء", callback_data="cancel")],
    ])

def kb_video_actions(fid: str):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔄 تحويل صيغة",    callback_data=f"menu_vid_fmt_{fid}"),
            InlineKeyboardButton("🗜 ضغط",           callback_data=f"compress_vid_{fid}"),
        ],
        [
            InlineKeyboardButton("✂️ قص مقطع",       callback_data=f"trim_vid_{fid}"),
            InlineKeyboardButton("🎵 استخراج صوت",   callback_data=f"extract_aud_{fid}"),
        ],
        [
            InlineKeyboardButton("🖼 صورة مصغرة",    callback_data=f"thumb_{fid}"),
            InlineKeyboardButton("💧 علامة مائية",   callback_data=f"watermark_{fid}"),
        ],
        [InlineKeyboardButton("❌ إلغاء", callback_data="cancel")],
    ])

def kb_video_formats(fid: str):
    fmts = [("MP4","mp4"),("MKV","mkv"),("AVI","avi"),("WebM","webm"),("MOV","mov")]
    rows = [[InlineKeyboardButton(l, callback_data=f"cv_vid_{fid}_{e}") for l,e in fmts[i:i+3]]
            for i in range(0, len(fmts), 3)]
    rows.append([InlineKeyboardButton("🔙 رجوع", callback_data=f"back_vid_{fid}")])
    return InlineKeyboardMarkup(rows)

def kb_audio_actions(fid: str):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔄 تحويل صيغة", callback_data=f"menu_aud_fmt_{fid}"),
            InlineKeyboardButton("🗜 ضغط",        callback_data=f"compress_aud_{fid}"),
        ],
        [InlineKeyboardButton("❌ إلغاء", callback_data="cancel")],
    ])

def kb_audio_formats(fid: str):
    fmts = [("MP3","mp3"),("AAC","aac"),("OGG","ogg"),("WAV","wav"),("FLAC","flac"),("M4A","m4a")]
    rows = [[InlineKeyboardButton(l, callback_data=f"cv_aud_{fid}_{e}") for l,e in fmts[i:i+2]]
            for i in range(0, len(fmts), 2)]
    rows.append([InlineKeyboardButton("🔙 رجوع", callback_data=f"back_aud_{fid}")])
    return InlineKeyboardMarkup(rows)

def kb_sticker(fid: str):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("PNG", callback_data=f"cv_stk_{fid}_png"),
        InlineKeyboardButton("JPG", callback_data=f"cv_stk_{fid}_jpg"),
        InlineKeyboardButton("WebP", callback_data=f"cv_stk_{fid}_webp"),
    ],[InlineKeyboardButton("❌ إلغاء", callback_data="cancel")]])

def kb_image_actions(fid: str):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔄 تحويل صيغة", callback_data=f"menu_img_fmt_{fid}"),
            InlineKeyboardButton("📐 تغيير حجم",  callback_data=f"resize_img_{fid}"),
        ],
        [InlineKeyboardButton("❌ إلغاء", callback_data="cancel")],
    ])

def kb_image_formats(fid: str):
    fmts = [("PNG","png"),("JPG","jpg"),("WebP","webp"),("BMP","bmp"),("TIFF","tiff")]
    rows = [[InlineKeyboardButton(l, callback_data=f"cv_img_{fid}_{e}") for l,e in fmts[i:i+3]]
            for i in range(0, len(fmts), 3)]
    rows.append([InlineKeyboardButton("🔙 رجوع", callback_data=f"back_img_{fid}")])
    return InlineKeyboardMarkup(rows)

def kb_playlist(url: str):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎬 أول 5 فيديوهات",  callback_data="pl_vid_5"),
            InlineKeyboardButton("🎬 أول 10 فيديوهات", callback_data="pl_vid_10"),
        ],
        [
            InlineKeyboardButton("🎵 أول 5 صوتيات",   callback_data="pl_aud_5"),
            InlineKeyboardButton("🎵 أول 10 صوتيات",  callback_data="pl_aud_10"),
        ],
        [InlineKeyboardButton("❌ إلغاء", callback_data="cancel")],
    ])

# ══════════════════════════════════════════════════════════════
#  📨  هاندلرات الأوامر
# ══════════════════════════════════════════════════════════════
async def cmd_start(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(u.effective_user.id):
        await u.message.reply_text("🚫 غير مصرح لك باستخدام هذا البوت.")
        return
    bump("users", u.effective_user.id)
    await u.message.reply_text(
        "🤖 *أهلاً! أنا بوت الميديا الكامل*\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "📥 *تنزيل* — أرسل أي رابط\n"
        "🎬 *فيديو* — تحويل • ضغط • قص • علامة مائية • صورة مصغرة\n"
        "🎵 *صوت* — تحويل • ضغط • استخراج من فيديو\n"
        "🖼 *صور* — تحويل • تغيير حجم\n"
        "🖼 *ستيكرات* — تحويل لصورة\n"
        "📋 *قوائم تشغيل* — تنزيل playlist كاملة\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "/help — دليل الاستخدام\n"
        "/stats — إحصائيات البوت",
        parse_mode=ParseMode.MARKDOWN
    )

async def cmd_help(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await u.message.reply_text(
        "📖 *دليل الاستخدام*\n\n"
        "🔗 *رابط فيديو عادي* → أرسله مباشرة\n"
        "📋 *رابط playlist* → أرسله وسأسألك كم تريد\n"
        "🎬 *ملف فيديو* → أرسله وستظهر خيارات التعديل\n"
        "🎵 *ملف صوت* → أرسله وستظهر خيارات التحويل\n"
        "🖼 *صورة* → أرسلها وستظهر خيارات التحويل\n"
        "🖼 *ستيكر* → أرسله وسيتحول لصورة\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "⚠️ الحد الأقصى للملف: 50MB\n"
        "✂️ لقص الفيديو: أرسله واضغط 'قص مقطع'\n"
        "💧 للعلامة المائية: أرسله واضغط 'علامة مائية'",
        parse_mode=ParseMode.MARKDOWN
    )

async def cmd_stats(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    s = load_stats()
    msg = (
        "📊 *إحصائيات البوت*\n\n"
        f"⬇️ تنزيلات: `{s.get('downloads', 0)}`\n"
        f"🔄 تحويلات: `{s.get('conversions', 0)}`\n"
        f"🗜 ضغطات:   `{s.get('compressions', 0)}`\n"
        f"👥 مستخدمون: `{len(s.get('users', []))}`"
    )
    await u.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN)

async def cmd_ban(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(u.effective_user.id):
        return
    if not ctx.args:
        await u.message.reply_text("الاستخدام: /ban <user_id>")
        return
    uid = int(ctx.args[0])
    s = load_stats()
    s.setdefault("banned", [])
    if uid not in s["banned"]:
        s["banned"].append(uid)
    save_stats(s)
    await u.message.reply_text(f"✅ تم حظر المستخدم {uid}")

async def cmd_unban(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(u.effective_user.id):
        return
    if not ctx.args:
        await u.message.reply_text("الاستخدام: /unban <user_id>")
        return
    uid = int(ctx.args[0])
    s = load_stats()
    s.get("banned", []).remove(uid) if uid in s.get("banned", []) else None
    save_stats(s)
    await u.message.reply_text(f"✅ تم رفع الحظر عن {uid}")

# ══════════════════════════════════════════════════════════════
#  📨  هاندلرات الرسائل
# ══════════════════════════════════════════════════════════════
async def guard(u: Update) -> bool:
    uid = u.effective_user.id
    s = load_stats()
    if uid in s.get("banned", []):
        await u.effective_message.reply_text("🚫 أنت محظور.")
        return False
    if not is_allowed(uid):
        await u.effective_message.reply_text("🚫 غير مصرح.")
        return False
    return True

async def handle_text(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(u): return
    text = u.message.text.strip()
    if not is_url(text):
        await u.message.reply_text("❓ أرسل رابط أو ملف، أو اضغط /help")
        return

    status = await u.message.reply_text("🔍 جاري فحص الرابط...")
    try:
        info = await asyncio.to_thread(get_info, text)
        ctx.user_data["pending_url"] = text

        # playlist؟
        if info.get("_type") == "playlist" or info.get("entries"):
            count = len(info.get("entries", []))
            await status.edit_text(
                f"📋 *قائمة تشغيل!*\n\n"
                f"📌 {info.get('title','بدون عنوان')[:50]}\n"
                f"🎞 عدد الفيديوهات: `{count}`\n\n"
                f"كم تريد تنزيل؟",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=kb_playlist(text)
            )
            return

        title    = info.get("title","بدون عنوان")[:50]
        uploader = info.get("uploader","غير معروف")
        duration = info.get("duration", 0)
        views    = info.get("view_count", 0)

        await status.edit_text(
            f"✅ *تم العثور على الفيديو!*\n\n"
            f"📌 {title}\n"
            f"👤 {uploader}\n"
            f"⏱ {fmt_duration(duration) if duration else 'غير معروف'}\n"
            f"👁 {views:,} مشاهدة\n\n"
            f"اختر نوع التنزيل:",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=kb_download()
        )
    except Exception as e:
        await status.edit_text(
            f"❌ *تعذر قراءة الرابط*\n`{str(e)[:250]}`",
            parse_mode=ParseMode.MARKDOWN
        )

async def handle_video_msg(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(u): return
    v   = u.message.video or u.message.document
    fid = v.file_id
    sz  = (v.file_size or 0) / (1024*1024)
    if sz > MAX_FILE_MB:
        await u.message.reply_text(f"❌ الملف كبير ({sz:.1f}MB) — الحد {MAX_FILE_MB}MB")
        return
    await u.message.reply_text(
        f"🎬 *فيديو مستلم* ({fmt_size(sz)})\nماذا تريد أن أفعل؟",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=kb_video_actions(fid)
    )

async def handle_audio_msg(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(u): return
    a   = u.message.audio or u.message.voice
    fid = a.file_id
    sz  = (a.file_size or 0) / (1024*1024)
    await u.message.reply_text(
        f"🎵 *صوت مستلم* ({fmt_size(sz)})\nاختر العملية:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=kb_audio_actions(fid)
    )

async def handle_photo_msg(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(u): return
    photo = u.message.photo[-1]
    fid   = photo.file_id
    await u.message.reply_text(
        "🖼 *صورة مستلمة*\nماذا تريد؟",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=kb_image_actions(fid)
    )

async def handle_document_msg(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(u): return
    doc  = u.message.document
    mime = doc.mime_type or ""
    fid  = doc.file_id
    sz   = (doc.file_size or 0) / (1024*1024)
    name = (doc.file_name or "").lower()

    if sz > MAX_FILE_MB:
        await u.message.reply_text(f"❌ الملف كبير ({sz:.1f}MB)")
        return

    if "video" in mime or any(name.endswith(e) for e in [".mp4",".mkv",".avi",".mov",".webm"]):
        await u.message.reply_text(
            f"🎬 *فيديو مستلم* ({fmt_size(sz)})\nماذا تريد؟",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=kb_video_actions(fid)
        )
    elif "audio" in mime or any(name.endswith(e) for e in [".mp3",".aac",".wav",".flac",".ogg",".m4a"]):
        await u.message.reply_text(
            f"🎵 *صوت مستلم* ({fmt_size(sz)})\nاختر العملية:",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=kb_audio_actions(fid)
        )
    elif "image" in mime or any(name.endswith(e) for e in [".png",".jpg",".jpeg",".webp",".bmp",".tiff",".heic"]):
        await u.message.reply_text(
            "🖼 *صورة مستلمة*\nماذا تريد؟",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=kb_image_actions(fid)
        )
    else:
        await u.message.reply_text("❌ نوع الملف غير مدعوم.")

async def handle_sticker_msg(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(u): return
    fid = u.message.sticker.file_id
    await u.message.reply_text(
        "🖼 *ستيكر مستلم!*\nاختر صيغة التحويل:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=kb_sticker(fid)
    )

# ══════════════════════════════════════════════════════════════
#  🔘  هاندلر الأزرار الرئيسي
# ══════════════════════════════════════════════════════════════
async def handle_callback(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q    = u.callback_query
    await q.answer()
    data = q.data

    if data == "cancel":
        await q.edit_message_text("❌ تم الإلغاء.")
        return

    # ── تنزيل عادي ───────────────────────────────────────────
    if data in ("dl_video", "dl_audio"):
        url = ctx.user_data.get("pending_url")
        if not url:
            await q.edit_message_text("⏰ انتهت الجلسة، أرسل الرابط مرة ثانية.")
            return
        audio = data == "dl_audio"
        label = "🎵 الصوت" if audio else "🎬 الفيديو بأعلى جودة"
        await q.edit_message_text(f"⬇️ جاري تنزيل {label}...\n⏳ انتظر...")
        try:
            path = await asyncio.to_thread(download_video, url, audio)
            sz   = file_size_mb(path)
            if sz > MAX_FILE_MB:
                await q.edit_message_text(f"❌ الملف كبير ({sz:.1f}MB) — جرب 'صوت فقط'")
                return
            await q.edit_message_text(f"📤 إرسال ({fmt_size(sz)})...")
            if audio:
                await q.message.reply_audio(audio=open(path,"rb"))
            else:
                await q.message.reply_video(video=open(path,"rb"), supports_streaming=True)
            await q.delete_message()
            bump("downloads", u.effective_user.id)
        except Exception as e:
            await q.edit_message_text(f"❌ *فشل التنزيل*\n`{str(e)[:300]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # ── playlist ──────────────────────────────────────────────
    if data.startswith("pl_"):
        url = ctx.user_data.get("pending_url")
        if not url:
            await q.edit_message_text("⏰ انتهت الجلسة.")
            return
        _, kind, lim = data.split("_")
        audio = kind == "aud"
        limit = int(lim)
        await q.edit_message_text(f"⬇️ جاري تنزيل أول {limit} {'صوتيات' if audio else 'فيديوهات'}...\n⏳ قد يستغرق وقتاً طويلاً")
        try:
            paths = await asyncio.to_thread(download_playlist, url, audio, limit)
            await q.edit_message_text(f"📤 إرسال {len(paths)} ملف...")
            for i, path in enumerate(paths, 1):
                try:
                    sz = file_size_mb(path)
                    if sz > MAX_FILE_MB:
                        await q.message.reply_text(f"⚠️ ملف {i} كبير ({sz:.1f}MB) — تخطي")
                        continue
                    if audio:
                        await q.message.reply_audio(audio=open(path,"rb"))
                    else:
                        await q.message.reply_video(video=open(path,"rb"), supports_streaming=True)
                except Exception as fe:
                    await q.message.reply_text(f"⚠️ فشل إرسال ملف {i}")
            await q.delete_message()
            bump("downloads", u.effective_user.id)
        except Exception as e:
            await q.edit_message_text(f"❌ *فشل التنزيل*\n`{str(e)[:300]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # ── قوائم تحويل ──────────────────────────────────────────
    if data.startswith("menu_vid_fmt_"):
        fid = data.replace("menu_vid_fmt_", "")
        await q.edit_message_text("🎬 اختر الصيغة الجديدة:", reply_markup=kb_video_formats(fid))
        return

    if data.startswith("menu_aud_fmt_"):
        fid = data.replace("menu_aud_fmt_", "")
        await q.edit_message_text("🎵 اختر الصيغة الجديدة:", reply_markup=kb_audio_formats(fid))
        return

    if data.startswith("menu_img_fmt_"):
        fid = data.replace("menu_img_fmt_", "")
        await q.edit_message_text("🖼 اختر الصيغة الجديدة:", reply_markup=kb_image_formats(fid))
        return

    # ── رجوع ─────────────────────────────────────────────────
    if data.startswith("back_vid_"):
        fid = data.replace("back_vid_", "")
        await q.edit_message_text("🎬 ماذا تريد؟", reply_markup=kb_video_actions(fid))
        return
    if data.startswith("back_aud_"):
        fid = data.replace("back_aud_", "")
        await q.edit_message_text("🎵 اختر العملية:", reply_markup=kb_audio_actions(fid))
        return
    if data.startswith("back_img_"):
        fid = data.replace("back_img_", "")
        await q.edit_message_text("🖼 ماذا تريد؟", reply_markup=kb_image_actions(fid))
        return

    # ── تحويل فيديو ──────────────────────────────────────────
    if data.startswith("cv_vid_"):
        parts = data.split("_", 4)
        fid, ext = parts[3], parts[4]
        await q.edit_message_text(f"⚙️ تحويل إلى {ext.upper()}...\n⏳ انتظر")
        try:
            tf  = await ctx.bot.get_file(fid)
            src = DOWNLOAD_DIR / f"in_{fid[:8]}.tmp"
            await tf.download_to_drive(str(src))
            out = await asyncio.to_thread(convert_video, src, ext)
            await q.edit_message_text(f"📤 إرسال ({fmt_size(file_size_mb(out))})...")
            await q.message.reply_document(document=open(out,"rb"), filename=f"converted.{ext}")
            await q.delete_message()
            bump("conversions")
        except Exception as e:
            await q.edit_message_text(f"❌ *فشل التحويل*\n`{str(e)[:300]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # ── تحويل صوت ────────────────────────────────────────────
    if data.startswith("cv_aud_"):
        parts = data.split("_", 4)
        fid, ext = parts[3], parts[4]
        await q.edit_message_text(f"⚙️ تحويل إلى {ext.upper()}...\n⏳ انتظر")
        try:
            tf  = await ctx.bot.get_file(fid)
            src = DOWNLOAD_DIR / f"in_{fid[:8]}.tmp"
            await tf.download_to_drive(str(src))
            out = await asyncio.to_thread(convert_audio, src, ext)
            await q.message.reply_audio(audio=open(out,"rb"), filename=f"converted.{ext}")
            await q.delete_message()
            bump("conversions")
        except Exception as e:
            await q.edit_message_text(f"❌ *فشل التحويل*\n`{str(e)[:300]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # ── تحويل صورة ───────────────────────────────────────────
    if data.startswith("cv_img_"):
        parts = data.split("_", 4)
        fid, ext = parts[3], parts[4]
        await q.edit_message_text(f"🖼 تحويل إلى {ext.upper()}...")
        try:
            tf  = await ctx.bot.get_file(fid)
            src = DOWNLOAD_DIR / f"in_{fid[:8]}.tmp"
            await tf.download_to_drive(str(src))
            out = await asyncio.to_thread(convert_image, src, ext)
            await q.message.reply_document(document=open(out,"rb"), filename=f"image.{ext}")
            await q.delete_message()
            bump("conversions")
        except Exception as e:
            await q.edit_message_text(f"❌ *فشل التحويل*\n`{str(e)[:200]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # ── تحويل ستيكر ──────────────────────────────────────────
    if data.startswith("cv_stk_"):
        parts = data.split("_", 4)
        fid, ext = parts[3], parts[4]
        await q.edit_message_text(f"🖼 تحويل الستيكر إلى {ext.upper()}...")
        try:
            tf  = await ctx.bot.get_file(fid)
            src = DOWNLOAD_DIR / f"stk_{fid[:8]}.webp"
            await tf.download_to_drive(str(src))
            out = await asyncio.to_thread(convert_sticker, src, ext)
            await q.message.reply_document(document=open(out,"rb"), filename=f"sticker.{ext}")
            await q.delete_message()
        except Exception as e:
            await q.edit_message_text(f"❌ فشل\n`{str(e)[:200]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # ── ضغط فيديو ────────────────────────────────────────────
    if data.startswith("compress_vid_"):
        fid = data.replace("compress_vid_", "")
        await q.edit_message_text("🗜 جاري ضغط الفيديو...\n⏳ قد يستغرق دقائق")
        try:
            tf  = await ctx.bot.get_file(fid)
            src = DOWNLOAD_DIR / f"in_{fid[:8]}.tmp"
            await tf.download_to_drive(str(src))
            out = await asyncio.to_thread(compress_video, src)
            sz  = file_size_mb(out)
            await q.edit_message_text(f"📤 إرسال ({fmt_size(sz)})...")
            await q.message.reply_video(video=open(out,"rb"), supports_streaming=True)
            await q.delete_message()
            bump("compressions")
        except Exception as e:
            await q.edit_message_text(f"❌ فشل الضغط\n`{str(e)[:300]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # ── ضغط صوت ──────────────────────────────────────────────
    if data.startswith("compress_aud_"):
        fid = data.replace("compress_aud_", "")
        await q.edit_message_text("🗜 جاري ضغط الصوت...")
        try:
            tf  = await ctx.bot.get_file(fid)
            src = DOWNLOAD_DIR / f"in_{fid[:8]}.tmp"
            await tf.download_to_drive(str(src))
            out = await asyncio.to_thread(compress_audio, src)
            await q.message.reply_audio(audio=open(out,"rb"), filename="compressed.mp3")
            await q.delete_message()
            bump("compressions")
        except Exception as e:
            await q.edit_message_text(f"❌ فشل\n`{str(e)[:200]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # ── استخراج صوت من فيديو ─────────────────────────────────
    if data.startswith("extract_aud_"):
        fid = data.replace("extract_aud_", "")
        await q.edit_message_text("🎵 جاري استخراج الصوت...")
        try:
            tf  = await ctx.bot.get_file(fid)
            src = DOWNLOAD_DIR / f"in_{fid[:8]}.tmp"
            await tf.download_to_drive(str(src))
            out = await asyncio.to_thread(extract_audio, src)
            await q.message.reply_audio(audio=open(out,"rb"), filename="audio.mp3")
            await q.delete_message()
            bump("conversions")
        except Exception as e:
            await q.edit_message_text(f"❌ فشل\n`{str(e)[:200]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # ── صورة مصغرة ───────────────────────────────────────────
    if data.startswith("thumb_"):
        fid = data.replace("thumb_", "")
        await q.edit_message_text("🖼 جاري استخراج الصورة المصغرة...")
        try:
            tf  = await ctx.bot.get_file(fid)
            src = DOWNLOAD_DIR / f"in_{fid[:8]}.tmp"
            await tf.download_to_drive(str(src))
            out = await asyncio.to_thread(get_video_thumbnail, src)
            await q.message.reply_photo(photo=open(out,"rb"), caption="🖼 الصورة المصغرة")
            await q.delete_message()
        except Exception as e:
            await q.edit_message_text(f"❌ فشل\n`{str(e)[:200]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # ── علامة مائية — طلب النص ───────────────────────────────
    if data.startswith("watermark_"):
        fid = data.replace("watermark_", "")
        ctx.user_data["wm_file_id"] = fid
        await q.edit_message_text("💧 أرسل النص الذي تريد وضعه كعلامة مائية:")
        ctx.user_data["state"] = "wait_wm"
        return

    # ── قص فيديو — طلب وقت البداية ──────────────────────────
    if data.startswith("trim_vid_"):
        fid = data.replace("trim_vid_", "")
        ctx.user_data["trim_file_id"] = fid
        ctx.user_data["state"] = "wait_trim_start"
        await q.edit_message_text(
            "✂️ *قص الفيديو*\n\nأرسل وقت البداية بالصيغة:\n`MM:SS` أو `HH:MM:SS`\n\nمثال: `00:30` أو `1:30:00`",
            parse_mode=ParseMode.MARKDOWN
        )
        return

    # ── تغيير حجم صورة ───────────────────────────────────────
    if data.startswith("resize_img_"):
        fid = data.replace("resize_img_", "")
        ctx.user_data["resize_file_id"] = fid
        ctx.user_data["state"] = "wait_resize"
        await q.edit_message_text(
            "📐 *تغيير حجم الصورة*\n\nأرسل الأبعاد بالصيغة:\n`عرض x ارتفاع`\n\nمثال: `1280x720`",
            parse_mode=ParseMode.MARKDOWN
        )
        return

# ══════════════════════════════════════════════════════════════
#  💬  هاندلر النصوص المنتظرة (state machine)
# ══════════════════════════════════════════════════════════════
async def handle_state_text(u: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(u): return
    state = ctx.user_data.get("state")
    text  = u.message.text.strip()

    # انتظار نص العلامة المائية
    if state == "wait_wm":
        fid = ctx.user_data.get("wm_file_id")
        ctx.user_data.pop("state", None)
        status = await u.message.reply_text("💧 جاري إضافة العلامة المائية...")
        try:
            tf  = await ctx.bot.get_file(fid)
            src = DOWNLOAD_DIR / f"in_{fid[:8]}.tmp"
            await tf.download_to_drive(str(src))
            out = await asyncio.to_thread(add_watermark, src, text)
            await u.message.reply_video(video=open(out,"rb"), supports_streaming=True)
            await status.delete()
        except Exception as e:
            await status.edit_text(f"❌ فشل\n`{str(e)[:300]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # انتظار وقت بداية القص
    if state == "wait_trim_start":
        ctx.user_data["trim_start"] = text
        ctx.user_data["state"] = "wait_trim_end"
        await u.message.reply_text(
            f"✅ البداية: `{text}`\n\nالآن أرسل وقت النهاية:",
            parse_mode=ParseMode.MARKDOWN
        )
        return

    # انتظار وقت نهاية القص
    if state == "wait_trim_end":
        fid   = ctx.user_data.get("trim_file_id")
        start = ctx.user_data.get("trim_start")
        ctx.user_data.pop("state", None)
        status = await u.message.reply_text(f"✂️ قص من `{start}` إلى `{text}`...", parse_mode=ParseMode.MARKDOWN)
        try:
            tf  = await ctx.bot.get_file(fid)
            src = DOWNLOAD_DIR / f"in_{fid[:8]}.tmp"
            await tf.download_to_drive(str(src))
            out = await asyncio.to_thread(trim_video, src, start, text)
            await u.message.reply_video(video=open(out,"rb"), supports_streaming=True)
            await status.delete()
            bump("conversions")
        except Exception as e:
            await status.edit_text(f"❌ فشل القص\n`{str(e)[:300]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # انتظار أبعاد تغيير حجم الصورة
    if state == "wait_resize":
        fid = ctx.user_data.get("resize_file_id")
        ctx.user_data.pop("state", None)
        match = re.match(r"(\d+)\s*[xX×]\s*(\d+)", text)
        if not match:
            await u.message.reply_text("❌ صيغة خاطئة، مثال: `1280x720`", parse_mode=ParseMode.MARKDOWN)
            return
        w, h = int(match.group(1)), int(match.group(2))
        status = await u.message.reply_text(f"📐 تغيير الحجم إلى {w}×{h}...")
        try:
            tf  = await ctx.bot.get_file(fid)
            src = DOWNLOAD_DIR / f"in_{fid[:8]}.tmp"
            await tf.download_to_drive(str(src))
            out = await asyncio.to_thread(resize_image, src, w, h)
            await u.message.reply_document(document=open(out,"rb"), filename=f"resized_{w}x{h}.png")
            await status.delete()
        except Exception as e:
            await status.edit_text(f"❌ فشل\n`{str(e)[:200]}`", parse_mode=ParseMode.MARKDOWN)
        return

    # مش في state → عامل كرابط
    await handle_text(u, ctx)

# ══════════════════════════════════════════════════════════════
#  ⚠️  معالج الأخطاء
# ══════════════════════════════════════════════════════════════
async def error_handler(update: object, ctx: ContextTypes.DEFAULT_TYPE):
    logger.error(f"Error: {ctx.error}", exc_info=True)
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text("⚠️ حدث خطأ، حاول مرة ثانية.")

# ══════════════════════════════════════════════════════════════
#  🚀  تشغيل البوت
# ══════════════════════════════════════════════════════════════
def main():
    print("🚀 جاري تشغيل البوت v3...")
    app = Application.builder().token(BOT_TOKEN).build()

    # أوامر
    app.add_handler(CommandHandler("start",  cmd_start))
    app.add_handler(CommandHandler("help",   cmd_help))
    app.add_handler(CommandHandler("stats",  cmd_stats))
    app.add_handler(CommandHandler("ban",    cmd_ban))
    app.add_handler(CommandHandler("unban",  cmd_unban))

    # رسائل ملفات
    app.add_handler(MessageHandler(filters.VIDEO,                  handle_video_msg))
    app.add_handler(MessageHandler(filters.AUDIO | filters.VOICE, handle_audio_msg))
    app.add_handler(MessageHandler(filters.PHOTO,                  handle_photo_msg))
    app.add_handler(MessageHandler(filters.Document.ALL,           handle_document_msg))
    app.add_handler(MessageHandler(filters.Sticker.ALL,            handle_sticker_msg))

    # نصوص (روابط + states)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_state_text))

    # أزرار
    app.add_handler(CallbackQueryHandler(handle_callback))

    # أخطاء
    app.add_error_handler(error_handler)

    print("✅ البوت v3 شغال وجاهز!")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
