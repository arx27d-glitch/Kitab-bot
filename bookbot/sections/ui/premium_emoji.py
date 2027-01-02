# ----------------------------------------------------------------------------
# PREMIUM EMOJI (Telegram custom emoji) in every message and on every button
#
# Telegram rule (Bot API 9.4): a bot may use custom emoji in the messages it sends directly to private chats,
# groups and supergroups when the OWNER of the bot has Telegram Premium. Not in channels.
#
# How it works here (everything is inside bot.py):
#   * BUILTIN_PREMIUM_EMOJI below = ready custom emoji ids (dark / light theme friendly icon packs), so premium
#     emoji work from the first start without any setup
#   * at the first start the bot also loads DEFAULT_EMOJI_PACKS from Telegram and fills every emoji that the
#     built-in list does not have (saved in the database, /emoji reload loads them again)
#   * every outgoing HTML text gets custom-emoji entities automatically (the normal emoji stays as fallback)
#   * the first emoji of every button text becomes the button icon (icon_custom_emoji_id)
#   * mode auto = premium emoji unless we know that the owner has NO Premium; /emoji mode on|off|auto
#   * if Telegram ever rejects a message because of the custom emoji, it is sent again with normal emoji,
#     and after 3 such cases the premium emoji switch themselves off (admins are told)
#   * /emoji test sends a test message and tells you if Telegram really showed the premium emoji
# ----------------------------------------------------------------------------
def _bare(emoji: str) -> str:
    """Emoji without the variation selector (❤️ and ❤ are the same key)."""
    return (emoji or "").replace("\ufe0f", "")


# <<BUILTIN: custom emoji ids of the public pack 'tgiosicons' (Telegram iOS icons, they take the colour of the
# theme, so they look good in dark mode) + 🔥 from 'RestrictedEmoji' + 🚀 from 'AdaptiveStatus'
_BUILTIN_PAIRS = [
    ("📁", "6037475557082403885"), ("📂", "6039630677182254664"), ("📄", "6034969813032374911"),
    ("🗑", "6039522349517115015"), ("📥", "6041730074376410123"), ("📤", "6039573425268201570"),
    ("📢", "6021418126061605425"), ("📣", "6039450962865688331"), ("🔊", "6039454987250044861"),
    ("🔔", "6039486778597970865"), ("🎞", "5944777041709633960"), ("❤️", "6037533152593842454"),
    ("📖", "6037286673010660132"), ("🔎", "6032850693348399258"), ("🔍", "6032850693348399258"),
    ("🔒", "6037249452824072506"), ("👤", "6032994772321309200"), ("👥", "6032609071373226027"),
    ("💬", "6030784887093464891"), ("💡", "5891120964468480450"), ("💤", "5983401171501454028"),
    ("⚡", "5884428842780594914"), ("🔄", "5769248574499983619"), ("✨", "5778226250149532337"),
    ("📦", "5778672437122045013"), ("🆕", "5895669571058142797"), ("👑", "5805553606635559688"),
    ("⭐", "6028338546736107668"), ("🎁", "5773677501825945508"), ("🎭", "6032625495328165724"),
    ("🗣", "6032653721853234759"), ("🎯", "6032949275732742941"), ("🏠", "6042137469204303531"),
    ("📺", "6039391078136681499"), ("📈", "5938539885907415367"), ("📊", "5936143551854285132"),
    ("🌐", "5776233299424843260"), ("💎", "5776023601941582822"), ("📅", "5890937706803894250"),
    ("🚫", "5938215362473496448"), ("🔗", "6028171274939797252"), ("➕", "6032924188828767321"),
    ("ℹ️", "6028435952299413210"), ("❗", "6030563507299160824"), ("▶️", "5773626993010546707"),
    ("⬅️", "5960671702059848143"), ("➡️", "5895383238473421210"), ("📎", "6039451237743595514"),
    ("🖼", "6030466823290360017"), ("🤖", "6030400221232501136"), ("🥇", "6037428784888549034"),
    ("🎉", "6041731551845159060"), ("👋", "6041921818896372382"), ("✅", "5774022692642492953"),
    ("❌", "6030757850274336631"), ("⚙️", "5904258298764334001"), ("🗂", "5766994197705921104"),
    ("🎛", "5776424837786374634"), ("📝", "5920046907782074235"), ("🔁", "6030657343744644592"),
    ("🎥", "5886579539064132088"), ("1️⃣", "5794164805065514131"), ("2️⃣", "5794085322400733645"),
    ("3️⃣", "5794280000383358988"), ("🔥", "5420315771991497307"), ("🚀", "5316571734604790521"),
    # look-alike icons for emoji that the icon pack does not have (the pack loader may replace them)
    ("🎬", "5886579539064132088"), ("⏳", "5891211339170326418"), ("🕘", "5775896410780079073"),
    ("🕒", "5775896410780079073"), ("⚠️", "6030563507299160824"), ("🌍", "5776233299424843260"),
    ("🌏", "5776233299424843260"), ("📕", "6037286673010660132"), ("📚", "6037286673010660132"),
    ("🗜", "5778672437122045013"), ("🎵", "6037364759811068375"), ("🗄", "5766994197705921104"),
    ("📜", "6034969813032374911"), ("⏱️", "6037268453759389862"),
]
BUILTIN_PREMIUM_EMOJI = {_bare(k): v for k, v in _BUILTIN_PAIRS}
# BUILTIN>>

# public emoji packs that are loaded once to fill the emoji that BUILTIN_PREMIUM_EMOJI does not have
# (RestrictedEmoji = the animated version of the normal emoji: 🎬 🎲 🍿 ⏳ 👇 💾 ...)
DEFAULT_EMOJI_PACKS = ["tgiosicons", "AdaptiveStatus", "RestrictedEmoji"]

_TAG_SPLIT = re.compile(r"(<[^>]*>)")
_NO_EMOJI_TAGS = re.compile(r"<(code|pre|emoji)[\s>]", re.I)
_NO_EMOJI_ENTITIES = ("MessageEntityCode", "MessageEntityPre", "MessageEntityCustomEmoji")


class PremiumEmoji:
    def __init__(self):
        mode = env("PREMIUM_EMOJI", "auto").lower()
        self.mode = mode if mode in ("auto", "on", "off") else "auto"
        self.map = dict(BUILTIN_PREMIUM_EMOJI)  # emoji (no FE0F) -> custom emoji id
        self.admin_premium = {}  # owner/admin id -> has Telegram Premium (seen in updates / get_users)
        self.tripped = False  # switched off after Telegram rejected the custom emoji
        self.failures = 0
        self.button_icons = None  # does this library accept icon_custom_emoji_id? (None = not checked)
        self._regex = None
        self.rebuild()

    @property
    def owner_premium(self):
        """True / False, None = unknown (the owners did not write to the bot yet and could not be read)."""
        return any(self.admin_premium.values()) if self.admin_premium else None

    @property
    def active(self) -> bool:
        if self.tripped or self._regex is None or self.mode == "off":
            return False
        if self.mode == "on":
            return True
        return self.owner_premium is not False  # auto: only a known "no Premium" turns it off

    def rebuild(self):
        keys = sorted((k for k in self.map if k and not k.isascii()), key=len, reverse=True)
        if not keys:
            self._regex = None
            return
        parts = ["\ufe0f?".join(re.escape(c) for c in k) + "\ufe0f?" for k in keys]
        self._regex = re.compile("|".join(parts))

    def add_entities(self, result):
        """Parser result {'message', 'entities'} -> the same with a custom-emoji entity on every mapped emoji.
        Returns None when the result has an unexpected shape."""
        if not isinstance(result, dict):
            return None
        message, entities = result.get("message"), result.get("entities")
        if not isinstance(message, str) or not isinstance(entities, list):
            return None
        blocked = [
            (e.offset, e.offset + e.length) for e in entities if type(e).__name__ in _NO_EMOJI_ENTITIES
        ]
        added = []
        for m in self._regex.finditer(message):
            cid = self.map.get(_bare(m.group(0)))
            if not cid:
                continue
            start = len(message[:m.start()].encode("utf-16-le", "surrogatepass")) // 2
            length = len(m.group(0).encode("utf-16-le", "surrogatepass")) // 2
            if any(start < end and start + length > begin for begin, end in blocked):
                continue
            added.append(raw.types.MessageEntityCustomEmoji(offset=start, length=length, document_id=int(cid)))
            if len(added) >= 90:  # Telegram allows about 100 custom emoji per message
                break
        if added:
            result["entities"] = sorted(entities + added, key=lambda e: e.offset)
        return result

    def _repl(self, m):
        s = m.group(0)
        cid = self.map.get(_bare(s))
        return f'<emoji id="{cid}">{s}</emoji>' if cid else s

    def apply(self, text: str) -> str:
        """Fallback way: HTML text -> the same text with <emoji id=...> around every mapped emoji."""
        if not text or not self.active:
            return text
        out, skip = [], 0
        for part in _TAG_SPLIT.split(text):
            if part.startswith("<") and part.endswith(">"):
                if _NO_EMOJI_TAGS.match(part):
                    skip += 1
                elif re.match(r"</(code|pre|emoji)\s*>", part, re.I):
                    skip = max(skip - 1, 0)
                out.append(part)
            elif skip or not part:
                out.append(part)
            else:
                out.append(self._regex.sub(self._repl, part))
        return "".join(out)

    def leading(self, text: str):
        """Button text: ('custom emoji id', 'text without its first emoji') or (None, text)."""
        if not self.active:
            return None, text
        m = self._regex.match(text or "")
        if not m:
            return None, text
        cid = self.map.get(_bare(m.group(0)))
        rest = text[m.end():].lstrip()
        return (cid, rest) if cid and rest else (None, text)  # a button must keep some text


PE = PremiumEmoji()


def install_premium_emoji_hooks():
    """One hook for all texts (the HTML parser) and one for all buttons: nothing else in the bot has to change."""
    try:
        from pyrogram.parser import html as _html_parser

        _orig_parse = _html_parser.HTML.parse

        async def _parse(self, text, *args, **kwargs):
            result = await _orig_parse(self, text, *args, **kwargs)
            if not PE.active:
                return result
            try:
                out = PE.add_entities(result)
                if out is not None:
                    return out
                return await _orig_parse(self, PE.apply(text), *args, **kwargs)  # other parser: <emoji> tags
            except Exception as e:
                log.warning("Premium emoji could not be applied (%s)", e)
                return result

        _html_parser.HTML.parse = _parse
    except Exception as e:
        log.warning("Premium emoji: text hook not installed (%s)", e)

    try:
        import inspect

        _orig_init = InlineKeyboardButton.__init__
        try:
            PE.button_icons = "icon_custom_emoji_id" in inspect.signature(_orig_init).parameters
        except Exception:
            PE.button_icons = None

        def _init(self, text, *args, **kwargs):
            if PE.active and PE.button_icons is not False and "icon_custom_emoji_id" not in kwargs:
                cid, rest = PE.leading(text)
                if cid:
                    try:
                        return _orig_init(self, rest, *args, icon_custom_emoji_id=cid, **kwargs)
                    except TypeError:  # this library version has no button icons: keep the normal emoji
                        PE.button_icons = False
            return _orig_init(self, text, *args, **kwargs)

        InlineKeyboardButton.__init__ = _init
    except Exception as e:
        log.warning("Premium emoji: button hook not installed (%s)", e)


def strip_custom_emoji(request) -> bool:
    """Removes the custom emoji from a raw send/edit request. True if something was removed."""
    changed = False
    try:
        entities = getattr(request, "entities", None)
        if entities:
            keep = [x for x in entities if not isinstance(x, raw.types.MessageEntityCustomEmoji)]
            if len(keep) != len(entities):
                request.entities = keep
                changed = True
        markup = getattr(request, "reply_markup", None)
        for row in getattr(markup, "rows", None) or []:
            for button in getattr(row, "buttons", None) or []:
                style = getattr(button, "style", None)
                if style is not None and getattr(style, "icon", None):
                    style.icon = None
                    changed = True
    except Exception as e:
        log.warning("Could not strip the custom emoji (%s)", e)
    return changed


def install_emoji_guard(client):
    """If Telegram refuses a message because of the custom emoji, it is sent again with normal emoji."""
    original = client.invoke
    keywords = ("EMOJI", "ENTIT", "DOCUMENT_INVALID", "PREMIUM", "STYLE")

    async def invoke(query, *args, **kwargs):
        try:
            return await original(query, *args, **kwargs)
        except RPCError as e:
            name = str(getattr(e, "ID", "") or type(e).__name__).upper()
            if not (PE.active and any(k in name for k in keywords)) or not strip_custom_emoji(query):
                raise
            log.warning("Telegram refused the custom emoji (%s), sending again with normal emoji", name)
            result = await original(query, *args, **kwargs)  # if this fails too, the error is raised
            PE.failures += 1
            if PE.failures >= 3 and not PE.tripped:
                PE.tripped = True
                spawn(
                    notify_admins(
                        "⚠️ <b>Premium emoji switched off</b>\n"
                        "Telegram refused them 3 times (is the Premium account the owner of this bot?). "
                        "Normal emoji are used now. Use /emoji mode auto to try again."
                    )
                )
            return result

    client.invoke = invoke


install_premium_emoji_hooks()
install_emoji_guard(app)


# the owners' Premium status is read from their own messages and button presses (always correct, no lookup needed)
@app.on_message(filters.all, group=-3)
async def pe_watch_message(_, m: Message):
    user = getattr(m, "from_user", None)
    if user and user.id in ADMINS:
        PE.admin_premium[user.id] = bool(getattr(user, "is_premium", False))


@app.on_callback_query(group=-3)
async def pe_watch_callback(_, cq: CallbackQuery):
    if cq.from_user.id in ADMINS:
        PE.admin_premium[cq.from_user.id] = bool(getattr(cq.from_user, "is_premium", False))


async def pe_load():
    """Built-in ids + the ids the owner / the pack loader saved (saved ones win)."""
    raw_map = await store.get_meta("pemoji_map", "")
    try:
        data = json.loads(raw_map) if raw_map else {}
    except Exception:
        data = {}
    PE.map = dict(BUILTIN_PREMIUM_EMOJI)
    if isinstance(data, dict):
        PE.map.update({str(k): str(v) for k, v in data.items() if str(v).isdigit()})
    mode = await store.get_meta("pemoji_mode", "")
    if mode in ("auto", "on", "off"):
        PE.mode = mode
    PE.rebuild()


async def pe_save():
    """Only what differs from the built-in list is saved."""
    extra = {k: v for k, v in PE.map.items() if BUILTIN_PREMIUM_EMOJI.get(k) != v}
    await store.set_meta("pemoji_map", json.dumps(extra, ensure_ascii=False))
    PE.rebuild()


async def pe_refresh():
    """Reads the Premium status of the owners (env ADMINS) when it is not known from their messages yet."""
    for uid in ADMINS:
        if uid in PE.admin_premium:
            continue
        try:
            user = await app.get_users(uid)
        except Exception as e:
            log.info("Could not read the profile of owner %s yet (%s)", uid, e)
            continue
        PE.admin_premium[uid] = bool(getattr(user, "is_premium", False))
    log.info("Owner has Telegram Premium: %s | premium emoji active: %s", PE.owner_premium, PE.active)


async def pe_loop():
    while True:
        await asyncio.sleep(1800)
        for uid in ADMINS:  # check again, the subscription can start or end
            try:
                PE.admin_premium[uid] = bool(getattr(await app.get_users(uid), "is_premium", False))
            except Exception as e:
                log.info("Premium status check of %s failed (%s)", uid, e)


# every emoji that the bot itself uses (read from this file, so the list is always up to date)
_EMOJI_SCAN = re.compile(
    "(?:[0-9#*]\ufe0f?\u20e3"
    "|[\U0001F300-\U0001FAFF]\ufe0f?"
    "|[\u2600-\u27BF]\ufe0f?"
    "|[\u2B05-\u2B07\u2B1B\u2B1C\u2B50\u2B55\u231A\u231B\u23E9-\u23FA\u2139\u203C\u2049\u25B6\u25C0\u2122\u2194-\u21AA]\ufe0f?)"
)
_NOT_EMOJI = set("↗☆♡♧♤♛✓✗✦✔✘✱✲✳✴✵✶✷✸✹✺✻✼✽✾✿❀❁❂❃❄❅❆❇❈❉❊❋❍❏❐❑❒")
_bot_emojis_cache = None


def bot_emojis() -> list:
    global _bot_emojis_cache
    if _bot_emojis_cache is None:
        try:
            source = bot_source()
        except Exception:
            source = ""
        found = []
        for m in _EMOJI_SCAN.finditer(source):
            key = _bare(m.group(0))
            if key and key not in found and key[0] not in _NOT_EMOJI:
                found.append(key)
        _bot_emojis_cache = found
    return _bot_emojis_cache


def custom_emojis_of(msg) -> dict:
    """{emoji: custom emoji id} for every premium emoji inside a message (text or caption)."""
    text = str(msg.text or msg.caption or "")
    entities = msg.entities or msg.caption_entities or []
    utf16 = text.encode("utf-16-le", "surrogatepass")
    found = {}
    for e in entities:
        cid = getattr(e, "custom_emoji_id", None)
        if not cid:
            continue
        base = utf16[e.offset * 2:(e.offset + e.length) * 2].decode("utf-16-le", "ignore")
        key = _bare(base)
        if key:
            found[key] = str(cid)
    return found


async def fetch_emoji_pack(short_name: str):
    """(title, {emoji: custom emoji id}) of a public emoji pack."""
    result = await app.invoke(
        raw.functions.messages.GetStickerSet(
            stickerset=raw.types.InputStickerSetShortName(short_name=short_name), hash=0
        )
    )
    found, present = {}, set()
    for doc in getattr(result, "documents", None) or []:
        present.add(str(doc.id))
        for attr in doc.attributes:
            if isinstance(attr, raw.types.DocumentAttributeCustomEmoji) and attr.alt:
                found.setdefault(_bare(attr.alt), str(doc.id))
    for pack in getattr(result, "packs", None) or []:  # emoji -> custom emoji (a custom emoji can have several)
        key = _bare(getattr(pack, "emoticon", "") or "")
        for doc_id in getattr(pack, "documents", None) or []:
            if key and str(doc_id) in present:
                found.setdefault(key, str(doc_id))
    title = getattr(getattr(result, "set", None), "title", None) or short_name
    return title, found


def pack_name(arg: str) -> str:
    m = re.search(r"(?:t\.me|telegram\.me)/(?:addemoji|addstickers)/([A-Za-z0-9_]+)", arg)
    if m:
        return m.group(1)
    return arg.strip() if re.fullmatch(r"[A-Za-z0-9_]{3,64}", arg.strip()) else ""


async def pe_autoload(force: bool = False):
    """Loads DEFAULT_EMOJI_PACKS once and fills the emoji that have no id yet. Returns a short report."""
    if not force and await store.get_meta("pemoji_auto", "") == "1":
        return []
    used = set(bot_emojis())
    report, loaded = [], False
    own = [n for n in (pack_name(x) for x in re.split(r"[,\s]+", env("PREMIUM_EMOJI_PACKS", "")) if x) if n]
    for name in own + [n for n in DEFAULT_EMOJI_PACKS if n not in own]:
        try:
            title, found = await fetch_emoji_pack(name)
        except Exception as e:
            log.warning("Could not load the emoji pack %s (%s: %s)", name, type(e).__name__, e)
            report.append(f"❌ <code>{esc(name)}</code> : {esc(type(e).__name__)}")
            continue
        loaded = True
        mine = name in own  # the owner's own pack replaces the ids that are already there
        new = {k: v for k, v in found.items() if k in used and (mine or k not in PE.map) and not k.isascii()}
        PE.map.update(new)
        report.append(f"✅ <b>{esc(title)}</b> : {len(found)} emoji, <b>{len(new)}</b> new for this bot")
    if loaded:
        await pe_save()
        await store.set_meta("pemoji_auto", "1")
    log.info(
        "Premium emoji packs loaded, %s of %s emoji of this bot are premium",
        sum(1 for e in used if e in PE.map), len(used),
    )
    return report


def emoji_status_text() -> str:
    used = bot_emojis()
    have = [e for e in used if e in PE.map]
    missing = [e for e in used if e not in PE.map]
    owner = "yes ✅" if PE.owner_premium else ("no ❌" if PE.owner_premium is False else "unknown ❔ (tried anyway)")
    state = "ON ✅ (premium emoji are sent)" if PE.active else "OFF ❌ (normal emoji are sent)"
    if PE.tripped:
        state += " – switched off after Telegram errors"
    elif PE.mode == "off":
        state += " – mode is off"
    elif PE.owner_premium is False and PE.mode == "auto":
        state += " – the owner has no Premium"
    icons = {True: "yes ✅", False: "no ❌ (update pyrotgfork)", None: "unknown ❔"}[PE.button_icons]
    text = (
        "✨ <b>Premium Emoji</b>\n"
        + LINE
        + "\n"
        + quote(
            f"⚙️ <b>Mode</b> : <b>{PE.mode}</b>\n"
            f"👑 <b>Owner has Premium</b> : {owner}\n"
            f"🔌 <b>Now</b> : {state}\n"
            f"🗂 <b>Premium emoji ids</b> : <b>{len(PE.map)}</b>\n"
            f"🎯 <b>Emoji of this bot</b> : <b>{len(have)}</b> of <b>{len(used)}</b> are premium\n"
            f"🔘 <b>Button icons supported</b> : {icons}"
        )
    )
    if missing:
        text += "\n❔ <b>Still normal emoji</b>\n" + quote(" ".join(missing[:60]), expandable=len(missing) > 20)
    text += (
        "\n\n💡 <b>Commands</b>\n"
        + quote(
            "<code>/emoji test</code> - sends a test message and tells if Telegram showed the premium emoji\n"
            "<code>/emoji reload</code> - load the default packs again\n"
            "<code>/emoji pack https://t.me/addemoji/PackName</code> - use another pack (<code>/emoji pack all link</code> "
            "= take every emoji of the pack, not only the bot's)\n"
            "<code>/emoji set</code> - send or reply to a message that contains premium emoji\n"
            "<code>/emoji mode auto|on|off</code> - auto = premium emoji unless the owner has no Premium\n"
            "<code>/aremojis</code> - ONE pack with every premium emoji this bot uses + a backup file\n"
            "<code>/emoji import</code> - reply to that backup file (use it in a new bot)\n"
            "<code>/emoji clear</code> - back to the built-in emoji",
            expandable=True,
        )
    )
    return text


async def emoji_test(client: Client, m: Message):
    """Sends a message that contains premium emoji and checks what Telegram did with them."""
    sample = [e for e in ("🎬", "🔥", "✅", "❤", "📁", "⭐", "💎", "👑") if e in PE.map]
    shown = " ".join(sample) or "(no emoji ids)"
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔔 Button icon test", callback_data="noop")]])
    sent = await m.reply(f"🧪 <b>Premium emoji test</b>\n{shown}", reply_markup=kb, quote=True)
    accepted = any(
        getattr(e, "type", None) == enums.MessageEntityType.CUSTOM_EMOJI for e in (sent.entities or [])
    )
    lines = [
        f"🔌 <b>Premium emoji active in the bot</b> : {'yes ✅' if PE.active else 'no ❌'}",
        f"📨 <b>Telegram showed custom emoji in the test message</b> : {'yes ✅' if accepted else 'no ❌'}",
        f"🔘 <b>Button icons supported by the library</b> : "
        f"{'yes ✅' if PE.button_icons else ('no ❌' if PE.button_icons is False else 'unknown ❔')}",
    ]
    advice = []
    if not PE.active:
        advice.append("The bot is not sending premium emoji. Use <code>/emoji mode on</code> and test again.")
    elif not accepted:
        advice.append(
            "Telegram changed them to normal emoji. The Telegram Premium subscription must belong to the OWNER of "
            "this bot, the account that created it in @BotFather. Check that this account has Premium."
        )
    if PE.button_icons is False:
        advice.append("Button icons need a newer library: in requirements.txt use <code>pyrotgfork&gt;=2.2.24.1</code>.")
    await m.reply(
        "🧪 <b>Test Result</b>\n" + LINE + "\n" + quote("\n".join(lines))
        + ("\n" + quote("\n".join(f"💡 {a}" for a in advice)) if advice else "\n✅ <b>Everything works.</b>"),
        quote=True,
    )


@app.on_message(filters.command("emoji") & admin_place & owner_filter)
@safe
async def emoji_cmd(client: Client, m: Message):
    args = m.command[1:]
    sub = args[0].lower() if args else ""

    if sub == "test":
        await emoji_test(client, m)

    elif sub == "reload":
        wait = await m.reply("⏳ Loading the emoji packs...", quote=True)
        report = await pe_autoload(force=True)
        await wait.edit_text(
            "📦 <b>Emoji Packs Loaded</b>\n" + LINE + "\n" + quote("\n".join(report) or "nothing loaded") + "\n\n" + emoji_status_text()
        )

    elif sub == "pack":
        take_all = len(args) > 1 and args[1].lower() == "all"
        names = [pack_name(a) for a in args[(2 if take_all else 1):]]
        names = [n for n in names if n]
        if not names:
            return await m.reply(
                "Send a pack link: <code>/emoji pack https://t.me/addemoji/PackName</code>", quote=True
            )
        used = set(bot_emojis())
        report = []
        for name in names[:5]:
            try:
                title, found = await fetch_emoji_pack(name)
            except Exception as e:
                report.append(f"❌ <code>{esc(name)}</code> : {esc(type(e).__name__)}")
                continue
            new = {
                k: v for k, v in found.items()
                if k not in PE.map and not k.isascii() and (take_all or k in used)
            }
            PE.map.update(new)
            report.append(f"✅ <b>{esc(title)}</b> : {len(found)} emoji, <b>{len(new)}</b> new")
        await pe_save()
        await m.reply(
            "📦 <b>Emoji Pack Saved</b>\n" + LINE + "\n" + quote("\n".join(report)) + "\n\n" + emoji_status_text(),
            quote=True,
        )

    elif sub == "set":
        found = custom_emojis_of(m)
        if m.reply_to_message:
            found.update(custom_emojis_of(m.reply_to_message))
        if not found:
            return await m.reply(
                "Send <code>/emoji set</code> together with premium emoji, or reply to a message that has premium emoji.",
                quote=True,
            )
        PE.map.update(found)  # these win over the built-in ones
        await pe_save()
        await m.reply(f"✅ <b>{len(found)}</b> premium emoji saved: {' '.join(found)}\n\n" + emoji_status_text(), quote=True)

    elif sub == "mode":
        mode = args[1].lower() if len(args) > 1 else ""
        if mode not in ("auto", "on", "off"):
            return await m.reply("Usage: <code>/emoji mode auto</code> | <code>on</code> | <code>off</code>", quote=True)
        PE.mode = mode
        PE.tripped = False
        PE.failures = 0
        await store.set_meta("pemoji_mode", mode)
        await pe_refresh()
        await m.reply(emoji_status_text(), quote=True)

    elif sub == "import":
        await emoji_import(client, m)

    elif sub == "clear":
        PE.map = dict(BUILTIN_PREMIUM_EMOJI)
        await pe_save()
        await store.set_meta("pemoji_auto", "")
        await m.reply("🧹 Back to the built-in premium emoji. <code>/emoji reload</code> loads the packs again.", quote=True)

    else:
        await pe_refresh()
        await m.reply(emoji_status_text(), quote=True)


# ----------------------------------------------------------------------------
# /aremojis (owner only): ONE emoji pack with every premium emoji that this bot uses
#
#   * makes a real Telegram emoji pack (t.me/addemoji/...) owned by the owner, with only the emoji that the bot
#     uses (not the whole packs they come from). In a new bot: /emoji pack <that link>
#     or set PREMIUM_EMOJI_PACKS=<that link> in the variables, the new bot loads it by itself at the first start.
#   * Telegram can refuse to copy emoji into a new pack. So the same command also sends
#       - a JSON backup file  -> in the new bot: reply to the file with /emoji import
#       - one message that contains all the premium emoji -> forward it to the new bot, reply /emoji set
# ----------------------------------------------------------------------------
_emoji_forms_cache = None


def emoji_forms() -> dict:
    """{emoji without FE0F: the way it is written in this file (with FE0F when it needs one)}."""
    global _emoji_forms_cache
    if _emoji_forms_cache is None:
        try:
            source = bot_source()
        except Exception:
            source = ""
        forms = {}
        for m in _EMOJI_SCAN.finditer(source):
            key = _bare(m.group(0))
            if key and key[0] not in _NOT_EMOJI:
                forms[key] = max(forms.get(key, ""), m.group(0), key=len)
        _emoji_forms_cache = forms
    return _emoji_forms_cache


def used_emoji_map() -> dict:
    """{emoji: custom emoji id} of every emoji that this bot uses AND that has a premium id."""
    return {e: PE.map[e] for e in bot_emojis() if e in PE.map}


def emoji_backup_json(mapping: dict, links: list) -> str:
    forms = emoji_forms()
    data = {
        "bot": f"@{BOT_USERNAME}" if BOT_USERNAME else BOT_NAME,
        "created": now_ist(),
        "packs": links,
        "emojis": {forms.get(k, k): v for k, v in mapping.items()},
    }
    return json.dumps(data, ensure_ascii=False, indent=1)


async def create_emoji_packs(owner_id: int, mapping: dict):
    """Makes the emoji pack(s) for the owner. Returns ([links], error text or '')."""
    if not BOT_USERNAME:
        return [], "the bot username is not known yet"
    forms = emoji_forms()
    by_id = {}
    for emoji, cid in mapping.items():  # one sticker per custom emoji, with every emoji that uses it
        by_id.setdefault(cid, []).append(forms.get(emoji, emoji))
    ids = list(by_id)
    try:
        documents = {}
        for i in range(0, len(ids), 100):
            batch = await app.invoke(
                raw.functions.messages.GetCustomEmojiDocuments(document_id=[int(x) for x in ids[i:i + 100]])
            )
            for doc in batch:
                documents[str(doc.id)] = doc
        items = []
        for cid in ids:
            doc = documents.get(cid)
            if doc is None:
                continue
            items.append(
                raw.types.InputStickerSetItem(
                    document=raw.types.InputDocument(
                        id=doc.id, access_hash=doc.access_hash, file_reference=doc.file_reference
                    ),
                    emoji="".join(by_id[cid])[:20],
                )
            )
        if not items:
            return [], "Telegram did not return the custom emoji (the ids are old?)"
        peer = await app.resolve_peer(owner_id)
        owner = raw.types.InputUser(user_id=peer.user_id, access_hash=peer.access_hash)
        links, stamp = [], int(time.time())
        for n, start in enumerate(range(0, len(items), 120), 1):
            short = f"aremojis_{stamp}_{n}_by_{BOT_USERNAME}"
            title = (f"{BOT_NAME} Emojis" + (f" {n}" if len(items) > 120 else ""))[:64]
            await app.invoke(
                raw.functions.stickers.CreateStickerSet(
                    user_id=owner, title=title, short_name=short, stickers=items[start:start + 120], emojis=True
                )
            )
            links.append(f"https://t.me/addemoji/{short}")
        return links, ""
    except Exception as e:
        log.warning("Could not create the emoji pack (%s: %s)", type(e).__name__, e)
        return [], f"{type(e).__name__}: {str(e)[:160]}"


@app.on_message(filters.command(["aremojis", "emojipack"]) & admin_place & owner_filter)
@safe
async def aremojis_cmd(client: Client, m: Message):
    wait = await m.reply("⏳ <b>Making your emoji pack...</b>", quote=True)
    mapping = used_emoji_map()
    used = bot_emojis()
    if not mapping:
        return await wait.edit_text(
            "❔ <b>No premium emoji ids saved yet.</b>\nUse <code>/emoji reload</code> first, then <code>/aremojis</code>."
        )
    owner_id = m.from_user.id
    links, error = await create_emoji_packs(owner_id, mapping)

    backup = emoji_backup_json(mapping, links)
    name = f"premium_emojis_{BOT_USERNAME or 'bot'}.json"
    await send_text_file(
        client, m.chat.id, backup, name,
        f"💾 Backup of {len(mapping)} premium emoji. In a new bot: reply to this file with /emoji import",
    )
    forms = emoji_forms()
    await client.send_message(m.chat.id, " ".join(forms.get(e, e) for e in mapping), link_preview_options=NO_PREVIEW)

    missing = [e for e in used if e not in PE.map]
    lines = [
        f"🎯 <b>Emoji used by this bot</b> : <b>{len(used)}</b>",
        f"✨ <b>With a premium id (in the pack)</b> : <b>{len(mapping)}</b>",
        f"❔ <b>Normal emoji only (not in the pack)</b> : <b>{len(missing)}</b>",
    ]
    text = "📦 <b>Emoji Pack</b>\n" + LINE + "\n" + quote("\n".join(lines))
    if links:
        text += "\n✅ <b>Your pack</b>\n" + quote("\n".join(links)) + (
            "\n💡 <b>In a new bot</b>\n"
            + quote(
                "<code>/emoji pack " + links[0] + "</code>\n"
                "or put <code>PREMIUM_EMOJI_PACKS=" + links[0] + "</code> in the variables before the first start."
            )
        )
    else:
        text += (
            "\n⚠️ <b>Telegram did not make the pack</b>\n"
            + quote(esc(error or "unknown error"))
            + "\n💡 <b>Use the backup instead</b>\n"
            + quote(
                "New bot: reply to the JSON file with <code>/emoji import</code>, or forward the emoji message "
                "and reply to it with <code>/emoji set</code>."
            )
        )
    await wait.edit_text(text, link_preview_options=NO_PREVIEW)


async def emoji_import(client: Client, m: Message):
    """/emoji import (reply to the JSON file of /aremojis)"""
    src = m.reply_to_message
    doc = getattr(src, "document", None) if src else None
    if not doc or not (doc.file_name or "").lower().endswith(".json"):
        return await m.reply(
            "Reply to the <code>premium_emojis_....json</code> file with <code>/emoji import</code>", quote=True
        )
    data = await client.download_media(src, in_memory=True)
    try:
        payload = json.loads(bytes(data.getvalue()).decode("utf-8"))
        emojis = payload["emojis"] if isinstance(payload, dict) and "emojis" in payload else payload
        found = {
            _bare(str(k)): str(v) for k, v in emojis.items() if str(v).isdigit() and not _bare(str(k)).isascii()
        }
    except Exception as e:
        return await m.reply(f"❌ This is not a premium emoji backup file ({esc(type(e).__name__)}).", quote=True)
    if not found:
        return await m.reply("❌ No premium emoji found in this file.", quote=True)
    PE.map.update(found)
    await pe_save()
    await m.reply(f"✅ <b>{len(found)}</b> premium emoji imported.\n\n" + emoji_status_text(), quote=True)


