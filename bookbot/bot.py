"""Bot ka entry point. Code bookbot/sections/ mein hai.

Sab files ek hi namespace mein, isi order mein chalti hain (handlers ka order matter karta hai).
Isliye ye alag-alag import hone wale modules nahi hain. Nayi file banao to PARTS mein jodo.
"""
import os as _os

_ROOT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "sections")

PARTS = (
    "core/config.py",  # Imports aur settings (env)
    "core/helpers.py",  # Common helpers
    "users/access.py",  # Admins, premium, refer
    "users/language_ui.py",  # Language, texts, buttons, force join
    "ui/premium_emoji.py",  # Premium emoji
    "files/indexing.py",  # Indexing, auto forward, mirror
    "users/commands.py",  # User commands
    "admin/commands.py",  # Admin commands aur panel
    "admin/tools.py",  # /sent, groups, logs, ban, diag, /del, /dbset
    "users/upgrades.py",  # Watchlist alert, expiry reminder, insights
    "users/premium_requests.py",  # Premium plan, requests
    "discover/info_trending.py",  # Movie info, trending
    "users/extras.py",  # Watchlist, history, reports
    "discover/trending_years.py",  # Trending by year
    "admin/managers.py",  # Requests aur file manager
    "search/search.py",  # Search
    "search/callbacks.py",  # Button callbacks
    "core/startup.py",  # Bot start
)


def _read(part: str) -> str:
    with open(_os.path.join(_ROOT, part), encoding="utf-8") as f:
        return f.read()


def bot_source() -> str:
    """Poora source ek saath (emoji scan ke liye)."""
    return "".join(map(_read, PARTS))


for _part in PARTS:
    exec(compile(_read(_part), _os.path.join(_ROOT, _part), "exec"), globals())
