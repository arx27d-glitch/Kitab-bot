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


