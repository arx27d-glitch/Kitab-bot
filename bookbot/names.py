"""Caption se saaf naam: 'Khiladi 786 1080p Hindi WEB-DL | Join @x https://..' -> 'Khiladi 786 1080p Hindi'."""
import re
import unicodedata

_URL = re.compile(
    r"(?:https?://|tg://|www\.|t\.me/|telegram\.me/)\S*"
    r"|\b[\w-]+\.(?:com|net|org|xyz|site|club|link|info|cc)\b(?:/\S*)?", re.I)
_MENTION = re.compile(r"@\w+")
_PROMO = re.compile(
    r"^(?:join\s+(?:us|our|my|now|channel|group|here|for)|subscribe|powered\s+by|uploaded\s+by|"
    r"share\s+(?:and|&)|follow\s+us|for\s+more|request\s+(?:group|here)|download\s+from)\b", re.I)
_LABEL = re.compile(r"^(?:file\s*name|movie\s*name|movie|title|name)\s*[:=\-]+\s*", re.I)
_JUNK = re.compile(
    r"(?<![a-z0-9])(?:web[\s\-]?dl|web[\s\-]?rip|hd[\s\-]?rip|blu[\s\-]?ray|br[\s\-]?rip|dvd[\s\-]?rip|hdtv|"
    r"pre[\s\-]?dvd|hdcam|x\s?26[45]|h\s?26[45]|hevc|10\s?bit|aac(?:\s?\d\.\d)?|ddp?\s?\d\.\d|esubs?|msubs?|"
    r"\d+(?:\.\d+)?\s?[gm]b|mkv|mp4|avi)(?![a-z0-9])", re.I)
_QUALITY = r"2160p|1440p|1080p|720p|576p|480p|360p|240p|4k"
_LANG = (r"hindi|english|tamil|telugu|malayalam|kannada|bengali|bangla|marathi|punjabi|gujarati|bhojpuri|urdu|"
         r"odia|dual\s?audio|multi\s?audio")
_EPISODE = r"s\d{1,2}\s?e\d{1,3}|s\d{1,2}|(?:season|episode|part|ep)\s?\d{1,3}"
_ANCHOR = re.compile(rf"(?<![a-z0-9])(?:{_QUALITY}|{_LANG}|{_EPISODE})(?![a-z0-9])", re.I)
_STRONG = re.compile(rf"(?<![a-z0-9])(?:{_QUALITY}|(?:19|20)\d\d)(?![a-z0-9])", re.I)
_ONLY_TAGS = re.compile(rf"(?:{_QUALITY}|{_LANG}|full|hd|movie|[\W_])+", re.I)
_EXT = re.compile(r"\.(mkv|mp4|avi|mov|webm|pdf|epub|mobi|azw3|docx?|pptx?|txt|zip|rar|7z|mp3|m4a|flac)$", re.I)


def _clean_line(line: str) -> str:
    had_link = bool(_URL.search(line) or _MENTION.search(line))
    s = _MENTION.sub(" ", _URL.sub(" ", line))
    # emoji / decoration hata do (Hindi matra waise hi rahti hai)
    s = "".join(" " if unicodedata.category(c) in ("So", "Sk", "Cs", "Co") or c in "\ufe0f|•»«<>*~`" else c for c in s)
    s = _EXT.sub("", s.strip())
    s = re.sub(r"(?<!\d)\.|\.(?!\d)|_+|(?<=\d{3})\.(?=\d)|(?<=\dp)\.", " ", s)  # 5.1 bacha rehta hai
    s = _JUNK.sub(" ", s)
    s = re.sub(r"[\[\(\{]\s*[\]\)\}]", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" -–—:=,.+#")
    s = _LABEL.sub("", s)
    if _PROMO.search(s) or (had_link and re.match(r"(?i)^(join|channel|group)\b", s)):
        return ""
    if _STRONG.search(s):  # quality/year ho to aakhri quality/language ke baad sab kaat do
        anchors = list(_ANCHOR.finditer(s))
        if anchors:
            end = anchors[-1].end()
            tail = s[end:]
            s = s[:end] + (tail[0] if tail.startswith((")", "]")) else "")
    return s.strip(" -–—:=,.+#[({")


def caption_title(caption: str) -> str:
    for line in (caption or "").splitlines():
        s = _clean_line(line)
        if s and any(c.isalnum() for c in s) and not _ONLY_TAGS.fullmatch(s):
            return s[:200]
    return ""


def best_title(title: str, caption: str) -> str:
    """Caption wala naam (+ file ka extension). Caption bekar ho to file name saaf karke."""
    m = _EXT.search(title or "")
    ext = m.group(0).lower() if m else ""
    name = caption_title(caption) or _clean_line(title or "")
    return (name + ext) if name else (title or "")
