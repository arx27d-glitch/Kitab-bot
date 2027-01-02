# ----------------------------------------------------------------------------
# START
# ----------------------------------------------------------------------------
async def notify_admins(text: str):
    for admin in list(ALL_ADMINS)[:5]:
        try:
            await app.send_message(admin, text)
        except Exception:
            pass


async def _startup_scan():
    try:
        found, last_id = await scan_db_channel(full=False)
        total = await store.count_files()
        text = (
            "🚀 <b>Bot Started</b>\n"
            + LINE
            + "\n"
            + quote(
                f"🔎 <b>New files indexed</b> : <b>{found}</b>\n"
                f"📁 <b>Total files in database</b> : <b>{total}</b>"
            )
        )
        if not store.persistent:
            text += "\n⚠️ MONGO_URI is not set, data may be lost on restart."
        log.info("Startup index: %s new files, total %s", found, total)
    except Exception as e:
        text = (
            f"❌ <b>Startup index failed</b>\n{esc(e)}\n\n"
            "Make the bot an admin in the DB channel, then run /index full."
        )
        log.error("Startup index failed: %s", e)
    await notify_admins(text)


async def set_menu_commands():
    """Commands shown in Telegram's command menu (when you tap /)."""
    user_cmds = [
        BotCommand("start", "Start the bot"),
        BotCommand("help", "How to use"),
        BotCommand("language", "Change language"),
        BotCommand("search", "Search a movie: /search name"),
        BotCommand("info", "Poster, rating and plot: /info name"),
        BotCommand("trending", "Bollywood, Hollywood, South, series ..."),
        BotCommand("new", "This year's releases, January to December"),
        BotCommand("dubbed", "Hindi dubbed releases of the year"),
        BotCommand("newsouth", "South Indian releases of the year"),
        BotCommand("bollywood", "Bollywood top 10"),
        BotCommand("hollywood", "Hollywood top 10"),
        BotCommand("south", "South Indian top 10"),
        BotCommand("request", "Request a movie: /request name"),
        BotCommand("myplan", "My plan and downloads"),
        BotCommand("refer", "Invite friends, get Premium"),
        BotCommand("latest", "Latest uploads"),
        BotCommand("random", "Surprise me with a movie"),
        BotCommand("watchlist", "My saved titles"),
        BotCommand("history", "My recent searches"),
        BotCommand("myrequests", "My pending requests"),
    ]
    admin_cmds = user_cmds + [
        BotCommand("admin", "Admin panel (buttons)"),
        BotCommand("stats", "Bot statistics"),
        BotCommand("broadcast", "Message everyone"),
        BotCommand("index", "Index the DB channel"),
        BotCommand("addchannel", "Add force-join channel"),
        BotCommand("delchannel", "Remove a channel"),
        BotCommand("channels", "List channels"),
        BotCommand("setstart", "Set start image"),
        BotCommand("delstart", "Remove start image"),
        BotCommand("admins", "List admins"),
        BotCommand("diag", "Check why files are not sending"),
        BotCommand("logs", "Send the logs to the log group"),
        BotCommand("ban", "Ban a user"),
        BotCommand("unban", "Unban a user"),
        BotCommand("ping", "Is the bot alive?"),
        BotCommand("sent", "Send a message/file to a user"),
        BotCommand("addpremium", "Give premium to a user"),
        BotCommand("delpremium", "Remove premium"),
        BotCommand("premiums", "List premium users"),
        BotCommand("requests", "Requests manager"),
        BotCommand("topsearch", "Most searched names"),
        BotCommand("trendmissing", "Released titles missing in the bot"),
    ]
    owner_cmds = admin_cmds + [
        BotCommand("addadmin", "Add an admin"),
        BotCommand("deladmin", "Remove an admin"),
        BotCommand("del", "Delete a file from the database"),
        BotCommand("dbset", "Set the database channel"),
        BotCommand("dups", "Find and delete duplicate files"),
        BotCommand("emoji", "Premium emoji settings"),
        BotCommand("aremojis", "One pack of all premium emoji of this bot"),
    ]
    try:
        await app.set_bot_commands(user_cmds)
        for admin in ALL_ADMINS:
            try:
                cmds = owner_cmds if admin in ADMINS else admin_cmds
                await app.set_bot_commands(cmds, scope=BotCommandScopeChat(admin))
            except Exception:
                pass  # may fail if the admin hasn't started the bot yet
    except Exception as e:
        log.warning("Could not set command menu: %s", e)


async def main():
    global BOT_USERNAME, DB_CHANNEL, _log_queue
    await store.init()
    if hasattr(store, "notify"):
        store.notify = notify_admins  # tells admins when a MongoDB gets full
    await load_admins()
    await load_premium()
    await load_latest()
    await pe_load()
    BANNED.update(int(x) for x in (await store.get_meta("banned", "")).split() if x.lstrip("-").isdigit())
    saved_db = await store.get_meta("db_channel", "")
    if saved_db.lstrip("-").isdigit():
        DB_CHANNEL = int(saved_db)  # channel chosen with /dbset wins over .env
    _known_users.update(await store.all_user_ids())
    # Telegram sometimes answers 500 RPC_CALL_FAIL while logging in: retry with a growing wait
    for attempt in range(1, 13):
        try:
            await app.start()
            break
        except (FloodWait, RPCError, OSError, asyncio.TimeoutError) as e:
            if isinstance(e, FloodWait):
                wait = int(e.value) + 1
            else:
                wait = min(20 * 2 ** (attempt - 1), 300)
            log.warning("Telegram login failed (%s: %s). Try %s/12, next try in %ss",
                        type(e).__name__, e, attempt, wait)
            if attempt == 12:
                raise
            try:
                await app.disconnect()
            except Exception:
                pass
            await asyncio.sleep(wait)
    BOT_USERNAME = (await app.get_me()).username or ""
    await pe_refresh()
    spawn(pe_loop())
    spawn(pe_autoload())
    spawn(ty_loop())
    spawn(expiry_loop())
    if POST_CHANNEL:
        await poster.resume(app, store, parse_chat(POST_CHANNEL), lambda t: search_text(t, "").split(), BOT_USERNAME)
    if POST_CHANNEL and TREND_HOUR >= 0:
        spawn(trending.loop(app, store, parse_chat(POST_CHANNEL), trending_items,
                            BOT_USERNAME, TREND_HOUR))
    await resolve_groups()
    _log_queue = asyncio.Queue(maxsize=2000)
    worker = asyncio.create_task(_log_worker())
    _tasks.add(worker)
    log.info("Bot started: @%s", BOT_USERNAME)
    log.info("Admins: %s", sorted(ALL_ADMINS))
    log.info("DB channel: %s", DB_CHANNEL)
    log.info("Log group: %s | Auto-reply group: %s", LOG_GROUP or "none", AUTO_GROUP or "none")
    log.info("Groups: commands work in every group where the bot is admin")
    log.info("Force-join channels: %s", [c["ref"] for c in await get_force_channels()])
    log.info("Auto-forward source groups: %s", SOURCE_GROUPS or "none")
    log.info("Database: %s", "MongoDB" if store.persistent else "SQLite")
    log.info(
        "Movie info: posters %s | exact name first %s | related results %s | premium users %s | free daily limit %s",
        "on" if POSTER_ON_SEARCH else "off", "on" if EXACT_FIRST else "off",
        "on" if FUZZY_SEARCH else "off", len(PREMIUM), FREE_DAILY_LIMIT or "none",
    )
    log.info("Auto-delete: %s", f"{AUTO_DELETE_SECONDS}s" if AUTO_DELETE_SECONDS > 0 else "off")
    log.info("NEW VERSION LOADED: premium UI (emoji + quote blocks), creator %s", CREATOR_NAME)
    log.info(
        "Premium emoji: mode %s | %s emoji ids saved | owner has Premium: %s | active: %s",
        PE.mode, len(PE.map), PE.owner_premium, PE.active,
    )
    await set_menu_commands()
    asyncio.create_task(trendlists.warm())  # load the trending lists in the background
    if AUTO_INDEX_ON_START:
        asyncio.create_task(_startup_scan())
    await idle()
    await moviedb.close()
    await app.stop()
