"""MOVIE HUB bot - PREMIUM UI patch.
Run inside the repo folder (next to bot.py):

   python apply_premium_ui.py --check   -> only test, change nothing
   python apply_premium_ui.py           -> apply (backup: bot.py.bak_ui)

New look: emoji icons, quote blocks (<blockquote>), #Language tags, VLC tip and a
"Powered by ... Join channel" footer on every file (same style as your screenshot).
Changes: Welcome, Help, About, Join screen, Search results, Not found, File caption,
Movie info card, Trending, My plan, Request-ready message, Auto-delete notice, all buttons.
Admin messages stay as they are. Safe: if a required place is missing, NOTHING is written."""
import os
import shutil
import sys

MARK = "# PREMIUM UI  (added by apply_premium_ui.py)"

BLOCK = r'''

# ============================================================================
# PREMIUM UI  (added by apply_premium_ui.py)
# These definitions come last, so they replace the old look everywhere.
# ============================================================================
from i18n import T as _T

_T["en"]["vlc_tip"] = "Use <b>VLC Player</b> to avoid sound issues &amp; switch languages"
_T["hi"]["vlc_tip"] = "आवाज़ की दिक्कत से बचने और भाषा बदलने के लिए <b>VLC Player</b> इस्तेमाल करें"


def bq(text: str, expandable: bool = False) -> str:
    return f"<blockquote{' expandable' if expandable else ''}>{text}</blockquote>"


def human(size) -> str:
    size = float(size or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.2f} {unit}" if unit == "GB" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.2f} TB"


def file_icon(title: str) -> str:
    t = (title or "").lower()
    if t.endswith(".pdf"):
        return "📕"
    if t.endswith((".epub", ".mobi", ".azw3")):
        return "📗"
    if t.endswith((".doc", ".docx", ".odt")):
        return "📘"
    if t.endswith((".ppt", ".pptx")):
        return "📙"
    if t.endswith((".txt", ".rtf")):
        return "📄"
    if t.endswith((".zip", ".rar", ".7z")):
        return "🗜"
    if t.endswith((".mp4", ".mkv", ".avi", ".mov", ".webm")):
        return "🎬"
    if t.endswith((".mp3", ".m4a", ".ogg", ".wav", ".flac")):
        return "🎵"
    return "📁"


def powered_by() -> str:
    name = esc(BOT_NAME)
    parts = [f'<a href="https://t.me/{BOT_USERNAME}">{name}</a>' if BOT_USERNAME else name]
    if UPDATES_CHANNEL:
        parts.append(f'<a href="https://t.me/{UPDATES_CHANNEL}">Join channel</a>')
    return "⚡ Powered by " + " · ".join(parts)


def lang_tags(title: str) -> str:
    """'Movie 720p Hindi English' -> '#Hindi #English'"""
    _q, langs, _s = file_meta(title)
    return " ".join("#" + LANG_NAMES[c].replace(" ", "") for c in LANG_ORDER if c in langs)


def lang_pick_text() -> str:
    return (
        "🌐 <b>Choose your language</b>\n"
        + bq(
            f"{tr('hi', 'lang_title')}\n{tr('ar', 'lang_title')}\n{tr('ru', 'lang_title')}"
        )
    )


# ---------------------------------------------------------------- screens
def welcome_text(user, lang: str = "en") -> str:
    if START_TEXT_ENV:
        return START_TEXT_ENV.format(
            mention=user.mention, first_name=esc(user.first_name), bot_name=esc(BOT_NAME), minutes=minutes()
        )
    return (
        f"🎬 <b>{esc(BOT_NAME)}</b>\n\n"
        + bq(f"👋 {tr(lang, 'hello', mention=user.mention)}\n{tr(lang, 'send_name')}")
        + "\n\n"
        + bq(
            f"⚡ {tr(lang, 'f_search')}\n"
            f"📥 {tr(lang, 'f_delivery')}\n"
            f"🎞 {tr(lang, 'f_info')}\n"
            f"⏳ {tr(lang, 'f_autodel', minutes=minutes())}"
        )
        + f"\n\n💡 <i>{tr(lang, 'tip')}</i> <code>Coolie</code>"
    )


def help_text(is_admin: bool, is_owner: bool = False, lang: str = "en") -> str:
    text = (
        f"📖 <b>{tr(lang, 'how_title')}</b>\n"
        + bq(
            f"1️⃣ {tr(lang, 'step1')}\n"
            f"2️⃣ {tr(lang, 'step2')}\n"
            f"3️⃣ {tr(lang, 'step3', minutes=minutes())}"
        )
        + f"\n\n💡 <b>{tr(lang, 'tips_title')}</b>\n"
        + bq(
            f"• {tr(lang, 'tip1')}\n• {tr(lang, 'tip2')}\n• {tr(lang, 'tip3')}\n"
            f"• {tr(lang, 'tip4')} <code>KGF</code>"
        )
        + f"\n\n✨ <b>{tr(lang, 'cmds_title')}</b>\n"
        + bq(tr(lang, "help_cmds"))
    )
    if is_admin or is_owner:  # admin / owner lists come from the old text (kept in English)
        old = _help_text_old(is_admin, is_owner, lang)
        for title, icon in (("Admin Commands", "👮"), ("Owner Commands", "👑")):
            m = re.search(rf"<b>{title}</b>\n{LINE}\n(.*?)(?=\n\n[♛♔] <b>|\Z)", old, re.S)
            if m:
                text += f"\n\n{icon} <b>{title}</b>\n" + bq(m.group(1), True)
    return text


async def about_text(lang: str = "en") -> str:
    n_files = await store.count_files()
    n_users = await store.count_users()
    body = (
        f"📂 {tr(lang, 'files')}: <b>{n_files}</b>\n"
        f"👥 {tr(lang, 'users')}: <b>{n_users}</b>\n"
        f"⏳ {tr(lang, 'f_autodel', minutes=minutes())}"
    )
    if BOT_USERNAME:
        body += f"\n🤖 Bot: @{BOT_USERNAME}"
    if OWNER_USERNAME:
        body += f"\n👑 {tr(lang, 'b_owner')}: @{esc(OWNER_USERNAME)}"
    return f"ℹ️ <b>{esc(BOT_NAME)}</b> ┃ {tr(lang, 'about_title')}\n" + bq(body) + f"\n\n❤️ <i>{tr(lang, 'motto')}</i>"


def link_buttons(lang: str = "en"):
    row = []
    if UPDATES_CHANNEL:
        row.append(InlineKeyboardButton(f"📢 {tr(lang, 'b_updates')}", url=f"https://t.me/{UPDATES_CHANNEL}"))
    if SUPPORT_USERNAME:
        row.append(btn(f"💬 {tr(lang, 'b_support')}", BLUE, url=f"https://t.me/{SUPPORT_USERNAME}"))
    return row


def home_keyboard(lang: str = "en"):
    rows = [
        [
            btn(f"📖 {tr(lang, 'b_help')}", BLUE, callback_data="help"),
            btn(f"ℹ️ {tr(lang, 'b_about')}", GREEN, callback_data="about"),
        ],
        [btn(f"🔥 {tr(lang, 'b_trending')}", GREEN, callback_data="trend")],
    ]
    links = link_buttons(lang)
    if links:
        rows.append(links)
    if OWNER_USERNAME:
        rows.append([btn(f"👑 {tr(lang, 'b_owner')}", GREEN, url=f"https://t.me/{OWNER_USERNAME}")])
    rows.append([InlineKeyboardButton(f"🌐 {tr(lang, 'b_lang')}", callback_data="lang")])
    return InlineKeyboardMarkup(rows)


def back_keyboard(lang: str = "en"):
    return InlineKeyboardMarkup([[InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")]])


def file_keyboard(lang: str = "en"):
    row = link_buttons(lang)
    if OWNER_USERNAME:
        row.append(btn(f"👑 {tr(lang, 'b_owner')}", GREEN, url=f"https://t.me/{OWNER_USERNAME}"))
    return InlineKeyboardMarkup([row]) if row else None


async def join_view(missing, lang: str = "en"):
    total = len(await get_force_channels())
    joined = max(total - len(missing), 0)
    if JOIN_TEXT_ENV:
        text = JOIN_TEXT_ENV
    else:
        text = (
            f"🔒 <b>{tr(lang, 'locked')}</b>\n"
            + bq(
                f"{tr(lang, 'join_msg', n=len(missing))}\n\n"
                f"📊 {tr(lang, 'progress')}: {progress_bar(joined, total)} <b>{joined}/{total}</b>"
            )
            + f"\n\n👇 <i>{tr(lang, 'after_join')}</i>"
        )
    rows = []
    for ch in missing:
        if ch["link"]:
            rows.append([InlineKeyboardButton(f"📢 {tr(lang, 'b_join')} {ch['n']}  ↗", url=ch["link"])])
    rows.append([InlineKeyboardButton(f"✅ {tr(lang, 'b_joined')}", callback_data="recheck")])
    return text, InlineKeyboardMarkup(rows)


# ---------------------------------------------------------------- file post (like the screenshot)
def file_caption(title: str, size: int, lang: str = "en", autodel: bool = True) -> str:
    q, _langs, _seasons = file_meta(title)
    tags = lang_tags(title)
    is_video = file_icon(title) == "🎬"
    text = ""
    for limit in (150, 90, 50):
        text = f"{file_icon(title)} <b>{esc(tagged(title)[:limit])}</b>\n"
        if tags:
            text += "\n" + bq(f"🔊 {tags}") + "\n"
        meta = [f"💾 {tr(lang, 'size')}: <b>{human(size)}</b>"]
        if q:
            meta.append(f"🎞 <b>{q}</b>")
        text += "\n" + "  ┃  ".join(meta)
        if is_video:
            text += f"\n\n❗ {tr(lang, 'vlc_tip')}"
        notes = []
        if AUTO_DELETE_SECONDS > 0 and autodel:
            notes.append(f"⏳ {tr(lang, 'f_autodel', minutes=minutes())}")
        notes.append(f"✅ <i>{tr(lang, 'save_now')}</i>")
        text += "\n\n" + bq("\n".join(notes)) + "\n" + powered_by()
        if len(text) <= 1000:
            break
    return text[:1024]


# ---------------------------------------------------------------- search pages
def info_line(info: dict) -> str:
    line = f"🎬 <b>{esc(info['title'])}</b>"
    if info.get("year"):
        line += f" ({esc(info['year'])})"
    if info.get("rating"):
        line += f"  ⭐ {esc(info['rating'])}"
    return line


def not_found_text(query: str, lang: str = "en", info: dict = None) -> str:
    return (
        f"❌ <b>{tr(lang, 'nf_title')}</b>\n"
        + bq(f"🔎 <i>{esc(query[:60])}</i>" + (f"\n{info_line(info)}" if info else ""))
        + f"\n\n💡 <b>{tr(lang, 'nf_try')}:</b>\n"
        + bq(f"• {tr(lang, 'nf1')}\n• {tr(lang, 'nf2')}\n• {tr(lang, 'nf3')}")
        + f"\n\n📝 {tr(lang, 'nf_req')}"
    )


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
    body = head + "\n" + bq("\n".join(lines))
    plot = (info.get("plot") or "").strip()
    room = 940 - plain_len(body)  # a photo caption holds 1024 characters
    if plot and room > 80:
        if len(plot) > room:
            plot = plot[: room - 1].rsplit(" ", 1)[0] + "…"
        body += "\n" + bq(f"<i>{esc(plot)}</i>")
    return body


def info_keyboard(info: dict, lang: str = "en"):
    first = [btn(f"▶️ {tr(lang, 'b_trailer')}", BLUE, url=info["trailer"])]
    if info.get("imdb_url"):
        first.append(InlineKeyboardButton("⭐ IMDb", url=info["imdb_url"]))
    return InlineKeyboardMarkup(
        [
            first,
            [btn(f"🔍 {tr(lang, 'b_findbot')}", GREEN, callback_data=f"is|{info['id']}"[:64])],
            [btn(f"✖️ {tr(lang, 'b_close')}", RED, callback_data="close")],
        ]
    )


def trend_menu_view(lang: str):
    text = f"🔥 <b>{tr(lang, 'trend_title')}</b>\n" + bq(f"👇 {tr(lang, 'trend_pick')}")
    kb = InlineKeyboardMarkup(
        [
            [btn(f"🎬 {tr(lang, 'b_popmovies')}", BLUE, callback_data="tl|pm|0")],
            [btn(f"📺 {tr(lang, 'b_popseries')}", BLUE, callback_data="tl|ps|0")],
            [btn(f"⭐ {tr(lang, 'b_toprated')}", GREEN, callback_data="tl|pt|0")],
            [InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")],
        ]
    )
    return text, kb


def perk_lines() -> str:
    lines = []
    if FREE_DAILY_LIMIT > 0:
        lines.append(f"✨ Unlimited downloads (free users: {FREE_DAILY_LIMIT} per day)")
    if PREMIUM_NO_AUTODELETE and AUTO_DELETE_SECONDS > 0:
        lines.append("✨ Your files are never auto-deleted")
    if PREMIUM_SKIP_JOIN:
        lines.append("✨ No need to join the channels")
    if FLOOD_LIMIT > 0:
        lines.append("✨ No search speed limit")
    lines.append("✨ Priority support")
    return "\n".join(lines)
'''

# (old, new, label, required)  -> must be found exactly once
UNIQUE = [
    (
        '''    text = (
        f"¤ <b>{tr(lang, 'results')}</b>\\n"
        + LINE
        + f"\\n□ {tr(lang, 'query')}: <i>{esc(query[:60])}</i>\\n"
        f"□ {tr(lang, 'found')}: <b>{total}</b>  •  {tr(lang, 'page')} <b>{page + 1}/{pages}</b>\\n"
    )
    if info:
        text += info_line(info) + "\\n"
''',
        '''    text = (
        f"🔎 <b>{tr(lang, 'results')}</b>\\n<blockquote>"
        f"📝 {tr(lang, 'query')}: <i>{esc(query[:60])}</i>\\n"
        f"📂 {tr(lang, 'found')}: <b>{total}</b>  •  {tr(lang, 'page')} <b>{page + 1}/{pages}</b>"
    )
    if info:
        text += "\\n" + info_line(info)
''',
        "search page head",
        True,
    ),
    (
        '''        text += f"◇ {tr(lang, 'filter')}: <b>{' • '.join(active_parts)}</b>\\n"''',
        '''        text += f"\\n🎛 {tr(lang, 'filter')}: <b>{' • '.join(active_parts)}</b>"''',
        "search page filter line",
        True,
    ),
    (
        '''        text += f"¤ <i>{tr(lang, 'no_exact')}</i>\\n"''',
        '''        text += f"\\n⚠️ <i>{tr(lang, 'no_exact')}</i>"''',
        "search page fuzzy line",
        True,
    ),
    (
        '''    text += LINE + f"\\n▼ <b>{tr(lang, 'choose')}</b>" if not group_links else LINE + f"\\n▼ {tr(lang, 'step2')}"''',
        '''    text += "</blockquote>\\n\\n" + (f"👇 <b>{tr(lang, 'choose')}</b>" if not group_links else f"👇 {tr(lang, 'step2')}")''',
        "search page footer",
        True,
    ),
    (
        '''        label = f"{file_icon(title)} {human(size)} ┃ {button_name(title, 40)}"''',
        '''        label = f"{file_icon(title)} {human(size)} • {button_name(title, 36)}"''',
        "file button label",
        True,
    ),
    (
        '''f"{'✓ ' if active else ''}{label(value)} ({count})"''',
        '''f"{'✅ ' if active else ''}{label(value)} ({count})"''',
        "filter button tick",
        False,
    ),
    (
        '''                f"✗ <b>{tr(lang, 'a_deleted')}</b>\\n"
                + LINE
                + f"\\n{file_icon(title)} {esc(tagged(title)[:150])}\\n"
                f"◇ {tr(lang, 'f_autodel', minutes=minutes())}",''',
        '''                f"🗑 <b>{tr(lang, 'a_deleted')}</b>\\n"
                + f"<blockquote>{file_icon(title)} {esc(tagged(title)[:150])}\\n"
                f"⏳ {tr(lang, 'f_autodel', minutes=minutes())}</blockquote>",''',
        "auto-delete notice",
        True,
    ),
    (
        '''            f"✓ <b>{tr(lang, 'req_done')}</b>\\n"
            + LINE
            + f"\\n☆ <i>{esc(raw)}</i>\\n"
            f"{file_icon(title)} {esc(tagged(title)[:150])}\\n"
            + LINE
''',
        '''            f"🎉 <b>{tr(lang, 'req_done')}</b>\\n"
            + f"<blockquote>🔎 <i>{esc(raw)}</i>\\n"
            f"{file_icon(title)} {esc(tagged(title)[:150])}</blockquote>"
''',
        "request-ready message",
        True,
    ),
    (
        '''        f"✦ <b>{tr(lang, label)}</b>\\n{LINE}\\n□ {tr(lang, 'page')} <b>{page + 1}/{pages}</b>\\n{LINE}\\n"
        f"▼ {tr(lang, 'trend_tap')}"''',
        '''        f"🔥 <b>{tr(lang, label)}</b>\\n"
        f"<blockquote>📄 {tr(lang, 'page')} <b>{page + 1}/{pages}</b>\\n👇 {tr(lang, 'trend_tap')}</blockquote>"''',
        "trending list head",
        True,
    ),
    (
        '''name += f" ★{it['rating']}"''',
        '''name += f" ⭐{it['rating']}"''',
        "trending rating star",
        False,
    ),
    (
        '''text = f"♛ <b>{tr(lang, 'plan_title')}</b>\\n{LINE}\\n♧ {tr(lang, 'plan_type')}: <b>{plan}</b>\\n"''',
        '''text = f"👑 <b>{tr(lang, 'plan_title')}</b>\\n\\n👤 {tr(lang, 'plan_type')}: <b>{plan}</b>\\n"''',
        "my plan head",
        False,
    ),
    (
        '''text += f"◇ {tr(lang, 'plan_exp')}''',
        '''text += f"⏳ {tr(lang, 'plan_exp')}''',
        "my plan expiry",
        False,
    ),
    (
        '''text += f"☆ {tr(lang, 'plan_today')}''',
        '''text += f"📥 {tr(lang, 'plan_today')}''',
        "my plan today",
        False,
    ),
    (
        '''text += f"{LINE}\\n♤ <b>{tr(lang, 'plan_perks')}</b>\\n{perk_lines()}"''',
        '''text += f"\\n💎 <b>{tr(lang, 'plan_perks')}</b>\\n<blockquote>{perk_lines()}</blockquote>"''',
        "my plan perks",
        False,
    ),
    (
        '''    text += f"\\n{LINE}"
    kb = None''',
        '''    kb = None''',
        "my plan footer line",
        False,
    ),
    (
        "def help_text(is_admin: bool, is_owner: bool = False, lang: str = \"en\") -> str:",
        "def _help_text_old(is_admin: bool, is_owner: bool = False, lang: str = \"en\") -> str:",
        "rename old help_text",
        True,
    ),
]

# button / toast icons that can appear in several places (replaced everywhere, at least once is fine)
EVERYWHERE = [
    ('''f"♤ {tr(lang, 'b_info')}"''', '''f"🎞 {tr(lang, 'b_info')}"'''),
    ('''f"× {tr(lang, 'b_close')} ×"''', '''f"✖️ {tr(lang, 'b_close')}"'''),
    ('''f"◇ {tr(lang, 'b_clear')}"''', '''f"🧹 {tr(lang, 'b_clear')}"'''),
    ('''f"♡ {tr(lang, 'b_request')}"''', '''f"📝 {tr(lang, 'b_request')}"'''),
    ('''f"♡ {tr(lang, 'b_support')}"''', '''f"💬 {tr(lang, 'b_support')}"'''),
    ('''f"□ {page + 1}/{pages}"''', '''f"📄 {page + 1}/{pages}"'''),
    ('''f"□ {tr(lang, 'b_home')}"''', '''f"🏠 {tr(lang, 'b_home')}"'''),
    ('''f"↻ {tr(lang, 'b_again')}"''', '''f"🔄 {tr(lang, 'b_again')}"'''),
    ('''f"□ {tr(lang, 'b_getfile')}"''', '''f"📥 {tr(lang, 'b_getfile')}"'''),
    ('''f"□ {tr(lang, 'a_filesent')} ✓"''', '''f"📥 {tr(lang, 'a_filesent')} ✅"'''),
    ('''"☆ " + tr(lang, "a_thanks")''', '''"✅ " + tr(lang, "a_thanks")'''),
    ('''f"♤ {tr(lang, REQ_TEXT[status], n=REQUEST_LIMIT)}"''', '''f"📝 {tr(lang, REQ_TEXT[status], n=REQUEST_LIMIT)}"'''),
]

END_ANCHOR = 'if __name__ == "__main__":'


def main():
    check_only = "--check" in sys.argv
    if not os.path.exists("bot.py"):
        sys.exit("bot.py not found. Run this script inside the Kitab-bot folder.")
    with open("bot.py", encoding="utf-8") as f:
        s = f.read()
    if MARK in s:
        print("bot.py: premium UI already applied, skipped")
        return

    errors, warns = [], []
    for old, new, label, required in UNIQUE:
        n = s.count(old)
        if n == 1:
            s = s.replace(old, new, 1)
            print("  ok:", label)
        else:
            (errors if required else warns).append(f"{label} (found {n} times, need exactly 1)")
    for old, new in EVERYWHERE:
        if old in s:
            s = s.replace(old, new)
    if s.count(END_ANCHOR) != 1:
        errors.append(f"end of bot.py ('{END_ANCHOR}') found {s.count(END_ANCHOR)} times, need exactly 1")
    else:
        s = s.replace(END_ANCHOR, BLOCK.strip("\n") + "\n\n\n" + END_ANCHOR, 1)

    if not errors:
        try:
            compile(s, "bot.py", "exec")
        except SyntaxError as e:
            errors.append(f"the patched bot.py would have a syntax error: {e}")

    if errors:
        print("NOTHING was changed. Problems:")
        for e in errors:
            print("  x", e)
        sys.exit(1)
    for w in warns:
        print("  (optional part skipped)", w)
    if check_only:
        print("OK: everything matches. Run again without --check to apply.")
        return

    shutil.copyfile("bot.py", "bot.py.bak_ui")
    with open("bot.py", "w", encoding="utf-8", newline="\n") as f:
        f.write(s)
    print("bot.py: premium UI applied (backup: bot.py.bak_ui)")
    print("Now: git add . && git commit -m 'Premium UI' && git push")


if __name__ == "__main__":
    main()
