"""Series episodes: file name se episode number, aur TVmaze se release date."""
import logging
import re
from datetime import date

from . import moviedb

log = logging.getLogger("bookbot.episodes")

EP = re.compile(r"(?<![a-z0-9])s\d{1,2}[\s._-]?e(\d{1,3})(?:\s?(?:-|to)\s?e(\d{1,3}))?(?!\d)", re.I)
_EP_WORD = re.compile(r"(?<![a-z0-9])(?:episode|ep|e)[\s._-]?(\d{1,3})(?!\d)", re.I)
RECENT_DAYS = 21  # itne din ke andar aaya episode = "abhi release ho raha hai"
BULK = 2          # ek saath is se zyada episode = ek hi post


def episodes_in(text: str) -> set:
    found = set()
    for a, b in EP.findall(text or ""):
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
