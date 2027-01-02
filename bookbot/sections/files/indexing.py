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
        spawn(notify_watchers(m.id, shown))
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


