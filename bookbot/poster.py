"""POST_CHANNEL: nayi file aane par poster + naam + quality + language ka post (ek movie = ek post)."""
import asyncio
import base64
import html
import json
import logging
import re
from datetime import date
from urllib.parse import quote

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


_EP = re.compile(r"(?<![a-z0-9])s\d{1,2}[\s._-]?e(\d{1,3})(?:\s?(?:-|to)\s?e(\d{1,3}))?(?!\d)", re.I)
_EP_WORD = re.compile(r"(?<![a-z0-9])(?:episode|ep|e)[\s._-]?(\d{1,3})(?!\d)", re.I)
RECENT_DAYS = 21  # itne din ke andar aaya episode = "abhi release ho raha hai"
BULK = 2          # ek saath is se zyada episode = ek hi post


def episodes_in(text: str) -> set:
    found = set()
    for a, b in _EP.findall(text or ""):
        found.update(range(int(a), int(b or a) + 1))
    return found or {int(n) for n in _EP_WORD.findall(text or "")}


def ep_label(eps) -> str:
    nums, runs = sorted(eps), []
    for n in nums:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ", ".join(f"E{a:02d}" if a == b else f"E{a:02d}–E{b:02d}" for a, b in runs)


async def recent_episodes(base: str, season: str, eps: set) -> set:
    """TVmaze ke air date se: in mein se kaun se episode abhi-abhi release hue hain."""
    try:
        show = await moviedb._get_json(f"{moviedb.TVMAZE}/singlesearch/shows",
                                       params={"q": base, "embed": "episodes"}, timeout=10.0)
        if moviedb.title_key(show["name"]) != moviedb.title_key(base):
            return set()
        recent = set()
        for e in show["_embedded"]["episodes"]:
            if str(e.get("season")) == season and e.get("number") in eps and e.get("airdate"):
                if -1 <= (date.today() - date.fromisoformat(e["airdate"])).days <= RECENT_DAYS:
                    recent.add(e["number"])
        return recent
    except Exception as e:  # pata na chale to normal (ek) post
        log.info("Air date not found for %s (%s)", base, e)
        return set()


def queue(app, store, channel, name: str, words_of, bot: str = ""):
    """name = caption wala saaf naam, words_of(text) -> search ke words."""
    base = moviedb.clean_title(name)
    title = moviedb.title_key(name)
    if not channel or not title:
        return
    season = ",".join(map(str, detect_seasons(name)))
    key = f"{title}|{season}"
    old = _timers.pop(key, None)
    job = {"base": base, "year": moviedb.year_in(name), "eps": episodes_in(name) if season else set()}
    if old:
        old[0].cancel()
        job["year"] = job["year"] or old[1]["year"]
        job["eps"] |= old[1]["eps"]
    _start(app, store, channel, key, job, words_of, bot)


def _start(app, store, channel, key, job, words_of, bot):
    _timers[key] = (asyncio.create_task(_later(app, store, channel, key, job, words_of, bot)), job)


async def resume(app, store, channel, words_of, bot: str):
    """Restart se pehle jo posts baaki thi unko dobara chalao."""
    for meta_key in await store.meta_keys("pq:"):
        raw = await store.get_meta(meta_key)
        key = meta_key[3:]
        if raw and key not in _timers:
            job = json.loads(raw)
            job["eps"] = set(job["eps"])
            _start(app, store, channel, key, job, words_of, bot)


async def _later(app, store, channel, key, job, words_of, bot):
    await store.set_meta(f"pq:{key}", json.dumps({**job, "eps": sorted(job["eps"])}))
    await asyncio.sleep(WAIT)
    _timers.pop(key, None)  # ab naya upload is kaam ko cancel nahi karega
    base, year, eps = job["base"], job["year"], job["eps"]
    try:
        async with _lock:
            if await store.get_meta("post_auto", "on") != "off":
                season = key.split("|")[1]
                recent = set()
                if season.isdigit() and 0 < len(eps) <= BULK:
                    recent = await recent_episodes(base, season, eps)
                for ep in sorted(recent):
                    await _publish(app, store, channel, key, base, year, words_of, bot, episode=ep)
                if not eps or eps - recent:
                    await _publish(app, store, channel, key, base, year, words_of, bot)
        if key not in _timers:
            await store.set_meta(f"pq:{key}", "")
    except Exception as e:
        log.warning("Poster post failed for %s (%s: %s)", base, type(e).__name__, e)


def keyboard(bot: str, base: str, query: str, qualities, trailer: str, votes: dict):
    if not bot:
        return None
    link = make_link(bot, query)
    rows = [[InlineKeyboardButton("📥 Download Now", url=link)]]
    buttons = [InlineKeyboardButton(q, url=make_link(bot, f"{query} {q}")) for q in sorted(qualities, key=ORDER.index)]
    rows += [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    trailer = trailer or "https://www.youtube.com/results?search_query=" + quote(f"{base} trailer")
    share = f"https://t.me/share/url?url={quote(link, safe='')}&text={quote(base)}"
    rows.append([InlineKeyboardButton("🎞 Trailer", url=trailer), InlineKeyboardButton("📤 Share", url=share)])
    rows.append(vote_row(votes))
    return InlineKeyboardMarkup(rows)


def vote_row(votes: dict):
    v = list(votes.values())
    return [InlineKeyboardButton(f"👍 {v.count('u')}", callback_data="pv|u"),
            InlineKeyboardButton(f"👎 {v.count('d')}", callback_data="pv|d")]


_vote_lock = asyncio.Lock()


async def vote(store, msg_id: int, user_id: int, choice: str) -> dict:
    async with _vote_lock:
        votes = json.loads(await store.get_meta(f"pv:{msg_id}") or "{}")
        votes[str(user_id)] = choice
        await store.set_meta(f"pv:{msg_id}", json.dumps(votes))
    return votes


async def delete_posts(app, store, channel, name: str):
    """Is naam ki sab posts channel se hatao. Return: (deleted, failed)."""
    want, done, failed = moviedb.title_key(name), 0, 0
    async with _lock:
        for prefix in ("post:", "epost:"):
            for meta_key in await store.meta_keys(prefix):
                saved = await store.get_meta(meta_key)
                if not saved or meta_key[len(prefix):].split("|")[0] != want:
                    continue
                try:
                    await app.delete_messages(channel, int(saved.split(":")[0]))
                    await store.set_meta(meta_key, "")
                    done += 1
                except Exception as e:
                    log.warning("Post not deleted (%s)", e)
                    failed += 1
    return done, failed


async def _publish(app, store, channel, key, base, year, words_of, bot, repost=False, edit_only=False,
                   episode=None, preview=None):
    pkey = f"epost:{key}|{episode}" if episode is not None else f"post:{key}"
    saved = await store.get_meta(pkey)
    msg_id, kind, old_year = (saved.split(":") + ["", ""])[:3] if saved else ("", "", "")
    if year and old_year and year != old_year:  # same naam, alag saal = alag movie
        pkey, msg_id = f"{pkey}|{year}", ""
        saved = await store.get_meta(pkey)
        msg_id, kind, old_year = (saved.split(":") + ["", ""])[:3] if saved else ("", "", "")
    year = year or old_year
    if preview:
        msg_id = ""

    qualities, langs, found, eps, marked = set(), set(), False, set(), False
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
        file_eps = episodes_in(f"{title} {row.get('file_name') or ''}") if season else set()
        if episode is not None and episode not in file_eps:
            continue
        marked = marked or bool(_EP.search(f"{title} {row.get('file_name') or ''}"))
        eps |= file_eps
        found = True
        q = detect_quality(title) or detect_quality(text)
        if q:
            qualities.add(q)
        langs.update(detect_languages(text))
    if not found:
        return None

    info = await moviedb.lookup(f"{base} {year}".strip(), min_score=0.72, timeout=15.0) or {}
    bar = "━━━━━━━━━━━━━━"
    head = "🆕 <b>NEW EPISODE</b> 🆕" if episode is not None else "✨ <b>NOW AVAILABLE</b> ✨"
    lines = [head, bar,
             f"🎬 <b>{html.escape(base.upper())}</b>" + (f"  <i>({year})</i>" if year else "")]
    details = []
    if info.get("rating"):
        details.append(f"⭐ <b>Rating:</b> {info['rating']}/10")
    if info.get("genres"):
        details.append("🎭 <b>Genre:</b> " + html.escape(", ".join(info["genres"][:3])))
    if season:
        details.append(f"📺 <b>Season:</b> {season}")
    if episode is not None:
        details.append(f"🎞 <b>Episode:</b> {episode}")
    elif eps:
        details.append(f"🎞 <b>Episodes:</b> {ep_label(eps)}")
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
    tags = [re.sub(r"\W", "", g) for g in (info.get("genres") or [])[:3]]
    tags += [str(year or "")] + [LANG_NAMES[c].replace(" ", "") for c in sorted(langs, key=LANG_ORDER.index)]
    lines += [bar, "⚡ <i>Tap below to download</i>", " ".join(f"#{t}" for t in tags if t)]
    footer = await store.get_meta("post_footer")
    if footer:
        lines.append(html.escape(footer))
    text = "\n".join(lines)
    query = base
    if episode is not None and marked:
        query = f"{base} S{int(season):02d}E{episode:02d}"
    votes = json.loads(await store.get_meta(f"pv:{msg_id}") or "{}") if msg_id and not repost else {}
    kb = keyboard(bot, base, query, qualities, info.get("trailer"), votes)
    target = preview or channel

    if msg_id and not repost:  # pehle se post hai: usi ko update karo
        try:
            wide = await trendlists.poster_wide(info) if kind == "p" else None
            if wide:  # also swaps an old vertical picture for the horizontal one
                await app.edit_message_media(channel, int(msg_id), InputMediaPhoto(wide, caption=text), reply_markup=kb)
            else:
                edit = app.edit_message_caption if kind == "p" else app.edit_message_text
                await edit(channel, int(msg_id), text, reply_markup=kb)
            await store.set_meta(pkey, f"{msg_id}:{kind}:{year}")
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
        for attempt in (1, 2):
            try:
                sent = await app.send_photo(target, await trendlists.poster_wide(info) or url,
                                            caption=text, reply_markup=kb)
                kind = "p"
                break
            except FloodWait as e:  # ruk kar photo hi dobara bhejo
                if attempt == 2:
                    raise
                await asyncio.sleep(e.value + 1)
            except Exception as e:
                log.info("Poster not sent (%s)", e)
                break
    if sent is None:
        sent = await app.send_message(target, text, reply_markup=kb)
    if preview:
        return "preview"
    await store.set_meta(pkey, f"{sent.id}:{kind}:{year}")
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


async def post_now(app, store, channel, title: str, year: str, words_of, bot: str, repost: bool = False, preview=None):
    """/arpost ke liye turant post. Return: "new", "updated" ya None."""
    name, season = group_key(title)
    base = moviedb.clean_title(title)
    if not name:
        return None
    for attempt in (1, 2):
        try:
            async with _lock:
                return await _publish(app, store, channel, f"{name}|{season}", base, year, words_of, bot, repost, preview=preview)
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
