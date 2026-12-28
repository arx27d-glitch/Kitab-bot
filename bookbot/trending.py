"""Trending of this year: one Hollywood Top 10 post and one Indian Top 10 post, with voting."""
import asyncio
import html
import io
import json
import logging
from datetime import datetime, timedelta, timezone

from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from . import moviedb, poster, trendlists

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
MAX_ITEMS = 10
REGIONS = {"hw": "TOP 10 HOLLYWOOD", "in": "TOP 10 INDIAN"}  # Indian aakhir mein = sabse neeche
_lock = asyncio.Lock()
_vote_lock = asyncio.Lock()


def _collage(images: list) -> bytes:
    """Chhote poster, 3 ek line mein, number ke saath."""
    from PIL import Image, ImageDraw, ImageFont

    w, h, gap = 300, 400, 10
    cols = min(5 if len(images) > 6 else 3, len(images))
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


def keyboard(region: str, names: list, votes: dict, bot: str):
    chosen = list(votes.values())
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{i + 1}. {name[:24]} · 👍 {chosen.count(name)}", callback_data=f"tp|{region}|{i}"),
         InlineKeyboardButton("📥 Get", url=poster.make_link(bot, name))]
        for i, name in enumerate(names)
    ])


async def _post_list(app, store, channel, region: str, items: list, bot: str, year: str) -> int:
    """Ek region ka ek post: posters ka collage + list + buttons. Return: message id."""
    names = [moviedb.clean_title(t) for t, _u in items]
    images = []
    for _title, url in items:
        buf = await trendlists.poster_34(url) if url else None
        images.append(buf.getvalue() if buf else None)
    sheet = io.BytesIO(await asyncio.to_thread(_collage, images))
    sheet.name = "trending.jpg"
    lines = [f"🔥 <b>{REGIONS[region]} OF {year}</b> 🔥", ""]
    lines += [f"<b>{i + 1}.</b> {html.escape(n[:60])}" for i, n in enumerate(names)]
    lines += ["", "🗳 Tap a name to vote, or <b>Get</b> to watch."]
    votes = json.loads(await store.get_meta(f"tp_votes:{region}", "{}") or "{}")
    sent = await app.send_photo(channel, sheet, caption="\n".join(lines),
                                reply_markup=keyboard(region, names, votes, bot))
    await store.set_meta(f"tp_names:{region}", json.dumps(names))
    return sent.id


async def publish(app, store, channel, lists: dict, bot: str, year: str, force: bool = False):
    """lists: {"hw": [(file title, poster url)], "in": [...]}. Return: posts ki ginti, None = kuch nahi badla."""
    async with _lock:
        lists = {r: lists.get(r, [])[:MAX_ITEMS] for r in REGIONS}
        if not any(lists.values()):
            return 0
        signature = json.dumps({r: [moviedb.title_key(t) for t, _u in v] for r, v in lists.items()})
        old = json.loads(await store.get_meta("tp_msgs", "{}") or "{}")
        last = await store.get_meta("last_post", "")
        at_bottom = bool(old) and last == str(max(old.values()))
        if not force and at_bottom and signature == await store.get_meta("tp_sig", ""):
            return None
        new = dict(old)
        count = 0
        for region, items in lists.items():
            if not items:
                continue
            new[region] = await _post_list(app, store, channel, region, items, bot, year)
            count += 1
            await store.set_meta("tp_msgs", json.dumps(new))
            await store.set_meta("last_post", str(new[region]))
            if region in old:  # naya post ban gaya, ab purana hatao
                try:
                    await app.delete_messages(channel, int(old[region]))
                except Exception as e:
                    log.info("Old trending post not deleted (%s)", e)
        await store.set_meta("tp_sig", signature)
        return count


async def vote(store, region: str, user_id: int, index: int):
    """Har list mein ek user ka ek vote (badal sakta hai). Return: (names, votes)."""
    async with _vote_lock:
        names = json.loads(await store.get_meta(f"tp_names:{region}", "[]") or "[]")
        votes = json.loads(await store.get_meta(f"tp_votes:{region}", "{}") or "{}")
        if 0 <= index < len(names):
            votes[str(user_id)] = names[index]
            await store.set_meta(f"tp_votes:{region}", json.dumps(votes))
    return names, votes


async def loop(app, store, channel, get_items, bot: str, hour: int):
    """Din mein ek baar, `hour` (IST) ke baad."""
    while True:
        try:
            now = datetime.now(IST)
            today = now.strftime("%Y-%m-%d")
            if now.hour >= hour and await store.get_meta("tp_day", "") != today:
                await publish(app, store, channel, await get_items(now.year), bot, str(now.year))
                await store.set_meta("tp_day", today)
        except Exception as e:
            log.warning("Trending update failed (%s: %s)", type(e).__name__, e)
        await asyncio.sleep(900)
