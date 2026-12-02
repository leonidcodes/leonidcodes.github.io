"""Bot Telegram do zapisów na wizyty w salonie fryzjerskim (projekt demonstracyjny).

Klient:   /start → wybór usługi → dzień → godzina → potwierdzenie
          /moje  → lista swoich wizyt z możliwością odwołania
Właściciel: dostaje powiadomienie o każdej nowej i odwołanej wizycie,
          /grafik → wizyty na dziś i jutro

Konfiguracja przez zmienne środowiskowe:
    BOT_TOKEN  — token od @BotFather
    ADMIN_ID   — numeryczne ID czatu właściciela (powiadomienia, /grafik)
    DB_PATH    — opcjonalnie, ścieżka do bazy SQLite (domyślnie wizyty.db)

Wymaga: pip install "python-telegram-bot==21.6"
"""
import logging
import os
import sqlite3
from datetime import date, datetime, timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

SALON = "Salon Nożyczki"
SERVICES = {  # id: (nazwa, czas w minutach, cena zł)
    "dam": ("Strzyżenie damskie", 60, 90),
    "mes": ("Strzyżenie męskie", 30, 50),
    "kol": ("Koloryzacja", 120, 220),
}
OPEN_HOUR, CLOSE_HOUR, STEP_MIN = 9, 18, 30
DAYS_AHEAD = 7
CLOSED_WEEKDAYS = {6}  # niedziela
WEEKDAYS_PL = ["pon", "wt", "śr", "czw", "pt", "sob", "nd"]

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
log = logging.getLogger("bot")


# ---------------------------------------------------------------- baza danych
class Db:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS wizyty (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   user_id INTEGER NOT NULL,
                   klient TEXT NOT NULL,
                   usluga TEXT NOT NULL,
                   start TEXT NOT NULL,          -- ISO: 2026-12-03T10:30
                   koniec TEXT NOT NULL,
                   utworzono TEXT DEFAULT CURRENT_TIMESTAMP)"""
        )
        self.conn.commit()

    def busy(self, day: date):
        rows = self.conn.execute(
            "SELECT start, koniec FROM wizyty WHERE substr(start, 1, 10) = ?", (day.isoformat(),)
        ).fetchall()
        return [(datetime.fromisoformat(s), datetime.fromisoformat(e)) for s, e in rows]

    def free_slots(self, day: date, minutes: int, now: datetime | None = None):
        now = now or datetime.now()
        busy = self.busy(day)
        slot = datetime.combine(day, datetime.min.time()).replace(hour=OPEN_HOUR)
        close = slot.replace(hour=CLOSE_HOUR)
        result = []
        while slot + timedelta(minutes=minutes) <= close:
            end = slot + timedelta(minutes=minutes)
            if slot > now and all(end <= b_start or slot >= b_end for b_start, b_end in busy):
                result.append(slot)
            slot += timedelta(minutes=STEP_MIN)
        return result

    def book(self, user_id: int, klient: str, service: str, start: datetime) -> int | None:
        """Zapisuje wizytę; zwraca None, jeśli termin został w międzyczasie zajęty."""
        minutes = SERVICES[service][1]
        if start not in self.free_slots(start.date(), minutes):
            return None
        end = start + timedelta(minutes=minutes)
        cur = self.conn.execute(
            "INSERT INTO wizyty (user_id, klient, usluga, start, koniec) VALUES (?, ?, ?, ?, ?)",
            (user_id, klient, service, start.isoformat(timespec="minutes"), end.isoformat(timespec="minutes")),
        )
        self.conn.commit()
        return cur.lastrowid

    def user_visits(self, user_id: int):
        return self.conn.execute(
            "SELECT id, usluga, start FROM wizyty WHERE user_id = ? AND start >= ? ORDER BY start",
            (user_id, datetime.now().isoformat(timespec="minutes")),
        ).fetchall()

    def cancel(self, visit_id: int, user_id: int):
        row = self.conn.execute(
            "SELECT usluga, start, klient FROM wizyty WHERE id = ? AND user_id = ?", (visit_id, user_id)
        ).fetchone()
        if row:
            self.conn.execute("DELETE FROM wizyty WHERE id = ?", (visit_id,))
            self.conn.commit()
        return row

    def schedule(self, days: list[date]):
        return self.conn.execute(
            f"SELECT start, usluga, klient FROM wizyty WHERE substr(start, 1, 10) IN ({','.join('?' * len(days))}) "
            "ORDER BY start",
            [d.isoformat() for d in days],
        ).fetchall()


# ---------------------------------------------------------------- pomocnicze
def fmt_dt(dt: datetime) -> str:
    return f"{WEEKDAYS_PL[dt.weekday()]} {dt:%d.%m} o {dt:%H:%M}"


def kb(rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton(text, callback_data=data) for text, data in row] for row in rows])


def chunks(items, size):
    return [items[i:i + size] for i in range(0, len(items), size)]


def services_kb():
    return kb([[(f"{name} · {mins} min · {price} zł", f"svc:{sid}")] for sid, (name, mins, price) in SERVICES.items()])


async def notify_admin(context: ContextTypes.DEFAULT_TYPE, text: str):
    admin = context.bot_data.get("admin_id")
    if admin:
        try:
            await context.bot.send_message(admin, text)
        except Exception as exc:  # bot nie może zablokować klienta przez błąd powiadomienia
            log.warning("Nie udało się powiadomić właściciela: %s", exc)


# ---------------------------------------------------------------- komendy
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Dzień dobry! Tu {SALON} ✂️\nWybierz usługę, a pokażę wolne terminy.\n\n"
        "Swoje wizyty sprawdzisz komendą /moje.",
        reply_markup=services_kb(),
    )


async def my_visits(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db: Db = context.bot_data["db"]
    visits = db.user_visits(update.effective_user.id)
    if not visits:
        await update.message.reply_text("Nie masz zaplanowanych wizyt. Zapisz się: /start")
        return
    lines, buttons = [], []
    for vid, service, start_iso in visits:
        when = fmt_dt(datetime.fromisoformat(start_iso))
        lines.append(f"• {SERVICES[service][0]} — {when}")
        buttons.append([(f"Odwołaj: {when}", f"cancel:{vid}")])
    await update.message.reply_text("Twoje wizyty:\n" + "\n".join(lines), reply_markup=kb(buttons))


async def schedule(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != context.bot_data.get("admin_id"):
        return  # komenda tylko dla właściciela
    db: Db = context.bot_data["db"]
    today = date.today()
    rows = db.schedule([today, today + timedelta(days=1)])
    if not rows:
        await update.message.reply_text("Brak wizyt na dziś i jutro.")
        return
    text = "\n".join(f"{fmt_dt(datetime.fromisoformat(s))} — {SERVICES[u][0]} — {k}" for s, u, k in rows)
    await update.message.reply_text("📅 Grafik:\n" + text)


# ---------------------------------------------------------------- przyciski
async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    db: Db = context.bot_data["db"]
    kind, *args = query.data.split(":")

    if kind == "back":
        await query.edit_message_text("Wybierz usługę:", reply_markup=services_kb())

    elif kind == "svc":
        sid = args[0]
        name, minutes, _ = SERVICES[sid]
        days = []
        for i in range(DAYS_AHEAD + 1):
            d = date.today() + timedelta(days=i)
            if d.weekday() not in CLOSED_WEEKDAYS and db.free_slots(d, minutes):
                days.append((f"{WEEKDAYS_PL[d.weekday()]} {d:%d.%m}", f"day:{sid}:{d:%Y%m%d}"))
        if not days:
            await query.edit_message_text(f"{name}: brak wolnych terminów w najbliższym tygodniu.",
                                          reply_markup=kb([[("← Inna usługa", "back")]]))
            return
        await query.edit_message_text(f"{name}. Wybierz dzień:",
                                      reply_markup=kb(chunks(days, 3) + [[("← Inna usługa", "back")]]))

    elif kind == "day":
        sid, day_s = args
        d = datetime.strptime(day_s, "%Y%m%d").date()
        slots = db.free_slots(d, SERVICES[sid][1])
        if not slots:
            await query.edit_message_text("Ten dzień jest już zajęty. Wybierz inny:",
                                          reply_markup=kb([[("← Wróć", f"svc:{sid}")]]))
            return
        buttons = [(f"{s:%H:%M}", f"hour:{sid}:{s:%Y%m%d%H%M}") for s in slots]
        await query.edit_message_text(f"{SERVICES[sid][0]}, {WEEKDAYS_PL[d.weekday()]} {d:%d.%m}. Wybierz godzinę:",
                                      reply_markup=kb(chunks(buttons, 4) + [[("← Inny dzień", f"svc:{sid}")]]))

    elif kind == "hour":
        sid, ts = args
        start_dt = datetime.strptime(ts, "%Y%m%d%H%M")
        name, minutes, price = SERVICES[sid]
        await query.edit_message_text(
            f"Potwierdzasz wizytę?\n\n{name} ({minutes} min, {price} zł)\n{fmt_dt(start_dt)}",
            reply_markup=kb([[("✅ Potwierdzam", f"ok:{sid}:{ts}")], [("← Inna godzina", f"day:{sid}:{ts[:8]}")]]),
        )

    elif kind == "ok":
        sid, ts = args
        start_dt = datetime.strptime(ts, "%Y%m%d%H%M")
        user = update.effective_user
        klient = user.full_name + (f" (@{user.username})" if user.username else "")
        if db.book(user.id, klient, sid, start_dt) is None:
            await query.edit_message_text("Niestety, ktoś właśnie zajął ten termin. Wybierz inny:",
                                          reply_markup=kb([[("Pokaż terminy", f"day:{sid}:{ts[:8]}")]]))
            return
        await query.edit_message_text(
            f"Gotowe! Do zobaczenia: {fmt_dt(start_dt)}.\n{SERVICES[sid][0]}\n\nOdwołać wizytę możesz przez /moje."
        )
        await notify_admin(context, f"🆕 Nowa wizyta: {SERVICES[sid][0]}, {fmt_dt(start_dt)} — {klient}")

    elif kind == "cancel":
        row = db.cancel(int(args[0]), update.effective_user.id)
        if not row:
            await query.edit_message_text("Ta wizyta została już odwołana.")
            return
        service, start_iso, klient = row
        when = fmt_dt(datetime.fromisoformat(start_iso))
        await query.edit_message_text(f"Wizyta odwołana: {SERVICES[service][0]}, {when}.")
        await notify_admin(context, f"❌ Odwołano: {SERVICES[service][0]}, {when} — {klient}")


def build_app(token: str, admin_id: int | None, db_path: str) -> Application:
    app = Application.builder().token(token).build()
    app.bot_data["db"] = Db(db_path)
    app.bot_data["admin_id"] = admin_id
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("moje", my_visits))
    app.add_handler(CommandHandler("grafik", schedule))
    app.add_handler(CallbackQueryHandler(on_button))
    return app


def main():
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise SystemExit("Ustaw zmienną środowiskową BOT_TOKEN (token od @BotFather).")
    admin = os.environ.get("ADMIN_ID")
    app = build_app(token, int(admin) if admin else None, os.environ.get("DB_PATH", "wizyty.db"))
    log.info("Bot uruchomiony")
    app.run_polling()


if __name__ == "__main__":
    main()
