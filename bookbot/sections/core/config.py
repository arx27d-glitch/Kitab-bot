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
from . import post_buttons, poster, trending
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


