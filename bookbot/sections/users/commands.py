# ----------------------------------------------------------------------------
# USER COMMANDS
# ----------------------------------------------------------------------------
async def open_home(client: Client, chat_id: int, user):
    """After the language is known: force-join screen or the welcome message."""
    lang = await lang_of(user)
    missing = await not_joined(client, user.id)
    if missing:
        text, kb = await join_view(missing, lang)
        return await client.send_message(chat_id, text, reply_markup=kb, link_preview_options=NO_PREVIEW)
    await confirm_referral(client, user.id)
    if await deliver_pending(client, user, chat_id, lang):
        return
    await send_welcome(client, chat_id, user, lang)


@app.on_message(filters.command("start") & user_place)
@safe
async def start_cmd(client: Client, m: Message):
    if m.chat.id > 0:  # private chat only: groups are not saved as bot users / start cards
        referral = re.fullmatch(r"ref(\d{1,15})", m.command[1]) if len(m.command) > 1 else None
        if referral:
            await remember_referrer(m.from_user.id, int(referral.group(1)))
        is_new = await register_user(m.from_user.id)
        wanted = re.fullmatch(r"f(\d{1,12})", m.command[1]) if len(m.command) > 1 else None
        if is_new or not wanted:
            await log_start(client, m.from_user, is_new)
        if wanted:  # he came from a button of a group: remember the file
            if len(_pending_file) > 5000:
                _pending_file.clear()
            _pending_file[m.from_user.id] = int(wanted.group(1))
        query = poster.read_link(m.command[1]) if len(m.command) > 1 else ""
        if query:  # channel post ka button: language / join ke baad yahi search chalegi
            _pending_query[m.from_user.id] = (m, query)
    chosen = await has_chosen_lang(m.from_user.id)
    plain_start = not (m.chat.id > 0 and len(m.command) > 1)  # no file link behind it
    # order: 1) language buttons  2) force-join  3) welcome
    if not chosen or (ASK_LANGUAGE_ON_START and plain_start and m.chat.id > 0):
        return await m.reply(lang_pick_text(), reply_markup=lang_keyboard(), quote=True)
    await open_home(client, m.chat.id, m.from_user)


@app.on_message(filters.command("language") & user_place)
async def language_cmd(_, m: Message):
    await m.reply(lang_pick_text(), reply_markup=lang_keyboard(), quote=True)


@app.on_callback_query(filters.regex(r"^lang$"))
async def lang_open_cb(_, cq: CallbackQuery):
    await edit(cq.message, lang_pick_text(), lang_keyboard())
    await cq.answer()


@app.on_callback_query(filters.regex(r"^lg\|"))
@safe
async def lang_cb(client: Client, cq: CallbackQuery):
    code = cq.data.split("|", 1)[1]
    if code not in LANGS:
        return await cq.answer()
    await set_lang(cq.from_user.id, code)
    await cq.answer(tr(code, "lang_set", lang=LANGS[code][0]))
    await cq_delete(cq)
    pending = _pending_query.pop(cq.from_user.id, None)
    if pending:  # he had typed a movie name before choosing the language
        return await do_search(client, pending[0], pending[1])
    await open_home(client, cq_chat_id(cq), cq.from_user)


@app.on_message(filters.command("help") & user_place)
async def help_cmd(_, m: Message):
    lang = await lang_of(m.from_user)
    await m.reply(
        help_text(is_admin_id(m.from_user.id), m.from_user.id in ADMINS, lang),
        reply_markup=back_keyboard(lang),
        quote=True,
    )


