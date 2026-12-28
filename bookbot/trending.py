"""Trending of this year: fresh posts at the bottom of POST_CHANNEL + one photo collage with voting."""
import asyncio
import io
import json
import logging
from datetime import datetime, timedelta, timezone

from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from . import moviedb, poster, trendlists

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
MAX_POSTS, MAX_POLL = 10, 6
_lock = asyncio.Lock()
_vote_lock = asyncio.Lock()


def _collage(images: list) -> bytes:
    """Chhote poster, 3 ek line mein, number ke saath."""
    from PIL import Image, ImageDraw, ImageFont

    w, h, gap = 300, 400, 10
    cols = min(3, len(images))
    rows = (len(images) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * w + (cols + 1) * gap, rows * h + (rows + 1) * gap), "#101418")
    try:
        font = ImageFont.load_default(size=44)
    except TypeError:  # purana Pillow
        font = ImageFont.load_default()
    for i, data in enumerate(images):
        x, y = gap + (i % cols) * (w + gap), gap + (i // cols) * (h + gap)
        if data:
            sheet.paste(Image.open(io.BytesIO(data)).convert("RGB").resize((w, h)), (x, y))
        draw = ImageDraw.Draw(sheet)
        draw.rounded_rectangle((x + 8, y + 8, x + 72, y + 72), 14, fill="#e50914")
        draw.text((x + 40, y + 40), str(i + 1), font=font, fill="white", anchor="mm")
    out = io.BytesIO()
    sheet.save(out, "JPEG", quality=90)
    return out.getvalue()


def keyboard(names: list, votes: dict, bot: str):
    chosen = list(votes.values())
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{i + 1}. {name[:24]} · {chosen.count(name)}", callback_data=f"tp|{i}"),
         InlineKeyboardButton("📥 Get", url=poster.make_link(bot, name))]
        for i, name in enumerate(names)
    ])


async def publish(app, store, channel, items: list, words_of, bot: str, year: str, force: bool = False):
    """items: [(file title, poster url)], sabse trending pehle. Return: posts ki ginti, None = kuch nahi badla."""
    async with _lock:
        items = items[:MAX_POSTS]
        if not items:
            return 0
        signature = json.dumps([moviedb.title_key(t) for t, _u in items])
        old_poll = await store.get_meta("tp_msg", "")
        at_bottom = old_poll and old_poll == await store.get_meta("last_post", "")
        if not force and at_bottom and signature == await store.get_meta("tp_sig", ""):
            return None
        count = 0
        for title, _url in reversed(items):  # no.1 sabse aakhir mein
            try:
                count += bool(await poster.post_now(app, store, channel, title, year, words_of, bot, repost=True))
            except Exception as e:
                log.warning("Trending post failed for %s (%s)", title, e)
            await asyncio.sleep(4)

        top = items[:MAX_POLL]
        names = [moviedb.clean_title(t) for t, _u in top]
        images = []
        for _title, url in top:
            buf = await trendlists.poster_34(url) if url else None
            images.append(buf.getvalue() if buf else None)
        sheet = io.BytesIO(await asyncio.to_thread(_collage, images))
        sheet.name = "trending.jpg"
        votes = json.loads(await store.get_meta("tp_votes", "{}") or "{}")
        sent = await app.send_photo(
            channel, sheet,
            caption="🔥 <b>TRENDING NOW</b> 🔥\n\n🗳 <b>Which one is your favourite?</b>\nTap a name to vote, or <b>Get</b> to watch.",
            reply_markup=keyboard(names, votes, bot))
        await store.set_meta("tp_names", json.dumps(names))
        await store.set_meta("tp_msg", str(sent.id))
        await store.set_meta("last_post", str(sent.id))
        await store.set_meta("tp_sig", signature)
        if old_poll:
            try:
                await app.delete_messages(channel, int(old_poll))
            except Exception as e:
                log.info("Old trending poll not deleted (%s)", e)
        return count


async def vote(store, user_id: int, index: int):
    """Ek user ka ek vote (badal sakta hai). Return: (names, votes)."""
    async with _vote_lock:
        names = json.loads(await store.get_meta("tp_names", "[]") or "[]")
        votes = json.loads(await store.get_meta("tp_votes", "{}") or "{}")
        if 0 <= index < len(names):
            votes[str(user_id)] = names[index]
            await store.set_meta("tp_votes", json.dumps(votes))
    return names, votes


async def loop(app, store, channel, get_items, words_of, bot: str, hour: int):
    """Din mein ek baar, `hour` (IST) ke baad."""
    while True:
        try:
            now = datetime.now(IST)
            today = now.strftime("%Y-%m-%d")
            if now.hour >= hour and await store.get_meta("tp_day", "") != today:
                await publish(app, store, channel, await get_items(now.year), words_of, bot, str(now.year))
                await store.set_meta("tp_day", today)
        except Exception as e:
            log.warning("Trending update failed (%s: %s)", type(e).__name__, e)
        await asyncio.sleep(900)
