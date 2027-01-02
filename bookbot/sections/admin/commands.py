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


