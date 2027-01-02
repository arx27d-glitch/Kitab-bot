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
    if is_new and not await store.has_user(user_id):
        await count_new_user()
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


