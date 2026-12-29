"""POST_CHANNEL: nayi file aane par poster + naam + quality + language ka post (ek movie = ek post)."""
import asyncio
import base64
import html
import logging

from pyrogram.errors import FloodWait, MessageNotModified
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto

from . import moviedb, trendlists
from .quality import LANG_NAMES, LANG_ORDER, ORDER, detect_languages, detect_quality, detect_seasons

log = logging.getLogger(__name__)
WAIT = 90  # ek saath dali gayi qualities ka ek hi post bane
_timers: dict = {}
_lock = asyncio.Lock()


def make_link(bot: str, name: str) -> str:
    """https://t.me/bot?start=s_<naam base64> (Telegram ki limit: 64 characters)."""
    words = name.split()
    while len(words) > 1 and len(" ".join(words).encode()) > 46:
        words.pop()
    raw = " ".join(words).encode()[:46].decode("utf-8", "ignore")
    return f"https://t.me/{bot}?start=s_" + base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def read_link(payload: str) -> str:
    if not payload.startswith("s_"):
        return ""
    try:
        data = payload[2:]
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "ignore").strip()[:100]
    except ValueError:
        return ""


def queue(app, store, channel, name: str, words_of, bot: str = ""):
    """name = caption wala saaf naam, words_of(text) -> search ke words."""
    base = moviedb.clean_title(name)
    key = moviedb.title_key(name)
    if not channel or not key:
        return
    key = f"{key}|{','.join(map(str, detect_seasons(name)))}"
    old = _timers.pop(key, None)
    year = moviedb.year_in(name)
    if old:
        old[0].cancel()
        year = year or old[1]
    task = asyncio.create_task(_later(app, store, channel, key, base, year, words_of, bot))
    _timers[key] = (task, year)


async def _later(app, store, channel, key, base, year, words_of, bot):
    await asyncio.sleep(WAIT)
    _timers.pop(key, None)  # ab naya upload is kaam ko cancel nahi karega
    try:
        async with _lock:
            await _publish(app, store, channel, key, base, year, words_of, bot)
    except Exception as e:
        log.warning("Poster post failed for %s (%s: %s)", base, type(e).__name__, e)


async def _publish(app, store, channel, key, base, year, words_of, bot, repost=False, edit_only=False):
    saved = await store.get_meta(f"post:{key}")
    msg_id, kind, old_year = (saved.split(":") + ["", ""])[:3] if saved else ("", "", "")
    if year and old_year and year != old_year:  # same naam, alag saal = alag movie
        key, msg_id = f"{key}|{year}", ""
        saved = await store.get_meta(f"post:{key}")
        msg_id, kind, old_year = (saved.split(":") + ["", ""])[:3] if saved else ("", "", "")
    year = year or old_year

    qualities, langs, found = set(), set(), False
    season = key.split("|")[1]
    for row_id, title, _size in await store.find(words_of(base)):
        if moviedb.title_key(title) != key.split("|")[0]:
            continue
        if ",".join(map(str, detect_seasons(title))) != season:
            continue
        row = await store.get_file(row_id) or {}
        text = f"{title} {row.get('caption') or ''} {row.get('file_name') or ''}"
        if year and file_year(title, row) not in ("", year):
            continue
        found = True
        q = detect_quality(title) or detect_quality(text)
        if q:
            qualities.add(q)
        langs.update(detect_languages(text))
    if not found:
        return None

    info = await moviedb.lookup(f"{base} {year}".strip(), min_score=0.72, timeout=15.0) or {}
    bar = "━━━━━━━━━━━━━━"
    lines = ["✨ <b>NOW AVAILABLE</b> ✨", bar,
             f"🎬 <b>{html.escape(base.upper())}</b>" + (f"  <i>({year})</i>" if year else "")]
    details = []
    if info.get("rating"):
        details.append(f"⭐ <b>Rating:</b> {info['rating']}/10")
    if info.get("genres"):
        details.append("🎭 <b>Genre:</b> " + html.escape(", ".join(info["genres"][:3])))
    if season:
        details.append(f"📺 <b>Season:</b> {season}")
    if qualities:
        details.append("💿 <b>Quality:</b> " + " • ".join(sorted(qualities, key=ORDER.index)))
    if langs:
        details.append("🔊 <b>Audio:</b> " + " • ".join(LANG_NAMES[c] for c in sorted(langs, key=LANG_ORDER.index)))
    if details:
        lines.append("<blockquote>" + "\n".join(details) + "</blockquote>")
    plot = " ".join((info.get("plot") or "").split())
    if plot:
        if len(plot) > 220:
            plot = plot[:220].rsplit(" ", 1)[0] + "…"
        lines.append(f"<blockquote expandable>📖 <b>Storyline</b>\n{html.escape(plot)}</blockquote>")
    lines += [bar, "⚡ <i>Tap below to download</i>"]
    text = "\n".join(lines)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("📥 Download Now", url=make_link(bot, base))]]) if bot else None

    if msg_id and not repost:  # pehle se post hai: usi ko update karo
        try:
            wide = await trendlists.poster_wide(info) if kind == "p" else None
            if wide:  # also swaps an old vertical picture for the horizontal one
                await app.edit_message_media(channel, int(msg_id), InputMediaPhoto(wide, caption=text), reply_markup=kb)
            else:
                edit = app.edit_message_caption if kind == "p" else app.edit_message_text
                await edit(channel, int(msg_id), text, reply_markup=kb)
            await store.set_meta(f"post:{key}", f"{msg_id}:{kind}:{year}")
            return "updated"
        except MessageNotModified:
            return "updated"
        except FloodWait:
            raise
        except Exception as e:
            if edit_only:  # refresh: delete kiya hua post wapas nahi aata
                raise
            log.info("Old post not editable (%s), posting again", e)

    sent, kind = None, "t"
    url = info.get("poster")
    if url:
        try:
            sent = await app.send_photo(channel, await trendlists.poster_wide(info) or url, caption=text, reply_markup=kb)
            kind = "p"
        except FloodWait as e:
            await asyncio.sleep(e.value + 1)
        except Exception as e:
            log.info("Poster not sent (%s)", e)
    if sent is None:
        sent = await app.send_message(channel, text, reply_markup=kb)
    await store.set_meta(f"post:{key}", f"{sent.id}:{kind}:{year}")
    await store.set_meta("last_post", str(sent.id))
    if msg_id:  # naya post ban gaya, ab purana hatao
        try:
            await app.delete_messages(channel, int(msg_id))
        except Exception as e:
            log.info("Old post not deleted (%s)", e)
        return "updated"
    return "new"


def file_year(title: str, row: dict) -> str:
    return moviedb.year_in(title) or moviedb.year_in(f"{row.get('caption') or ''} {row.get('file_name') or ''}")


def group_key(title: str):
    """(naam, season): ek group = ek post."""
    return moviedb.title_key(title), ",".join(map(str, detect_seasons(title)))


async def post_now(app, store, channel, title: str, year: str, words_of, bot: str, repost: bool = False):
    """/arpost ke liye turant post. Return: "new", "updated" ya None."""
    name, season = group_key(title)
    base = moviedb.clean_title(title)
    if not name:
        return None
    for attempt in (1, 2):
        try:
            async with _lock:
                return await _publish(app, store, channel, f"{name}|{season}", base, year, words_of, bot, repost)
        except FloodWait as e:
            if attempt == 2:
                raise
            await asyncio.sleep(e.value + 1)


async def refresh_all(app, store, channel, words_of, bot: str):
    """Pehle bheje gaye sab posts ko usi jagah naye design mein badlo. Return: (updated, failed)."""
    updated = failed = 0
    for meta_key in await store.meta_keys("post:"):
        parts = meta_key[5:].split("|")
        saved = (await store.get_meta(meta_key)).split(":")
        if len(parts) < 2 or len(saved) < 3:
            continue
        name, season, year = parts[0], parts[1], saved[2]
        title = next((t for _m, t, _s in await store.find(words_of(name)) if group_key(t) == (name, season)), "")
        if not title:  # file ab bot mein nahi hai
            failed += 1
            continue
        for attempt in (1, 2):
            try:
                async with _lock:
                    result = await _publish(app, store, channel, f"{name}|{season}", moviedb.clean_title(title),
                                            year, words_of, bot, edit_only=True)
                updated += bool(result)
                failed += not result
                break
            except FloodWait as e:
                if attempt == 2:
                    failed += 1
                else:
                    await asyncio.sleep(e.value + 1)
            except Exception as e:
                log.info("Post not refreshed: %s (%s)", name, e)
                failed += 1
                break
        await asyncio.sleep(3)
    return updated, failed
