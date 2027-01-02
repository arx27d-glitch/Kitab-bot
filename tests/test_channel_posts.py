"""Channel post features ke tests. Chalane ka tarika: python -m unittest discover tests
Telegram aur internet ki zaroorat nahi (sab nakli hai)."""
import asyncio
import sys
import types
import unittest
from datetime import date, timedelta


def _stub(name, **attrs):
    try:
        __import__(name)
    except ImportError:
        module = types.ModuleType(name)
        module.__dict__.update(attrs)
        sys.modules[name] = module


class _Obj:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.__dict__.update(kwargs)


class _Button:
    def __init__(self, text, **kwargs):
        self.text = text
        self.__dict__.update(kwargs)


class _Markup:
    def __init__(self, rows):
        self.inline_keyboard = rows


_stub("pyrogram")
_stub("pyrogram.errors", FloodWait=type("FloodWait", (Exception,), {}),
      MessageNotModified=type("MessageNotModified", (Exception,), {}))
_stub("pyrogram.types", InlineKeyboardButton=_Button, InlineKeyboardMarkup=_Markup, InputMediaPhoto=_Obj)
_stub("aiohttp", ClientSession=_Obj, ClientTimeout=_Obj, ClientError=Exception)
_stub("yarl", URL=str)

from bookbot import episodes, moviedb, post_buttons, poster, trendlists  # noqa: E402


class Store:
    def __init__(self):
        self.meta, self.files = {}, []

    async def get_meta(self, key, default=""):
        return self.meta.get(key, default)

    async def set_meta(self, key, value):
        self.meta[key] = value

    async def meta_keys(self, prefix):
        return [k for k in self.meta if k.startswith(prefix)]

    async def find(self, words):
        return [(i, name, 1) for i, name in enumerate(self.files)]

    async def get_file(self, i):
        return {"file_name": self.files[i], "caption": ""}


class App:
    def __init__(self):
        self.posts, self.edits, self.deleted = [], [], []

    async def send_message(self, chat, text, reply_markup=None):
        self.posts.append((chat, text, reply_markup))
        return types.SimpleNamespace(id=len(self.posts))

    async def edit_message_text(self, chat, msg_id, text, reply_markup=None):
        self.edits.append(text)

    async def delete_messages(self, chat, msg_id):
        self.deleted.append(msg_id)


class ChannelPostTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store, self.app = Store(), App()
        poster._timers.clear()
        poster._lock = asyncio.Lock()
        poster.WAIT = 0.01

        async def lookup(*args, **kwargs):
            return {"genres": ["Crime"]}

        async def tvmaze(url, **kwargs):
            ages = {1: 200, 2: 193, 3: 186, 4: 7, 5: 0}
            return {"name": "Show", "_embedded": {"episodes": [
                {"season": 1, "number": n, "airdate": str(date.today() - timedelta(days=d))}
                for n, d in ages.items()]}}

        moviedb.lookup, moviedb._get_json = lookup, tvmaze

    async def upload(self, *names):
        for name in names:
            self.store.files.append(name)
            poster.queue(self.app, self.store, 1, name, lambda t: [], "bot")
        await self.settle()

    async def settle(self):
        await asyncio.gather(*[task for task, _job in poster._timers.values()], return_exceptions=True)

    def test_episode_numbers(self):
        self.assertEqual(episodes.episodes_in("Show S01E05 720p"), {5})
        self.assertEqual(episodes.episodes_in("Show S01E01-E04 720p"), {1, 2, 3, 4})
        self.assertEqual(episodes.episodes_in("Show S01 Episode 7"), {7})
        self.assertEqual(episodes.ep_label({1, 2, 3, 5}), "E01–E03, E05")

    async def test_new_episode_gets_own_post(self):
        await self.upload("Show S01E05 720p.mkv", "Show S01E05 1080p.mkv")
        self.assertEqual(len(self.app.posts), 1)
        self.assertIn("NEW EPISODE", self.app.posts[0][1])

    async def test_bulk_upload_gets_one_post(self):
        await self.upload(*[f"Show S01E0{n} 720p.mkv" for n in range(1, 6)])
        self.assertEqual(len(self.app.posts), 1)
        self.assertIn("E01–E05", self.app.posts[0][1])

    async def test_old_episode_gets_normal_post(self):
        await self.upload("Show S01E01 720p.mkv")
        self.assertNotIn("NEW EPISODE", self.app.posts[0][1])

    async def test_auto_post_off(self):
        self.store.meta["post_auto"] = "off"
        await self.upload("Film 2020 720p.mkv")
        self.assertEqual(self.app.posts, [])

    async def test_footer_and_buttons(self):
        self.store.meta["post_footer"] = "Join <us>"
        await self.upload("Film 2020 720p.mkv")
        _chat, text, markup = self.app.posts[0]
        self.assertIn("Join &lt;us&gt;", text)
        labels = [b.text for row in markup.inline_keyboard for b in row]
        self.assertEqual(labels, ["📥 Download Now", "720p", "🎞 Trailer", "📤 Share", "👍 0", "👎 0"])

    async def test_preview_saves_nothing(self):
        self.store.files.append("Film 2020 720p.mkv")
        await poster.post_now(self.app, self.store, 1, "Film", "2020", lambda t: [], "bot", preview=99)
        self.assertEqual(self.app.posts[0][0], 99)
        self.assertEqual(self.store.meta, {})

    async def test_vote_changes_not_duplicates(self):
        await post_buttons.vote(self.store, 1, 7, "u")
        votes = await post_buttons.vote(self.store, 1, 7, "d")
        self.assertEqual([b.text for b in post_buttons.vote_row(votes)], ["👍 0", "👎 1"])

    async def test_pending_post_survives_restart(self):
        self.store.files.append("Film 2020 720p.mkv")
        self.store.meta["pq:film|"] = '{"base": "Film", "year": "2020", "eps": []}'
        await poster.resume(self.app, self.store, 1, lambda t: [], "bot")
        await self.settle()
        self.assertEqual(len(self.app.posts), 1)
        self.assertEqual(self.store.meta["pq:film|"], "")

    async def test_delete_post(self):
        await self.upload("Film 2020 720p.mkv")
        self.assertEqual(await poster.delete_posts(self.app, self.store, 1, "Film"), (1, 0))
        self.assertEqual(self.app.deleted, [1])


if __name__ == "__main__":
    unittest.main()
