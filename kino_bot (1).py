import asyncio, os, logging
import aiosqlite
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message, CallbackQuery, ChatJoinRequest
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties

# ====== SOZLAMALAR (muhit o'zgaruvchilari orqali) ======
TOKEN = os.getenv("BOT_TOKEN", "9079966567:AAEdKnAf_nYk0H9_xmV8gvQpO6uwRQ_mV6s")
ADMINS = {int(x) for x in os.getenv("ADMIN_IDS", "9082183627").split(",") if x.strip()}
DB = "kino.db"

logging.basicConfig(level=logging.INFO)
admin_r, user_r = Router(), Router()
admin_r.message.filter(F.from_user.id.in_(ADMINS))
admin_r.callback_query.filter(F.from_user.id.in_(ADMINS))


# ====== BAZA ======
async def init_db():
    async with aiosqlite.connect(DB) as d:
        await d.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, joined TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS content(code TEXT PRIMARY KEY, title TEXT, kind TEXT,
            file_id TEXT, views INTEGER DEFAULT 0, added TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS episodes(code TEXT, num INTEGER, file_id TEXT);
        CREATE TABLE IF NOT EXISTS channels(chat_id TEXT PRIMARY KEY, title TEXT, link TEXT);
        CREATE TABLE IF NOT EXISTS join_reqs(chat_id TEXT, user_id INTEGER, PRIMARY KEY(chat_id, user_id));
        """)
        try:
            await d.execute("ALTER TABLE channels ADD COLUMN req INTEGER DEFAULT 0")
        except Exception:
            pass
        await d.commit()


async def run(sql, args=()):
    async with aiosqlite.connect(DB) as d:
        await d.execute(sql, args)
        await d.commit()


async def fetch(sql, args=()):
    async with aiosqlite.connect(DB) as d:
        c = await d.execute(sql, args)
        return await c.fetchall()


# ====== YORDAMCHI ======
async def not_subscribed(bot: Bot, uid: int):
    res = []
    for chat_id, title, link, req in await fetch("SELECT chat_id,title,link,req FROM channels"):
        try:
            m = await bot.get_chat_member(chat_id, uid)
            if m.status in ("left", "kicked"):
                if req and await fetch("SELECT 1 FROM join_reqs WHERE chat_id=? AND user_id=?", (chat_id, uid)):
                    continue
                res.append((title, link))
        except Exception:
            pass
    return res


def sub_kb(chs):
    b = InlineKeyboardBuilder()
    for t, l in chs:
        b.button(text=f"🔵 {t}", url=l)
    b.button(text="✅ Tekshirish", callback_data="check")
    b.adjust(1)
    return b.as_markup()


def menu_kb(uid):
    b = InlineKeyboardBuilder()
    b.button(text="🔥 Top kinolar", callback_data="top")
    b.button(text="🆕 Yangi qo'shilgan", callback_data="new")
    b.button(text="🔎 Qidirish", callback_data="help")
    if uid in ADMINS:
        b.button(text="🛠 Admin panel", callback_data="admin")
    b.adjust(2, 1, 1)
    return b.as_markup()


def list_kb(rows):
    b = InlineKeyboardBuilder()
    for code, title, kind in rows:
        icon = "📺" if kind == "series" else "🎬"
        b.button(text=f"{icon} {title} • {code}", callback_data=f"get:{code}")
    b.button(text="⬅️ Menyu", callback_data="menu")
    b.adjust(1)
    return b.as_markup()


async def send_content(target: Message, code: str):
    row = await fetch("SELECT title,kind,file_id FROM content WHERE code=?", (code,))
    if not row:
        return await target.answer("😕 Bunday kod topilmadi.")
    title, kind, file_id = row[0]
    await run("UPDATE content SET views=views+1 WHERE code=?", (code,))
    if kind == "movie":
        await target.answer_video(file_id, caption=f"🎬 <b>{title}</b>\n🔑 Kod: <code>{code}</code>")
    else:
        eps = await fetch("SELECT num FROM episodes WHERE code=? ORDER BY num", (code,))
        b = InlineKeyboardBuilder()
        for (n,) in eps:
            b.button(text=f"🟢 {n}-qism", callback_data=f"ep:{code}:{n}")
        b.adjust(4)
        await target.answer(f"📺 <b>{title}</b>\nQismlar soni: {len(eps)}\n\nQismni tanlang 👇",
                            reply_markup=b.as_markup())


async def gate(bot, uid, target: Message):
    chs = await not_subscribed(bot, uid)
    if chs:
        await target.answer("📢 Botdan foydalanish uchun quyidagi kanallarga obuna bo'ling:",
                            reply_markup=sub_kb(chs))
        return False
    return True


# ====== FOYDALANUVCHI ======
@user_r.message(CommandStart())
async def start(m: Message, bot: Bot):
    await run("INSERT OR IGNORE INTO users(id) VALUES(?)", (m.from_user.id,))
    if not await gate(bot, m.from_user.id, m):
        return
    await m.answer(f"👋 Salom, <b>{m.from_user.first_name}</b>!\n\n🎬 Kino yoki serial <b>kodini</b> yoki "
                   f"<b>nomini</b> yuboring.", reply_markup=menu_kb(m.from_user.id))


@user_r.chat_join_request()
async def on_join_request(r: ChatJoinRequest, bot: Bot):
    await run("INSERT OR IGNORE INTO join_reqs(chat_id,user_id) VALUES(?,?)", (str(r.chat.id), r.from_user.id))
    if os.getenv("AUTO_APPROVE", "0") == "1":
        try:
            await bot.approve_chat_join_request(r.chat.id, r.from_user.id)
        except Exception:
            pass


@user_r.callback_query(F.data == "check")
async def check(c: CallbackQuery, bot: Bot):
    chs = await not_subscribed(bot, c.from_user.id)
    if chs:
        return await c.answer("❌ Hali hamma kanalga obuna bo'lmadingiz!", show_alert=True)
    await c.message.edit_text("✅ Rahmat! Endi kod yoki nom yuboring.", reply_markup=menu_kb(c.from_user.id))


@user_r.callback_query(F.data == "menu")
async def menu(c: CallbackQuery):
    await c.message.edit_text("🏠 Asosiy menyu", reply_markup=menu_kb(c.from_user.id))


@user_r.callback_query(F.data == "help")
async def help_(c: CallbackQuery):
    await c.answer("Kino kodini (masalan 101) yoki nomini yozib yuboring", show_alert=True)


@user_r.callback_query(F.data.in_({"top", "new"}))
async def top_new(c: CallbackQuery):
    order = "views" if c.data == "top" else "added"
    rows = await fetch(f"SELECT code,title,kind FROM content ORDER BY {order} DESC LIMIT 10")
    if not rows:
        return await c.answer("Hozircha bo'sh", show_alert=True)
    await c.message.edit_text("🔥 Top 10:" if c.data == "top" else "🆕 Oxirgi 10 ta:", reply_markup=list_kb(rows))


@user_r.callback_query(F.data.startswith("get:"))
async def get_cb(c: CallbackQuery, bot: Bot):
    if await gate(bot, c.from_user.id, c.message):
        await send_content(c.message, c.data.split(":")[1])
    await c.answer()


@user_r.callback_query(F.data.startswith("ep:"))
async def ep_cb(c: CallbackQuery, bot: Bot):
    if not await gate(bot, c.from_user.id, c.message):
        return await c.answer()
    _, code, n = c.data.split(":")
    r = await fetch("SELECT file_id FROM episodes WHERE code=? AND num=?", (code, int(n)))
    if r:
        await c.message.answer_video(r[0][0], caption=f"📺 {n}-qism • Kod: <code>{code}</code>")
    await c.answer()


@user_r.message(F.text & ~F.text.startswith("/"))
async def search(m: Message, bot: Bot, state: FSMContext):
    if await state.get_state():
        return
    await run("INSERT OR IGNORE INTO users(id) VALUES(?)", (m.from_user.id,))
    if not await gate(bot, m.from_user.id, m):
        return
    t = m.text.strip()
    if await fetch("SELECT 1 FROM content WHERE code=?", (t,)):
        return await send_content(m, t)
    rows = await fetch("SELECT code,title,kind FROM content WHERE title LIKE ? LIMIT 10", (f"%{t}%",))
    if rows:
        await m.answer("🔎 Topilgan natijalar:", reply_markup=list_kb(rows))
    else:
        await m.answer("😕 Hech narsa topilmadi.")


# ====== ADMIN PANEL ======
class S(StatesGroup):
    m_code = State(); m_title = State(); m_video = State()
    s_code = State(); s_title = State()
    e_code = State(); e_video = State()
    d_code = State(); bc = State(); ch = State()


def admin_kb():
    b = InlineKeyboardBuilder()
    b.button(text="🟢 Kino qo'shish", callback_data="a_movie")
    b.button(text="🟣 Serial qo'shish", callback_data="a_series")
    b.button(text="🔵 Qism qo'shish", callback_data="a_ep")
    b.button(text="🔴 O'chirish", callback_data="a_del")
    b.button(text="🟡 Majburiy obuna", callback_data="a_ch")
    b.button(text="📢 Xabar yuborish", callback_data="a_bc")
    b.button(text="📊 Statistika", callback_data="a_stat")
    b.button(text="⬅️ Menyu", callback_data="menu")
    b.adjust(2, 2, 2, 1, 1)
    return b.as_markup()


@admin_r.message(Command("admin"))
async def admin_cmd(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("🛠 <b>Admin panel</b>", reply_markup=admin_kb())


@admin_r.callback_query(F.data == "admin")
async def admin_cb(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.message.edit_text("🛠 <b>Admin panel</b>", reply_markup=admin_kb())


@admin_r.message(Command("cancel"))
async def cancel(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("❎ Bekor qilindi.", reply_markup=admin_kb())


# --- kino
@admin_r.callback_query(F.data == "a_movie")
async def a_movie(c: CallbackQuery, state: FSMContext):
    await state.set_state(S.m_code)
    await c.message.answer("🔑 Kino kodini yuboring (masalan 101):\n/cancel — bekor qilish")
    await c.answer()


@admin_r.message(S.m_code, F.text)
async def m_code(m: Message, state: FSMContext):
    if await fetch("SELECT 1 FROM content WHERE code=?", (m.text,)):
        return await m.answer("⚠️ Bu kod band, boshqasini yuboring.")
    await state.update_data(code=m.text.strip())
    await state.set_state(S.m_title)
    await m.answer("📝 Kino nomini yuboring:")


@admin_r.message(S.m_title, F.text)
async def m_title(m: Message, state: FSMContext):
    await state.update_data(title=m.text.strip())
    await state.set_state(S.m_video)
    await m.answer("🎞 Endi videoni yuboring:")


@admin_r.message(S.m_video, F.video)
async def m_video(m: Message, state: FSMContext):
    d = await state.get_data()
    await run("INSERT INTO content(code,title,kind,file_id) VALUES(?,?,?,?)",
              (d["code"], d["title"], "movie", m.video.file_id))
    await state.clear()
    await m.answer(f"✅ Kino qo'shildi!\n🔑 Kod: <code>{d['code']}</code>", reply_markup=admin_kb())


# --- serial
@admin_r.callback_query(F.data == "a_series")
async def a_series(c: CallbackQuery, state: FSMContext):
    await state.set_state(S.s_code)
    await c.message.answer("🔑 Serial kodini yuboring:")
    await c.answer()


@admin_r.message(S.s_code, F.text)
async def s_code(m: Message, state: FSMContext):
    if await fetch("SELECT 1 FROM content WHERE code=?", (m.text,)):
        return await m.answer("⚠️ Bu kod band.")
    await state.update_data(code=m.text.strip())
    await state.set_state(S.s_title)
    await m.answer("📝 Serial nomini yuboring:")


@admin_r.message(S.s_title, F.text)
async def s_title(m: Message, state: FSMContext):
    d = await state.get_data()
    await run("INSERT INTO content(code,title,kind) VALUES(?,?,?)", (d["code"], m.text.strip(), "series"))
    await state.update_data(code=d["code"])
    await state.set_state(S.e_video)
    await m.answer("✅ Serial yaratildi. Qismlarni ketma-ket yuboring (videolar).\nTugagach /done")


@admin_r.callback_query(F.data == "a_ep")
async def a_ep(c: CallbackQuery, state: FSMContext):
    await state.set_state(S.e_code)
    await c.message.answer("🔑 Qism qo'shiladigan serial kodini yuboring:")
    await c.answer()


@admin_r.message(S.e_code, F.text)
async def e_code(m: Message, state: FSMContext):
    if not await fetch("SELECT 1 FROM content WHERE code=? AND kind='series'", (m.text.strip(),)):
        return await m.answer("⚠️ Bunday serial yo'q.")
    await state.update_data(code=m.text.strip())
    await state.set_state(S.e_video)
    await m.answer("🎞 Qismlarni ketma-ket yuboring. Tugagach /done")


@admin_r.message(S.e_video, F.video)
async def e_video(m: Message, state: FSMContext):
    code = (await state.get_data())["code"]
    r = await fetch("SELECT COALESCE(MAX(num),0) FROM episodes WHERE code=?", (code,))
    n = r[0][0] + 1
    await run("INSERT INTO episodes VALUES(?,?,?)", (code, n, m.video.file_id))
    await m.answer(f"✅ {n}-qism saqlandi. Yana yuboring yoki /done")


@admin_r.message(Command("done"))
async def done(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("🎉 Tayyor!", reply_markup=admin_kb())


# --- o'chirish
@admin_r.callback_query(F.data == "a_del")
async def a_del(c: CallbackQuery, state: FSMContext):
    await state.set_state(S.d_code)
    await c.message.answer("🗑 O'chiriladigan kino/serial kodini yuboring:")
    await c.answer()


@admin_r.message(S.d_code, F.text)
async def d_code(m: Message, state: FSMContext):
    await run("DELETE FROM content WHERE code=?", (m.text.strip(),))
    await run("DELETE FROM episodes WHERE code=?", (m.text.strip(),))
    await state.clear()
    await m.answer("🗑 O'chirildi.", reply_markup=admin_kb())


# --- majburiy obuna
@admin_r.callback_query(F.data == "a_ch")
async def a_ch(c: CallbackQuery):
    b = InlineKeyboardBuilder()
    for cid, title, req in await fetch("SELECT chat_id,title,req FROM channels"):
        b.button(text=f"🔴 {title}" + (" 📨 zayafka" if req else ""), callback_data=f"delch:{cid}")
    b.button(text="➕ Kanal qo'shish", callback_data="addch")
    b.button(text="⬅️ Orqaga", callback_data="admin")
    b.adjust(1)
    await c.message.edit_text("🔗 Majburiy obuna kanallari\n(🔴 bosilsa o'chadi)", reply_markup=b.as_markup())


@admin_r.callback_query(F.data == "addch")
async def addch(c: CallbackQuery, state: FSMContext):
    await state.set_state(S.ch)
    await c.message.answer("Kanal @username yoki ID sini yuboring.\n⚠️ Bot kanalda ADMIN bo'lishi shart!")
    await c.answer()


@admin_r.message(S.ch, F.text)
async def ch_save(m: Message, state: FSMContext, bot: Bot):
    try:
        chat = await bot.get_chat(m.text.strip())
    except Exception as e:
        return await m.answer(f"❌ Xato: {e}\nBot kanalda admin ekanini tekshiring.")
    await state.update_data(ch_id=str(chat.id), ch_title=chat.title, ch_user=chat.username or "")
    b = InlineKeyboardBuilder()
    b.button(text="📢 Oddiy obuna", callback_data="chtype:0")
    b.button(text="📨 Zayafkali obuna", callback_data="chtype:1")
    b.adjust(1)
    await m.answer(f"<b>{chat.title}</b> uchun obuna turini tanlang:", reply_markup=b.as_markup())


@admin_r.callback_query(F.data.startswith("chtype:"))
async def ch_type(c: CallbackQuery, state: FSMContext, bot: Bot):
    d = await state.get_data()
    if not d.get("ch_id"):
        return await c.answer("Qaytadan boshlang", show_alert=True)
    req = int(c.data.split(":")[1])
    try:
        if req:
            link = (await bot.create_chat_invite_link(int(d["ch_id"]), creates_join_request=True)).invite_link
        elif d["ch_user"]:
            link = f"https://t.me/{d['ch_user']}"
        else:
            link = await bot.export_chat_invite_link(int(d["ch_id"]))
        await run("INSERT OR REPLACE INTO channels(chat_id,title,link,req) VALUES(?,?,?,?)",
                  (d["ch_id"], d["ch_title"], link, req))
        await c.message.answer(f"✅ Qo'shildi: {d['ch_title']}" + (" (zayafkali)" if req else ""),
                               reply_markup=admin_kb())
        await state.clear()
    except Exception as e:
        await c.message.answer(f"❌ Xato: {e}\nBot kanalda admin ekanini va 'taklif havolasi' huquqi borligini tekshiring.")
    await c.answer()


@admin_r.callback_query(F.data.startswith("delch:"))
async def delch(c: CallbackQuery):
    await run("DELETE FROM channels WHERE chat_id=?", (c.data.split(":", 1)[1],))
    await c.answer("O'chirildi")
    await a_ch(c)


# --- xabar yuborish
@admin_r.callback_query(F.data == "a_bc")
async def a_bc(c: CallbackQuery, state: FSMContext):
    await state.set_state(S.bc)
    await c.message.answer("📢 Barcha foydalanuvchilarga yuboriladigan xabarni yuboring (matn, rasm, video...).")
    await c.answer()


@admin_r.message(S.bc)
async def bc_send(m: Message, state: FSMContext, bot: Bot):
    await state.clear()
    users = await fetch("SELECT id FROM users")
    ok = fail = 0
    st = await m.answer(f"⏳ Yuborilmoqda... ({len(users)})")
    for (uid,) in users:
        try:
            await m.copy_to(uid)
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)  # Telegram limitiga tushmaslik uchun
    await st.edit_text(f"✅ Yuborildi: {ok}\n❌ Xato (bloklagan): {fail}")


# --- statistika
@admin_r.callback_query(F.data == "a_stat")
async def a_stat(c: CallbackQuery):
    u = (await fetch("SELECT COUNT(*) FROM users"))[0][0]
    mv = (await fetch("SELECT COUNT(*) FROM content WHERE kind='movie'"))[0][0]
    sr = (await fetch("SELECT COUNT(*) FROM content WHERE kind='series'"))[0][0]
    ep = (await fetch("SELECT COUNT(*) FROM episodes"))[0][0]
    vw = (await fetch("SELECT COALESCE(SUM(views),0) FROM content"))[0][0]
    await c.message.edit_text(
        f"📊 <b>Statistika</b>\n\n👥 Foydalanuvchilar: {u}\n🎬 Kinolar: {mv}\n📺 Seriallar: {sr}\n"
        f"🎞 Qismlar: {ep}\n👁 Ko'rishlar: {vw}", reply_markup=admin_kb())


# ====== ISHGA TUSHIRISH ======
async def main():
    await init_db()
    bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_routers(admin_r, user_r)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
