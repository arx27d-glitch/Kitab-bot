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


async def in_bot(title: str) -> bool:
    words, key = search_text(title, "").split(), moviedb.title_key(title)
    return bool(words and key) and any(moviedb.title_key(r[1]) == key for r in await store.find(words))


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
        if await in_bot(it["title"]):
            name = "✅ " + name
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


