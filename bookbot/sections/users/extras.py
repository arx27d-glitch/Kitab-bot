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


