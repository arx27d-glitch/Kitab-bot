"""api_source.py - MovieBox API as one more source of video files for the bot.

Made for this API:
    search :  GET {API_BASE}/api/v1/search?keyword=<name>
              answer -> data.results[*].subjects[*]  (each subject has "title" and "subjectId")
    stream :  GET {API_BASE}/stream/<subjectId>       (direct video, supports HTTP Range)

bot.py uses this file (search / probe / download / status / ApiError). It needs no new library:
only aiohttp, which the bot already uses.

Everything works without any variable. You can still change things in Railway / .env:

  API_BASE            https://movieboxapi.xyz1234.dev    the API server (default: this one)
  API_SEARCH_PATH     /api/v1/search                     search endpoint
  API_QUERY_PARAM     keyword                            name of the search word
  API_STREAM_PATH     /stream/{id}                       stream endpoint ({id} = subjectId)
  API_LIMIT           8                                  how many results the user sees (max 10)
  API_MOVIES_ONLY     false                              true = hide series (subjectType 2)

  API_KEY / API_KEY_HEADER / API_KEY_PREFIX / API_KEY_PARAM / API_HEADERS   (optional, if the API ever needs a key)

  Downloads:
  API_MAX_MB          1900       bigger files are refused (Telegram bots can upload up to 2000 MB)
  API_CONCURRENCY     2          how many files are downloaded at the same time
  API_TIMEOUT         60         seconds for one search request
  API_SEARCH_RETRIES  2          a search that times out is tried again this many times
  API_STREAM_WAIT     180        seconds to wait for the stream to start / send more data
  API_RETRIES         4          a broken download continues from where it stopped (HTTP Range)
  API_BUSY_RETRIES    6          HTTP 429 / 503 from the stream = wait (Retry-After, else 5s,10s,20s..60s) and try again
  API_FORCE_IPV4      true       connect over IPv4 only (Railway/Render often hang on IPv6 -> timeouts)
  API_TMP_DIR         downloads_api   temporary folder (files are deleted after the upload)

Owner commands in the bot:  /api (status)  /apitest <name> (shows the answer of the API and what was understood)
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
        self.base = _env("API_BASE", "https://movieboxapi.xyz1234.dev").rstrip("/")
        self.search_path = _env("API_SEARCH_PATH", "/api/v1/search")
        self.query_param = _env("API_QUERY_PARAM", "keyword")
        self.stream_path = _env("API_STREAM_PATH", "/stream/{id}")
        self.method = "GET"
        self.limit = min(max(_int("API_LIMIT", 8), 1), 10)
        self.movies_only = _bool("API_MOVIES_ONLY", "false")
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
        self.max_mb = _int("API_MAX_MB", 1900)
        self.concurrency = max(_int("API_CONCURRENCY", 2), 1)
        self.timeout = max(_int("API_TIMEOUT", 60), 5)
        self.search_retries = max(_int("API_SEARCH_RETRIES", 2), 0)
        self.stream_wait = max(_int("API_STREAM_WAIT", 180), 10)
        self.force_ipv4 = _bool("API_FORCE_IPV4", "true")
        self.retries = max(_int("API_RETRIES", 4), 0)
        self.busy_retries = max(_int("API_BUSY_RETRIES", 6), 0)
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


def stream_url(subject_id: str) -> str:
    """{API_BASE}/stream/<subjectId>"""
    return _abs(CFG.stream_path.replace("{id}", quote(str(subject_id), safe="")))


# ---------------------------------------------------------------- reading the answer of the API
def find_subjects(data) -> list:
    """All subjects of the answer: data.results[*].subjects[*] (flattened).
    Also accepts data.results[*] / data.subjects[*] / data.items[*] in case the API changes a little."""
    root = data.get("data", data) if isinstance(data, dict) else data
    out = []
    groups = root.get("results") if isinstance(root, dict) else root
    if isinstance(groups, list):
        for g in groups:
            if isinstance(g, dict) and isinstance(g.get("subjects"), list):
                out.extend(s for s in g["subjects"] if isinstance(s, dict))
            elif isinstance(g, dict) and (g.get("subjectId") or g.get("title")):
                out.append(g)
    if not out and isinstance(root, dict):
        for k in ("subjects", "items", "list"):
            if isinstance(root.get(k), list):
                out = [s for s in root[k] if isinstance(s, dict)]
                break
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
    sid = str(raw.get("subjectId") or raw.get("id") or "").strip()
    title = re.sub(r"\s+", " ", str(raw.get("title") or raw.get("name") or "")).strip()
    if not sid or not title:
        return None
    try:
        stype = int(raw.get("subjectType") or 0)
    except (TypeError, ValueError):
        stype = 0
    size = raw.get("size")
    if not size and isinstance(raw.get("resource"), dict):
        size = raw["resource"].get("size")
    item = {
        "id": sid,
        "title": title,
        "url": stream_url(sid),
        "size": parse_size(size),
        "thumb": _thumb(raw),
        "quality": str(raw.get("resolution") or raw.get("quality") or "").strip()[:12],
        "year": _year(raw),
        "type": stype,  # 1 = movie, 2 = series (MovieBox)
        "raw": raw,
    }
    item["key"] = hashlib.md5(f"moviebox:{sid}".encode("utf-8")).hexdigest()[:12]
    return item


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
    on the IPv6 address until the timeout instead of using IPv4 (this was the TIMEOUT error)."""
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
            await asyncio.sleep(min(2 * attempt, 6))
            log.info("API request retry %d/%d (%s)", attempt, CFG.search_retries, last)
        try:
            async with _session(timeout) as session:
                async with session.get(url, params=_key_params(params)) as r:
                    if r.status in (401, 403):
                        raise ApiError(f"the API refused the request (HTTP {r.status})")
                    if r.status == 429 or r.status >= 500:
                        raise _Retry(f"the API answered HTTP {r.status}")
                    if r.status >= 400:
                        raise ApiError(f"the API answered HTTP {r.status}")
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


async def search(query: str, limit: int = None) -> list:
    """Results of the API for a name: a list of normalized items (movies first)."""
    if not CFG.enabled:
        raise ApiError("API_BASE is not set")
    limit = limit or CFG.limit
    data = await _request_json(search_url(), {CFG.query_param: query})
    items, seen = [], set()
    for raw in find_subjects(data):
        it = normalize(raw)
        if not it or it["id"] in seen:
            continue
        if CFG.movies_only and it["type"] == 2:
            continue
        seen.add(it["id"])
        items.append(it)
    items.sort(key=lambda i: i["type"] == 2)  # movies before series, otherwise the API's order
    return items[: limit * 3]


async def probe(query: str) -> dict:
    """For /apitest: what the API answered and what the bot understood of it (the key is never shown)."""
    data = await _request_json(search_url(), {CFG.query_param: query})
    rows = find_subjects(data)
    sample = rows[0] if rows else None
    mapped = normalize(sample) if sample else None
    return {
        "request": f"GET {search_url()}?{CFG.query_param}={query}",
        "top": (list(data.keys())[:15] if isinstance(data, dict) else type(data).__name__),
        "count": len(rows),
        "sample": json.dumps(sample, ensure_ascii=False, indent=1)[:1800] if sample else "",
        "mapped": {k: v for k, v in mapped.items() if k != "raw"} if mapped else None,
    }


async def resolve_url(item: dict) -> str:
    """The stream link of a result (/apiget items already carry a direct url)."""
    if item.get("url"):
        return item["url"]
    if item.get("id"):
        return stream_url(item["id"])
    raise ApiError("this result has no subjectId")


# ---------------------------------------------------------------- download
_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
_VIDEO_EXT = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts", ".flv", ".wmv", ".mpg", ".mpeg", ".3gp")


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
    """Seconds to wait after HTTP 429: the server's Retry-After, else 5, 10, 20, 40, 60, 60 ..."""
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


async def download(item: dict, on_progress=None) -> dict:
    """Downloads the stream of a result into API_TMP_DIR. Returns {path, name, size, mime}. The caller deletes the file.
    If the connection breaks, it continues from the last byte with an HTTP Range request (up to API_RETRIES times)."""
    import aiohttp

    max_bytes = CFG.max_mb * 1024 * 1024
    async with _SEM:  # NOTE: API_CONCURRENCY=1 is safest if the stream server rate limits (HTTP 429)  # only API_CONCURRENCY files at the same time, the others wait here
        url = await resolve_url(item)
        os.makedirs(CFG.tmp_dir, exist_ok=True)
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=CFG.stream_wait)
        path, name, ctype = None, None, ""
        done, total, last, attempt, busy = 0, 0, 0.0, 0, 0
        try:
            async with _session(timeout) as session:
                while True:
                    headers = {"Range": f"bytes={done}-"}
                    try:
                        async with session.get(url, headers=headers, params=_key_params(), allow_redirects=True) as r:
                            if r.status == 416 and done and total and done >= total:
                                break  # already complete
                            if r.status in (429, 502, 503, 504):
                                # the stream server is busy / rate limited: wait and try again
                                busy += 1
                                if busy > CFG.busy_retries:
                                    raise ApiError(f"the stream server is busy (HTTP {r.status}), "
                                                   f"tried {busy} times, please try again in a few minutes")
                                wait = _retry_after(r.headers.get("Retry-After"), busy)
                                log.info("Stream of %s: HTTP %s, waiting %ss (%d/%d)",
                                         item.get("id"), r.status, wait, busy, CFG.busy_retries)
                                if on_progress:
                                    try:
                                        await on_progress(done, total)
                                    except Exception:
                                        pass
                                await asyncio.sleep(wait)
                                continue
                            if r.status >= 400:
                                raise ApiError(f"the stream answered HTTP {r.status}")
                            if done and r.status != 206:
                                # server ignored the Range: start again from zero
                                done = 0
                                if path:
                                    open(path, "wb").close()
                            if path is None:
                                ctype = (r.headers.get("Content-Type") or "").lower()
                                if "text/html" in ctype or "application/json" in ctype:
                                    raise ApiError("the stream link did not return a video file")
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
                            raise aiohttp.ClientPayloadError(f"stream ended at {done}/{total}")
                        break
                    except (asyncio.TimeoutError, aiohttp.ClientError) as e:
                        attempt += 1
                        if attempt > CFG.retries:
                            raise
                        log.info("Stream of %s broke at %s (%s), resuming (%d/%d)",
                                 item.get("id"), human(done), type(e).__name__, attempt, CFG.retries)
                        await asyncio.sleep(min(2 * attempt, 10))
            if done == 0:
                raise ApiError("the stream sent an empty file")
        except BaseException as e:
            if path:
                try:
                    os.remove(path)
                except OSError:
                    pass
            if isinstance(e, asyncio.TimeoutError):
                raise ApiError(f"the stream sent no data for {CFG.stream_wait}s (tried {CFG.retries + 1} times)")
            if isinstance(e, aiohttp.ClientError):
                raise ApiError(f"download failed ({type(e).__name__})")
            raise
    return {"path": path, "name": name, "size": done, "mime": ctype}


def status() -> dict:
    """For /api (nothing secret)."""
    return {
        "enabled": CFG.enabled,
        "search": f"GET {search_url()}" if CFG.enabled else "",
        "query_param": CFG.query_param,
        "key": "set" if CFG.key else "not set",
        "fields": {"id": "subjectId", "title": "title", "stream": CFG.stream_path},
        "results_path": "data.results[*].subjects[*]",
        "url_template": stream_url("{id}").replace("%7Bid%7D", "{id}"),
        "max_mb": CFG.max_mb,
        "concurrency": CFG.concurrency,
        "limit": CFG.limit,
        "tmp_dir": CFG.tmp_dir,
    }
