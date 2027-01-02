# ----------------------------------------------------------------------------
# REQUESTS MANAGER (owners + admins)  and  FILE MANAGER (/del, /dups - owners)
#
#   /requests  -> every requested title with the number of users, 🟢 already in the bot / 🔴 not yet.
#                 Tap a title: remove it, remove it and tell the users, mark it as added and tell the users,
#                 look at the users (remove one request / ban the user). Clean-up of added / banned / all.
#                 The request card in the log group has the same quick buttons.
#   /del       -> search (or ids: /del 12 15 20-30) -> tick the files -> delete (database only or + channel)
#   /dups      -> finds the same file saved twice and ticks the copies for you
# ----------------------------------------------------------------------------
PT["en"].update({
    "rq_declined": "Sorry, your request for <b>{name}</b> was declined. Check the name on Google and request again.",
})
PT["hi"].update({
    "rq_declined": "माफ़ कीजिए, <b>{name}</b> की आपकी रिक्वेस्ट मंज़ूर नहीं हुई। Google पर सही नाम देखकर फिर से रिक्वेस्ट करें।",
})

RQ_PER_PAGE = 8
RQ_SORTS = (("c", "🔥 Most"), ("n", "🆕 New"), ("o", "🕰 Old"), ("a", "🔤 A-Z"))


def rq_hash(q: str) -> str:
    return hashlib.md5((q or "").encode("utf-8")).hexdigest()[:8]


def rq_card_keyboard(query: str):
    """Quick buttons under the request card of the log group."""
    h = rq_hash(norm(to_latin((query or "").strip()[:100])))
    return InlineKeyboardMarkup(
        [
            [
                btn("🗑 Remove", RED, callback_data=f"rk|{h}|s"),
                btn("🔔 Decline + tell", None, callback_data=f"rk|{h}|n"),
            ],
            [btn("✅ Added → tell users", GREEN, callback_data=f"rk|{h}|d")],
            [btn("⏳ Coming soon → tell users", BLUE, callback_data=f"rk|{h}|c")],
        ]
    )


async def rq_groups():
    """([{q, raw, h, users, first, last}], number of requests). The database gives the oldest request first."""
    rows = await store.all_requests()
    groups = {}
    for idx, (uid, q, raw_text) in enumerate(rows):
        g = groups.get(q)
        if g is None:
            g = groups[q] = {"q": q, "raw": raw_text or q, "h": rq_hash(q), "users": [], "first": idx, "last": idx}
        g["users"].append(uid)
        g["last"] = idx
    return list(groups.values()), len(rows)


async def rq_find(h: str):
    groups, _ = await rq_groups()
    return next((g for g in groups if g["h"] == h), None)


def rq_sort(groups: list, sort: str) -> list:
    if sort == "n":
        return sorted(groups, key=lambda g: -g["last"])
    if sort == "o":
        return sorted(groups, key=lambda g: g["first"])
    if sort == "a":
        return sorted(groups, key=lambda g: g["raw"].lower())
    return sorted(groups, key=lambda g: (-len(g["users"]), -g["last"]))  # c = most requested


async def rq_list_view(sort: str = "c", page: int = 0):
    groups, total = await rq_groups()
    users = {u for g in groups for u in g["users"]}
    groups = rq_sort(groups, sort)
    pages = max(math.ceil(len(groups) / RQ_PER_PAGE), 1)
    page = min(max(page, 0), pages - 1)
    chunk = groups[page * RQ_PER_PAGE:(page + 1) * RQ_PER_PAGE]
    flags = await asyncio.gather(*(in_library(g["raw"]) for g in chunk)) if chunk else []
    head = [
        f"📂 <b>Titles</b> : <b>{len(groups)}</b>  ┃  📨 <b>Requests</b> : <b>{total}</b>  ┃  👥 <b>Users</b> : <b>{len(users)}</b>",
        "🟢 already in the bot  ┃  🔴 not in the bot yet",
    ]
    if groups:
        head.append(f"📄 <b>Page</b> : <b>{page + 1}/{pages}</b>")
    text = (
        f"📝 <b>Requests Manager</b>\n{LINE}\n"
        + quote("\n".join(head))
        + ("\n👇 Tap a title to manage it." if chunk else "\n💤 No pending requests.")
    )
    rows = [
        [InlineKeyboardButton(f"{'🟢' if ok else '🔴'} {g['raw'][:30]} ×{len(g['users'])}", callback_data=f"rd|{g['h']}|{sort}|{page}")]
        for g, ok in zip(chunk, flags)
    ]
    rows.append(
        [
            btn(f"{'✅ ' if sort == s else ''}{label}", GREEN if sort == s else None, callback_data=f"rl|{s}|0")
            for s, label in RQ_SORTS
        ]
    )
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️", callback_data=f"rl|{sort}|{page - 1}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("➡️", callback_data=f"rl|{sort}|{page + 1}"))
        rows.append(nav)
    rows.append(
        [
            btn("🧹 Clean", BLUE, callback_data="rc|m"),
            InlineKeyboardButton("🔄 Refresh", callback_data=f"rl|{sort}|{page}"),
            btn("❌ Close", RED, callback_data="close"),
        ]
    )
    return text, InlineKeyboardMarkup(rows)


def rq_mention(uid) -> str:
    return f'<a href="tg://user?id={uid}">{uid}</a>'


async def rq_detail_view(g: dict, sort: str, page: int):
    avail = await in_library(g["raw"])
    users = g["users"]
    lines = [
        f"👥 <b>Requested by</b> : <b>{len(users)}</b> user(s)",
        "🟢 <b>Already in the bot</b>" if avail else "🔴 <b>Not in the bot yet</b>",
        "👤 " + "  ".join(rq_mention(u) for u in users[:6]) + (f"  +{len(users) - 6}" if len(users) > 6 else ""),
    ]
    text = f"📝 <b>{esc(g['raw'])}</b>\n{LINE}\n" + quote("\n".join(lines))
    h, tail = g["h"], f"{sort}|{page}"
    rows = [
        [
            btn("🗑 Remove", RED, callback_data=f"rx|{h}|s|{sort}"),
            btn("🔔 Decline + tell", None, callback_data=f"rx|{h}|n|{sort}"),
        ],
        [btn("✅ Added → tell users", GREEN, callback_data=f"rx|{h}|d|{sort}")],
        [btn("⏳ Coming soon → tell users", BLUE, callback_data=f"rx|{h}|c|{sort}")],
        [
            InlineKeyboardButton("🔎 In the bot?", callback_data=f"ri|{h}|{tail}"),
            InlineKeyboardButton("👥 Users", callback_data=f"rv|{h}|{tail}"),
        ],
        [InlineKeyboardButton("⬅️ Back", callback_data=f"rl|{sort}|{page}")],
    ]
    return text, InlineKeyboardMarkup(rows)


async def rq_users_view(g: dict, sort: str, page: int):
    users = g["users"][:10]
    text = (
        f"👥 <b>Users</b> ┃ {esc(g['raw'])}\n{LINE}\n"
        + quote("\n".join(f"👤 {rq_mention(u)}{' 🚫' if u in BANNED else ''}" for u in users))
        + "\n🗑 removes his request  ┃  🚫 bans him and removes all his requests"
    )
    h = g["h"]
    rows = [
        [
            InlineKeyboardButton(f"🗑 {u}", callback_data=f"ru|{h}|{u}|r|{sort}"),
            btn(f"🚫 {u}", RED, callback_data=f"ru|{h}|{u}|b|{sort}"),
        ]
        for u in users
    ]
    rows.append([InlineKeyboardButton("⬅️ Back", callback_data=f"rd|{h}|{sort}|{page}")])
    return text, InlineKeyboardMarkup(rows)


async def rq_tell(g: dict, mode: str, mid: int = 0, title: str = ""):
    """Tells every user of a request: mode 'n' = declined, 'd' = added (with a button that sends the file)."""
    for uid in g["users"]:
        lang = await lang_of_id(uid)
        if mode == "d":
            text = (
                f"🎉 <b>{tr(lang, 'req_done')}</b>\n{LINE}\n"
                + quote(f"🎬 <i>{esc(g['raw'])}</i>\n{file_icon(title)} {esc(tagged(title)[:150])}")
                + "\n"
                + powered_by(lang)
            )
            kb = InlineKeyboardMarkup([[btn(f"📥 {tr(lang, 'b_getfile')}", GREEN, callback_data=f"get|{mid}")]])
        elif mode == "c":
            text, kb = "⏳ " + tr(lang, "req_soon", name=esc(g["raw"])), None
        else:
            text, kb = f"❌ {ptr(lang, 'rq_declined', name=esc(g['raw']))}", None
        for attempt in (1, 2):
            try:
                await app.send_message(uid, text, reply_markup=kb, link_preview_options=NO_PREVIEW)
                break
            except FloodWait as e:
                await asyncio.sleep(e.value + 1)
            except Exception as e:
                log.info("Could not tell %s about the request (%s)", uid, e)
                break
        await asyncio.sleep(0.1)


async def rq_apply(g: dict, mode: str) -> str:
    """Removes the request of every user of this title. mode: s = silent, n = tell the users 'declined',
    d = tell the users 'added'. Returns an error text ('' = done)."""
    mid, title = 0, ""
    if mode == "d":
        found, _ = await run_search(g["raw"])
        if not found:
            return "🔴 This title is not in the bot yet."
        mid, title = found[0][0], found[0][1]
    if mode != "c":  # coming soon: request pending rehti hai
        await store.delete_requests([(u, g["q"]) for u in g["users"]])
    if mode in ("n", "d", "c"):
        spawn(rq_tell(g, mode, mid, title))
    return ""


async def rq_clean_view():
    groups, total = await rq_groups()
    flags = await asyncio.gather(*(in_library(g["raw"]) for g in groups[:300]))
    added = sum(1 for ok in flags if ok)
    banned = sum(1 for g in groups for u in g["users"] if u in BANNED)
    text = (
        f"🧹 <b>Clean Requests</b>\n{LINE}\n"
        + quote(
            f"🟢 <b>Titles already in the bot</b> : <b>{added}</b>\n"
            f"🚫 <b>Requests of banned users</b> : <b>{banned}</b>\n"
            f"📨 <b>All requests</b> : <b>{total}</b>"
        )
    )
    rows = [
        [btn("🟢 Remove added", GREEN, callback_data="rc|a"), InlineKeyboardButton("🔔 + tell users", callback_data="rc|at")],
        [btn("🚫 Remove banned users' requests", None, callback_data="rc|b")],
        [btn("🗑 Clear ALL requests", RED, callback_data="rc|x")],
        [InlineKeyboardButton("⬅️ Back", callback_data="rl|c|0")],
    ]
    return text, InlineKeyboardMarkup(rows)


@app.on_message(filters.command("requests") & admin_place & admin_filter)
@safe
async def requests_cmd(client: Client, m: Message):
    text, kb = await rq_list_view("c", 0)
    await m.reply(text, reply_markup=kb, quote=True)


@app.on_callback_query(filters.regex(r"^(rl|rd|rx|ru|rv|ri|rc)\|"))
@safe
async def rq_cb(client: Client, cq: CallbackQuery):
    if cq.from_user.id not in ALL_ADMINS:
        return await cq.answer("Admins only", show_alert=True)
    p = cq.data.split("|")
    act = p[0]

    async def show_list(sort="c", page=0, toast=""):
        await cq.answer(toast)
        text, kb = await rq_list_view(sort, page)
        await edit(cq.message, text, kb)

    if act == "rl":
        return await show_list(p[1], int(p[2]))

    if act == "rc":
        kind = p[1]
        if kind == "m":
            await cq.answer()
            text, kb = await rq_clean_view()
            return await edit(cq.message, text, kb)
        groups, _ = await rq_groups()
        if kind == "x":
            kb = InlineKeyboardMarkup(
                [[btn("🗑 Yes, clear all", RED, callback_data="rc|xy"), InlineKeyboardButton("« Cancel", callback_data="rc|m")]]
            )
            await cq.answer()
            return await edit(cq.message, f"🗑 <b>Clear ALL {sum(len(g['users']) for g in groups)} requests?</b>\n{LINE}\nThis can't be undone.", kb)
        if kind == "xy":
            await store.delete_requests([(u, g["q"]) for g in groups for u in g["users"]])
            return await show_list(toast="🗑 All requests removed")
        if kind in ("a", "at"):
            flags = await asyncio.gather(*(in_library(g["raw"]) for g in groups))
            done = [g for g, ok in zip(groups, flags) if ok]
            for g in done:
                await rq_apply(g, "d" if kind == "at" else "s")
            return await show_list(toast=f"🟢 {len(done)} title(s) removed")
        if kind == "b":
            pairs = [(u, g["q"]) for g in groups for u in g["users"] if u in BANNED]
            await store.delete_requests(pairs)
            return await show_list(toast=f"🚫 {len(pairs)} request(s) removed")
        return await cq.answer()

    g = await rq_find(p[1])
    if g is None:
        return await show_list(toast="Already removed")

    if act == "rd":
        await cq.answer()
        text, kb = await rq_detail_view(g, p[2], int(p[3]))
        return await edit(cq.message, text, kb)

    if act == "rx":
        mode, sort = p[2], p[3]
        error = await rq_apply(g, mode)
        if error:
            return await cq.answer(error, show_alert=True)
        if mode == "c":
            return await show_list(sort, 0, "⏳ Users told")
        return await show_list(sort, 0, "🗑 Removed" + ("" if mode == "s" else " • users told"))

    if act == "rv":
        await cq.answer()
        text, kb = await rq_users_view(g, p[2], int(p[3]))
        return await edit(cq.message, text, kb)

    if act == "ri":
        found, _ = await run_search(g["raw"])
        names = ", ".join(f[1][:28] for f in found[:3])
        return await cq.answer(
            (f"🟢 {len(found)} file(s): {names}" if found else "🔴 Not in the bot yet")[:200], show_alert=True
        )

    if act == "ru":
        uid, what, sort = int(p[2]), p[3], p[4]
        if what == "b":
            BANNED.add(uid)
            await save_banned()
            groups, _ = await rq_groups()
            await store.delete_requests([(uid, x["q"]) for x in groups if uid in x["users"]])
            toast = f"🚫 {uid} banned"
        else:
            await store.delete_requests([(uid, g["q"])])
            toast = "🗑 Removed"
        g = await rq_find(p[1])
        if g is None:
            return await show_list(sort, 0, toast)
        await cq.answer(toast)
        text, kb = await rq_users_view(g, sort, 0)
        return await edit(cq.message, text, kb)


@app.on_callback_query(filters.regex(r"^rk\|[0-9a-f]{8}\|[sndc]$"))
@safe
async def rk_cb(client: Client, cq: CallbackQuery):
    """Quick buttons under the request card of the log group."""
    if cq.from_user.id not in ALL_ADMINS:
        return await cq.answer("Admins only", show_alert=True)
    _, h, mode = cq.data.split("|")
    g = await rq_find(h)
    done = {"s": "Removed", "n": "Declined, user told", "d": "Added, user told", "c": "Coming soon, user told"}[mode]
    if g is not None:
        error = await rq_apply(g, mode)
        if error:
            return await cq.answer(error, show_alert=True)
    else:
        done = "Already handled"
    await cq.answer("✅ " + done)
    if mode == "c" and g is not None:
        return
    try:
        await cq.message.edit_reply_markup(
            InlineKeyboardMarkup([[InlineKeyboardButton(f"✅ {done} • {cq.from_user.first_name or cq.from_user.id}"[:60], callback_data="noop")]])
        )
    except Exception:
        pass


# ---------------------------------------------------------------- FILE MANAGER
FM_PER_PAGE = 8
_FM: dict = {}  # session token -> {"admin", "rows", "sel", "title"}


def fm_new(admin_id: int, rows: list, title: str, preselect=()) -> str:
    tok = hashlib.md5(f"{time.time()}{admin_id}{len(_FM)}".encode()).hexdigest()[:6]
    _FM[tok] = {"admin": admin_id, "rows": list(rows), "sel": set(preselect), "title": title}
    while len(_FM) > 40:
        _FM.pop(next(iter(_FM)))
    return tok


def fm_view(tok: str, page: int):
    s = _FM[tok]
    rows, sel = s["rows"], s["sel"]
    pages = max(math.ceil(len(rows) / FM_PER_PAGE), 1)
    page = min(max(page, 0), pages - 1)
    chunk = rows[page * FM_PER_PAGE:(page + 1) * FM_PER_PAGE]
    size = sum(r[2] for r in rows if r[0] in sel)
    text = (
        f"🗑 <b>{esc(s['title'])}</b>\n{LINE}\n"
        + quote(
            f"📂 <b>Files</b> : <b>{len(rows)}</b>  ┃  📄 <b>Page</b> : <b>{page + 1}/{pages}</b>\n"
            f"☑️ <b>Selected</b> : <b>{len(sel)}</b> ({human(size)})"
        )
        + "\n👇 Tap a file to tick / untick it."
    )
    kb = [
        [
            InlineKeyboardButton(
                f"{'☑️' if mid in sel else '⬜'} {human(sz)} ┃ {button_name(title, 34)}",
                callback_data=f"fm|{tok}|t|{mid}|{page}",
            )
        ]
        for mid, title, sz in chunk
    ]
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️", callback_data=f"fm|{tok}|p|0|{page - 1}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("➡️", callback_data=f"fm|{tok}|p|0|{page + 1}"))
        kb.append(nav)
    kb.append(
        [
            InlineKeyboardButton("☑️ Page", callback_data=f"fm|{tok}|sp|0|{page}"),
            InlineKeyboardButton("☑️ All", callback_data=f"fm|{tok}|sa|0|{page}"),
            InlineKeyboardButton("⬜ None", callback_data=f"fm|{tok}|sc|0|{page}"),
        ]
    )
    kb.append(
        [
            InlineKeyboardButton("👁 Preview", callback_data=f"fm|{tok}|pv|0|{page}"),
            btn(f"🗑 Delete ({len(sel)})", RED, callback_data=f"fm|{tok}|go|0|{page}"),
        ]
    )
    kb.append([btn("❌ Close", RED, callback_data=f"fm|{tok}|x|0|{page}")])
    return text, InlineKeyboardMarkup(kb)


def fm_confirm_view(tok: str, page: int):
    s = _FM[tok]
    chosen = [r for r in s["rows"] if r[0] in s["sel"]]
    size = sum(r[2] for r in chosen)
    names = "\n".join(f"{file_icon(t)} {esc(button_name(t, 46))}" for _, t, _ in chosen[:6])
    if len(chosen) > 6:
        names += f"\n… +{len(chosen) - 6} more"
    text = (
        f"🗑 <b>Delete {len(chosen)} file(s)?</b> ({human(size)})\n{LINE}\n"
        + quote(names or "nothing selected")
        + "\n<b>DB Only</b> = removed from search, the file stays in the channel (it comes back with /index full).\n"
        "<b>DB + Channel</b> = also deleted from the DB channel."
    )
    kb = InlineKeyboardMarkup(
        [
            [
                btn("🗄 DB Only", RED, callback_data=f"fm|{tok}|d1|0|{page}"),
                btn("🗑 DB + Channel", RED, callback_data=f"fm|{tok}|d2|0|{page}"),
            ],
            [InlineKeyboardButton("« Back", callback_data=f"fm|{tok}|p|0|{page}")],
        ]
    )
    return text, kb


async def fm_delete(client: Client, ids: list, channel: bool) -> dict:
    out = {"db": 0, "ch": 0, "ch_fail": 0, "error": ""}
    for mid in ids:
        if await store.delete_file(mid):
            out["db"] += 1
        if mid in _latest_ids:
            _latest_ids.remove(mid)
    _TY_AVAIL.clear()
    if channel:
        for i in range(0, len(ids), 100):
            part = ids[i:i + 100]
            try:
                deleted = await client.delete_messages(DB_CHANNEL, part)
                out["ch"] += deleted if isinstance(deleted, int) else len(part)
            except Exception as e:
                out["ch_fail"] += len(part)
                out["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    return out


def fm_parse_ids(arg: str):
    """'12 15 20-30' -> [12, 15, 20 ... 30]. None when the text is not made of ids."""
    ids = []
    for tok in re.split(r"[\s,]+", arg.strip()):
        if not tok:
            continue
        m = re.fullmatch(r"#?(\d+)(?:-(\d+))?", tok)
        if not m:
            return None
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if b < a or b - a > 500:
            return None
        ids.extend(range(a, b + 1))
    return ids[:1000] if ids else None


async def fm_rows_for_ids(ids: list) -> list:
    rows = []
    for mid in ids:
        row = await store.get_file(mid)
        if row:
            rows.append((mid, row.get("title") or f"file_{mid}", row.get("size", 0)))
    return rows


async def fm_all_files(limit: int = 6000) -> list:
    """Every file we can reach: one query per letter / digit, the results are joined."""
    seen = {}
    for ch in "etaoinsrhldcumfpgwybvkxjqz0123456789":
        for r in await store.find_any([ch], limit=1000):
            seen.setdefault(r[0], r)
        if len(seen) >= limit:
            break
    return list(seen.values())


async def fm_find_dups():
    """(rows, the copies to delete, files looked at). A copy = the same name and the same size; the oldest is kept."""
    files = await fm_all_files()
    groups = {}
    for mid, title, size in files:
        key = (file_key(title), size)
        if size and key[0]:
            groups.setdefault(key, []).append((mid, title, size))
    rows, delete = [], set()
    for key in sorted(groups):
        items = sorted(groups[key])
        if len(items) > 1:
            rows.extend(items)
            delete.update(r[0] for r in items[1:])
    return rows, delete, len(files)


def fm_menu_view():
    text = (
        "🗑 <b>File Manager</b>\n" + LINE + "\n"
        + quote(
            "<code>/del KGF</code> - search, tick the files, delete\n"
            "<code>/del 1234</code> or <code>/del 12 15 20-30</code> - by message id\n"
            "<code>/dups</code> - the same file saved twice"
        )
    )
    kb = InlineKeyboardMarkup(
        [
            [btn("🧹 Find duplicates", GREEN, callback_data="fmx|dups"), InlineKeyboardButton("🕐 Last added", callback_data="fmx|last")],
            [btn("❌ Close", RED, callback_data="close")],
        ]
    )
    return text, kb


@app.on_message(filters.command("del") & admin_place & owner_filter)
@safe
async def del_cmd(client: Client, m: Message):
    arg = m.text.split(None, 1)[1].strip() if len(m.command) > 1 else ""
    if not arg:
        text, kb = fm_menu_view()
        return await m.reply(text, reply_markup=kb, quote=True)
    ids = fm_parse_ids(arg)
    if ids is not None:
        rows, title = await fm_rows_for_ids(ids), "Delete files by id"
    else:
        rows, title = list(await store.find(norm(arg).split())), f"Delete: {arg[:40]}"
    if not rows:
        return await m.reply("ℹ️ No file found. Try a shorter name or another id.", quote=True)
    tok = fm_new(m.from_user.id, rows, title)
    text, kb = fm_view(tok, 0)
    await m.reply(text, reply_markup=kb, quote=True)


@app.on_message(filters.command("dups") & admin_place & owner_filter)
@safe
async def dups_cmd(client: Client, m: Message):
    wait = await m.reply("⏳ Looking for duplicate files...", quote=True)
    rows, delete, looked = await fm_find_dups()
    if not rows:
        return await wait.edit_text(f"✅ <b>No duplicates</b> found in {looked} files.")
    tok = fm_new(m.from_user.id, rows, "Duplicate files", delete)
    text, kb = fm_view(tok, 0)
    await wait.edit_text(text + f"\n🔎 Looked at <b>{looked}</b> files. The copies are ticked, the oldest of each is kept.", reply_markup=kb)


@app.on_callback_query(filters.regex(r"^fmx\|(dups|last)$"))
@safe
async def fmx_cb(client: Client, cq: CallbackQuery):
    if cq.from_user.id not in ADMINS:
        return await cq.answer("Only the owner can do this.", show_alert=True)
    kind = cq.data.split("|")[1]
    await cq.answer()
    if kind == "last":
        rows = await fm_rows_for_ids(list(_latest_ids)[:30])
        if not rows:
            return await edit(cq.message, "ℹ️ No file was added since the bot started its list.", None)
        tok = fm_new(cq.from_user.id, rows, "Last added files")
    else:
        await edit(cq.message, "⏳ Looking for duplicate files...", None)
        rows, delete, looked = await fm_find_dups()
        if not rows:
            return await edit(cq.message, f"✅ <b>No duplicates</b> found in {looked} files.", None)
        tok = fm_new(cq.from_user.id, rows, "Duplicate files", delete)
    text, kb = fm_view(tok, 0)
    await edit(cq.message, text, kb)


@app.on_callback_query(filters.regex(r"^fm\|[0-9a-f]{6}\|[a-z0-9]{1,2}\|\d+\|\d+$"))
@safe
async def fm_cb(client: Client, cq: CallbackQuery):
    if cq.from_user.id not in ADMINS:
        return await cq.answer("Only the owner can do this.", show_alert=True)
    _, tok, act, arg, page = cq.data.split("|")
    page = int(page)
    s = _FM.get(tok)
    if s is None or s["admin"] != cq.from_user.id:
        return await cq.answer("This list expired. Send /del again.", show_alert=True)
    rows, sel = s["rows"], s["sel"]

    async def show(toast=""):
        await cq.answer(toast)
        text, kb = fm_view(tok, page)
        await edit(cq.message, text, kb)

    if act == "t":
        mid = int(arg)
        sel.symmetric_difference_update({mid})
        return await show()
    if act == "p":
        return await show()
    if act == "sp":
        sel.update(r[0] for r in rows[page * FM_PER_PAGE:(page + 1) * FM_PER_PAGE])
        return await show()
    if act == "sa":
        sel.update(r[0] for r in rows)
        return await show(f"☑️ {len(sel)}")
    if act == "sc":
        sel.clear()
        return await show()
    if act == "x":
        _FM.pop(tok, None)
        await cq.answer()
        return await cq_delete(cq)
    if act == "pv":
        pick = next((r for r in rows if r[0] in sel), None) or (rows[page * FM_PER_PAGE] if rows else None)
        row = await store.get_file(pick[0]) if pick else None
        if not row or not row.get("file_id"):
            return await cq.answer("Nothing to preview", show_alert=True)
        await cq.answer("👁")
        sent = await client.send_cached_media(
            cq.from_user.id, row["file_id"], caption=f"👁 <b>Preview</b> ┃ <code>{pick[0]}</code>\n{esc(pick[1][:200])}"
        )
        return schedule_delete(sent)
    if act == "go":
        if not sel:
            return await cq.answer("Tick some files first", show_alert=True)
        await cq.answer()
        text, kb = fm_confirm_view(tok, page)
        return await edit(cq.message, text, kb)
    if act in ("d1", "d2"):
        ids = [r[0] for r in rows if r[0] in sel]
        if not ids:
            return await cq.answer("Tick some files first", show_alert=True)
        await cq.answer("🗑")
        out = await fm_delete(client, ids, channel=act == "d2")
        _FM.pop(tok, None)
        lines = [f"🗄 <b>Removed from the database</b> : <b>{out['db']}</b>"]
        if act == "d2":
            lines.append(f"🗑 <b>Deleted from the channel</b> : <b>{out['ch']}</b>")
            if out["ch_fail"]:
                lines.append(f"⚠️ <b>Could not delete from the channel</b> : <b>{out['ch_fail']}</b> ({esc(out['error'])})")
        return await edit(cq.message, f"✅ <b>Done</b>\n{LINE}\n" + quote("\n".join(lines)), None)
    await cq.answer()


