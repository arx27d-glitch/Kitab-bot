# ----------------------------------------------------------------------------
# SEARCH
# ----------------------------------------------------------------------------
_search_cache: dict = {}


_filter_cache: dict = {}  # token -> {"q": "1080p", "l": "hin", "s": "1"}


def cache_query(token: str, query: str):
    _search_cache[token] = query
    _filter_cache.pop(token, None)
    _info_cache.pop(token, None)
    while len(_search_cache) > 500:
        old = next(iter(_search_cache))
        _search_cache.pop(old)
        _filter_cache.pop(old, None)
        _info_cache.pop(old, None)


def exact_filter(query: str, results: list) -> list:
    """If some files have EXACTLY the typed name ('Money Heist'), show only those and not
    'Money Heist Korea' or other related names. If none has, everything that matched stays."""
    if not EXACT_FIRST or not results:
        return results
    want = moviedb.title_key(query)
    if not want:
        return results
    exact = [r for r in results if moviedb.title_key(r[1]) == want]
    return exact or results


async def run_search_loose(query: str):
    """(results, fuzzy). The old loose search. Understands other scripts (Hindi, Tamil...) and different spellings."""
    words = norm(query).split()
    results = await store.find(words)
    if results:
        return exact_filter(query, results), False

    latin = to_latin(query)  # "मां तुझे सलाम" -> "man tujhe salam"
    lwords = norm(latin).split() if latin != query else words
    if lwords and lwords != words:
        results = await store.find(lwords)
        if results:
            return exact_filter(latin, results), False

    if lwords:  # spelling-tolerant: salam = salaam, maan = maa ...
        prefixes = list({w[:3] for w in lwords if len(w) >= 2})
        candidates = await store.find_any(prefixes, limit=600) if prefixes else []
        results = phonetic_rank(lwords, candidates)
        if results:
            return results, True

    if FUZZY_SEARCH and len(lwords) >= 2:  # looser: files that contain only some of the words
        useful = [w for w in lwords if len(w) >= 3] or lwords
        results = await store.find_any(useful)
        if results:
            return results, True
    return [], False


# ----------------------------------------------------------------------------
# STRICT NAME SEARCH: the bot sends only the files whose NAME is the typed name
#   Pathaan     -> only Pathaan (not Pathaan 2, not a file that merely has the word in its caption)
#   Money Heist -> only Money Heist (not Money Heist Korea), its seasons/parts are fine
#   Pathan / पठान / Pathaan are one name (same sound), Woh and Vo are two names (different sound)
# When nothing has this name the user gets a hint (English + Hindi), a Google button and up to 3
# "Did you mean" buttons that he can tap to get exactly that name. STRICT_SEARCH=false = the old, loose search.
# ----------------------------------------------------------------------------
_SERIES_WORDS = {"part", "vol", "volume", "season", "seasons", "complete", "collection", "series", "episodes", "episode"}
_TAIL_WORDS = {"movie", "film", "full", "hd"}  # a last word that is not part of the name ('Pathaan Movie')
_NAME_NOISE = re.compile(r"\b(?:full\s+movie|hindi\s+dubbed|dubbed|download|watch\s+online)\b")

NAME_HINT_EN = "Search the correct movie name on Google, then send that exact name here in English, Hindi or any other language."
NAME_HINT_HI = "पहले Google पर फ़िल्म का सही नाम खोजें, फिर वही नाम यहाँ English, Hindi या किसी भी दूसरी भाषा में भेजें।"
NAME_ALERT = (
    "❌ Not found! Search the exact movie name on Google, then send it here in English, Hindi or any language.\n\n"
    "❌ नहीं मिली! Google पर सही नाम खोजकर यहाँ English, Hindi या किसी भी भाषा में भेजें।"
)
_sug_cache: dict = {}  # search token -> the "Did you mean" names


def file_key(text: str) -> str:
    """Comparable name of a file or of what the user typed:
    'Pathaan.2023.1080p.WEB-DL.Hindi.mkv' -> 'pathaan', 'Money Heist Full Movie' -> 'money heist'."""
    t = moviedb.clean_title(text or "")
    if not t.isascii():
        t = to_latin(t)
    t = re.sub(r"[^a-z0-9]+", " ", t.lower())
    t = _NAME_NOISE.sub(" ", t)
    return " ".join(t.split())


def _key_variants(key: str) -> set:
    out = {key}
    parts = key.split()
    if len(parts) > 1 and parts[-1] in _TAIL_WORDS:
        out.add(" ".join(parts[:-1]))
    return out


def _series_tail(tokens: list) -> bool:
    """['part', '5'] / ['vol', '2', 'part', '1'] / ['complete'] = the rest of a series name, ['2'] is not."""
    if not tokens:
        return False
    i = 0
    while i < len(tokens):
        if tokens[i] not in _SERIES_WORDS:
            return False
        i += 1
        while i < len(tokens) and tokens[i].isdigit():
            i += 1
    return True


def _phon_key(key: str) -> str:
    return " ".join(p for p in (phon(w) for w in key.split()) if p)


_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "vi": "6", "vii": "7", "viii": "8"}


def _loose_key(key: str) -> str:
    """'spider man' = 'spiderman', 'kgf chapter 2' = 'kgf 2', 'rocky ii' = 'rocky 2', '&' = 'and'."""
    words = [_ROMAN.get(w, w) for w in key.split() if w != "and"]
    if len(words) > 1 and words[0] == "the":
        words = words[1:]
    return "".join(
        w for i, w in enumerate(words)
        if not (w in ("chapter", "part") and i + 1 < len(words) and words[i + 1].isdigit())
    )


def same_name(query_key: str, file_name_key: str) -> int:
    """0 = another name, 1 = the same name, 2 = the same name written differently (same sound)."""
    if not query_key or not file_name_key:
        return 0
    qv, fv = _key_variants(query_key), _key_variants(file_name_key)
    if qv & fv:
        return 1
    if {_loose_key(x) for x in qv} & {_loose_key(x) for x in fv}:
        return 1
    for q in qv:
        if file_name_key.startswith(q + " ") and _series_tail(file_name_key[len(q) + 1:].split()):
            return 1
    if {_phon_key(x) for x in qv} & {_phon_key(x) for x in fv}:
        return 2
    return 0


_QUERY_NOISE = {"full", "movie", "film", "hd", "download", "watch", "online", "dubbed"}  # words that are not part of a name


def _word_sets(words: list) -> list:
    """The typed words, and the same words without 'full movie / download ...' (people add those)."""
    core = [w for w in words if w not in _QUERY_NOISE]
    return [words] + ([core] if core and core != words else [])


async def _name_search(query: str):
    """(results, fuzzy). STRICT_SEARCH: only files whose name is the typed name (fuzzy is always False).

    Typed in Latin letters: the first step that finds files wins (the exact name, else the same name written
    differently). Typed in another script (Hindi, Tamil ...): the files of every step are joined, because the
    same film can be saved as 'Pathaan' or as 'पठान'."""
    if not STRICT_SEARCH:
        return await run_search_loose(query)
    words = norm(query).split()
    qkey = file_key(query)
    if not qkey:
        return [], False
    other_script = not query.isascii()
    found: dict = {}  # message id -> file (keeps the order: exact names first)

    def take(rows, key, lowest=1, highest=1):
        for r in rows:
            if r[0] not in found and lowest <= same_name(key, file_key(r[1])) <= highest:
                found[r[0]] = r

    # 1) files that contain every typed word, and of those only the ones that are named like this
    for ws in _word_sets(words):
        take(await store.find(ws), qkey)
    if found and not other_script:
        return list(found.values()), False

    # 2) typed in another script: the same words in Latin letters
    latin = to_latin(query)
    lwords = norm(latin).split() if latin != query else words
    if lwords and lwords != words:
        lkey = file_key(latin)
        for ws in _word_sets(lwords):
            take(await store.find(ws), lkey)
        if found and not other_script:
            return list(found.values()), False

    # 3) the same name spelled differently (Pathan = Pathaan = पठान). Same sound only, nothing else.
    if lwords and (other_script or not found):
        prefixes = list({w[:3] for w in sorted(lwords, key=len, reverse=True) if len(w) >= 2})[:6]
        candidates = await store.find_any(prefixes, limit=800) if prefixes else []
        take(candidates, qkey, 1, 2)
    return list(found.values()), False


async def _typo_search(query: str):
    """'intersteller' -> the files of 'Interstellar'. Only when one name is clearly the closest."""
    want = _loose_key(file_key(query))
    if len(want) < 6:
        return []
    close = []
    for name in await suggest_names(query, 5):
        have = _loose_key(file_key(name))
        if re.findall(r"\d+", have) != re.findall(r"\d+", want):  # never jump to another part
            continue
        ratio = SequenceMatcher(None, want, have).ratio()
        if ratio >= 0.85:
            close.append((ratio, name))
    close.sort(reverse=True)
    if not close or (len(close) > 1 and close[0][0] - close[1][0] < 0.03):
        return []
    return (await _name_search(close[0][1]))[0]


async def run_search(query: str):
    """(results, fuzzy). Name search, then typo correction, then the year / season / quality /
    language that was typed with the name ('money heist s02 720p hindi') narrows the files."""
    results, fuzzy = await _name_search(query)
    name = moviedb.clean_title(query)
    if not results and name and norm(name) != norm(query):
        results, fuzzy = await _name_search(name)
    if not results and STRICT_SEARCH:
        results = await _typo_search(name or query)
        fuzzy = bool(results)

    typed = query[len(name):] if query.startswith(name) else " ".join(query.split()[len(name.split()):])
    year = moviedb.year_in(typed)
    quality, langs, seasons = file_meta(typed)
    checks = [
        (year, lambda t: moviedb.year_in(t) in ("", year)),
        (seasons, lambda t: seasons & file_meta(t)[2]),
        (langs, lambda t: langs & file_meta(t)[1]),
        (quality, lambda t: file_meta(t)[0] == quality),
    ]
    for i, (wanted, ok) in enumerate(checks):
        if wanted and results:
            kept = [r for r in results if ok(r[1])]
            if kept:
                results = kept
            elif i == 0:  # asked for another year: show what there is, with the warning
                fuzzy = True
    return results, fuzzy


async def suggest_names(query: str, limit: int = 3) -> list:
    """Names that look like the typed one (only used when nothing has this name)."""
    if not SUGGESTIONS:
        return []
    words = norm(to_latin(query)).split() or norm(query).split()
    prefixes = list({w[:3] for w in words if len(w) >= 2})[:6]
    if not prefixes:
        return []
    try:
        candidates = await store.find_any(prefixes, limit=600)
        ranked = phonetic_rank(words, candidates)
    except Exception as e:
        log.info("Could not make name suggestions (%s)", e)
        return []
    names, seen = [], set()
    for _, title, _ in ranked:
        key = file_key(title)
        if not key or key in seen:
            continue
        seen.add(key)
        names.append((moviedb.clean_title(title) or title)[:60])
        if len(names) >= limit:
            break
    return names


def google_url(query: str) -> str:
    return "https://www.google.com/search?q=" + urlquote(f"{query[:80]} movie", safe="")


@app.on_callback_query(filters.regex(r"^nh$"))
async def name_help_cb(_, cq: CallbackQuery):
    """The 'Name help' button: a popup in English + Hindi."""
    await cq.answer(NAME_ALERT[:200], show_alert=True)


@app.on_callback_query(filters.regex(r"^sg\|\d\|"))
@safe
async def suggest_cb(client: Client, cq: CallbackQuery):
    """A 'Did you mean' button: searches exactly that name."""
    lang = await lang_of(cq.from_user)
    _, i, token = cq.data.split("|", 2)
    names = _sug_cache.get(token) or []
    if int(i) >= len(names):
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    await cq.answer()
    await search_from_callback(client, cq, names[int(i)])


async def build_page(query: str, page: int, token: str, lang: str = "en", group_links: bool = False, info_task=None):
    all_results, fuzzy = await run_search(query)

    # movie info (poster, rating): asked at the same time as the search; page buttons reuse the saved answer
    if info_task is not None:
        info = await info_task
        if info is None and all_results and (fuzzy or not query.isascii()):
            # typed in another script / misspelled: the name of the first file is a better question
            info = await safe_lookup(moviedb.clean_title(all_results[0][1]))
        _info_cache[token] = info
    else:
        info = _info_cache.get(token)

    if not all_results:
        return None, None

    # quality / language / season are read from the file names
    metas = [(r, file_meta(r[1])) for r in all_results]
    sel = _filter_cache.setdefault(token, {})

    def ok(meta, skip=""):
        q, langs, seasons = meta
        if skip != "q" and sel.get("q") and q != sel["q"]:
            return False
        if skip != "l" and sel.get("l") and sel["l"] not in langs:
            return False
        if skip != "s" and sel.get("s") and int(sel["s"]) not in seasons:
            return False
        return True

    results = [r for r, meta in metas if ok(meta)]
    if not results:  # the chosen filters match nothing, show everything again
        sel.clear()
        results = list(all_results)

    # options for each filter row (counted with the OTHER filters applied)
    q_counts, l_counts, s_counts = {}, {}, {}
    for _, meta in metas:
        q, langs, seasons = meta
        if q and ok(meta, "q"):
            q_counts[q] = q_counts.get(q, 0) + 1
        if ok(meta, "l"):
            for lg in langs:
                l_counts[lg] = l_counts.get(lg, 0) + 1
        if ok(meta, "s"):
            for sn in seasons:
                s_counts[sn] = s_counts.get(sn, 0) + 1
    q_opts = sorted(q_counts.items(), key=lambda kv: QUALITY_ORDER.index(kv[0]))
    l_opts = sorted(l_counts.items(), key=lambda kv: LANG_ORDER.index(kv[0]))
    s_opts = sorted(s_counts.items())

    def facet_rows(kind, options, label, per_row, icon, cap=12):
        if not options or (len(options) < 2 and not sel.get(kind)):
            return []
        buttons = []
        for value, count in options[:cap]:
            active = str(sel.get(kind)) == str(value)
            buttons.append(
                btn(
                    f"{'✅' if active else icon} {label(value)} ({count})",
                    GREEN if active else None,
                    callback_data=f"f|{kind}|{value}|{token}",
                )
            )
        return [buttons[i:i + per_row] for i in range(0, len(buttons), per_row)]

    total = len(results)
    pages = max(math.ceil(total / RESULTS_PER_PAGE), 1)
    page = min(max(page, 0), pages - 1)
    chunk = results[page * RESULTS_PER_PAGE:(page + 1) * RESULTS_PER_PAGE]

    head = [
        f"🔎 <b>{tr(lang, 'query')}</b> : <i>{esc(query[:60])}</i>",
        f"📂 <b>{tr(lang, 'found')}</b> : <b>{total}</b>  ┃  📄 <b>{tr(lang, 'page')}</b> : <b>{page + 1}/{pages}</b>",
    ]
    if info:
        head.append(info_line(info))
    active_parts = []
    if sel.get("q"):
        active_parts.append(sel["q"])
    if sel.get("l"):
        active_parts.append(LANG_NAMES.get(sel["l"], sel["l"]))
    if sel.get("s"):
        active_parts.append(f"S{int(sel['s']):02d}")
    if active_parts:
        head.append(f"🎛 <b>{tr(lang, 'filter')}</b> : <b>{' • '.join(active_parts)}</b>")
    if fuzzy:
        head.append(f"⚠️ <i>{tr(lang, 'no_exact')}</i>")
    text = f"🎬 <b>{tr(lang, 'results')}</b>\n{LINE}\n" + quote("\n".join(head))
    text += f"\n👇 <b>{tr(lang, 'choose')}</b>" if not group_links else f"\n👇 {tr(lang, 'step2')}"

    rows = []
    if info:
        rows.append([btn(f"🎬 {tr(lang, 'b_info')}", BLUE, callback_data=f"inf|{token}")])
    if not group_links:  # in a group only the file buttons are shown (no filter rows)
        rows += facet_rows("q", q_opts, lambda v: v, 3, "🎞")
        rows += facet_rows("l", l_opts, lambda v: LANG_NAMES[v], 3, "🗣")
        rows += facet_rows("s", s_opts, lambda v: f"S{v:02d}", 4, "📺")
        if active_parts:
            rows.append([InlineKeyboardButton(f"🧹 {tr(lang, 'b_clear')}", callback_data=f"f|x|all|{token}")])

    for mid, title, size in chunk:
        label = f"{file_icon(title)} {human(size)} ┃ {button_name(title, 40)}"
        if group_links and BOT_USERNAME:
            # in a group the file is NOT sent: the button opens the bot, which sends the file in private
            rows.append([InlineKeyboardButton(label, url=f"https://t.me/{BOT_USERNAME}?start=f{mid}")])
        else:
            rows.append([InlineKeyboardButton(label, callback_data=f"get|{mid}")])
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ Prev", callback_data=f"pg|{page - 1}|{token}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"pg|{page + 1}|{token}"))
        rows.append(nav)
    if not group_links:
        rows.append([btn(f"❌ {tr(lang, 'b_close')}", RED, callback_data="close")])
    return text, InlineKeyboardMarkup(rows)


def not_found_text(query: str, lang: str = "en", info: dict = None, suggestions=()) -> str:
    text = (
        f"😕 <b>{tr(lang, 'nf_title')}</b>\n"
        + LINE
        + "\n"
        + quote(f"🔎 <i>{esc(query[:60])}</i>" + (f"\n{info_line(info)}" if info else ""))
        + "\n🔍 <b>Google</b>\n"
        + quote(f"🇬🇧 {NAME_HINT_EN}\n🇮🇳 {NAME_HINT_HI}")
    )
    if suggestions:
        text += "\n💡 <b>Did you mean? • क्या आपका मतलब है?</b>"
    return text + f"\n📝 {tr(lang, 'nf_req')}"


@app.on_message(
    filters.text
    & filters.private
    & ~filters.command(
        [
            "start", "help", "stats", "broadcast", "addchannel", "delchannel", "channels", "index",
            "addadmin", "deladmin", "admins", "setstart", "delstart", "del", "dbset", "sent", "language", "search", "s", "movie", "diag", "addgroup", "delgroup", "groups", "logs", "ban", "unban", "banned", "ping",
            "info", "trending", "popular", "bollywood", "hollywood", "south", "otherwood", "hindiseries",
            "englishseries", "newreleases", "request", "requests", "myplan", "addpremium", "delpremium", "premiums",
            "latest", "random", "watchlist", "history", "myrequests", "topsearch", "emoji",
            "new", "dubbed", "newbollywood", "newsouth", "newindian", "newhollywood", "newseries", "trendmissing", "arpost",
            "aremojis", "emojipack", "dups",
        ]
    )
)
@safe
async def search_handler(client: Client, m: Message):
    await register_user(m.from_user.id)
    await do_search(client, m, m.text[:100])


_pending_query: dict = {}  # user id -> (message, query) waiting while he chooses his language


_flood: dict = {}


def flood_blocked(user_id: int) -> bool:
    """True when the user searches too fast (FLOOD_LIMIT searches in FLOOD_WINDOW seconds)."""
    if FLOOD_LIMIT <= 0 or user_id in ALL_ADMINS or is_premium(user_id):
        return False
    now = time.time()
    if len(_flood) > 5000:
        _flood.clear()
    q = _flood.setdefault(user_id, collections.deque())
    while q and now - q[0] > FLOOD_WINDOW:
        q.popleft()
    if len(q) >= FLOOD_LIMIT:
        return True
    q.append(now)
    return False


async def deliver_results(client: Client, target: Message, user, lang: str, query: str,
                          quote: bool = True, delete_also=(), silent: bool = False):
    """Searches `query` and sends the result page (with the poster when one is found) as a reply to `target`.

    silent=True (plain text in a group): nothing is sent when nothing is found."""
    chat_id = target.chat.id
    token = f"{chat_id}{user.id}{target.id}{int(time.time()) % 1000}"
    # silent = ordinary chat text in a group: no info lookups for those
    info_task = asyncio.create_task(safe_lookup(query)) if (POSTER_ON_SEARCH and not silent) else None
    cache_query(token, query)
    text, kb = await build_page(query, 0, token, lang, chat_id < 0, info_task)
    info = _info_cache.get(token)
    if not silent:
        count_query(query)

    if not text:
        log_movie_request(user, query)
        if silent:
            return None
        spawn(count_miss(query))
        rows = []
        suggestions = await suggest_names(query)
        if suggestions:
            _sug_cache[token] = suggestions
            while len(_sug_cache) > 500:
                _sug_cache.pop(next(iter(_sug_cache)))
            rows += [[btn(f"💡 {n}"[:60], GREEN, callback_data=f"sg|{i}|{token}")] for i, n in enumerate(suggestions)]
        if info:
            rows.append([btn(f"🎬 {tr(lang, 'b_info')}", BLUE, callback_data=f"inf|{token}")])
        rows.append(
            [
                InlineKeyboardButton("🔍 Google", url=google_url(query)),
                btn("❓ Help • मदद", BLUE, callback_data="nh"),
            ]
        )
        rows.append([btn(f"📝 {tr(lang, 'b_request')}", GREEN, callback_data=f"rq|{token}")])
        if SUPPORT_USERNAME:
            rows.append([btn(f"💬 {tr(lang, 'b_support')}", BLUE, url=f"https://t.me/{SUPPORT_USERNAME}")])
        rows.append([btn(f"❌ {tr(lang, 'b_close')}", RED, callback_data="close")])
        reply = await reply_with_poster(
            target, info, not_found_text(query, lang, info, suggestions),
            InlineKeyboardMarkup(rows), quote,
        )
        schedule_delete(reply, *delete_also)
        return reply

    if not silent:
        spawn(hist_add(user.id, query))
    reply = await reply_with_poster(target, info, text, kb, quote)
    schedule_delete(reply, *delete_also)
    return reply


async def do_search(client: Client, m: Message, query: str, silent: bool = False):
    """Searches `query` and replies with the result page (private chat or group).

    silent=True (plain text in a group): nothing is sent when nothing is found."""
    if flood_blocked(m.from_user.id):
        log.info("Flood: ignored a search of %s", m.from_user.id)
        return
    private = m.chat.id > 0
    if private and not await has_chosen_lang(m.from_user.id):  # language first, then the search
        if len(_pending_query) > 2000:
            _pending_query.clear()
        _pending_query[m.from_user.id] = (m, query)
        return await m.reply(lang_pick_text(), reply_markup=lang_keyboard(), quote=True)
    lang = await lang_of(m.from_user)
    if private:  # in a group the join check is done when the file is opened in the bot
        missing = await not_joined(client, m.from_user.id)
        if missing:
            text, kb = await join_view(missing, lang)
            return await m.reply(text, reply_markup=kb, quote=True)
        await confirm_referral(client, m.from_user.id)

    try:
        await client.send_chat_action(m.chat.id, enums.ChatAction.TYPING)
    except Exception:
        pass

    await deliver_results(client, m, m.from_user, lang, query, quote=True, delete_also=(m,), silent=silent)


async def search_from_callback(client: Client, cq: CallbackQuery, query: str):
    """A button (trending list, 'Find in bot') searches the library: the result page is sent as a new message."""
    user = cq.from_user
    lang = await lang_of(user)
    if flood_blocked(user.id):
        return
    if cq.message is None:
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    if cq.message.chat.id > 0:
        missing = await not_joined(client, user.id)
        if missing:
            text, kb = await join_view(missing, lang)
            return await cq.message.reply(text, reply_markup=kb, quote=False)
    await deliver_results(client, cq.message, user, lang, query[:100], quote=False)


@app.on_message(filters.command(["search", "s", "movie"]) & user_place)
@safe
async def search_cmd(client: Client, m: Message):
    """/search KGF - works in private chat and in my groups."""
    if not m.from_user:
        return
    query = m.text.split(None, 1)[1].strip()[:100] if len(m.command) > 1 else ""
    lang = await lang_of(m.from_user)
    if not query:
        return await m.reply(f"🎬 {tr(lang, 'step1')}: <code>/search KGF</code>", quote=True)
    if m.chat.id > 0:
        await register_user(m.from_user.id)
    await do_search(client, m, query)


if GROUP_TEXT_SEARCH:

    @app.on_message(
        filters.text & filters.group & filters.create(_search_group) & ~filters.regex(r"^/"),
        group=2,
    )
    async def group_text_search(client: Client, m: Message):
        user = m.from_user
        if not user or user.is_bot or not (3 <= len(m.text.strip()) <= 100):
            return
        await do_search(client, m, m.text.strip(), silent=True)


