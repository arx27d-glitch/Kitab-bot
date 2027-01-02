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


