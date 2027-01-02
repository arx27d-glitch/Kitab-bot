# ----------------------------------------------------------------------------
# TRENDING 2.0 - every release of the year, from January to December
#
#   Where the lists come from (no API key, everything refreshes by itself every 3 hours):
#     * Bollywood / Telugu / Tamil / Malayalam / Kannada : Wikipedia "List of <language> films of <year>"
#       (full year with release dates, also the films that are only announced)
#     * Hollywood / Other-wood / Series                  : Cinemeta "year" catalog (poster, rating)
#     * Hindi Dubbed = South Indian + Hollywood films of the year (nobody publishes a list of dubs, so this is
#       the closest honest list; look at the Hindi tag of the files you upload)
#   The year is the current year (IST), so on 1 January the bot switches to the new year by itself.
#
#   Every title shows 🟢 (already in your bot), 🔴 (released, not in your bot yet) or 🔜 (not released yet).
#   Admins get a "Missing" button / /trendmissing = the list of released titles that you still have to add.
# ----------------------------------------------------------------------------
PT["en"].update({
    "t_title": "Trending {y}",
    "t_sub": "Every {y} release from January to December, updated automatically.",
    "t_legend": "🟢 in the bot  ┃  🔴 not in the bot yet  ┃  🔜 coming soon",
    "t_pick": "Pick a list",
    "t_new": "New", "t_dub": "Hindi Dubbed", "t_bw": "Bollywood", "t_in": "All Indian", "t_sm": "South",
    "t_te": "Telugu", "t_ta": "Tamil", "t_ml": "Malayalam", "t_kn": "Kannada", "t_hw": "Hollywood",
    "t_ot": "Other-wood", "t_sr": "Series", "t_bs": "Indian Series", "t_coming": "Coming {y}",
    "t_last": "{y} Releases", "t_old": "Top Lists",
    "t_all": "Whole year", "t_newest": "Newest", "t_oldest": "Jan→Dec", "t_az": "A→Z",
    "t_missing": "Missing", "t_refresh": "Refresh",
    "t_dubnote": "Hindi dubbed = South Indian + Hollywood films of the year. Check the Hindi tag of the file after you upload it.",
    "t_loading": "Loading the {y} releases... the first time can take up to a minute.",
    "t_more": "More titles are still loading, open this list again in a minute.",
    "t_empty": "Nothing found for this choice.",
    "t_nomissing": "Every released title of this list is already in your bot ✅",
    "t_missing_title": "Not in your bot yet",
    "t_count": "Titles", "t_page": "Page", "t_tap": "Tap a title to search it in the bot.",
    "help_more2": (
        "\n🆕 /new - this year's releases\n"
        "🎙 /dubbed - Hindi dubbed releases\n"
        "🌴 /newsouth - South Indian releases"
    ),
})
PT["hi"].update({
    "t_title": "ट्रेंडिंग {y}",
    "t_sub": "{y} की हर रिलीज़, जनवरी से दिसंबर तक, अपने आप अपडेट होती है।",
    "t_legend": "🟢 बॉट में है  ┃  🔴 बॉट में अभी नहीं  ┃  🔜 जल्द आ रही है",
    "t_pick": "लिस्ट चुनें",
    "t_new": "नई", "t_dub": "हिंदी डब", "t_bw": "बॉलीवुड", "t_in": "सब भारतीय", "t_sm": "साउथ",
    "t_te": "तेलुगु", "t_ta": "तमिल", "t_ml": "मलयालम", "t_kn": "कन्नड़", "t_hw": "हॉलीवुड",
    "t_ot": "अन्य", "t_sr": "सीरीज़", "t_bs": "भारतीय सीरीज़", "t_coming": "आ रही {y}",
    "t_last": "{y} की रिलीज़", "t_old": "टॉप लिस्ट",
    "t_all": "पूरा साल", "t_newest": "सबसे नई", "t_oldest": "जन→दिस", "t_az": "A→Z",
    "t_missing": "बाकी", "t_refresh": "रिफ्रेश",
    "t_dubnote": "हिंदी डब = साल की साउथ और हॉलीवुड फ़िल्में। फ़ाइल डालने के बाद उसका Hindi टैग देख लें।",
    "t_loading": "{y} की रिलीज़ लोड हो रही हैं... पहली बार में एक मिनट तक लग सकता है।",
    "t_more": "कुछ और टाइटल अभी लोड हो रहे हैं, एक मिनट बाद फिर खोलें।",
    "t_empty": "इस चुनाव में कुछ नहीं मिला।",
    "t_nomissing": "इस लिस्ट की हर रिलीज़ फ़िल्म आपके बॉट में पहले से है ✅",
    "t_missing_title": "आपके बॉट में अभी नहीं",
    "t_count": "टाइटल", "t_page": "पेज", "t_tap": "बॉट में सर्च करने के लिए नाम पर टैप करें।",
    "help_more2": (
        "\n🆕 /new - इस साल की रिलीज़\n"
        "🎙 /dubbed - हिंदी डब रिलीज़\n"
        "🌴 /newsouth - साउथ की रिलीज़"
    ),
})

TY_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
TY_WIKI_LANGS = {"bw": "Hindi", "te": "Telugu", "ta": "Tamil", "ml": "Malayalam", "kn": "Kannada"}
TY_SOUTH = ("te", "ta", "ml", "kn")
TY_SECTIONS = {  # section -> (icon, text key, show the year in the button?)
    "all": ("🆕", "t_new", True), "hd": ("🎙", "t_dub", True), "bw": ("🇮🇳", "t_bw", True),
    "in": ("🇮🇳", "t_in", True), "sm": ("🌴", "t_sm", True), "te": ("🎞", "t_te", False),
    "ta": ("🎞", "t_ta", False), "ml": ("🎞", "t_ml", False), "kn": ("🎞", "t_kn", False),
    "hw": ("🇺🇸", "t_hw", True), "ot": ("🌏", "t_ot", True), "sr": ("📺", "t_sr", True),
    "bs": ("📺", "t_bs", True),
}
TY_COMMANDS = {
    "new": "all", "dubbed": "hd", "newbollywood": "bw", "newsouth": "sm", "newindian": "in",
    "newhollywood": "hw", "newseries": "sr",
}
TY_PER_PAGE = 10
TY_DEPTH = int(env("TREND_YEAR_DEPTH", "300") or 300)  # titles read from the Cinemeta year catalog
_TY_CACHE: dict = {}   # ("wiki", language, year) / ("cm", kind, year) -> (valid until, items)
_TY_TASKS: dict = {}   # same keys -> running load
_TY_INDEX: dict = {}   # id -> item (the buttons only carry the id)
_TY_META: dict = {}    # imdb id -> (valid until, {"country", "language", "released"})
_TY_AVAIL: dict = {}   # title key -> (valid until, in the library?)
_TY_GATE = asyncio.Semaphore(6)
_TY_STOP = {"the", "a", "an", "of", "and", "in", "to", "for", "on", "ka", "ki", "ke"}


def ty_year() -> int:
    return datetime.now(IST).year


# ---------------------------------------------------------------- Wikipedia tables -> films
_MONTH_RE = re.compile(
    r"(?i)\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"
)
_MONTH_NUM = {m.lower(): i + 1 for i, m in enumerate(TY_MON)}


def ty_parse_date(parts) -> tuple:
    """['J A N', '30'] / ['30 January'] -> (1, 30). Unknown parts are 0."""
    text = " ".join(str(p or "") for p in parts)
    text = re.sub(r"\b(?:[A-Za-z]\s)+[A-Za-z]\b", lambda m: m.group(0).replace(" ", ""), text)  # 'F E B' -> 'FEB'
    m = _MONTH_RE.search(text)
    month = _MONTH_NUM.get(m.group(1)[:3].lower(), 0) if m else 0
    d = re.search(r"(?<!\d)(\d{1,2})(?!\d)", re.sub(r"\b\d{4}\b", " ", text))
    day = int(d.group(1)) if d and 1 <= int(d.group(1)) <= 31 else 0
    return month, day


class _WikiTables(HTMLParser):
    """Collects the rows of every 'wikitable' of a Wikipedia page: tables -> rows -> (text, rowspan, colspan, header)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self._stack = []  # one collector per open <table> (None = a table we do not read)
        self._skip = 0    # inside <sup> / <style> / <script>

    @staticmethod
    def _num(value) -> int:
        try:
            return max(int(str(value).strip()), 1)
        except (TypeError, ValueError):
            return 1

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            wiki = "wikitable" in (a.get("class") or "")
            self._stack.append({"rows": [], "row": None, "cell": None} if wiki else None)
            return
        cur = self._stack[-1] if self._stack else None
        if tag in ("sup", "style", "script"):
            self._skip += 1
        if cur is None:
            return
        if tag == "tr":
            cur["row"] = []
        elif tag in ("td", "th") and cur["row"] is not None:
            cur["cell"] = {
                "parts": [], "rs": self._num(a.get("rowspan", 1)), "cs": self._num(a.get("colspan", 1)),
                "hdr": tag == "th",
            }
        elif tag == "br" and cur["cell"] is not None:
            cur["cell"]["parts"].append(" ")

    def handle_endtag(self, tag):
        if tag in ("sup", "style", "script"):
            self._skip = max(self._skip - 1, 0)
            return
        if tag == "table":
            if self._stack:
                cur = self._stack.pop()
                if cur is not None:
                    self.tables.append(cur["rows"])
            return
        cur = self._stack[-1] if self._stack else None
        if cur is None:
            return
        if tag in ("td", "th") and cur["cell"] is not None and cur["row"] is not None:
            c = cur["cell"]
            text = re.sub(r"\s+", " ", "".join(c["parts"])).strip()
            cur["row"].append((text, c["rs"], c["cs"], c["hdr"]))
            cur["cell"] = None
        elif tag == "tr" and cur["row"] is not None:
            if cur["row"]:
                cur["rows"].append(cur["row"])
            cur["row"] = None

    def handle_data(self, data):
        cur = self._stack[-1] if self._stack else None
        if cur is not None and cur["cell"] is not None and not self._skip:
            cur["cell"]["parts"].append(data)


def ty_expand(rows) -> list:
    """Rows with rowspan / colspan -> a plain grid of (text, header) (a cell that spans rows is repeated)."""
    out, carry = [], {}
    for row in rows:
        line, col, idx = [], 0, 0
        while idx < len(row) or col in carry:
            if col in carry:
                rem, text, hdr = carry[col]
                line.append((text, hdr))
                if rem <= 1:
                    del carry[col]
                else:
                    carry[col][0] = rem - 1
                col += 1
                continue
            text, rs, cs, hdr = row[idx]
            idx += 1
            for _ in range(cs):
                line.append((text, hdr))
                if rs > 1:
                    carry[col] = [rs - 1, text, hdr]
                col += 1
        out.append(line)
    return out


def ty_item(**kw) -> dict:
    item = {
        "id": "", "imdb_id": "", "title": "", "year": "", "month": 0, "day": 0, "lang": "", "group": "unknown",
        "rating": "", "poster": "", "type": "movie", "source": "", "res_until": 0,
    }
    item.update(kw)
    return item


def _wiki_title(text: str) -> str:
    t = re.sub(r"\[[^\]]*\]", "", text or "")
    t = t.replace("†", "").replace("‡", "").replace("*", "")
    t = re.sub(r"\s*\((?:film|\d{4} film|[A-Za-z ]+ film)\)\s*$", "", t, flags=re.I)
    t = trendlists._friendly(t)
    if not t or t.lower() in ("tba", "tbd", "untitled", "title tba") or len(t) > 80:
        return ""
    return t


def ty_wiki_films(html_text: str, year: int, lang: str, group: str) -> list:
    parser = _WikiTables()
    parser.feed(html_text)
    parser.close()
    items, seen = [], set()
    for rows in parser.tables:
        grid = ty_expand(rows)
        head_i = next(
            (
                i for i, r in enumerate(grid)
                if len(r) >= 3 and all(h for _, h in r)
                and any(("title" in t.lower() or "film" in t.lower() or t.lower() == "name") for t, _ in r)
            ),
            None,
        )
        if head_i is None:
            continue
        heads = [t.lower() for t, _ in grid[head_i]]
        title_i = next((i for i, h in enumerate(heads) if "title" in h or "film" in h or h == "name"), None)
        date_is = [i for i, h in enumerate(heads) if "opening" in h or "release" in h or "date" in h]
        if title_i is None or not date_is:  # e.g. the box office table: no release date
            continue
        for r in grid[head_i + 1:]:
            if len(r) <= title_i or all(h for _, h in r):
                continue
            title = _wiki_title(r[title_i][0])
            if not title:
                continue
            key = moviedb.title_key(title) or title.lower()
            if key in seen:
                continue
            seen.add(key)
            month, day = ty_parse_date([r[i][0] for i in date_is if i < len(r)])
            items.append(
                ty_item(
                    id="w" + hashlib.md5(f"{lang}|{year}|{title}".encode("utf-8")).hexdigest()[:10],
                    title=title, year=str(year), month=month, day=day, lang=lang, group=group,
                    source="wiki",
                )
            )
    return items


# ---------------------------------------------------------------- loaders
async def ty_load_wiki(lang_name: str, year: int) -> list:
    data = await moviedb._get_json(
        "https://en.wikipedia.org/w/api.php",
        params={
            "action": "parse", "page": f"List_of_{lang_name}_films_of_{year}", "prop": "text",
            "format": "json", "formatversion": "2", "redirects": "1",
        },
        timeout=30,
    )
    html_text = ((data or {}).get("parse") or {}).get("text") or ""
    if not html_text:
        return []
    group = "bolly" if lang_name == "Hindi" else "south"
    items = await asyncio.to_thread(ty_wiki_films, html_text, year, lang_name, group)
    log.info("Trending %s: %s %s films from Wikipedia", year, len(items), lang_name)
    return items


async def ty_meta(kind: str, imdb_id: str):
    hit = _TY_META.get(imdb_id)
    if hit and hit[0] > time.time():
        return hit[1]
    for attempt in (1, 2):
        try:
            data = await moviedb._get_json(
                URL(f"{moviedb.CINEMETA}/meta/{kind}/{imdb_id}.json", encoded=True), timeout=8
            )
            break
        except Exception:
            data = None
            await asyncio.sleep(0.4)
    if data is None:
        return None
    m = (data or {}).get("meta") or {}
    info = {
        "country": str(m.get("country") or ""), "language": str(m.get("language") or ""),
        "released": str(m.get("released") or ""),
    }
    if len(_TY_META) > 6000:
        _TY_META.clear()
    _TY_META[imdb_id] = (time.time() + 3 * 86400, info)
    return info


async def ty_load_cm(kind: str, year: int) -> list:
    items = await trendlists._load_items(kind, "year", TY_DEPTH, str(year))
    items = [i for i in items if not i.get("year") or i["year"] == str(year)]
    if not items and kind == "movie":  # the year catalog did not answer: the popular list of the year
        pool = await trendlists._pool("mt")
        items = [i for i in pool if i.get("year") == str(year)]
    items = [i for i in items if i.get("poster") or i.get("rating")]
    gate = asyncio.Semaphore(12)

    async def one(it):
        it["source"], it["month"], it["day"] = "cinemeta", 0, 0
        if not str(it.get("id", "")).startswith("tt"):
            return
        async with gate:
            info = await ty_meta(kind, it["id"])
        if not info:
            return
        group, lang = trendlists.classify(info)
        it["group"], it["lang"] = group, (lang or "").title()
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", info.get("released") or "")
        if m and int(m.group(1)) == year:
            it["month"], it["day"] = int(m.group(2)), int(m.group(3))

    await asyncio.gather(*(one(i) for i in items), return_exceptions=True)
    log.info("Trending %s: %s %s titles from Cinemeta", year, len(items), kind)
    return items


def _ty_done(task, key):
    _TY_TASKS.pop(key, None)
    if not task.cancelled() and task.exception() is not None:
        log.warning("Trending load %s failed: %s: %s", key, type(task.exception()).__name__, task.exception())


async def ty_get(key: tuple, loader, year: int, timeout: float):
    """Items of one source. Old items are shown at once while a fresh load runs in the background.
    None = still loading (nothing to show yet)."""
    now = time.time()
    hit = _TY_CACHE.get(key)
    if hit and hit[0] > now:
        return hit[1]
    ttl = 10800 if year >= ty_year() else 86400
    task = _TY_TASKS.get(key)
    if task is None:

        async def run():
            items = await loader()
            _TY_CACHE[key] = (time.time() + (ttl if items else 900), items)
            for it in items:
                _TY_INDEX[it["id"]] = it
            if len(_TY_INDEX) > 8000:
                _TY_INDEX.clear()
                for v in _TY_CACHE.values():
                    for it in v[1]:
                        _TY_INDEX[it["id"]] = it
            return items

        task = asyncio.ensure_future(run())
        _TY_TASKS[key] = task
        task.add_done_callback(lambda t, k=key: _ty_done(t, k))
    if hit:
        return hit[1]
    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout)
    except asyncio.TimeoutError:
        return None
    except Exception as e:
        log.warning("Trending load %s failed (%s)", key, e)
        return []


def ty_pieces(sec: str) -> list:
    wiki = lambda *codes: [("wiki", TY_WIKI_LANGS[c]) for c in codes]  # noqa: E731
    if sec in TY_WIKI_LANGS:
        return wiki(sec)
    if sec == "sm":
        return wiki(*TY_SOUTH)
    if sec == "in":
        return wiki("bw", *TY_SOUTH)
    if sec == "hd":
        return wiki(*TY_SOUTH) + [("cm", "movie")]
    if sec == "all":
        return wiki("bw", *TY_SOUTH) + [("cm", "movie")]
    if sec in ("hw", "ot"):
        return [("cm", "movie")]
    return [("cm", "series")]  # sr, bs


def ty_keep(sec: str, it: dict) -> bool:
    if it.get("source") == "wiki":
        return True
    g = it.get("group")
    if sec in ("hw", "hd"):
        return g == "holly"
    if sec == "ot":
        return g == "other"
    if sec == "bs":
        return g in ("bolly", "south", "indian_other")
    return True  # all, sr


def ty_ready(sec: str, year: int) -> bool:
    return all(
        (("wiki" if k == "wiki" else "cm"), v, year) in _TY_CACHE for k, v in ty_pieces(sec)
    )


async def ty_section(sec: str, year: int, wait: float = 28):
    """(items, still loading?) of a section for a year."""
    pieces = ty_pieces(sec)

    async def one(kind, value):
        if kind == "wiki":
            return await ty_get(("wiki", value, year), lambda: ty_load_wiki(value, year), year, wait)
        return await ty_get(("cm", value, year), lambda: ty_load_cm(value, year), year, wait)

    results = await asyncio.gather(*(one(k, v) for k, v in pieces))
    pending = any(r is None for r in results)
    merged = {}
    for (kind, _), items in zip(pieces, results):
        for it in items or []:
            if not ty_keep(sec, it):
                continue
            key = moviedb.title_key(it["title"]) or it["title"].lower()
            old = merged.get(key)
            if old is None:
                merged[key] = it
            else:  # the same film in two sources: keep the one with poster / rating, take the date of the other
                best, other = (it, old) if (it.get("poster") and not old.get("poster")) else (old, it)
                for f in ("month", "day", "lang"):
                    if not best.get(f) and other.get(f):
                        best[f] = other[f]
                merged[key] = best
    return list(merged.values()), pending


def ty_state(it: dict, year: int) -> str:
    """'out' (released), 'soon' (not released yet) or '?' (date unknown)."""
    month, day = it.get("month") or 0, it.get("day") or 1
    if not month:
        return "?"
    now = datetime.now(IST)
    if year < now.year:
        return "out"
    if year > now.year:
        return "soon"
    return "out" if (month, day) <= (now.month, now.day) else "soon"


def ty_sort(items: list, mode: str, year: int) -> list:
    def dk(it):
        return (it.get("month") or 99, it.get("day") or 0)

    if mode == "a":
        return sorted(items, key=lambda i: i["title"].lower())
    if mode == "o":
        return sorted(items, key=dk)
    out = sorted((i for i in items if ty_state(i, year) == "out"), key=dk, reverse=True)
    soon = sorted((i for i in items if ty_state(i, year) == "soon"), key=dk)
    unknown = [i for i in items if ty_state(i, year) == "?"]
    return out + unknown + soon


def year_find(item_id: str):
    return _TY_INDEX.get(item_id)


# ---------------------------------------------------------------- poster / rating of a film from Wikipedia + library check
async def ty_resolve(it: dict):
    """Looks a Wikipedia film up in Cinemeta (rating, imdb id). Quiet when nothing is found."""
    if it.get("source") != "wiki" or it.get("res_until", 0) > time.time():
        return
    found = None
    try:
        async with _TY_GATE:
            data = await moviedb._get_json(
                URL(f"{moviedb.CINEMETA}/catalog/movie/top/search={urlquote(it['title'], safe='')}.json", encoded=True),
                timeout=8,
            )
        best, best_score = None, 0.0
        for m in ((data or {}).get("metas") or [])[:8]:
            if not isinstance(m, dict):
                continue
            cand = moviedb._cm_item(m, "movie")
            if not cand["title"] or not cand["id"]:
                continue
            if cand.get("year") and it.get("year") and abs(int(cand["year"]) - int(it["year"])) > 1:
                continue
            score = moviedb._score(it["title"], it["year"], cand["title"], cand.get("year", ""))
            if score > best_score:
                best, best_score = cand, score
        found = best if best and best_score >= 0.75 else None
    except Exception as e:
        log.info("Trending: could not look up '%s' (%s)", it.get("title"), e)
        it["res_until"] = time.time() + 300
        return
    if found:
        it["imdb_id"] = found.get("imdb_id") or ""
        it["rating"] = found.get("rating") or ""
        it["poster"] = found.get("poster") or ""
    it["res_until"] = time.time() + (6 * 3600 if found else 3600)


def _lib_key(text: str) -> str:
    """Name of a title / file name for an exact compare: stop words, '&' and a trailing
    'part one / part 1' are ignored, so 'The Kerala Story' == 'Kerala.Story.2023.720p.mkv'."""
    key = moviedb.title_key(text or "")
    if not key:
        key = moviedb._simplify(to_latin(text or ""))
    toks = [t for t in key.split() if t not in _TY_STOP]
    if len(toks) >= 3 and toks[-2] == "part" and toks[-1] in ("1", "one", "i"):
        toks = toks[:-2]
    return " ".join(toks)


async def in_library(title: str) -> bool:
    key = moviedb.title_key(title) or title.lower()
    hit = _TY_AVAIL.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    words = [w for w in norm(to_latin(title)).split() if w not in _TY_STOP] or norm(title).split()
    try:
        rows = await store.find(words) if words else []
    except Exception:
        return False
    # store.find() is a loose substring search ("War" also hits "Warrior", "Award"...).
    # Count the title as available only when a file's NAME is really this title.
    want = _lib_key(title)
    found = bool(want) and any(_lib_key(r[1]) == want for r in rows)
    if len(_TY_AVAIL) > 4000:
        _TY_AVAIL.clear()
    _TY_AVAIL[key] = (time.time() + 120, found)
    return found


# ---------------------------------------------------------------- screens
def ty_cb(sec: str, year: int, month: int = 0, sort: str = "n", page: int = 0) -> str:
    return f"yl|{sec}|{year}|{month}|{sort}|{page}"


def ty_name(lang: str, sec: str, year: int, with_year: bool = True) -> str:
    icon, key, show = TY_SECTIONS[sec]
    return f"{icon} {ptr(lang, key)}" + (f" {year}" if with_year and show else "")


def trend_menu_view(lang: str):
    y = ty_year()
    text = (
        f"🔥 <b>{ptr(lang, 't_title', y=y)}</b>\n{LINE}\n"
        + quote(f"🗓 {ptr(lang, 't_sub', y=y)}\n{ptr(lang, 't_legend')}")
        + f"\n👇 {ptr(lang, 't_pick')}"
    )

    def b(sec, style=None):
        return btn(ty_name(lang, sec, y), style, callback_data=ty_cb(sec, y))

    rows = [
        [b("all", BLUE), b("hd", GREEN)],
        [b("bw"), b("in")],
        [b("sm", GREEN)],
        [btn(ty_name(lang, s, y), None, callback_data=ty_cb(s, y)) for s in TY_SOUTH],
        [b("hw"), b("ot")],
        [b("sr"), b("bs")],
        [
            btn(f"🔜 {ptr(lang, 't_coming', y=y + 1)}", None, callback_data=ty_cb("all", y + 1)),
            btn(f"📅 {ptr(lang, 't_last', y=y - 1)}", None, callback_data=ty_cb("all", y - 1)),
        ],
        [
            btn(f"📚 {ptr(lang, 't_old')}", None, callback_data="trendold"),
            btn(f"🎭 {tr(lang, 'c_gn')}", GREEN, callback_data="tg"),
        ],
        [InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home")],
    ]
    return text, InlineKeyboardMarkup(rows)


def ty_label(it: dict, mark: str, mixed: bool, room: int = 58) -> str:
    tail = ""
    if it.get("month"):
        tail += f" · {it['day']} {TY_MON[it['month'] - 1]}" if it.get("day") else f" · {TY_MON[it['month'] - 1]}"
    if mixed and it.get("lang"):
        tail += f" ({it['lang'][:3]})"
    if it.get("rating"):
        tail += f" ⭐{it['rating']}"
    title = it["title"]
    room = max(room - len(mark) - 1 - len(tail), 8)
    if len(title) > room:
        title = title[: room - 1].rstrip() + "…"
    return f"{mark} {title}{tail}"


async def ty_list_view(sec: str, year: int, month: int, sort: str, page: int, lang: str, is_admin: bool):
    items, pending = await ty_section(sec, year)
    months = sorted({i["month"] for i in items if i.get("month")})
    shown = [i for i in items if not month or i.get("month") == month]
    shown = ty_sort(shown, sort, year)
    total = len(shown)
    pages = max(math.ceil(total / TY_PER_PAGE), 1)
    page = min(max(page, 0), pages - 1)
    chunk = shown[page * TY_PER_PAGE:(page + 1) * TY_PER_PAGE]

    if chunk:  # poster / rating of the films of Wikipedia (a short wait, what is not ready is shown without)
        try:
            await asyncio.wait_for(asyncio.gather(*(ty_resolve(i) for i in chunk)), 3.5)
        except Exception:
            pass
        flags = await asyncio.gather(*(in_library(i["title"]) for i in chunk))
    else:
        flags = []

    head = [
        f"📂 <b>{ptr(lang, 't_count')}</b> : <b>{total}</b>  ┃  📄 <b>{ptr(lang, 't_page')}</b> : <b>{page + 1}/{pages}</b>"
    ]
    if month:
        head.append(f"🗓 <b>{TY_MON[month - 1]} {year}</b>")
    head.append(ptr(lang, "t_legend"))
    if sec == "hd":
        head.append(f"ℹ️ <i>{ptr(lang, 't_dubnote')}</i>")
    if pending:
        head.append(f"⏳ <i>{ptr(lang, 't_more')}</i>")
    if not total:
        head.append(f"💤 {ptr(lang, 't_empty')}")
    icon, key, _ = TY_SECTIONS[sec]
    text = f"{icon} <b>{ptr(lang, key)} {year}</b>\n{LINE}\n" + quote("\n".join(head))
    if chunk:
        text += f"\n👇 {ptr(lang, 't_tap')}"

    mixed = sec in ("all", "in", "sm", "hd")
    rows = []
    for it, avail in zip(chunk, flags):
        mark = "🟢" if avail else ("🔜" if ty_state(it, year) == "soon" else "🔴")
        _TY_INDEX[it["id"]] = it
        rows.append([InlineKeyboardButton(ty_label(it, mark, mixed), callback_data=f"ts|{it['id']}")])

    if len(months) >= 2:  # month filter
        mb = [btn(f"{'✅' if not month else '🗓'} {ptr(lang, 't_all')}", GREEN if not month else None,
                  callback_data=ty_cb(sec, year, 0, sort, 0))]
        for m in months:
            on = m == month
            mb.append(btn(f"{'✅ ' if on else ''}{TY_MON[m - 1]}", GREEN if on else None,
                          callback_data=ty_cb(sec, year, m, sort, 0)))
        rows += [mb[i:i + 4] for i in range(0, len(mb), 4)]

    rows.append(
        [
            btn(f"{'✅ ' if sort == s else ''}{ptr(lang, k)}", GREEN if sort == s else None,
                callback_data=ty_cb(sec, year, month, s, 0))
            for s, k in (("n", "t_newest"), ("o", "t_oldest"), ("a", "t_az"))
        ]
    )

    yrow = []
    if year > 2000:
        yrow.append(InlineKeyboardButton(f"◀️ {year - 1}", callback_data=ty_cb(sec, year - 1, 0, sort, 0)))
    yrow.append(InlineKeyboardButton(f"📅 {year}", callback_data="noop"))
    if year <= ty_year():
        yrow.append(InlineKeyboardButton(f"{year + 1} ▶️", callback_data=ty_cb(sec, year + 1, 0, sort, 0)))
    rows.append(yrow)

    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️", callback_data=ty_cb(sec, year, month, sort, page - 1)))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("➡️", callback_data=ty_cb(sec, year, month, sort, page + 1)))
        rows.append(nav)

    if is_admin:
        rows.append(
            [
                btn(f"📋 {ptr(lang, 't_missing')}", RED, callback_data=f"ym|{sec}|{year}|{month}"),
                btn(f"🔄 {ptr(lang, 't_refresh')}", None, callback_data=f"yx|{sec}|{year}"),
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(f"⬅️ {tr(lang, 'b_back')}", callback_data="trend"),
            InlineKeyboardButton(f"🏠 {tr(lang, 'b_home')}", callback_data="home"),
        ]
    )
    return text, InlineKeyboardMarkup(rows)


def ty_status_text() -> str:
    """One line for /diag: how many titles of this year are loaded in every source."""
    y = ty_year()
    parts = []
    for key, (until, items) in sorted(_TY_CACHE.items(), key=lambda kv: str(kv[0])):
        if key[2] == y:
            parts.append(f"{key[1]} {len(items)}")
    return f"Trending {y}: " + (" • ".join(parts) if parts else "not loaded yet (it loads in the background after the start)")


def ty_loading_text(lang: str, year: int) -> str:
    return f"⏳ <b>{ptr(lang, 't_loading', y=year)}</b>"


@app.on_callback_query(filters.regex(r"^yl\|[a-z]{2,3}\|\d{4}\|\d{1,2}\|[noa]\|\d{1,3}$"))
@safe
async def ty_list_cb(client: Client, cq: CallbackQuery):
    _, sec, year, month, sort, page = cq.data.split("|")
    year, month, page = int(year), int(month), int(page)
    lang = await lang_of(cq.from_user)
    if sec not in TY_SECTIONS or not 2000 <= year <= ty_year() + 1 or not 0 <= month <= 12:
        return await cq.answer(tr(lang, "a_expired"), show_alert=True)
    await cq.answer()
    if not ty_ready(sec, year):
        await edit(cq.message, ty_loading_text(lang, year), None)
    text, kb = await ty_list_view(sec, year, month, sort, page, lang, cq.from_user.id in ALL_ADMINS)
    await edit(cq.message, text, kb)


@app.on_callback_query(filters.regex(r"^trendold$"))
@safe
async def trend_old_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    text, kb = trend_menu_old_view(lang)
    rows = list(kb.inline_keyboard) + [[InlineKeyboardButton(f"⬅️ {tr(lang, 'b_back')}", callback_data="trend")]]
    await edit(cq.message, text, InlineKeyboardMarkup(rows))
    await cq.answer()


@app.on_message(filters.command(list(TY_COMMANDS)) & user_place)
@safe
async def ty_cmd(client: Client, m: Message):
    """/new /dubbed /newbollywood /newsouth /newindian /newhollywood /newseries  (optional year: /new 2025)"""
    if not m.from_user or not await gate(client, m, m.from_user):
        return
    sec = TY_COMMANDS.get(m.command[0].lower().split("@")[0])
    if not sec:
        return
    lang = await lang_of(m.from_user)
    year = ty_year()
    if len(m.command) > 1 and m.command[1].isdigit() and 2000 <= int(m.command[1]) <= year + 1:
        year = int(m.command[1])
    wait = None
    if not ty_ready(sec, year):
        wait = await m.reply(ty_loading_text(lang, year), quote=True)
    text, kb = await ty_list_view(sec, year, 0, "n", 0, lang, m.from_user.id in ALL_ADMINS)
    if wait is not None:
        await edit(wait, text, kb)
        reply = wait
    else:
        reply = await m.reply(text, reply_markup=kb, quote=True)
    schedule_delete(reply, m)


# ---------------------------------------------------------------- admin: what is still missing in the bot
async def ty_missing(sec: str, year: int, month: int = 0) -> list:
    items, _ = await ty_section(sec, year, wait=60)
    items = [i for i in items if ty_state(i, year) == "out" and (not month or i.get("month") == month)]
    items = ty_sort(items, "o", year)[:400]
    gate = asyncio.Semaphore(8)

    async def check(it):
        async with gate:
            return it, await in_library(it["title"])

    done = await asyncio.gather(*(check(i) for i in items))
    return [it for it, ok in done if not ok]


async def ty_send_missing(client: Client, chat_id: int, sec: str, year: int, month: int, lang: str):
    wait = await client.send_message(chat_id, f"⏳ {ptr(lang, 't_missing_title')}...")
    missing = await ty_missing(sec, year, month)
    icon, key, _ = TY_SECTIONS[sec]
    title = f"📋 <b>{ptr(lang, 't_missing_title')}</b> ┃ {icon} {ptr(lang, key)} {year}"
    if not missing:
        await wait.edit_text(f"{title}\n{LINE}\n{ptr(lang, 't_nomissing')}")
        return schedule_delete(wait, delay=900)
    lines = []
    for n, it in enumerate(missing, 1):
        when = f"{it['day']} {TY_MON[it['month'] - 1]}" if it.get("month") and it.get("day") else (
            TY_MON[it["month"] - 1] if it.get("month") else "")
        lines.append(f"{n}. {esc(it['title'])}" + (f" ({esc(it['lang'])})" if it.get("lang") else "") + (f" ┃ {when}" if when else ""))
    chunks, cur, size = [], [], 0
    for ln in lines:
        if size + len(ln) > 3300:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(ln)
        size += len(ln) + 1
    if cur:
        chunks.append(cur)
    await wait.edit_text(f"{title}\n{LINE}\n" + quote("\n".join(chunks[0])) + f"\n📂 <b>{len(missing)}</b>")
    schedule_delete(wait, delay=1800)
    for part in chunks[1:]:
        extra = await client.send_message(chat_id, quote("\n".join(part)))
        schedule_delete(extra, delay=1800)


@app.on_callback_query(filters.regex(r"^ym\|[a-z]{2,3}\|\d{4}\|\d{1,2}$"))
@safe
async def ty_missing_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    if cq.from_user.id not in ALL_ADMINS:
        return await cq.answer("Admins only", show_alert=True)
    _, sec, year, month = cq.data.split("|")
    if sec not in TY_SECTIONS:
        return await cq.answer()
    await cq.answer("📋")
    await ty_send_missing(client, cq_chat_id(cq), sec, int(year), int(month), lang)


@app.on_callback_query(filters.regex(r"^yx\|[a-z]{2,3}\|\d{4}$"))
@safe
async def ty_refresh_cb(client: Client, cq: CallbackQuery):
    lang = await lang_of(cq.from_user)
    if cq.from_user.id not in ALL_ADMINS:
        return await cq.answer("Admins only", show_alert=True)
    _, sec, year = cq.data.split("|")
    year = int(year)
    if sec not in TY_SECTIONS:
        return await cq.answer()
    for kind, value in ty_pieces(sec):
        _TY_CACHE.pop((("wiki" if kind == "wiki" else "cm"), value, year), None)
    _TY_AVAIL.clear()
    await cq.answer("🔄")
    await edit(cq.message, ty_loading_text(lang, year), None)
    text, kb = await ty_list_view(sec, year, 0, "n", 0, lang, True)
    await edit(cq.message, text, kb)


_arpost_running = False


async def arpost_latest_items(year: int, dates: dict) -> dict:
    """Is saal ke wo movies / series jo bot me hain: {(naam, season): file title}."""
    found = {}
    # 1) jin files ke naam / caption me is saal ka year likha hai
    for mid, title, _size in await store.find([str(year)]):
        row = await store.get_file(mid) or {}
        if poster.file_year(title, row) == str(year):
            found.setdefault(poster.group_key(title), title)
    # 2) is saal ki release list (bina year wali files bhi pakdi jati hain)
    for sec in ("all", "sr", "bs"):
        items, _pending = await ty_section(sec, year, wait=45)
        for it in items:
            if ty_state(it, year) == "soon" or not await in_library(it["title"]):
                continue
            words = [w for w in norm(to_latin(it["title"])).split() if w not in _TY_STOP]
            want = _lib_key(it["title"])
            for mid, title, _size in await store.find(words) if words else []:
                if _lib_key(title) != want:
                    continue
                row = await store.get_file(mid) or {}
                if poster.file_year(title, row) in ("", str(year)):
                    key = poster.group_key(title)
                    found.setdefault(key, title)
                    dates[key] = (it.get("month") or 0, it.get("day") or 0)
    return found


_previews: dict = {}  # token -> (title, year)


@app.on_callback_query(filters.regex(r"^pa\|(ok|no)\|"))
@safe
async def preview_cb(client: Client, cq: CallbackQuery):
    if cq.from_user.id not in ALL_ADMINS:
        return await cq.answer("Admins only", show_alert=True)
    _tag, choice, token = cq.data.split("|")
    item = _previews.pop(token, None)  # double tap se do post nahi
    if not item:
        return await cq.answer("This preview has expired", show_alert=True)
    await cq.answer()
    if choice == "no":
        return await cq.message.edit_text("❌ Cancelled.")
    result = await poster.post_now(client, store, parse_chat(POST_CHANNEL), item[0], item[1],
                                   lambda t: search_text(t, "").split(), BOT_USERNAME)
    await cq.message.edit_text("✅ Posted." if result else "❌ File not found.")


@app.on_callback_query(filters.regex(r"^pv\|[ud]$"))
@safe
async def post_vote_cb(client: Client, cq: CallbackQuery):
    votes = await post_buttons.vote(store, cq.message.id, cq.from_user.id, cq.data[-1])
    await cq.answer("Thanks!")
    rows = cq.message.reply_markup.inline_keyboard[:-1] + [post_buttons.vote_row(votes)]
    try:
        await cq.message.edit_reply_markup(InlineKeyboardMarkup(rows))
    except Exception:
        pass  # same vote again


@app.on_message(filters.command("arpost") & admin_place & admin_filter)
@safe
async def arpost_cmd(client: Client, m: Message):
    """/arpost <movie name>  |  /arpost latest"""
    global _arpost_running
    if not POST_CHANNEL:
        return await m.reply("⚠️ Please set <code>POST_CHANNEL</code> first.", quote=True)
    parts = (m.text or "").split(maxsplit=1)
    query = parts[1].strip() if len(parts) > 1 else ""
    if not query:
        return await m.reply("<code>/arpost movie name</code>\n<code>/arpost latest</code>\n<code>/arpost refresh</code>\n<code>/arpost trending</code>", quote=True)
    if _arpost_running:
        return await m.reply("⏳ Another /arpost is already running.", quote=True)
    _arpost_running = True
    try:
        status = await m.reply("🔎 Searching...", quote=True)
        if query.lower() == "trending":
            lists = await trending_items(ty_year())
            count = await trending.publish(
                client, store, parse_chat(POST_CHANNEL), lists, BOT_USERNAME, str(ty_year()), force=True)
            found = f"Hollywood: {len(lists['hw'])} titles\nIndian: {len(lists['in'])} titles"
            return await status.edit_text(
                f"✅ Trending posts: {count}\n{found}" if count
                else "❌ No trending title of this year found in the bot.")
        if query.lower() == "refresh":
            updated, failed = await poster.refresh_all(
                client, store, parse_chat(POST_CHANNEL), lambda t: search_text(t, "").split(), BOT_USERNAME)
            return await status.edit_text(f"✅ Updated posts: {updated}\n⚠️ Could not update: {failed}")
        latest = query.lower() == "latest"
        dates = {}
        if latest:
            year = str(ty_year())
            items = await arpost_latest_items(int(year), dates)
        else:
            year = poster.moviedb.year_in(query)
            name = poster.moviedb.clean_title(query) or query
            want = poster.moviedb.title_key(name)
            items = {}
            for _mid, title, _size in await store.find(search_text(name, "").split()):
                items.setdefault(poster.group_key(title), title)
            exact = {k: v for k, v in items.items() if k[0] == want}
            items = exact or dict(list(items.items())[:5])
        done = {"new": 0, "updated": 0}
        failed = 0
        if not latest and items:  # ek movie: pehle preview
            shown = 0
            for key, title in items.items():
                words_of = lambda t: search_text(t, "").split()
                if not await poster.post_now(client, store, parse_chat(POST_CHANNEL), title, year,
                                             words_of, BOT_USERNAME, preview=m.chat.id):
                    continue
                token = f"{time.time_ns():x}"
                _previews[token] = (title, year)
                while len(_previews) > 50:  # purane preview hata do
                    _previews.pop(next(iter(_previews)))
                await client.send_message(m.chat.id, "👆 Preview. Post this to the channel?", reply_markup=InlineKeyboardMarkup(
                    [[btn("✅ Send", GREEN, callback_data=f"pa|ok|{token}"), btn("❌ Cancel", callback_data=f"pa|no|{token}")]]))
                shown += 1
            return await status.edit_text(f"👀 Previews: {shown}" if shown else "❌ No matching file found in the bot.")
        # purani release pehle, sabse nayi aakhir mein (channel ke sabse neeche)
        for key, title in sorted(items.items(), key=lambda kv: (dates.get(kv[0], (0, 0)), kv[1].lower())):
            try:
                result = await poster.post_now(
                    client, store, parse_chat(POST_CHANNEL), title, year,
                    lambda t: search_text(t, "").split(), BOT_USERNAME, repost=latest)
            except Exception as e:
                log.warning("/arpost failed for %s (%s: %s)", title, type(e).__name__, e)
                failed += 1
                continue
            if result:
                done[result] += 1
                await asyncio.sleep(4)  # Telegram ki channel limit
        if not items:
            text = "❌ No matching file found in the bot."
        else:
            text = f"✅ New posts: {done['new']}\n♻️ Updated posts: {done['updated']}"
            if failed:
                text += f"\n⚠️ Failed: {failed} (check /logs and make sure the bot is an admin in the channel)"
        await status.edit_text(text)
    finally:
        _arpost_running = False


async def trending_items(year: int) -> dict:
    """Is saal ke trending titles jo bot me hain: {"hw"/"in": [(file title, poster url)]}, popular pehle."""
    movies = await trendlists._pool("mt")  # popularity order, har item ka group (holly / bolly / south)
    series = await trendlists._pool("st")
    ranked = []
    for i in range(max(len(movies), len(series))):
        ranked += movies[i:i + 1] + series[i:i + 1]
    regions = {"hw": ({"holly"}, ("hw",)), "in": ({"bolly", "south", "indian_other"}, ("bw", "te", "ta", "ml", "kn"))}
    result = {}
    for region, (groups, sections) in regions.items():
        candidates = [it for it in ranked if it.get("group") in groups and str(it.get("year", ""))[:4] == str(year)]
        for sec in sections:  # popular list kam pade to release list se poora karo
            extra, _pending = await ty_section(sec, year, wait=30)
            candidates += [it for it in extra if ty_state(it, year) != "soon"]
        picked, seen = [], set()
        for it in candidates:
            if len(picked) >= trending.MAX_ITEMS:
                break
            want = _lib_key(it["title"])
            words = [w for w in norm(to_latin(it["title"])).split() if w not in _TY_STOP]
            if want in seen or not words:
                continue
            for mid, title, _size in await store.find(words):
                row = await store.get_file(mid) or {}
                if _lib_key(title) == want and poster.file_year(title, row) in ("", str(year)):
                    seen.add(want)
                    picked.append((title, it.get("poster") or ""))
                    break
        result[region] = picked
    await trending_fill(result, year)
    return result


async def trending_fill(result: dict, year: int):
    """List 10 se kam ho to bot ki is saal wali files se poori karo (country internet se pata hoti hai)."""
    if all(len(v) >= trending.MAX_ITEMS for v in result.values()):
        return
    used = {poster.group_key(t)[0] for v in result.values() for t, _u in v}
    newest = sorted(await store.find([str(year)]), key=lambda r: r[0], reverse=True)
    checked = 0
    for mid, title, _size in newest:
        name = poster.group_key(title)[0]
        if checked >= 60 or name in used:
            continue
        row = await store.get_file(mid) or {}
        if poster.file_year(title, row) != str(year):
            continue
        used.add(name)
        checked += 1
        try:
            info = await moviedb.lookup(f"{moviedb.clean_title(title)} {year}", min_score=0.72, timeout=10.0)
            if not info or not info.get("imdb_id"):
                continue
            kind = "series" if info.get("type") == "series" else "movie"
            group, _lang = trendlists.classify(await trendlists._meta_of(kind, info["imdb_id"]))
        except Exception as e:
            log.info("Trending: could not check %s (%s)", title, e)
            continue
        region = "hw" if group == "holly" else "in" if group in ("bolly", "south", "indian_other") else ""
        if region and len(result[region]) < trending.MAX_ITEMS:
            result[region].append((title, info.get("poster") or ""))


@app.on_callback_query(filters.regex(r"^tp\|(hw|in)\|\d+$"))
@safe
async def trending_vote_cb(client: Client, cq: CallbackQuery):
    _tag, region, index = cq.data.split("|")
    names, votes = await trending.vote(store, region, cq.from_user.id, int(index))
    await cq.answer("Thanks for voting!")
    try:
        await cq.message.edit_reply_markup(trending.keyboard(region, names, votes, BOT_USERNAME))
    except Exception:
        pass  # same vote again


@app.on_message(filters.command("trendmissing") & admin_place & admin_filter)
@safe
async def trendmissing_cmd(client: Client, m: Message):
    """/trendmissing [list] [year]  - list = new, dubbed, bollywood, south, telugu, tamil, malayalam, kannada, hollywood ..."""
    names = {
        "new": "all", "all": "all", "dubbed": "hd", "bollywood": "bw", "hindi": "bw", "indian": "in", "south": "sm",
        "telugu": "te", "tamil": "ta", "malayalam": "ml", "kannada": "kn", "hollywood": "hw", "other": "ot",
        "series": "sr",
    }
    sec = names.get((m.command[1].lower() if len(m.command) > 1 else "new"), "")
    year = ty_year()
    if len(m.command) > 2 and m.command[2].isdigit() and 2000 <= int(m.command[2]) <= year + 1:
        year = int(m.command[2])
    if not sec:
        return await m.reply(
            "📋 <b>Missing Titles</b>\n" + LINE + "\n<code>/trendmissing new</code> | <code>dubbed</code> | "
            "<code>bollywood</code> | <code>south</code> | <code>telugu</code> | <code>tamil</code> | <code>malayalam</code> | "
            "<code>kannada</code> | <code>hollywood</code> | <code>series</code>\n"
            "Optional year: <code>/trendmissing south 2025</code>",
            quote=True,
        )
    await ty_send_missing(client, m.chat.id, sec, year, 0, await lang_of(m.from_user))


async def ty_loop():
    """Keeps the lists of this year ready, so the first user never waits and the lists are always the latest."""
    await asyncio.sleep(15)
    while True:
        year = ty_year()
        for sec in ("all", "sr"):
            try:
                await ty_section(sec, year, wait=300)
            except Exception as e:
                log.warning("Trending warm-up of %s %s failed (%s)", sec, year, e)
        await asyncio.sleep(10800)


