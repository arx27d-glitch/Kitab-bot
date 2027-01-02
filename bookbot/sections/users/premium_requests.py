# ----------------------------------------------------------------------------
# GATE: private chat = language first, then the force-join check (used by the new commands)
# ----------------------------------------------------------------------------
async def gate(client: Client, m: Message, user) -> bool:
    """True when the user may continue. Otherwise the language / join screen was already sent."""
    if m.chat.id < 0:
        return True
    if not await has_chosen_lang(user.id):
        await m.reply(lang_pick_text(), reply_markup=lang_keyboard(), quote=True)
        return False
    missing = await not_joined(client, user.id)
    if missing:
        text, kb = await join_view(missing, await lang_of(user))
        await m.reply(text, reply_markup=kb, quote=True)
        return False
    await register_user(user.id)
    return True


# ----------------------------------------------------------------------------
# PREMIUM COMMANDS
# ----------------------------------------------------------------------------
def fmt_date(ts: float) -> str:
    return datetime.fromtimestamp(ts, IST).strftime("%d %b %Y")


def perk_lines() -> str:
    lines = []
    if FREE_DAILY_LIMIT > 0:
        lines.append(f"👑 Unlimited downloads (free users: {FREE_DAILY_LIMIT} per day)")
    if PREMIUM_NO_AUTODELETE and AUTO_DELETE_SECONDS > 0:
        lines.append("👑 Your files are never auto-deleted")
    if PREMIUM_SKIP_JOIN:
        lines.append("👑 No need to join the channels")
    if FLOOD_LIMIT > 0:
        lines.append("👑 No search speed limit")
    lines.append("👑 Priority support")
    return "\n".join(lines)


async def premium_args(client: Client, m: Message):
    """(user id, days) from: reply + days | user id or @username + days. Days default to 30."""
    args = m.command[1:]
    r = m.reply_to_message
    uid = target_from_card(r)
    if not uid and r and r.from_user and not getattr(r.from_user, "is_self", False):
        uid = r.from_user.id
    if uid:
        days_arg = args[0] if args else ""
    else:
        days_arg = args[1] if len(args) > 1 else ""
        if args:
            arg = args[0].lstrip("@")
            if re.fullmatch(r"\d{5,15}", arg):
                uid = int(arg)
            else:
                try:
                    uid = (await client.get_users(arg)).id
                except Exception:
                    uid = 0
    days = int(days_arg) if days_arg.isdigit() else 30
    return uid, max(1, min(days, 3650))


@app.on_message(filters.command("addpremium") & admin_place & admin_filter)
@safe
async def addpremium_cmd(client: Client, m: Message):
    uid, days = await premium_args(client, m)
    if not uid:
        return await m.reply(
            "💎 <b>Add Premium</b>\n"
            + LINE
            + "\n<code>/addpremium 123456789 30</code> - 30 days\n"
            "<code>/addpremium @username 7</code> - 7 days\n"
            "or <b>reply</b> to the user's message / card with <code>/addpremium 30</code>\n"
            "Days are optional (default 30). Giving it again adds more days.\n"
            + LINE,
            quote=True,
        )
    await m.reply(await give_premium(client, uid, days, m.from_user), quote=True)


async def give_premium(client: Client, uid: int, days: int, by) -> str:
    PREMIUM[uid] = max(PREMIUM.get(uid, 0), time.time()) + days * 86400
    await save_premium()
    until = fmt_date(PREMIUM[uid])
    told = "✅ user was told"
    try:
        lang = await lang_of_id(uid)
        await client.send_message(
            uid,
            f"💎 <b>{tr(lang, 'plan_prem')}</b> ✅\n{LINE}\n"
            + quote(f"📅 <b>{tr(lang, 'plan_exp')}</b> : <b>{until}</b>\n\n{perk_lines()}")
            + "\n/myplan",
        )
    except Exception:
        told = "⚠️ could not message the user (he must press /start first)"
    group_text(
        AUTO_GROUP,
        f"💎 <b>Premium Added</b>\n{LINE}\n"
        + quote(
            f"🆔 <b>ID</b> : <code>{uid}</code>\n📅 <b>Until</b> : {until}\n"
            f"👑 <b>By</b> : {by.mention}\n🕒 <b>Time</b> : {now_ist()}"
        ),
    )
    return (
        f"💎 <b>Premium Added</b>\n{LINE}\n"
        + quote(f"🆔 <b>ID</b> : <code>{uid}</code>\n📅 <b>Until</b> : <b>{until}</b> (+{days} days)\n{told}")
    )


@app.on_message(filters.command("delpremium") & admin_place & admin_filter)
@safe
async def delpremium_cmd(client: Client, m: Message):
    uid = await ban_target(client, m)
    if not uid or uid not in PREMIUM:
        return await m.reply("Usage: <code>/delpremium 123456789</code> (the user must be premium)", quote=True)
    PREMIUM.pop(uid, None)
    await save_premium()
    await m.reply(f"❌ <b>Premium Removed</b>\n{LINE}\n🆔 ID: <code>{uid}</code>", quote=True)


@app.on_message(filters.command("premiums") & admin_place & admin_filter)
async def premiums_cmd(_, m: Message):
    now = time.time()
    rows = [
        f"💎 <code>{u}</code> ┃ until {fmt_date(t)} ({int((t - now) // 86400)}d)"
        for u, t in sorted(PREMIUM.items(), key=lambda kv: kv[1])
        if t > now
    ]
    await m.reply(
        f"💎 <b>Premium Users</b> ({len(rows)})\n{LINE}\n" + quote("\n".join(rows[:60]) or "none"),
        quote=True,
    )


def plan_view(user, lang: str, with_home: bool = False, total: int = None):
    """(text, keyboard) of 'My Plan' (the /myplan command and the 💎 button on the home screen)."""
    admin = user.id in ALL_ADMINS
    prem = is_premium(user.id)
    used = downloads_today(user.id)
    if admin:
        plan = f"👑 {tr(lang, 'plan_admin')}"
    elif prem:
        plan = f"💎 {tr(lang, 'plan_prem')}"
    else:
        plan = f"🆓 {tr(lang, 'plan_free')}"
    unlimited = admin or prem or FREE_DAILY_LIMIT <= 0
    today = f"{used} / {tr(lang, 'plan_unl')}" if unlimited else f"{used} / {FREE_DAILY_LIMIT}"
    body = f"👤 <b>{tr(lang, 'plan_type')}</b> : <b>{plan}</b>\n"
    if prem and not admin:
        days = max(int((PREMIUM[user.id] - time.time()) // 86400), 0)
        body += f"📅 <b>{tr(lang, 'plan_exp')}</b> : <b>{fmt_date(PREMIUM[user.id])}</b> ({tr(lang, 'plan_days', d=days)})\n"
    body += f"📥 <b>{tr(lang, 'plan_today')}</b> : <b>{today}</b>"
    if total is not None:
        body += f"\n📦 <b>{ptr(lang, 'total_dl')}</b> : <b>{total}</b>"
    if lang in LANGS:
        body += f"\n🌐 <b>{ptr(lang, 'lang_lbl')}</b> : {LANGS[lang][1]} {LANGS[lang][0]}"
    text = f"💎 <b>{tr(lang, 'plan_title')}</b>\n{LINE}\n" + quote(body)
    if not prem and not admin:
        text += f"\n✨ <b>{tr(lang, 'plan_perks')}</b>\n" + quote(perk_lines())
    rows = []
    if not prem and not admin and OWNER_USERNAME:
        rows.append([btn(f"👑 {tr(lang, 'b_buy')}", GREEN, url=f"https://t.me/{OWNER_USERNAME}")])
    if with_home:
        rows.append([InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")])
    return text, (InlineKeyboardMarkup(rows) if rows else None)


@app.on_message(filters.command("myplan") & user_place)
@safe
async def myplan_cmd(client: Client, m: Message):
    if not m.from_user:
        return
    user = m.from_user
    lang = await lang_of(user)
    if m.chat.id > 0:
        await register_user(user.id)
    text, kb = plan_view(user, lang, total=await total_downloads(user.id))
    await m.reply(text, reply_markup=kb, quote=True)


@app.on_callback_query(filters.regex(r"^plan$"))
@safe
async def plan_cb(client: Client, cq: CallbackQuery):
    await cq.answer()
    lang = await lang_of(cq.from_user)
    text, kb = plan_view(cq.from_user, lang, with_home=True, total=await total_downloads(cq.from_user.id))
    await edit(cq.message, text, kb)


# ----------------------------------------------------------------------------
# MOVIE REQUESTS: /request name (or the Request button when nothing was found).
# When a matching file is added later, the user gets a message (see notify_requesters).
# ----------------------------------------------------------------------------
REQ_TEXT = {"ok": "req_sent", "dup": "req_dup", "limit": "req_limit", "exists": "req_exists", "bad": "req_bad"}


async def do_request(user, query: str) -> str:
    """Saves a request. Returns 'ok', 'dup', 'limit', 'exists' (already in the library) or 'bad'."""
    query = (query or "").strip()[:100]
    q = norm(to_latin(query))
    if len(q) < 2:
        return "bad"
    found = await store.find(q.split())
    want = moviedb.title_key(query)
    if found and (not want or any(moviedb.title_key(t) == want for _, t, _ in found)):
        return "exists"
    status = await store.add_request(user.id, q, query, REQUEST_LIMIT)
    if status == "ok":
        log_movie_request(user, query, explicit=True)
    return status


@app.on_message(filters.command("request") & user_place)
@safe
async def request_cmd(client: Client, m: Message):
    if not m.from_user or not await gate(client, m, m.from_user):
        return
    lang = await lang_of(m.from_user)
    query = m.text.split(None, 1)[1].strip() if len(m.command) > 1 else ""
    if not query:
        return await m.reply(tr(lang, "req_usage"), quote=True)
    status = await do_request(m.from_user, query)
    reply = await m.reply(f"📝 {tr(lang, REQ_TEXT[status], n=REQUEST_LIMIT)}", quote=True)
    schedule_delete(reply, m)


@app.on_callback_query(filters.regex(r"^rq\|"))
@safe
async def request_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    query = _search_cache.get(cq.data.split("|", 1)[1])
    if not query:
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    status = await do_request(cq.from_user, query)
    await cq.answer(f"{tr(lang, REQ_TEXT[status], n=REQUEST_LIMIT)}", show_alert=True)


