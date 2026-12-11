"""api_source.py - ElitePlex API (MovieBox part) as one more source of video files for the bot.

API docs: https://eliteplex-api.vercel.app/docs
    search :  GET {API_BASE}/mb/search?keyword=<name>      -> subjects with "subjectId" and "title"
    files  :  GET {API_BASE}/mb/mp4/{subjectId}             -> direct MP4 links (all qualities)
              (fallbacks: /mb/play/{id}, /mb/stream/{id}, /mb/cdn/{id})
    proxy  :  GET {API_BASE}/mb/file?u=<mp4 link>           -> the same MP4 through the API (fixes HTTP 429)

bot.py uses this file (search / probe / download / status / ApiError). It needs no new library:
only aiohttp, which the bot already uses. The answer layout of the API is found by itself
(any object with a "subjectId" is a result, any MP4 link is a file), so small API changes do not break it.

Everything works without any variable. You can still change things in Railway / .env:

  API_BASE            https://eliteplex-api.vercel.app   the API server
  API_SEARCH_PATH     /mb/search                         search endpoint
  API_QUERY_PARAM     keyword                            name of the search word
  API_FILE_PATHS      /mb/mp4/{id},/mb/play/{id},/mb/stream/{id},/mb/cdn/{id}
                                                         where the MP4 links are asked, in this order
  API_PROXY_PATH      /mb/file                           the proxy endpoint ({API_PROXY_PARAM}=<link>)
  API_PROXY_PARAM     u
  API_DOWNLOAD_VIA    auto       auto = direct CDN link first, the proxy when that fails
                                 direct = only the CDN link   proxy = only through /mb/file
  API_QUALITY         1080       the best quality up to this one is taken (480, 720, 1080 ...)
  API_LIMIT           8          how many results the user sees (max 10)
  API_MOVIES_ONLY     true       true = hide series (their files need season/episode)

  API_KEY / API_KEY_HEADER / API_KEY_PREFIX / API_KEY_PARAM / API_HEADERS   (optional, if the API ever needs a key)

  Timeouts and retries:
  API_TIMEOUT         60         seconds for one API request
  API_SEARCH_RETRIES  2          an API request that times out is tried again this many times
  API_STREAM_WAIT     180        seconds to wait for the file to start / send more data
  API_RETRIES         4          a broken download continues from where it stopped (HTTP Range)
  API_BUSY_RETRIES    4          HTTP 429 / 503 from the file = wait (Retry-After, else 5s,10s,20s..) and try again
  API_FORCE_IPV4      true       connect over IPv4 only (Railway/Render often hang on IPv6 -> timeouts)

  Downloads:
  API_MAX_MB          1900       bigger files are refused (Telegram bots can upload up to 2000 MB)
  API_CONCURRENCY     1          how many files are downloaded at the same time
  API_TMP_DIR         downloads_api   temporary folder (files are deleted after the upload)

Owner commands in the bot:  /api (status)  /apitest <name> (search + file links of the first result)
                            /apiget <direct link> (downloads one link into the library)
"""
import asyncio
import hashlib
import json
import logging
import mimetypes
import os
import re
import shutil
import socket
import time
from urllib.parse import quote, unquote, urljoin, urlparse

log = logging.getLogger("bookbot.api")


class ApiError(Exception):
    """An error with a text that is fine to show to the owner."""


class _TryNext(ApiError):
    """This file link does not work: the next link (or the proxy) may."""


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _bool(name: str, default: str) -> bool:
    return _env(name, default).lower() in ("1", "true", "yes", "on")


class Config:
    def __init__(self):
        self.base = _env("API_BASE", "https://eliteplex-api.vercel.app/docs").rstrip("/")
        self.search_path = _env("API_SEARCH_PATH", "/mb/search")
        self.query_param = _env("API_QUERY_PARAM", "keyword")
        self.file_paths = [x.strip() for x in _env("API_FILE_PATHS", "/mb/mp4/{id},/mb/play/{id},/mb/stream/{id},/mb/cdn/{id}").split(",") if x.strip()]
        self.proxy_path = _env("API_PROXY_PATH", "/mb/file")
        self.proxy_param = _env("API_PROXY_PARAM", "u")
        self.via = _env("API_DOWNLOAD_VIA", "auto").lower()
        self.quality = _int("API_QUALITY", 1080)
        self.limit = min(max(_int("API_LIMIT", 8), 1), 10)
        self.movies_only = _bool("API_MOVIES_ONLY", "true")
        self.key = _env("API_KEY")
        self.key_header = _env("API_KEY_HEADER", "X-API-Key")
        self.key_prefix = os.environ.get("API_KEY_PREFIX", "")
        if self.key_prefix.strip().lower() == "bearer":
            self.key_prefix = "Bearer "
        self.key_param = _env("API_KEY_PARAM")
        try:
            self.headers = json.loads(_env("API_HEADERS") or "{}")
        except ValueError:
            log.warning("API_HEADERS is not valid JSON, ignored")
            self.headers = {}
        self.timeout = max(_int("API_TIMEOUT", 60), 5)
        self.search_retries = max(_int("API_SEARCH_RETRIES", 2), 0)
        self.stream_wait = max(_int("API_STREAM_WAIT", 180), 10)
        self.retries = max(_int("API_RETRIES", 4), 0)
        self.busy_retries = max(_int("API_BUSY_RETRIES", 4), 0)
        self.force_ipv4 = _bool("API_FORCE_IPV4", "true")
        self.max_mb = _int("API_MAX_MB", 1900)
        self.concurrency = max(_int("API_CONCURRENCY", 1), 1)
        self.tmp_dir = _env("API_TMP_DIR", "downloads_api")
        self.user_agent = _env("API_USER_AGENT", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36")

    @property
    def enabled(self) -> bool:
        return bool(self.base)


CFG = Config()
_SEM = asyncio.Semaphore(CFG.concurrency)


def enabled() -> bool:
    return CFG.enabled


# ---------------------------------------------------------------- small helpers
_UNITS = {"b": 1, "kb": 1024, "mb": 1024 ** 2, "gb": 1024 ** 3, "tb": 1024 ** 4}


def parse_size(value) -> int:
    """12345 / '12345' / '1.5 GB' -> bytes"""
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return max(int(value), 0)
    m = re.fullmatch(r"\s*([\d.,]+)\s*([kmgt]?i?b)?\s*", str(value or ""), re.I)
    if not m:
        return 0
    try:
        number = float(m.group(1).replace(",", "."))
    except ValueError:
        return 0
    unit = (m.group(2) or "b").lower().replace("ib", "b")
    return int(number * _UNITS.get(unit, 1))


def human(size) -> str:
    size = float(size or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}TB"


def _abs(url: str) -> str:
    return url if url.startswith(("http://", "https://")) else urljoin(CFG.base + "/", url.lstrip("/"))


def search_url() -> str:
    return _abs(CFG.search_path)


def _id_url(path: str, subject_id: str) -> str:
    return _abs(path.replace("{id}", quote(str(subject_id), safe="")))


def proxy_url(link: str) -> str:
    """{API_BASE}/mb/file?u=<link>"""
    return f"{_abs(CFG.proxy_path)}?{CFG.proxy_param}={quote(link, safe='')}"


def _walk(obj, parents=()):
    """Every dict inside the answer, with the names of the keys above it."""
    if isinstance(obj, dict):
        yield obj, parents
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                yield from _walk(v, parents + (str(k).lower(),))
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v, parents)


# ---------------------------------------------------------------- search results
def find_subjects(data) -> list:
    """All objects of the answer that have a subjectId and a title (wherever they are), without repeats."""
    out, seen = [], set()
    for d, parents in _walk(data):
        sid = d.get("subjectId") or d.get("subject_id")
        if sid and (d.get("title") or d.get("name")) and str(sid) not in seen:
            if any(p in ("recommend", "related", "similar") for p in parents):
                continue
            seen.add(str(sid))
            out.append(d)
    return out


def _year(raw: dict) -> str:
    for k in ("releaseDate", "release_date", "year", "releaseYear"):
        m = re.search(r"(19|20)\d{2}", str(raw.get(k) or ""))
        if m:
            return m.group(0)
    return ""


def _thumb(raw: dict) -> str:
    for k in ("cover", "poster", "thumbnail", "image"):
        v = raw.get(k)
        if isinstance(v, dict) and v.get("url"):
            return str(v["url"])
        if isinstance(v, str) and v.startswith("http"):
            return v
    return ""


def normalize(raw: dict):
    """One subject -> {id, key, title, url, size, thumb, quality, year, type, raw}. None when unusable."""
    if not isinstance(raw, dict):
        return None
    sid = str(raw.get("subjectId") or raw.get("subject_id") or "").strip()
    title = re.sub(r"\s+", " ", str(raw.get("title") or raw.get("name") or "")).strip()
    if not sid or not title:
        return None
    try:
        stype = int(raw.get("subjectType") or raw.get("subject_type") or 0)
    except (TypeError, ValueError):
        stype = 0
    item = {
        "id": sid,
        "title": title,
        "url": "",  # found at download time with /mb/mp4/{id}
        "size": 0,
        "thumb": _thumb(raw),
        "quality": "",
        "year": _year(raw),
        "type": stype,  # 1 = movie, 2 = series (MovieBox)
        "raw": raw,
    }
    item["key"] = hashlib.md5(f"eliteplex-mb:{sid}".encode("utf-8")).hexdigest()[:12]
    return item


# ---------------------------------------------------------------- file links
_SKIP_KEYS = ("cover", "poster", "image", "thumb", "avatar", "logo", "banner", "backdrop", "stills", "pic",
              "subtitle", "caption", "srt", "vtt", "trailer", "dash", "mpd", "hls", "m3u8", "cookie")
_SKIP_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".srt", ".vtt", ".ass", ".mpd", ".m3u8", ".json", ".html", ".js", ".css")
_VIDEO_EXT = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts", ".flv", ".wmv", ".mpg", ".mpeg", ".3gp")
_LINK_KEYS = ("url", "mp4", "download", "direct", "file", "src", "link", "stream", "play")
_RES_KEYS = ("resolution", "quality", "label", "res", "height", "resolutionname")
_SIZE_KEYS = ("size", "filesize", "file_size", "sizebytes", "bytes", "length")


def _res_of(d: dict, url: str) -> int:
    for k, v in d.items():
        if str(k).lower() in _RES_KEYS:
            m = re.search(r"(\d{3,4})", str(v))
            if m:
                return int(m.group(1))
    m = re.search(r"(?<!\d)(2160|1440|1080|720|540|480|360|240)p?(?!\d)", url)
    return int(m.group(1)) if m else 0


def collect_links(data) -> list:
    """All MP4 links in an answer: [{url, res, size}], without repeats."""
    out, seen = [], set()
    for d, parents in _walk(data):
        if any(any(s in p for s in _SKIP_KEYS) for p in parents):
            continue
        for k, v in d.items():
            key = str(k).lower()
            if not isinstance(v, str) or not v.startswith(("http://", "https://")) or v in seen:
                continue
            if any(s in key for s in _SKIP_KEYS):
                continue
            path = urlparse(v).path.lower()
            if path.endswith(_SKIP_EXT):
                continue
            is_video = path.endswith(_VIDEO_EXT) or ".mp4" in path
            if not is_video and not any(s in key for s in _LINK_KEYS):
                continue
            if urlparse(v).netloc == urlparse(CFG.base).netloc and not is_video and CFG.proxy_path not in path:
                continue  # a link back to the API's own pages (docs, other endpoints)
            seen.add(v)
            size = 0
            for sk, sv in d.items():
                if str(sk).lower() in _SIZE_KEYS:
                    size = parse_size(sv)
                    if size:
                        break
            out.append({"url": v, "res": _res_of(d, v), "size": size, "video": is_video})
    out.sort(key=lambda x: not x["video"])  # real .mp4 links first
    return out


def _order(links: list) -> list:
    """Best quality up to API_QUALITY first, then the smaller ones, then bigger ones, unknown last."""
    want = CFG.quality
    def rank(x):
        r = x["res"]
        if not r:
            return (2, 0)
        return (0, -r) if r <= want else (1, r)
    return sorted(links, key=rank)


# ---------------------------------------------------------------- talking to the API
def _headers() -> dict:
    h = {"User-Agent": CFG.user_agent, "Accept": "application/json, */*"}
    h.update({str(k): str(v) for k, v in CFG.headers.items()})
    if CFG.key and not CFG.key_param:
        h[CFG.key_header] = f"{CFG.key_prefix}{CFG.key}"
    return h


def _key_params(params: dict = None) -> dict:
    params = dict(params or {})
    if CFG.key and CFG.key_param:
        params[CFG.key_param] = CFG.key
    return params


def _session(timeout):
    """One aiohttp session. IPv4 only by default: many hosts have no working IPv6, and aiohttp then waits
    on the IPv6 address until the timeout instead of using IPv4."""
    import aiohttp

    connector = aiohttp.TCPConnector(family=socket.AF_INET if CFG.force_ipv4 else 0, ttl_dns_cache=300)
    return aiohttp.ClientSession(headers=_headers(), timeout=timeout, connector=connector)


class _Retry(Exception):
    """A failure that is worth one more try (timeout, connection error, HTTP 5xx / 429)."""


async def _request_json(url: str, params: dict = None):
    import aiohttp  # imported here: the bot starts even when this file is only read, not used

    timeout = aiohttp.ClientTimeout(total=CFG.timeout, sock_connect=min(20, CFG.timeout))
    last = ""
    for attempt in range(CFG.search_retries + 1):
        if attempt:
            await asyncio.sleep(min(3 * attempt, 8))
            log.info("API request retry %d/%d (%s)", attempt, CFG.search_retries, last)
        try:
            async with _session(timeout) as session:
                async with session.get(url, params=_key_params(params)) as r:
                    if r.status in (401, 403):
                        raise ApiError(f"the API refused the request (HTTP {r.status})")
                    if r.status == 429 or r.status >= 500:
                        raise _Retry(f"the API answered HTTP {r.status}")
                    if r.status >= 400:
                        raise ApiError(f"the API answered HTTP {r.status} for {urlparse(url).path}")
                    try:
                        return await r.json(content_type=None)
                    except Exception:
                        raise ApiError("the answer of the API is not JSON")
        except _Retry as e:
            last = str(e)
        except asyncio.TimeoutError:
            last = f"the API did not answer in {CFG.timeout}s"
        except aiohttp.ClientError as e:
            last = f"could not connect to the API ({type(e).__name__}: {str(e)[:80]})"
    raise ApiError(f"{last} (tried {CFG.search_retries + 1} times)")


async def _search_raw(query: str):
    data = await _request_json(search_url(), {CFG.query_param: query})
    if not find_subjects(data) and CFG.query_param == "keyword":
        for alt in ("q", "query"):  # in case the endpoint names the search word differently
            try:
                other = await _request_json(search_url(), {alt: query})
            except ApiError:
                continue
            if find_subjects(other):
                return other
    return data


async def search(query: str, limit: int = None) -> list:
    """Results of the API for a name: a list of normalized items (movies first)."""
    if not CFG.enabled:
        raise ApiError("API_BASE is not set")
    limit = limit or CFG.limit
    data = await _search_raw(query)
    items = []
    for raw in find_subjects(data):
        it = normalize(raw)
        if not it or (CFG.movies_only and it["type"] == 2):
            continue
        items.append(it)
    items.sort(key=lambda i: i["type"] == 2)  # movies before series, otherwise the API's order
    return items[: limit * 3]


async def file_links(item: dict):
    """The MP4 links of a result, best first. Returns (links, answer of the endpoint that had them)."""
    last_err, last_data = None, None
    for path in CFG.file_paths:
        try:
            data = await _request_json(_id_url(path, item["id"]))
        except ApiError as e:
            last_err = e
            continue
        last_data = data
        links = collect_links(data)
        if links:
            return _order(links), data
    if last_err and last_data is None:
        raise last_err
    return [], last_data


async def probe(query: str) -> dict:
    """For /apitest: the search answer, what was understood, and the file links of the first result."""
    data = await _search_raw(query)
    rows = find_subjects(data)
    sample = rows[0] if rows else None
    mapped = normalize(sample) if sample else None
    text = json.dumps(sample, ensure_ascii=False, indent=1)[:900] if sample else ""
    if mapped:
        try:
            links, fdata = await file_links(mapped)
            if links:
                best = links[0]
                mapped["url"] = best["url"]
                mapped["size"] = best["size"]
                mapped["quality"] = f"{best['res']}p" if best["res"] else ""
                text += "\n\n--- file links (best first) ---\n" + "\n".join(
                    f"{(str(x['res']) + 'p') if x['res'] else '?'} {human(x['size']) if x['size'] else ''} {x['url'][:110]}"
                    for x in links[:6])
            else:
                text += "\n\n--- no MP4 link found, answer of the file endpoint ---\n" + json.dumps(fdata, ensure_ascii=False)[:700]
        except ApiError as e:
            text += f"\n\n--- file endpoint failed: {e} ---"
    return {
        "request": f"GET {search_url()}?{CFG.query_param}={query}",
        "top": (list(data.keys())[:15] if isinstance(data, dict) else type(data).__name__),
        "count": len(rows),
        "sample": text,
        "mapped": {k: v for k, v in mapped.items() if k != "raw"} if mapped else None,
    }


async def candidates(item: dict) -> list:
    """The links to try for a download, in order: [(url, link info)]."""
    if item.get("url"):  # /apiget: a direct link
        return [(item["url"], {"res": 0, "size": 0})]
    links, _ = await file_links(item)
    if not links:
        raise ApiError("the API returned no MP4 link for this title")
    out = []
    for x in links[:3]:
        if CFG.via in ("auto", "direct"):
            out.append((x["url"], x))
        if CFG.via in ("auto", "proxy") and CFG.proxy_path not in x["url"]:
            out.append((proxy_url(x["url"]), x))
    return out


async def resolve_url(item: dict) -> str:
    """The first link that would be tried (kept for older callers)."""
    return (await candidates(item))[0][0]


# ---------------------------------------------------------------- download
_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def sanitize(name: str, limit: int = 120) -> str:
    return re.sub(r"\s+", " ", _BAD_NAME.sub(" ", name or "")).strip(" .")[:limit]


def file_name_for(item: dict, url: str, headers) -> str:
    """'Shiddat (2021) 1080p.mp4' - the title of the API, with the extension of the real file."""
    server_name = ""
    disp = headers.get("Content-Disposition", "") if headers else ""
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)|filename=\"?([^\";]+)\"?", disp, re.I)
    if m:
        server_name = unquote((m.group(1) or m.group(2) or "").strip())
    if not server_name:
        server_name = unquote(os.path.basename(urlparse(url).path))
    ext = os.path.splitext(server_name)[1].lower()
    if ext not in _VIDEO_EXT:
        ctype = ((headers or {}).get("Content-Type", "") or "").split(";")[0].strip()
        ext = (mimetypes.guess_extension(ctype) or "").lower()
        ext = ext if ext in _VIDEO_EXT else ".mp4"
    base = item["title"] + (f" ({item['year']})" if item.get("year") and item["year"] not in item["title"] else "")
    if item.get("quality") and item["quality"].lower() not in base.lower():
        base += f" {item['quality']}"
    return (sanitize(base) or "video") + ext


def _retry_after(value, n: int) -> int:
    """Seconds to wait after HTTP 429: the server's Retry-After, else 5, 10, 20, 40, 60 ..."""
    try:
        sec = int(float(value))
        if sec > 0:
            return min(sec, 120)
    except (TypeError, ValueError):
        pass
    return min(5 * 2 ** (n - 1), 60)


def _total_from(r, start: int) -> int:
    """Full size of the file: from Content-Range ('bytes 0-1023/123456') or Content-Length."""
    m = re.search(r"/(\d+)\s*$", r.headers.get("Content-Range", "") or "")
    if m:
        return int(m.group(1))
    length = int(r.headers.get("Content-Length") or 0)
    return length + start if length else 0


async def _download_one(item: dict, url: str, on_progress=None) -> dict:
    """Downloads one link. A broken connection continues from the last byte (HTTP Range).
    Raises _TryNext when this link does not work at all (so the next link / the proxy is tried)."""
    import aiohttp

    max_bytes = CFG.max_mb * 1024 * 1024
    os.makedirs(CFG.tmp_dir, exist_ok=True)
    timeout = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=CFG.stream_wait)
    path, name, ctype = None, None, ""
    done, total, last, attempt, busy = 0, 0, 0.0, 0, 0
    try:
        async with _session(timeout) as session:
            while True:
                headers = {"Range": f"bytes={done}-", "Accept": "*/*"}
                try:
                    async with session.get(url, headers=headers, allow_redirects=True) as r:
                        if r.status == 416 and done and total and done >= total:
                            break  # already complete
                        if r.status in (429, 502, 503, 504):
                            busy += 1
                            if busy > CFG.busy_retries:
                                raise _TryNext(f"the file server is busy (HTTP {r.status})")
                            wait = _retry_after(r.headers.get("Retry-After"), busy)
                            log.info("File of %s: HTTP %s, waiting %ss (%d/%d)", item.get("id"), r.status, wait, busy, CFG.busy_retries)
                            if on_progress:
                                try:
                                    await on_progress(done, total)
                                except Exception:
                                    pass
                            await asyncio.sleep(wait)
                            continue
                        if r.status >= 400:
                            raise _TryNext(f"the file server answered HTTP {r.status}")
                        if done and r.status != 206:
                            done = 0  # server ignored the Range: start again from zero
                            if path:
                                open(path, "wb").close()
                        if path is None:
                            ctype = (r.headers.get("Content-Type") or "").lower()
                            if "text/html" in ctype or "application/json" in ctype:
                                raise _TryNext("the link did not return a video file")
                            total = _total_from(r, 0) or int(item.get("size") or 0)
                            if total and total > max_bytes:
                                raise ApiError(f"the file is {human(total)}, the limit is {CFG.max_mb} MB")
                            free = shutil.disk_usage(CFG.tmp_dir).free
                            if total and free < total * 1.05 + 50 * 1024 * 1024:
                                raise ApiError("not enough free disk space on the server")
                            name = file_name_for(item, str(r.url), r.headers)
                            path = os.path.join(CFG.tmp_dir, f"{int(time.time() * 1000)}_{name}")
                        with open(path, "ab" if done else "wb") as f:
                            async for chunk in r.content.iter_chunked(1024 * 1024):
                                done += len(chunk)
                                if done > max_bytes:
                                    raise ApiError(f"the file is bigger than the limit of {CFG.max_mb} MB")
                                f.write(chunk)
                                now = time.time()
                                if on_progress and now - last >= 3:
                                    last = now
                                    await on_progress(done, total)
                    if total and done < total:
                        raise aiohttp.ClientPayloadError(f"file ended at {done}/{total}")
                    break
                except (asyncio.TimeoutError, aiohttp.ClientError) as e:
                    attempt += 1
                    if attempt > CFG.retries:
                        raise
                    log.info("File of %s broke at %s (%s), resuming (%d/%d)",
                             item.get("id"), human(done), type(e).__name__, attempt, CFG.retries)
                    await asyncio.sleep(min(2 * attempt, 10))
        if done == 0:
            raise _TryNext("the file server sent an empty file")
    except BaseException as e:
        if path:
            try:
                os.remove(path)
            except OSError:
                pass
        if isinstance(e, asyncio.TimeoutError):
            raise _TryNext(f"the file sent no data for {CFG.stream_wait}s")
        if isinstance(e, aiohttp.ClientError):
            raise _TryNext(f"download failed ({type(e).__name__})")
        raise
    return {"path": path, "name": name, "size": done, "mime": ctype}


async def download(item: dict, on_progress=None) -> dict:
    """Downloads the video of a result into API_TMP_DIR. Returns {path, name, size, mime}. The caller deletes the file.
    Tries the best MP4 link directly, then through the API's proxy, then the next quality."""
    async with _SEM:  # only API_CONCURRENCY files at the same time, the others wait here
        tries = await candidates(item)
        errors = []
        for url, info in tries:
            one = dict(item)
            if info.get("res") and not one.get("quality"):
                one["quality"] = f"{info['res']}p"
            if info.get("size"):
                one["size"] = info["size"]
            way = "proxy" if info.get("url") and url != info["url"] else "direct"
            try:
                return await _download_one(one, url, on_progress)
            except _TryNext as e:
                log.info("Link failed for %s (%s, %s): %s", item.get("id"), one.get("quality") or "?", way, e)
                errors.append(f"{one.get('quality') or '?'} {way}: {e}")
        raise ApiError("no link worked - " + "; ".join(errors[-3:]))


def status() -> dict:
    """For /api (nothing secret)."""
    return {
        "enabled": CFG.enabled,
        "search": f"GET {search_url()}" if CFG.enabled else "",
        "query_param": CFG.query_param,
        "key": "set" if CFG.key else "not set",
        "fields": {"id": "subjectId", "title": "title", "quality": f"<= {CFG.quality}p", "via": CFG.via},
        "results_path": "auto (every object with subjectId)",
        "url_template": ", ".join(CFG.file_paths),
        "max_mb": CFG.max_mb,
        "concurrency": CFG.concurrency,
        "limit": CFG.limit,
        "tmp_dir": CFG.tmp_dir,
        }
