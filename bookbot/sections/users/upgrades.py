# ----------------------------------------------------------------------------
# UPGRADES: watchlist alerts, premium expiry reminder, /insights
# ----------------------------------------------------------------------------
from . import i18n_upgrades  # noqa: F401  (21 languages ke texts jodta hai)

_wl_told: dict = {}  # (user, title) -> last alert; ek series ki kai files par ek hi message
EXPIRY_WARN_DAYS = 3


async def notify_watchers(msg_id: int, title: str):
    """Nayi file aayi: jinki watchlist mein ye naam hai unko message."""
    key = moviedb.title_key(title)
    if not key:
        return
    for meta_key in await store.meta_keys("wl:"):
        try:
            uid = int(meta_key[3:])
            if uid in BANNED or time.time() - _wl_told.get((uid, key), 0) < 6 * 3600:
                continue
            if not any(moviedb.title_key(str(t)) == key for t in await meta_list(meta_key)):
                continue
            _wl_told[(uid, key)] = time.time()
            lang = await lang_of_id(uid)
            kb = InlineKeyboardMarkup([[btn(f"📥 {tr(lang, 'b_getfile')}", GREEN, callback_data=f"get|{msg_id}")]])
            await app.send_message(uid, "❤️ " + tr(lang, "wl_new", name=esc(title[:150])), reply_markup=kb)
            await asyncio.sleep(0.1)
        except FloodWait as e:
            _wl_told.pop((uid, key), None)
            await asyncio.sleep(e.value + 1)
        except Exception as e:
            log.info("Watchlist alert failed for %s (%s)", meta_key, e)


async def warn_expiring():
    for uid, until in list(PREMIUM.items()):
        if not 0 < until - time.time() <= EXPIRY_WARN_DAYS * 86400:
            continue
        if await store.get_meta(f"exp_told:{uid}") == str(int(until)):
            continue
        try:
            await app.send_message(uid, "💎 " + tr(await lang_of_id(uid), "exp_soon", date=fmt_date(until)))
            await store.set_meta(f"exp_told:{uid}", str(int(until)))
        except Exception as e:
            log.info("Expiry reminder failed for %s (%s)", uid, e)


async def expiry_loop():
    while True:
        try:
            await warn_expiring()
        except Exception as e:
            log.warning("Expiry check failed (%s)", e)
        await asyncio.sleep(6 * 3600)


async def _counts(key: str) -> dict:
    try:
        return json.loads(await store.get_meta(key) or "{}")
    except ValueError:
        return {}


async def count_new_user():
    key = "nu:" + time.strftime("%Y-%m-%d")
    await store.set_meta(key, str(int(await store.get_meta(key, "0")) + 1))


async def count_miss(query: str):
    misses = await _counts("misses")
    q = " ".join(query.lower().split())[:60]
    misses[q] = misses.get(q, 0) + 1
    if len(misses) > 500:
        misses = dict(sorted(misses.items(), key=lambda kv: -kv[1])[:300])
    await store.set_meta("misses", json.dumps(misses))


async def insights_text() -> str:
    days = [time.strftime("%Y-%m-%d", time.localtime(time.time() - i * 86400)) for i in range(6, -1, -1)]
    new = [int(await store.get_meta("nu:" + d, "0")) for d in days]
    top = max(new) or 1
    chart = "\n".join(f"<code>{d[5:]} {'▇' * round(n * 10 / top)}</code> {n}" for d, n in zip(days, new))
    misses = sorted((await _counts("misses")).items(), key=lambda kv: -kv[1])[:10]
    refs = []
    for k in await store.meta_keys("ref_count:"):
        refs.append((int(await store.get_meta(k, "0")), k.split(":")[1]))
    text = f"📊 <b>Insights</b>\n{LINE}\n👥 <b>New users (7 days)</b>\n{chart}"
    text += "\n\n🔴 <b>Searches with no result</b>\n" + ("\n".join(f"{n}× {esc(q)}" for q, n in misses) or "none")
    text += "\n\n🎁 <b>Top referrers</b>\n" + ("\n".join(f"<code>{u}</code>: {n}" for n, u in sorted(refs, reverse=True)[:5]) or "none")
    return text


@app.on_message(filters.command("insights") & admin_place & admin_filter)
@safe
async def insights_cmd(_, m: Message):
    await m.reply(await insights_text(), quote=True)


