import asyncio
import collections
from difflib import SequenceMatcher
import functools
import hashlib
import html
import io
import json
import logging
import logging.handlers
import math
import os
import random
import re
import time
from urllib.parse import quote as urlquote
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from html.parser import HTMLParser
from yarl import URL
from types import SimpleNamespace

from pyrogram import Client, StopPropagation, enums, filters, idle, raw
from pyrogram.errors import (
    FloodWait,
    InputUserDeactivated,
    MessageNotModified,
    PeerIdInvalid,
    RPCError,
    UserIsBlocked,
    UserNotParticipant,
)
from pyrogram.types import (
    BotCommand,
    BotCommandScopeChat,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
)

from .names import best_title
from . import poster, trending
from .i18n import LANGS, detect_lang, tr
from . import i18n_extra  # noqa: F401  (adds the texts of the new features to i18n)
from . import moviedb
from . import trendlists  # 3:4 posters + trending sections
from .quality import LANG_NAMES, LANG_ORDER, ORDER as QUALITY_ORDER, file_meta
from .translit import phon, phonetic_rank, to_latin
from .storage import MongoStore, MultiMongoStore, SqliteStore

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("bookbot")
IST = timezone(timedelta(hours=5, minutes=30))

from . import buttonfix  # noqa: F401

class RingHandler(logging.Handler):
    """Keeps the latest log lines in memory, so /logs can send them to the log group."""

    def __init__(self, capacity: int = 3000):
        super().__init__()
        self.lines = collections.deque(maxlen=capacity)
        self.errors = collections.deque(maxlen=800)  # warnings + errors (with tracebacks)

    def emit(self, record):
        try:
            line = self.format(record)
            self.lines.append(line)
            if record.levelno >= logging.WARNING:
                self.errors.append(line)
        except Exception:
            pass


_log_fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
_log_fmt.converter = lambda secs: datetime.fromtimestamp(secs, IST).timetuple()  # log times are IST
RING = RingHandler()
RING.setFormatter(_log_fmt)
logging.getLogger().addHandler(RING)
_log_file = os.environ.get("LOG_FILE", "bot.log").strip()
if _log_file and _log_file.lower() != "off":  # also written to a file (1 MB x 3 files)
    try:
        _fh = logging.handlers.RotatingFileHandler(_log_file, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        _fh.setFormatter(_log_fmt)
        logging.getLogger().addHandler(_fh)
    except Exception:
        pass
START_TIME = time.time()


# ----------------------------------------------------------------------------
# CONFIG (everything comes from environment variables, see .env.example)
# ----------------------------------------------------------------------------
def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def env_bool(name: str, default: str) -> bool:
    return env(name, default).lower() in ("1", "true", "yes")


API_ID = int(env("API_ID", "0"))
API_HASH = env("API_HASH")
BOT_TOKEN = env("BOT_TOKEN")
DB_CHANNEL = int(env("DB_CHANNEL", "0"))
ADMINS = [int(x) for x in env("ADMINS").replace(",", " ").split() if x.lstrip("-").isdigit()]
# env wale ADMINS = owners. /addadmin se jude admin bhi yahan aa jate hain.
ALL_ADMINS = set(ADMINS)

# Database: provide MONGO_URI so data survives restarts (recommended)
def load_mongo_uris():
    """MONGO_URI, MONGO_URI_1 ... MONGO_URI_10: any number from 1 to 10 works (gaps are fine)."""
    keys = ["MONGO_URI"] + [f"MONGO_URI_{i}" for i in range(1, 11)]
    uris = []
    for key in keys:
        value = env(key)
        if value and value not in uris:
            uris.append(value)
    return uris[:10]


MONGO_URIS = load_mongo_uris()
MONGO_LIMIT_MB = int(env("MONGO_LIMIT_MB", "450") or 450)  # a database is "full" at this size
MONGO_DB_NAME = env("MONGO_DB_NAME", "bookbot")
DB_PATH = env("DB_PATH", "files.db")  # only used when MONGO_URI is not set

# Auto-forward: new messages/files from these groups are copied to DB_CHANNEL automatically
SOURCE_GROUPS = [int(x) for x in env("SOURCE_GROUPS").replace(",", " ").split() if x.lstrip("-").isdigit()]
FORWARD_ALL = env_bool("FORWARD_ALL", "false")  # true = forward text messages too

# Files in the DB channel get indexed as soon as the bot starts
AUTO_INDEX_ON_START = env_bool("AUTO_INDEX_ON_START", "true")
# If the bot can't post in the DB channel, give the last message id here for scanning
DB_LAST_MESSAGE_ID = int(env("DB_LAST_MESSAGE_ID", "0") or 0)

BOT_NAME = env("BOT_NAME", "MOVIE HUB Bot")
OWNER_USERNAME = env("OWNER_USERNAME").lstrip("@")
SUPPORT_USERNAME = env("SUPPORT_USERNAME").lstrip("@")
UPDATES_CHANNEL = env("UPDATES_CHANNEL").lstrip("@")
POST_CHANNEL = env("POST_CHANNEL")  # poster wale posts is channel par
TREND_HOUR = int(env("TREND_HOUR", "20") or 20)  # IST, -1 = auto band
START_PIC = env("START_PIC")  # optional default welcome photo (admin can override with /setstart)

# Shown in the About page ("CREATOR") and in every file caption ("Powered by ...")
CREATOR_NAME = env("CREATOR_NAME", "AR/Axiom")
BOT_VERSION = env("BOT_VERSION", "v2.5.0 [Beta]")
HOSTED_ON = env("HOSTED_ON", "RAILWAY")

# AUTO DELETE = 2 minutes (fixed here, the AUTO_DELETE_SECONDS variable of Railway/.env is not used any more).
# Search results, files, info cards ... are deleted after this time. 0 = off.
AUTO_DELETE_SECONDS = 120
RESULTS_PER_PAGE = int(env("RESULTS_PER_PAGE", "8"))

# ---- Movie info + poster (free APIs without a key, see moviedb.py. TMDB is not used any more)
POSTER_ON_SEARCH = env_bool("POSTER_ON_SEARCH", "true")  # poster + rating on the search result page
INFO_TIMEOUT = float(env("INFO_TIMEOUT", "3.5") or 3.5)  # seconds a search waits for the info API

# ---- Search behaviour
# true = if files with exactly the typed name exist ("Money Heist"), only those are shown (not "Money Heist Korea")
EXACT_FIRST = env_bool("EXACT_FIRST", "true")
# true = when nothing matches, also show files that contain only ONE of the typed words (looser, "related" results)
FUZZY_SEARCH = env_bool("FUZZY_SEARCH", "false")
# true = only the files whose NAME is the typed name (Pathaan -> only Pathaan). false = the old loose search
STRICT_SEARCH = env_bool("STRICT_SEARCH", "true")
# true = when nothing has the typed name, show up to 3 "Did you mean" buttons
SUGGESTIONS = env_bool("DID_YOU_MEAN", "true")

# ---- Movie requests: how many pending requests one user may have
REQUEST_LIMIT = int(env("REQUEST_LIMIT", "10") or 10)

# ---- Premium plan (optional). Admins give it with /addpremium.
# FREE_DAILY_LIMIT: files per day for free users (0 = unlimited for everybody)
FREE_DAILY_LIMIT = int(env("FREE_DAILY_LIMIT", "0") or 0)
# Refer & Earn: every REFER_COUNT invited users give REFER_DAYS of premium (0 = off)
REFER_COUNT = int(env("REFER_COUNT", "3") or 0)
REFER_DAYS = int(env("REFER_DAYS", "3") or 0)
PREMIUM_NO_AUTODELETE = env_bool("PREMIUM_NO_AUTODELETE", "true")  # premium users keep their files
PREMIUM_SKIP_JOIN = env_bool("PREMIUM_SKIP_JOIN", "false")  # premium users don't need the force-join channels

# Text added at the end of every file name (buttons + caption), before the extension. "" = off
FILE_TAG = env("FILE_TAG", "[@OVN3RS]")
# 0 = the tag is only shown in buttons/caption. A number (MB) = files up to this size are re-uploaded with
# the new real file name (slower, uses bandwidth). Bigger files keep their name, the caption has the tag.
RENAME_MAX_MB = int(env("RENAME_MAX_MB", "0") or 0)
# A user may do at most FLOOD_LIMIT searches in FLOOD_WINDOW seconds (admins are free). 0 = off
FLOOD_LIMIT = int(env("FLOOD_LIMIT", "8") or 0)
FLOOD_WINDOW = int(env("FLOOD_WINDOW", "20") or 20)

# Optional: custom text. You can use {mention} {first_name} {bot_name} {minutes}
START_TEXT_ENV = env("START_TEXT").replace("\\n", "\n")
JOIN_TEXT_ENV = env("JOIN_TEXT").replace("\\n", "\n")


def parse_chat(value):
    value = str(value).strip()
    if value.lstrip("-").isdigit():
        return int(value)
    return value.lstrip("@")


def load_force_channels():
    """Reads CHANNEL_1 ... CHANNEL_10.

    CHANNEL_n      = @username or -100xxxxxxxxxx (numeric id)
    CHANNEL_n_LINK = invite link (required for private channels, optional for public ones)
    """
    channels = []
    for i in range(1, 11):
        raw = env(f"CHANNEL_{i}")
        if not raw:
            continue
        ref = parse_chat(raw)
        link = env(f"CHANNEL_{i}_LINK")
        if not link and isinstance(ref, str):
            link = f"https://t.me/{ref}"
        if not link:
            log.warning("CHANNEL_%s is private, please also set CHANNEL_%s_LINK.", i, i)
        channels.append({"n": i, "ref": ref, "link": link})
    return channels


ENV_CHANNELS = load_force_channels()

# Group where a notification is sent whenever someone starts the bot.
# LOG_GROUP not set -> the first SOURCE_GROUPS group is used.
_log_raw = env("LOG_GROUP")
LOG_GROUP = parse_chat(_log_raw) if _log_raw else (SOURCE_GROUPS[0] if SOURCE_GROUPS else 0)

# Auto-reply group: user messages are mirrored here, movie requests (not available) and
# "file sent to user" cards go here, and admins can answer users with /sent.
# AUTO_REPLY_GROUP not set -> same group as LOG_GROUP.
_auto_raw = env("AUTO_REPLY_GROUP")
AUTO_GROUP = parse_chat(_auto_raw) if _auto_raw else LOG_GROUP
# false = messages of admins/owners are not mirrored (true is handy while testing with your own account)
MIRROR_ADMINS = env_bool("MIRROR_ADMIN_MESSAGES", "false")

# GROUPS (no list to maintain): in a group where the bot is ADMIN everybody can use /start /help /language
# /search (and plain text search). In a group where the bot is NOT admin only /start works, and it asks
# for admin rights. Owner/admin commands work in private chat and in LOG_GROUP / AUTO_REPLY_GROUP only.
# true = a normal text message in a group (where the bot is admin) is also searched; the bot stays silent
# when nothing is found.
GROUP_TEXT_SEARCH = env_bool("GROUP_TEXT_SEARCH", "true")
# true = plain /start always shows the language buttons first (false = only the first time)
ASK_LANGUAGE_ON_START = env_bool("ASK_LANGUAGE_ON_START", "true")

if not (API_ID and API_HASH and BOT_TOKEN and DB_CHANNEL):
    raise SystemExit("API_ID, API_HASH, BOT_TOKEN and DB_CHANNEL are required (see .env).")

app = Client(
    "bookbot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN,
    parse_mode=enums.ParseMode.HTML,
)
BOT_USERNAME = ""

if len(MONGO_URIS) > 1:
    store = MultiMongoStore(MONGO_URIS, MONGO_DB_NAME, MONGO_LIMIT_MB)
elif MONGO_URIS:
    store = MongoStore(MONGO_URIS[0], MONGO_DB_NAME)
else:
    store = SqliteStore(DB_PATH)
    log.warning(
        "MONGO_URI is not set, using SQLite. On Heroku/Railway/Render the data may be lost after a "
        "restart. Provide MONGO_URI for permanent data."
    )


# ----------------------------------------------------------------------------
# HELPERS
# ----------------------------------------------------------------------------
LINE = "━━━━━━━━━━━━━━━━━━"

# Link preview off (new-style option, replaces disable_web_page_preview)
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)

# Colored buttons (Bot API 9.4+). Needs PyroTGFork (see requirements.txt)
_BS = getattr(enums, "ButtonStyle", None)
BLUE = _BS.PRIMARY if _BS else None
GREEN = _BS.SUCCESS if _BS else None
RED = _BS.DANGER if _BS else None


def btn(text: str, style=None, **kw) -> InlineKeyboardButton:
    """InlineKeyboardButton with optional color. Falls back to a normal button if unsupported."""
    if style is not None:
        try:
            return InlineKeyboardButton(text, style=style, **kw)
        except TypeError:
            log.warning("This pyrogram version has no button colors, using normal button.")
    return InlineKeyboardButton(text, **kw)


def esc(text) -> str:
    return html.escape(str(text or ""), quote=False)


def norm(text: str) -> str:
    return re.sub(r"[._\-\[\]\(\)]+", " ", text or "").lower().strip()


def human(size) -> str:
    size = float(size or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}TB"


def file_icon(title: str) -> str:
    t = (title or "").lower()
    if t.endswith(".pdf"):
        return "📕"
    if t.endswith((".epub", ".mobi", ".azw3")):
        return "📚"
    if t.endswith((".doc", ".docx", ".odt")):
        return "📄"
    if t.endswith((".ppt", ".pptx")):
        return "📊"
    if t.endswith((".txt", ".rtf")):
        return "📝"
    if t.endswith((".zip", ".rar", ".7z")):
        return "🗜"
    if t.endswith((".mp4", ".mkv", ".avi", ".mov", ".webm")):
        return "🎬"
    if t.endswith((".mp3", ".m4a", ".ogg", ".wav", ".flac")):
        return "🎵"
    return "📁"


def tagged(title: str) -> str:
    """File name with the tag at its end: 'KGF 1080p.mkv' -> 'KGF 1080p [@OVN3RS].mkv'."""
    title = title or ""
    if not FILE_TAG or FILE_TAG.lower() in title.lower():
        return title
    base, dot, ext = title.rpartition(".")
    if dot and base and 1 <= len(ext) <= 5 and ext.isalnum():
        return f"{base} {FILE_TAG}.{ext}"
    return f"{title} {FILE_TAG}"


def split_ext(title: str):
    """'Pathaan.2023.mkv' -> ('Pathaan.2023', 'mkv')"""
    title = title or ""
    base, dot, ext = title.rpartition(".")
    if dot and base and 1 <= len(ext) <= 5 and ext.isalnum():
        return base, ext
    return title, ""


def pretty_name(title: str) -> str:
    """'Pathaan.2023.1080p.WEB-DL.Hindi.mkv' -> 'Pathaan 2023 1080p WEB-DL Hindi' (readable, no extension)."""
    base, _ = split_ext(title)
    base = re.sub(r"(?<!\d)(\d)\.(\d)(?!\d)|\.|_+", lambda m: m.group(0) if m.group(1) else " ", base)  # DDP5.1 stays
    return re.sub(r"\s+", " ", base).strip()


def caption_name(title: str) -> str:
    """Name shown in the caption of a sent file: readable, tag before the extension word."""
    _, ext = split_ext(title)
    name = pretty_name(title)
    if FILE_TAG and FILE_TAG.lower() not in name.lower():
        name += f" {FILE_TAG}"
    return name + (f" {ext.lower()}" if ext else "")


def button_name(title: str, limit: int = 40) -> str:
    """Name for a button: readable, shortened in the middle of the name, the tag always stays visible at the end."""
    name = pretty_name(title)
    if not FILE_TAG:
        return name[:limit]
    name = name.replace(FILE_TAG, "").strip()
    room = max(limit - len(FILE_TAG) - 1, 8)
    if len(name) > room:
        name = name[: room - 1].rstrip() + "…"
    return f"{name} {FILE_TAG}"


def progress_bar(done: int, total: int, width: int = 8) -> str:
    total = max(total, 1)
    filled = round(width * done / total)
    return "▰" * filled + "▱" * (width - filled)


def fmt_uptime(seconds: float) -> str:
    seconds = int(seconds)
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d}d")
    if h or d:
        parts.append(f"{h}h")
    parts.append(f"{m}m")
    return " ".join(parts)


def minutes() -> int:
    return max(AUTO_DELETE_SECONDS // 60, 1)


# ---- premium message style: Telegram quote blocks (the pink-bar boxes) + "Powered by" line
def quote(text: str, expandable: bool = False) -> str:
    """Wraps text in a Telegram quote block. expandable=True = long block that the user can open/close."""
    return f"<blockquote expandable>{text}</blockquote>" if expandable else f"<blockquote>{text}</blockquote>"


def owner_link(label: str = None) -> str:
    """Creator name, a link to the owner when OWNER_USERNAME is set."""
    label = esc(label or CREATOR_NAME)
    if OWNER_USERNAME:
        return f'<a href="https://t.me/{OWNER_USERNAME}">{label}</a>'
    return label


# small own texts for the premium style (English is used when a language has no entry)
PT = {
    "en": {
        "vlc": "Use VLC Player to avoid sound issues &amp; switch languages",
        "powered": "Powered by",
        "join": "Join channel",
        # buttons
        "b_latest": "Latest",
        "b_random": "Surprise Me",
        "b_wl": "Watchlist",
        "b_hist": "History",
        "b_myreq": "My Requests",
        "b_share": "Share Bot",
        "b_save": "Save",
        "b_report": "Report",
        "b_roll": "Roll Again",
        "b_clear": "Clear All",
        # pages
        "latest_title": "Latest Uploads",
        "latest_sub": "Newest files added to the library. Tap a file to get it.",
        "latest_empty": "No files in the library yet.",
        "rnd_title": "Surprise Me",
        "rnd_sub": "Random picks from the library. Tap a file to get it, or roll again.",
        "wl_title": "My Watchlist",
        "wl_tap": "Tap a title to search it, tap 🗑 to remove it.",
        "wl_empty": "Your watchlist is empty. Tap the ❤️ button under a movie card or a file to save a title.",
        "wl_added": "Added to your watchlist ✅",
        "wl_dup": "Already in your watchlist ❤️",
        "wl_full": "Your watchlist is full ({n}). Remove a title first.",
        "hist_title": "Recent Searches",
        "hist_tap": "Tap a name to search it again.",
        "hist_empty": "No searches yet. Send a movie name to start.",
        "myreq_title": "My Requests",
        "myreq_note": "You get a message here as soon as the file is added.",
        "myreq_empty": "You have no pending requests. Use /request movie name.",
        "rep_sent": "Report sent to the admins. Thank you! 🙏",
        "rep_dup": "You already reported this file. The admins will check it.",
        "share_text": "Find any movie or series in seconds with this bot!",
        "total_dl": "Total downloads",
        "lang_lbl": "Language",
        "top_title": "Top Searches",
        "help_more": (
            "🆕 /latest - newest uploads\n"
            "🎲 /random - surprise me\n"
            "❤️ /watchlist - my saved titles\n"
            "🕘 /history - recent searches\n"
            "📝 /myrequests - my pending requests"
        ),
    },
    "hi": {
        "vlc": "आवाज़ की दिक्कत से बचने और भाषा बदलने के लिए VLC Player इस्तेमाल करें",
        "powered": "Powered by",
        "join": "चैनल जॉइन करें",
        "b_latest": "नई फ़ाइलें",
        "b_random": "सरप्राइज़",
        "b_wl": "वॉचलिस्ट",
        "b_hist": "हिस्ट्री",
        "b_myreq": "मेरी रिक्वेस्ट",
        "b_share": "बॉट शेयर करें",
        "b_save": "सेव",
        "b_report": "रिपोर्ट",
        "b_roll": "फिर से",
        "b_clear": "सब हटाएँ",
        "latest_title": "नई अपलोड फ़ाइलें",
        "latest_sub": "लाइब्रेरी में अभी जुड़ी नई फ़ाइलें। फ़ाइल पाने के लिए टैप करें।",
        "latest_empty": "लाइब्रेरी में अभी कोई फ़ाइल नहीं है।",
        "rnd_title": "सरप्राइज़ मी",
        "rnd_sub": "लाइब्रेरी से रैंडम पसंद। फ़ाइल पाने के लिए टैप करें या फिर से चुनें।",
        "wl_title": "मेरी वॉचलिस्ट",
        "wl_tap": "सर्च करने के लिए नाम पर टैप करें, हटाने के लिए 🗑 दबाएँ।",
        "wl_empty": "आपकी वॉचलिस्ट खाली है। मूवी कार्ड या फ़ाइल के नीचे ❤️ बटन दबाकर नाम सेव करें।",
        "wl_added": "वॉचलिस्ट में जोड़ दिया ✅",
        "wl_dup": "यह पहले से वॉचलिस्ट में है ❤️",
        "wl_full": "वॉचलिस्ट भर गई है ({n})। पहले कोई नाम हटाएँ।",
        "hist_title": "हाल की सर्च",
        "hist_tap": "दोबारा सर्च करने के लिए नाम पर टैप करें।",
        "hist_empty": "अभी कोई सर्च नहीं। मूवी का नाम भेजकर शुरू करें।",
        "myreq_title": "मेरी रिक्वेस्ट",
        "myreq_note": "फ़ाइल जुड़ते ही आपको यहीं मैसेज मिल जाएगा।",
        "myreq_empty": "आपकी कोई पेंडिंग रिक्वेस्ट नहीं है। /request मूवी का नाम लिखें।",
        "rep_sent": "रिपोर्ट एडमिन को भेज दी गई। धन्यवाद! 🙏",
        "rep_dup": "आप इस फ़ाइल की रिपोर्ट पहले ही कर चुके हैं। एडमिन देखेंगे।",
        "share_text": "इस बॉट से कोई भी मूवी या सीरीज़ सेकंडों में पाएँ!",
        "total_dl": "कुल डाउनलोड",
        "lang_lbl": "भाषा",
        "top_title": "टॉप सर्च",
        "help_more": (
            "🆕 /latest - नई अपलोड फ़ाइलें\n"
            "🎲 /random - सरप्राइज़ मी\n"
            "❤️ /watchlist - मेरी सेव की हुई लिस्ट\n"
            "🕘 /history - हाल की सर्च\n"
            "📝 /myrequests - मेरी पेंडिंग रिक्वेस्ट"
        ),
    },
}


def ptr(lang: str, key: str, **kw) -> str:
    text = PT.get(lang, {}).get(key) or PT["en"][key]
    return text.format(**kw) if kw else text


def powered_by(lang: str = "en") -> str:
    """'⚡ Powered by AR/Axiom · Join channel' quote block (shown in files, welcome, about)."""
    text = f"⚡ {ptr(lang, 'powered')} <b>{owner_link()}</b>"
    if UPDATES_CHANNEL:
        text += f' · <b><a href="https://t.me/{UPDATES_CHANNEL}">{ptr(lang, "join")}</a></b>'
    return quote(text)


def audio_tags(langs) -> str:
    """{'hin', 'kan'} -> '#Hindi #Kannada' (in the order of quality.LANG_ORDER)."""
    return " ".join("#" + LANG_NAMES[c].replace(" ", "") for c in LANG_ORDER if c in langs)


def rank_icon(i: int) -> str:
    return {1: "🥇", 2: "🥈", 3: "🥉"}.get(i, f"{i}.")


# ----------------------------------------------------------------------------
# ADMINS (env owners + admins added with /addadmin)
# ----------------------------------------------------------------------------
def is_admin_id(user_id: int) -> bool:
    return user_id in ALL_ADMINS


async def _admin_check(_, __, m):
    return bool(getattr(m, "from_user", None)) and m.from_user.id in ALL_ADMINS


# live filter: /addadmin ke turant baad naya admin commands chala sakta hai
admin_filter = filters.create(_admin_check)

# sirf env wale owners (/addadmin, /deladmin ke liye)
owner_filter = filters.user(ADMINS)

# Log / auto-reply groups (usernames are turned into ids when the bot starts, see resolve_groups)
ADMIN_GROUPS = {g for g in (LOG_GROUP, AUTO_GROUP) if isinstance(g, int) and g}

_admin_cache: dict = {}  # group id -> (is the bot admin there?, time it was checked)


async def bot_is_admin(client, chat_id: int) -> bool:
    """Is the bot an admin of this group? (cached; refreshed when the bot's status changes)"""
    now = time.time()
    hit = _admin_cache.get(chat_id)
    if hit and now - hit[1] < (300 if hit[0] else 20):
        return hit[0]
    try:
        me = await client.get_chat_member(chat_id, "me")
        ok = me.status in (enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER)
    except Exception:
        ok = False
    if len(_admin_cache) > 2000:
        _admin_cache.clear()
    _admin_cache[chat_id] = (ok, now)
    return ok


async def _in_admin_groups(_, __, m):
    return bool(getattr(m, "chat", None)) and m.chat.id in ADMIN_GROUPS


async def _bot_admin_here(_, client, m):
    return bool(getattr(m, "chat", None)) and await bot_is_admin(client, m.chat.id)


async def _bot_not_admin_here(_, client, m):
    return bool(getattr(m, "chat", None)) and not await bot_is_admin(client, m.chat.id)


async def _search_group(_, client, m):  # plain-text search: groups where the bot is admin, never the log groups
    return bool(getattr(m, "chat", None)) and m.chat.id not in ADMIN_GROUPS and await bot_is_admin(client, m.chat.id)


# admin_place: private chat + log/auto-reply group
# user_place : private chat + every group where the bot is admin
admin_place = filters.private | filters.create(_in_admin_groups)
group_admin = filters.group & filters.create(_bot_admin_here)
group_not_admin = filters.group & filters.create(_bot_not_admin_here)
user_place = filters.private | group_admin


async def resolve_groups():
    """Turns @usernames of the log / auto-reply groups into ids."""
    global LOG_GROUP, AUTO_GROUP

    async def to_id(ref):
        if not ref or isinstance(ref, int):
            return ref
        try:
            return (await app.get_chat(ref)).id
        except Exception as e:
            log.warning("Could not find group %s (%s). Is the bot a member?", ref, e)
            return ref

    LOG_GROUP = await to_id(LOG_GROUP)
    AUTO_GROUP = await to_id(AUTO_GROUP)
    ADMIN_GROUPS.clear()
    ADMIN_GROUPS.update(g for g in (LOG_GROUP, AUTO_GROUP) if isinstance(g, int) and g)


async def load_admins():
    raw = await store.get_meta("extra_admins", "")
    ALL_ADMINS.update(int(x) for x in raw.split() if x.lstrip("-").isdigit())


async def save_admins():
    extra = sorted(ALL_ADMINS - set(ADMINS))
    await store.set_meta("extra_admins", " ".join(map(str, extra)))


_known_users = set()


async def register_user(user_id: int) -> bool:
    """Saves the user. Returns True if this user is new."""
    is_new = user_id not in _known_users
    await store.add_user(user_id)
    _known_users.add(user_id)
    return is_new


# ----------------------------------------------------------------------------
# PREMIUM PLAN (optional): admins give it with /addpremium <user> <days>.
# Perks (all configurable in .env): no daily download limit, files are not auto-deleted,
# no flood limit, optionally no force-join. FREE_DAILY_LIMIT=0 means nobody has a daily limit.
# ----------------------------------------------------------------------------
PREMIUM: dict = {}  # user id -> unix time when the premium ends
_usage: dict = {}  # user id -> (day, files sent that day)


def is_premium(user_id: int) -> bool:
    return PREMIUM.get(user_id, 0) > time.time()


async def load_premium():
    raw = await store.get_meta("premium", "")
    for part in raw.split():
        uid, _, until = part.partition(":")
        if uid.isdigit() and until.isdigit():
            PREMIUM[int(uid)] = float(until)


async def save_premium():
    now = time.time()
    for uid in [u for u, until in PREMIUM.items() if until <= now]:
        PREMIUM.pop(uid, None)  # expired plans are forgotten
    await store.set_meta("premium", " ".join(f"{u}:{int(t)}" for u, t in sorted(PREMIUM.items())))


def _today() -> str:
    return datetime.now(IST).strftime("%Y%m%d")


def downloads_today(user_id: int) -> int:
    day, count = _usage.get(user_id, ("", 0))
    return count if day == _today() else 0


def count_download(user_id: int):
    if len(_usage) > 20000:
        _usage.clear()
    _usage[user_id] = (_today(), downloads_today(user_id) + 1)


def limit_reached(user_id: int) -> bool:
    """True when a FREE user has used up today's downloads (admins and premium users never)."""
    if FREE_DAILY_LIMIT <= 0 or user_id in ALL_ADMINS or is_premium(user_id):
        return False
    return downloads_today(user_id) >= FREE_DAILY_LIMIT


# ----------------------------------------------------------------------------
# REFER & EARN: a referral counts only for a brand new user, after he passes force-join.
# ----------------------------------------------------------------------------
_refer_lock = asyncio.Lock()


def refer_enabled() -> bool:
    return REFER_COUNT > 0 and REFER_DAYS > 0


async def remember_referrer(user_id: int, referrer: int):
    """Call BEFORE the new user is saved."""
    if not refer_enabled() or referrer == user_id:
        return
    if await store.has_user(user_id) or await store.get_meta(f"ref_done:{user_id}"):
        return
    if await store.has_user(referrer):
        await store.set_meta(f"ref_pending:{user_id}", str(referrer))


async def confirm_referral(client: Client, user_id: int):
    """Counts a waiting referral and gives the reward."""
    if not refer_enabled():
        return
    async with _refer_lock:
        referrer = await store.get_meta(f"ref_pending:{user_id}")
        if not referrer or await store.get_meta(f"ref_done:{user_id}"):
            return
        referrer = int(referrer)
        await store.set_meta(f"ref_done:{user_id}", "1")
        await store.set_meta(f"ref_pending:{user_id}", "")
        count = int(await store.get_meta(f"ref_count:{referrer}", "0")) + 1
        await store.set_meta(f"ref_count:{referrer}", str(count))
        rewarded = count % REFER_COUNT == 0
        if rewarded:
            PREMIUM[referrer] = max(PREMIUM.get(referrer, 0), time.time()) + REFER_DAYS * 86400
            await save_premium()
    text = (
        f"🎉 You earned <b>{REFER_DAYS} days of Premium</b>!"
        if rewarded
        else f"👥 A friend joined with your link. {REFER_COUNT - count % REFER_COUNT} more for your reward."
    )
    try:
        await client.send_message(referrer, text)
    except Exception as e:
        log.info("Could not tell referrer %s: %s", referrer, e)


async def refer_view(user_id: int, lang: str, with_home: bool = False):
    count = int(await store.get_meta(f"ref_count:{user_id}", "0"))
    link = f"https://t.me/{BOT_USERNAME}?start=ref{user_id}"
    text = (
        f"🎁 <b>Refer &amp; Earn</b>\n{LINE}\n"
        f"Invite {REFER_COUNT} new friends and get <b>{REFER_DAYS} days of Premium</b>.\n\n"
        f"🔗 Your link:\n<code>{link}</code>\n\n"
        f"👥 Friends joined: <b>{count}</b>\n"
        f"⏭ Next reward in: <b>{REFER_COUNT - count % REFER_COUNT}</b>"
    )
    share = "https://t.me/share/url?url=" + urlquote(link, safe="")
    rows = [[InlineKeyboardButton("📤 Share my link", url=share)]]
    if with_home:
        rows.append([InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")])
    return text, InlineKeyboardMarkup(rows)


@app.on_message(filters.command("refer") & user_place)
async def refer_cmd(_, m: Message):
    if not m.from_user or not refer_enabled():
        return
    text, kb = await refer_view(m.from_user.id, await lang_of(m.from_user))
    await m.reply(text, reply_markup=kb, quote=True, link_preview_options=NO_PREVIEW)


@app.on_callback_query(filters.regex(r"^refer$"))
async def refer_cb(_, cq: CallbackQuery):
    await cq.answer()
    text, kb = await refer_view(cq.from_user.id, await lang_of(cq.from_user), with_home=True)
    await edit(cq.message, text, kb)


@app.on_callback_query(filters.regex(r"^more$"))
async def more_cb(_, cq: CallbackQuery):
    await cq.answer()
    lang = await lang_of(cq.from_user)
    await edit(cq.message, welcome_text(cq.from_user, lang), more_keyboard(lang))


async def log_start(client: Client, user, is_new: bool):
    """Sends a 'user started the bot' card to LOG_GROUP."""
    if not LOG_GROUP:
        return
    ist = timezone(timedelta(hours=5, minutes=30))
    when = datetime.now(ist).strftime("%d %b %Y, %I:%M %p IST")
    text = (
        ("🆕 <b>New User Started The Bot</b>\n" if is_new else "👋 <b>User Started The Bot</b>\n")
        + LINE
        + "\n"
        + quote(
            f"👤 <b>Name</b> : {user.mention}\n"
            f"🆔 <b>ID</b> : <code>{user.id}</code>\n"
            f"🔗 <b>Username</b> : {('@' + esc(user.username)) if user.username else 'none'}\n"
            f"🕒 <b>Time</b> : {when}\n"
            f"👥 <b>Total users</b> : <b>{await store.count_users()}</b>"
        )
    )
    group_text(LOG_GROUP, text)


# ---- everything that goes to the groups is sent through one queue (in order, flood-safe)
_log_queue = None


async def _log_worker():
    while True:
        fn = await _log_queue.get()
        try:
            try:
                await fn()
            except FloodWait as e:
                await asyncio.sleep(e.value + 1)
                await fn()
        except Exception as e:
            log.warning("Could not send to the group (%s). Is the bot added there?", e)
        await asyncio.sleep(0.4)


def enqueue_group(fn):
    """fn = a function without arguments that returns the coroutine to run."""
    if _log_queue is None:
        return
    try:
        _log_queue.put_nowait(fn)
    except asyncio.QueueFull:
        log.warning("Group queue is full, dropping a message")


def group_text(chat, text: str, kb=None):
    if chat:
        enqueue_group(lambda: app.send_message(chat, text, link_preview_options=NO_PREVIEW, reply_markup=kb))


def now_ist() -> str:
    ist = timezone(timedelta(hours=5, minutes=30))
    return datetime.now(ist).strftime("%d %b %Y, %I:%M %p IST")


def user_tag(user) -> str:
    uname = f"@{esc(user.username)}" if user.username else "no username"
    return f"👤 {user.mention} ┃ {uname}\n🆔 ID: <code>{user.id}</code>"


_NO_CAPTION_TYPES = ("sticker", "video_note", "contact", "location", "venue", "poll", "dice", "game")


def mirror_user_message(m: Message):
    """Copies a message of a user into the auto-reply group (with the user's name + id on top)."""
    if not AUTO_GROUP:
        return
    head = user_tag(m.from_user)
    if m.text:
        body = f"{head}\n{LINE}\n💬 {esc(m.text)[:3500]}"
        enqueue_group(lambda: app.send_message(AUTO_GROUP, body, link_preview_options=NO_PREVIEW))
        return
    kind = str(m.media.name).lower().replace("_", " ") if m.media else "message"
    if any(getattr(m, t, None) for t in _NO_CAPTION_TYPES):
        note = f"{head}\n{LINE}\n📎 sent a <b>{kind}</b>"
        enqueue_group(lambda: app.send_message(AUTO_GROUP, note, link_preview_options=NO_PREVIEW))
        enqueue_group(lambda: m.copy(AUTO_GROUP))
        return
    cap = esc(m.caption)[:700] if m.caption else ""
    caption = f"{head}\n{LINE}\n📎 <b>{kind}</b>" + (f"\n{cap}" if cap else "")
    enqueue_group(lambda: m.copy(AUTO_GROUP, caption=caption))


_req_seen: dict = {}


def log_movie_request(user, query: str, explicit: bool = False):
    """Movie not found -> card in the auto-reply group (same user + same name only once per 10 min).

    explicit=True: the user pressed the Request button / used /request (always logged)."""
    if not AUTO_GROUP:
        return
    key = (user.id, norm(query))
    now = time.time()
    if not explicit and now - _req_seen.get(key, 0) < 600:
        return
    _req_seen[key] = now
    if len(_req_seen) > 3000:
        for k in sorted(_req_seen, key=_req_seen.get)[:1500]:
            _req_seen.pop(k, None)
    head = (
        "📝 <b>Movie Request</b> ┃ ✅ <b>Saved, the user gets a message when it is added</b>\n"
        if explicit
        else "📝 <b>Movie Request</b> ┃ ❌ <b>Not Available</b>\n"
    )
    group_text(
        AUTO_GROUP,
        head
        + LINE
        + f"\n{user_tag(user)}\n"
        + quote(f"🎬 <b>Requested</b> : <i>{esc(query[:100])}</i>\n🕒 <b>Time</b> : {now_ist()}")
        + "\n💡 <i>Reply to this message with</i> <code>/sent your text</code> "
        "<i>(or send a file with the caption</i> <code>/sent</code><i>) to answer this user.</i>",
        rq_card_keyboard(query) if explicit else None,
    )


def log_file_sent(user, title: str, size: int):
    if not AUTO_GROUP:
        return
    group_text(
        AUTO_GROUP,
        "✅ <b>File Sent To This User</b>\n"
        + LINE
        + f"\n{user_tag(user)}\n"
        + quote(
            f"{file_icon(title)} <b>{esc(title[:150])}</b>\n"
            f"💾 <b>Size</b> : <b>{human(size)}</b>\n"
            f"🕒 <b>Time</b> : {now_ist()}"
        ),
    )


_tasks = set()
_err_seen: dict = {}


def safe(fn):
    """Handler wrapper: an error is logged with its traceback, sent to the admins (once per 5 minutes
    for the same error) and the user gets a short message instead of silence."""

    @functools.wraps(fn)
    async def wrapper(client, update, *args, **kwargs):
        try:
            return await fn(client, update, *args, **kwargs)
        except Exception as e:
            if type(e).__name__ in ("StopPropagation", "ContinuePropagation"):
                raise
            log.exception("Error in %s", fn.__name__)
            key = (fn.__name__, type(e).__name__, str(e)[:80])
            if time.time() - _err_seen.get(key, 0) > 300:
                _err_seen[key] = time.time()
                card = f"⚠️ <b>Error in {esc(fn.__name__)}</b>\n{esc(type(e).__name__)}: {esc(str(e)[:400])}\n🕒 {now_ist()}"
                try:
                    await notify_admins(card)
                except Exception:
                    pass
                group_text(LOG_GROUP, card)
            try:
                user = getattr(update, "from_user", None)
                lang = await lang_of(user) if user else "en"
                if type(update).__name__ == "CallbackQuery":
                    await update.answer(tr(lang, "a_filefail"), show_alert=True)
                else:
                    await update.reply(tr(lang, "a_filefail"), quote=True)
            except Exception:
                pass

    return wrapper


def schedule_delete(*messages: Message, delay: int = None):
    """Deletes the messages after `delay` seconds (auto-delete)."""
    delay = AUTO_DELETE_SECONDS if delay is None else delay
    if delay <= 0:
        return

    async def _job():
        await asyncio.sleep(delay)
        for msg in messages:
            try:
                await msg.delete()
            except Exception:
                pass

    task = asyncio.create_task(_job())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def schedule_file_delete(client: Client, sent: Message, user, lang: str, msg_id: int, title: str):
    """After the auto-delete time: the file is deleted, then the user gets a notice with a button that
    sends the same file again."""
    delay = AUTO_DELETE_SECONDS
    if delay <= 0:
        return

    async def _job():
        await asyncio.sleep(delay)
        try:
            await sent.delete()
        except Exception:
            pass
        try:
            await client.send_message(
                user.id,
                f"🗑 <b>{tr(lang, 'a_deleted')}</b>\n"
                + LINE
                + "\n"
                + quote(
                    f"{file_icon(title)} {esc(tagged(title)[:150])}\n"
                    f"⏳ {tr(lang, 'f_autodel', minutes=minutes())}"
                )
                + "\n"
                + powered_by(lang),
                reply_markup=InlineKeyboardMarkup(
                    [[btn(f"🔄 {tr(lang, 'b_again')}", GREEN, callback_data=f"again|{msg_id}")]]
                ),
                link_preview_options=NO_PREVIEW,
            )
        except Exception as e:
            log.warning("Could not send the 'file deleted' notice to %s (%s)", user.id, e)

    task = asyncio.create_task(_job())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def plain_len(text: str) -> int:
    return len(re.sub(r"<[^>]+>", "", text or ""))


def cq_chat_id(cq) -> int:
    """Chat id of a button press. cq.message is None for old/inaccessible messages: use the user's DM."""
    msg = getattr(cq, "message", None)
    chat = getattr(msg, "chat", None) if msg else None
    return chat.id if chat else cq.from_user.id


async def cq_delete(cq):
    """Deletes the message of a button press (nothing happens when the message is not accessible)."""
    msg = getattr(cq, "message", None)
    if msg is None:
        return False
    try:
        await msg.delete()
        return True
    except Exception:
        return False


# buttons that still work when their message is gone (they only need the user, not the message)
_NO_MESSAGE_OK = ("lg|", "again|", "get|", "recheck", "noop", "wf|", "rp|", "wa|")


async def edit(msg: Message, text: str, kb=None):
    """Edits a text message or a photo caption.

    A photo caption can only be 1024 characters long. When the new text is longer (for example
    the Help page of an admin) the photo message is replaced by a normal text message.
    """
    if msg is None:  # old / inaccessible message (callback_query.message is None)
        return
    has_media = bool(msg.photo or msg.video or msg.animation or msg.document)
    try:
        if has_media and plain_len(text) > 1024:
            await msg.reply(text, reply_markup=kb, quote=False, link_preview_options=NO_PREVIEW)
            try:
                await msg.delete()
            except Exception:
                pass
        elif has_media:
            await msg.edit_caption(text, reply_markup=kb)
        else:
            await msg.edit_text(text, reply_markup=kb, link_preview_options=NO_PREVIEW)
    except MessageNotModified:
        pass
    except Exception as e:
        log.warning("Could not edit the message (%s), sending a new one", e)
        try:
            await msg.reply(text, reply_markup=kb, quote=False, link_preview_options=NO_PREVIEW)
        except Exception as e2:
            log.error("Could not send the message either: %s", e2)


# ----------------------------------------------------------------------------
# LANGUAGE: every user has his own language (chosen on /start, changeable with /language)
# ----------------------------------------------------------------------------
_user_lang: dict = {}


async def lang_of(user) -> str:
    """Language of a user: his choice -> his Telegram language -> English."""
    lg = _user_lang.get(user.id)
    if lg:
        return lg
    saved = await store.get_meta(f"lang:{user.id}", "")
    lg = saved if saved in LANGS else detect_lang(getattr(user, "language_code", None))
    if len(_user_lang) > 5000:
        _user_lang.clear()
    _user_lang[user.id] = lg
    return lg


async def lang_of_id(user_id: int) -> str:
    """Language of a user we only know by id (a saved choice, else English)."""
    lg = _user_lang.get(user_id) or await store.get_meta(f"lang:{user_id}", "")
    return lg if lg in LANGS else "en"


async def has_chosen_lang(user_id: int) -> bool:
    return (await store.get_meta(f"lang:{user_id}", "")) in LANGS


async def set_lang(user_id: int, code: str):
    await store.set_meta(f"lang:{user_id}", code)
    _user_lang[user_id] = code


def lang_pick_text() -> str:
    return (
        "🌐 <b>Choose your language</b>\n"
        + LINE
        + "\n"
        + quote(
            f"🌍 <b>{tr('hi', 'lang_title')}</b>\n"
            f"🌍 <b>{tr('ar', 'lang_title')}</b>\n"
            f"🌍 <b>{tr('ru', 'lang_title')}</b>"
        )
    )


def lang_keyboard():
    items = list(LANGS.items())
    rows = []
    for i in range(0, len(items), 2):
        rows.append(
            [
                InlineKeyboardButton(f"{flag} {name}", callback_data=f"lg|{code}")
                for code, (name, flag) in items[i:i + 2]
            ]
        )
    return InlineKeyboardMarkup(rows)


# ----------------------------------------------------------------------------
# UI: texts + buttons (premium style: emoji + quote blocks)
# ----------------------------------------------------------------------------
def welcome_text(user, lang: str = "en") -> str:
    if START_TEXT_ENV:  # a custom text from .env is used for every language
        return START_TEXT_ENV.format(
            mention=user.mention,
            first_name=esc(user.first_name),
            bot_name=esc(BOT_NAME),
            minutes=minutes(),
        )
    return (
        f"✨ <b>{esc(BOT_NAME)}</b> ✨\n"
        + LINE
        + f"\n👋 {tr(lang, 'hello', mention=user.mention)}\n\n"
        + f"🎬 <b>{tr(lang, 'send_name')}</b>\n"
        + f"💡 <i>{tr(lang, 'tip')}</i> <code>Coolie</code>\n\n"
        + quote(f"📥 {tr(lang, 'f_delivery')}\n⏳ {tr(lang, 'f_autodel', minutes=minutes())}")
        + "\n"
        + powered_by(lang)
    )


def help_text(is_admin: bool, is_owner: bool = False, lang: str = "en") -> str:
    text = (
        f"📖 <b>{tr(lang, 'how_title')}</b>\n"
        + LINE
        + "\n"
        + quote(
            f"1️⃣ {tr(lang, 'step1')}\n"
            f"2️⃣ {tr(lang, 'step2')}\n"
            f"3️⃣ {tr(lang, 'step3', minutes=minutes())}"
        )
        + f"\n💡 <b>{tr(lang, 'tips_title')}</b>\n"
        + quote(
            f"• {tr(lang, 'tip1')}\n"
            f"• {tr(lang, 'tip2')}\n"
            f"• {tr(lang, 'tip3')}\n"
            f"• {tr(lang, 'tip4')} <code>KGF </code>"
        )
    )
    text += f"\n✨ <b>{tr(lang, 'cmds_title')}</b>\n" + quote(tr(lang, "help_cmds") + "\n" + ptr(lang, "help_more") + ptr(lang, "help_more2"))
    if is_admin:  # admin / owner commands stay in English
        text += (
            "\n👑 <b>Admin Commands</b>\n"
            + quote(
                "/admin - admin panel with buttons\n"
                "/stats - bot statistics\n"
                "/broadcast - message everyone (reply to a message or add text)\n"
                "/index - index new files (<code>/index full</code> = full scan)\n"
                "/addchannel - add a force-join channel\n"
                "/delchannel - remove a channel\n"
                "/channels - list channels and their status\n"
                "/setstart - set the start image (send a photo with caption or reply to a photo)\n"
                "/delstart - remove the start image\n"
                "/admins - list admins\n"
                "/diag - check the bot (database, channels, movie info API, sending a test file)\n"
                "/logs - send the latest logs + all errors to the log group (<code>/logs 800</code>, <code>/logs errors</code>)\n"
                "/ban /unban /banned - block a user from the bot (reply, id or @username)\n"
                "/ping - is the bot alive\n"
                "/sent - send a message/file to a user (<code>/sent user_id text</code>, or reply to a file)\n"
                "/addpremium - give premium (<code>/addpremium user_id 30</code> = 30 days, or reply to the user)\n"
                "/delpremium - remove premium\n"
                "/premiums - list premium users\n"
                "/requests - requests manager (remove unwanted requests with buttons, tell the users)\n"
                "/topsearch - most searched names (since the last restart)\n"
                "/trendmissing - released titles of the trending lists that are not in your bot yet",
                expandable=True,
            )
        )
    if is_owner:
        text += (
            "\n🔱 <b>Owner Commands</b>\n"
            + quote(
                "/addadmin - add an admin\n"
                "/deladmin - remove an admin\n"
                "/del - file manager: search or ids, tick the files, delete (<code>/del name</code>, <code>/del 12 15 20-30</code>)\n"
                "/dups - find the same file saved twice and delete the copies\n"
                "/dbset - set the database channel (<code>/dbset -100...</code>)\n"
                "/emoji - premium emoji (<code>/emoji pack link</code>, <code>/emoji mode auto|on|off</code>)\n"
                "/aremojis - make ONE emoji pack of all the premium emoji this bot uses (+ backup file)",
                expandable=True,
            )
        )
    return text


async def about_text(lang: str = "en") -> str:
    """About page in the same style as the reference bot: ▸ MY NAME / CREATOR / LIBRARY ... in a quote block."""
    files = await store.count_files()
    users = await store.count_users()
    database = "MONGO DB" if store.persistent else "SQLITE"
    lines = [
        f"▸ <b>MY NAME</b> : {esc(BOT_NAME)}",
        f"▸ <b>CREATOR</b> : <b>{owner_link()}</b>",
        "▸ <b>LIBRARY</b> : PYROGRAM",
        "▸ <b>LANGUAGE</b> : PYTHON",
        f"▸ <b>DATA BASE</b> : {database}",
        f"▸ <b>HOSTED ON</b> : {esc(HOSTED_ON.upper())}",
        f"▸ <b>BUILD STATUS</b> : {esc(BOT_VERSION)}",
    ]
    if BOT_USERNAME:
        lines.insert(1, f"▸ <b>USERNAME</b> : @{BOT_USERNAME}")
    return (
        f"ℹ️ <b>{tr(lang, 'about_title')}</b>\n"
        + LINE
        + "\n"
        + quote("\n".join(lines))
        + "\n"
        + quote(
            f"📁 <b>{tr(lang, 'files')}</b> : <b>{files}</b>  ┃  👥 <b>{tr(lang, 'users')}</b> : <b>{users}</b>\n"
            f"⏳ {tr(lang, 'f_autodel', minutes=minutes())}"
        )
        + f"\n❤️ <i>{tr(lang, 'motto')}</i>\n"
        + powered_by(lang)
    )


def link_buttons(lang: str = "en"):
    row = []
    if UPDATES_CHANNEL:
        row.append(InlineKeyboardButton(f"📢 {tr(lang, 'b_updates')}", url=f"https://t.me/{UPDATES_CHANNEL}"))
    if SUPPORT_USERNAME:
        row.append(btn(f"💬 {tr(lang, 'b_support')}", BLUE, url=f"https://t.me/{SUPPORT_USERNAME}"))
    return row


def share_button(lang: str = "en"):
    """URL button that opens Telegram's share sheet with the bot link."""
    if not BOT_USERNAME:
        return None
    url = (
        "https://t.me/share/url?url=" + urlquote(f"https://t.me/{BOT_USERNAME}", safe="")
        + "&text=" + urlquote(ptr(lang, "share_text"), safe="")
    )
    return InlineKeyboardButton(f"📤 {ptr(lang, 'b_share')}", url=url)


def home_keyboard(lang: str = "en"):
    """Short main menu. Everything else is under More."""
    rows = [
        [
            btn(f"🔥 {tr(lang, 'b_trending')}", GREEN, callback_data="trend"),
            btn(f"🆕 {ptr(lang, 'b_latest')}", BLUE, callback_data="latest"),
        ],
        [
            btn(f"🎲 {ptr(lang, 'b_random')}", GREEN, callback_data="rnd"),
            btn(f"❤️ {ptr(lang, 'b_wl')}", BLUE, callback_data="wl"),
        ],
        [btn(f"💎 {tr(lang, 'plan_title')}", GREEN, callback_data="plan")],
    ]
    if refer_enabled():
        rows[-1].append(btn("🎁 Refer & Earn", BLUE, callback_data="refer"))
    rows.append([InlineKeyboardButton("☰ More", callback_data="more")])
    return InlineKeyboardMarkup(rows)


def more_keyboard(lang: str = "en"):
    rows = [
        [
            btn(f"📖 {tr(lang, 'b_help')}", BLUE, callback_data="help"),
            btn(f"ℹ️ {tr(lang, 'b_about')}", GREEN, callback_data="about"),
        ],
        [
            InlineKeyboardButton(f"🕘 {ptr(lang, 'b_hist')}", callback_data="hist"),
            InlineKeyboardButton(f"📝 {ptr(lang, 'b_myreq')}", callback_data="myreq"),
        ],
    ]
    share = share_button(lang)
    if share:
        rows.append([share])
    links = link_buttons(lang)
    if links:
        rows.append(links)
    if OWNER_USERNAME:
        rows.append([btn(f"👑 {tr(lang, 'b_owner')}", GREEN, url=f"https://t.me/{OWNER_USERNAME}")])
    rows.append([InlineKeyboardButton(f"🌐 {tr(lang, 'b_lang')}", callback_data="lang")])
    rows.append([InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")])
    return InlineKeyboardMarkup(rows)


def back_keyboard(lang: str = "en"):
    return InlineKeyboardMarkup([[InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")]])


def file_keyboard(lang: str = "en", msg_id: int = None):
    rows = []
    if msg_id:  # ❤️ save the title to the watchlist, 🚨 tell the admins that the file is broken
        rows.append(
            [
                btn(f"❤️ {ptr(lang, 'b_save')}", BLUE, callback_data=f"wf|{msg_id}"),
                InlineKeyboardButton(f"🚨 {ptr(lang, 'b_report')}", callback_data=f"rp|{msg_id}"),
            ]
        )
    row = link_buttons(lang)
    if OWNER_USERNAME:
        row.append(btn(f"👑 {tr(lang, 'b_owner')}", GREEN, url=f"https://t.me/{OWNER_USERNAME}"))
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(rows) if rows else None


async def send_welcome(client: Client, chat_id: int, user, lang: str = "en"):
    text = welcome_text(user, lang)
    kb = home_keyboard(lang)
    pic = await store.get_meta("start_pic", "") or START_PIC
    if pic:
        try:
            return await client.send_photo(chat_id, pic, caption=text, reply_markup=kb)
        except Exception as e:
            log.warning("Could not send start pic (%s), sending text instead", e)
    return await client.send_message(chat_id, text, reply_markup=kb, link_preview_options=NO_PREVIEW)


# ----------------------------------------------------------------------------
# FORCE JOIN
# ----------------------------------------------------------------------------
async def get_force_channels():
    """Env channels + channels added via /addchannel (merged by slot number)."""
    merged = {c["n"]: c for c in ENV_CHANNELS}
    for slot, ref, link in await store.get_channels():
        if not ref:  # slot removed via /delchannel
            merged.pop(slot, None)
            continue
        merged[slot] = {"n": slot, "ref": parse_chat(ref), "link": link}
    return [merged[k] for k in sorted(merged)]


async def not_joined(client: Client, user_id: int):
    if PREMIUM_SKIP_JOIN and is_premium(user_id):
        return []  # premium users don't have to join the channels
    missing = []
    for ch in await get_force_channels():
        try:
            member = await client.get_chat_member(ch["ref"], user_id)
            if member.status in (enums.ChatMemberStatus.LEFT, enums.ChatMemberStatus.BANNED):
                missing.append(ch)
        except UserNotParticipant:
            missing.append(ch)
        except RPCError as e:
            # Bot is not admin in the channel or the channel is wrong: don't block the user
            log.error("Could not check channel %s (%s). Make the bot an admin there.", ch["ref"], e)
    return missing


async def join_view(missing, lang: str = "en"):
    """(text, keyboard) - join screen with progress."""
    total = len(await get_force_channels())
    joined = max(total - len(missing), 0)
    if JOIN_TEXT_ENV:  # a custom text from .env is used for every language
        text = JOIN_TEXT_ENV
    else:
        text = (
            f"🔒 <b>{tr(lang, 'locked')}</b>\n"
            + LINE
            + "\n"
            + quote(f"{tr(lang, 'join_msg', n=len(missing))}")
            + f"\n📊 {tr(lang, 'progress')}: {progress_bar(joined, total)} <b>{joined}/{total}</b>\n"
            + f"👇 {tr(lang, 'after_join')}"
        )
    rows = []
    for ch in missing:
        if ch["link"]:
            rows.append([btn(f"📢 {tr(lang, 'b_join')} {ch['n']}  ↗", BLUE, url=ch["link"])])
    rows.append([btn(f"✅ {tr(lang, 'b_joined')}", GREEN, callback_data="recheck")])
    return text, InlineKeyboardMarkup(rows)


# ----------------------------------------------------------------------------
# PREMIUM EMOJI (Telegram custom emoji) in every message and on every button
#
# Telegram rule (Bot API 9.4): a bot may use custom emoji in the messages it sends directly to private chats,
# groups and supergroups when the OWNER of the bot has Telegram Premium. Not in channels.
#
# How it works here (everything is inside bot.py):
#   * BUILTIN_PREMIUM_EMOJI below = ready custom emoji ids (dark / light theme friendly icon packs), so premium
#     emoji work from the first start without any setup
#   * at the first start the bot also loads DEFAULT_EMOJI_PACKS from Telegram and fills every emoji that the
#     built-in list does not have (saved in the database, /emoji reload loads them again)
#   * every outgoing HTML text gets custom-emoji entities automatically (the normal emoji stays as fallback)
#   * the first emoji of every button text becomes the button icon (icon_custom_emoji_id)
#   * mode auto = premium emoji unless we know that the owner has NO Premium; /emoji mode on|off|auto
#   * if Telegram ever rejects a message because of the custom emoji, it is sent again with normal emoji,
#     and after 3 such cases the premium emoji switch themselves off (admins are told)
#   * /emoji test sends a test message and tells you if Telegram really showed the premium emoji
# ----------------------------------------------------------------------------
def _bare(emoji: str) -> str:
    """Emoji without the variation selector (❤️ and ❤ are the same key)."""
    return (emoji or "").replace("\ufe0f", "")


# <<BUILTIN: custom emoji ids of the public pack 'tgiosicons' (Telegram iOS icons, they take the colour of the
# theme, so they look good in dark mode) + 🔥 from 'RestrictedEmoji' + 🚀 from 'AdaptiveStatus'
_BUILTIN_PAIRS = [
    ("📁", "6037475557082403885"), ("📂", "6039630677182254664"), ("📄", "6034969813032374911"),
    ("🗑", "6039522349517115015"), ("📥", "6041730074376410123"), ("📤", "6039573425268201570"),
    ("📢", "6021418126061605425"), ("📣", "6039450962865688331"), ("🔊", "6039454987250044861"),
    ("🔔", "6039486778597970865"), ("🎞", "5944777041709633960"), ("❤️", "6037533152593842454"),
    ("📖", "6037286673010660132"), ("🔎", "6032850693348399258"), ("🔍", "6032850693348399258"),
    ("🔒", "6037249452824072506"), ("👤", "6032994772321309200"), ("👥", "6032609071373226027"),
    ("💬", "6030784887093464891"), ("💡", "5891120964468480450"), ("💤", "5983401171501454028"),
    ("⚡", "5884428842780594914"), ("🔄", "5769248574499983619"), ("✨", "5778226250149532337"),
    ("📦", "5778672437122045013"), ("🆕", "5895669571058142797"), ("👑", "5805553606635559688"),
    ("⭐", "6028338546736107668"), ("🎁", "5773677501825945508"), ("🎭", "6032625495328165724"),
    ("🗣", "6032653721853234759"), ("🎯", "6032949275732742941"), ("🏠", "6042137469204303531"),
    ("📺", "6039391078136681499"), ("📈", "5938539885907415367"), ("📊", "5936143551854285132"),
    ("🌐", "5776233299424843260"), ("💎", "5776023601941582822"), ("📅", "5890937706803894250"),
    ("🚫", "5938215362473496448"), ("🔗", "6028171274939797252"), ("➕", "6032924188828767321"),
    ("ℹ️", "6028435952299413210"), ("❗", "6030563507299160824"), ("▶️", "5773626993010546707"),
    ("⬅️", "5960671702059848143"), ("➡️", "5895383238473421210"), ("📎", "6039451237743595514"),
    ("🖼", "6030466823290360017"), ("🤖", "6030400221232501136"), ("🥇", "6037428784888549034"),
    ("🎉", "6041731551845159060"), ("👋", "6041921818896372382"), ("✅", "5774022692642492953"),
    ("❌", "6030757850274336631"), ("⚙️", "5904258298764334001"), ("🗂", "5766994197705921104"),
    ("🎛", "5776424837786374634"), ("📝", "5920046907782074235"), ("🔁", "6030657343744644592"),
    ("🎥", "5886579539064132088"), ("1️⃣", "5794164805065514131"), ("2️⃣", "5794085322400733645"),
    ("3️⃣", "5794280000383358988"), ("🔥", "5420315771991497307"), ("🚀", "5316571734604790521"),
    # look-alike icons for emoji that the icon pack does not have (the pack loader may replace them)
    ("🎬", "5886579539064132088"), ("⏳", "5891211339170326418"), ("🕘", "5775896410780079073"),
    ("🕒", "5775896410780079073"), ("⚠️", "6030563507299160824"), ("🌍", "5776233299424843260"),
    ("🌏", "5776233299424843260"), ("📕", "6037286673010660132"), ("📚", "6037286673010660132"),
    ("🗜", "5778672437122045013"), ("🎵", "6037364759811068375"), ("🗄", "5766994197705921104"),
    ("📜", "6034969813032374911"), ("⏱️", "6037268453759389862"),
]
BUILTIN_PREMIUM_EMOJI = {_bare(k): v for k, v in _BUILTIN_PAIRS}
# BUILTIN>>

# public emoji packs that are loaded once to fill the emoji that BUILTIN_PREMIUM_EMOJI does not have
# (RestrictedEmoji = the animated version of the normal emoji: 🎬 🎲 🍿 ⏳ 👇 💾 ...)
DEFAULT_EMOJI_PACKS = ["tgiosicons", "AdaptiveStatus", "RestrictedEmoji"]

_TAG_SPLIT = re.compile(r"(<[^>]*>)")
_NO_EMOJI_TAGS = re.compile(r"<(code|pre|emoji)[\s>]", re.I)
_NO_EMOJI_ENTITIES = ("MessageEntityCode", "MessageEntityPre", "MessageEntityCustomEmoji")


class PremiumEmoji:
    def __init__(self):
        mode = env("PREMIUM_EMOJI", "auto").lower()
        self.mode = mode if mode in ("auto", "on", "off") else "auto"
        self.map = dict(BUILTIN_PREMIUM_EMOJI)  # emoji (no FE0F) -> custom emoji id
        self.admin_premium = {}  # owner/admin id -> has Telegram Premium (seen in updates / get_users)
        self.tripped = False  # switched off after Telegram rejected the custom emoji
        self.failures = 0
        self.button_icons = None  # does this library accept icon_custom_emoji_id? (None = not checked)
        self._regex = None
        self.rebuild()

    @property
    def owner_premium(self):
        """True / False, None = unknown (the owners did not write to the bot yet and could not be read)."""
        return any(self.admin_premium.values()) if self.admin_premium else None

    @property
    def active(self) -> bool:
        if self.tripped or self._regex is None or self.mode == "off":
            return False
        if self.mode == "on":
            return True
        return self.owner_premium is not False  # auto: only a known "no Premium" turns it off

    def rebuild(self):
        keys = sorted((k for k in self.map if k and not k.isascii()), key=len, reverse=True)
        if not keys:
            self._regex = None
            return
        parts = ["\ufe0f?".join(re.escape(c) for c in k) + "\ufe0f?" for k in keys]
        self._regex = re.compile("|".join(parts))

    def add_entities(self, result):
        """Parser result {'message', 'entities'} -> the same with a custom-emoji entity on every mapped emoji.
        Returns None when the result has an unexpected shape."""
        if not isinstance(result, dict):
            return None
        message, entities = result.get("message"), result.get("entities")
        if not isinstance(message, str) or not isinstance(entities, list):
            return None
        blocked = [
            (e.offset, e.offset + e.length) for e in entities if type(e).__name__ in _NO_EMOJI_ENTITIES
        ]
        added = []
        for m in self._regex.finditer(message):
            cid = self.map.get(_bare(m.group(0)))
            if not cid:
                continue
            start = len(message[:m.start()].encode("utf-16-le", "surrogatepass")) // 2
            length = len(m.group(0).encode("utf-16-le", "surrogatepass")) // 2
            if any(start < end and start + length > begin for begin, end in blocked):
                continue
            added.append(raw.types.MessageEntityCustomEmoji(offset=start, length=length, document_id=int(cid)))
            if len(added) >= 90:  # Telegram allows about 100 custom emoji per message
                break
        if added:
            result["entities"] = sorted(entities + added, key=lambda e: e.offset)
        return result

    def _repl(self, m):
        s = m.group(0)
        cid = self.map.get(_bare(s))
        return f'<emoji id="{cid}">{s}</emoji>' if cid else s

    def apply(self, text: str) -> str:
        """Fallback way: HTML text -> the same text with <emoji id=...> around every mapped emoji."""
        if not text or not self.active:
            return text
        out, skip = [], 0
        for part in _TAG_SPLIT.split(text):
            if part.startswith("<") and part.endswith(">"):
                if _NO_EMOJI_TAGS.match(part):
                    skip += 1
                elif re.match(r"</(code|pre|emoji)\s*>", part, re.I):
                    skip = max(skip - 1, 0)
                out.append(part)
            elif skip or not part:
                out.append(part)
            else:
                out.append(self._regex.sub(self._repl, part))
        return "".join(out)

    def leading(self, text: str):
        """Button text: ('custom emoji id', 'text without its first emoji') or (None, text)."""
        if not self.active:
            return None, text
        m = self._regex.match(text or "")
        if not m:
            return None, text
        cid = self.map.get(_bare(m.group(0)))
        rest = text[m.end():].lstrip()
        return (cid, rest) if cid and rest else (None, text)  # a button must keep some text


PE = PremiumEmoji()


def install_premium_emoji_hooks():
    """One hook for all texts (the HTML parser) and one for all buttons: nothing else in the bot has to change."""
    try:
        from pyrogram.parser import html as _html_parser

        _orig_parse = _html_parser.HTML.parse

        async def _parse(self, text, *args, **kwargs):
            result = await _orig_parse(self, text, *args, **kwargs)
            if not PE.active:
                return result
            try:
                out = PE.add_entities(result)
                if out is not None:
                    return out
                return await _orig_parse(self, PE.apply(text), *args, **kwargs)  # other parser: <emoji> tags
            except Exception as e:
                log.warning("Premium emoji could not be applied (%s)", e)
                return result

        _html_parser.HTML.parse = _parse
    except Exception as e:
        log.warning("Premium emoji: text hook not installed (%s)", e)

    try:
        import inspect

        _orig_init = InlineKeyboardButton.__init__
        try:
            PE.button_icons = "icon_custom_emoji_id" in inspect.signature(_orig_init).parameters
        except Exception:
            PE.button_icons = None

        def _init(self, text, *args, **kwargs):
            if PE.active and PE.button_icons is not False and "icon_custom_emoji_id" not in kwargs:
                cid, rest = PE.leading(text)
                if cid:
                    try:
                        return _orig_init(self, rest, *args, icon_custom_emoji_id=cid, **kwargs)
                    except TypeError:  # this library version has no button icons: keep the normal emoji
                        PE.button_icons = False
            return _orig_init(self, text, *args, **kwargs)

        InlineKeyboardButton.__init__ = _init
    except Exception as e:
        log.warning("Premium emoji: button hook not installed (%s)", e)


def strip_custom_emoji(request) -> bool:
    """Removes the custom emoji from a raw send/edit request. True if something was removed."""
    changed = False
    try:
        entities = getattr(request, "entities", None)
        if entities:
            keep = [x for x in entities if not isinstance(x, raw.types.MessageEntityCustomEmoji)]
            if len(keep) != len(entities):
                request.entities = keep
                changed = True
        markup = getattr(request, "reply_markup", None)
        for row in getattr(markup, "rows", None) or []:
            for button in getattr(row, "buttons", None) or []:
                style = getattr(button, "style", None)
                if style is not None and getattr(style, "icon", None):
                    style.icon = None
                    changed = True
    except Exception as e:
        log.warning("Could not strip the custom emoji (%s)", e)
    return changed


def install_emoji_guard(client):
    """If Telegram refuses a message because of the custom emoji, it is sent again with normal emoji."""
    original = client.invoke
    keywords = ("EMOJI", "ENTIT", "DOCUMENT_INVALID", "PREMIUM", "STYLE")

    async def invoke(query, *args, **kwargs):
        try:
            return await original(query, *args, **kwargs)
        except RPCError as e:
            name = str(getattr(e, "ID", "") or type(e).__name__).upper()
            if not (PE.active and any(k in name for k in keywords)) or not strip_custom_emoji(query):
                raise
            log.warning("Telegram refused the custom emoji (%s), sending again with normal emoji", name)
            result = await original(query, *args, **kwargs)  # if this fails too, the error is raised
            PE.failures += 1
            if PE.failures >= 3 and not PE.tripped:
                PE.tripped = True
                spawn(
                    notify_admins(
                        "⚠️ <b>Premium emoji switched off</b>\n"
                        "Telegram refused them 3 times (is the Premium account the owner of this bot?). "
                        "Normal emoji are used now. Use /emoji mode auto to try again."
                    )
                )
            return result

    client.invoke = invoke


install_premium_emoji_hooks()
install_emoji_guard(app)


# the owners' Premium status is read from their own messages and button presses (always correct, no lookup needed)
@app.on_message(filters.all, group=-3)
async def pe_watch_message(_, m: Message):
    user = getattr(m, "from_user", None)
    if user and user.id in ADMINS:
        PE.admin_premium[user.id] = bool(getattr(user, "is_premium", False))


@app.on_callback_query(group=-3)
async def pe_watch_callback(_, cq: CallbackQuery):
    if cq.from_user.id in ADMINS:
        PE.admin_premium[cq.from_user.id] = bool(getattr(cq.from_user, "is_premium", False))


async def pe_load():
    """Built-in ids + the ids the owner / the pack loader saved (saved ones win)."""
    raw_map = await store.get_meta("pemoji_map", "")
    try:
        data = json.loads(raw_map) if raw_map else {}
    except Exception:
        data = {}
    PE.map = dict(BUILTIN_PREMIUM_EMOJI)
    if isinstance(data, dict):
        PE.map.update({str(k): str(v) for k, v in data.items() if str(v).isdigit()})
    mode = await store.get_meta("pemoji_mode", "")
    if mode in ("auto", "on", "off"):
        PE.mode = mode
    PE.rebuild()


async def pe_save():
    """Only what differs from the built-in list is saved."""
    extra = {k: v for k, v in PE.map.items() if BUILTIN_PREMIUM_EMOJI.get(k) != v}
    await store.set_meta("pemoji_map", json.dumps(extra, ensure_ascii=False))
    PE.rebuild()


async def pe_refresh():
    """Reads the Premium status of the owners (env ADMINS) when it is not known from their messages yet."""
    for uid in ADMINS:
        if uid in PE.admin_premium:
            continue
        try:
            user = await app.get_users(uid)
        except Exception as e:
            log.info("Could not read the profile of owner %s yet (%s)", uid, e)
            continue
        PE.admin_premium[uid] = bool(getattr(user, "is_premium", False))
    log.info("Owner has Telegram Premium: %s | premium emoji active: %s", PE.owner_premium, PE.active)


async def pe_loop():
    while True:
        await asyncio.sleep(1800)
        for uid in ADMINS:  # check again, the subscription can start or end
            try:
                PE.admin_premium[uid] = bool(getattr(await app.get_users(uid), "is_premium", False))
            except Exception as e:
                log.info("Premium status check of %s failed (%s)", uid, e)


# every emoji that the bot itself uses (read from this file, so the list is always up to date)
_EMOJI_SCAN = re.compile(
    "(?:[0-9#*]\ufe0f?\u20e3"
    "|[\U0001F300-\U0001FAFF]\ufe0f?"
    "|[\u2600-\u27BF]\ufe0f?"
    "|[\u2B05-\u2B07\u2B1B\u2B1C\u2B50\u2B55\u231A\u231B\u23E9-\u23FA\u2139\u203C\u2049\u25B6\u25C0\u2122\u2194-\u21AA]\ufe0f?)"
)
_NOT_EMOJI = set("↗☆♡♧♤♛✓✗✦✔✘✱✲✳✴✵✶✷✸✹✺✻✼✽✾✿❀❁❂❃❄❅❆❇❈❉❊❋❍❏❐❑❒")
_bot_emojis_cache = None


def bot_emojis() -> list:
    global _bot_emojis_cache
    if _bot_emojis_cache is None:
        try:
            with open(__file__, encoding="utf-8") as f:
                source = f.read()
        except Exception:
            source = ""
        found = []
        for m in _EMOJI_SCAN.finditer(source):
            key = _bare(m.group(0))
            if key and key not in found and key[0] not in _NOT_EMOJI:
                found.append(key)
        _bot_emojis_cache = found
    return _bot_emojis_cache


def custom_emojis_of(msg) -> dict:
    """{emoji: custom emoji id} for every premium emoji inside a message (text or caption)."""
    text = str(msg.text or msg.caption or "")
    entities = msg.entities or msg.caption_entities or []
    utf16 = text.encode("utf-16-le", "surrogatepass")
    found = {}
    for e in entities:
        cid = getattr(e, "custom_emoji_id", None)
        if not cid:
            continue
        base = utf16[e.offset * 2:(e.offset + e.length) * 2].decode("utf-16-le", "ignore")
        key = _bare(base)
        if key:
            found[key] = str(cid)
    return found


async def fetch_emoji_pack(short_name: str):
    """(title, {emoji: custom emoji id}) of a public emoji pack."""
    result = await app.invoke(
        raw.functions.messages.GetStickerSet(
            stickerset=raw.types.InputStickerSetShortName(short_name=short_name), hash=0
        )
    )
    found, present = {}, set()
    for doc in getattr(result, "documents", None) or []:
        present.add(str(doc.id))
        for attr in doc.attributes:
            if isinstance(attr, raw.types.DocumentAttributeCustomEmoji) and attr.alt:
                found.setdefault(_bare(attr.alt), str(doc.id))
    for pack in getattr(result, "packs", None) or []:  # emoji -> custom emoji (a custom emoji can have several)
        key = _bare(getattr(pack, "emoticon", "") or "")
        for doc_id in getattr(pack, "documents", None) or []:
            if key and str(doc_id) in present:
                found.setdefault(key, str(doc_id))
    title = getattr(getattr(result, "set", None), "title", None) or short_name
    return title, found


def pack_name(arg: str) -> str:
    m = re.search(r"(?:t\.me|telegram\.me)/(?:addemoji|addstickers)/([A-Za-z0-9_]+)", arg)
    if m:
        return m.group(1)
    return arg.strip() if re.fullmatch(r"[A-Za-z0-9_]{3,64}", arg.strip()) else ""


async def pe_autoload(force: bool = False):
    """Loads DEFAULT_EMOJI_PACKS once and fills the emoji that have no id yet. Returns a short report."""
    if not force and await store.get_meta("pemoji_auto", "") == "1":
        return []
    used = set(bot_emojis())
    report, loaded = [], False
    own = [n for n in (pack_name(x) for x in re.split(r"[,\s]+", env("PREMIUM_EMOJI_PACKS", "")) if x) if n]
    for name in own + [n for n in DEFAULT_EMOJI_PACKS if n not in own]:
        try:
            title, found = await fetch_emoji_pack(name)
        except Exception as e:
            log.warning("Could not load the emoji pack %s (%s: %s)", name, type(e).__name__, e)
            report.append(f"❌ <code>{esc(name)}</code> : {esc(type(e).__name__)}")
            continue
        loaded = True
        mine = name in own  # the owner's own pack replaces the ids that are already there
        new = {k: v for k, v in found.items() if k in used and (mine or k not in PE.map) and not k.isascii()}
        PE.map.update(new)
        report.append(f"✅ <b>{esc(title)}</b> : {len(found)} emoji, <b>{len(new)}</b> new for this bot")
    if loaded:
        await pe_save()
        await store.set_meta("pemoji_auto", "1")
    log.info(
        "Premium emoji packs loaded, %s of %s emoji of this bot are premium",
        sum(1 for e in used if e in PE.map), len(used),
    )
    return report


def emoji_status_text() -> str:
    used = bot_emojis()
    have = [e for e in used if e in PE.map]
    missing = [e for e in used if e not in PE.map]
    owner = "yes ✅" if PE.owner_premium else ("no ❌" if PE.owner_premium is False else "unknown ❔ (tried anyway)")
    state = "ON ✅ (premium emoji are sent)" if PE.active else "OFF ❌ (normal emoji are sent)"
    if PE.tripped:
        state += " – switched off after Telegram errors"
    elif PE.mode == "off":
        state += " – mode is off"
    elif PE.owner_premium is False and PE.mode == "auto":
        state += " – the owner has no Premium"
    icons = {True: "yes ✅", False: "no ❌ (update pyrotgfork)", None: "unknown ❔"}[PE.button_icons]
    text = (
        "✨ <b>Premium Emoji</b>\n"
        + LINE
        + "\n"
        + quote(
            f"⚙️ <b>Mode</b> : <b>{PE.mode}</b>\n"
            f"👑 <b>Owner has Premium</b> : {owner}\n"
            f"🔌 <b>Now</b> : {state}\n"
            f"🗂 <b>Premium emoji ids</b> : <b>{len(PE.map)}</b>\n"
            f"🎯 <b>Emoji of this bot</b> : <b>{len(have)}</b> of <b>{len(used)}</b> are premium\n"
            f"🔘 <b>Button icons supported</b> : {icons}"
        )
    )
    if missing:
        text += "\n❔ <b>Still normal emoji</b>\n" + quote(" ".join(missing[:60]), expandable=len(missing) > 20)
    text += (
        "\n\n💡 <b>Commands</b>\n"
        + quote(
            "<code>/emoji test</code> - sends a test message and tells if Telegram showed the premium emoji\n"
            "<code>/emoji reload</code> - load the default packs again\n"
            "<code>/emoji pack https://t.me/addemoji/PackName</code> - use another pack (<code>/emoji pack all link</code> "
            "= take every emoji of the pack, not only the bot's)\n"
            "<code>/emoji set</code> - send or reply to a message that contains premium emoji\n"
            "<code>/emoji mode auto|on|off</code> - auto = premium emoji unless the owner has no Premium\n"
            "<code>/aremojis</code> - ONE pack with every premium emoji this bot uses + a backup file\n"
            "<code>/emoji import</code> - reply to that backup file (use it in a new bot)\n"
            "<code>/emoji clear</code> - back to the built-in emoji",
            expandable=True,
        )
    )
    return text


async def emoji_test(client: Client, m: Message):
    """Sends a message that contains premium emoji and checks what Telegram did with them."""
    sample = [e for e in ("🎬", "🔥", "✅", "❤", "📁", "⭐", "💎", "👑") if e in PE.map]
    shown = " ".join(sample) or "(no emoji ids)"
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔔 Button icon test", callback_data="noop")]])
    sent = await m.reply(f"🧪 <b>Premium emoji test</b>\n{shown}", reply_markup=kb, quote=True)
    accepted = any(
        getattr(e, "type", None) == enums.MessageEntityType.CUSTOM_EMOJI for e in (sent.entities or [])
    )
    lines = [
        f"🔌 <b>Premium emoji active in the bot</b> : {'yes ✅' if PE.active else 'no ❌'}",
        f"📨 <b>Telegram showed custom emoji in the test message</b> : {'yes ✅' if accepted else 'no ❌'}",
        f"🔘 <b>Button icons supported by the library</b> : "
        f"{'yes ✅' if PE.button_icons else ('no ❌' if PE.button_icons is False else 'unknown ❔')}",
    ]
    advice = []
    if not PE.active:
        advice.append("The bot is not sending premium emoji. Use <code>/emoji mode on</code> and test again.")
    elif not accepted:
        advice.append(
            "Telegram changed them to normal emoji. The Telegram Premium subscription must belong to the OWNER of "
            "this bot, the account that created it in @BotFather. Check that this account has Premium."
        )
    if PE.button_icons is False:
        advice.append("Button icons need a newer library: in requirements.txt use <code>pyrotgfork&gt;=2.2.24.1</code>.")
    await m.reply(
        "🧪 <b>Test Result</b>\n" + LINE + "\n" + quote("\n".join(lines))
        + ("\n" + quote("\n".join(f"💡 {a}" for a in advice)) if advice else "\n✅ <b>Everything works.</b>"),
        quote=True,
    )


@app.on_message(filters.command("emoji") & admin_place & owner_filter)
@safe
async def emoji_cmd(client: Client, m: Message):
    args = m.command[1:]
    sub = args[0].lower() if args else ""

    if sub == "test":
        await emoji_test(client, m)

    elif sub == "reload":
        wait = await m.reply("⏳ Loading the emoji packs...", quote=True)
        report = await pe_autoload(force=True)
        await wait.edit_text(
            "📦 <b>Emoji Packs Loaded</b>\n" + LINE + "\n" + quote("\n".join(report) or "nothing loaded") + "\n\n" + emoji_status_text()
        )

    elif sub == "pack":
        take_all = len(args) > 1 and args[1].lower() == "all"
        names = [pack_name(a) for a in args[(2 if take_all else 1):]]
        names = [n for n in names if n]
        if not names:
            return await m.reply(
                "Send a pack link: <code>/emoji pack https://t.me/addemoji/PackName</code>", quote=True
            )
        used = set(bot_emojis())
        report = []
        for name in names[:5]:
            try:
                title, found = await fetch_emoji_pack(name)
            except Exception as e:
                report.append(f"❌ <code>{esc(name)}</code> : {esc(type(e).__name__)}")
                continue
            new = {
                k: v for k, v in found.items()
                if k not in PE.map and not k.isascii() and (take_all or k in used)
            }
            PE.map.update(new)
            report.append(f"✅ <b>{esc(title)}</b> : {len(found)} emoji, <b>{len(new)}</b> new")
        await pe_save()
        await m.reply(
            "📦 <b>Emoji Pack Saved</b>\n" + LINE + "\n" + quote("\n".join(report)) + "\n\n" + emoji_status_text(),
            quote=True,
        )

    elif sub == "set":
        found = custom_emojis_of(m)
        if m.reply_to_message:
            found.update(custom_emojis_of(m.reply_to_message))
        if not found:
            return await m.reply(
                "Send <code>/emoji set</code> together with premium emoji, or reply to a message that has premium emoji.",
                quote=True,
            )
        PE.map.update(found)  # these win over the built-in ones
        await pe_save()
        await m.reply(f"✅ <b>{len(found)}</b> premium emoji saved: {' '.join(found)}\n\n" + emoji_status_text(), quote=True)

    elif sub == "mode":
        mode = args[1].lower() if len(args) > 1 else ""
        if mode not in ("auto", "on", "off"):
            return await m.reply("Usage: <code>/emoji mode auto</code> | <code>on</code> | <code>off</code>", quote=True)
        PE.mode = mode
        PE.tripped = False
        PE.failures = 0
        await store.set_meta("pemoji_mode", mode)
        await pe_refresh()
        await m.reply(emoji_status_text(), quote=True)

    elif sub == "import":
        await emoji_import(client, m)

    elif sub == "clear":
        PE.map = dict(BUILTIN_PREMIUM_EMOJI)
        await pe_save()
        await store.set_meta("pemoji_auto", "")
        await m.reply("🧹 Back to the built-in premium emoji. <code>/emoji reload</code> loads the packs again.", quote=True)

    else:
        await pe_refresh()
        await m.reply(emoji_status_text(), quote=True)


# ----------------------------------------------------------------------------
# /aremojis (owner only): ONE emoji pack with every premium emoji that this bot uses
#
#   * makes a real Telegram emoji pack (t.me/addemoji/...) owned by the owner, with only the emoji that the bot
#     uses (not the whole packs they come from). In a new bot: /emoji pack <that link>
#     or set PREMIUM_EMOJI_PACKS=<that link> in the variables, the new bot loads it by itself at the first start.
#   * Telegram can refuse to copy emoji into a new pack. So the same command also sends
#       - a JSON backup file  -> in the new bot: reply to the file with /emoji import
#       - one message that contains all the premium emoji -> forward it to the new bot, reply /emoji set
# ----------------------------------------------------------------------------
_emoji_forms_cache = None


def emoji_forms() -> dict:
    """{emoji without FE0F: the way it is written in this file (with FE0F when it needs one)}."""
    global _emoji_forms_cache
    if _emoji_forms_cache is None:
        try:
            with open(__file__, encoding="utf-8") as f:
                source = f.read()
        except Exception:
            source = ""
        forms = {}
        for m in _EMOJI_SCAN.finditer(source):
            key = _bare(m.group(0))
            if key and key[0] not in _NOT_EMOJI:
                forms[key] = max(forms.get(key, ""), m.group(0), key=len)
        _emoji_forms_cache = forms
    return _emoji_forms_cache


def used_emoji_map() -> dict:
    """{emoji: custom emoji id} of every emoji that this bot uses AND that has a premium id."""
    return {e: PE.map[e] for e in bot_emojis() if e in PE.map}


def emoji_backup_json(mapping: dict, links: list) -> str:
    forms = emoji_forms()
    data = {
        "bot": f"@{BOT_USERNAME}" if BOT_USERNAME else BOT_NAME,
        "created": now_ist(),
        "packs": links,
        "emojis": {forms.get(k, k): v for k, v in mapping.items()},
    }
    return json.dumps(data, ensure_ascii=False, indent=1)


async def create_emoji_packs(owner_id: int, mapping: dict):
    """Makes the emoji pack(s) for the owner. Returns ([links], error text or '')."""
    if not BOT_USERNAME:
        return [], "the bot username is not known yet"
    forms = emoji_forms()
    by_id = {}
    for emoji, cid in mapping.items():  # one sticker per custom emoji, with every emoji that uses it
        by_id.setdefault(cid, []).append(forms.get(emoji, emoji))
    ids = list(by_id)
    try:
        documents = {}
        for i in range(0, len(ids), 100):
            batch = await app.invoke(
                raw.functions.messages.GetCustomEmojiDocuments(document_id=[int(x) for x in ids[i:i + 100]])
            )
            for doc in batch:
                documents[str(doc.id)] = doc
        items = []
        for cid in ids:
            doc = documents.get(cid)
            if doc is None:
                continue
            items.append(
                raw.types.InputStickerSetItem(
                    document=raw.types.InputDocument(
                        id=doc.id, access_hash=doc.access_hash, file_reference=doc.file_reference
                    ),
                    emoji="".join(by_id[cid])[:20],
                )
            )
        if not items:
            return [], "Telegram did not return the custom emoji (the ids are old?)"
        peer = await app.resolve_peer(owner_id)
        owner = raw.types.InputUser(user_id=peer.user_id, access_hash=peer.access_hash)
        links, stamp = [], int(time.time())
        for n, start in enumerate(range(0, len(items), 120), 1):
            short = f"aremojis_{stamp}_{n}_by_{BOT_USERNAME}"
            title = (f"{BOT_NAME} Emojis" + (f" {n}" if len(items) > 120 else ""))[:64]
            await app.invoke(
                raw.functions.stickers.CreateStickerSet(
                    user_id=owner, title=title, short_name=short, stickers=items[start:start + 120], emojis=True
                )
            )
            links.append(f"https://t.me/addemoji/{short}")
        return links, ""
    except Exception as e:
        log.warning("Could not create the emoji pack (%s: %s)", type(e).__name__, e)
        return [], f"{type(e).__name__}: {str(e)[:160]}"


@app.on_message(filters.command(["aremojis", "emojipack"]) & admin_place & owner_filter)
@safe
async def aremojis_cmd(client: Client, m: Message):
    wait = await m.reply("⏳ <b>Making your emoji pack...</b>", quote=True)
    mapping = used_emoji_map()
    used = bot_emojis()
    if not mapping:
        return await wait.edit_text(
            "❔ <b>No premium emoji ids saved yet.</b>\nUse <code>/emoji reload</code> first, then <code>/aremojis</code>."
        )
    owner_id = m.from_user.id
    links, error = await create_emoji_packs(owner_id, mapping)

    backup = emoji_backup_json(mapping, links)
    name = f"premium_emojis_{BOT_USERNAME or 'bot'}.json"
    await send_text_file(
        client, m.chat.id, backup, name,
        f"💾 Backup of {len(mapping)} premium emoji. In a new bot: reply to this file with /emoji import",
    )
    forms = emoji_forms()
    await client.send_message(m.chat.id, " ".join(forms.get(e, e) for e in mapping), link_preview_options=NO_PREVIEW)

    missing = [e for e in used if e not in PE.map]
    lines = [
        f"🎯 <b>Emoji used by this bot</b> : <b>{len(used)}</b>",
        f"✨ <b>With a premium id (in the pack)</b> : <b>{len(mapping)}</b>",
        f"❔ <b>Normal emoji only (not in the pack)</b> : <b>{len(missing)}</b>",
    ]
    text = "📦 <b>Emoji Pack</b>\n" + LINE + "\n" + quote("\n".join(lines))
    if links:
        text += "\n✅ <b>Your pack</b>\n" + quote("\n".join(links)) + (
            "\n💡 <b>In a new bot</b>\n"
            + quote(
                "<code>/emoji pack " + links[0] + "</code>\n"
                "or put <code>PREMIUM_EMOJI_PACKS=" + links[0] + "</code> in the variables before the first start."
            )
        )
    else:
        text += (
            "\n⚠️ <b>Telegram did not make the pack</b>\n"
            + quote(esc(error or "unknown error"))
            + "\n💡 <b>Use the backup instead</b>\n"
            + quote(
                "New bot: reply to the JSON file with <code>/emoji import</code>, or forward the emoji message "
                "and reply to it with <code>/emoji set</code>."
            )
        )
    await wait.edit_text(text, link_preview_options=NO_PREVIEW)


async def emoji_import(client: Client, m: Message):
    """/emoji import (reply to the JSON file of /aremojis)"""
    src = m.reply_to_message
    doc = getattr(src, "document", None) if src else None
    if not doc or not (doc.file_name or "").lower().endswith(".json"):
        return await m.reply(
            "Reply to the <code>premium_emojis_....json</code> file with <code>/emoji import</code>", quote=True
        )
    data = await client.download_media(src, in_memory=True)
    try:
        payload = json.loads(bytes(data.getvalue()).decode("utf-8"))
        emojis = payload["emojis"] if isinstance(payload, dict) and "emojis" in payload else payload
        found = {
            _bare(str(k)): str(v) for k, v in emojis.items() if str(v).isdigit() and not _bare(str(k)).isascii()
        }
    except Exception as e:
        return await m.reply(f"❌ This is not a premium emoji backup file ({esc(type(e).__name__)}).", quote=True)
    if not found:
        return await m.reply("❌ No premium emoji found in this file.", quote=True)
    PE.map.update(found)
    await pe_save()
    await m.reply(f"✅ <b>{len(found)}</b> premium emoji imported.\n\n" + emoji_status_text(), quote=True)


# ----------------------------------------------------------------------------
# INDEXING (file name + file_id are saved in the database)
# ----------------------------------------------------------------------------
def search_text(title: str, caption: str) -> str:
    """Text used for searching: the name + the same name in Latin letters (for Hindi/Tamil... names)."""
    raw = f"{title} {caption}"
    text = norm(raw)
    latin = to_latin(raw)
    if latin != raw:
        text += " " + norm(latin)
    return text


async def index_message(m: Message, notify: bool = False) -> bool:
    """Saves a file in the database. notify=True is used for NEW files only: the users who requested
    this movie get a message."""
    media = m.document or m.video or m.audio
    if not media:
        return False
    caption = m.caption or ""
    title = getattr(media, "file_name", None) or caption or f"file_{m.id}"
    search = search_text(title, caption)
    shown = best_title(title, caption)
    await store.upsert_file(m.id, title, search, media.file_size or 0, media.file_id, caption)
    log.info("Indexed: %s", title)
    if notify:
        await record_latest(m.id)
        if POST_CHANNEL:
            poster.queue(app, store, parse_chat(POST_CHANNEL), shown, lambda t: search_text(t, "").split(), BOT_USERNAME)
        task = asyncio.create_task(notify_requesters(m.id, shown, search))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    return True


async def notify_requesters(msg_id: int, title: str, search: str):
    """A new file arrived: every user whose request matches it gets a message, then the request is deleted."""
    try:
        rows = await store.all_requests()
    except Exception as e:
        log.warning("Could not read the movie requests (%s)", e)
        return
    hits = [(uid, q, raw) for uid, q, raw in rows if q and all(w in search for w in q.split())]
    if not hits:
        return
    sent_to = 0
    for uid, q, raw in hits:
        lang = await lang_of_id(uid)
        text = (
            f"🎉 <b>{tr(lang, 'req_done')}</b>\n"
            + LINE
            + "\n"
            + quote(
                f"🎬 <i>{esc(raw)}</i>\n"
                f"{file_icon(title)} {esc(tagged(title)[:150])}"
            )
            + "\n"
            + powered_by(lang)
        )
        kb = InlineKeyboardMarkup([[btn(f"📥 {tr(lang, 'b_getfile')}", GREEN, callback_data=f"get|{msg_id}")]])
        for attempt in (1, 2):
            try:
                await app.send_message(uid, text, reply_markup=kb, link_preview_options=NO_PREVIEW)
                sent_to += 1
                break
            except FloodWait as e:
                await asyncio.sleep(e.value + 1)
            except Exception as e:
                log.info("Could not tell %s that the request is ready (%s)", uid, e)
                break
        await asyncio.sleep(0.1)
    try:
        await store.delete_requests([(uid, q) for uid, q, _ in hits])
    except Exception as e:
        log.warning("Could not delete the fulfilled requests (%s)", e)
    group_text(
        AUTO_GROUP,
        "✅ <b>Requests Fulfilled</b>\n"
        + LINE
        + "\n"
        + quote(
            f"{file_icon(title)} <b>{esc(title[:150])}</b>\n"
            f"👥 <b>Users told</b> : <b>{sent_to}</b> of {len(hits)}\n"
            f"🕒 <b>Time</b> : {now_ist()}"
        ),
    )


# Any new file posted in the DB channel is indexed automatically
async def _in_db_channel(_, __, m):
    return bool(m.chat) and m.chat.id == DB_CHANNEL


db_channel_filter = filters.create(_in_db_channel)  # follows DB_CHANNEL even after /dbset


@app.on_message(db_channel_filter & (filters.document | filters.video | filters.audio))
async def index_file(_, m: Message):
    await index_message(m, notify=True)


# ----------------------------------------------------------------------------
# AUTO FORWARD: new messages from SOURCE_GROUPS -> DB_CHANNEL (and indexed instantly)
# ----------------------------------------------------------------------------
if SOURCE_GROUPS:

    @app.on_message(filters.chat(SOURCE_GROUPS) & ~filters.service, group=1)
    async def auto_forward(_, m: Message):
        media = m.document or m.video or m.audio
        if not media and not FORWARD_ALL:
            return

        uid = media.file_unique_id if media else None
        if uid and await store.is_forwarded(uid):
            return  # this file has already been forwarded

        try:
            sent = await m.copy(DB_CHANNEL)
        except FloodWait as e:
            await asyncio.sleep(e.value)
            sent = await m.copy(DB_CHANNEL)
        except Exception as e:
            log.error("Auto-forward failed (group %s): %s", m.chat.id, e)
            return

        if uid:
            await store.mark_forwarded(uid)
            await index_message(sent, notify=True)


# ----------------------------------------------------------------------------
# INDEXING OLD FILES (files that were in the DB channel before the bot started)
# Bots can't read channel history directly, so message ids from 1 to the last id
# are scanned in batches using get_messages.
# ----------------------------------------------------------------------------
_scan_lock = asyncio.Lock()


async def get_last_message_id() -> int:
    try:
        tmp = await app.send_message(DB_CHANNEL, "indexing...", disable_notification=True)
        last_id = tmp.id
        try:
            await tmp.delete()
        except Exception:
            pass
        return last_id
    except Exception as e:
        if DB_LAST_MESSAGE_ID:
            log.warning("Could not post in the DB channel (%s). Using DB_LAST_MESSAGE_ID.", e)
            return DB_LAST_MESSAGE_ID
        raise RuntimeError(f"Could not post in the DB channel (is the bot an admin?): {e}")


async def scan_db_channel(full: bool = False, progress=None):
    """Returns (found, last_id). full=True = complete scan from the start."""
    async with _scan_lock:
        last_id = await get_last_message_id()
        start = 1 if full else int(await store.get_meta("last_scanned", "0")) + 1
        found = 0
        for first in range(start, last_id + 1, 200):
            ids = list(range(first, min(first + 200, last_id + 1)))
            try:
                msgs = await app.get_messages(DB_CHANNEL, ids)
            except FloodWait as e:
                await asyncio.sleep(e.value)
                msgs = await app.get_messages(DB_CHANNEL, ids)
            for msg in msgs:
                if msg and not msg.empty and await index_message(msg):
                    found += 1
            if progress:
                await progress(ids[-1], last_id, found)
            await asyncio.sleep(0.5)

        await store.set_meta("last_scanned", str(last_id))
        log.info("Scan finished: %s files indexed (last id %s)", found, last_id)
        return found, last_id


# ----------------------------------------------------------------------------
# MIRROR: every message a user sends to the bot is also posted in the auto-reply group
# ----------------------------------------------------------------------------
@app.on_message(filters.private & ~filters.service, group=-1)
async def mirror_handler(client: Client, m: Message):
    user = m.from_user
    if not AUTO_GROUP or not user or user.is_bot:
        return
    if user.id in ALL_ADMINS and not MIRROR_ADMINS:
        return
    if m.text and m.text.split()[0].split("@")[0].lower() == "/start":
        return  # /start already has its own card
    mirror_user_message(m)


# ----------------------------------------------------------------------------
# USER COMMANDS
# ----------------------------------------------------------------------------
async def open_home(client: Client, chat_id: int, user):
    """After the language is known: force-join screen or the welcome message."""
    lang = await lang_of(user)
    missing = await not_joined(client, user.id)
    if missing:
        text, kb = await join_view(missing, lang)
        return await client.send_message(chat_id, text, reply_markup=kb, link_preview_options=NO_PREVIEW)
    await confirm_referral(client, user.id)
    if await deliver_pending(client, user, chat_id, lang):
        return
    await send_welcome(client, chat_id, user, lang)


@app.on_message(filters.command("start") & user_place)
@safe
async def start_cmd(client: Client, m: Message):
    if m.chat.id > 0:  # private chat only: groups are not saved as bot users / start cards
        referral = re.fullmatch(r"ref(\d{1,15})", m.command[1]) if len(m.command) > 1 else None
        if referral:
            await remember_referrer(m.from_user.id, int(referral.group(1)))
        is_new = await register_user(m.from_user.id)
        wanted = re.fullmatch(r"f(\d{1,12})", m.command[1]) if len(m.command) > 1 else None
        if is_new or not wanted:
            await log_start(client, m.from_user, is_new)
        if wanted:  # he came from a button of a group: remember the file
            if len(_pending_file) > 5000:
                _pending_file.clear()
            _pending_file[m.from_user.id] = int(wanted.group(1))
        query = poster.read_link(m.command[1]) if len(m.command) > 1 else ""
        if query:  # channel post ka button: language / join ke baad yahi search chalegi
            _pending_query[m.from_user.id] = (m, query)
    chosen = await has_chosen_lang(m.from_user.id)
    plain_start = not (m.chat.id > 0 and len(m.command) > 1)  # no file link behind it
    # order: 1) language buttons  2) force-join  3) welcome
    if not chosen or (ASK_LANGUAGE_ON_START and plain_start and m.chat.id > 0):
        return await m.reply(lang_pick_text(), reply_markup=lang_keyboard(), quote=True)
    await open_home(client, m.chat.id, m.from_user)


@app.on_message(filters.command("language") & user_place)
async def language_cmd(_, m: Message):
    await m.reply(lang_pick_text(), reply_markup=lang_keyboard(), quote=True)


@app.on_callback_query(filters.regex(r"^lang$"))
async def lang_open_cb(_, cq: CallbackQuery):
    await edit(cq.message, lang_pick_text(), lang_keyboard())
    await cq.answer()


@app.on_callback_query(filters.regex(r"^lg\|"))
@safe
async def lang_cb(client: Client, cq: CallbackQuery):
    code = cq.data.split("|", 1)[1]
    if code not in LANGS:
        return await cq.answer()
    await set_lang(cq.from_user.id, code)
    await cq.answer(tr(code, "lang_set", lang=LANGS[code][0]))
    await cq_delete(cq)
    pending = _pending_query.pop(cq.from_user.id, None)
    if pending:  # he had typed a movie name before choosing the language
        return await do_search(client, pending[0], pending[1])
    await open_home(client, cq_chat_id(cq), cq.from_user)


@app.on_message(filters.command("help") & user_place)
async def help_cmd(_, m: Message):
    lang = await lang_of(m.from_user)
    await m.reply(
        help_text(is_admin_id(m.from_user.id), m.from_user.id in ADMINS, lang),
        reply_markup=back_keyboard(lang),
        quote=True,
    )


# ----------------------------------------------------------------------------
# ADMIN COMMANDS
# ----------------------------------------------------------------------------
@app.on_message(filters.command("stats") & admin_place & admin_filter)
async def stats_cmd(_, m: Message):
    files = await store.count_files()
    users = await store.count_users()
    channels = len(await get_force_channels())
    kind = "MongoDB ✅ (permanent)" if store.persistent else "SQLite ⚠️ (may be lost on restart)"
    db_lines = ""
    if hasattr(store, "status"):
        icons = {"active": "✅ Active", "full": "❌ Full", "standby": "💤 Standby"}
        try:
            for d in await store.status():
                db_lines += (
                    f"   🗄 DB {d['n']}: {d['used_mb']:.0f} MB • {d['files']} files • {icons[d['state']]}\n"
                )
        except Exception as e:
            log.warning("Could not read database status: %s", e)
    try:
        pending = len(await store.all_requests())
    except Exception:
        pending = 0
    premium_now = sum(1 for until in PREMIUM.values() if until > time.time())
    await m.reply(
        "📊 <b>Bot Statistics</b>\n"
        + LINE
        + "\n"
        + quote(
            f"📁 <b>Files</b> : <b>{files}</b>\n"
            f"👥 <b>Users</b> : <b>{users}</b>\n"
            f"👑 <b>Admins</b> : <b>{len(ALL_ADMINS)}</b>\n"
            f"💎 <b>Premium users</b> : <b>{premium_now}</b>\n"
            f"📝 <b>Pending movie requests</b> : <b>{pending}</b>\n"
            f"📢 <b>Force-join channels</b> : <b>{channels}</b>\n"
            f"🔁 <b>Auto-forward groups</b> : <b>{len(SOURCE_GROUPS)}</b>\n"
            f"⏳ <b>Auto-delete</b> : <b>{minutes() if AUTO_DELETE_SECONDS > 0 else 'off'}"
            f"{' min' if AUTO_DELETE_SECONDS > 0 else ''}</b>\n"
            f"🗄 <b>Database</b> : {kind}\n{db_lines}"
            f"🕒 <b>Uptime</b> : <b>{fmt_uptime(time.time() - START_TIME)}</b>"
        ),
        quote=True,
    )


# ---------- ADD / REMOVE ADMINS (only owners from env ADMINS) ----------
async def resolve_target(client: Client, m: Message):
    """User id from: reply, numeric id or @username."""
    if m.reply_to_message and m.reply_to_message.from_user:
        return m.reply_to_message.from_user.id
    if len(m.command) > 1:
        arg = m.command[1].lstrip("@")
        if arg.lstrip("-").isdigit():
            return int(arg)
        try:
            return (await client.get_users(arg)).id
        except Exception:
            return None
    return None


# ---------- ADMIN PANEL (/admin): everything with buttons ----------
_admin_wait: dict = {}  # admin id -> (what his next message is for, valid until)
ADMIN_WAIT_SECONDS = 120


async def grant_admin(client: Client, uid: int) -> str:
    """Makes uid an admin. Returns the message for the owner."""
    if uid <= 0:
        return "⚠️ That is a group or channel ID. Send a person's user ID."
    if uid in ALL_ADMINS:
        return "ℹ️ This user is already an admin."
    ALL_ADMINS.add(uid)
    await save_admins()
    await set_menu_commands()
    try:
        await client.send_message(
            uid, "🎉 <b>Congratulations!</b> You are now an <b>Admin</b> of this bot. Send /admin to open your panel."
        )
    except Exception:
        return f"✅ <b>Admin Added</b> <code>{uid}</code>\n⚠️ I could not message them. Ask them to send /start to the bot."
    return f"✅ <b>Admin Added</b> <code>{uid}</code>"


async def revoke_admin(client: Client, uid: int) -> str:
    """Removes an admin added with /addadmin or the panel. Returns the message for the owner."""
    if uid in ADMINS:
        return "ℹ️ Owners (set in env ADMINS) can't be removed."
    if uid not in ALL_ADMINS:
        return "ℹ️ This user is not an admin."
    ALL_ADMINS.discard(uid)
    await save_admins()
    try:
        await client.set_bot_commands(
            [BotCommand("start", "Start the bot"), BotCommand("help", "How to use")],
            scope=BotCommandScopeChat(uid),
        )
    except Exception:
        pass
    return f"❌ <b>Admin Removed</b> <code>{uid}</code>"


def back_row(to: str = "adm|home") -> list:
    return [InlineKeyboardButton("⬅️ Back", callback_data=to)]


def panel_view(user_id: int):
    rows = [
        [btn("📊 Stats", BLUE, callback_data="adm|stats"), btn("📝 Requests", BLUE, callback_data="rl|c|0")],
        [btn("📢 Channels", callback_data="adm|channels"), btn("💎 Premium", callback_data="adm|premiums")],
        [btn("🚫 Banned", callback_data="adm|banned"), btn("👑 Admins", callback_data="adm|admins")],
        [btn("📣 Broadcast", GREEN, callback_data="adm|wait|bc"), btn("🔍 Tools", callback_data="adm|tools")],
        [btn("⚙️ Settings", callback_data="adm|settings"), btn("✉️ Message a user", callback_data="adm|wait|sent")],
        [btn("📢 Channel posts", BLUE, callback_data="adm|posts")],
        [btn("📖 All commands", callback_data="help"), btn("❌ Close", callback_data="close")],
    ]
    role = "Owner" if user_id in ADMINS else "Admin"
    if user_id in ADMINS:
        rows.insert(-1, [btn("🔱 Owner tools", RED, callback_data="adm|owner")])
    return f"⚙️ <b>Admin Panel</b>\n{LINE}\nYou are: <b>{role}</b>\nTap a button.", InlineKeyboardMarkup(rows)


async def admins_view(client: Client, viewer: int):
    lines, rows = [], []
    for a in sorted(ALL_ADMINS, key=lambda x: (x not in ADMINS, x)):
        try:
            name = (await client.get_users(a)).first_name or str(a)
        except Exception:
            name = str(a)
        role = "🔱 Owner" if a in ADMINS else "👑 Admin"
        lines.append(f"{role}  {esc(name)}  <code>{a}</code>")
        if viewer in ADMINS and a not in ADMINS:
            rows.append([btn(f"🗑 Remove {name[:30]}", RED, callback_data=f"adm|ask|{a}")])
    if viewer in ADMINS:
        rows.append([btn("➕ Add admin", GREEN, callback_data="adm|add")])
    rows.append(back_row())
    return "👑 <b>Admins</b>\n" + LINE + "\n" + quote("\n".join(lines)), InlineKeyboardMarkup(rows)


@app.on_message(filters.command("admin") & filters.private & admin_filter)
@safe
async def admin_panel_cmd(_, m: Message):
    text, kb = panel_view(m.from_user.id)
    await m.reply(text, reply_markup=kb, quote=True)


def people_view(kind: str):
    """(text, keyboard) of the banned or premium list, with buttons."""
    now = time.time()
    if kind == "banned":
        ids = sorted(BANNED)
        title, lines = "🚫 <b>Banned Users</b>", [f"<code>{u}</code>" for u in ids[:20]]
        rows = [[btn(f"✅ Unban {u}", callback_data=f"adm|unban|{u}")] for u in ids[:20]]
        rows.append([btn("➕ Ban a user", RED, callback_data="adm|wait|ban")])
    else:
        ids = sorted((u for u, t in PREMIUM.items() if t > now), key=lambda u: PREMIUM[u])
        title = "💎 <b>Premium Users</b>"
        lines = [f"<code>{u}</code> ┃ until {fmt_date(PREMIUM[u])}" for u in ids[:20]]
        rows = [[btn(f"🗑 Remove {u}", RED, callback_data=f"adm|askprem|{u}")] for u in ids[:20]]
        rows.append([btn("➕ Give premium", GREEN, callback_data="adm|wait|prem")])
    rows.append(back_row())
    more = "\n(first 20 shown)" if len(ids) > 20 else ""
    return f"{title} ({len(ids)})\n{LINE}\n" + quote("\n".join(lines) or "none") + more, InlineKeyboardMarkup(rows)


def tools_view():
    rows = [
        [btn("🔄 Index new files", BLUE, callback_data="adm|run|index"), btn("🔍 Diagnose", callback_data="adm|run|diag")],
        [btn("📜 Logs", callback_data="adm|run|logs"), btn("📈 Top searches", callback_data="adm|run|topsearch")],
        back_row(),
    ]
    return f"⚙️ <b>Tools</b>\n{LINE}\nTap a tool.", InlineKeyboardMarkup(rows)


def settings_view():
    rows = [
        [btn("➕ Add channel", GREEN, callback_data="adm|wait|channel"), btn("🗑 Remove channel", callback_data="adm|chdel")],
        [btn("📸 Set start image", callback_data="adm|wait|start"), btn("❌ Remove image", callback_data="adm|run|delstart")],
        [btn("📝 Missing titles", callback_data="adm|run|trendmissing"), btn("⚡ Ping", callback_data="adm|run|ping")],
        back_row(),
    ]
    return f"⚙️ <b>Settings</b>\n{LINE}\nTap a button.", InlineKeyboardMarkup(rows)


def owner_view():
    rows = [
        [btn("📁 Delete files", RED, callback_data="adm|run|del"), btn("🔍 Duplicates", callback_data="adm|run|dups")],
        [btn("📊 Database channel", callback_data="adm|run|dbset"), btn("➕ Change it", callback_data="adm|wait|db")],
        [btn("💎 Emoji status", callback_data="adm|run|emoji"), btn("✅ Emoji test", callback_data="adm|run|emoji test")],
        [btn("🔄 Reload emoji", callback_data="adm|run|emoji reload"), btn("📣 Emoji pack", callback_data="adm|run|aremojis")],
        back_row(),
    ]
    return f"🔱 <b>Owner Tools</b>\n{LINE}\nOnly owners can use these.", InlineKeyboardMarkup(rows)


POST_ASK = {
    "latest": "Post the latest releases to the post channel?",
    "trending": "Post the trending lists to the post channel now?",
    "refresh": "Update all old posts to the current design?",
}


def posts_view(auto: str = "on"):
    rows = [
        [btn("🎬 Post one movie", GREEN, callback_data="adm|wait|post")],
        [btn("🔥 Latest", callback_data="adm|post|latest"), btn("📈 Trending", callback_data="adm|post|trending")],
        [btn("🔄 Refresh old posts", callback_data="adm|post|refresh")],
        [btn(f"⏯ Auto post: {auto.upper()}", callback_data="adm|auto")],
        [btn("✏️ Footer", callback_data="adm|wait|footer"), btn("🗑 Delete post", RED, callback_data="adm|wait|unpost")],
        back_row(),
    ]
    state = f"Channel: <code>{esc(POST_CHANNEL)}</code>" if POST_CHANNEL else "⚠️ <code>POST_CHANNEL</code> is not set."
    return f"📢 <b>Channel Posts</b>\n{LINE}\n{state}", InlineKeyboardMarkup(rows)


OWNER_RUNS = ("del", "dups", "dbset", "emoji", "aremojis")


def as_command(cq: CallbackQuery, name: str):
    """A button tap made to look like the command, so the command handler can be used as it is."""
    return SimpleNamespace(command=name.split(), text="/" + name, from_user=cq.from_user, chat=cq.message.chat, reply=cq.message.reply)


WAIT_TEXT = {
    "post": "🎬 <b>Post one movie</b>\nSend the movie name. You see a preview first.",
    "footer": "✏️ <b>Post footer</b>\nSend the text or link for the end of every new post (max 150 characters). Send - to remove it.",
    "unpost": "🗑 <b>Delete post</b>\nSend the exact movie or series name.",
    "sent": "✉️ <b>Message a user</b>\nFirst: forward a message of that person, or send their @username or user ID.",
    "channel": "➕ <b>Add channel</b>\nMake the bot admin there, then send its @username or ID. For a private channel you can add the invite link after a space.",
    "start": "📸 <b>Start image</b>\nSend the photo.",
    "db": "📊 <b>Database channel</b>\nMake the bot admin there, then send its @username or ID.",
    "admin": "➕ <b>Add Admin</b>\nForward a message of that person, or send their @username or user ID.",
    "ban": "🚫 <b>Ban a user</b>\nForward a message of that person, or send their @username or user ID.",
    "prem": "💎 <b>Give Premium</b>\nForward a message of that person, or send their @username or user ID.",
    "bc": "📣 <b>Broadcast</b>\nSend or forward the message for all users. You can check it before it goes.",
}


@app.on_callback_query(filters.regex(r"^adm\|"))
@safe
async def admin_panel_cb(client: Client, cq: CallbackQuery):
    uid = cq.from_user.id
    if uid not in ALL_ADMINS:
        return await cq.answer("Admins only", show_alert=True)
    p = cq.data.split("|")
    act, arg = p[1], p[2] if len(p) > 2 else ""
    if (act in ("add", "ask", "del") or act == "owner" or (act == "wait" and arg in ("admin", "db"))
            or (act == "run" and arg.split()[0] in OWNER_RUNS)) and uid not in ADMINS:
        return await cq.answer("Only the owner can do this", show_alert=True)
    _admin_wait.pop(uid, None)  # any other tap cancels a waiting input

    if act in ("stats", "channels"):  # same reports as the commands
        await cq.answer()
        if act == "channels":
            return await channels_cmd(client, cq.message)
        return await stats_cmd(client, cq.message)
    if act == "run":
        await cq.answer()
        m = as_command(cq, arg)
        runs = {
            "index": index_cmd, "diag": diag_cmd, "logs": logs_cmd, "topsearch": topsearch_cmd,
            "delstart": delstart_cmd, "trendmissing": trendmissing_cmd, "ping": ping_cmd,
            "del": del_cmd, "dups": dups_cmd, "dbset": dbset_cmd, "emoji": emoji_cmd, "aremojis": aremojis_cmd,
        }
        return await runs[m.command[0]](client, m)

    toast = ""
    if act == "home":
        text, kb = panel_view(uid)
    elif act == "tools":
        text, kb = tools_view()
    elif act == "posts":
        text, kb = posts_view(await store.get_meta("post_auto", "on"))
    elif act == "auto":
        new = "off" if await store.get_meta("post_auto", "on") != "off" else "on"
        await store.set_meta("post_auto", new)
        toast = f"Auto post {new.upper()}"
        text, kb = posts_view(new)
    elif act == "post":
        text = POST_ASK[arg]
        kb = InlineKeyboardMarkup(
            [[btn("✅ Yes", GREEN, callback_data=f"adm|dopost|{arg}"), btn("No", callback_data="adm|posts")]]
        )
    elif act == "dopost":
        await cq.answer()
        await edit(cq.message, *posts_view(await store.get_meta("post_auto", "on")))  # removes the Yes button, so it can't be tapped twice
        return await arpost_cmd(client, as_command(cq, f"arpost {arg}"))
    elif act == "settings":
        text, kb = settings_view()
    elif act == "owner":
        text, kb = owner_view()
    elif act in ("chdel", "chask", "chrm"):
        if act == "chask":
            text = f"Remove the channel in slot <b>{int(arg)}</b>?"
            kb = InlineKeyboardMarkup(
                [[btn("Yes, remove", RED, callback_data=f"adm|chrm|{int(arg)}"), btn("No", callback_data="adm|chdel")]]
            )
        else:
            if act == "chrm":
                await delchannel_cmd(client, as_command(cq, f"delchannel {int(arg)}"))
            chans = await get_force_channels()
            rows = [[btn(f"🗑 {c['n']}. {c['ref']}", callback_data=f"adm|chask|{c['n']}")] for c in chans]
            rows.append(back_row("adm|settings"))
            text, kb = "🗑 <b>Remove channel</b>" + ("" if chans else "\nNo channels are set."), InlineKeyboardMarkup(rows)
    elif act == "wait":
        if cq.message.chat.id != uid:
            return await cq.answer("Open /admin in the private chat with me", show_alert=True)
        _admin_wait[uid] = (arg, time.time() + ADMIN_WAIT_SECONDS)
        text = f"{WAIT_TEXT[arg]}\n{LINE}\nI wait 2 minutes."
        kb = InlineKeyboardMarkup([[btn("❌ Cancel", callback_data="adm|home")]])
    elif act == "ask":
        text = f"Remove admin <code>{int(arg)}</code>?"
        kb = InlineKeyboardMarkup(
            [[btn("Yes, remove", RED, callback_data=f"adm|del|{int(arg)}"), btn("No", callback_data="adm|admins")]]
        )
    elif act == "askprem":
        text = f"Remove premium of <code>{int(arg)}</code>?"
        kb = InlineKeyboardMarkup(
            [[btn("Yes, remove", RED, callback_data=f"adm|unprem|{int(arg)}"), btn("No", callback_data="adm|premiums")]]
        )
    elif act == "days":
        toast = "Premium added"
        await give_premium(client, int(arg), int(p[3]), cq.from_user)
        text, kb = people_view("premium")
    elif act in ("banned", "unban"):
        if act == "unban":
            BANNED.discard(int(arg))
            await save_banned()
            toast = "Unbanned"
        text, kb = people_view("banned")
    elif act in ("premiums", "unprem"):
        if act == "unprem":
            PREMIUM.pop(int(arg), None)
            await save_premium()
            toast = "Premium removed"
        text, kb = people_view("premium")
    else:
        if act == "del":
            toast = re.sub(r"<[^>]+>", "", await revoke_admin(client, int(arg)))
        text, kb = await admins_view(client, uid)
    await cq.answer(toast)
    await edit(cq.message, text, kb)


# group -4: runs before the other private message handlers, only while an admin is giving input
@app.on_message(filters.private & ~filters.service, group=-4)
async def admin_input(client: Client, m: Message):
    user = m.from_user
    if not user or user.id not in ALL_ADMINS or user.id not in _admin_wait:
        return
    kind, until = _admin_wait.pop(user.id)
    text = (m.text or "").strip()
    if time.time() > until or text.startswith("/"):
        return  # too late or a command: handle it normally
    if kind == "bc":
        await ask_broadcast(m, user.id, m, None)
        raise StopPropagation
    if kind in ("admin", "db") and user.id not in ADMINS:
        return
    done = InlineKeyboardMarkup([[btn("⬅️ Admin panel", callback_data="adm|home")]])
    if kind.startswith("msg:"):
        try:
            await m.copy(int(kind[4:]))
            result = "✅ Message sent."
        except Exception as e:
            result = f"❌ Could not send it: {esc(e)}"
        await m.reply(result, reply_markup=done, quote=True)
        raise StopPropagation
    if kind == "footer":
        if not text or len(text) > 150:
            result = "⚠️ Send text up to 150 characters. Tap the button again."
        else:
            await store.set_meta("post_footer", "" if text == "-" else text)
            result = "✅ Footer saved."
        await m.reply(result, reply_markup=done, quote=True)
        raise StopPropagation
    if kind == "unpost":
        if not text or not POST_CHANNEL:
            result = "⚠️ Send the name as text (POST_CHANNEL must be set)."
        else:
            count, failed = await poster.delete_posts(client, store, parse_chat(POST_CHANNEL), text)
            result = f"🗑 Deleted posts: {count}" + (f"\n⚠️ Failed: {failed}" if failed else "")
        await m.reply(result, reply_markup=done, quote=True)
        raise StopPropagation
    if kind == "post":
        if not text:
            await m.reply("⚠️ Send the movie name as text. Tap the button again.", reply_markup=done, quote=True)
        else:
            await arpost_cmd(client, SimpleNamespace(text=f"/arpost {text}", from_user=user, chat=m.chat, reply=m.reply))
        raise StopPropagation
    if kind in ("channel", "db", "start"):
        if (kind == "start" and not m.photo) or (kind != "start" and not text):
            await m.reply("⚠️ That is not what I need. Tap the button again.", reply_markup=done, quote=True)
        elif kind == "start":
            await setstart_cmd(client, m)
        else:
            name, handler = ("addchannel", addchannel_cmd) if kind == "channel" else ("dbset", dbset_cmd)
            await handler(client, SimpleNamespace(command=[name, *text.split()], from_user=user, chat=m.chat, reply=m.reply))
        raise StopPropagation

    origin = getattr(m, "forward_origin", None)
    sender = getattr(origin, "sender_user", None) or getattr(m, "forward_from", None)
    forwarded = bool(origin or getattr(m, "forward_date", None) or sender)
    uid = 0
    if sender:
        uid = sender.id
    elif not forwarded and re.fullmatch(r"\d{5,15}", text):
        uid = int(text)
    elif not forwarded and re.fullmatch(r"@\w{4,32}", text):
        try:
            uid = (await client.get_users(text[1:])).id
        except Exception:
            pass

    back = {"admin": "admins", "ban": "banned", "prem": "premiums", "sent": "home"}[kind]
    rows = [[btn("⬅️ Back", callback_data=f"adm|{back}")]]
    if not uid and forwarded:
        result = "⚠️ That person's account is hidden in forwards. Send their @username or user ID instead."
    elif not uid:
        result = "⚠️ I could not find that user. Send a correct @username or user ID."
    elif kind == "admin":
        result = await grant_admin(client, uid)
    elif kind == "sent":
        _admin_wait[user.id] = (f"msg:{uid}", time.time() + ADMIN_WAIT_SECONDS)
        result = f"✉️ Now send the message or file for <code>{uid}</code>. It goes at once."
    elif kind == "ban":
        if uid in ALL_ADMINS:
            result = "ℹ️ Admins/owners can't be banned."
        else:
            BANNED.add(uid)
            await save_banned()
            result = f"🚫 <b>Banned</b> <code>{uid}</code>"
            group_text(AUTO_GROUP, f"🚫 <b>User Banned</b>\n{LINE}\n🆔 ID: <code>{uid}</code>\n👑 By: {user.mention}")
    else:
        result = f"💎 For how many days? <code>{uid}</code>"
        rows.insert(0, [btn(f"{d} days", GREEN, callback_data=f"adm|days|{uid}|{d}") for d in (7, 30, 90, 365)])
    await m.reply(result, reply_markup=InlineKeyboardMarkup(rows), quote=True)
    raise StopPropagation


@app.on_message(filters.command("addadmin") & admin_place & owner_filter)
async def addadmin_cmd(client: Client, m: Message):
    uid = await resolve_target(client, m)
    if not uid:
        return await m.reply(
            "👑 <b>Add Admin</b>\n"
            + LINE
            + "\nEasiest: send /admin → Admins → Add admin.\n"
            "Or <code>/addadmin @username</code>, <code>/addadmin 123456789</code>, "
            "or <b>reply</b> to a user's message with <code>/addadmin</code>",
            quote=True,
        )
    await m.reply(await grant_admin(client, uid), quote=True)


@app.on_message(filters.command("deladmin") & admin_place & owner_filter)
async def deladmin_cmd(client: Client, m: Message):
    uid = await resolve_target(client, m)
    if not uid:
        return await m.reply("Usage: <code>/deladmin 123456789</code> or reply to the user.", quote=True)
    await m.reply(await revoke_admin(client, uid), quote=True)


@app.on_message(filters.command("admins") & admin_place & admin_filter)
async def admins_cmd(_, m: Message):
    lines = [f"{'🔱 Owner' if a in ADMINS else '👑 Admin'}  <code>{a}</code>" for a in sorted(ALL_ADMINS)]
    await m.reply("👑 <b>Admins</b>\n" + LINE + "\n" + quote("\n".join(lines)), quote=True)


# ---------- START IMAGE (admin only) ----------
@app.on_message(filters.command("setstart") & admin_place & admin_filter)
async def setstart_cmd(_, m: Message):
    src = m.reply_to_message if (m.reply_to_message and m.reply_to_message.photo) else m
    if not src.photo:
        return await m.reply(
            "🖼 <b>Set Start Image</b>\n"
            + LINE
            + "\nSend a photo with the caption <code>/setstart</code>,\n"
            "or <b>reply</b> to a photo with <code>/setstart</code>.",
            quote=True,
        )
    await store.set_meta("start_pic", src.photo.file_id)
    await m.reply_photo(src.photo.file_id, caption="✅ <b>Start image updated!</b>", quote=True)


@app.on_message(filters.command("delstart") & admin_place & admin_filter)
async def delstart_cmd(_, m: Message):
    await store.set_meta("start_pic", "")
    await m.reply("❌ Start image removed.", quote=True)


@app.on_message(filters.command("broadcast") & admin_place & admin_filter)
async def broadcast_cmd(client: Client, m: Message):
    src = m.reply_to_message
    text = m.text.split(None, 1)[1] if len(m.command) > 1 else None
    if not src and not text:
        return await m.reply(
            "📣 <b>Broadcast</b>\n"
            + LINE
            + "\n<b>Reply</b> to a message with <code>/broadcast</code>,\n"
            "or directly: <code>/broadcast your message</code>",
            quote=True,
        )

    await ask_broadcast(m, m.from_user.id, src, text)


_broadcasts: dict = {}  # admin id -> (message to copy or None, text) waiting for "Send"
_bc_running: set = set()  # admin ids whose broadcast is being sent
_bc_stop: set = set()


async def ask_broadcast(m: Message, admin_id: int, src, text):
    _broadcasts[admin_id] = (src, text)
    total = len(await store.all_user_ids())
    what = "the replied / sent message" if src else esc(text[:500])
    kb = InlineKeyboardMarkup(
        [[btn("✅ Send", GREEN, callback_data="bc|go"), btn("❌ Cancel", RED, callback_data="bc|no")]]
    )
    await m.reply(f"📣 <b>Send to {total} users?</b>\n{LINE}\n{what}", reply_markup=kb, quote=True)


@app.on_callback_query(filters.regex(r"^bc\|"))
@safe
async def broadcast_cb(client: Client, cq: CallbackQuery):
    uid = cq.from_user.id
    if uid not in ALL_ADMINS:
        return await cq.answer("Admins only", show_alert=True)
    act = cq.data.split("|")[1]
    if act == "stop":
        if _bc_running:
            _bc_stop.update(_bc_running)
        return await cq.answer("Stopping...")
    draft = _broadcasts.get(uid)
    if act == "no" or not draft:
        _broadcasts.pop(uid, None)
        await cq.answer()
        return await edit(cq.message, "❌ Broadcast cancelled." if act == "no" else "⚠️ Expired. Start it again.")
    if _bc_running:
        return await cq.answer("Another broadcast is running", show_alert=True)
    _broadcasts.pop(uid)
    _bc_running.add(uid)
    try:
        await cq.answer("Started")
        await run_broadcast(client, cq.message, uid, *draft)
    finally:
        _bc_running.discard(uid)
        _bc_stop.discard(uid)


async def run_broadcast(client: Client, status: Message, admin_id: int, src, text):
    stop_kb = InlineKeyboardMarkup([[btn("🚫 Stop", RED, callback_data="bc|stop")]])

    async def send_one(uid: int):
        if src:
            await src.copy(uid)
        else:
            await client.send_message(uid, text, link_preview_options=NO_PREVIEW)

    user_ids = await store.all_user_ids()
    total = len(user_ids)
    await status.edit_text(f"📣 Starting broadcast... <b>{total}</b> users", reply_markup=stop_kb)
    ok = blocked = fail = 0
    last_edit = time.time()

    for i, uid in enumerate(user_ids, 1):
        if admin_id in _bc_stop:
            break
        try:
            try:
                await send_one(uid)
            except FloodWait as e:
                await asyncio.sleep(e.value)
                await send_one(uid)
            ok += 1
        except (UserIsBlocked, InputUserDeactivated, PeerIdInvalid):
            blocked += 1
            await store.delete_user(uid)  # remove users who blocked the bot from the list
            _known_users.discard(uid)
        except Exception:
            fail += 1

        if time.time() - last_edit > 3:
            last_edit = time.time()
            try:
                await status.edit_text(
                    f"📣 Broadcast in progress...\n{progress_bar(i, total)} <b>{i}/{total}</b>",
                    reply_markup=stop_kb,
                )
            except Exception:
                pass
        await asyncio.sleep(0.05)

    await status.edit_text(
        ("🚫 <b>Broadcast Stopped</b>\n" if admin_id in _bc_stop else "✅ <b>Broadcast Complete</b>\n")
        + LINE
        + "\n"
        + quote(
            f"📨 <b>Sent</b> : <b>{ok}</b>\n"
            f"🚫 <b>Blocked/Deleted (removed from list)</b> : <b>{blocked}</b>\n"
            f"⚠️ <b>Failed</b> : <b>{fail}</b>"
        )
    )


@app.on_message(filters.command("index") & admin_place & admin_filter)
async def index_cmd(_, m: Message):
    full = len(m.command) > 1 and m.command[1].lower() == "full"
    status = await m.reply("🔄 Scanning the DB channel, please wait...", quote=True)
    last_edit = [0.0]

    async def progress(done, total, found):
        if time.time() - last_edit[0] < 3:
            return
        last_edit[0] = time.time()
        try:
            await status.edit_text(
                f"🔄 Scan in progress...\n{progress_bar(done, total)} <b>{done}/{total}</b>\n"
                f"📁 Files found: <b>{found}</b>"
            )
        except Exception:
            pass

    try:
        found, last_id = await scan_db_channel(full=full, progress=progress)
    except Exception as e:
        return await status.edit_text(
            f"❌ <b>Scan failed</b>\n{esc(e)}\n\nIs the bot an admin in the DB channel and able to post? Please check."
        )
    total = await store.count_files()
    await status.edit_text(
        "✅ <b>Scan Complete</b>\n"
        + LINE
        + "\n"
        + quote(
            f"🔎 <b>Found this time</b> : <b>{found}</b> files\n"
            f"📁 <b>Total indexed</b> : <b>{total}</b>\n"
            f"🆔 <b>Last message id</b> : <code>{last_id}</code>"
        )
    )


ADDCHANNEL_USAGE = (
    "➕ <b>Add Force-Join Channel</b>\n"
    + LINE
    + "\n<code>/addchannel 1 @username</code>\n"
    "<code>/addchannel 2 -1001234567890</code>\n"
    "<code>/addchannel 3 -1001234567890 https://t.me/+InviteLink</code>\n"
    "<code>/addchannel @username</code> (goes into an empty slot automatically)\n\n"
    "Slots 1 to 10. Using the same slot again replaces the old channel.\n"
    "The bot must be an <b>admin</b> in that channel."
)


@app.on_message(filters.command("addchannel") & admin_place & admin_filter)
async def addchannel_cmd(client: Client, m: Message):
    args = m.command[1:]
    if not args:
        return await m.reply(ADDCHANNEL_USAGE, quote=True)

    if re.fullmatch(r"\d{1,2}", args[0]) and len(args) >= 2:
        slot, rest = int(args[0]), args[1:]
    else:
        used = {c["n"] for c in await get_force_channels()}
        slot = next((i for i in range(1, 11) if i not in used), None)
        if slot is None:
            return await m.reply(
                "⚠️ All 10 slots are full. Give a slot number to replace one, or use /delchannel.",
                quote=True,
            )
        rest = args
    if not 1 <= slot <= 10:
        return await m.reply("⚠️ Slot must be between 1 and 10.", quote=True)

    ref = parse_chat(rest[0])
    link = rest[1] if len(rest) > 1 else ""

    try:
        chat = await client.get_chat(ref)
    except Exception as e:
        return await m.reply(
            f"❌ <b>Channel not found</b>\n{esc(e)}\n\nFirst make the bot an <b>admin</b> in that channel, then run the command again.",
            quote=True,
        )

    is_admin = False
    try:
        me = await client.get_chat_member(chat.id, "me")
        is_admin = me.status in (enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER)
    except Exception:
        pass

    if not link:
        if chat.username:
            link = f"https://t.me/{chat.username}"
        else:
            try:
                link = await client.export_chat_invite_link(chat.id)
            except Exception:
                link = ""

    await store.set_channel(slot, str(chat.id), link)

    note = ""
    if not is_admin:
        note += "\n⚠️ The bot doesn't appear to be an admin in this channel. The join check will only work once it is."
    if not link:
        note += "\n⚠️ This is a private channel and no link was found. Add an invite link at the end of the command."
    await m.reply(
        "✅ <b>Channel Added</b>\n"
        + LINE
        + "\n"
        + quote(
            f"🔢 <b>Slot</b> : <b>{slot}</b>\n"
            f"📢 <b>Name</b> : <b>{esc(chat.title)}</b>\n"
            f"🆔 <b>ID</b> : <code>{chat.id}</code>\n"
            f"🔗 <b>Link</b> : {esc(link) or 'none'}"
        )
        + note,
        quote=True,
        link_preview_options=NO_PREVIEW,
    )


@app.on_message(filters.command("delchannel") & admin_place & admin_filter)
async def delchannel_cmd(_, m: Message):
    if len(m.command) < 2 or not m.command[1].isdigit():
        return await m.reply("Usage: <code>/delchannel 1</code>", quote=True)
    slot = int(m.command[1])
    await store.del_channel(slot)
    if any(c["n"] == slot for c in ENV_CHANNELS):
        await store.set_channel(slot, "", "")  # disable the slot that comes from env
    await m.reply(f"❌ Slot <b>{slot}</b> removed.", quote=True)


@app.on_message(filters.command("channels") & admin_place & admin_filter)
async def channels_cmd(client: Client, m: Message):
    chans = await get_force_channels()
    if not chans:
        return await m.reply("📢 No force-join channels are set. Use /addchannel.", quote=True)

    blocks = []
    for c in chans:
        title, bot_ok = "? Not found", False
        try:
            chat = await client.get_chat(c["ref"])
            title = chat.title
            me = await client.get_chat_member(chat.id, "me")
            bot_ok = me.status in (enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER)
        except Exception:
            pass
        blocks.append(
            f"<b>{c['n']}. {esc(title)}</b>\n"
            f"🆔 <code>{c['ref']}</code>\n"
            f"🔗 {esc(c['link']) or 'no link'}\n"
            f"🤖 Bot: {'✅ Admin' if bot_ok else '⚠️ Not admin'}"
        )
    await m.reply(
        "📢 <b>Force-Join Channels</b>\n" + LINE + "\n" + quote("\n\n".join(blocks)),
        quote=True,
        link_preview_options=NO_PREVIEW,
    )


# ----------------------------------------------------------------------------
# /sent : admins send a message or a file to a user's DM (works in the bot chat and in the group)
# ----------------------------------------------------------------------------
SENT_USAGE = (
    "✉️ <b>Send To User</b>\n"
    + LINE
    + "\n<code>/sent 123456789 your message</code> - text to that user\n"
    "Reply to a file/message with <code>/sent 123456789</code> - sends it to that user\n"
    "Send a file with the caption <code>/sent 123456789 text</code> - file + text\n\n"
    "<b>In the auto-reply group:</b> reply to the user's card/message with\n"
    "<code>/sent your text</code> (or a file with caption <code>/sent text</code>) - no id needed.\n"
    + LINE
)


def target_from_card(reply) -> int:
    """User id from a card/mirrored message that the BOT posted (the 'ID: 123' line)."""
    if reply and reply.from_user and getattr(reply.from_user, "is_self", False):
        found = re.search(r"ID:\s*(\d{4,15})", reply.text or reply.caption or "")
        if found:
            return int(found.group(1))
    return 0


def media_file_id(msg):
    if not msg or not msg.media:
        return None
    return getattr(getattr(msg, msg.media.value, None), "file_id", None)


@app.on_message(filters.command("sent") & admin_place & admin_filter)
async def sent_cmd(client: Client, m: Message):
    raw = (m.text or m.caption or "").strip()
    pieces = raw.split(None, 2)
    reply = m.reply_to_message
    explicit = len(pieces) >= 2 and re.fullmatch(r"\d{5,15}", pieces[1]) is not None
    if explicit:
        uid = int(pieces[1])
        rest = pieces[2].strip() if len(pieces) > 2 else ""
    else:
        uid = target_from_card(reply)
        rest = raw.split(None, 1)[1].strip() if len(pieces) > 1 else ""
    if not uid:
        return await m.reply(SENT_USAGE, quote=True)

    src = None if (not explicit and target_from_card(reply)) else reply  # a card is only context
    no_fmt = enums.ParseMode.DISABLED
    try:
        if media_file_id(m):  # the command message itself carries a file
            kind = m.media.name.lower()
            await client.send_cached_media(uid, media_file_id(m), caption=rest, parse_mode=no_fmt)
        elif rest and src and media_file_id(src):  # replied file + new caption
            kind = src.media.name.lower()
            await client.send_cached_media(uid, media_file_id(src), caption=rest, parse_mode=no_fmt)
        elif rest:
            kind = "text"
            await client.send_message(uid, rest, parse_mode=no_fmt, link_preview_options=NO_PREVIEW)
        elif src:  # copy the replied message as it is (text, file, photo, ...)
            kind = src.media.name.lower() if src.media else "text"
            await src.copy(uid)
        else:
            return await m.reply(SENT_USAGE, quote=True)
    except (UserIsBlocked, InputUserDeactivated):
        return await m.reply(f"❌ <code>{uid}</code> has blocked the bot or deleted the account.", quote=True)
    except PeerIdInvalid:
        return await m.reply(
            f"❌ The bot doesn't know <code>{uid}</code>. The user must press /start in the bot first.",
            quote=True,
        )
    except FloodWait as e:
        return await m.reply(f"⚠️ Telegram says wait {e.value}s, try again.", quote=True)
    except Exception as e:
        return await m.reply(f"❌ <b>Failed</b>\n{esc(e)}", quote=True)

    await m.reply(f"✅ <b>Sent</b> ({kind}) → <code>{uid}</code>", quote=True)
    if AUTO_GROUP and m.chat.id != AUTO_GROUP:  # keep a record in the group when used in the bot chat
        group_text(
            AUTO_GROUP,
            "✉️ <b>Reply Sent To User</b>\n"
            + LINE
            + "\n"
            + quote(
                f"🆔 <b>ID</b> : <code>{uid}</code>\n"
                f"📎 <b>Type</b> : {kind}\n"
                f"👑 <b>By</b> : {m.from_user.mention}\n"
                f"🕒 <b>Time</b> : {now_ist()}"
            ),
        )


# ----------------------------------------------------------------------------
# GROUPS: bot is admin -> all user commands work. Bot is not admin -> only /start, and it asks for admin
# ----------------------------------------------------------------------------
@app.on_message(filters.command("start") & group_not_admin)
@safe
async def start_need_admin(client: Client, m: Message):
    if not m.from_user:
        return
    lang = await lang_of(m.from_user)
    kb = None
    if BOT_USERNAME:
        kb = InlineKeyboardMarkup([[btn(f"🤖 @{BOT_USERNAME}", BLUE, url=f"https://t.me/{BOT_USERNAME}")]])
    reply = await m.reply(f"👑 {tr(lang, 'a_needadmin')}", reply_markup=kb, quote=True)
    schedule_delete(reply)


@app.on_chat_member_updated()
async def bot_status_changed(_, update):
    """The bot was made admin (or removed) -> forget the cached answer, the next message uses the new status."""
    try:
        _admin_cache.pop(update.chat.id, None)
    except Exception:
        pass


# ----------------------------------------------------------------------------
# /logs : latest logs and every error -> LOG_GROUP (as files)
# ----------------------------------------------------------------------------
async def send_text_file(client: Client, chat, text: str, name: str, caption: str):
    data = io.BytesIO(text.encode("utf-8", "replace"))
    data.name = name
    await client.send_document(chat, data, file_name=name, caption=caption)


@app.on_message(filters.command("logs") & admin_place & admin_filter)
@safe
async def logs_cmd(client: Client, m: Message):
    arg = m.command[1].lower() if len(m.command) > 1 else ""
    only_errors = arg in ("err", "error", "errors")
    count = min(int(arg), 3000) if arg.isdigit() else 500
    target = LOG_GROUP or m.chat.id
    lines = list(RING.lines)[-count:]
    errors = list(RING.errors)[-300:]
    when = now_ist()
    try:
        await client.send_message(
            target,
            "📜 <b>Logs</b>\n"
            + LINE
            + "\n"
            + quote(
                f"👑 <b>Asked by</b> : {m.from_user.mention}\n"
                f"🕒 <b>Time</b> : {when}\n"
                f"⏱ <b>Uptime</b> : {fmt_uptime(time.time() - START_TIME)}\n"
                f"📊 <b>Entries</b> : {len(lines)} • warnings/errors: {len(errors)}"
            ),
            link_preview_options=NO_PREVIEW,
        )
        if errors:
            await send_text_file(
                client, target, "\n".join(errors), "errors.log", f"❌ Errors and warnings • {when}"
            )
        else:
            await client.send_message(target, f"✅ No errors or warnings since the bot started • {when}")
        if not only_errors:
            await send_text_file(client, target, "\n".join(lines), "bot.log", f"📜 Last {len(lines)} log entries • {when}")
    except Exception as e:
        return await m.reply(f"❌ Could not send the logs to the log group: {esc(e)}", quote=True)
    if target != m.chat.id:
        await m.reply("✅ Logs sent to the log group.", quote=True)


@app.on_message(filters.command("ping") & admin_place & admin_filter)
async def ping_cmd(_, m: Message):
    start = time.time()
    sent = await m.reply("🏓 ...", quote=True)
    ms = int((time.time() - start) * 1000)
    await sent.edit_text(
        f"🏓 <b>Pong</b> {ms} ms\n⏱ Uptime: {fmt_uptime(time.time() - START_TIME)}\n"
        f"📁 Files: {await store.count_files()} • 👥 Users: {await store.count_users()}"
    )


# ----------------------------------------------------------------------------
# BAN / UNBAN : a banned user is ignored everywhere (private chat, groups, buttons)
# ----------------------------------------------------------------------------
BANNED = set()


async def save_banned():
    await store.set_meta("banned", " ".join(str(u) for u in sorted(BANNED)))


@app.on_message(filters.all, group=-2)
async def ban_gate_message(_, m: Message):
    user = m.from_user
    if user and user.id in BANNED and user.id not in ALL_ADMINS:
        raise StopPropagation


@app.on_callback_query(group=-2)
async def ban_gate_callback(_, cq: CallbackQuery):
    if cq.from_user.id in BANNED and cq.from_user.id not in ALL_ADMINS:
        await cq.answer("🚫", show_alert=True)
        raise StopPropagation
    # Old button: Telegram no longer gives the message (cq.message is None). Handlers that need the
    # message would crash, so the user just gets a short "expired" alert.
    if cq.message is None and not (cq.data or "").startswith(_NO_MESSAGE_OK):
        try:
            await cq.answer(tr(await lang_of(cq.from_user), "a_expired"), show_alert=True)
        except Exception:
            pass
        raise StopPropagation


async def ban_target(client: Client, m: Message) -> int:
    """User id from: /ban 123456 | a bot card (ID: 123) | the replied user | @username."""
    if len(m.command) > 1:
        arg = m.command[1].lstrip("@")
        if re.fullmatch(r"\d{5,15}", arg):
            return int(arg)
        try:
            return (await client.get_users(arg)).id
        except Exception:
            return 0
    card = target_from_card(m.reply_to_message)
    if card:
        return card
    r = m.reply_to_message
    if r and r.from_user and not getattr(r.from_user, "is_self", False):
        return r.from_user.id
    return 0


@app.on_message(filters.command("ban") & admin_place & admin_filter)
@safe
async def ban_cmd(client: Client, m: Message):
    uid = await ban_target(client, m)
    if not uid:
        return await m.reply(
            "🚫 <b>Ban</b>\n" + LINE + "\n<code>/ban 123456789</code>\n<code>/ban @username</code>\n"
            "or reply to the user's card/message with <code>/ban</code>",
            quote=True,
        )
    if uid in ALL_ADMINS:
        return await m.reply("ℹ️ Admins/owners can't be banned.", quote=True)
    BANNED.add(uid)
    await save_banned()
    await m.reply(f"🚫 <b>Banned</b> <code>{uid}</code>", quote=True)
    group_text(
        AUTO_GROUP,
        f"🚫 <b>User Banned</b>\n{LINE}\n🆔 ID: <code>{uid}</code>\n👑 By: {m.from_user.mention}\n🕒 {now_ist()}",
    )


@app.on_message(filters.command("unban") & admin_place & admin_filter)
@safe
async def unban_cmd(client: Client, m: Message):
    uid = await ban_target(client, m)
    if not uid or uid not in BANNED:
        return await m.reply("Usage: <code>/unban 123456789</code> (the user must be banned)", quote=True)
    BANNED.discard(uid)
    await save_banned()
    await m.reply(f"✅ <b>Unbanned</b> <code>{uid}</code>", quote=True)


@app.on_message(filters.command("banned") & admin_place & admin_filter)
async def banned_cmd(_, m: Message):
    rows = "\n".join(f"🚫 <code>{u}</code>" for u in sorted(BANNED)) or "none"
    await m.reply(f"🚫 <b>Banned Users</b>\n{LINE}\n{rows}", quote=True)


# ----------------------------------------------------------------------------
# /diag : checks every part that sends files and tells what is wrong (admins)
# ----------------------------------------------------------------------------
@app.on_message(filters.command("diag") & admin_place & admin_filter)
async def diag_cmd(client: Client, m: Message):
    lines = []

    def add(good, text):
        lines.append(("✅ " if good is True else "❌ " if good is False else "🔹 ") + text)

    status = await m.reply("🔍 Checking, please wait...", quote=True)

    try:  # 1) library
        import pyrogram

        add(True, f"Library: pyrogram {getattr(pyrogram, '__version__', '?')} • "
                  f"button colors: {'yes' if getattr(enums, 'ButtonStyle', None) else 'no'}")
    except Exception as e:
        add(False, f"Library: {e}")

    try:  # 2) database
        add(True, f"Database: {'MongoDB' if store.persistent else 'SQLite (may be lost on restart)'} • "
                  f"files {await store.count_files()} • users {await store.count_users()}")
    except Exception as e:
        add(False, f"Database error: {e}")

    try:  # 3) DB channel
        chat = await client.get_chat(DB_CHANNEL)
        me = await client.get_chat_member(chat.id, "me")
        is_adm = me.status in (enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER)
        add(is_adm, f"DB channel: {esc(chat.title)} ({DB_CHANNEL}) • bot is {'admin' if is_adm else 'NOT admin'}")
    except Exception as e:
        add(False, f"DB channel {DB_CHANNEL}: {esc(e)}")

    sample = None
    try:  # 4) search + buttons
        found = await store.find_any(["a", "e", "i", "o", "u"], limit=1)
        if not found:
            add(False, "No files in the database. Post files in the DB channel or run /index full")
        else:
            sample = found[0]
            word = next((w for w in norm(sample[1]).split() if len(w) >= 3), norm(sample[1])[:3])
            token = f"diag{m.from_user.id}"
            cache_query(token, word)
            text, kb = await build_page(word, 0, token, await lang_of(m.from_user))
            rows = (getattr(kb, "inline_keyboard", None) or getattr(kb, "rows", None) or []) if kb else []
            file_btns = [b for row in rows for b in row if (b.callback_data or "").startswith("get|")]
            add(bool(text and file_btns), f"Search '{esc(word)}': {len(file_btns)} file button(s) shown")
    except Exception as e:
        add(False, f"Search/buttons error: {esc(type(e).__name__)}: {esc(e)}")

    try:  # 4b) movie info API (posters, ratings, trending)
        t0 = time.time()
        info = await moviedb.lookup("Inception", min_score=0.5, timeout=12)
        ms = int((time.time() - t0) * 1000)
        states = ", ".join(f"{k}: {v}" for k, v in moviedb.status().items())
        if info:
            add(True, f"Movie info API: works ({esc(info['source'])}, {ms} ms) • {states}")
        else:
            add(False, f"Movie info API: no answer ({ms} ms) • {states}")
    except Exception as e:
        add(False, f"Movie info API error: {esc(type(e).__name__)}: {esc(e)}")

    if sample:  # 5) real sending
        errors = []
        try:
            sent = await send_file(client, m.from_user, await lang_of(m.from_user), sample[0], errors)
            add(bool(sent), f"Sending '{esc(sample[1][:40])}' to you: " + ("sent" if sent else "FAILED"))
            for err in errors:
                add(False, esc(err[:300]))
        except Exception as e:
            add(False, f"Sending error: {esc(type(e).__name__)}: {esc(e)}")

    for ch in await get_force_channels():  # 6) force-join channels
        try:
            chat = await client.get_chat(ch["ref"])
            me = await client.get_chat_member(chat.id, "me")
            is_adm = me.status in (enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER)
            add(is_adm, f"Join channel {ch['n']}: {esc(chat.title)} • bot {'admin' if is_adm else 'NOT admin (join check will not work)'}")
        except Exception as e:
            add(False, f"Join channel {ch['n']} ({ch['ref']}): {esc(e)}")

    for name, ref in (("Log group", LOG_GROUP), ("Auto-reply group", AUTO_GROUP)):  # 7) groups
        if not ref:
            add(None, f"{name}: not set")
            continue
        try:
            chat = await client.get_chat(ref)
            add(True, f"{name}: {esc(chat.title)} ({ref})")
        except Exception as e:
            add(False, f"{name} {ref}: {esc(e)}")

    add(bool(BOT_USERNAME), f"Bot username: @{BOT_USERNAME or '?'} (group buttons need it)")
    add(None, f"Groups: commands work where the bot is admin • plain text search in groups: "
              f"{'ON' if GROUP_TEXT_SEARCH else 'OFF'} • language on every /start: {'ON' if ASK_LANGUAGE_ON_START else 'OFF'}")
    add(None, f"Search: strict name {'ON' if STRICT_SEARCH else 'OFF'} • did you mean {'ON' if SUGGESTIONS else 'OFF'} • exact name first {'ON' if EXACT_FIRST else 'OFF'} • related results {'ON' if FUZZY_SEARCH else 'OFF'} "
              f"• posters {'ON' if POSTER_ON_SEARCH else 'OFF'}")
    add(None, f"Premium: {sum(1 for u in PREMIUM.values() if u > time.time())} user(s) • free daily limit: "
              f"{FREE_DAILY_LIMIT or 'none'}")
    add(None, ty_status_text())
    add(None, f"Admins: {len(ALL_ADMINS)} • auto-delete: {minutes() if AUTO_DELETE_SECONDS > 0 else 'off'} min")
    await status.edit_text("🩺 <b>Diagnosis</b>\n" + LINE + "\n" + "\n".join(lines))


# ----------------------------------------------------------------------------
# OWNER COMMANDS: /del (delete a file from the database) and /dbset (set the DB channel)
# Only the owners from env ADMINS can use these.
# ----------------------------------------------------------------------------
def del_confirm_view(row: dict):
    title = row.get("title") or f"file_{row['msg_id']}"
    mid = row["msg_id"]
    text = (
        "🗑 <b>Delete This File?</b>\n"
        + LINE
        + "\n"
        + quote(
            f"{file_icon(title)} <b>{esc(title[:200])}</b>\n"
            f"💾 <b>Size</b> : <b>{human(row.get('size', 0))}</b>\n"
            f"🆔 <b>Message id</b> : <code>{mid}</code>"
        )
        + "\n<b>DB Only</b> = removed from search, the file stays in the channel "
        "(it comes back if you run /index full).\n"
        "<b>DB + Channel</b> = also deleted from the DB channel."
    )
    kb = InlineKeyboardMarkup(
        [
            [
                btn("🗄 DB Only", RED, callback_data=f"dly|{mid}|db"),
                btn("🗑 DB + Channel", RED, callback_data=f"dly|{mid}|all"),
            ],
            [InlineKeyboardButton("« Cancel", callback_data="dln")],
        ]
    )
    return text, kb


async def del_cmd_old(_, m: Message):
    arg = m.text.split(None, 1)[1].strip() if len(m.command) > 1 else ""
    if not arg:
        return await m.reply(
            "🗑 <b>Delete File</b>\n"
            + LINE
            + "\n<code>/del KGF</code> - search and pick the file to delete\n"
            "<code>/del 1234</code> - delete by message id (DB channel)\n"
            + LINE,
            quote=True,
        )

    if arg.lstrip("#").isdigit():
        row = await store.get_file(int(arg.lstrip("#")))
        if not row:
            return await m.reply("ℹ️ No file with this id in the database.", quote=True)
        text, kb = del_confirm_view(row)
        return await m.reply(text, reply_markup=kb, quote=True)

    results = await store.find(norm(arg).split())
    if not results:
        return await m.reply("ℹ️ Nothing found. Try a shorter name.", quote=True)
    shown = results[:10]
    rows = [
        [
            InlineKeyboardButton(
                f"🗑 {human(size)} ┃ {title[:38]}", callback_data=f"dl|{mid}"
            )
        ]
        for mid, title, size in shown
    ]
    rows.append([InlineKeyboardButton("« Cancel", callback_data="dln")])
    more = f"\n⚠️ Showing 10 of {len(results)}. Use a more specific name." if len(results) > 10 else ""
    await m.reply(
        "🗑 <b>Pick The File To Delete</b>\n" + LINE + f"\n🔎 Found: <b>{len(results)}</b>{more}",
        reply_markup=InlineKeyboardMarkup(rows),
        quote=True,
    )


@app.on_callback_query(filters.regex(r"^dl\|"))
async def del_pick_cb(_, cq: CallbackQuery):
    if cq.from_user.id not in ADMINS:
        return await cq.answer("Only the owner can do this.", show_alert=True)
    row = await store.get_file(int(cq.data.split("|")[1]))
    if not row:
        return await cq.answer("This file is already removed.", show_alert=True)
    text, kb = del_confirm_view(row)
    await edit(cq.message, text, kb)
    await cq.answer()


@app.on_callback_query(filters.regex(r"^dly\|"))
async def del_yes_cb(client: Client, cq: CallbackQuery):
    if cq.from_user.id not in ADMINS:
        return await cq.answer("Only the owner can do this.", show_alert=True)
    _, mid, mode = cq.data.split("|")
    mid = int(mid)
    row = await store.get_file(mid)
    title = (row or {}).get("title") or f"file_{mid}"
    existed = await store.delete_file(mid)
    lines = ["✅ Removed from the database." if existed else "ℹ️ It was not in the database."]
    if mode == "all":
        try:
            await client.delete_messages(DB_CHANNEL, mid)
            lines.append("✅ Deleted from the DB channel.")
        except Exception as e:
            lines.append(f"⚠️ Could not delete from the channel: {esc(e)}")
    await edit(
        cq.message,
        "✅ <b>Done</b>\n" + LINE + f"\n{file_icon(title)} <b>{esc(title[:200])}</b>\n" + "\n".join(lines),
    )
    await cq.answer("Deleted ✅")


@app.on_callback_query(filters.regex(r"^dln$"))
async def del_no_cb(_, cq: CallbackQuery):
    await edit(cq.message, "❌ Cancelled.")
    await cq.answer()


@app.on_message(filters.command("dbset") & admin_place & owner_filter)
async def dbset_cmd(client: Client, m: Message):
    if len(m.command) < 2:
        files = await store.count_files()
        return await m.reply(
            "🗄 <b>Database Channel</b>\n"
            + LINE
            + "\n"
            + quote(f"🆔 <b>Current</b> : <code>{DB_CHANNEL}</code>\n📁 <b>Files indexed</b> : <b>{files}</b>")
            + "\n<code>/dbset -1001234567890</code>\n"
            "<code>/dbset @channelusername</code>\n\n"
            "The bot must be an <b>admin</b> in the new channel.",
            quote=True,
        )

    ref = parse_chat(m.command[1])
    try:
        chat = await client.get_chat(ref)
    except Exception as e:
        return await m.reply(
            f"❌ <b>Channel not found</b>\n{esc(e)}\n\nFirst make the bot an <b>admin</b> in that channel, then try again.",
            quote=True,
        )

    try:
        me = await client.get_chat_member(chat.id, "me")
        bot_ok = me.status in (enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER)
    except Exception:
        bot_ok = False
    if not bot_ok:
        return await m.reply(
            f"❌ The bot is not an <b>admin</b> in <b>{esc(chat.title)}</b>.\nMake it an admin and run the command again.",
            quote=True,
        )
    if chat.id == DB_CHANNEL:
        return await m.reply("ℹ️ This is already the database channel.", quote=True)

    kb = InlineKeyboardMarkup(
        [
            [btn("✅ Keep Old Files", GREEN, callback_data=f"dbs|keep|{chat.id}")],
            [btn("🗑 Clear Old Files", RED, callback_data=f"dbs|clear|{chat.id}")],
            [InlineKeyboardButton("« Cancel", callback_data="dln")],
        ]
    )
    await m.reply(
        "🗄 <b>Change Database Channel?</b>\n"
        + LINE
        + "\n"
        + quote(
            f"📢 <b>New</b> : <b>{esc(chat.title)}</b>\n"
            f"🆔 <b>ID</b> : <code>{chat.id}</code>\n"
            f"📁 <b>Files in database now</b> : <b>{await store.count_files()}</b>"
        )
        + "\n<b>Keep Old Files</b> = old files stay searchable (they are sent with their saved file id). "
        "Message ids start from 1 in every channel, so a few old entries can get replaced.\n"
        "<b>Clear Old Files</b> = the database is emptied and only the new channel is indexed.\n\n"
        "The new channel is scanned fully after you choose.",
        reply_markup=kb,
        quote=True,
    )


async def _scan_after_dbset(msg: Message):
    try:
        found, last_id = await scan_db_channel(full=True)
        total = await store.count_files()
        text = (
            "✅ <b>Database Channel Updated</b>\n"
            + LINE
            + "\n"
            + quote(
                f"🔎 <b>Files found in new channel</b> : <b>{found}</b>\n"
                f"📁 <b>Total in database</b> : <b>{total}</b>\n"
                f"🆔 <b>Last message id</b> : <code>{last_id}</code>"
            )
        )
    except Exception as e:
        text = (
            f"⚠️ <b>Channel saved, but the scan failed</b>\n{esc(e)}\n\n"
            "Make sure the bot is an admin there and can post, then run /index full."
        )
    await edit(msg, text)


@app.on_callback_query(filters.regex(r"^dbs\|"))
async def dbset_cb(client: Client, cq: CallbackQuery):
    global DB_CHANNEL
    if cq.from_user.id not in ADMINS:
        return await cq.answer("Only the owner can do this.", show_alert=True)
    _, mode, cid = cq.data.split("|")
    if mode == "clear":
        await store.clear_files()
    DB_CHANNEL = int(cid)
    await store.set_meta("db_channel", str(DB_CHANNEL))
    await store.set_meta("last_scanned", "0")
    await edit(
        cq.message,
        "🔄 <b>Database channel changed.</b>\n" + LINE + f"\n🆔 New: <code>{DB_CHANNEL}</code>\nScanning the channel, please wait...",
    )
    await cq.answer("Saved ✅")
    task = asyncio.create_task(_scan_after_dbset(cq.message))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


# ----------------------------------------------------------------------------
# GATE: private chat = language first, then the force-join check (used by the new commands)
# ----------------------------------------------------------------------------
async def gate(client: Client, m: Message, user) -> bool:
    """True when the user may continue. Otherwise the language / join screen was already sent."""
    if m.chat.id < 0:
        return True
    if not await has_chosen_lang(user.id):
        await m.reply(lang_pick_text(), reply_markup=lang_keyboard(), quote=True)
        return False
    missing = await not_joined(client, user.id)
    if missing:
        text, kb = await join_view(missing, await lang_of(user))
        await m.reply(text, reply_markup=kb, quote=True)
        return False
    await register_user(user.id)
    return True


# ----------------------------------------------------------------------------
# PREMIUM COMMANDS
# ----------------------------------------------------------------------------
def fmt_date(ts: float) -> str:
    return datetime.fromtimestamp(ts, IST).strftime("%d %b %Y")


def perk_lines() -> str:
    lines = []
    if FREE_DAILY_LIMIT > 0:
        lines.append(f"👑 Unlimited downloads (free users: {FREE_DAILY_LIMIT} per day)")
    if PREMIUM_NO_AUTODELETE and AUTO_DELETE_SECONDS > 0:
        lines.append("👑 Your files are never auto-deleted")
    if PREMIUM_SKIP_JOIN:
        lines.append("👑 No need to join the channels")
    if FLOOD_LIMIT > 0:
        lines.append("👑 No search speed limit")
    lines.append("👑 Priority support")
    return "\n".join(lines)


async def premium_args(client: Client, m: Message):
    """(user id, days) from: reply + days | user id or @username + days. Days default to 30."""
    args = m.command[1:]
    r = m.reply_to_message
    uid = target_from_card(r)
    if not uid and r and r.from_user and not getattr(r.from_user, "is_self", False):
        uid = r.from_user.id
    if uid:
        days_arg = args[0] if args else ""
    else:
        days_arg = args[1] if len(args) > 1 else ""
        if args:
            arg = args[0].lstrip("@")
            if re.fullmatch(r"\d{5,15}", arg):
                uid = int(arg)
            else:
                try:
                    uid = (await client.get_users(arg)).id
                except Exception:
                    uid = 0
    days = int(days_arg) if days_arg.isdigit() else 30
    return uid, max(1, min(days, 3650))


@app.on_message(filters.command("addpremium") & admin_place & admin_filter)
@safe
async def addpremium_cmd(client: Client, m: Message):
    uid, days = await premium_args(client, m)
    if not uid:
        return await m.reply(
            "💎 <b>Add Premium</b>\n"
            + LINE
            + "\n<code>/addpremium 123456789 30</code> - 30 days\n"
            "<code>/addpremium @username 7</code> - 7 days\n"
            "or <b>reply</b> to the user's message / card with <code>/addpremium 30</code>\n"
            "Days are optional (default 30). Giving it again adds more days.\n"
            + LINE,
            quote=True,
        )
    await m.reply(await give_premium(client, uid, days, m.from_user), quote=True)


async def give_premium(client: Client, uid: int, days: int, by) -> str:
    PREMIUM[uid] = max(PREMIUM.get(uid, 0), time.time()) + days * 86400
    await save_premium()
    until = fmt_date(PREMIUM[uid])
    told = "✅ user was told"
    try:
        lang = await lang_of_id(uid)
        await client.send_message(
            uid,
            f"💎 <b>{tr(lang, 'plan_prem')}</b> ✅\n{LINE}\n"
            + quote(f"📅 <b>{tr(lang, 'plan_exp')}</b> : <b>{until}</b>\n\n{perk_lines()}")
            + "\n/myplan",
        )
    except Exception:
        told = "⚠️ could not message the user (he must press /start first)"
    group_text(
        AUTO_GROUP,
        f"💎 <b>Premium Added</b>\n{LINE}\n"
        + quote(
            f"🆔 <b>ID</b> : <code>{uid}</code>\n📅 <b>Until</b> : {until}\n"
            f"👑 <b>By</b> : {by.mention}\n🕒 <b>Time</b> : {now_ist()}"
        ),
    )
    return (
        f"💎 <b>Premium Added</b>\n{LINE}\n"
        + quote(f"🆔 <b>ID</b> : <code>{uid}</code>\n📅 <b>Until</b> : <b>{until}</b> (+{days} days)\n{told}")
    )


@app.on_message(filters.command("delpremium") & admin_place & admin_filter)
@safe
async def delpremium_cmd(client: Client, m: Message):
    uid = await ban_target(client, m)
    if not uid or uid not in PREMIUM:
        return await m.reply("Usage: <code>/delpremium 123456789</code> (the user must be premium)", quote=True)
    PREMIUM.pop(uid, None)
    await save_premium()
    await m.reply(f"❌ <b>Premium Removed</b>\n{LINE}\n🆔 ID: <code>{uid}</code>", quote=True)


@app.on_message(filters.command("premiums") & admin_place & admin_filter)
async def premiums_cmd(_, m: Message):
    now = time.time()
    rows = [
        f"💎 <code>{u}</code> ┃ until {fmt_date(t)} ({int((t - now) // 86400)}d)"
        for u, t in sorted(PREMIUM.items(), key=lambda kv: kv[1])
        if t > now
    ]
    await m.reply(
        f"💎 <b>Premium Users</b> ({len(rows)})\n{LINE}\n" + quote("\n".join(rows[:60]) or "none"),
        quote=True,
    )


def plan_view(user, lang: str, with_home: bool = False, total: int = None):
    """(text, keyboard) of 'My Plan' (the /myplan command and the 💎 button on the home screen)."""
    admin = user.id in ALL_ADMINS
    prem = is_premium(user.id)
    used = downloads_today(user.id)
    if admin:
        plan = f"👑 {tr(lang, 'plan_admin')}"
    elif prem:
        plan = f"💎 {tr(lang, 'plan_prem')}"
    else:
        plan = f"🆓 {tr(lang, 'plan_free')}"
    unlimited = admin or prem or FREE_DAILY_LIMIT <= 0
    today = f"{used} / {tr(lang, 'plan_unl')}" if unlimited else f"{used} / {FREE_DAILY_LIMIT}"
    body = f"👤 <b>{tr(lang, 'plan_type')}</b> : <b>{plan}</b>\n"
    if prem and not admin:
        days = max(int((PREMIUM[user.id] - time.time()) // 86400), 0)
        body += f"📅 <b>{tr(lang, 'plan_exp')}</b> : <b>{fmt_date(PREMIUM[user.id])}</b> ({tr(lang, 'plan_days', d=days)})\n"
    body += f"📥 <b>{tr(lang, 'plan_today')}</b> : <b>{today}</b>"
    if total is not None:
        body += f"\n📦 <b>{ptr(lang, 'total_dl')}</b> : <b>{total}</b>"
    if lang in LANGS:
        body += f"\n🌐 <b>{ptr(lang, 'lang_lbl')}</b> : {LANGS[lang][1]} {LANGS[lang][0]}"
    text = f"💎 <b>{tr(lang, 'plan_title')}</b>\n{LINE}\n" + quote(body)
    if not prem and not admin:
        text += f"\n✨ <b>{tr(lang, 'plan_perks')}</b>\n" + quote(perk_lines())
    rows = []
    if not prem and not admin and OWNER_USERNAME:
        rows.append([btn(f"👑 {tr(lang, 'b_buy')}", GREEN, url=f"https://t.me/{OWNER_USERNAME}")])
    if with_home:
        rows.append([InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")])
    return text, (InlineKeyboardMarkup(rows) if rows else None)


@app.on_message(filters.command("myplan") & user_place)
@safe
async def myplan_cmd(client: Client, m: Message):
    if not m.from_user:
        return
    user = m.from_user
    lang = await lang_of(user)
    if m.chat.id > 0:
        await register_user(user.id)
    text, kb = plan_view(user, lang, total=await total_downloads(user.id))
    await m.reply(text, reply_markup=kb, quote=True)


@app.on_callback_query(filters.regex(r"^plan$"))
@safe
async def plan_cb(client: Client, cq: CallbackQuery):
    await cq.answer()
    lang = await lang_of(cq.from_user)
    text, kb = plan_view(cq.from_user, lang, with_home=True, total=await total_downloads(cq.from_user.id))
    await edit(cq.message, text, kb)


# ----------------------------------------------------------------------------
# MOVIE REQUESTS: /request name (or the Request button when nothing was found).
# When a matching file is added later, the user gets a message (see notify_requesters).
# ----------------------------------------------------------------------------
REQ_TEXT = {"ok": "req_sent", "dup": "req_dup", "limit": "req_limit", "exists": "req_exists", "bad": "req_bad"}


async def do_request(user, query: str) -> str:
    """Saves a request. Returns 'ok', 'dup', 'limit', 'exists' (already in the library) or 'bad'."""
    query = (query or "").strip()[:100]
    q = norm(to_latin(query))
    if len(q) < 2:
        return "bad"
    found = await store.find(q.split())
    want = moviedb.title_key(query)
    if found and (not want or any(moviedb.title_key(t) == want for _, t, _ in found)):
        return "exists"
    status = await store.add_request(user.id, q, query, REQUEST_LIMIT)
    if status == "ok":
        log_movie_request(user, query, explicit=True)
    return status


@app.on_message(filters.command("request") & user_place)
@safe
async def request_cmd(client: Client, m: Message):
    if not m.from_user or not await gate(client, m, m.from_user):
        return
    lang = await lang_of(m.from_user)
    query = m.text.split(None, 1)[1].strip() if len(m.command) > 1 else ""
    if not query:
        return await m.reply(tr(lang, "req_usage"), quote=True)
    status = await do_request(m.from_user, query)
    reply = await m.reply(f"📝 {tr(lang, REQ_TEXT[status], n=REQUEST_LIMIT)}", quote=True)
    schedule_delete(reply, m)


@app.on_callback_query(filters.regex(r"^rq\|"))
@safe
async def request_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    query = _search_cache.get(cq.data.split("|", 1)[1])
    if not query:
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    status = await do_request(cq.from_user, query)
    await cq.answer(f"{tr(lang, REQ_TEXT[status], n=REQUEST_LIMIT)}", show_alert=True)


# ----------------------------------------------------------------------------
# MOVIE INFO: poster, rating, plot, cast, trailer (free APIs, see moviedb.py)
# ----------------------------------------------------------------------------
_info_cache: dict = {}  # search token -> info of the searched movie (None = nothing found)
_info_by_id: dict = {}  # info id -> info (for the "Find in bot" button)


async def safe_lookup(query: str, min_score: float = 0.72, timeout: float = None):
    """Info of a movie, or None. Never raises."""
    try:
        return await moviedb.lookup(query, min_score=min_score, timeout=timeout or INFO_TIMEOUT)
    except Exception as e:
        log.warning("Movie info lookup failed (%s)", e)
        return None


def info_line(info: dict) -> str:
    """'🎬 Inception (2010)  ⭐ 8.8' - one line for the search page."""
    line = f"🎬 <b>{esc(info['title'])}</b>"
    if info.get("year"):
        line += f" ({esc(info['year'])})"
    if info.get("rating"):
        line += f"  ⭐ {esc(info['rating'])}"
    return line


def info_text(info: dict, lang: str = "en") -> str:
    head = f"🎬 <b>{esc(info['title'])}</b>" + (f" ({esc(info['year'])})" if info.get("year") else "")
    bits = []
    if info.get("rating"):
        bits.append(f"⭐ <b>{esc(info['rating'])}</b>/10")
    bits.append("📺 Series" if info.get("type") == "series" else "🎞 Movie")
    if info.get("runtime"):
        bits.append(f"⏱ {esc(info['runtime'])}")
    lines = ["  ┃  ".join(bits)]
    if info.get("genres"):
        lines.append(f"🎭 {esc(', '.join(info['genres'][:4]))}")
    if info.get("director"):
        lines.append(f"🎥 {esc(', '.join(info['director'][:2]))}")
    if info.get("cast"):
        lines.append(f"👥 {esc(', '.join(info['cast'][:5]))}")
    body = f"{head}\n{LINE}\n" + quote("\n".join(lines))
    plot = (info.get("plot") or "").strip()
    room = 930 - plain_len(body) - len(LINE)  # a photo caption holds 1024 characters (the Powered by line needs ~60)
    if plot and room > 80:
        if len(plot) > room:
            plot = plot[: room - 1].rsplit(" ", 1)[0] + "…"
        body += "\n" + quote(f"<i>{esc(plot)}</i>")
    return body + "\n" + powered_by(lang)


def info_keyboard(info: dict, lang: str = "en"):
    first = [btn(f"▶️ {tr(lang, 'b_trailer')}", BLUE, url=info["trailer"])]
    if info.get("imdb_url"):
        first.append(InlineKeyboardButton("⭐ IMDb", url=info["imdb_url"]))
    return InlineKeyboardMarkup(
        [
            first,
            [
                btn(f"🔎 {tr(lang, 'b_findbot')}", GREEN, callback_data=f"is|{info['id']}"[:64]),
                btn(f"❤️ {ptr(lang, 'b_wl')}", BLUE, callback_data=f"wa|{info['id']}"[:64]),
            ],
            [btn(f"❌ {tr(lang, 'b_close')}", RED, callback_data="close")],
        ]
    )


async def reply_with_poster(target: Message, info: dict, text: str, kb, quote: bool = True):
    """Replies with the poster (horizontal 16:9) and the text as its caption. If the poster can't be sent: only the text."""
    poster = (info or {}).get("poster")
    if poster and plain_len(text) <= 1024:
        for attempt in (0, 1):
            try:
                # attempt 0: our own 16:9 picture (trendlists.poster_wide). attempt 1: the plain url as a fallback
                photo = await trendlists.poster_wide(info) if attempt == 0 else poster
                if not photo:
                    continue
                return await target.reply_photo(photo, caption=text, reply_markup=kb, quote=quote)
            except FloodWait:
                raise
            except Exception as e:
                log.info("Poster not sent (attempt %s): %s", attempt + 1, e)
    return await target.reply(text, reply_markup=kb, quote=quote, link_preview_options=NO_PREVIEW)


async def send_info_card(target: Message, info: dict, lang: str, quote: bool = True, delete_also=()):
    if len(_info_by_id) > 500:
        _info_by_id.clear()
    _info_by_id[info["id"]] = info
    reply = await reply_with_poster(target, info, info_text(info, lang), info_keyboard(info, lang), quote)
    schedule_delete(reply, *delete_also)
    return reply


@app.on_message(filters.command("info") & user_place)
@safe
async def info_cmd(client: Client, m: Message):
    """/info Inception - poster, rating, plot, cast and trailer."""
    if not m.from_user or not await gate(client, m, m.from_user):
        return
    lang = await lang_of(m.from_user)
    query = m.text.split(None, 1)[1].strip()[:100] if len(m.command) > 1 else ""
    if not query:
        return await m.reply(tr(lang, "info_usage"), quote=True)
    if flood_blocked(m.from_user.id):
        return
    try:
        await client.send_chat_action(m.chat.id, enums.ChatAction.TYPING)
    except Exception:
        pass
    info = await safe_lookup(query, min_score=0.45, timeout=8)
    if not info:
        reply = await m.reply(f"😕 {tr(lang, 'info_nf')}", quote=True)
        return schedule_delete(reply, m)
    await send_info_card(m, info, lang, quote=True, delete_also=(m,))


@app.on_callback_query(filters.regex(r"^inf\|"))
@safe
async def info_cb(client: Client, cq: CallbackQuery):
    """The Info button under a search result."""
    lang = await lang_of(cq.from_user)
    token = cq.data.split("|", 1)[1]
    info = _info_cache.get(token)
    if not info:
        query = _search_cache.get(token)
        if not query:
            return await cq.answer(tr(lang, "a_expired"), show_alert=True)
        info = await safe_lookup(query, min_score=0.45, timeout=8)
        if not info:
            return await cq.answer(tr(lang, "info_nf"), show_alert=True)
    await cq.answer()
    await send_info_card(cq.message, info, lang, quote=False)


@app.on_callback_query(filters.regex(r"^is\|"))
@safe
async def info_find_cb(client: Client, cq: CallbackQuery):
    """'Find in bot' under an info card: searches the library for that title."""
    lang = await lang_of(cq.from_user)
    info = _info_by_id.get(cq.data.split("|", 1)[1])
    if not info:
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    await cq.answer()
    await search_from_callback(client, cq, info["title"])


# ----------------------------------------------------------------------------
# TRENDING: sections (Bollywood / Hollywood / South / Other-wood / series / genres), see trendlists.py
# Tapping a title searches the library.
# ----------------------------------------------------------------------------
TREND_PER_PAGE = 10
TREND_ROWS = [["bm", "hm"], ["sm", "om"], ["bs", "hs"], ["os", "nw"], ["pm", "ps"], ["tm", "ts"]]
TREND_SHORTCUTS = {
    "bollywood": "bm", "hollywood": "hm", "south": "sm", "otherwood": "om",
    "hindiseries": "bs", "englishseries": "hs", "newreleases": "nw",
}


def trend_menu_old_view(lang: str):
    text = f"🔥 <b>{tr(lang, 'trend_title')}</b>\n{LINE}\n" + quote(f"💡 {tr(lang, 'trend_pick')}")
    rows = []
    for pair in TREND_ROWS:
        rows.append(
            [
                btn(
                    f"{trendlists.ICONS[k]} {tr(lang, 'c_' + k)}",
                    BLUE if k in ("bm", "hm") else None,
                    callback_data=f"tl|{k}|0",
                )
                for k in pair
            ]
        )
    rows.append([btn(f"🎭 {tr(lang, 'c_gn')}", GREEN, callback_data="tg")])
    rows.append([InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")])
    return text, InlineKeyboardMarkup(rows)


def trend_genre_view(lang: str):
    text = f"🎭 <b>{tr(lang, 'c_gn')}</b>\n{LINE}\n" + quote(f"💡 {tr(lang, 'trend_pick')}")
    buttons = [
        InlineKeyboardButton(tr(lang, "g_" + g), callback_data=f"tl|g_{g}|0") for g in trendlists.GENRES
    ]
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    rows.append([InlineKeyboardButton(f"⬅️ {tr(lang, 'b_back')}", callback_data="trend")])
    return text, InlineKeyboardMarkup(rows)


async def trend_list_view(key: str, page: int, lang: str):
    items = await trendlists.get_category(key)
    if not items:
        return None, None
    genre = key.startswith("g_")
    label = f"{tr(lang, 'c_gn')} · {tr(lang, 'g_' + key[2:])}" if genre else tr(lang, "c_" + key)
    icon = "🎭" if genre else trendlists.ICONS[key]
    pages = max(math.ceil(len(items) / TREND_PER_PAGE), 1)
    page = min(max(page, 0), pages - 1)
    start = page * TREND_PER_PAGE
    head = []
    if key in ("sm", "om", "os"):
        head.append(f"🌏 <i>{tr(lang, 'd_' + key)}</i>")
    if pages > 1:
        head.append(f"📄 {tr(lang, 'page')} <b>{page + 1}/{pages}</b>")
    head.append(f"👇 {tr(lang, 'trend_tap')}")
    text = f"{icon} <b>{esc(label)}</b>\n{LINE}\n" + quote("\n".join(head))
    rows = []
    for i, it in enumerate(items[start:start + TREND_PER_PAGE], start + 1):
        name = f"{rank_icon(i)} {it['title'][:26]}"
        if it.get("year"):
            name += f" ({it['year']})"
        if it.get("rating"):
            name += f" ⭐{it['rating']}"
        if key in trendlists.SHOW_LANG and it.get("lang"):
            name += f" [{it['lang'].title()[:8]}]"
        rows.append([InlineKeyboardButton(name[:60], callback_data=f"ts|{it['id']}")])
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️", callback_data=f"tl|{key}|{page - 1}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("➡️", callback_data=f"tl|{key}|{page + 1}"))
        rows.append(nav)
    rows.append([InlineKeyboardButton(f"⬅️ {tr(lang, 'b_back')}", callback_data="tg" if genre else "trend")])
    return text, InlineKeyboardMarkup(rows)


async def _show_trend_list(key: str, lang: str, send, edit_msg=None):
    """Loads a section (with a 'loading' note on the first load) and shows it."""
    wait = edit_msg
    if not trendlists.is_cached(key) and wait is None:
        wait = await send(f"⏳ <b>{tr(lang, 'trend_loading')}</b>", None)
    elif not trendlists.is_cached(key):
        await edit(wait, f"⏳ <b>{tr(lang, 'trend_loading')}</b>", None)
    text, kb = await trend_list_view(key, 0, lang)
    if not text:
        text = f"⚠️ {tr(lang, 'trend_fail')}"
        kb = InlineKeyboardMarkup([[InlineKeyboardButton(f"⬅️ {tr(lang, 'b_back')}", callback_data="trend")]])
    if wait is not None:
        await edit(wait, text, kb)
        return wait
    return await send(text, kb)


@app.on_message(filters.command(["trending", "popular"]) & user_place)
@safe
async def trending_cmd(client: Client, m: Message):
    if not m.from_user or not await gate(client, m, m.from_user):
        return
    lang = await lang_of(m.from_user)
    text, kb = trend_menu_view(lang)
    reply = await m.reply(text, reply_markup=kb, quote=True)
    schedule_delete(reply, m)


@app.on_message(filters.command(list(TREND_SHORTCUTS)) & user_place)
@safe
async def trend_shortcut_cmd(client: Client, m: Message):
    """/bollywood /hollywood /south /otherwood /hindiseries /englishseries /newreleases"""
    if not m.from_user or not await gate(client, m, m.from_user):
        return
    key = TREND_SHORTCUTS.get(m.command[0].lower().split("@")[0])
    if not key:
        return
    lang = await lang_of(m.from_user)

    async def send(text, kb):
        return await m.reply(text, reply_markup=kb, quote=True)

    reply = await _show_trend_list(key, lang, send)
    schedule_delete(reply, m)


@app.on_callback_query(filters.regex(r"^trend$"))
@safe
async def trend_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    text, kb = trend_menu_view(lang)
    await edit(cq.message, text, kb)
    await cq.answer()


@app.on_callback_query(filters.regex(r"^tg$"))
@safe
async def trend_genre_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    text, kb = trend_genre_view(lang)
    await edit(cq.message, text, kb)
    await cq.answer()


@app.on_callback_query(filters.regex(r"^tl\|"))
@safe
async def trend_list_cb(client: Client, cq: CallbackQuery):
    _, key, page = cq.data.split("|")
    if not trendlists.valid(key) or not page.isdigit():
        return await cq.answer()
    lang = await lang_of(cq.from_user)
    await cq.answer()  # the list may need a moment to load
    if not trendlists.is_cached(key):
        await edit(cq.message, f"⏳ <b>{tr(lang, 'trend_loading')}</b>", None)
    text, kb = await trend_list_view(key, int(page), lang)
    if not text:
        text = f"⚠️ {tr(lang, 'trend_fail')}"
        kb = InlineKeyboardMarkup([[InlineKeyboardButton(f"⬅️ {tr(lang, 'b_back')}", callback_data="trend")]])
    await edit(cq.message, text, kb)


@app.on_callback_query(filters.regex(r"^ts\|"))
@safe
async def trend_search_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    item_id = cq.data.split("|", 1)[1]
    item = trendlists.find_item(item_id) or moviedb.find_trending(item_id) or year_find(item_id)
    if not item:
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    await cq.answer()
    await search_from_callback(client, cq, item["title"])


# ----------------------------------------------------------------------------
# EXTRA PREMIUM FEATURES
#   ❤️ Watchlist   🎲 Surprise Me   🆕 Latest uploads   🕘 Recent searches
#   📝 My requests   🚨 Report a file   📈 Top searches (admin)   📦 total downloads
# Small lists of a user are saved with store.get_meta / set_meta (JSON), so no change in storage.py.
# ----------------------------------------------------------------------------
def spawn(coro):
    """Runs a coroutine in the background (never blocks the user's reply, errors are only logged)."""

    async def _run():
        try:
            await coro
        except Exception as e:
            log.warning("Background task failed (%s: %s)", type(e).__name__, e)

    task = asyncio.create_task(_run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def meta_list(key: str) -> list:
    raw = await store.get_meta(key, "")
    try:
        data = json.loads(raw) if raw else []
    except Exception:
        data = []
    return data if isinstance(data, list) else []


async def meta_save(key: str, items: list):
    await store.set_meta(key, json.dumps(items, ensure_ascii=False))


VOWELS = ["a", "e", "i", "o", "u"]  # find_any(VOWELS) = almost every file of the library


# ---------------------------------------------------------------- total downloads of a user
async def total_downloads(user_id: int) -> int:
    raw = await store.get_meta(f"dlt:{user_id}", "0")
    return int(raw) if str(raw).isdigit() else 0


async def bump_total(user_id: int):
    await store.set_meta(f"dlt:{user_id}", str(await total_downloads(user_id) + 1))


# ---------------------------------------------------------------- top searches (admin, since the last restart)
TOP_QUERIES = collections.Counter()


def count_query(query: str):
    key = " ".join(norm(query).split())[:60]
    if not key:
        return
    TOP_QUERIES[key] += 1
    if len(TOP_QUERIES) > 3000:
        keep = dict(TOP_QUERIES.most_common(1000))
        TOP_QUERIES.clear()
        TOP_QUERIES.update(keep)


@app.on_message(filters.command("topsearch") & admin_place & admin_filter)
@safe
async def topsearch_cmd(_, m: Message):
    top = TOP_QUERIES.most_common(15)
    body = "\n".join(f"{rank_icon(i)} <code>{esc(q)}</code> ┃ <b>{n}×</b>" for i, (q, n) in enumerate(top, 1))
    await m.reply(
        f"📈 <b>{ptr('en', 'top_title')}</b> (since the last restart)\n{LINE}\n"
        + quote(body or "none", expandable=len(top) > 8),
        quote=True,
    )


# ---------------------------------------------------------------- 🆕 latest uploads
_latest_ids: list = []  # newest first, the last 30 files that were added (kept in the database too)


async def load_latest():
    _latest_ids[:] = [int(x) for x in await meta_list("latest") if str(x).lstrip("-").isdigit()][:30]


async def record_latest(msg_id: int):
    if msg_id in _latest_ids:
        _latest_ids.remove(msg_id)
    _latest_ids.insert(0, msg_id)
    del _latest_ids[30:]
    try:
        await meta_save("latest", _latest_ids)
    except Exception as e:
        log.warning("Could not save the latest list (%s)", e)


async def latest_rows(limit: int = 10) -> list:
    rows = []
    for mid in list(_latest_ids):
        row = await store.get_file(mid)
        if row:
            rows.append((mid, row.get("title") or f"file_{mid}", row.get("size", 0)))
        if len(rows) >= limit:
            break
    if not rows:  # nothing was added since this feature exists: the files with the highest message ids
        found = list(await store.find_any(VOWELS, limit=3000) or [])
        found.sort(key=lambda r: r[0], reverse=True)
        rows = found[:limit]
    return rows


def file_rows(rows, lang: str):
    """File buttons (tap = the bot sends the file) + Home."""
    keyboard = [
        [InlineKeyboardButton(f"{file_icon(title)} {human(size)} ┃ {button_name(title, 40)}", callback_data=f"get|{mid}")]
        for mid, title, size in rows
    ]
    return keyboard


def latest_view(rows, lang: str):
    text = f"🆕 <b>{ptr(lang, 'latest_title')}</b>\n{LINE}\n"
    if not rows:
        return text + quote(f"💤 {ptr(lang, 'latest_empty')}"), back_keyboard(lang)
    text += quote(f"📂 <b>{len(rows)}</b>  ┃  👇 {ptr(lang, 'latest_sub')}")
    keyboard = file_rows(rows, lang)
    keyboard.append([InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")])
    return text, InlineKeyboardMarkup(keyboard)


@app.on_message(filters.command("latest") & user_place)
@safe
async def latest_cmd(client: Client, m: Message):
    if not m.from_user or not await gate(client, m, m.from_user):
        return
    lang = await lang_of(m.from_user)
    text, kb = latest_view(await latest_rows(), lang)
    reply = await m.reply(text, reply_markup=kb, quote=True)
    schedule_delete(reply, m)


@app.on_callback_query(filters.regex(r"^latest$"))
@safe
async def latest_cb(client: Client, cq: CallbackQuery):
    await cq.answer()
    lang = await lang_of(cq.from_user)
    text, kb = latest_view(await latest_rows(), lang)
    await edit(cq.message, text, kb)


# ---------------------------------------------------------------- 🎲 surprise me
async def random_picks(n: int = 5) -> list:
    rows = list(await store.find_any(VOWELS, limit=600) or [])
    random.shuffle(rows)
    picks, seen = [], set()
    for mid, title, size in rows:
        key = moviedb.title_key(title) or title
        if key in seen:
            continue
        seen.add(key)
        picks.append((mid, title, size))
        if len(picks) >= n:
            break
    return picks


def random_view(rows, lang: str):
    text = f"🎲 <b>{ptr(lang, 'rnd_title')}</b>\n{LINE}\n"
    if not rows:
        return text + quote(f"💤 {ptr(lang, 'latest_empty')}"), back_keyboard(lang)
    text += quote(f"🍿 {ptr(lang, 'rnd_sub')}")
    keyboard = file_rows(rows, lang)
    keyboard.append([btn(f"🎲 {ptr(lang, 'b_roll')}", GREEN, callback_data="rnd")])
    keyboard.append([InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")])
    return text, InlineKeyboardMarkup(keyboard)


@app.on_message(filters.command(["random", "surprise"]) & user_place)
@safe
async def random_cmd(client: Client, m: Message):
    if not m.from_user or not await gate(client, m, m.from_user):
        return
    lang = await lang_of(m.from_user)
    text, kb = random_view(await random_picks(), lang)
    reply = await m.reply(text, reply_markup=kb, quote=True)
    schedule_delete(reply, m)


@app.on_callback_query(filters.regex(r"^rnd$"))
@safe
async def random_cb(client: Client, cq: CallbackQuery):
    await cq.answer("🎲")
    lang = await lang_of(cq.from_user)
    text, kb = random_view(await random_picks(), lang)
    await edit(cq.message, text, kb)


# ---------------------------------------------------------------- ❤️ watchlist
WL_MAX = 30
WL_MSG = {"ok": "wl_added", "dup": "wl_dup", "full": "wl_full", "bad": "wl_dup"}


async def wl_add(user_id: int, title: str) -> str:
    """'ok', 'dup' (already saved), 'full' or 'bad'."""
    title = (title or "").strip()[:80]
    if not title:
        return "bad"
    items = await meta_list(f"wl:{user_id}")
    key = moviedb.title_key(title) or title.lower()
    if any((moviedb.title_key(t) or str(t).lower()) == key for t in items):
        return "dup"
    if len(items) >= WL_MAX:
        return "full"
    items.append(title)
    await meta_save(f"wl:{user_id}", items)
    return "ok"


def wl_view(items: list, lang: str):
    text = f"❤️ <b>{ptr(lang, 'wl_title')}</b> ({len(items)}/{WL_MAX})\n{LINE}\n"
    text += quote(f"👇 {ptr(lang, 'wl_tap')}" if items else f"💤 {ptr(lang, 'wl_empty')}")
    keyboard = [
        [
            InlineKeyboardButton(f"🎬 {str(t)[:34]}", callback_data=f"wls|{i}"),
            btn("🗑", RED, callback_data=f"wld|{i}"),
        ]
        for i, t in enumerate(items[:WL_MAX])
    ]
    keyboard.append([InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")])
    return text, InlineKeyboardMarkup(keyboard)


@app.on_message(filters.command("watchlist") & user_place)
@safe
async def watchlist_cmd(client: Client, m: Message):
    if not m.from_user or not await gate(client, m, m.from_user):
        return
    lang = await lang_of(m.from_user)
    text, kb = wl_view(await meta_list(f"wl:{m.from_user.id}"), lang)
    reply = await m.reply(text, reply_markup=kb, quote=True)
    schedule_delete(reply, m)


@app.on_callback_query(filters.regex(r"^wl$"))
@safe
async def wl_open_cb(client: Client, cq: CallbackQuery):
    await cq.answer()
    lang = await lang_of(cq.from_user)
    text, kb = wl_view(await meta_list(f"wl:{cq.from_user.id}"), lang)
    await edit(cq.message, text, kb)


@app.on_callback_query(filters.regex(r"^wls\|\d+$"))
@safe
async def wl_search_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    items = await meta_list(f"wl:{cq.from_user.id}")
    i = int(cq.data.split("|")[1])
    if i >= len(items):
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    await cq.answer()
    await search_from_callback(client, cq, str(items[i]))


@app.on_callback_query(filters.regex(r"^wld\|\d+$"))
@safe
async def wl_remove_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    key = f"wl:{cq.from_user.id}"
    items = await meta_list(key)
    i = int(cq.data.split("|")[1])
    if i < len(items):
        items.pop(i)
        await meta_save(key, items)
    await cq.answer("🗑")
    text, kb = wl_view(items, lang)
    await edit(cq.message, text, kb)


@app.on_callback_query(filters.regex(r"^wa\|"))
@safe
async def wl_add_info_cb(client: Client, cq: CallbackQuery):
    """❤️ button under a movie info card."""
    lang = await lang_of(cq.from_user)
    info = _info_by_id.get(cq.data.split("|", 1)[1])
    if not info:
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    title = info["title"] + (f" ({info['year']})" if info.get("year") else "")
    status = await wl_add(cq.from_user.id, title)
    await cq.answer(ptr(lang, WL_MSG[status], n=WL_MAX), show_alert=status == "full")


@app.on_callback_query(filters.regex(r"^wf\|\d+$"))
@safe
async def wl_add_file_cb(client: Client, cq: CallbackQuery):
    """❤️ Save button under a sent file."""
    lang = await lang_of(cq.from_user)
    row = await store.get_file(int(cq.data.split("|")[1]))
    if not row:
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    raw_title = row.get("title") or ""
    try:
        title = moviedb.clean_title(raw_title) or raw_title
    except Exception:
        title = raw_title
    status = await wl_add(cq.from_user.id, title)
    await cq.answer(ptr(lang, WL_MSG[status], n=WL_MAX), show_alert=status == "full")


# ---------------------------------------------------------------- 🕘 recent searches
HIST_MAX = 10


async def hist_add(user_id: int, query: str):
    q = (query or "").strip()[:60]
    if not q:
        return
    items = [x for x in await meta_list(f"hs:{user_id}") if isinstance(x, str) and x.lower() != q.lower()]
    items.insert(0, q)
    del items[HIST_MAX:]
    await meta_save(f"hs:{user_id}", items)


def hist_view(items: list, lang: str):
    text = f"🕘 <b>{ptr(lang, 'hist_title')}</b>\n{LINE}\n"
    text += quote(f"👇 {ptr(lang, 'hist_tap')}" if items else f"💤 {ptr(lang, 'hist_empty')}")
    keyboard = [[InlineKeyboardButton(f"🔎 {str(q)[:40]}", callback_data=f"hss|{i}")] for i, q in enumerate(items)]
    if items:
        keyboard.append([btn(f"🧹 {ptr(lang, 'b_clear')}", RED, callback_data="hsx")])
    keyboard.append([InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")])
    return text, InlineKeyboardMarkup(keyboard)


@app.on_message(filters.command("history") & user_place)
@safe
async def history_cmd(client: Client, m: Message):
    if not m.from_user or not await gate(client, m, m.from_user):
        return
    lang = await lang_of(m.from_user)
    text, kb = hist_view(await meta_list(f"hs:{m.from_user.id}"), lang)
    reply = await m.reply(text, reply_markup=kb, quote=True)
    schedule_delete(reply, m)


@app.on_callback_query(filters.regex(r"^hist$"))
@safe
async def hist_open_cb(client: Client, cq: CallbackQuery):
    await cq.answer()
    lang = await lang_of(cq.from_user)
    text, kb = hist_view(await meta_list(f"hs:{cq.from_user.id}"), lang)
    await edit(cq.message, text, kb)


@app.on_callback_query(filters.regex(r"^hss\|\d+$"))
@safe
async def hist_search_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    items = await meta_list(f"hs:{cq.from_user.id}")
    i = int(cq.data.split("|")[1])
    if i >= len(items):
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    await cq.answer()
    await search_from_callback(client, cq, str(items[i]))


@app.on_callback_query(filters.regex(r"^hsx$"))
@safe
async def hist_clear_cb(client: Client, cq: CallbackQuery):
    await store.set_meta(f"hs:{cq.from_user.id}", "[]")
    await cq.answer("🧹")
    lang = await lang_of(cq.from_user)
    text, kb = hist_view([], lang)
    await edit(cq.message, text, kb)


# ---------------------------------------------------------------- 📝 my requests
async def myreq_view(user_id: int, lang: str):
    try:
        rows = await store.all_requests()
    except Exception:
        rows = []
    mine = [raw for uid, _, raw in rows if str(uid) == str(user_id)]
    text = f"📝 <b>{ptr(lang, 'myreq_title')}</b> ({len(mine)}/{REQUEST_LIMIT})\n{LINE}\n"
    if mine:
        body = "\n".join(f"🎬 {esc(str(r)[:60])}" for r in mine[:25])
        text += quote(body, expandable=len(mine) > 8) + f"\n🔔 <i>{ptr(lang, 'myreq_note')}</i>"
    else:
        text += quote(f"💤 {ptr(lang, 'myreq_empty')}")
    return text, back_keyboard(lang)


@app.on_message(filters.command("myrequests") & user_place)
@safe
async def myrequests_cmd(client: Client, m: Message):
    if not m.from_user or not await gate(client, m, m.from_user):
        return
    lang = await lang_of(m.from_user)
    text, kb = await myreq_view(m.from_user.id, lang)
    reply = await m.reply(text, reply_markup=kb, quote=True)
    schedule_delete(reply, m)


@app.on_callback_query(filters.regex(r"^myreq$"))
@safe
async def myreq_cb(client: Client, cq: CallbackQuery):
    await cq.answer()
    lang = await lang_of(cq.from_user)
    text, kb = await myreq_view(cq.from_user.id, lang)
    await edit(cq.message, text, kb)


# ---------------------------------------------------------------- 🚨 report a broken file
_reports: dict = {}


@app.on_callback_query(filters.regex(r"^rp\|\d+$"))
@safe
async def report_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    mid = int(cq.data.split("|")[1])
    key = (cq.from_user.id, mid)
    if time.time() - _reports.get(key, 0) < 3600:
        return await cq.answer(ptr(lang, "rep_dup"), show_alert=True)
    if len(_reports) > 3000:
        _reports.clear()
    _reports[key] = time.time()
    row = await store.get_file(mid)
    title = (row or {}).get("title") or f"file_{mid}"
    card = (
        "🚨 <b>File Reported</b>\n"
        + LINE
        + f"\n{user_tag(cq.from_user)}\n"
        + quote(
            f"{file_icon(title)} <b>{esc(title[:150])}</b>\n"
            f"🆔 <b>DB message id</b> : <code>{mid}</code>\n"
            f"🕒 <b>Time</b> : {now_ist()}"
        )
        + "\n💡 <i>Fix or delete the file, then tell the user with</i> <code>/sent your text</code>"
    )
    if AUTO_GROUP:
        group_text(AUTO_GROUP, card)
    else:
        spawn(notify_admins(card))
    await cq.answer(ptr(lang, "rep_sent"), show_alert=True)


# ----------------------------------------------------------------------------
# TRENDING 2.0 - every release of the year, from January to December
#
#   Where the lists come from (no API key, everything refreshes by itself every 3 hours):
#     * Bollywood / Telugu / Tamil / Malayalam / Kannada : Wikipedia "List of <language> films of <year>"
#       (full year with release dates, also the films that are only announced)
#     * Hollywood / Other-wood / Series                  : Cinemeta "year" catalog (poster, rating)
#     * Hindi Dubbed = South Indian + Hollywood films of the year (nobody publishes a list of dubs, so this is
#       the closest honest list; look at the Hindi tag of the files you upload)
#   The year is the current year (IST), so on 1 January the bot switches to the new year by itself.
#
#   Every title shows 🟢 (already in your bot), 🔴 (released, not in your bot yet) or 🔜 (not released yet).
#   Admins get a "Missing" button / /trendmissing = the list of released titles that you still have to add.
# ----------------------------------------------------------------------------
PT["en"].update({
    "t_title": "Trending {y}",
    "t_sub": "Every {y} release from January to December, updated automatically.",
    "t_legend": "🟢 in the bot  ┃  🔴 not in the bot yet  ┃  🔜 coming soon",
    "t_pick": "Pick a list",
    "t_new": "New", "t_dub": "Hindi Dubbed", "t_bw": "Bollywood", "t_in": "All Indian", "t_sm": "South",
    "t_te": "Telugu", "t_ta": "Tamil", "t_ml": "Malayalam", "t_kn": "Kannada", "t_hw": "Hollywood",
    "t_ot": "Other-wood", "t_sr": "Series", "t_bs": "Indian Series", "t_coming": "Coming {y}",
    "t_last": "{y} Releases", "t_old": "Top Lists",
    "t_all": "Whole year", "t_newest": "Newest", "t_oldest": "Jan→Dec", "t_az": "A→Z",
    "t_missing": "Missing", "t_refresh": "Refresh",
    "t_dubnote": "Hindi dubbed = South Indian + Hollywood films of the year. Check the Hindi tag of the file after you upload it.",
    "t_loading": "Loading the {y} releases... the first time can take up to a minute.",
    "t_more": "More titles are still loading, open this list again in a minute.",
    "t_empty": "Nothing found for this choice.",
    "t_nomissing": "Every released title of this list is already in your bot ✅",
    "t_missing_title": "Not in your bot yet",
    "t_count": "Titles", "t_page": "Page", "t_tap": "Tap a title to search it in the bot.",
    "help_more2": (
        "\n🆕 /new - this year's releases\n"
        "🎙 /dubbed - Hindi dubbed releases\n"
        "🌴 /newsouth - South Indian releases"
    ),
})
PT["hi"].update({
    "t_title": "ट्रेंडिंग {y}",
    "t_sub": "{y} की हर रिलीज़, जनवरी से दिसंबर तक, अपने आप अपडेट होती है।",
    "t_legend": "🟢 बॉट में है  ┃  🔴 बॉट में अभी नहीं  ┃  🔜 जल्द आ रही है",
    "t_pick": "लिस्ट चुनें",
    "t_new": "नई", "t_dub": "हिंदी डब", "t_bw": "बॉलीवुड", "t_in": "सब भारतीय", "t_sm": "साउथ",
    "t_te": "तेलुगु", "t_ta": "तमिल", "t_ml": "मलयालम", "t_kn": "कन्नड़", "t_hw": "हॉलीवुड",
    "t_ot": "अन्य", "t_sr": "सीरीज़", "t_bs": "भारतीय सीरीज़", "t_coming": "आ रही {y}",
    "t_last": "{y} की रिलीज़", "t_old": "टॉप लिस्ट",
    "t_all": "पूरा साल", "t_newest": "सबसे नई", "t_oldest": "जन→दिस", "t_az": "A→Z",
    "t_missing": "बाकी", "t_refresh": "रिफ्रेश",
    "t_dubnote": "हिंदी डब = साल की साउथ और हॉलीवुड फ़िल्में। फ़ाइल डालने के बाद उसका Hindi टैग देख लें।",
    "t_loading": "{y} की रिलीज़ लोड हो रही हैं... पहली बार में एक मिनट तक लग सकता है।",
    "t_more": "कुछ और टाइटल अभी लोड हो रहे हैं, एक मिनट बाद फिर खोलें।",
    "t_empty": "इस चुनाव में कुछ नहीं मिला।",
    "t_nomissing": "इस लिस्ट की हर रिलीज़ फ़िल्म आपके बॉट में पहले से है ✅",
    "t_missing_title": "आपके बॉट में अभी नहीं",
    "t_count": "टाइटल", "t_page": "पेज", "t_tap": "बॉट में सर्च करने के लिए नाम पर टैप करें।",
    "help_more2": (
        "\n🆕 /new - इस साल की रिलीज़\n"
        "🎙 /dubbed - हिंदी डब रिलीज़\n"
        "🌴 /newsouth - साउथ की रिलीज़"
    ),
})

TY_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
TY_WIKI_LANGS = {"bw": "Hindi", "te": "Telugu", "ta": "Tamil", "ml": "Malayalam", "kn": "Kannada"}
TY_SOUTH = ("te", "ta", "ml", "kn")
TY_SECTIONS = {  # section -> (icon, text key, show the year in the button?)
    "all": ("🆕", "t_new", True), "hd": ("🎙", "t_dub", True), "bw": ("🇮🇳", "t_bw", True),
    "in": ("🇮🇳", "t_in", True), "sm": ("🌴", "t_sm", True), "te": ("🎞", "t_te", False),
    "ta": ("🎞", "t_ta", False), "ml": ("🎞", "t_ml", False), "kn": ("🎞", "t_kn", False),
    "hw": ("🇺🇸", "t_hw", True), "ot": ("🌏", "t_ot", True), "sr": ("📺", "t_sr", True),
    "bs": ("📺", "t_bs", True),
}
TY_COMMANDS = {
    "new": "all", "dubbed": "hd", "newbollywood": "bw", "newsouth": "sm", "newindian": "in",
    "newhollywood": "hw", "newseries": "sr",
}
TY_PER_PAGE = 10
TY_DEPTH = int(env("TREND_YEAR_DEPTH", "300") or 300)  # titles read from the Cinemeta year catalog
_TY_CACHE: dict = {}   # ("wiki", language, year) / ("cm", kind, year) -> (valid until, items)
_TY_TASKS: dict = {}   # same keys -> running load
_TY_INDEX: dict = {}   # id -> item (the buttons only carry the id)
_TY_META: dict = {}    # imdb id -> (valid until, {"country", "language", "released"})
_TY_AVAIL: dict = {}   # title key -> (valid until, in the library?)
_TY_GATE = asyncio.Semaphore(6)
_TY_STOP = {"the", "a", "an", "of", "and", "in", "to", "for", "on", "ka", "ki", "ke"}


def ty_year() -> int:
    return datetime.now(IST).year


# ---------------------------------------------------------------- Wikipedia tables -> films
_MONTH_RE = re.compile(
    r"(?i)\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"
)
_MONTH_NUM = {m.lower(): i + 1 for i, m in enumerate(TY_MON)}


def ty_parse_date(parts) -> tuple:
    """['J A N', '30'] / ['30 January'] -> (1, 30). Unknown parts are 0."""
    text = " ".join(str(p or "") for p in parts)
    text = re.sub(r"\b(?:[A-Za-z]\s)+[A-Za-z]\b", lambda m: m.group(0).replace(" ", ""), text)  # 'F E B' -> 'FEB'
    m = _MONTH_RE.search(text)
    month = _MONTH_NUM.get(m.group(1)[:3].lower(), 0) if m else 0
    d = re.search(r"(?<!\d)(\d{1,2})(?!\d)", re.sub(r"\b\d{4}\b", " ", text))
    day = int(d.group(1)) if d and 1 <= int(d.group(1)) <= 31 else 0
    return month, day


class _WikiTables(HTMLParser):
    """Collects the rows of every 'wikitable' of a Wikipedia page: tables -> rows -> (text, rowspan, colspan, header)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self._stack = []  # one collector per open <table> (None = a table we do not read)
        self._skip = 0    # inside <sup> / <style> / <script>

    @staticmethod
    def _num(value) -> int:
        try:
            return max(int(str(value).strip()), 1)
        except (TypeError, ValueError):
            return 1

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            wiki = "wikitable" in (a.get("class") or "")
            self._stack.append({"rows": [], "row": None, "cell": None} if wiki else None)
            return
        cur = self._stack[-1] if self._stack else None
        if tag in ("sup", "style", "script"):
            self._skip += 1
        if cur is None:
            return
        if tag == "tr":
            cur["row"] = []
        elif tag in ("td", "th") and cur["row"] is not None:
            cur["cell"] = {
                "parts": [], "rs": self._num(a.get("rowspan", 1)), "cs": self._num(a.get("colspan", 1)),
                "hdr": tag == "th",
            }
        elif tag == "br" and cur["cell"] is not None:
            cur["cell"]["parts"].append(" ")

    def handle_endtag(self, tag):
        if tag in ("sup", "style", "script"):
            self._skip = max(self._skip - 1, 0)
            return
        if tag == "table":
            if self._stack:
                cur = self._stack.pop()
                if cur is not None:
                    self.tables.append(cur["rows"])
            return
        cur = self._stack[-1] if self._stack else None
        if cur is None:
            return
        if tag in ("td", "th") and cur["cell"] is not None and cur["row"] is not None:
            c = cur["cell"]
            text = re.sub(r"\s+", " ", "".join(c["parts"])).strip()
            cur["row"].append((text, c["rs"], c["cs"], c["hdr"]))
            cur["cell"] = None
        elif tag == "tr" and cur["row"] is not None:
            if cur["row"]:
                cur["rows"].append(cur["row"])
            cur["row"] = None

    def handle_data(self, data):
        cur = self._stack[-1] if self._stack else None
        if cur is not None and cur["cell"] is not None and not self._skip:
            cur["cell"]["parts"].append(data)


def ty_expand(rows) -> list:
    """Rows with rowspan / colspan -> a plain grid of (text, header) (a cell that spans rows is repeated)."""
    out, carry = [], {}
    for row in rows:
        line, col, idx = [], 0, 0
        while idx < len(row) or col in carry:
            if col in carry:
                rem, text, hdr = carry[col]
                line.append((text, hdr))
                if rem <= 1:
                    del carry[col]
                else:
                    carry[col][0] = rem - 1
                col += 1
                continue
            text, rs, cs, hdr = row[idx]
            idx += 1
            for _ in range(cs):
                line.append((text, hdr))
                if rs > 1:
                    carry[col] = [rs - 1, text, hdr]
                col += 1
        out.append(line)
    return out


def ty_item(**kw) -> dict:
    item = {
        "id": "", "imdb_id": "", "title": "", "year": "", "month": 0, "day": 0, "lang": "", "group": "unknown",
        "rating": "", "poster": "", "type": "movie", "source": "", "res_until": 0,
    }
    item.update(kw)
    return item


def _wiki_title(text: str) -> str:
    t = re.sub(r"\[[^\]]*\]", "", text or "")
    t = t.replace("†", "").replace("‡", "").replace("*", "")
    t = re.sub(r"\s*\((?:film|\d{4} film|[A-Za-z ]+ film)\)\s*$", "", t, flags=re.I)
    t = trendlists._friendly(t)
    if not t or t.lower() in ("tba", "tbd", "untitled", "title tba") or len(t) > 80:
        return ""
    return t


def ty_wiki_films(html_text: str, year: int, lang: str, group: str) -> list:
    parser = _WikiTables()
    parser.feed(html_text)
    parser.close()
    items, seen = [], set()
    for rows in parser.tables:
        grid = ty_expand(rows)
        head_i = next(
            (
                i for i, r in enumerate(grid)
                if len(r) >= 3 and all(h for _, h in r)
                and any(("title" in t.lower() or "film" in t.lower() or t.lower() == "name") for t, _ in r)
            ),
            None,
        )
        if head_i is None:
            continue
        heads = [t.lower() for t, _ in grid[head_i]]
        title_i = next((i for i, h in enumerate(heads) if "title" in h or "film" in h or h == "name"), None)
        date_is = [i for i, h in enumerate(heads) if "opening" in h or "release" in h or "date" in h]
        if title_i is None or not date_is:  # e.g. the box office table: no release date
            continue
        for r in grid[head_i + 1:]:
            if len(r) <= title_i or all(h for _, h in r):
                continue
            title = _wiki_title(r[title_i][0])
            if not title:
                continue
            key = moviedb.title_key(title) or title.lower()
            if key in seen:
                continue
            seen.add(key)
            month, day = ty_parse_date([r[i][0] for i in date_is if i < len(r)])
            items.append(
                ty_item(
                    id="w" + hashlib.md5(f"{lang}|{year}|{title}".encode("utf-8")).hexdigest()[:10],
                    title=title, year=str(year), month=month, day=day, lang=lang, group=group,
                    source="wiki",
                )
            )
    return items


# ---------------------------------------------------------------- loaders
async def ty_load_wiki(lang_name: str, year: int) -> list:
    data = await moviedb._get_json(
        "https://en.wikipedia.org/w/api.php",
        params={
            "action": "parse", "page": f"List_of_{lang_name}_films_of_{year}", "prop": "text",
            "format": "json", "formatversion": "2", "redirects": "1",
        },
        timeout=30,
    )
    html_text = ((data or {}).get("parse") or {}).get("text") or ""
    if not html_text:
        return []
    group = "bolly" if lang_name == "Hindi" else "south"
    items = await asyncio.to_thread(ty_wiki_films, html_text, year, lang_name, group)
    log.info("Trending %s: %s %s films from Wikipedia", year, len(items), lang_name)
    return items


async def ty_meta(kind: str, imdb_id: str):
    hit = _TY_META.get(imdb_id)
    if hit and hit[0] > time.time():
        return hit[1]
    for attempt in (1, 2):
        try:
            data = await moviedb._get_json(
                URL(f"{moviedb.CINEMETA}/meta/{kind}/{imdb_id}.json", encoded=True), timeout=8
            )
            break
        except Exception:
            data = None
            await asyncio.sleep(0.4)
    if data is None:
        return None
    m = (data or {}).get("meta") or {}
    info = {
        "country": str(m.get("country") or ""), "language": str(m.get("language") or ""),
        "released": str(m.get("released") or ""),
    }
    if len(_TY_META) > 6000:
        _TY_META.clear()
    _TY_META[imdb_id] = (time.time() + 3 * 86400, info)
    return info


async def ty_load_cm(kind: str, year: int) -> list:
    items = await trendlists._load_items(kind, "year", TY_DEPTH, str(year))
    items = [i for i in items if not i.get("year") or i["year"] == str(year)]
    if not items and kind == "movie":  # the year catalog did not answer: the popular list of the year
        pool = await trendlists._pool("mt")
        items = [i for i in pool if i.get("year") == str(year)]
    items = [i for i in items if i.get("poster") or i.get("rating")]
    gate = asyncio.Semaphore(12)

    async def one(it):
        it["source"], it["month"], it["day"] = "cinemeta", 0, 0
        if not str(it.get("id", "")).startswith("tt"):
            return
        async with gate:
            info = await ty_meta(kind, it["id"])
        if not info:
            return
        group, lang = trendlists.classify(info)
        it["group"], it["lang"] = group, (lang or "").title()
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", info.get("released") or "")
        if m and int(m.group(1)) == year:
            it["month"], it["day"] = int(m.group(2)), int(m.group(3))

    await asyncio.gather(*(one(i) for i in items), return_exceptions=True)
    log.info("Trending %s: %s %s titles from Cinemeta", year, len(items), kind)
    return items


def _ty_done(task, key):
    _TY_TASKS.pop(key, None)
    if not task.cancelled() and task.exception() is not None:
        log.warning("Trending load %s failed: %s: %s", key, type(task.exception()).__name__, task.exception())


async def ty_get(key: tuple, loader, year: int, timeout: float):
    """Items of one source. Old items are shown at once while a fresh load runs in the background.
    None = still loading (nothing to show yet)."""
    now = time.time()
    hit = _TY_CACHE.get(key)
    if hit and hit[0] > now:
        return hit[1]
    ttl = 10800 if year >= ty_year() else 86400
    task = _TY_TASKS.get(key)
    if task is None:

        async def run():
            items = await loader()
            _TY_CACHE[key] = (time.time() + (ttl if items else 900), items)
            for it in items:
                _TY_INDEX[it["id"]] = it
            if len(_TY_INDEX) > 8000:
                _TY_INDEX.clear()
                for v in _TY_CACHE.values():
                    for it in v[1]:
                        _TY_INDEX[it["id"]] = it
            return items

        task = asyncio.ensure_future(run())
        _TY_TASKS[key] = task
        task.add_done_callback(lambda t, k=key: _ty_done(t, k))
    if hit:
        return hit[1]
    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout)
    except asyncio.TimeoutError:
        return None
    except Exception as e:
        log.warning("Trending load %s failed (%s)", key, e)
        return []


def ty_pieces(sec: str) -> list:
    wiki = lambda *codes: [("wiki", TY_WIKI_LANGS[c]) for c in codes]  # noqa: E731
    if sec in TY_WIKI_LANGS:
        return wiki(sec)
    if sec == "sm":
        return wiki(*TY_SOUTH)
    if sec == "in":
        return wiki("bw", *TY_SOUTH)
    if sec == "hd":
        return wiki(*TY_SOUTH) + [("cm", "movie")]
    if sec == "all":
        return wiki("bw", *TY_SOUTH) + [("cm", "movie")]
    if sec in ("hw", "ot"):
        return [("cm", "movie")]
    return [("cm", "series")]  # sr, bs


def ty_keep(sec: str, it: dict) -> bool:
    if it.get("source") == "wiki":
        return True
    g = it.get("group")
    if sec in ("hw", "hd"):
        return g == "holly"
    if sec == "ot":
        return g == "other"
    if sec == "bs":
        return g in ("bolly", "south", "indian_other")
    return True  # all, sr


def ty_ready(sec: str, year: int) -> bool:
    return all(
        (("wiki" if k == "wiki" else "cm"), v, year) in _TY_CACHE for k, v in ty_pieces(sec)
    )


async def ty_section(sec: str, year: int, wait: float = 28):
    """(items, still loading?) of a section for a year."""
    pieces = ty_pieces(sec)

    async def one(kind, value):
        if kind == "wiki":
            return await ty_get(("wiki", value, year), lambda: ty_load_wiki(value, year), year, wait)
        return await ty_get(("cm", value, year), lambda: ty_load_cm(value, year), year, wait)

    results = await asyncio.gather(*(one(k, v) for k, v in pieces))
    pending = any(r is None for r in results)
    merged = {}
    for (kind, _), items in zip(pieces, results):
        for it in items or []:
            if not ty_keep(sec, it):
                continue
            key = moviedb.title_key(it["title"]) or it["title"].lower()
            old = merged.get(key)
            if old is None:
                merged[key] = it
            else:  # the same film in two sources: keep the one with poster / rating, take the date of the other
                best, other = (it, old) if (it.get("poster") and not old.get("poster")) else (old, it)
                for f in ("month", "day", "lang"):
                    if not best.get(f) and other.get(f):
                        best[f] = other[f]
                merged[key] = best
    return list(merged.values()), pending


def ty_state(it: dict, year: int) -> str:
    """'out' (released), 'soon' (not released yet) or '?' (date unknown)."""
    month, day = it.get("month") or 0, it.get("day") or 1
    if not month:
        return "?"
    now = datetime.now(IST)
    if year < now.year:
        return "out"
    if year > now.year:
        return "soon"
    return "out" if (month, day) <= (now.month, now.day) else "soon"


def ty_sort(items: list, mode: str, year: int) -> list:
    def dk(it):
        return (it.get("month") or 99, it.get("day") or 0)

    if mode == "a":
        return sorted(items, key=lambda i: i["title"].lower())
    if mode == "o":
        return sorted(items, key=dk)
    out = sorted((i for i in items if ty_state(i, year) == "out"), key=dk, reverse=True)
    soon = sorted((i for i in items if ty_state(i, year) == "soon"), key=dk)
    unknown = [i for i in items if ty_state(i, year) == "?"]
    return out + unknown + soon


def year_find(item_id: str):
    return _TY_INDEX.get(item_id)


# ---------------------------------------------------------------- poster / rating of a film from Wikipedia + library check
async def ty_resolve(it: dict):
    """Looks a Wikipedia film up in Cinemeta (rating, imdb id). Quiet when nothing is found."""
    if it.get("source") != "wiki" or it.get("res_until", 0) > time.time():
        return
    found = None
    try:
        async with _TY_GATE:
            data = await moviedb._get_json(
                URL(f"{moviedb.CINEMETA}/catalog/movie/top/search={urlquote(it['title'], safe='')}.json", encoded=True),
                timeout=8,
            )
        best, best_score = None, 0.0
        for m in ((data or {}).get("metas") or [])[:8]:
            if not isinstance(m, dict):
                continue
            cand = moviedb._cm_item(m, "movie")
            if not cand["title"] or not cand["id"]:
                continue
            if cand.get("year") and it.get("year") and abs(int(cand["year"]) - int(it["year"])) > 1:
                continue
            score = moviedb._score(it["title"], it["year"], cand["title"], cand.get("year", ""))
            if score > best_score:
                best, best_score = cand, score
        found = best if best and best_score >= 0.75 else None
    except Exception as e:
        log.info("Trending: could not look up '%s' (%s)", it.get("title"), e)
        it["res_until"] = time.time() + 300
        return
    if found:
        it["imdb_id"] = found.get("imdb_id") or ""
        it["rating"] = found.get("rating") or ""
        it["poster"] = found.get("poster") or ""
    it["res_until"] = time.time() + (6 * 3600 if found else 3600)


def _lib_key(text: str) -> str:
    """Name of a title / file name for an exact compare: stop words, '&' and a trailing
    'part one / part 1' are ignored, so 'The Kerala Story' == 'Kerala.Story.2023.720p.mkv'."""
    key = moviedb.title_key(text or "")
    if not key:
        key = moviedb._simplify(to_latin(text or ""))
    toks = [t for t in key.split() if t not in _TY_STOP]
    if len(toks) >= 3 and toks[-2] == "part" and toks[-1] in ("1", "one", "i"):
        toks = toks[:-2]
    return " ".join(toks)


async def in_library(title: str) -> bool:
    key = moviedb.title_key(title) or title.lower()
    hit = _TY_AVAIL.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    words = [w for w in norm(to_latin(title)).split() if w not in _TY_STOP] or norm(title).split()
    try:
        rows = await store.find(words) if words else []
    except Exception:
        return False
    # store.find() is a loose substring search ("War" also hits "Warrior", "Award"...).
    # Count the title as available only when a file's NAME is really this title.
    want = _lib_key(title)
    found = bool(want) and any(_lib_key(r[1]) == want for r in rows)
    if len(_TY_AVAIL) > 4000:
        _TY_AVAIL.clear()
    _TY_AVAIL[key] = (time.time() + 120, found)
    return found


# ---------------------------------------------------------------- screens
def ty_cb(sec: str, year: int, month: int = 0, sort: str = "n", page: int = 0) -> str:
    return f"yl|{sec}|{year}|{month}|{sort}|{page}"


def ty_name(lang: str, sec: str, year: int, with_year: bool = True) -> str:
    icon, key, show = TY_SECTIONS[sec]
    return f"{icon} {ptr(lang, key)}" + (f" {year}" if with_year and show else "")


def trend_menu_view(lang: str):
    y = ty_year()
    text = (
        f"🔥 <b>{ptr(lang, 't_title', y=y)}</b>\n{LINE}\n"
        + quote(f"🗓 {ptr(lang, 't_sub', y=y)}\n{ptr(lang, 't_legend')}")
        + f"\n👇 {ptr(lang, 't_pick')}"
    )

    def b(sec, style=None):
        return btn(ty_name(lang, sec, y), style, callback_data=ty_cb(sec, y))

    rows = [
        [b("all", BLUE), b("hd", GREEN)],
        [b("bw"), b("in")],
        [b("sm", GREEN)],
        [btn(ty_name(lang, s, y), None, callback_data=ty_cb(s, y)) for s in TY_SOUTH],
        [b("hw"), b("ot")],
        [b("sr"), b("bs")],
        [
            btn(f"🔜 {ptr(lang, 't_coming', y=y + 1)}", None, callback_data=ty_cb("all", y + 1)),
            btn(f"📅 {ptr(lang, 't_last', y=y - 1)}", None, callback_data=ty_cb("all", y - 1)),
        ],
        [
            btn(f"📚 {ptr(lang, 't_old')}", None, callback_data="trendold"),
            btn(f"🎭 {tr(lang, 'c_gn')}", GREEN, callback_data="tg"),
        ],
        [InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")],
    ]
    return text, InlineKeyboardMarkup(rows)


def ty_label(it: dict, mark: str, mixed: bool, room: int = 58) -> str:
    tail = ""
    if it.get("month"):
        tail += f" · {it['day']} {TY_MON[it['month'] - 1]}" if it.get("day") else f" · {TY_MON[it['month'] - 1]}"
    if mixed and it.get("lang"):
        tail += f" ({it['lang'][:3]})"
    if it.get("rating"):
        tail += f" ⭐{it['rating']}"
    title = it["title"]
    room = max(room - len(mark) - 1 - len(tail), 8)
    if len(title) > room:
        title = title[: room - 1].rstrip() + "…"
    return f"{mark} {title}{tail}"


async def ty_list_view(sec: str, year: int, month: int, sort: str, page: int, lang: str, is_admin: bool):
    items, pending = await ty_section(sec, year)
    months = sorted({i["month"] for i in items if i.get("month")})
    shown = [i for i in items if not month or i.get("month") == month]
    shown = ty_sort(shown, sort, year)
    total = len(shown)
    pages = max(math.ceil(total / TY_PER_PAGE), 1)
    page = min(max(page, 0), pages - 1)
    chunk = shown[page * TY_PER_PAGE:(page + 1) * TY_PER_PAGE]

    if chunk:  # poster / rating of the films of Wikipedia (a short wait, what is not ready is shown without)
        try:
            await asyncio.wait_for(asyncio.gather(*(ty_resolve(i) for i in chunk)), 3.5)
        except Exception:
            pass
        flags = await asyncio.gather(*(in_library(i["title"]) for i in chunk))
    else:
        flags = []

    head = [
        f"📂 <b>{ptr(lang, 't_count')}</b> : <b>{total}</b>  ┃  📄 <b>{ptr(lang, 't_page')}</b> : <b>{page + 1}/{pages}</b>"
    ]
    if month:
        head.append(f"🗓 <b>{TY_MON[month - 1]} {year}</b>")
    head.append(ptr(lang, "t_legend"))
    if sec == "hd":
        head.append(f"ℹ️ <i>{ptr(lang, 't_dubnote')}</i>")
    if pending:
        head.append(f"⏳ <i>{ptr(lang, 't_more')}</i>")
    if not total:
        head.append(f"💤 {ptr(lang, 't_empty')}")
    icon, key, _ = TY_SECTIONS[sec]
    text = f"{icon} <b>{ptr(lang, key)} {year}</b>\n{LINE}\n" + quote("\n".join(head))
    if chunk:
        text += f"\n👇 {ptr(lang, 't_tap')}"

    mixed = sec in ("all", "in", "sm", "hd")
    rows = []
    for it, avail in zip(chunk, flags):
        mark = "🟢" if avail else ("🔜" if ty_state(it, year) == "soon" else "🔴")
        _TY_INDEX[it["id"]] = it
        rows.append([InlineKeyboardButton(ty_label(it, mark, mixed), callback_data=f"ts|{it['id']}")])

    if len(months) >= 2:  # month filter
        mb = [btn(f"{'✅' if not month else '🗓'} {ptr(lang, 't_all')}", GREEN if not month else None,
                  callback_data=ty_cb(sec, year, 0, sort, 0))]
        for m in months:
            on = m == month
            mb.append(btn(f"{'✅ ' if on else ''}{TY_MON[m - 1]}", GREEN if on else None,
                          callback_data=ty_cb(sec, year, m, sort, 0)))
        rows += [mb[i:i + 4] for i in range(0, len(mb), 4)]

    rows.append(
        [
            btn(f"{'✅ ' if sort == s else ''}{ptr(lang, k)}", GREEN if sort == s else None,
                callback_data=ty_cb(sec, year, month, s, 0))
            for s, k in (("n", "t_newest"), ("o", "t_oldest"), ("a", "t_az"))
        ]
    )

    yrow = []
    if year > 2000:
        yrow.append(InlineKeyboardButton(f"◀️ {year - 1}", callback_data=ty_cb(sec, year - 1, 0, sort, 0)))
    yrow.append(InlineKeyboardButton(f"📅 {year}", callback_data="noop"))
    if year <= ty_year():
        yrow.append(InlineKeyboardButton(f"{year + 1} ▶️", callback_data=ty_cb(sec, year + 1, 0, sort, 0)))
    rows.append(yrow)

    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️", callback_data=ty_cb(sec, year, month, sort, page - 1)))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("➡️", callback_data=ty_cb(sec, year, month, sort, page + 1)))
        rows.append(nav)

    if is_admin:
        rows.append(
            [
                btn(f"📋 {ptr(lang, 't_missing')}", RED, callback_data=f"ym|{sec}|{year}|{month}"),
                btn(f"🔄 {ptr(lang, 't_refresh')}", None, callback_data=f"yx|{sec}|{year}"),
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(f"⬅️ {tr(lang, 'b_back')}", callback_data="trend"),
            InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home"),
        ]
    )
    return text, InlineKeyboardMarkup(rows)


def ty_status_text() -> str:
    """One line for /diag: how many titles of this year are loaded in every source."""
    y = ty_year()
    parts = []
    for key, (until, items) in sorted(_TY_CACHE.items(), key=lambda kv: str(kv[0])):
        if key[2] == y:
            parts.append(f"{key[1]} {len(items)}")
    return f"Trending {y}: " + (" • ".join(parts) if parts else "not loaded yet (it loads in the background after the start)")


def ty_loading_text(lang: str, year: int) -> str:
    return f"⏳ <b>{ptr(lang, 't_loading', y=year)}</b>"


@app.on_callback_query(filters.regex(r"^yl\|[a-z]{2,3}\|\d{4}\|\d{1,2}\|[noa]\|\d{1,3}$"))
@safe
async def ty_list_cb(client: Client, cq: CallbackQuery):
    _, sec, year, month, sort, page = cq.data.split("|")
    year, month, page = int(year), int(month), int(page)
    lang = await lang_of(cq.from_user)
    if sec not in TY_SECTIONS or not 2000 <= year <= ty_year() + 1 or not 0 <= month <= 12:
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    await cq.answer()
    if not ty_ready(sec, year):
        await edit(cq.message, ty_loading_text(lang, year), None)
    text, kb = await ty_list_view(sec, year, month, sort, page, lang, cq.from_user.id in ALL_ADMINS)
    await edit(cq.message, text, kb)


@app.on_callback_query(filters.regex(r"^trendold$"))
@safe
async def trend_old_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    text, kb = trend_menu_old_view(lang)
    rows = list(kb.inline_keyboard) + [[InlineKeyboardButton(f"⬅️ {tr(lang, 'b_back')}", callback_data="trend")]]
    await edit(cq.message, text, InlineKeyboardMarkup(rows))
    await cq.answer()


@app.on_message(filters.command(list(TY_COMMANDS)) & user_place)
@safe
async def ty_cmd(client: Client, m: Message):
    """/new /dubbed /newbollywood /newsouth /newindian /newhollywood /newseries  (optional year: /new 2025)"""
    if not m.from_user or not await gate(client, m, m.from_user):
        return
    sec = TY_COMMANDS.get(m.command[0].lower().split("@")[0])
    if not sec:
        return
    lang = await lang_of(m.from_user)
    year = ty_year()
    if len(m.command) > 1 and m.command[1].isdigit() and 2000 <= int(m.command[1]) <= year + 1:
        year = int(m.command[1])
    wait = None
    if not ty_ready(sec, year):
        wait = await m.reply(ty_loading_text(lang, year), quote=True)
    text, kb = await ty_list_view(sec, year, 0, "n", 0, lang, m.from_user.id in ALL_ADMINS)
    if wait is not None:
        await edit(wait, text, kb)
        reply = wait
    else:
        reply = await m.reply(text, reply_markup=kb, quote=True)
    schedule_delete(reply, m)


# ---------------------------------------------------------------- admin: what is still missing in the bot
async def ty_missing(sec: str, year: int, month: int = 0) -> list:
    items, _ = await ty_section(sec, year, wait=60)
    items = [i for i in items if ty_state(i, year) == "out" and (not month or i.get("month") == month)]
    items = ty_sort(items, "o", year)[:400]
    gate = asyncio.Semaphore(8)

    async def check(it):
        async with gate:
            return it, await in_library(it["title"])

    done = await asyncio.gather(*(check(i) for i in items))
    return [it for it, ok in done if not ok]


async def ty_send_missing(client: Client, chat_id: int, sec: str, year: int, month: int, lang: str):
    wait = await client.send_message(chat_id, f"⏳ {ptr(lang, 't_missing_title')}...")
    missing = await ty_missing(sec, year, month)
    icon, key, _ = TY_SECTIONS[sec]
    title = f"📋 <b>{ptr(lang, 't_missing_title')}</b> ┃ {icon} {ptr(lang, key)} {year}"
    if not missing:
        await wait.edit_text(f"{title}\n{LINE}\n{ptr(lang, 't_nomissing')}")
        return schedule_delete(wait, delay=900)
    lines = []
    for n, it in enumerate(missing, 1):
        when = f"{it['day']} {TY_MON[it['month'] - 1]}" if it.get("month") and it.get("day") else (
            TY_MON[it["month"] - 1] if it.get("month") else "")
        lines.append(f"{n}. {esc(it['title'])}" + (f" ({esc(it['lang'])})" if it.get("lang") else "") + (f" ┃ {when}" if when else ""))
    chunks, cur, size = [], [], 0
    for ln in lines:
        if size + len(ln) > 3300:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(ln)
        size += len(ln) + 1
    if cur:
        chunks.append(cur)
    await wait.edit_text(f"{title}\n{LINE}\n" + quote("\n".join(chunks[0])) + f"\n📂 <b>{len(missing)}</b>")
    schedule_delete(wait, delay=1800)
    for part in chunks[1:]:
        extra = await client.send_message(chat_id, quote("\n".join(part)))
        schedule_delete(extra, delay=1800)


@app.on_callback_query(filters.regex(r"^ym\|[a-z]{2,3}\|\d{4}\|\d{1,2}$"))
@safe
async def ty_missing_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    if cq.from_user.id not in ALL_ADMINS:
        return await cq.answer("Admins only", show_alert=True)
    _, sec, year, month = cq.data.split("|")
    if sec not in TY_SECTIONS:
        return await cq.answer()
    await cq.answer("📋")
    await ty_send_missing(client, cq_chat_id(cq), sec, int(year), int(month), lang)


@app.on_callback_query(filters.regex(r"^yx\|[a-z]{2,3}\|\d{4}$"))
@safe
async def ty_refresh_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    if cq.from_user.id not in ALL_ADMINS:
        return await cq.answer("Admins only", show_alert=True)
    _, sec, year = cq.data.split("|")
    year = int(year)
    if sec not in TY_SECTIONS:
        return await cq.answer()
    for kind, value in ty_pieces(sec):
        _TY_CACHE.pop((("wiki" if kind == "wiki" else "cm"), value, year), None)
    _TY_AVAIL.clear()
    await cq.answer("🔄")
    await edit(cq.message, ty_loading_text(lang, year), None)
    text, kb = await ty_list_view(sec, year, 0, "n", 0, lang, True)
    await edit(cq.message, text, kb)


_arpost_running = False


async def arpost_latest_items(year: int, dates: dict) -> dict:
    """Is saal ke wo movies / series jo bot me hain: {(naam, season): file title}."""
    found = {}
    # 1) jin files ke naam / caption me is saal ka year likha hai
    for mid, title, _size in await store.find([str(year)]):
        row = await store.get_file(mid) or {}
        if poster.file_year(title, row) == str(year):
            found.setdefault(poster.group_key(title), title)
    # 2) is saal ki release list (bina year wali files bhi pakdi jati hain)
    for sec in ("all", "sr", "bs"):
        items, _pending = await ty_section(sec, year, wait=45)
        for it in items:
            if ty_state(it, year) == "soon" or not await in_library(it["title"]):
                continue
            words = [w for w in norm(to_latin(it["title"])).split() if w not in _TY_STOP]
            want = _lib_key(it["title"])
            for mid, title, _size in await store.find(words) if words else []:
                if _lib_key(title) != want:
                    continue
                row = await store.get_file(mid) or {}
                if poster.file_year(title, row) in ("", str(year)):
                    key = poster.group_key(title)
                    found.setdefault(key, title)
                    dates[key] = (it.get("month") or 0, it.get("day") or 0)
    return found


_previews: dict = {}  # token -> (title, year)


@app.on_callback_query(filters.regex(r"^pa\|(ok|no)\|"))
@safe
async def preview_cb(client: Client, cq: CallbackQuery):
    if cq.from_user.id not in ALL_ADMINS:
        return await cq.answer("Admins only", show_alert=True)
    _tag, choice, token = cq.data.split("|")
    item = _previews.pop(token, None)  # double tap se do post nahi
    if not item:
        return await cq.answer("This preview has expired", show_alert=True)
    await cq.answer()
    if choice == "no":
        return await cq.message.edit_text("❌ Cancelled.")
    result = await poster.post_now(client, store, parse_chat(POST_CHANNEL), item[0], item[1],
                                   lambda t: search_text(t, "").split(), BOT_USERNAME)
    await cq.message.edit_text("✅ Posted." if result else "❌ File not found.")


@app.on_callback_query(filters.regex(r"^pv\|[ud]$"))
@safe
async def post_vote_cb(client: Client, cq: CallbackQuery):
    votes = await poster.vote(store, cq.message.id, cq.from_user.id, cq.data[-1])
    await cq.answer("Thanks!")
    rows = cq.message.reply_markup.inline_keyboard[:-1] + [poster.vote_row(votes)]
    try:
        await cq.message.edit_reply_markup(InlineKeyboardMarkup(rows))
    except Exception:
        pass  # same vote again


@app.on_message(filters.command("arpost") & admin_place & admin_filter)
@safe
async def arpost_cmd(client: Client, m: Message):
    """/arpost <movie name>  |  /arpost latest"""
    global _arpost_running
    if not POST_CHANNEL:
        return await m.reply("⚠️ Please set <code>POST_CHANNEL</code> first.", quote=True)
    parts = (m.text or "").split(maxsplit=1)
    query = parts[1].strip() if len(parts) > 1 else ""
    if not query:
        return await m.reply("<code>/arpost movie name</code>\n<code>/arpost latest</code>\n<code>/arpost refresh</code>\n<code>/arpost trending</code>", quote=True)
    if _arpost_running:
        return await m.reply("⏳ Another /arpost is already running.", quote=True)
    _arpost_running = True
    try:
        status = await m.reply("🔎 Searching...", quote=True)
        if query.lower() == "trending":
            lists = await trending_items(ty_year())
            count = await trending.publish(
                client, store, parse_chat(POST_CHANNEL), lists, BOT_USERNAME, str(ty_year()), force=True)
            found = f"Hollywood: {len(lists['hw'])} titles\nIndian: {len(lists['in'])} titles"
            return await status.edit_text(
                f"✅ Trending posts: {count}\n{found}" if count
                else "❌ No trending title of this year found in the bot.")
        if query.lower() == "refresh":
            updated, failed = await poster.refresh_all(
                client, store, parse_chat(POST_CHANNEL), lambda t: search_text(t, "").split(), BOT_USERNAME)
            return await status.edit_text(f"✅ Updated posts: {updated}\n⚠️ Could not update: {failed}")
        latest = query.lower() == "latest"
        dates = {}
        if latest:
            year = str(ty_year())
            items = await arpost_latest_items(int(year), dates)
        else:
            year = poster.moviedb.year_in(query)
            name = poster.moviedb.clean_title(query) or query
            want = poster.moviedb.title_key(name)
            items = {}
            for _mid, title, _size in await store.find(search_text(name, "").split()):
                items.setdefault(poster.group_key(title), title)
            exact = {k: v for k, v in items.items() if k[0] == want}
            items = exact or dict(list(items.items())[:5])
        done = {"new": 0, "updated": 0}
        failed = 0
        if not latest and items:  # ek movie: pehle preview
            shown = 0
            for key, title in items.items():
                words_of = lambda t: search_text(t, "").split()
                if not await poster.post_now(client, store, parse_chat(POST_CHANNEL), title, year,
                                             words_of, BOT_USERNAME, preview=m.chat.id):
                    continue
                token = f"{time.time_ns():x}"
                _previews[token] = (title, year)
                await client.send_message(m.chat.id, "👆 Preview. Post this to the channel?", reply_markup=InlineKeyboardMarkup(
                    [[btn("✅ Send", GREEN, callback_data=f"pa|ok|{token}"), btn("❌ Cancel", callback_data=f"pa|no|{token}")]]))
                shown += 1
            return await status.edit_text(f"👀 Previews: {shown}" if shown else "❌ No matching file found in the bot.")
        # purani release pehle, sabse nayi aakhir mein (channel ke sabse neeche)
        for key, title in sorted(items.items(), key=lambda kv: (dates.get(kv[0], (0, 0)), kv[1].lower())):
            try:
                result = await poster.post_now(
                    client, store, parse_chat(POST_CHANNEL), title, year,
                    lambda t: search_text(t, "").split(), BOT_USERNAME, repost=latest)
            except Exception as e:
                log.warning("/arpost failed for %s (%s: %s)", title, type(e).__name__, e)
                failed += 1
                continue
            if result:
                done[result] += 1
                await asyncio.sleep(4)  # Telegram ki channel limit
        if not items:
            text = "❌ No matching file found in the bot."
        else:
            text = f"✅ New posts: {done['new']}\n♻️ Updated posts: {done['updated']}"
            if failed:
                text += f"\n⚠️ Failed: {failed} (check /logs and make sure the bot is an admin in the channel)"
        await status.edit_text(text)
    finally:
        _arpost_running = False


async def trending_items(year: int) -> dict:
    """Is saal ke trending titles jo bot me hain: {"hw"/"in": [(file title, poster url)]}, popular pehle."""
    movies = await trendlists._pool("mt")  # popularity order, har item ka group (holly / bolly / south)
    series = await trendlists._pool("st")
    ranked = []
    for i in range(max(len(movies), len(series))):
        ranked += movies[i:i + 1] + series[i:i + 1]
    regions = {"hw": ({"holly"}, ("hw",)), "in": ({"bolly", "south", "indian_other"}, ("bw", "te", "ta", "ml", "kn"))}
    result = {}
    for region, (groups, sections) in regions.items():
        candidates = [it for it in ranked if it.get("group") in groups and str(it.get("year", ""))[:4] == str(year)]
        for sec in sections:  # popular list kam pade to release list se poora karo
            extra, _pending = await ty_section(sec, year, wait=30)
            candidates += [it for it in extra if ty_state(it, year) != "soon"]
        picked, seen = [], set()
        for it in candidates:
            if len(picked) >= trending.MAX_ITEMS:
                break
            want = _lib_key(it["title"])
            words = [w for w in norm(to_latin(it["title"])).split() if w not in _TY_STOP]
            if want in seen or not words:
                continue
            for mid, title, _size in await store.find(words):
                row = await store.get_file(mid) or {}
                if _lib_key(title) == want and poster.file_year(title, row) in ("", str(year)):
                    seen.add(want)
                    picked.append((title, it.get("poster") or ""))
                    break
        result[region] = picked
    await trending_fill(result, year)
    return result


async def trending_fill(result: dict, year: int):
    """List 10 se kam ho to bot ki is saal wali files se poori karo (country internet se pata hoti hai)."""
    if all(len(v) >= trending.MAX_ITEMS for v in result.values()):
        return
    used = {poster.group_key(t)[0] for v in result.values() for t, _u in v}
    newest = sorted(await store.find([str(year)]), key=lambda r: r[0], reverse=True)
    checked = 0
    for mid, title, _size in newest:
        name = poster.group_key(title)[0]
        if checked >= 60 or name in used:
            continue
        row = await store.get_file(mid) or {}
        if poster.file_year(title, row) != str(year):
            continue
        used.add(name)
        checked += 1
        try:
            info = await moviedb.lookup(f"{moviedb.clean_title(title)} {year}", min_score=0.72, timeout=10.0)
            if not info or not info.get("imdb_id"):
                continue
            kind = "series" if info.get("type") == "series" else "movie"
            group, _lang = trendlists.classify(await trendlists._meta_of(kind, info["imdb_id"]))
        except Exception as e:
            log.info("Trending: could not check %s (%s)", title, e)
            continue
        region = "hw" if group == "holly" else "in" if group in ("bolly", "south", "indian_other") else ""
        if region and len(result[region]) < trending.MAX_ITEMS:
            result[region].append((title, info.get("poster") or ""))


@app.on_callback_query(filters.regex(r"^tp\|(hw|in)\|\d+$"))
@safe
async def trending_vote_cb(client: Client, cq: CallbackQuery):
    _tag, region, index = cq.data.split("|")
    names, votes = await trending.vote(store, region, cq.from_user.id, int(index))
    await cq.answer("Thanks for voting!")
    try:
        await cq.message.edit_reply_markup(trending.keyboard(region, names, votes, BOT_USERNAME))
    except Exception:
        pass  # same vote again


@app.on_message(filters.command("trendmissing") & admin_place & admin_filter)
@safe
async def trendmissing_cmd(client: Client, m: Message):
    """/trendmissing [list] [year]  - list = new, dubbed, bollywood, south, telugu, tamil, malayalam, kannada, hollywood ..."""
    names = {
        "new": "all", "all": "all", "dubbed": "hd", "bollywood": "bw", "hindi": "bw", "indian": "in", "south": "sm",
        "telugu": "te", "tamil": "ta", "malayalam": "ml", "kannada": "kn", "hollywood": "hw", "other": "ot",
        "series": "sr",
    }
    sec = names.get((m.command[1].lower() if len(m.command) > 1 else "new"), "")
    year = ty_year()
    if len(m.command) > 2 and m.command[2].isdigit() and 2000 <= int(m.command[2]) <= year + 1:
        year = int(m.command[2])
    if not sec:
        return await m.reply(
            "📋 <b>Missing Titles</b>\n" + LINE + "\n<code>/trendmissing new</code> | <code>dubbed</code> | "
            "<code>bollywood</code> | <code>south</code> | <code>telugu</code> | <code>tamil</code> | <code>malayalam</code> | "
            "<code>kannada</code> | <code>hollywood</code> | <code>series</code>\n"
            "Optional year: <code>/trendmissing south 2025</code>",
            quote=True,
        )
    await ty_send_missing(client, m.chat.id, sec, year, 0, await lang_of(m.from_user))


async def ty_loop():
    """Keeps the lists of this year ready, so the first user never waits and the lists are always the latest."""
    await asyncio.sleep(15)
    while True:
        year = ty_year()
        for sec in ("all", "sr"):
            try:
                await ty_section(sec, year, wait=300)
            except Exception as e:
                log.warning("Trending warm-up of %s %s failed (%s)", sec, year, e)
        await asyncio.sleep(10800)


# ----------------------------------------------------------------------------
# REQUESTS MANAGER (owners + admins)  and  FILE MANAGER (/del, /dups - owners)
#
#   /requests  -> every requested title with the number of users, 🟢 already in the bot / 🔴 not yet.
#                 Tap a title: remove it, remove it and tell the users, mark it as added and tell the users,
#                 look at the users (remove one request / ban the user). Clean-up of added / banned / all.
#                 The request card in the log group has the same quick buttons.
#   /del       -> search (or ids: /del 12 15 20-30) -> tick the files -> delete (database only or + channel)
#   /dups      -> finds the same file saved twice and ticks the copies for you
# ----------------------------------------------------------------------------
PT["en"].update({
    "rq_declined": "Sorry, your request for <b>{name}</b> was declined. Check the name on Google and request again.",
})
PT["hi"].update({
    "rq_declined": "माफ़ कीजिए, <b>{name}</b> की आपकी रिक्वेस्ट मंज़ूर नहीं हुई। Google पर सही नाम देखकर फिर से रिक्वेस्ट करें।",
})

RQ_PER_PAGE = 8
RQ_SORTS = (("c", "🔥 Most"), ("n", "🆕 New"), ("o", "🕰 Old"), ("a", "🔤 A-Z"))


def rq_hash(q: str) -> str:
    return hashlib.md5((q or "").encode("utf-8")).hexdigest()[:8]


def rq_card_keyboard(query: str):
    """Quick buttons under the request card of the log group."""
    h = rq_hash(norm(to_latin((query or "").strip()[:100])))
    return InlineKeyboardMarkup(
        [
            [
                btn("🗑 Remove", RED, callback_data=f"rk|{h}|s"),
                btn("🔔 Decline + tell", None, callback_data=f"rk|{h}|n"),
            ],
            [btn("✅ Added → tell users", GREEN, callback_data=f"rk|{h}|d")],
        ]
    )


async def rq_groups():
    """([{q, raw, h, users, first, last}], number of requests). The database gives the oldest request first."""
    rows = await store.all_requests()
    groups = {}
    for idx, (uid, q, raw_text) in enumerate(rows):
        g = groups.get(q)
        if g is None:
            g = groups[q] = {"q": q, "raw": raw_text or q, "h": rq_hash(q), "users": [], "first": idx, "last": idx}
        g["users"].append(uid)
        g["last"] = idx
    return list(groups.values()), len(rows)


async def rq_find(h: str):
    groups, _ = await rq_groups()
    return next((g for g in groups if g["h"] == h), None)


def rq_sort(groups: list, sort: str) -> list:
    if sort == "n":
        return sorted(groups, key=lambda g: -g["last"])
    if sort == "o":
        return sorted(groups, key=lambda g: g["first"])
    if sort == "a":
        return sorted(groups, key=lambda g: g["raw"].lower())
    return sorted(groups, key=lambda g: (-len(g["users"]), -g["last"]))  # c = most requested


async def rq_list_view(sort: str = "c", page: int = 0):
    groups, total = await rq_groups()
    users = {u for g in groups for u in g["users"]}
    groups = rq_sort(groups, sort)
    pages = max(math.ceil(len(groups) / RQ_PER_PAGE), 1)
    page = min(max(page, 0), pages - 1)
    chunk = groups[page * RQ_PER_PAGE:(page + 1) * RQ_PER_PAGE]
    flags = await asyncio.gather(*(in_library(g["raw"]) for g in chunk)) if chunk else []
    head = [
        f"📂 <b>Titles</b> : <b>{len(groups)}</b>  ┃  📨 <b>Requests</b> : <b>{total}</b>  ┃  👥 <b>Users</b> : <b>{len(users)}</b>",
        "🟢 already in the bot  ┃  🔴 not in the bot yet",
    ]
    if groups:
        head.append(f"📄 <b>Page</b> : <b>{page + 1}/{pages}</b>")
    text = (
        f"📝 <b>Requests Manager</b>\n{LINE}\n"
        + quote("\n".join(head))
        + ("\n👇 Tap a title to manage it." if chunk else "\n💤 No pending requests.")
    )
    rows = [
        [InlineKeyboardButton(f"{'🟢' if ok else '🔴'} {g['raw'][:30]} ×{len(g['users'])}", callback_data=f"rd|{g['h']}|{sort}|{page}")]
        for g, ok in zip(chunk, flags)
    ]
    rows.append(
        [
            btn(f"{'✅ ' if sort == s else ''}{label}", GREEN if sort == s else None, callback_data=f"rl|{s}|0")
            for s, label in RQ_SORTS
        ]
    )
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️", callback_data=f"rl|{sort}|{page - 1}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("➡️", callback_data=f"rl|{sort}|{page + 1}"))
        rows.append(nav)
    rows.append(
        [
            btn("🧹 Clean", BLUE, callback_data="rc|m"),
            InlineKeyboardButton("🔄 Refresh", callback_data=f"rl|{sort}|{page}"),
            btn("❌ Close", RED, callback_data="close"),
        ]
    )
    return text, InlineKeyboardMarkup(rows)


def rq_mention(uid) -> str:
    return f'<a href="tg://user?id={uid}">{uid}</a>'


async def rq_detail_view(g: dict, sort: str, page: int):
    avail = await in_library(g["raw"])
    users = g["users"]
    lines = [
        f"👥 <b>Requested by</b> : <b>{len(users)}</b> user(s)",
        "🟢 <b>Already in the bot</b>" if avail else "🔴 <b>Not in the bot yet</b>",
        "👤 " + "  ".join(rq_mention(u) for u in users[:6]) + (f"  +{len(users) - 6}" if len(users) > 6 else ""),
    ]
    text = f"📝 <b>{esc(g['raw'])}</b>\n{LINE}\n" + quote("\n".join(lines))
    h, tail = g["h"], f"{sort}|{page}"
    rows = [
        [
            btn("🗑 Remove", RED, callback_data=f"rx|{h}|s|{sort}"),
            btn("🔔 Decline + tell", None, callback_data=f"rx|{h}|n|{sort}"),
        ],
        [btn("✅ Added → tell users", GREEN, callback_data=f"rx|{h}|d|{sort}")],
        [
            InlineKeyboardButton("🔎 In the bot?", callback_data=f"ri|{h}|{tail}"),
            InlineKeyboardButton("👥 Users", callback_data=f"rv|{h}|{tail}"),
        ],
        [InlineKeyboardButton("⬅️ Back", callback_data=f"rl|{sort}|{page}")],
    ]
    return text, InlineKeyboardMarkup(rows)


async def rq_users_view(g: dict, sort: str, page: int):
    users = g["users"][:10]
    text = (
        f"👥 <b>Users</b> ┃ {esc(g['raw'])}\n{LINE}\n"
        + quote("\n".join(f"👤 {rq_mention(u)}{' 🚫' if u in BANNED else ''}" for u in users))
        + "\n🗑 removes his request  ┃  🚫 bans him and removes all his requests"
    )
    h = g["h"]
    rows = [
        [
            InlineKeyboardButton(f"🗑 {u}", callback_data=f"ru|{h}|{u}|r|{sort}"),
            btn(f"🚫 {u}", RED, callback_data=f"ru|{h}|{u}|b|{sort}"),
        ]
        for u in users
    ]
    rows.append([InlineKeyboardButton("⬅️ Back", callback_data=f"rd|{h}|{sort}|{page}")])
    return text, InlineKeyboardMarkup(rows)


async def rq_tell(g: dict, mode: str, mid: int = 0, title: str = ""):
    """Tells every user of a request: mode 'n' = declined, 'd' = added (with a button that sends the file)."""
    for uid in g["users"]:
        lang = await lang_of_id(uid)
        if mode == "d":
            text = (
                f"🎉 <b>{tr(lang, 'req_done')}</b>\n{LINE}\n"
                + quote(f"🎬 <i>{esc(g['raw'])}</i>\n{file_icon(title)} {esc(tagged(title)[:150])}")
                + "\n"
                + powered_by(lang)
            )
            kb = InlineKeyboardMarkup([[btn(f"📥 {tr(lang, 'b_getfile')}", GREEN, callback_data=f"get|{mid}")]])
        else:
            text, kb = f"❌ {ptr(lang, 'rq_declined', name=esc(g['raw']))}", None
        for attempt in (1, 2):
            try:
                await app.send_message(uid, text, reply_markup=kb, link_preview_options=NO_PREVIEW)
                break
            except FloodWait as e:
                await asyncio.sleep(e.value + 1)
            except Exception as e:
                log.info("Could not tell %s about the request (%s)", uid, e)
                break
        await asyncio.sleep(0.1)


async def rq_apply(g: dict, mode: str) -> str:
    """Removes the request of every user of this title. mode: s = silent, n = tell the users 'declined',
    d = tell the users 'added'. Returns an error text ('' = done)."""
    mid, title = 0, ""
    if mode == "d":
        found, _ = await run_search(g["raw"])
        if not found:
            return "🔴 This title is not in the bot yet."
        mid, title = found[0][0], found[0][1]
    await store.delete_requests([(u, g["q"]) for u in g["users"]])
    if mode in ("n", "d"):
        spawn(rq_tell(g, mode, mid, title))
    return ""


async def rq_clean_view():
    groups, total = await rq_groups()
    flags = await asyncio.gather(*(in_library(g["raw"]) for g in groups[:300]))
    added = sum(1 for ok in flags if ok)
    banned = sum(1 for g in groups for u in g["users"] if u in BANNED)
    text = (
        f"🧹 <b>Clean Requests</b>\n{LINE}\n"
        + quote(
            f"🟢 <b>Titles already in the bot</b> : <b>{added}</b>\n"
            f"🚫 <b>Requests of banned users</b> : <b>{banned}</b>\n"
            f"📨 <b>All requests</b> : <b>{total}</b>"
        )
    )
    rows = [
        [btn("🟢 Remove added", GREEN, callback_data="rc|a"), InlineKeyboardButton("🔔 + tell users", callback_data="rc|at")],
        [btn("🚫 Remove banned users' requests", None, callback_data="rc|b")],
        [btn("🗑 Clear ALL requests", RED, callback_data="rc|x")],
        [InlineKeyboardButton("⬅️ Back", callback_data="rl|c|0")],
    ]
    return text, InlineKeyboardMarkup(rows)


@app.on_message(filters.command("requests") & admin_place & admin_filter)
@safe
async def requests_cmd(client: Client, m: Message):
    text, kb = await rq_list_view("c", 0)
    await m.reply(text, reply_markup=kb, quote=True)


@app.on_callback_query(filters.regex(r"^(rl|rd|rx|ru|rv|ri|rc)\|"))
@safe
async def rq_cb(client: Client, cq: CallbackQuery):
    if cq.from_user.id not in ALL_ADMINS:
        return await cq.answer("Admins only", show_alert=True)
    p = cq.data.split("|")
    act = p[0]

    async def show_list(sort="c", page=0, toast=""):
        await cq.answer(toast)
        text, kb = await rq_list_view(sort, page)
        await edit(cq.message, text, kb)

    if act == "rl":
        return await show_list(p[1], int(p[2]))

    if act == "rc":
        kind = p[1]
        if kind == "m":
            await cq.answer()
            text, kb = await rq_clean_view()
            return await edit(cq.message, text, kb)
        groups, _ = await rq_groups()
        if kind == "x":
            kb = InlineKeyboardMarkup(
                [[btn("🗑 Yes, clear all", RED, callback_data="rc|xy"), InlineKeyboardButton("« Cancel", callback_data="rc|m")]]
            )
            await cq.answer()
            return await edit(cq.message, f"🗑 <b>Clear ALL {sum(len(g['users']) for g in groups)} requests?</b>\n{LINE}\nThis can't be undone.", kb)
        if kind == "xy":
            await store.delete_requests([(u, g["q"]) for g in groups for u in g["users"]])
            return await show_list(toast="🗑 All requests removed")
        if kind in ("a", "at"):
            flags = await asyncio.gather(*(in_library(g["raw"]) for g in groups))
            done = [g for g, ok in zip(groups, flags) if ok]
            for g in done:
                await rq_apply(g, "d" if kind == "at" else "s")
            return await show_list(toast=f"🟢 {len(done)} title(s) removed")
        if kind == "b":
            pairs = [(u, g["q"]) for g in groups for u in g["users"] if u in BANNED]
            await store.delete_requests(pairs)
            return await show_list(toast=f"🚫 {len(pairs)} request(s) removed")
        return await cq.answer()

    g = await rq_find(p[1])
    if g is None:
        return await show_list(toast="Already removed")

    if act == "rd":
        await cq.answer()
        text, kb = await rq_detail_view(g, p[2], int(p[3]))
        return await edit(cq.message, text, kb)

    if act == "rx":
        mode, sort = p[2], p[3]
        error = await rq_apply(g, mode)
        if error:
            return await cq.answer(error, show_alert=True)
        return await show_list(sort, 0, "🗑 Removed" + ("" if mode == "s" else " • users told"))

    if act == "rv":
        await cq.answer()
        text, kb = await rq_users_view(g, p[2], int(p[3]))
        return await edit(cq.message, text, kb)

    if act == "ri":
        found, _ = await run_search(g["raw"])
        names = ", ".join(f[1][:28] for f in found[:3])
        return await cq.answer(
            (f"🟢 {len(found)} file(s): {names}" if found else "🔴 Not in the bot yet")[:200], show_alert=True
        )

    if act == "ru":
        uid, what, sort = int(p[2]), p[3], p[4]
        if what == "b":
            BANNED.add(uid)
            await save_banned()
            groups, _ = await rq_groups()
            await store.delete_requests([(uid, x["q"]) for x in groups if uid in x["users"]])
            toast = f"🚫 {uid} banned"
        else:
            await store.delete_requests([(uid, g["q"])])
            toast = "🗑 Removed"
        g = await rq_find(p[1])
        if g is None:
            return await show_list(sort, 0, toast)
        await cq.answer(toast)
        text, kb = await rq_users_view(g, sort, 0)
        return await edit(cq.message, text, kb)


@app.on_callback_query(filters.regex(r"^rk\|[0-9a-f]{8}\|[snd]$"))
@safe
async def rk_cb(client: Client, cq: CallbackQuery):
    """Quick buttons under the request card of the log group."""
    if cq.from_user.id not in ALL_ADMINS:
        return await cq.answer("Admins only", show_alert=True)
    _, h, mode = cq.data.split("|")
    g = await rq_find(h)
    done = {"s": "Removed", "n": "Declined, user told", "d": "Added, user told"}[mode]
    if g is not None:
        error = await rq_apply(g, mode)
        if error:
            return await cq.answer(error, show_alert=True)
    else:
        done = "Already handled"
    await cq.answer("✅ " + done)
    try:
        await cq.message.edit_reply_markup(
            InlineKeyboardMarkup([[InlineKeyboardButton(f"✅ {done} • {cq.from_user.first_name or cq.from_user.id}"[:60], callback_data="noop")]])
        )
    except Exception:
        pass


# ---------------------------------------------------------------- FILE MANAGER
FM_PER_PAGE = 8
_FM: dict = {}  # session token -> {"admin", "rows", "sel", "title"}


def fm_new(admin_id: int, rows: list, title: str, preselect=()) -> str:
    tok = hashlib.md5(f"{time.time()}{admin_id}{len(_FM)}".encode()).hexdigest()[:6]
    _FM[tok] = {"admin": admin_id, "rows": list(rows), "sel": set(preselect), "title": title}
    while len(_FM) > 40:
        _FM.pop(next(iter(_FM)))
    return tok


def fm_view(tok: str, page: int):
    s = _FM[tok]
    rows, sel = s["rows"], s["sel"]
    pages = max(math.ceil(len(rows) / FM_PER_PAGE), 1)
    page = min(max(page, 0), pages - 1)
    chunk = rows[page * FM_PER_PAGE:(page + 1) * FM_PER_PAGE]
    size = sum(r[2] for r in rows if r[0] in sel)
    text = (
        f"🗑 <b>{esc(s['title'])}</b>\n{LINE}\n"
        + quote(
            f"📂 <b>Files</b> : <b>{len(rows)}</b>  ┃  📄 <b>Page</b> : <b>{page + 1}/{pages}</b>\n"
            f"☑️ <b>Selected</b> : <b>{len(sel)}</b> ({human(size)})"
        )
        + "\n👇 Tap a file to tick / untick it."
    )
    kb = [
        [
            InlineKeyboardButton(
                f"{'☑️' if mid in sel else '⬜'} {human(sz)} ┃ {button_name(title, 34)}",
                callback_data=f"fm|{tok}|t|{mid}|{page}",
            )
        ]
        for mid, title, sz in chunk
    ]
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️", callback_data=f"fm|{tok}|p|0|{page - 1}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("➡️", callback_data=f"fm|{tok}|p|0|{page + 1}"))
        kb.append(nav)
    kb.append(
        [
            InlineKeyboardButton("☑️ Page", callback_data=f"fm|{tok}|sp|0|{page}"),
            InlineKeyboardButton("☑️ All", callback_data=f"fm|{tok}|sa|0|{page}"),
            InlineKeyboardButton("⬜ None", callback_data=f"fm|{tok}|sc|0|{page}"),
        ]
    )
    kb.append(
        [
            InlineKeyboardButton("👁 Preview", callback_data=f"fm|{tok}|pv|0|{page}"),
            btn(f"🗑 Delete ({len(sel)})", RED, callback_data=f"fm|{tok}|go|0|{page}"),
        ]
    )
    kb.append([btn("❌ Close", RED, callback_data=f"fm|{tok}|x|0|{page}")])
    return text, InlineKeyboardMarkup(kb)


def fm_confirm_view(tok: str, page: int):
    s = _FM[tok]
    chosen = [r for r in s["rows"] if r[0] in s["sel"]]
    size = sum(r[2] for r in chosen)
    names = "\n".join(f"{file_icon(t)} {esc(button_name(t, 46))}" for _, t, _ in chosen[:6])
    if len(chosen) > 6:
        names += f"\n… +{len(chosen) - 6} more"
    text = (
        f"🗑 <b>Delete {len(chosen)} file(s)?</b> ({human(size)})\n{LINE}\n"
        + quote(names or "nothing selected")
        + "\n<b>DB Only</b> = removed from search, the file stays in the channel (it comes back with /index full).\n"
        "<b>DB + Channel</b> = also deleted from the DB channel."
    )
    kb = InlineKeyboardMarkup(
        [
            [
                btn("🗄 DB Only", RED, callback_data=f"fm|{tok}|d1|0|{page}"),
                btn("🗑 DB + Channel", RED, callback_data=f"fm|{tok}|d2|0|{page}"),
            ],
            [InlineKeyboardButton("« Back", callback_data=f"fm|{tok}|p|0|{page}")],
        ]
    )
    return text, kb


async def fm_delete(client: Client, ids: list, channel: bool) -> dict:
    out = {"db": 0, "ch": 0, "ch_fail": 0, "error": ""}
    for mid in ids:
        if await store.delete_file(mid):
            out["db"] += 1
        if mid in _latest_ids:
            _latest_ids.remove(mid)
    _TY_AVAIL.clear()
    if channel:
        for i in range(0, len(ids), 100):
            part = ids[i:i + 100]
            try:
                deleted = await client.delete_messages(DB_CHANNEL, part)
                out["ch"] += deleted if isinstance(deleted, int) else len(part)
            except Exception as e:
                out["ch_fail"] += len(part)
                out["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    return out


def fm_parse_ids(arg: str):
    """'12 15 20-30' -> [12, 15, 20 ... 30]. None when the text is not made of ids."""
    ids = []
    for tok in re.split(r"[\s,]+", arg.strip()):
        if not tok:
            continue
        m = re.fullmatch(r"#?(\d+)(?:-(\d+))?", tok)
        if not m:
            return None
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if b < a or b - a > 500:
            return None
        ids.extend(range(a, b + 1))
    return ids[:1000] if ids else None


async def fm_rows_for_ids(ids: list) -> list:
    rows = []
    for mid in ids:
        row = await store.get_file(mid)
        if row:
            rows.append((mid, row.get("title") or f"file_{mid}", row.get("size", 0)))
    return rows


async def fm_all_files(limit: int = 6000) -> list:
    """Every file we can reach: one query per letter / digit, the results are joined."""
    seen = {}
    for ch in "etaoinsrhldcumfpgwybvkxjqz0123456789":
        for r in await store.find_any([ch], limit=1000):
            seen.setdefault(r[0], r)
        if len(seen) >= limit:
            break
    return list(seen.values())


async def fm_find_dups():
    """(rows, the copies to delete, files looked at). A copy = the same name and the same size; the oldest is kept."""
    files = await fm_all_files()
    groups = {}
    for mid, title, size in files:
        key = (file_key(title), size)
        if size and key[0]:
            groups.setdefault(key, []).append((mid, title, size))
    rows, delete = [], set()
    for key in sorted(groups):
        items = sorted(groups[key])
        if len(items) > 1:
            rows.extend(items)
            delete.update(r[0] for r in items[1:])
    return rows, delete, len(files)


def fm_menu_view():
    text = (
        "🗑 <b>File Manager</b>\n" + LINE + "\n"
        + quote(
            "<code>/del KGF</code> - search, tick the files, delete\n"
            "<code>/del 1234</code> or <code>/del 12 15 20-30</code> - by message id\n"
            "<code>/dups</code> - the same file saved twice"
        )
    )
    kb = InlineKeyboardMarkup(
        [
            [btn("🧹 Find duplicates", GREEN, callback_data="fmx|dups"), InlineKeyboardButton("🕐 Last added", callback_data="fmx|last")],
            [btn("❌ Close", RED, callback_data="close")],
        ]
    )
    return text, kb


@app.on_message(filters.command("del") & admin_place & owner_filter)
@safe
async def del_cmd(client: Client, m: Message):
    arg = m.text.split(None, 1)[1].strip() if len(m.command) > 1 else ""
    if not arg:
        text, kb = fm_menu_view()
        return await m.reply(text, reply_markup=kb, quote=True)
    ids = fm_parse_ids(arg)
    if ids is not None:
        rows, title = await fm_rows_for_ids(ids), "Delete files by id"
    else:
        rows, title = list(await store.find(norm(arg).split())), f"Delete: {arg[:40]}"
    if not rows:
        return await m.reply("ℹ️ No file found. Try a shorter name or another id.", quote=True)
    tok = fm_new(m.from_user.id, rows, title)
    text, kb = fm_view(tok, 0)
    await m.reply(text, reply_markup=kb, quote=True)


@app.on_message(filters.command("dups") & admin_place & owner_filter)
@safe
async def dups_cmd(client: Client, m: Message):
    wait = await m.reply("⏳ Looking for duplicate files...", quote=True)
    rows, delete, looked = await fm_find_dups()
    if not rows:
        return await wait.edit_text(f"✅ <b>No duplicates</b> found in {looked} files.")
    tok = fm_new(m.from_user.id, rows, "Duplicate files", delete)
    text, kb = fm_view(tok, 0)
    await wait.edit_text(text + f"\n🔎 Looked at <b>{looked}</b> files. The copies are ticked, the oldest of each is kept.", reply_markup=kb)


@app.on_callback_query(filters.regex(r"^fmx\|(dups|last)$"))
@safe
async def fmx_cb(client: Client, cq: CallbackQuery):
    if cq.from_user.id not in ADMINS:
        return await cq.answer("Only the owner can do this.", show_alert=True)
    kind = cq.data.split("|")[1]
    await cq.answer()
    if kind == "last":
        rows = await fm_rows_for_ids(list(_latest_ids)[:30])
        if not rows:
            return await edit(cq.message, "ℹ️ No file was added since the bot started its list.", None)
        tok = fm_new(cq.from_user.id, rows, "Last added files")
    else:
        await edit(cq.message, "⏳ Looking for duplicate files...", None)
        rows, delete, looked = await fm_find_dups()
        if not rows:
            return await edit(cq.message, f"✅ <b>No duplicates</b> found in {looked} files.", None)
        tok = fm_new(cq.from_user.id, rows, "Duplicate files", delete)
    text, kb = fm_view(tok, 0)
    await edit(cq.message, text, kb)


@app.on_callback_query(filters.regex(r"^fm\|[0-9a-f]{6}\|[a-z0-9]{1,2}\|\d+\|\d+$"))
@safe
async def fm_cb(client: Client, cq: CallbackQuery):
    if cq.from_user.id not in ADMINS:
        return await cq.answer("Only the owner can do this.", show_alert=True)
    _, tok, act, arg, page = cq.data.split("|")
    page = int(page)
    s = _FM.get(tok)
    if s is None or s["admin"] != cq.from_user.id:
        return await cq.answer("This list expired. Send /del again.", show_alert=True)
    rows, sel = s["rows"], s["sel"]

    async def show(toast=""):
        await cq.answer(toast)
        text, kb = fm_view(tok, page)
        await edit(cq.message, text, kb)

    if act == "t":
        mid = int(arg)
        sel.symmetric_difference_update({mid})
        return await show()
    if act == "p":
        return await show()
    if act == "sp":
        sel.update(r[0] for r in rows[page * FM_PER_PAGE:(page + 1) * FM_PER_PAGE])
        return await show()
    if act == "sa":
        sel.update(r[0] for r in rows)
        return await show(f"☑️ {len(sel)}")
    if act == "sc":
        sel.clear()
        return await show()
    if act == "x":
        _FM.pop(tok, None)
        await cq.answer()
        return await cq_delete(cq)
    if act == "pv":
        pick = next((r for r in rows if r[0] in sel), None) or (rows[page * FM_PER_PAGE] if rows else None)
        row = await store.get_file(pick[0]) if pick else None
        if not row or not row.get("file_id"):
            return await cq.answer("Nothing to preview", show_alert=True)
        await cq.answer("👁")
        sent = await client.send_cached_media(
            cq.from_user.id, row["file_id"], caption=f"👁 <b>Preview</b> ┃ <code>{pick[0]}</code>\n{esc(pick[1][:200])}"
        )
        return schedule_delete(sent)
    if act == "go":
        if not sel:
            return await cq.answer("Tick some files first", show_alert=True)
        await cq.answer()
        text, kb = fm_confirm_view(tok, page)
        return await edit(cq.message, text, kb)
    if act in ("d1", "d2"):
        ids = [r[0] for r in rows if r[0] in sel]
        if not ids:
            return await cq.answer("Tick some files first", show_alert=True)
        await cq.answer("🗑")
        out = await fm_delete(client, ids, channel=act == "d2")
        _FM.pop(tok, None)
        lines = [f"🗄 <b>Removed from the database</b> : <b>{out['db']}</b>"]
        if act == "d2":
            lines.append(f"🗑 <b>Deleted from the channel</b> : <b>{out['ch']}</b>")
            if out["ch_fail"]:
                lines.append(f"⚠️ <b>Could not delete from the channel</b> : <b>{out['ch_fail']}</b> ({esc(out['error'])})")
        return await edit(cq.message, f"✅ <b>Done</b>\n{LINE}\n" + quote("\n".join(lines)), None)
    await cq.answer()


# ----------------------------------------------------------------------------
# SEARCH
# ----------------------------------------------------------------------------
_search_cache: dict = {}


_filter_cache: dict = {}  # token -> {"q": "1080p", "l": "hin", "s": "1"}


def cache_query(token: str, query: str):
    _search_cache[token] = query
    _filter_cache.pop(token, None)
    _info_cache.pop(token, None)
    while len(_search_cache) > 500:
        old = next(iter(_search_cache))
        _search_cache.pop(old)
        _filter_cache.pop(old, None)
        _info_cache.pop(old, None)


def exact_filter(query: str, results: list) -> list:
    """If some files have EXACTLY the typed name ('Money Heist'), show only those and not
    'Money Heist Korea' or other related names. If none has, everything that matched stays."""
    if not EXACT_FIRST or not results:
        return results
    want = moviedb.title_key(query)
    if not want:
        return results
    exact = [r for r in results if moviedb.title_key(r[1]) == want]
    return exact or results


async def run_search_loose(query: str):
    """(results, fuzzy). The old loose search. Understands other scripts (Hindi, Tamil...) and different spellings."""
    words = norm(query).split()
    results = await store.find(words)
    if results:
        return exact_filter(query, results), False

    latin = to_latin(query)  # "मां तुझे सलाम" -> "man tujhe salam"
    lwords = norm(latin).split() if latin != query else words
    if lwords and lwords != words:
        results = await store.find(lwords)
        if results:
            return exact_filter(latin, results), False

    if lwords:  # spelling-tolerant: salam = salaam, maan = maa ...
        prefixes = list({w[:3] for w in lwords if len(w) >= 2})
        candidates = await store.find_any(prefixes, limit=600) if prefixes else []
        results = phonetic_rank(lwords, candidates)
        if results:
            return results, True

    if FUZZY_SEARCH and len(lwords) >= 2:  # looser: files that contain only some of the words
        useful = [w for w in lwords if len(w) >= 3] or lwords
        results = await store.find_any(useful)
        if results:
            return results, True
    return [], False


# ----------------------------------------------------------------------------
# STRICT NAME SEARCH: the bot sends only the files whose NAME is the typed name
#   Pathaan     -> only Pathaan (not Pathaan 2, not a file that merely has the word in its caption)
#   Money Heist -> only Money Heist (not Money Heist Korea), its seasons/parts are fine
#   Pathan / पठान / Pathaan are one name (same sound), Woh and Vo are two names (different sound)
# When nothing has this name the user gets a hint (English + Hindi), a Google button and up to 3
# "Did you mean" buttons that he can tap to get exactly that name. STRICT_SEARCH=false = the old, loose search.
# ----------------------------------------------------------------------------
_SERIES_WORDS = {"part", "vol", "volume", "season", "seasons", "complete", "collection", "series", "episodes", "episode"}
_TAIL_WORDS = {"movie", "film", "full", "hd"}  # a last word that is not part of the name ('Pathaan Movie')
_NAME_NOISE = re.compile(r"\b(?:full\s+movie|hindi\s+dubbed|dubbed|download|watch\s+online)\b")

NAME_HINT_EN = "Search the correct movie name on Google, then send that exact name here in English, Hindi or any other language."
NAME_HINT_HI = "पहले Google पर फ़िल्म का सही नाम खोजें, फिर वही नाम यहाँ English, Hindi या किसी भी दूसरी भाषा में भेजें।"
NAME_ALERT = (
    "❌ Not found! Search the exact movie name on Google, then send it here in English, Hindi or any language.\n\n"
    "❌ नहीं मिली! Google पर सही नाम खोजकर यहाँ English, Hindi या किसी भी भाषा में भेजें।"
)
_sug_cache: dict = {}  # search token -> the "Did you mean" names


def file_key(text: str) -> str:
    """Comparable name of a file or of what the user typed:
    'Pathaan.2023.1080p.WEB-DL.Hindi.mkv' -> 'pathaan', 'Money Heist Full Movie' -> 'money heist'."""
    t = moviedb.clean_title(text or "")
    if not t.isascii():
        t = to_latin(t)
    t = re.sub(r"[^a-z0-9]+", " ", t.lower())
    t = _NAME_NOISE.sub(" ", t)
    return " ".join(t.split())


def _key_variants(key: str) -> set:
    out = {key}
    parts = key.split()
    if len(parts) > 1 and parts[-1] in _TAIL_WORDS:
        out.add(" ".join(parts[:-1]))
    return out


def _series_tail(tokens: list) -> bool:
    """['part', '5'] / ['vol', '2', 'part', '1'] / ['complete'] = the rest of a series name, ['2'] is not."""
    if not tokens:
        return False
    i = 0
    while i < len(tokens):
        if tokens[i] not in _SERIES_WORDS:
            return False
        i += 1
        while i < len(tokens) and tokens[i].isdigit():
            i += 1
    return True


def _phon_key(key: str) -> str:
    return " ".join(p for p in (phon(w) for w in key.split()) if p)


_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "vi": "6", "vii": "7", "viii": "8"}


def _loose_key(key: str) -> str:
    """'spider man' = 'spiderman', 'kgf chapter 2' = 'kgf 2', 'rocky ii' = 'rocky 2', '&' = 'and'."""
    words = [_ROMAN.get(w, w) for w in key.split() if w != "and"]
    if len(words) > 1 and words[0] == "the":
        words = words[1:]
    return "".join(
        w for i, w in enumerate(words)
        if not (w in ("chapter", "part") and i + 1 < len(words) and words[i + 1].isdigit())
    )


def same_name(query_key: str, file_name_key: str) -> int:
    """0 = another name, 1 = the same name, 2 = the same name written differently (same sound)."""
    if not query_key or not file_name_key:
        return 0
    qv, fv = _key_variants(query_key), _key_variants(file_name_key)
    if qv & fv:
        return 1
    if {_loose_key(x) for x in qv} & {_loose_key(x) for x in fv}:
        return 1
    for q in qv:
        if file_name_key.startswith(q + " ") and _series_tail(file_name_key[len(q) + 1:].split()):
            return 1
    if {_phon_key(x) for x in qv} & {_phon_key(x) for x in fv}:
        return 2
    return 0


_QUERY_NOISE = {"full", "movie", "film", "hd", "download", "watch", "online", "dubbed"}  # words that are not part of a name


def _word_sets(words: list) -> list:
    """The typed words, and the same words without 'full movie / download ...' (people add those)."""
    core = [w for w in words if w not in _QUERY_NOISE]
    return [words] + ([core] if core and core != words else [])


async def _name_search(query: str):
    """(results, fuzzy). STRICT_SEARCH: only files whose name is the typed name (fuzzy is always False).

    Typed in Latin letters: the first step that finds files wins (the exact name, else the same name written
    differently). Typed in another script (Hindi, Tamil ...): the files of every step are joined, because the
    same film can be saved as 'Pathaan' or as 'पठान'."""
    if not STRICT_SEARCH:
        return await run_search_loose(query)
    words = norm(query).split()
    qkey = file_key(query)
    if not qkey:
        return [], False
    other_script = not query.isascii()
    found: dict = {}  # message id -> file (keeps the order: exact names first)

    def take(rows, key, lowest=1, highest=1):
        for r in rows:
            if r[0] not in found and lowest <= same_name(key, file_key(r[1])) <= highest:
                found[r[0]] = r

    # 1) files that contain every typed word, and of those only the ones that are named like this
    for ws in _word_sets(words):
        take(await store.find(ws), qkey)
    if found and not other_script:
        return list(found.values()), False

    # 2) typed in another script: the same words in Latin letters
    latin = to_latin(query)
    lwords = norm(latin).split() if latin != query else words
    if lwords and lwords != words:
        lkey = file_key(latin)
        for ws in _word_sets(lwords):
            take(await store.find(ws), lkey)
        if found and not other_script:
            return list(found.values()), False

    # 3) the same name spelled differently (Pathan = Pathaan = पठान). Same sound only, nothing else.
    if lwords and (other_script or not found):
        prefixes = list({w[:3] for w in sorted(lwords, key=len, reverse=True) if len(w) >= 2})[:6]
        candidates = await store.find_any(prefixes, limit=800) if prefixes else []
        take(candidates, qkey, 1, 2)
    return list(found.values()), False


async def _typo_search(query: str):
    """'intersteller' -> the files of 'Interstellar'. Only when one name is clearly the closest."""
    want = _loose_key(file_key(query))
    if len(want) < 6:
        return []
    close = []
    for name in await suggest_names(query, 5):
        have = _loose_key(file_key(name))
        if re.findall(r"\d+", have) != re.findall(r"\d+", want):  # never jump to another part
            continue
        ratio = SequenceMatcher(None, want, have).ratio()
        if ratio >= 0.85:
            close.append((ratio, name))
    close.sort(reverse=True)
    if not close or (len(close) > 1 and close[0][0] - close[1][0] < 0.03):
        return []
    return (await _name_search(close[0][1]))[0]


async def run_search(query: str):
    """(results, fuzzy). Name search, then typo correction, then the year / season / quality /
    language that was typed with the name ('money heist s02 720p hindi') narrows the files."""
    results, fuzzy = await _name_search(query)
    name = moviedb.clean_title(query)
    if not results and name and norm(name) != norm(query):
        results, fuzzy = await _name_search(name)
    if not results and STRICT_SEARCH:
        results = await _typo_search(name or query)
        fuzzy = bool(results)

    typed = query[len(name):] if query.startswith(name) else " ".join(query.split()[len(name.split()):])
    year = moviedb.year_in(typed)
    quality, langs, seasons = file_meta(typed)
    checks = [
        (year, lambda t: moviedb.year_in(t) in ("", year)),
        (seasons, lambda t: seasons & file_meta(t)[2]),
        (langs, lambda t: langs & file_meta(t)[1]),
        (quality, lambda t: file_meta(t)[0] == quality),
    ]
    for i, (wanted, ok) in enumerate(checks):
        if wanted and results:
            kept = [r for r in results if ok(r[1])]
            if kept:
                results = kept
            elif i == 0:  # asked for another year: show what there is, with the warning
                fuzzy = True
    return results, fuzzy


async def suggest_names(query: str, limit: int = 3) -> list:
    """Names that look like the typed one (only used when nothing has this name)."""
    if not SUGGESTIONS:
        return []
    words = norm(to_latin(query)).split() or norm(query).split()
    prefixes = list({w[:3] for w in words if len(w) >= 2})[:6]
    if not prefixes:
        return []
    try:
        candidates = await store.find_any(prefixes, limit=600)
        ranked = phonetic_rank(words, candidates)
    except Exception as e:
        log.info("Could not make name suggestions (%s)", e)
        return []
    names, seen = [], set()
    for _, title, _ in ranked:
        key = file_key(title)
        if not key or key in seen:
            continue
        seen.add(key)
        names.append((moviedb.clean_title(title) or title)[:60])
        if len(names) >= limit:
            break
    return names


def google_url(query: str) -> str:
    return "https://www.google.com/search?q=" + urlquote(f"{query[:80]} movie", safe="")


@app.on_callback_query(filters.regex(r"^nh$"))
async def name_help_cb(_, cq: CallbackQuery):
    """The 'Name help' button: a popup in English + Hindi."""
    await cq.answer(NAME_ALERT[:200], show_alert=True)


@app.on_callback_query(filters.regex(r"^sg\|\d\|"))
@safe
async def suggest_cb(client: Client, cq: CallbackQuery):
    """A 'Did you mean' button: searches exactly that name."""
    lang = await lang_of(cq.from_user)
    _, i, token = cq.data.split("|", 2)
    names = _sug_cache.get(token) or []
    if int(i) >= len(names):
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    await cq.answer()
    await search_from_callback(client, cq, names[int(i)])


async def build_page(query: str, page: int, token: str, lang: str = "en", group_links: bool = False, info_task=None):
    all_results, fuzzy = await run_search(query)

    # movie info (poster, rating): asked at the same time as the search; page buttons reuse the saved answer
    if info_task is not None:
        info = await info_task
        if info is None and all_results and (fuzzy or not query.isascii()):
            # typed in another script / misspelled: the name of the first file is a better question
            info = await safe_lookup(moviedb.clean_title(all_results[0][1]))
        _info_cache[token] = info
    else:
        info = _info_cache.get(token)

    if not all_results:
        return None, None

    # quality / language / season are read from the file names
    metas = [(r, file_meta(r[1])) for r in all_results]
    sel = _filter_cache.setdefault(token, {})

    def ok(meta, skip=""):
        q, langs, seasons = meta
        if skip != "q" and sel.get("q") and q != sel["q"]:
            return False
        if skip != "l" and sel.get("l") and sel["l"] not in langs:
            return False
        if skip != "s" and sel.get("s") and int(sel["s"]) not in seasons:
            return False
        return True

    results = [r for r, meta in metas if ok(meta)]
    if not results:  # the chosen filters match nothing, show everything again
        sel.clear()
        results = list(all_results)

    # options for each filter row (counted with the OTHER filters applied)
    q_counts, l_counts, s_counts = {}, {}, {}
    for _, meta in metas:
        q, langs, seasons = meta
        if q and ok(meta, "q"):
            q_counts[q] = q_counts.get(q, 0) + 1
        if ok(meta, "l"):
            for lg in langs:
                l_counts[lg] = l_counts.get(lg, 0) + 1
        if ok(meta, "s"):
            for sn in seasons:
                s_counts[sn] = s_counts.get(sn, 0) + 1
    q_opts = sorted(q_counts.items(), key=lambda kv: QUALITY_ORDER.index(kv[0]))
    l_opts = sorted(l_counts.items(), key=lambda kv: LANG_ORDER.index(kv[0]))
    s_opts = sorted(s_counts.items())

    def facet_rows(kind, options, label, per_row, icon, cap=12):
        if not options or (len(options) < 2 and not sel.get(kind)):
            return []
        buttons = []
        for value, count in options[:cap]:
            active = str(sel.get(kind)) == str(value)
            buttons.append(
                btn(
                    f"{'✅' if active else icon} {label(value)} ({count})",
                    GREEN if active else None,
                    callback_data=f"f|{kind}|{value}|{token}",
                )
            )
        return [buttons[i:i + per_row] for i in range(0, len(buttons), per_row)]

    total = len(results)
    pages = max(math.ceil(total / RESULTS_PER_PAGE), 1)
    page = min(max(page, 0), pages - 1)
    chunk = results[page * RESULTS_PER_PAGE:(page + 1) * RESULTS_PER_PAGE]

    head = [
        f"🔎 <b>{tr(lang, 'query')}</b> : <i>{esc(query[:60])}</i>",
        f"📂 <b>{tr(lang, 'found')}</b> : <b>{total}</b>  ┃  📄 <b>{tr(lang, 'page')}</b> : <b>{page + 1}/{pages}</b>",
    ]
    if info:
        head.append(info_line(info))
    active_parts = []
    if sel.get("q"):
        active_parts.append(sel["q"])
    if sel.get("l"):
        active_parts.append(LANG_NAMES.get(sel["l"], sel["l"]))
    if sel.get("s"):
        active_parts.append(f"S{int(sel['s']):02d}")
    if active_parts:
        head.append(f"🎛 <b>{tr(lang, 'filter')}</b> : <b>{' • '.join(active_parts)}</b>")
    if fuzzy:
        head.append(f"⚠️ <i>{tr(lang, 'no_exact')}</i>")
    text = f"🎬 <b>{tr(lang, 'results')}</b>\n{LINE}\n" + quote("\n".join(head))
    text += f"\n👇 <b>{tr(lang, 'choose')}</b>" if not group_links else f"\n👇 {tr(lang, 'step2')}"

    rows = []
    if info:
        rows.append([btn(f"🎬 {tr(lang, 'b_info')}", BLUE, callback_data=f"inf|{token}")])
    if not group_links:  # in a group only the file buttons are shown (no filter rows)
        rows += facet_rows("q", q_opts, lambda v: v, 3, "🎞")
        rows += facet_rows("l", l_opts, lambda v: LANG_NAMES[v], 3, "🗣")
        rows += facet_rows("s", s_opts, lambda v: f"S{v:02d}", 4, "📺")
        if active_parts:
            rows.append([InlineKeyboardButton(f"🧹 {tr(lang, 'b_clear')}", callback_data=f"f|x|all|{token}")])

    for mid, title, size in chunk:
        label = f"{file_icon(title)} {human(size)} ┃ {button_name(title, 40)}"
        if group_links and BOT_USERNAME:
            # in a group the file is NOT sent: the button opens the bot, which sends the file in private
            rows.append([InlineKeyboardButton(label, url=f"https://t.me/{BOT_USERNAME}?start=f{mid}")])
        else:
            rows.append([InlineKeyboardButton(label, callback_data=f"get|{mid}")])
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ Prev", callback_data=f"pg|{page - 1}|{token}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"pg|{page + 1}|{token}"))
        rows.append(nav)
    if not group_links:
        rows.append([btn(f"❌ {tr(lang, 'b_close')}", RED, callback_data="close")])
    return text, InlineKeyboardMarkup(rows)


def not_found_text(query: str, lang: str = "en", info: dict = None, suggestions=()) -> str:
    text = (
        f"😕 <b>{tr(lang, 'nf_title')}</b>\n"
        + LINE
        + "\n"
        + quote(f"🔎 <i>{esc(query[:60])}</i>" + (f"\n{info_line(info)}" if info else ""))
        + "\n🔍 <b>Google</b>\n"
        + quote(f"🇬🇧 {NAME_HINT_EN}\n🇮🇳 {NAME_HINT_HI}")
    )
    if suggestions:
        text += "\n💡 <b>Did you mean? • क्या आपका मतलब है?</b>"
    return text + f"\n📝 {tr(lang, 'nf_req')}"


@app.on_message(
    filters.text
    & filters.private
    & ~filters.command(
        [
            "start", "help", "stats", "broadcast", "addchannel", "delchannel", "channels", "index",
            "addadmin", "deladmin", "admins", "setstart", "delstart", "del", "dbset", "sent", "language", "search", "s", "movie", "diag", "addgroup", "delgroup", "groups", "logs", "ban", "unban", "banned", "ping",
            "info", "trending", "popular", "bollywood", "hollywood", "south", "otherwood", "hindiseries",
            "englishseries", "newreleases", "request", "requests", "myplan", "addpremium", "delpremium", "premiums",
            "latest", "random", "watchlist", "history", "myrequests", "topsearch", "emoji",
            "new", "dubbed", "newbollywood", "newsouth", "newindian", "newhollywood", "newseries", "trendmissing", "arpost",
            "aremojis", "emojipack", "dups",
        ]
    )
)
@safe
async def search_handler(client: Client, m: Message):
    await register_user(m.from_user.id)
    await do_search(client, m, m.text[:100])


_pending_query: dict = {}  # user id -> (message, query) waiting while he chooses his language


_flood: dict = {}


def flood_blocked(user_id: int) -> bool:
    """True when the user searches too fast (FLOOD_LIMIT searches in FLOOD_WINDOW seconds)."""
    if FLOOD_LIMIT <= 0 or user_id in ALL_ADMINS or is_premium(user_id):
        return False
    now = time.time()
    if len(_flood) > 5000:
        _flood.clear()
    q = _flood.setdefault(user_id, collections.deque())
    while q and now - q[0] > FLOOD_WINDOW:
        q.popleft()
    if len(q) >= FLOOD_LIMIT:
        return True
    q.append(now)
    return False


async def deliver_results(client: Client, target: Message, user, lang: str, query: str,
                          quote: bool = True, delete_also=(), silent: bool = False):
    """Searches `query` and sends the result page (with the poster when one is found) as a reply to `target`.

    silent=True (plain text in a group): nothing is sent when nothing is found."""
    chat_id = target.chat.id
    token = f"{chat_id}{user.id}{target.id}{int(time.time()) % 1000}"
    # silent = ordinary chat text in a group: no info lookups for those
    info_task = asyncio.create_task(safe_lookup(query)) if (POSTER_ON_SEARCH and not silent) else None
    cache_query(token, query)
    text, kb = await build_page(query, 0, token, lang, chat_id < 0, info_task)
    info = _info_cache.get(token)
    if not silent:
        count_query(query)

    if not text:
        log_movie_request(user, query)
        if silent:
            return None
        rows = []
        suggestions = await suggest_names(query)
        if suggestions:
            _sug_cache[token] = suggestions
            while len(_sug_cache) > 500:
                _sug_cache.pop(next(iter(_sug_cache)))
            rows += [[btn(f"💡 {n}"[:60], GREEN, callback_data=f"sg|{i}|{token}")] for i, n in enumerate(suggestions)]
        if info:
            rows.append([btn(f"🎬 {tr(lang, 'b_info')}", BLUE, callback_data=f"inf|{token}")])
        rows.append(
            [
                InlineKeyboardButton("🔍 Google", url=google_url(query)),
                btn("❓ Help • मदद", BLUE, callback_data="nh"),
            ]
        )
        rows.append([btn(f"📝 {tr(lang, 'b_request')}", GREEN, callback_data=f"rq|{token}")])
        if SUPPORT_USERNAME:
            rows.append([btn(f"💬 {tr(lang, 'b_support')}", BLUE, url=f"https://t.me/{SUPPORT_USERNAME}")])
        rows.append([btn(f"❌ {tr(lang, 'b_close')}", RED, callback_data="close")])
        reply = await reply_with_poster(
            target, info, not_found_text(query, lang, info, suggestions),
            InlineKeyboardMarkup(rows), quote,
        )
        schedule_delete(reply, *delete_also)
        return reply

    if not silent:
        spawn(hist_add(user.id, query))
    reply = await reply_with_poster(target, info, text, kb, quote)
    schedule_delete(reply, *delete_also)
    return reply


async def do_search(client: Client, m: Message, query: str, silent: bool = False):
    """Searches `query` and replies with the result page (private chat or group).

    silent=True (plain text in a group): nothing is sent when nothing is found."""
    if flood_blocked(m.from_user.id):
        log.info("Flood: ignored a search of %s", m.from_user.id)
        return
    private = m.chat.id > 0
    if private and not await has_chosen_lang(m.from_user.id):  # language first, then the search
        if len(_pending_query) > 2000:
            _pending_query.clear()
        _pending_query[m.from_user.id] = (m, query)
        return await m.reply(lang_pick_text(), reply_markup=lang_keyboard(), quote=True)
    lang = await lang_of(m.from_user)
    if private:  # in a group the join check is done when the file is opened in the bot
        missing = await not_joined(client, m.from_user.id)
        if missing:
            text, kb = await join_view(missing, lang)
            return await m.reply(text, reply_markup=kb, quote=True)
        await confirm_referral(client, m.from_user.id)

    try:
        await client.send_chat_action(m.chat.id, enums.ChatAction.TYPING)
    except Exception:
        pass

    await deliver_results(client, m, m.from_user, lang, query, quote=True, delete_also=(m,), silent=silent)


async def search_from_callback(client: Client, cq: CallbackQuery, query: str):
    """A button (trending list, 'Find in bot') searches the library: the result page is sent as a new message."""
    user = cq.from_user
    lang = await lang_of(user)
    if flood_blocked(user.id):
        return
    if cq.message is None:
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    if cq.message.chat.id > 0:
        missing = await not_joined(client, user.id)
        if missing:
            text, kb = await join_view(missing, lang)
            return await cq.message.reply(text, reply_markup=kb, quote=False)
    await deliver_results(client, cq.message, user, lang, query[:100], quote=False)


@app.on_message(filters.command(["search", "s", "movie"]) & user_place)
@safe
async def search_cmd(client: Client, m: Message):
    """/search KGF - works in private chat and in my groups."""
    if not m.from_user:
        return
    query = m.text.split(None, 1)[1].strip()[:100] if len(m.command) > 1 else ""
    lang = await lang_of(m.from_user)
    if not query:
        return await m.reply(f"🎬 {tr(lang, 'step1')}: <code>/search KGF</code>", quote=True)
    if m.chat.id > 0:
        await register_user(m.from_user.id)
    await do_search(client, m, query)


if GROUP_TEXT_SEARCH:

    @app.on_message(
        filters.text & filters.group & filters.create(_search_group) & ~filters.regex(r"^/"),
        group=2,
    )
    async def group_text_search(client: Client, m: Message):
        user = m.from_user
        if not user or user.is_bot or not (3 <= len(m.text.strip()) <= 100):
            return
        await do_search(client, m, m.text.strip(), silent=True)


# ----------------------------------------------------------------------------
# CALLBACKS
# ----------------------------------------------------------------------------
@app.on_callback_query(filters.regex(r"^recheck$"))
@safe
async def recheck_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    missing = await not_joined(client, cq.from_user.id)
    if missing:
        await cq.answer(tr(lang, "a_notjoined"), show_alert=True)
        text, kb = await join_view(missing, lang)
        await edit(cq.message, text, kb)
        return
    await cq.answer("🎉 " + tr(lang, "a_thanks"))
    await confirm_referral(client, cq.from_user.id)
    if await deliver_pending(client, cq.from_user, cq_chat_id(cq), lang):
        await cq_delete(cq)
        return
    await show_home(client, cq, lang)


async def show_home(client: Client, cq: CallbackQuery, lang: str):
    """Welcome screen. If the start picture is set and the message is plain text (after Help), the
    picture is sent again."""
    pic = await store.get_meta("start_pic", "") or START_PIC
    if cq.message is None or (pic and not cq.message.photo):
        await cq_delete(cq)
        await send_welcome(client, cq_chat_id(cq), cq.from_user, lang)
    else:
        await edit(cq.message, welcome_text(cq.from_user, lang), home_keyboard(lang))


@app.on_callback_query(filters.regex(r"^home$"))
@safe
async def home_cb(client: Client, cq: CallbackQuery):
    await cq.answer()
    await show_home(client, cq, await lang_of(cq.from_user))


@app.on_callback_query(filters.regex(r"^help$"))
@safe
async def help_cb(_, cq: CallbackQuery):
    await cq.answer()  # first answer, so the button never keeps "loading"
    lang = await lang_of(cq.from_user)
    await edit(
        cq.message,
        help_text(is_admin_id(cq.from_user.id), cq.from_user.id in ADMINS, lang),
        back_keyboard(lang),
    )


@app.on_callback_query(filters.regex(r"^about$"))
@safe
async def about_cb(_, cq: CallbackQuery):
    await cq.answer()
    lang = await lang_of(cq.from_user)
    await edit(cq.message, await about_text(lang), back_keyboard(lang))


@app.on_callback_query(filters.regex(r"^noop$"))
async def noop_cb(_, cq: CallbackQuery):
    await cq.answer()


@app.on_callback_query(filters.regex(r"^close$"))
async def close_cb(_, cq: CallbackQuery):
    if not await cq_delete(cq):
        await cq.answer(tr(await lang_of(cq.from_user), "a_closefail"), show_alert=True)
        return
    await cq.answer()


@app.on_callback_query(filters.regex(r"^f\|"))
@safe
async def filter_cb(client: Client, cq: CallbackQuery):
    _, kind, value, token = cq.data.split("|", 3)
    query = _search_cache.get(token)
    if not query:
        return await cq.answer(tr(await lang_of(cq.from_user), "a_expired"), show_alert=True)
    sel = _filter_cache.setdefault(token, {})
    if kind == "x":
        sel.clear()
    elif sel.get(kind) == value:
        sel.pop(kind)  # pressing the selected button again clears it
    else:
        sel[kind] = value
    text, kb = await build_page(query, 0, token, await lang_of(cq.from_user), cq_chat_id(cq) < 0)
    if text:
        await edit(cq.message, text, kb)
    await cq.answer()


@app.on_callback_query(filters.regex(r"^pg\|"))
@safe
async def page_cb(client: Client, cq: CallbackQuery):
    _, page, token = cq.data.split("|", 2)
    query = _search_cache.get(token)
    if not query:
        return await cq.answer(tr(await lang_of(cq.from_user), "a_expired"), show_alert=True)
    text, kb = await build_page(query, int(page), token, await lang_of(cq.from_user), cq_chat_id(cq) < 0)
    if text:
        await edit(cq.message, text, kb)
    await cq.answer()


def file_caption(title: str, size: int, lang: str = "en", autodel: bool = True, extra: str = "") -> str:
    """Caption of a sent file in the premium style:

    📁 file name
    ┃ 🔊 #Hindi #Kannada  /  💾 size · quality   (quote block)
    ❗ Use VLC Player ...
    ┃ ⏳ auto-delete note                          (quote block)
    ┃ ⚡ Powered by AR/Axiom · Join channel        (quote block)
    """
    quality, langs, _ = file_meta(f"{title} {extra or ''}")

    def build(name_len: int, with_save: bool) -> str:
        info = []
        tags = audio_tags(langs)
        if tags:
            info.append(f"🔊 {tags}")
        meta = f"💾 <b>{tr(lang, 'size')}</b> : <b>{human(size)}</b>"
        if quality:
            meta += f"  ┃  🎞 <b>{quality}</b>"
        info.append(meta)
        text = f"{file_icon(title)} <b>{esc(caption_name(title)[:name_len])}</b>\n\n" + quote("\n".join(info))
        if (title or "").lower().endswith(".mkv") or langs & {"dual", "multi"}:
            text += f"\n\n❗ <b>{ptr(lang, 'vlc')}</b>"
        if AUTO_DELETE_SECONDS > 0 and autodel:
            text += "\n\n" + quote(f"⏳ {tr(lang, 'f_autodel', minutes=minutes())}")
        if with_save:
            text += f"\n\n✅ <i>{tr(lang, 'save_now')}</i>"
        text += "\n" + powered_by(lang)
        return text

    text = build(200, True)
    if len(text) > 1024:  # the raw text (with tags) is longer than a caption may be: shorten the name first
        text = build(90, False)
    return text


_pending_file: dict = {}  # user id -> file waiting while he chooses a language / joins the channels


async def send_file(client: Client, user, lang: str, msg_id: int, errors: list = None):
    """Sends one file to the user in private. Returns the sent message or None."""
    row = await store.get_file(msg_id)
    title = (row or {}).get("title") or f"file_{msg_id}"
    size = (row or {}).get("size", 0)
    # premium users can keep their files (no auto-delete)
    autodel = AUTO_DELETE_SECONDS > 0 and not (PREMIUM_NO_AUTODELETE and is_premium(user.id))
    caption = file_caption(title, size, lang, autodel, (row or {}).get("caption") or "")
    kb = file_keyboard(lang, msg_id)
    sent = None

    # 0) optional: small files are re-uploaded with the tag in the REAL file name
    new_name = tagged(title)
    if RENAME_MAX_MB and row and row.get("file_id") and new_name != title and 0 < size <= RENAME_MAX_MB * 1024 * 1024:
        try:
            data = await client.download_media(row["file_id"], in_memory=True)
            data.name = new_name
            sent = await client.send_document(
                user.id, data, file_name=new_name, caption=caption, reply_markup=kb
            )
        except Exception as e:
            log.warning("Could not rename the file while sending (%s), sending it normally", e)
            if errors is not None:
                errors.append(f"rename: {type(e).__name__}: {e}")

    # 1) Send using the file_id saved in the database (works even after a restart)
    if not sent and row and row.get("file_id"):
        try:
            sent = await client.send_cached_media(user.id, row["file_id"], caption=caption, reply_markup=kb)
        except Exception as e:
            log.warning("Could not send via file_id (%s), trying to copy from the channel", e)
            if errors is not None:
                errors.append(f"send_cached_media: {type(e).__name__}: {e}")

    # 2) Fallback: copy from the DB channel
    if not sent:
        try:
            sent = await client.copy_message(user.id, DB_CHANNEL, msg_id, caption=caption, reply_markup=kb)
        except Exception as e:
            log.error("Error while sending file: %s", e)
            if errors is not None:
                errors.append(f"copy_message: {type(e).__name__}: {e}")
            return None

    log_file_sent(user, title, size)
    count_download(user.id)
    spawn(bump_total(user.id))
    if autodel:
        schedule_file_delete(client, sent, user, lang, msg_id, title)
    return sent


async def deliver_pending(client: Client, user, chat_id: int, lang: str) -> bool:
    """A file was asked for with a group button (/start f123): send it now. True if there was one."""
    pending = _pending_query.pop(user.id, None)
    if pending:
        await do_search(client, pending[0], pending[1])
        return True
    msg_id = _pending_file.pop(user.id, None)
    if msg_id is None:
        return False
    if limit_reached(user.id):
        await client.send_message(chat_id, f"⚠️ {tr(lang, 'a_limit', n=FREE_DAILY_LIMIT)}")
        return True
    if not await send_file(client, user, lang, msg_id):
        await client.send_message(chat_id, tr(lang, "a_filefail"))
    return True


@app.on_callback_query(filters.regex(r"^again\|"))
@safe
async def again_cb(client: Client, cq: CallbackQuery):
    """'Request this file again' (under the 'file deleted' notice): sends the same file to the same user."""
    lang = await lang_of(cq.from_user)
    missing = await not_joined(client, cq.from_user.id)
    if missing:
        await cq.answer(tr(lang, "a_joinfirst"), show_alert=True)
        text, kb = await join_view(missing, lang)
        return await client.send_message(cq.from_user.id, text, reply_markup=kb)
    if limit_reached(cq.from_user.id):
        return await cq.answer(tr(lang, "a_limit", n=FREE_DAILY_LIMIT), show_alert=True)
    msg_id = int(cq.data.split("|")[1])
    if not await send_file(client, cq.from_user, lang, msg_id):
        return await cq.answer(tr(lang, "a_filefail"), show_alert=True)
    await cq.answer(f"📥 {tr(lang, 'a_filesent')} ✅")
    await cq_delete(cq)  # the notice is not needed any more


@app.on_callback_query(filters.regex(r"^get\|"))
@safe
async def get_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    missing = await not_joined(client, cq.from_user.id)
    if missing:
        await cq.answer(tr(lang, "a_joinfirst"), show_alert=True)
        text, kb = await join_view(missing, lang)
        try:
            return await client.send_message(cq.from_user.id, text, reply_markup=kb)
        except Exception:
            return  # (group user who never started the bot: the alert above is enough)

    if limit_reached(cq.from_user.id):
        return await cq.answer(tr(lang, "a_limit", n=FREE_DAILY_LIMIT), show_alert=True)

    msg_id = int(cq.data.split("|")[1])
    if not await send_file(client, cq.from_user, lang, msg_id):
        if cq_chat_id(cq) < 0 and BOT_USERNAME:  # pressed in a group, but the bot can't write to him
            return await cq.answer(
                tr(lang, "a_startbot"), show_alert=True, url=f"https://t.me/{BOT_USERNAME}?start=go"
            )
        return await cq.answer(tr(lang, "a_filefail"), show_alert=True)
    await cq.answer(f"📥 {tr(lang, 'a_filesent')} ✅")

# ----------------------------------------------------------------------------
# START
# ----------------------------------------------------------------------------
async def notify_admins(text: str):
    for admin in list(ALL_ADMINS)[:5]:
        try:
            await app.send_message(admin, text)
        except Exception:
            pass


async def _startup_scan():
    try:
        found, last_id = await scan_db_channel(full=False)
        total = await store.count_files()
        text = (
            "🚀 <b>Bot Started</b>\n"
            + LINE
            + "\n"
            + quote(
                f"🔎 <b>New files indexed</b> : <b>{found}</b>\n"
                f"📁 <b>Total files in database</b> : <b>{total}</b>"
            )
        )
        if not store.persistent:
            text += "\n⚠️ MONGO_URI is not set, data may be lost on restart."
        log.info("Startup index: %s new files, total %s", found, total)
    except Exception as e:
        text = (
            f"❌ <b>Startup index failed</b>\n{esc(e)}\n\n"
            "Make the bot an admin in the DB channel, then run /index full."
        )
        log.error("Startup index failed: %s", e)
    await notify_admins(text)


async def set_menu_commands():
    """Commands shown in Telegram's command menu (when you tap /)."""
    user_cmds = [
        BotCommand("start", "Start the bot"),
        BotCommand("help", "How to use"),
        BotCommand("language", "Change language"),
        BotCommand("search", "Search a movie: /search name"),
        BotCommand("info", "Poster, rating and plot: /info name"),
        BotCommand("trending", "Bollywood, Hollywood, South, series ..."),
        BotCommand("new", "This year's releases, January to December"),
        BotCommand("dubbed", "Hindi dubbed releases of the year"),
        BotCommand("newsouth", "South Indian releases of the year"),
        BotCommand("bollywood", "Bollywood top 10"),
        BotCommand("hollywood", "Hollywood top 10"),
        BotCommand("south", "South Indian top 10"),
        BotCommand("request", "Request a movie: /request name"),
        BotCommand("myplan", "My plan and downloads"),
        BotCommand("refer", "Invite friends, get Premium"),
        BotCommand("latest", "Latest uploads"),
        BotCommand("random", "Surprise me with a movie"),
        BotCommand("watchlist", "My saved titles"),
        BotCommand("history", "My recent searches"),
        BotCommand("myrequests", "My pending requests"),
    ]
    admin_cmds = user_cmds + [
        BotCommand("admin", "Admin panel (buttons)"),
        BotCommand("stats", "Bot statistics"),
        BotCommand("broadcast", "Message everyone"),
        BotCommand("index", "Index the DB channel"),
        BotCommand("addchannel", "Add force-join channel"),
        BotCommand("delchannel", "Remove a channel"),
        BotCommand("channels", "List channels"),
        BotCommand("setstart", "Set start image"),
        BotCommand("delstart", "Remove start image"),
        BotCommand("admins", "List admins"),
        BotCommand("diag", "Check why files are not sending"),
        BotCommand("logs", "Send the logs to the log group"),
        BotCommand("ban", "Ban a user"),
        BotCommand("unban", "Unban a user"),
        BotCommand("ping", "Is the bot alive?"),
        BotCommand("sent", "Send a message/file to a user"),
        BotCommand("addpremium", "Give premium to a user"),
        BotCommand("delpremium", "Remove premium"),
        BotCommand("premiums", "List premium users"),
        BotCommand("requests", "Requests manager"),
        BotCommand("topsearch", "Most searched names"),
        BotCommand("trendmissing", "Released titles missing in the bot"),
    ]
    owner_cmds = admin_cmds + [
        BotCommand("addadmin", "Add an admin"),
        BotCommand("deladmin", "Remove an admin"),
        BotCommand("del", "Delete a file from the database"),
        BotCommand("dbset", "Set the database channel"),
        BotCommand("dups", "Find and delete duplicate files"),
        BotCommand("emoji", "Premium emoji settings"),
        BotCommand("aremojis", "One pack of all premium emoji of this bot"),
    ]
    try:
        await app.set_bot_commands(user_cmds)
        for admin in ALL_ADMINS:
            try:
                cmds = owner_cmds if admin in ADMINS else admin_cmds
                await app.set_bot_commands(cmds, scope=BotCommandScopeChat(admin))
            except Exception:
                pass  # may fail if the admin hasn't started the bot yet
    except Exception as e:
        log.warning("Could not set command menu: %s", e)


async def main():
    global BOT_USERNAME, DB_CHANNEL, _log_queue
    await store.init()
    if hasattr(store, "notify"):
        store.notify = notify_admins  # tells admins when a MongoDB gets full
    await load_admins()
    await load_premium()
    await load_latest()
    await pe_load()
    BANNED.update(int(x) for x in (await store.get_meta("banned", "")).split() if x.lstrip("-").isdigit())
    saved_db = await store.get_meta("db_channel", "")
    if saved_db.lstrip("-").isdigit():
        DB_CHANNEL = int(saved_db)  # channel chosen with /dbset wins over .env
    _known_users.update(await store.all_user_ids())
    # Telegram sometimes answers 500 RPC_CALL_FAIL while logging in: retry with a growing wait
    for attempt in range(1, 13):
        try:
            await app.start()
            break
        except (FloodWait, RPCError, OSError, asyncio.TimeoutError) as e:
            if isinstance(e, FloodWait):
                wait = int(e.value) + 1
            else:
                wait = min(20 * 2 ** (attempt - 1), 300)
            log.warning("Telegram login failed (%s: %s). Try %s/12, next try in %ss",
                        type(e).__name__, e, attempt, wait)
            if attempt == 12:
                raise
            try:
                await app.disconnect()
            except Exception:
                pass
            await asyncio.sleep(wait)
    BOT_USERNAME = (await app.get_me()).username or ""
    await pe_refresh()
    spawn(pe_loop())
    spawn(pe_autoload())
    spawn(ty_loop())
    if POST_CHANNEL:
        await poster.resume(app, store, parse_chat(POST_CHANNEL), lambda t: search_text(t, "").split(), BOT_USERNAME)
    if POST_CHANNEL and TREND_HOUR >= 0:
        spawn(trending.loop(app, store, parse_chat(POST_CHANNEL), trending_items,
                            BOT_USERNAME, TREND_HOUR))
    await resolve_groups()
    _log_queue = asyncio.Queue(maxsize=2000)
    worker = asyncio.create_task(_log_worker())
    _tasks.add(worker)
    log.info("Bot started: @%s", BOT_USERNAME)
    log.info("Admins: %s", sorted(ALL_ADMINS))
    log.info("DB channel: %s", DB_CHANNEL)
    log.info("Log group: %s | Auto-reply group: %s", LOG_GROUP or "none", AUTO_GROUP or "none")
    log.info("Groups: commands work in every group where the bot is admin")
    log.info("Force-join channels: %s", [c["ref"] for c in await get_force_channels()])
    log.info("Auto-forward source groups: %s", SOURCE_GROUPS or "none")
    log.info("Database: %s", "MongoDB" if store.persistent else "SQLite")
    log.info(
        "Movie info: posters %s | exact name first %s | related results %s | premium users %s | free daily limit %s",
        "on" if POSTER_ON_SEARCH else "off", "on" if EXACT_FIRST else "off",
        "on" if FUZZY_SEARCH else "off", len(PREMIUM), FREE_DAILY_LIMIT or "none",
    )
    log.info("Auto-delete: %s", f"{AUTO_DELETE_SECONDS}s" if AUTO_DELETE_SECONDS > 0 else "off")
    log.info("NEW VERSION LOADED: premium UI (emoji + quote blocks), creator %s", CREATOR_NAME)
    log.info(
        "Premium emoji: mode %s | %s emoji ids saved | owner has Premium: %s | active: %s",
        PE.mode, len(PE.map), PE.owner_premium, PE.active,
    )
    await set_menu_commands()
    asyncio.create_task(trendlists.warm())  # load the trending lists in the background
    if AUTO_INDEX_ON_START:
        asyncio.create_task(_startup_scan())
    await idle()
    await moviedb.close()
    await app.stop()
