"""Tiny health web server (only starts when the host gives a PORT).

Why: Render (free web service), Koyeb, Replit, Back4app ... want a program that listens on $PORT,
otherwise they say "no open port" and stop the bot. Heroku worker / VPS / Docker need nothing: no PORT = no server.

Env variables (all optional):
    PORT                 set by the host itself. No PORT -> nothing starts.
    DISABLE_WEBSERVER    true = never start it
    KEEP_ALIVE_URL       public url of the service (Render sets RENDER_EXTERNAL_URL by itself).
                         The bot opens this url every 10 minutes so a free host does not put it to sleep.
"""
import asyncio
import logging
import os
from pathlib import Path

import aiohttp
from aiohttp import web

log = logging.getLogger("bookbot.web")
_tasks = set()


async def _keep_alive(url: str):
    await asyncio.sleep(60)
    while True:
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(url, timeout=aiohttp.ClientTimeout(total=20)) as r:
                    log.info("Keep-alive ping %s -> %s", url, r.status)
        except Exception as e:
            log.warning("Keep-alive ping failed (%s)", e)
        await asyncio.sleep(600)


async def start_if_needed():
    port = os.environ.get("PORT", "").strip()
    if not port.isdigit() or os.environ.get("DISABLE_WEBSERVER", "").strip().lower() in ("1", "true", "yes"):
        return None

    web_dir = Path(__file__).resolve().parent.parent / "web"

    async def ok(_request):
        return web.Response(text="MOVIE HUB bot is running")

    async def player(_request):
        return web.FileResponse(web_dir / "player.html")

    async def mini(_request):
        from . import bot  # username is known only after the bot has logged in
        if not bot.BOT_USERNAME:
            return web.Response(status=503, text="Bot start ho raha hai, thodi der me try karo")
        html = (web_dir / "app.html").read_text(encoding="utf-8")
        return web.Response(text=html.replace("__BOT__", bot.BOT_USERNAME), content_type="text/html")

    app = web.Application()
    app.router.add_get("/", player)
    app.router.add_get("/app", mini)
    app.router.add_get("/health", ok)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(port)).start()
    log.info("Health web server is listening on port %s", port)

    url = (os.environ.get("KEEP_ALIVE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").strip()
    if url:
        task = asyncio.create_task(_keep_alive(url))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    return runner
