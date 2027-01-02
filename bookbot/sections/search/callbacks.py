# ----------------------------------------------------------------------------
# CALLBACKS
# ----------------------------------------------------------------------------
@app.on_callback_query(filters.regex(r"^recheck$"))
@safe
async def recheck_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    missing = await not_joined(client, cq.from_user.id)
    if missing:
        await cq.answer(tr(lang, "a_notjoined"), show_alert=True)
        text, kb = await join_view(missing, lang)
        await edit(cq.message, text, kb)
        return
    await cq.answer("🎉 " + tr(lang, "a_thanks"))
    await confirm_referral(client, cq.from_user.id)
    if await deliver_pending(client, cq.from_user, cq_chat_id(cq), lang):
        await cq_delete(cq)
        return
    await show_home(client, cq, lang)


async def show_home(client: Client, cq: CallbackQuery, lang: str):
    """Welcome screen. If the start picture is set and the message is plain text (after Help), the
    picture is sent again."""
    pic = await store.get_meta("start_pic", "") or START_PIC
    if cq.message is None or (pic and not cq.message.photo):
        await cq_delete(cq)
        await send_welcome(client, cq_chat_id(cq), cq.from_user, lang)
    else:
        await edit(cq.message, welcome_text(cq.from_user, lang), home_keyboard(lang))


@app.on_callback_query(filters.regex(r"^home$"))
@safe
async def home_cb(client: Client, cq: CallbackQuery):
    await cq.answer()
    await show_home(client, cq, await lang_of(cq.from_user))


@app.on_callback_query(filters.regex(r"^help$"))
@safe
async def help_cb(_, cq: CallbackQuery):
    await cq.answer()  # first answer, so the button never keeps "loading"
    lang = await lang_of(cq.from_user)
    await edit(
        cq.message,
        help_text(is_admin_id(cq.from_user.id), cq.from_user.id in ADMINS, lang),
        back_keyboard(lang),
    )


@app.on_callback_query(filters.regex(r"^about$"))
@safe
async def about_cb(_, cq: CallbackQuery):
    await cq.answer()
    lang = await lang_of(cq.from_user)
    await edit(cq.message, await about_text(lang), back_keyboard(lang))


@app.on_callback_query(filters.regex(r"^noop$"))
async def noop_cb(_, cq: CallbackQuery):
    await cq.answer()


@app.on_callback_query(filters.regex(r"^close$"))
async def close_cb(_, cq: CallbackQuery):
    if not await cq_delete(cq):
        await cq.answer(tr(await lang_of(cq.from_user), "a_closefail"), show_alert=True)
        return
    await cq.answer()


@app.on_callback_query(filters.regex(r"^f\|"))
@safe
async def filter_cb(client: Client, cq: CallbackQuery):
    _, kind, value, token = cq.data.split("|", 3)
    query = _search_cache.get(token)
    if not query:
        return await cq.answer(tr(await lang_of(cq.from_user), "a_expired"), show_alert=True)
    sel = _filter_cache.setdefault(token, {})
    if kind == "x":
        sel.clear()
    elif sel.get(kind) == value:
        sel.pop(kind)  # pressing the selected button again clears it
    else:
        sel[kind] = value
    text, kb = await build_page(query, 0, token, await lang_of(cq.from_user), cq_chat_id(cq) < 0)
    if text:
        await edit(cq.message, text, kb)
    await cq.answer()


@app.on_callback_query(filters.regex(r"^pg\|"))
@safe
async def page_cb(client: Client, cq: CallbackQuery):
    _, page, token = cq.data.split("|", 2)
    query = _search_cache.get(token)
    if not query:
        return await cq.answer(tr(await lang_of(cq.from_user), "a_expired"), show_alert=True)
    text, kb = await build_page(query, int(page), token, await lang_of(cq.from_user), cq_chat_id(cq) < 0)
    if text:
        await edit(cq.message, text, kb)
    await cq.answer()


def file_caption(title: str, size: int, lang: str = "en", autodel: bool = True, extra: str = "") -> str:
    """Caption of a sent file in the premium style:

    📁 file name
    ┃ 🔊 #Hindi #Kannada  /  💾 size · quality   (quote block)
    ❗ Use VLC Player ...
    ┃ ⏳ auto-delete note                          (quote block)
    ┃ ⚡ Powered by AR/Axiom · Join channel        (quote block)
    """
    quality, langs, _ = file_meta(f"{title} {extra or ''}")

    def build(name_len: int, with_save: bool) -> str:
        info = []
        tags = audio_tags(langs)
        if tags:
            info.append(f"🔊 {tags}")
        meta = f"💾 <b>{tr(lang, 'size')}</b> : <b>{human(size)}</b>"
        if quality:
            meta += f"  ┃  🎞 <b>{quality}</b>"
        info.append(meta)
        text = f"{file_icon(title)} <b>{esc(caption_name(title)[:name_len])}</b>\n\n" + quote("\n".join(info))
        if (title or "").lower().endswith(".mkv") or langs & {"dual", "multi"}:
            text += f"\n\n❗ <b>{ptr(lang, 'vlc')}</b>"
        if AUTO_DELETE_SECONDS > 0 and autodel:
            text += "\n\n" + quote(f"⏳ {tr(lang, 'f_autodel', minutes=minutes())}")
        if with_save:
            text += f"\n\n✅ <i>{tr(lang, 'save_now')}</i>"
        text += "\n" + powered_by(lang)
        return text

    text = build(200, True)
    if len(text) > 1024:  # the raw text (with tags) is longer than a caption may be: shorten the name first
        text = build(90, False)
    return text


_pending_file: dict = {}  # user id -> file waiting while he chooses a language / joins the channels


async def send_file(client: Client, user, lang: str, msg_id: int, errors: list = None):
    """Sends one file to the user in private. Returns the sent message or None."""
    row = await store.get_file(msg_id)
    title = (row or {}).get("title") or f"file_{msg_id}"
    size = (row or {}).get("size", 0)
    # premium users can keep their files (no auto-delete)
    autodel = AUTO_DELETE_SECONDS > 0 and not (PREMIUM_NO_AUTODELETE and is_premium(user.id))
    caption = file_caption(title, size, lang, autodel, (row or {}).get("caption") or "")
    kb = file_keyboard(lang, msg_id)
    sent = None

    # 0) optional: small files are re-uploaded with the tag in the REAL file name
    new_name = tagged(title)
    if RENAME_MAX_MB and row and row.get("file_id") and new_name != title and 0 < size <= RENAME_MAX_MB * 1024 * 1024:
        try:
            data = await client.download_media(row["file_id"], in_memory=True)
            data.name = new_name
            sent = await client.send_document(
                user.id, data, file_name=new_name, caption=caption, reply_markup=kb
            )
        except Exception as e:
            log.warning("Could not rename the file while sending (%s), sending it normally", e)
            if errors is not None:
                errors.append(f"rename: {type(e).__name__}: {e}")

    # 1) Send using the file_id saved in the database (works even after a restart)
    if not sent and row and row.get("file_id"):
        try:
            sent = await client.send_cached_media(user.id, row["file_id"], caption=caption, reply_markup=kb)
        except Exception as e:
            log.warning("Could not send via file_id (%s), trying to copy from the channel", e)
            if errors is not None:
                errors.append(f"send_cached_media: {type(e).__name__}: {e}")

    # 2) Fallback: copy from the DB channel
    if not sent:
        try:
            sent = await client.copy_message(user.id, DB_CHANNEL, msg_id, caption=caption, reply_markup=kb)
        except Exception as e:
            log.error("Error while sending file: %s", e)
            if errors is not None:
                errors.append(f"copy_message: {type(e).__name__}: {e}")
            return None

    log_file_sent(user, title, size)
    count_download(user.id)
    spawn(bump_total(user.id))
    if autodel:
        schedule_file_delete(client, sent, user, lang, msg_id, title)
    return sent


async def deliver_pending(client: Client, user, chat_id: int, lang: str) -> bool:
    """A file was asked for with a group button (/start f123): send it now. True if there was one."""
    pending = _pending_query.pop(user.id, None)
    if pending:
        await do_search(client, pending[0], pending[1])
        return True
    msg_id = _pending_file.pop(user.id, None)
    if msg_id is None:
        return False
    if limit_reached(user.id):
        await client.send_message(chat_id, f"⚠️ {tr(lang, 'a_limit', n=FREE_DAILY_LIMIT)}")
        return True
    if not await send_file(client, user, lang, msg_id):
        await client.send_message(chat_id, tr(lang, "a_filefail"))
    return True


@app.on_callback_query(filters.regex(r"^again\|"))
@safe
async def again_cb(client: Client, cq: CallbackQuery):
    """'Request this file again' (under the 'file deleted' notice): sends the same file to the same user."""
    lang = await lang_of(cq.from_user)
    missing = await not_joined(client, cq.from_user.id)
    if missing:
        await cq.answer(tr(lang, "a_joinfirst"), show_alert=True)
        text, kb = await join_view(missing, lang)
        return await client.send_message(cq.from_user.id, text, reply_markup=kb)
    if limit_reached(cq.from_user.id):
        return await cq.answer(tr(lang, "a_limit", n=FREE_DAILY_LIMIT), show_alert=True)
    msg_id = int(cq.data.split("|")[1])
    if not await send_file(client, cq.from_user, lang, msg_id):
        return await cq.answer(tr(lang, "a_filefail"), show_alert=True)
    await cq.answer(f"📥 {tr(lang, 'a_filesent')} ✅")
    await cq_delete(cq)  # the notice is not needed any more


@app.on_callback_query(filters.regex(r"^get\|"))
@safe
async def get_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    missing = await not_joined(client, cq.from_user.id)
    if missing:
        await cq.answer(tr(lang, "a_joinfirst"), show_alert=True)
        text, kb = await join_view(missing, lang)
        try:
            return await client.send_message(cq.from_user.id, text, reply_markup=kb)
        except Exception:
            return  # (group user who never started the bot: the alert above is enough)

    if limit_reached(cq.from_user.id):
        return await cq.answer(tr(lang, "a_limit", n=FREE_DAILY_LIMIT), show_alert=True)

    msg_id = int(cq.data.split("|")[1])
    if not await send_file(client, cq.from_user, lang, msg_id):
        if cq_chat_id(cq) < 0 and BOT_USERNAME:  # pressed in a group, but the bot can't write to him
            return await cq.answer(
                tr(lang, "a_startbot"), show_alert=True, url=f"https://t.me/{BOT_USERNAME}?start=go"
            )
        return await cq.answer(tr(lang, "a_filefail"), show_alert=True)
    await cq.answer(f"📥 {tr(lang, 'a_filesent')} ✅")

