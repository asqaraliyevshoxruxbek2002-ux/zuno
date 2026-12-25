import logging
from html import escape

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton as Btn, InlineKeyboardMarkup, MenuButtonWebApp, Message, WebAppInfo,
)

from . import config, db

log = logging.getLogger(__name__)
router = Router()
router.message.filter(F.chat.type == "private")
router.edited_message.filter(F.chat.type == "private")
bot: Bot | None = Bot(config.BOT_TOKEN) if config.BOT_TOKEN else None


LIVE_HELP = (
    "📍 <b>Ilova yopiq bo'lsa ham xaritada turish</b>\n\n"
    "1. Shu chatda 📎 belgisini bosing.\n"
    "2. <b>Joylashuv</b> (Геопозиция) ni tanlang.\n"
    "3. <b>Jonli joylashuvni ulashish</b> (Транслировать геопозицию) ni bosing.\n"
    "4. Muddatini tanlang, eng uzuni: o'zim to'xtatgunimcha.\n\n"
    "Telefon joylashuvga \"Har doim\" ruxsat so'rasa, ruxsat bering. "
    "Begonalar baribir faqat taxminiy hududingizni ko'radi. To'xtatish shu xabarning o'zida."
)


def kb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def app_kb() -> InlineKeyboardMarkup | None:
    if not config.WEBAPP_URL:
        return None
    return kb([Btn(text="🗺 Xaritani ochish", web_app=WebAppInfo(url=config.WEBAPP_URL))])


async def send(chat_id: int, text: str, markup=None) -> bool:
    if bot is None:
        return False
    try:
        await bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")
        return True
    except TelegramAPIError as e:
        log.warning("Xabar yuborilmadi: %s", type(e).__name__)
        return False


async def username() -> str | None:
    """Bot username'i. Birinchi so'rovdan keyin aiogram uni eslab qoladi."""
    if bot is None:
        return "demo_bot"
    try:
        return (await bot.me()).username
    except TelegramAPIError as e:
        log.warning("Bot nomi olinmadi: %s", type(e).__name__)
        return None


async def profile_photo(uid: int) -> bytes | None:
    if bot is None:
        return None
    try:
        found = await bot.get_user_profile_photos(uid, limit=1)
        if not found.photos:
            return None
        size = next((s for s in found.photos[0] if s.width >= 320), found.photos[0][-1])
        return (await bot.download(size.file_id)).read()
    except (TelegramAPIError, OSError, TimeoutError) as e:
        log.warning("Profil rasmi olinmadi: %s", type(e).__name__)
        return None


async def send_request(rid: int, sender, target) -> bool:
    return await send(
        target["id"],
        f"💬 <b>{escape(sender['name'])}</b> siz bilan yozishmoqchi.\n\n"
        "Qabul qilsangiz, ikkalangiz bir-biringizning username'ingizni ko'rasiz.",
        kb([Btn(text="✅ Qabul qilish", callback_data=f"rq:accept:{rid}"),
            Btn(text="❌ Rad etish", callback_data=f"rq:decline:{rid}")],
           [Btn(text="🚫 Bloklash", callback_data=f"rq:block:{rid}"),
            Btn(text="⚠️ Shikoyat", callback_data=f"rq:report:{rid}")]),
    )


async def send_friend_request(rid: int, sender, target) -> bool:
    return await send(
        target["id"],
        f"👋 <b>{escape(sender['name'])}</b> (Zuno ID: <code>{sender['handle']}</code>) sizni do'stlikka taklif qildi.\n\n"
        "Do'stlar xaritada bir-birini istalgan masofadan ko'radi va so'rovsiz yoza oladi. "
        "Do'stlaringiz aniq joyingizni ko'radi.",
        kb([Btn(text="🤝 Qabul qilish", callback_data=f"fq:accept:{rid}"),
            Btn(text="❌ Rad etish", callback_data=f"fq:decline:{rid}")],
           [Btn(text="🚫 Bloklash", callback_data=f"fq:block:{rid}"),
            Btn(text="⚠️ Shikoyat", callback_data=f"fq:report:{rid}")]),
    )


async def send_friend_accepted(to, friend) -> None:
    await send(to["id"], f"🤝 <b>{escape(friend['name'])}</b> taklifingizni qabul qildi.", app_kb())


async def notify_admin(target, count: int) -> None:
    if not config.ADMIN_ID:
        return
    uid = target["id"]
    await send(
        config.ADMIN_ID,
        f"⚠️ Shikoyat: {escape(target['name'])} (ID <code>{uid}</code>), jami {count} ta.",
        kb([Btn(text="To'xtatish", callback_data=f"adm:ban:{uid}"),
            Btn(text="Tiklash", callback_data=f"adm:unban:{uid}")]),
    )


async def send_contact(to, other) -> None:
    """Suhbat ochilganini aytadi va mumkin bo'lsa chat havolasini beradi."""
    name = escape(other["name"])
    if other["username"]:
        await send(to["id"], f"✅ <b>{name}</b> bilan yozishishingiz mumkin.",
                   kb([Btn(text="💬 Chatni ochish", url=f"https://t.me/{other['username']}")]))
    elif to["username"]:
        await send(to["id"], f"✅ <b>{name}</b> bilan aloqa ochildi. Unda username yo'q, "
                             "shuning uchun birinchi bo'lib u sizga yozadi.")
    else:
        await send(to["id"], f"✅ <b>{name}</b> bilan aloqa ochildi, lekin ikkalangizda ham username yo'q. "
                             "Telegram sozlamalarida username qo'ying, keyin xaritadan yozish mumkin bo'ladi.")


@router.message(CommandStart(deep_link=True, magic=F.args.startswith("f_")))
async def open_invite(m: Message, command: CommandObject):
    me = db.upsert_user(m.from_user.id, m.from_user.first_name, m.from_user.username)
    token = command.args[2:]
    owner = db.invite_owner(token, me["id"])
    if owner is None:
        await m.answer("Bu taklif eskirgan yoki ishlatilgan. Do'stingizdan yangisini so'rang.", reply_markup=app_kb())
    elif owner["id"] == me["id"]:
        await m.answer("Bu sizning taklifingiz. Uni do'stingizga yuboring.")
    else:
        await m.answer(
            f"👋 <b>{escape(owner['name'])}</b> sizni do'stlikka taklif qildi.\n\n"
            "Qabul qilsangiz, xaritada ko'rinishni yoqqan paytingizda bir-biringizni istalgan masofadan "
            "ko'rasiz va so'rovsiz yoza olasiz. Do'stlar aniq joyni ko'radi.",
            reply_markup=kb([Btn(text="🤝 Do'st bo'lish", callback_data=f"fr:{token}")]), parse_mode="HTML")


@router.callback_query(F.data.startswith("fr:"))
async def on_invite(c: CallbackQuery):
    me = db.upsert_user(c.from_user.id, c.from_user.first_name, c.from_user.username)
    owner = db.accept_invite(c.data[3:], me["id"])
    if owner is None:
        await c.message.edit_text("Bu taklif endi amal qilmaydi.")
    else:
        await c.message.edit_text(f"🤝 {owner['name']} bilan do'st bo'ldingiz.", reply_markup=app_kb())
        await send_friend_accepted(owner, me)
    await c.answer()


@router.message(CommandStart())
async def start(m: Message):
    db.upsert_user(m.from_user.id, m.from_user.first_name, m.from_user.username)
    await m.answer(
        "Salom! Zuno do'stlaringizni va 4 km atrofdagi odamlarni xaritada ko'rsatadi.\n\n"
        "• Begonalar aniq joyingizni emas, taxminiy hududni (400 metrcha) ko'radi.\n"
        "• Do'stlaringiz aniq joyingizni ko'radi.\n"
        "• Ko'rinishni ilova ichida o'zingiz yoqasiz.\n"
        "• Telefonda geolokatsiyani yoqing: joyingiz ilovaga har kirganingizda yangilanadi.\n\n"
        "/yashirin - xaritadan yo'qolish\n/ochirish - ma'lumotlarimni o'chirish",
        reply_markup=app_kb(),
    )


@router.message(Command("yashirin"))
async def hide(m: Message):
    db.set_visible(m.from_user.id, False)
    await m.answer("Siz endi xaritada ko'rinmaysiz, joylashuvingiz o'chirildi.")


@router.message(Command("ochirish"))
async def ask_delete(m: Message):
    await m.answer("Barcha ma'lumotlaringiz o'chirilsinmi? Buni qaytarib bo'lmaydi.",
                   reply_markup=kb([Btn(text="Ha, o'chirilsin", callback_data="del:yes")]))


@router.callback_query(F.data == "del:yes")
async def do_delete(c: CallbackQuery):
    db.delete_user(c.from_user.id)
    await c.message.edit_text("Ma'lumotlaringiz o'chirildi.")
    await c.answer()


def live_until(m: Message) -> int:
    return int(m.date.timestamp()) + m.location.live_period


def too_coarse(loc) -> bool:
    return (loc.horizontal_accuracy or 0) > config.MAX_ERROR_M


@router.message(F.location)
async def location(m: Message):
    if m.forward_origin:
        return
    if not m.location.live_period:
        await m.answer("Bu oddiy joylashuv. Doimiy yangilanish uchun Jonli joylashuvni tanlang.")
        return
    db.upsert_user(m.from_user.id, m.from_user.first_name, m.from_user.username)
    db.set_live(m.from_user.id, live_until(m))
    if too_coarse(m.location):
        await m.answer("Telefon joyingizni katta xato bilan beryapti. GPS'ni yoqing: aniq joy kelishi bilan xarita yangilanadi.")
        return
    state = db.save_location(m.from_user.id, m.location.latitude, m.location.longitude,
                                 m.location.horizontal_accuracy)
    await m.answer({
        "saved": "Qabul qilindi. Endi ilovaga kirmasangiz ham joyingiz yangilanib turadi. "
                 "Begonalar faqat taxminiy hududingizni ko'radi.",
        "hidden": "Avval ilovada ko'rinishni yoqing, keyin joylashuvni qayta ulashing.",
    }[state], reply_markup=app_kb() if state == "hidden" else None)


@router.edited_message(F.location)
async def live_update(m: Message):
    if m.forward_origin:
        return
    if not m.location.live_period:  # ulashish to'xtadi
        db.set_live(m.from_user.id, None)
    else:
        db.set_live(m.from_user.id, live_until(m))
        if not too_coarse(m.location):
            db.save_location(m.from_user.id, m.location.latitude, m.location.longitude,
                                 m.location.horizontal_accuracy)
        db.touch(m.from_user.id)  # telefon aloqada, demak odam online


@router.callback_query(F.data.startswith("rq:"))
async def on_request(c: CallbackQuery):
    _, action, rid = c.data.split(":")
    me = db.upsert_user(c.from_user.id, c.from_user.first_name, c.from_user.username)
    status = "accepted" if action == "accept" else "declined"
    req = db.answer_request(int(rid), me["id"], status)
    sender = db.get_user(req["from_id"]) if req else None
    if sender is None:
        await c.answer("Bu so'rov endi faol emas")
        await c.message.edit_reply_markup()
        return
    if action == "accept":
        await c.message.edit_text("✅ So'rov qabul qilindi.")
        await send_contact(me, sender)
        await send_contact(sender, me)
    elif action == "block":
        db.block(me["id"], sender["id"])
        await c.message.edit_text("🚫 Bloklandi. Endi bir-biringizni ko'rmaysiz.")
    elif action == "report":
        await notify_admin(sender, db.report(me["id"], sender["id"]))
        await c.message.edit_text("⚠️ Shikoyat yuborildi va foydalanuvchi bloklandi.")
    else:
        await c.message.edit_text("So'rov rad etildi. Yuboruvchiga bu haqda aytilmaydi.")
    await c.answer()


@router.callback_query(F.data.startswith("fq:"))
async def on_friend_request(c: CallbackQuery):
    _, action, rid = c.data.split(":")
    me = db.upsert_user(c.from_user.id, c.from_user.first_name, c.from_user.username)
    sender = db.answer_friend_request(int(rid), me["id"], action == "accept")
    if sender is None:
        await c.answer("Bu taklif endi faol emas")
        await c.message.edit_reply_markup()
        return
    if action == "accept":
        await c.message.edit_text(f"🤝 {sender['name']} bilan do'st bo'ldingiz.", reply_markup=app_kb())
        await send_friend_accepted(sender, me)
    elif action == "block":
        db.block(me["id"], sender["id"])
        await c.message.edit_text("🚫 Bloklandi. Endi bir-biringizni ko'rmaysiz.")
    elif action == "report":
        await notify_admin(sender, db.report(me["id"], sender["id"]))
        await c.message.edit_text("⚠️ Shikoyat yuborildi va foydalanuvchi bloklandi.")
    else:
        await c.message.edit_text("Taklif rad etildi. Yuboruvchiga bu haqda aytilmaydi.")
    await c.answer()


@router.callback_query(F.data.startswith("adm:"))
async def on_admin(c: CallbackQuery):
    if not config.ADMIN_ID or c.from_user.id != config.ADMIN_ID:
        await c.answer("Ruxsat yo'q")
        return
    _, action, uid = c.data.split(":")
    db.set_suspended(int(uid), action == "ban")
    await c.answer("To'xtatildi" if action == "ban" else "Tiklandi", show_alert=True)


async def run() -> None:
    dp = Dispatcher()
    dp.include_router(router)
    if config.WEBAPP_URL:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="Xarita", web_app=WebAppInfo(url=config.WEBAPP_URL))
        )
    await dp.start_polling(bot, handle_signals=False)
