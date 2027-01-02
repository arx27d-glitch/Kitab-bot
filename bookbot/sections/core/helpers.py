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


