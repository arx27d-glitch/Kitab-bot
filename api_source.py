"""api_source.py - one more source of video files for the bot: the API of a website.

bot.py uses this file. It does the talking with the API (search, the right fields of the answer, download).
It needs no new library: only aiohttp, which the bot already uses.

Everything is set with variables (Railway variables / .env). Only API_BASE is required:

  API_BASE            https://example.com/api/v1            the API (without the endpoint)
  API_SEARCH_PATH     /v1/search                            endpoint of the search (default /v1/search)
  API_QUERY_PARAM     q                                  name of the search word (q, query, search, s ...)
  API_METHOD          GET                                GET (default) or POST (the query goes as JSON)
  API_LIMIT           8                                  how many results the user sees (max 10)
  API_LIMIT_PARAM     limit                              (optional) the API's own limit parameter

  API_KEY             your-key                           (optional) the key of your API
  API_KEY_HEADER      X-API-Key                          header that carries the key (default X-API-Key)
  API_KEY_PREFIX      Bearer                             (optional) text before the key, e.g. "Bearer "
  API_KEY_PARAM       apikey                             (optional) send the key as ?apikey=... instead of a header
  API_HEADERS         {"Referer": "https://example.com"} (optional) more headers as JSON

  Where things are in the answer of the API. All optional: the file tries the usual names by itself
  (title / name, url / download_url / file_url / link, size / file_size, id / slug ...). Use the dot path
  when your API is different, e.g. API_RESULTS_PATH=data.items  API_F_URL=files.0.link
  API_RESULTS_PATH, API_F_ID, API_F_TITLE, API_F_URL, API_F_SIZE, API_F_THUMB, API_F_QUALITY, API_F_YEAR

  If a result has only an id and the file link is another request:
  API_URL_TEMPLATE    https://example.com/api/download/{id}
  API_RESOLVE_JSON    true      the template answers with JSON that contains the real link (API_F_URL = its place)

  Downloads:
  API_MAX_MB          1900       bigger files are refused (Telegram bots can upload up to 2000 MB)
  API_CONCURRENCY     2          how many files are downloaded at the same time
  API_TIMEOUT         30         seconds for a search request
  API_TMP_DIR         downloads_api   temporary folder (files are deleted after the upload)
  API_KEEP_NAME       false      true = keep the file name of the server, false = "Title (Year) Quality.ext"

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
import time
from urllib.parse import unquote, urljoin, urlparse

log = logging.getLogger("bookbot.api")


class ApiError(Exception):
    """An error with a text that is fine to show to the owner."""


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)) or default)
    except ValueError:
        return default


def _bool(name: str, default: str) -> bool:
    return _env(name, default).lower() in ("1", "true", "yes", "on")


# the usual names, tried in this order when the field is not set with API_F_...
TITLE_KEYS = ("title", "name", "video_title", "movie_name", "file_name", "filename", "original_title", "caption")
URL_KEYS = (
    "download_url", "downloadUrl", "download", "file_url", "fileUrl", "direct_link", "directLink", "video_url",
    "videoUrl", "stream_url", "streamUrl", "mp4", "src", "source", "file", "url", "link",
)
ID_KEYS = ("id", "_id", "uuid", "video_id", "videoId", "file_id", "fileId", "slug", "code", "key")
SIZE_KEYS = ("size", "file_size", "filesize", "fileSize", "bytes", "length")
THUMB_KEYS = ("thumbnail", "thumb", "poster", "poster_url", "thumbnail_url", "image", "cover", "img")
QUALITY_KEYS = ("quality", "resolution", "res", "format")
YEAR_KEYS = ("year", "release_year", "releaseYear")
LIST_KEYS = ("results", "data", "items", "videos", "files", "movies", "list", "response", "result", "hits", "docs", "content", "records", "entries")


class Config:
    def __init__(self):
        self.base = _env("API_BASE").rstrip("/")
        self.search_path = _env("API_SEARCH_PATH", "/v1/search")
        self.query_param = _env("API_QUERY_PARAM", "q")
        self.method = _env("API_METHOD", "GET").upper()
        self.limit_param = _env("API_LIMIT_PARAM")
        self.limit = min(max(_int("API_LIMIT", 8), 1), 10)
        self.key = _env("API_KEY")
        self.key_header = _env("API_KEY_HEADER", "X-API-Key")
        self.key_prefix = os.environ.get("API_KEY_PREFIX", "")  # keeps a space at its end ("Bearer ")
        if self.key_prefix and not self.key_prefix.endswith(" ") and self.key_prefix.strip().lower() == "bearer":
            self.key_prefix = self.key_prefix.strip() + " "
        self.key_param = _env("API_KEY_PARAM")
        try:
            self.headers = json.loads(_env("API_HEADERS") or "{}")
        except ValueError:
            log.warning("API_HEADERS is not valid JSON, ignored")
            self.headers = {}
        self.results_path = _env("API_RESULTS_PATH")
        self.fields = {n: _env("API_F_" + n.upper()) for n in ("id", "title", "url", "size", "thumb", "quality", "year")}
        self.url_template = _env("API_URL_TEMPLATE")
        self.resolve_json = _bool("API_RESOLVE_JSON", "false")
        self.max_mb = _int("API_MAX_MB", 1900)
        self.concurrency = max(_int("API_CONCURRENCY", 2), 1)
        self.timeout = _int("API_TIMEOUT", 30)
        self.tmp_dir = _env("API_TMP_DIR", "downloads_api")
        self.keep_name = _bool("API_KEEP_NAME", "false")
        self.user_agent = _env("API_USER_AGENT", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36")

    @property
    def enabled(self) -> bool:
        return bool(self.base) or self.search_path.startswith("http")


CFG = Config()
_SEM = asyncio.Semaphore(CFG.concurrency)


def enabled() -> bool:
    return CFG.enabled


# ---------------------------------------------------------------- reading the answer of the API
def dig(obj, path: str):
    """dig({'a': {'b': [1, 2]}}, 'a.b.1') -> 2"""
    for part in (path or "").split("."):
        if part == "":
            continue
        if isinstance(obj, list) and part.lstrip("-").isdigit():
            try:
                obj = obj[int(part)]
            except IndexError:
                return None
        elif isinstance(obj, dict):
            obj = obj.get(part)
        else:
            return None
    return obj


def first(raw: dict, keys) -> object:
    """The first usable value among the usual key names (small / capital letters do not matter)."""
    lower = {str(k).lower(): v for k, v in raw.items()}
    for k in keys:
        v = raw.get(k, lower.get(k.lower()))
        if isinstance(v, (str, int, float)) and str(v).strip() not in ("", "None", "null"):
            return v
    return ""


def find_list(data, path: str = ""):
    """The list of results inside the answer."""
    if path:
        found = dig(data, path)
        return found if isinstance(found, list) else []
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in LIST_KEYS:
            v = data.get(key)
            if isinstance(v, list):
                return v
            if isinstance(v, dict):
                for k2 in LIST_KEYS:
                    if isinstance(v.get(k2), list):
                        return v[k2]
        for v in data.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return v
    return []


_UNITS = {"b": 1, "kb": 1024, "mb": 1024 ** 2, "gb": 1024 ** 3, "tb": 1024 ** 4}


def parse_size(value) -> int:
    """12345 / '12345' / '1.5 GB' -> bytes"""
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


def normalize(raw: dict):
    """One result of the API -> {id, key, title, url, size, thumb, quality, year, raw}. None when it has no title."""
    if not isinstance(raw, dict):
        return None
    f = CFG.fields

    def pick(name, keys):
        if f[name]:
            v = dig(raw, f[name])
            return v if isinstance(v, (str, int, float)) else ""
        return first(raw, keys)

    title = re.sub(r"\s+", " ", str(pick("title", TITLE_KEYS) or "")).strip()
    if not title:
        return None
    url = str(pick("url", URL_KEYS) or "").strip()
    if url and not url.startswith(("http://", "https://")):
        url = urljoin((CFG.base or "") + "/", url)
    item = {
        "id": str(pick("id", ID_KEYS) or "").strip(),
        "title": title,
        "url": url,
        "size": parse_size(pick("size", SIZE_KEYS)),
        "thumb": str(pick("thumb", THUMB_KEYS) or ""),
        "quality": str(pick("quality", QUALITY_KEYS) or "").strip()[:12],
        "year": str(pick("year", YEAR_KEYS) or "").strip()[:4],
        "raw": raw,
    }
    stable = item["id"] or url or title
    item["key"] = hashlib.md5(stable.encode("utf-8")).hexdigest()[:12]
    if not item["id"]:
        item["id"] = item["key"]
    return item


# ---------------------------------------------------------------- talking to the API
def search_url() -> str:
    if CFG.search_path.startswith("http"):
        return CFG.search_path
    return CFG.base + "/" + CFG.search_path.lstrip("/")


def _headers() -> dict:
    h = {"User-Agent": CFG.user_agent, "Accept": "application/json, */*"}
    h.update({str(k): str(v) for k, v in CFG.headers.items()})
    if CFG.key and not CFG.key_param:
        h[CFG.key_header] = f"{CFG.key_prefix}{CFG.key}"
    return h


async def _request_json(url: str, params: dict = None, method: str = "GET"):
    import aiohttp  # imported here: the bot starts even when this file is only read, not used

    params = dict(params or {})
    if CFG.key and CFG.key_param:
        params[CFG.key_param] = CFG.key
    timeout = aiohttp.ClientTimeout(total=CFG.timeout)
    try:
        async with aiohttp.ClientSession(headers=_headers(), timeout=timeout) as session:
            request = session.post(url, json=params) if method == "POST" else session.get(url, params=params)
            async with request as r:
                if r.status in (401, 403):
                    raise ApiError(f"the API refused the request (HTTP {r.status}), check API_KEY and the header name")
                if r.status >= 400:
                    raise ApiError(f"the API answered HTTP {r.status}")
                try:
                    return await r.json(content_type=None)
                except Exception:
                    raise ApiError("the answer of the API is not JSON")
    except asyncio.TimeoutError:
        raise ApiError("the API did not answer in time")
    except aiohttp.ClientError as e:
        raise ApiError(f"could not connect to the API ({type(e).__name__})")


async def search(query: str, limit: int = None) -> list:
    """Results of the API for a name: a list of normalized items."""
    if not CFG.enabled:
        raise ApiError("API_BASE is not set")
    limit = limit or CFG.limit
    params = {CFG.query_param: query}
    if CFG.limit_param:
        params[CFG.limit_param] = limit * 2  # the bot filters by name afterwards, so ask for a few more
    data = await _request_json(search_url(), params, CFG.method)
    items = [i for i in (normalize(r) for r in find_list(data, CFG.results_path)) if i]
    return items[: max(limit * 3, limit)]


async def probe(query: str) -> dict:
    """For /apitest: what the API answered and what the bot understood of it (the key is never shown)."""
    params = {CFG.query_param: query}
    if CFG.limit_param:
        params[CFG.limit_param] = CFG.limit
    data = await _request_json(search_url(), params, CFG.method)
    rows = find_list(data, CFG.results_path)
    sample = rows[0] if rows and isinstance(rows[0], dict) else None
    mapped = normalize(sample) if sample else None
    return {
        "request": f"{CFG.method} {search_url()}?{CFG.query_param}={query}",
        "top": (list(data.keys())[:15] if isinstance(data, dict) else f"a list of {len(data)}" if isinstance(data, list) else type(data).__name__),
        "count": len(rows),
        "sample": json.dumps(sample, ensure_ascii=False, indent=1)[:1800] if sample else "",
        "mapped": {k: v for k, v in mapped.items() if k != "raw"} if mapped else None,
    }


async def resolve_url(item: dict) -> str:
    """The link of the video file of a result."""
    if item.get("url") and not CFG.resolve_json:
        return item["url"]
    if CFG.url_template:
        link = CFG.url_template.replace("{id}", item["id"])
        if not link.startswith("http"):
            link = urljoin((CFG.base or "") + "/", link)
        if not CFG.resolve_json:
            return link
        data = await _request_json(link, {}, "GET")
        found = dig(data, CFG.fields["url"]) if CFG.fields["url"] else (first(data, URL_KEYS) if isinstance(data, dict) else "")
        if not found:
            raise ApiError("the API did not return a file link (set API_F_URL)")
        return urljoin((CFG.base or "") + "/", str(found))
    if item.get("url"):
        return item["url"]
    raise ApiError("this result has no file link (set API_F_URL or API_URL_TEMPLATE)")


# ---------------------------------------------------------------- download
_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
_VIDEO_EXT = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts", ".flv", ".wmv", ".mpg", ".mpeg", ".3gp")


def sanitize(name: str, limit: int = 120) -> str:
    return re.sub(r"\s+", " ", _BAD_NAME.sub(" ", name or "")).strip(" .")[:limit]


def file_name_for(item: dict, url: str, headers) -> str:
    """'Pathaan (2023) 1080p.mkv' - the title of the API, with the extension of the real file."""
    ext, server_name = "", ""
    disp = headers.get("Content-Disposition", "") if headers else ""
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)|filename=\"?([^\";]+)\"?", disp, re.I)
    if m:
        server_name = unquote((m.group(1) or m.group(2) or "").strip())
    if not server_name:
        server_name = unquote(os.path.basename(urlparse(url).path))
    ext = os.path.splitext(server_name)[1].lower()
    if ext not in _VIDEO_EXT:
        ext = (mimetypes.guess_extension(((headers or {}).get("Content-Type", "") or "").split(";")[0].strip()) or "").lower()
        ext = ext if ext in _VIDEO_EXT else ".mp4"
    if CFG.keep_name and server_name:
        return sanitize(os.path.splitext(server_name)[0]) + ext
    base = item["title"] + (f" ({item['year']})" if item.get("year") and item["year"] not in item["title"] else "")
    if item.get("quality") and item["quality"].lower() not in base.lower():
        base += f" {item['quality']}"
    return (sanitize(base) or "video") + ext


async def download(item: dict, on_progress=None) -> dict:
    """Downloads the video of a result into API_TMP_DIR. Returns {path, name, size, mime}. The caller deletes the file."""
    import aiohttp

    max_bytes = CFG.max_mb * 1024 * 1024
    async with _SEM:  # only API_CONCURRENCY files at the same time, the others wait here
        url = await resolve_url(item)
        os.makedirs(CFG.tmp_dir, exist_ok=True)
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=180)
        try:
            async with aiohttp.ClientSession(headers=_headers(), timeout=timeout) as session:
                async with session.get(url, allow_redirects=True) as r:
                    if r.status >= 400:
                        raise ApiError(f"the file server answered HTTP {r.status}")
                    ctype = (r.headers.get("Content-Type") or "").lower()
                    if "text/html" in ctype:
                        raise ApiError("the link is a web page, not a video file")
                    total = int(r.headers.get("Content-Length") or 0) or int(item.get("size") or 0)
                    if total and total > max_bytes:
                        raise ApiError(f"the file is {human(total)}, the limit is {CFG.max_mb} MB")
                    free = shutil.disk_usage(CFG.tmp_dir).free
                    if total and free < total * 1.05 + 50 * 1024 * 1024:
                        raise ApiError("not enough free disk space on the server")
                    name = file_name_for(item, str(r.url), r.headers)
                    path = os.path.join(CFG.tmp_dir, f"{int(time.time() * 1000)}_{name}")
                    done, last = 0, 0.0
                    try:
                        with open(path, "wb") as f:
                            async for chunk in r.content.iter_chunked(1024 * 1024):
                                done += len(chunk)
                                if done > max_bytes:
                                    raise ApiError(f"the file is bigger than the limit of {CFG.max_mb} MB")
                                f.write(chunk)
                                now = time.time()
                                if on_progress and now - last >= 3:
                                    last = now
                                    await on_progress(done, total)
                        if done == 0:
                            raise ApiError("the file server sent an empty file")
                    except BaseException:
                        try:
                            os.remove(path)
                        except OSError:
                            pass
                        raise
        except asyncio.TimeoutError:
            raise ApiError("the file server did not answer in time")
        except aiohttp.ClientError as e:
            raise ApiError(f"download failed ({type(e).__name__})")
    return {"path": path, "name": name, "size": done, "mime": ctype}


def status() -> dict:
    """For /api (nothing secret)."""
    return {
        "enabled": CFG.enabled,
        "search": f"{CFG.method} {search_url()}" if CFG.enabled else "",
        "query_param": CFG.query_param,
        "key": "set" if CFG.key else "not set",
        "fields": {k: v for k, v in CFG.fields.items() if v},
        "results_path": CFG.results_path or "auto",
        "url_template": CFG.url_template,
        "max_mb": CFG.max_mb,
        "concurrency": CFG.concurrency,
        "limit": CFG.limit,
        "tmp_dir": CFG.tmp_dir,
    }
