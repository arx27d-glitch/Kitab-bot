"""POST_CHANNEL: nayi file aane par poster + naam + quality + language ka post (ek movie = ek post)."""
import asyncio
import html
import logging

from pyrogram.errors import FloodWait, MessageNotModified

from . import moviedb, trendlists
from .quality import LANG_NAMES, LANG_ORDER, ORDER, detect_languages, detect_quality, detect_seasons

log = logging.getLogger(__name__)
WAIT = 90  # ek saath dali gayi qualities ka ek hi post bane
_timers: dict = {}
_lock = asyncio.Lock()


def queue(app, store, channel, name: str, words_of):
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
    task = asyncio.create_task(_later(app, store, channel, key, base, year, words_of))
    _timers[key] = (task, year)


async def _later(app, store, channel, key, base, year, words_of):
    await asyncio.sleep(WAIT)
    _timers.pop(key, None)  # ab naya upload is kaam ko cancel nahi karega
    try:
        async with _lock:
            await _publish(app, store, channel, key, base, year, words_of)
    except Exception as e:
        log.warning("Poster post failed for %s (%s: %s)", base, type(e).__name__, e)


async def _publish(app, store, channel, key, base, year, words_of):
    saved = await store.get_meta(f"post:{key}")
    msg_id, kind, old_year = (saved.split(":") + ["", ""])[:3] if saved else ("", "", "")
    if year and old_year and year != old_year:  # same naam, alag saal = alag movie
        key, msg_id = f"{key}|{year}", ""
        saved = await store.get_meta(f"post:{key}")
        msg_id, kind, old_year = (saved.split(":") + ["", ""])[:3] if saved else ("", "", "")
    year = year or old_year

    qualities, langs = set(), set()
    season = key.split("|")[1]
    for row_id, title, _size in await store.find(words_of(base)):
        if moviedb.title_key(title) != key.split("|")[0]:
            continue
        if ",".join(map(str, detect_seasons(title))) != season:
            continue
        if year and moviedb.year_in(title) not in ("", year):
            continue
        row = await store.get_file(row_id) or {}
        text = f"{title} {row.get('caption') or ''} {row.get('file_name') or ''}"
        q = detect_quality(title) or detect_quality(text)
        if q:
            qualities.add(q)
        langs.update(detect_languages(text))
    if not (qualities or langs) and not msg_id:
        log.info("Poster post: no quality/language found for %s, posting name only", base)

    lines = [f"🎬 <b>{html.escape(base)}</b>" + (f" ({year})" if year else "")]
    if season:
        lines.append(f"📺 Season: {season}")
    if qualities:
        lines.append("💿 Quality: " + " | ".join(sorted(qualities, key=ORDER.index)))
    if langs:
        lines.append("🔊 Language: " + ", ".join(LANG_NAMES[c] for c in sorted(langs, key=LANG_ORDER.index)))
    text = "\n".join(lines)

    if msg_id:  # pehle se post hai: usi ko update karo
        try:
            edit = app.edit_message_caption if kind == "p" else app.edit_message_text
            await edit(channel, int(msg_id), text)
            await store.set_meta(f"post:{key}", f"{msg_id}:{kind}:{year}")
            return
        except MessageNotModified:
            return
        except FloodWait:
            raise
        except Exception as e:
            log.info("Old post not editable (%s), posting again", e)

    info = await moviedb.lookup(f"{base} {year}".strip(), min_score=0.72, timeout=15.0)
    sent, kind = None, "t"
    url = (info or {}).get("poster")
    if url:
        try:
            sent = await app.send_photo(channel, await trendlists.poster_34(url) or url, caption=text)
            kind = "p"
        except FloodWait as e:
            await asyncio.sleep(e.value + 1)
        except Exception as e:
            log.info("Poster not sent (%s)", e)
    if sent is None:
        sent = await app.send_message(channel, text)
    await store.set_meta(f"post:{key}", f"{sent.id}:{kind}:{year}")
