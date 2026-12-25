"""Ishga tushirish: python -m app.main"""
import asyncio
import logging
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import api, bot, config, db

log = logging.getLogger("wlink")


def seed_demo() -> None:
    demo = [(-101, "Aziza", 41.3155, 69.2790), (-102, "Bekzod", 41.3050, 69.2550), (-103, "Dilnoza", 41.3260, 69.2480)]
    for uid, name, lat, lon in demo:
        db.upsert_user(uid, name, None)
        db.set_handle(uid, name.lower() + "_demo")
        db.set_visible(uid, True)
        db.set_exact(uid, name == "Aziza")
        db.save_location(uid, lat, lon, 20)
    db.touch(-101)
    db.befriend(-101, -103)


async def purge_loop() -> None:
    while True:
        db.purge_old_locations()
        db.reset_weekly_views()
        await asyncio.sleep(60)


def log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception():
        log.error("Fon vazifasi to'xtadi (token yoki internetni tekshiring): %s", task.exception())


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.connect(config.DB_PATH)
    tasks = [asyncio.create_task(purge_loop())]
    if config.DEV_MODE:
        seed_demo()
        log.warning("BOT_TOKEN yo'q: demo rejim, http://127.0.0.1:%s", config.PORT)
    else:
        tasks.append(asyncio.create_task(bot.run()))
    for t in tasks:
        t.add_done_callback(log_failure)
    yield
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    if bot.bot:
        await bot.bot.session.close()
    db.con.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(api.router)
app.mount("/", StaticFiles(directory=config.ROOT / "web", html=True))

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    # Odatda faqat lokal manzil: tashqariga https tunnel yoki reverse proxy orqali chiqadi.
    uvicorn.run(app, host=config.HOST, port=config.PORT)
