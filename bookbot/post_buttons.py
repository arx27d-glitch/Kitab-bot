"""Channel post ke buttons (download, quality, trailer, share) aur 👍 👎 votes."""
import asyncio
import json
from urllib.parse import quote

from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from .quality import ORDER

_vote_lock = asyncio.Lock()


def keyboard(make_link, bot: str, base: str, query: str, qualities, trailer: str, votes: dict):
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


async def vote(store, msg_id: int, user_id: int, choice: str) -> dict:
    async with _vote_lock:
        votes = json.loads(await store.get_meta(f"pv:{msg_id}") or "{}")
        votes[str(user_id)] = choice
        await store.set_meta(f"pv:{msg_id}", json.dumps(votes))
    return votes
