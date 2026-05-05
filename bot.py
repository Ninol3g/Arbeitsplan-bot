import os
import pandas as pd
import gspread
from datetime import datetime
from dotenv import load_dotenv
from urllib.parse import quote_plus
from datetime import timedelta

# для логов
import logging
# для логов

from telegram import (
    Update,
    ReplyKeyboardMarkup,
    InlineKeyboardMarkup,
    InlineKeyboardButton
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters
)
from google.oauth2.service_account import Credentials

ADMIN_USERNAME = "*************"


# ================= LOGGING =================

logging.basicConfig(
    filename="bot.log",
    level=logging.INFO,
    format="%(asctime)s | %(message)s",
    datefmt="%d.%m.%Y %H:%M:%S"
)

# ❌ отключаем спам от telegram и httpx
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.WARNING)
logging.getLogger("apscheduler").setLevel(logging.WARNING)


# ================= LOGGING =================

def log_user_action(update: Update, action: str):
    user = update.effective_user
    username = user.username or "no_username"
    name = user.first_name or "unknown"

    logging.info(f"{username} ({name}) -> {action}")


# ================= ✅ CACHE (60 MIN) =================

CACHE_TTL = 60 * 60  # 60 Minuten

CACHE_DATA = None
CACHE_TIME = None

WHITELIST_CACHE = None
WHITELIST_TIME = None


# ================= CONFIG =================

load_dotenv()
TOKEN = os.getenv("TELEGRAM_TOKEN")

SPREADSHEET_KEY = "*****************"

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
]

#USER_MAP = {
 #   "Yevhen_Snisarenko": "Yevhen",
  #  "Kevin_Achtzehn": "Kevin"
#}


# ================= WEEKLY SHEET NAMES =================

def get_week_sheet_names():
    year = datetime.now().year
    week = datetime.now().isocalendar().week

    plan_sheet = f"AP_{year}_KW{week:02d}"
    customer_sheet = f"K_{year}_KW{week:02d}"

    return plan_sheet, customer_sheet


# ================= ✅ LOAD WHITELIST (nur für Mein Plan heute) =================

def load_whitelist():
    global WHITELIST_CACHE, WHITELIST_TIME

    now = datetime.now().timestamp()

    # ✅ Cache benutzen wenn gültig
    if WHITELIST_CACHE and WHITELIST_TIME and (now - WHITELIST_TIME < CACHE_TTL):
        return WHITELIST_CACHE

    creds = Credentials.from_service_account_file(
        "service_account.json",
        scopes=SCOPES
    )
    client = gspread.authorize(creds)

    sheet = client.open_by_key(SPREADSHEET_KEY).worksheet("whitelist")
    df = pd.DataFrame(sheet.get_all_records())

    whitelist_dict = dict(zip(df["telegram_username"], df["name"]))

    # ✅ Cache speichern
    WHITELIST_CACHE = whitelist_dict
    WHITELIST_TIME = now

    return whitelist_dict

#================ функция проверки пользователя в вайтлисте ================


async def get_authorized_user(update: Update):
    """
    Проверяет доступ пользователя через whitelist.
    Возвращает имя сотрудника (например 'Yevhen') или None.
    """

    username = update.effective_user.username
    whitelist = load_whitelist()

    # Кнопка контакта
    contact_keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 Kontakt zu Yevhen",
                              url="https://t.me/Yevhen_Snisarenko")]
    ])

    # ❌ Нет Telegram username
    if not username:
        await update.message.reply_text(
            "❌ Du hast keinen Telegram-Benutzernamen (@username).\n"
            "Bitte kontaktiere Yevhen.",
            reply_markup=contact_keyboard
        )
        return None

    # ❌ Нет в whitelist
    if username not in whitelist:
        await update.message.reply_text(
            "🚫 Für die Nutzung dieser Funktion kontaktiere bitte Yevhen.",
            reply_markup=contact_keyboard
        )
        return None

    # ✅ Пользователь разрешён
    return whitelist[username]


# ================= LOAD DATA ================


def load_tables():
    global CACHE_DATA, CACHE_TIME

    now = datetime.now().timestamp()

    # ✅ Cache benutzen wenn gültig
    if CACHE_DATA and CACHE_TIME and (now - CACHE_TIME < CACHE_TTL):
        return CACHE_DATA

    creds = Credentials.from_service_account_file(
        "service_account.json",
        scopes=SCOPES
    )
    client = gspread.authorize(creds)

    plan_name, customer_name = get_week_sheet_names()

    plan_sheet = client.open_by_key(SPREADSHEET_KEY).worksheet(plan_name)
    customer_sheet = client.open_by_key(SPREADSHEET_KEY).worksheet(customer_name)

    plan_df = pd.DataFrame(plan_sheet.get_all_records())
    customer_df = pd.DataFrame(customer_sheet.get_all_records())

    # ✅ Убираем строки без даты (черновики)
    plan_df = plan_df[plan_df["Datum"].astype(str).str.strip() != ""]

    # ✅ Cache speichern
    CACHE_DATA = (plan_df, customer_df)
    CACHE_TIME = now

    return plan_df, customer_df


# ================= ✅ LOAD NEXT WEEK (KW07) =================

def load_next_week_tables():
    creds = Credentials.from_service_account_file(
        "service_account.json",
        scopes=SCOPES
    )
    client = gspread.authorize(creds)

    # ✅ Берём дату через 7 дней
    next_week_date = datetime.now() + timedelta(days=7)

    # ✅ ISO-неделя (учитывает KW53 и новый год автоматически)
    year, week, _ = next_week_date.isocalendar()

    # ✅ Формируем названия листов автоматически
    plan_sheet_name = f"AP_{year}_KW{week:02d}"
    customer_sheet_name = f"K_{year}_KW{week:02d}"

    try:
        plan_sheet = client.open_by_key(SPREADSHEET_KEY).worksheet(plan_sheet_name)
        customer_sheet = client.open_by_key(SPREADSHEET_KEY).worksheet(customer_sheet_name)
    except Exception:
        raise Exception(
            f"❌ Sheet für nächste Woche nicht gefunden:\n"
            f"{plan_sheet_name} / {customer_sheet_name}"
        )

    plan_df = pd.DataFrame(plan_sheet.get_all_records())
    customer_df = pd.DataFrame(customer_sheet.get_all_records())

    # ✅ Убираем строки без даты (черновики)
    plan_df = plan_df[plan_df["Datum"].astype(str).str.strip() != ""]

    return plan_df, customer_df


# ================= ✅ RELOAD COMMAND =================

async def reload_data(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global CACHE_DATA, CACHE_TIME
    global WHITELIST_CACHE, WHITELIST_TIME

    CACHE_DATA = None
    CACHE_TIME = None

    WHITELIST_CACHE = None
    WHITELIST_TIME = None

    load_tables()
    load_whitelist()

    await update.message.reply_text("✅ Daten wurden manuell neu geladen!")


# ================= 📄 SHOW LOG COMMAND =================

async def show_log(update: Update, context: ContextTypes.DEFAULT_TYPE):

    # 🔒 Только админ может смотреть лог
    if update.effective_user.username != ADMIN_USERNAME:
        await update.message.reply_text("🚫 Zugriff verweigert.")
        return

    # ✅ Количество строк по умолчанию
    lines_count = 10

    # ✅ Если пользователь ввёл число: /log 100
    if context.args:
        try:
            lines_count = int(context.args[0])
        except ValueError:
            await update.message.reply_text("❌ Bitte gib eine Zahl an, z.B. `/log 50`", parse_mode="Markdown")
            return

    try:
        with open("bot.log", "r") as f:
            lines = f.readlines()

        last_lines = lines[-lines_count:]

        text = f"📄 *Bot Log (last {lines_count} lines):*\n\n"
        text += "".join(last_lines)

        # Telegram лимит ~4000 символов
        if len(text) > 3900:
            text = text[-3900:]
            text = "⚠️ Log zu lang, gekürzt...\n\n" + text

        await update.message.reply_text(
            f"```{text}```",
            parse_mode="Markdown"
        )

    except FileNotFoundError:
        await update.message.reply_text("❌ Log-Datei wurde noch nicht erstellt.")
    except Exception as e:
        await update.message.reply_text(f"❌ Fehler beim Lesen der Logs:\n{e}")


# ================= DATE FORMAT для кнопок =================

GERMAN_DAYS = {
    0: "Mo",
    1: "Di",
    2: "Mi",
    3: "Do",
    4: "Fr",
    5: "Sa",
    6: "So"
}

def format_date(date_str):
    """Показываем дату как: Do., 04.02"""
    try:
        date_obj = datetime.strptime(date_str, "%d.%m.%y")
        day = GERMAN_DAYS[date_obj.weekday()]
        return f"{day}., {date_obj.strftime('%d.%m')}"
    except Exception:
        return date_str


# ================= DATE FORMAT для вывода без Tag =================

FULL_DAYS = {
    0: "Montag",
    1: "Dienstag",
    2: "Mittwoch",
    3: "Donnerstag",
    4: "Freitag",
    5: "Samstag",
    6: "Sonntag"
}

def format_date_output(date_str):
    """Для вывода в сообщениях: Montag, 09.02"""
    try:
        date_obj = datetime.strptime(date_str, "%d.%m.%y")
        day = FULL_DAYS[date_obj.weekday()]
        return f"{day}, {date_obj.strftime('%d.%m')}"
    except Exception:
        return date_str


# ================= KEYBOARDS =================

# клавиатура для всех пользователей

MAIN_KEYBOARD = ReplyKeyboardMarkup(
    [
        ["📌 Mein Plan heute"],
        ["📅 Nach Datum", "👤 Nach Mitarbeiter"],
        ["🎉 Veranstaltungen"],
        ["➡️ Mein Plan nächste Woche"]
    ],
    resize_keyboard=True
)

# админ клавиатура

ADMIN_KEYBOARD = ReplyKeyboardMarkup(
    [
        ["📌 Mein Plan heute"],
        ["📅 Nach Datum", "👤 Nach Mitarbeiter"],
        ["🎉 Veranstaltungen"],
        ["➡️ Mein Plan nächste Woche"],
        ["🛠 Service Menu"]
    ],
    resize_keyboard=True
)

# клавиатура сервисного меня

SERVICE_KEYBOARD = ReplyKeyboardMarkup(
    [
        ["🔄 Reload", "📄 Log"],
        ["⬅️ Zurück"]
    ],
    resize_keyboard=True
)

# логика выбора клавиатуры

def get_main_keyboard(update: Update):
    username = update.effective_user.username
    if username == ADMIN_USERNAME:
        return ADMIN_KEYBOARD
    return MAIN_KEYBOARD



def employee_keyboard(df):
    names = sorted(set(", ".join(df["Mitarbeiter"]).split(", ")))
    rows = [names[i:i+2] for i in range(0, len(names), 2)]
    rows.append(["⬅️ Zurück"])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


# создание списка кнопок для логирования тоько нажатия кнопок


BUTTON_TEXTS = {
    "📌 Mein Plan heute",
    "📅 Nach Datum",
    "👤 Nach Mitarbeiter",
    "🎉 Veranstaltungen",
    "➡️ Mein Plan nächste Woche",
    "⬅️ Zurück",
    "📆 Ganze Woche"
}


# ================= 🔴 TODAY HIGHLIGHT =================

def highlight_today(date_str):
    today = datetime.now().strftime("%d.%m.%y")
    if date_str == today:
        return f"🔴 {format_date(date_str)}"
    return format_date(date_str)

def clean_button(text):
    return text.replace("🔴 ", "").strip()

def employee_dates_keyboard(dates):
    dates = [highlight_today(d) for d in dates]

    rows = [dates[i:i+2] for i in range(0, len(dates), 2)]
    rows.append(["📆 Ganze Woche"])
    rows.append(["⬅️ Zurück"])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)

def all_dates_keyboard(df):
    dates = sorted(df["Datum"].unique())
    dates = [highlight_today(d) for d in dates]

    rows = [dates[i:i+2] for i in range(0, len(dates), 2)]
    # rows.append(["📆 Ganze Woche"]) Удалил вся неделя
    rows.append(["⬅️ Zurück"])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


# ================= INLINE VERANSTALTUNGEN =================

def veranstaltungen_keyboard(customers_df):
    buttons = []

    for _, row in customers_df.iterrows():
        raw_date = row.get("Datum", "")
        kunde = row.get("Kunde", "")

        if not raw_date or not kunde:
            continue

        try:
            date_obj = datetime.strptime(raw_date, "%d.%m.%Y")
            date_short = date_obj.strftime("%d.%m")
        except Exception:
            date_short = raw_date

        label = f"📅 {date_short} – {kunde}"
        callback = f"event|{kunde}"

        buttons.append([
            InlineKeyboardButton(label, callback_data=callback)
        ])

    return InlineKeyboardMarkup(buttons)


# ================= START =================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text(
        "👋 Hallo!\n\n"
        "Ich kann dir den Arbeitsplan anzeigen.\n"
        "Bitte wähle eine Option ⬇️",
        reply_markup=get_main_keyboard(update)
    )


# ================= CALLBACK HANDLER =================

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data
    _, customers = load_tables()

    if data.startswith("event|"):
        kunde_name = data.split("|", 1)[1]

        match = customers[customers["Kunde"] == kunde_name]

        if match.empty:
            await query.message.reply_text("❌ Veranstaltung nicht gefunden.")
            return

        row = match.iloc[0]

        text = (
            f"📌 Veranstaltung\n\n"
            f"🏢 Kunde: {row.get('Kunde','')}\n"
            f"📅 Datum: {row.get('Datum','')}\n"
            f"⏰ Zeit: {row.get('Von','')} – {row.get('Bis','')}\n"
            f"📍 Ort: {row.get('Location Name','')}\n"
            f"🏠 Adresse: {row.get('Adresse','')}\n"
            f"👤 Kontakt: {row.get('Name','')}\n"
            f"📞 Tel: {row.get('Tel','')}\n"
            f"🎉 Anlass: {row.get('Anlass','')}\n"
            f"ℹ️ Info: {row.get('Info','')}\n"
            f"👥 Personenzahl: {row.get('Personenzahl','')}\n"
        )

        buttons = []

        if row.get("Link Packliste"):
            buttons.append(
                InlineKeyboardButton("🧰 Packliste", url=row["Link Packliste"])
            )

        if row.get("Adresse"):
            buttons.append(
                InlineKeyboardButton(
                    "📍 Location",
                    url=f"https://www.google.com/maps/dir/?api=1&destination={quote_plus(row['Adresse'])}"
                )
            )

        markup = InlineKeyboardMarkup([buttons]) if buttons else None

        await query.message.reply_text(text, reply_markup=markup)

# ================= ✅ Aufgaben zu diesem Event =================

        plan_df, _ = load_tables()

        tasks = plan_df[plan_df["Kunde"] == kunde_name]

        if not tasks.empty:
            await query.message.reply_text("🛠 Aufgaben für dieses Event:\n")

            # ✅ Gruppieren nach Datum wie bei Woche
            for date in sorted(tasks["Datum"].unique()):

                day_df = tasks[tasks["Datum"] == date]

                # Tag aus Tabelle holen (Freitag, Samstag usw.)
                # tag = day_df.iloc[0].get("Tag", "") столбец Tag больше не использую

                # ✅ Header wie Screenshot 2
                await query.message.reply_text(
                    f"📅 *{format_date_output(date)}*",
                    parse_mode="Markdown"
                )

                # Aufgaben dieses Tages ausgeben
                for _, task in day_df.iterrows():
                    task_text = (
                        f"⏰ {task.get('Uhrzeit','')} – {task.get('Aufgabe','')}\n"
                        f"👤 {task.get('Mitarbeiter','')}\n"
                        f"🚚 {task.get('Fahrzeug','')}\n"
                    )

                    # ✅ Information
                    if task.get("Information"):
                        task_text += f"ℹ️ {task.get('Information')}\n"

                    await query.message.reply_text(task_text)

        else:
            await query.message.reply_text("📭 Keine Aufgaben zu diesem Event gefunden.")
            
# ================= TEXT HANDLER =================

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()

    # ✅ LOG только если это кнопка
    if text in BUTTON_TEXTS:
        log_user_action(update, f"Pressed button: {text}")
    
    df, customers = load_tables()

    if text == "⬅️ Zurück":
        await start(update, context)
        return

    # ================= SERVICE MENU =================

    if text == "🛠 Service Menu":

        # 🔒 Только админ
        if update.effective_user.username != ADMIN_USERNAME:
            await update.message.reply_text("⛔ Zugriff verweigert.")
            return

        await update.message.reply_text(
            "🛠 Service Menu:",
            reply_markup=SERVICE_KEYBOARD
        )
        return



    if text == "🔄 Reload":

        if update.effective_user.username != ADMIN_USERNAME:
            return

        await reload_data(update, context)
        return


    if text == "📄 Log":

        if update.effective_user.username != ADMIN_USERNAME:
            return

        await show_log(update, context)
        return

    if text == "➡️ Mein Plan nächste Woche":

        # ✅ Проверяем доступ (как Mein Plan heute)
        name = await get_authorized_user(update)
        if not name:
            return

        # ✅ Загружаем следующую неделю
        next_df, next_customers = load_next_week_tables()

        # ✅ Фильтруем только задачи этого сотрудника
        my_next_df = next_df[
            next_df["Mitarbeiter"].str.contains(name, na=False)
        ]

        # ✅ Если задач нет
        if my_next_df.empty:
            await update.message.reply_text(
                "📭 Nächste Woche hast du keine Termine.",
                reply_markup=get_main_keyboard(update)
            )
            return

        # ✅ Показываем только его неделю
        await show_week(
            update,
            my_next_df,
            next_customers,
            "➡️ Dein Plan nächste Woche"
        )
        return



    if text == "📌 Mein Plan heute":
        await my_plan_today(update, df, customers)
        return

    if text == "📅 Nach Datum":
        context.user_data["mode"] = "date"
        await update.message.reply_text(
            "📅 Bitte Datum auswählen:",
            reply_markup=all_dates_keyboard(df)
        )
        return

    if text == "👤 Nach Mitarbeiter":
        context.user_data["mode"] = "employee_select"
        await update.message.reply_text(
            "👤 Bitte Mitarbeiter auswählen:",
            reply_markup=employee_keyboard(df)
        )
        return

    if context.user_data.get("mode") == "employee_select":
        employee = text
        context.user_data["employee"] = employee
        context.user_data["mode"] = "employee_dates"

        emp_df = df[df["Mitarbeiter"].str.contains(employee, na=False)]
        dates = sorted(emp_df["Datum"].unique())

        await update.message.reply_text(
            f"👤 {employee}\nBitte Datum auswählen:",
            reply_markup=employee_dates_keyboard(dates)
        )
        return

    if context.user_data.get("mode") == "employee_dates":
        employee = context.user_data["employee"]
        emp_df = df[df["Mitarbeiter"].str.contains(employee, na=False)]

        clean_text = clean_button(text)

        if clean_text == "📆 Ganze Woche":
            await show_week(update, emp_df, customers, f"👤 {employee} – Ganze Woche")
            return

        for full_date in emp_df["Datum"].unique():
            if format_date(full_date) == clean_text:
                day_df = emp_df[emp_df["Datum"] == full_date]

                await show_day(
                    update,
                    day_df,
                    customers,
                    f"👤 {employee} – {format_date_output(full_date)}"
                )
                return

    if context.user_data.get("mode") == "date":
        clean_text = clean_button(text)

        if clean_text == "📆 Ganze Woche":
            await show_week(update, df, customers, "📆 Ganze Woche")
            return

        for full_date in df["Datum"].unique():
            if format_date(full_date) == clean_text:
                day_df = df[df["Datum"] == full_date]

                await show_day(
                    update,
                    day_df,
                    customers,
                    f"📅 {format_date_output(full_date)}"
                )
                return

    if text == "🎉 Veranstaltungen":
        await update.message.reply_text(
            "🎉 Veranstaltungen:",
            reply_markup=veranstaltungen_keyboard(customers)
        )
        return

    await update.message.reply_text(
        "❓ Bitte benutze die Tasten unten.",
        reply_markup=get_main_keyboard(update)
    )


# ================= FEATURES =================

async def my_plan_today(update, df, customers):

    # ✅ Проверяем доступ через whitelist
    name = await get_authorized_user(update)
    if not name:
        return

    # ✅ Сегодняшняя дата
    today = datetime.now().strftime("%d.%m.%y")

    # ✅ Фильтруем задачи только этого сотрудника
    today_df = df[
        (df["Datum"] == today) &
        (df["Mitarbeiter"].str.contains(name, na=False))
    ]

    # Если задач нет
    if today_df.empty:
        await update.message.reply_text(
            "📭 Heute hast du keine Termine.",
            reply_markup=get_main_keyboard(update)
        )
        return

    # Показываем план дня
    await show_day(
        update,
        today_df,
        customers,
        f"📌 Dein Plan heute – {format_date_output(today)}"
    )
    
# ================= OUTPUT =================

async def show_day(update: Update, df, customers, header):
    await update.message.reply_text(f"📋 {header}")
    for _, row in df.iterrows():
        await send_task(update, row, customers)

    await update.message.reply_text(
        "👇 Weitere Optionen:",
        reply_markup=get_main_keyboard(update)
    )

async def show_week(update: Update, df, customers, header):
    await update.message.reply_text(f"📋 {header}")

    for date in sorted(df["Datum"].unique()):
        day_df = df[df["Datum"] == date]

        await update.message.reply_text(
            f"📅 *{format_date_output(date)}*",
            parse_mode="Markdown"
        )

        for _, row in day_df.iterrows():
            await send_task(update, row, customers)

    await update.message.reply_text(
        "👇 Weitere Optionen:",
        reply_markup=get_main_keyboard(update)
    )


# ================= TASK =================

async def send_task(update, row, customers):

    # ✅ Пропускаем пустые строки / черновики без даты
    if not row.get("Datum"):
        return
    
    kunde = row.get("Kunde", "")
    address = ""
    location_name = ""
    packliste_link = row.get("Packliste", "")

    if kunde:
        match = customers[customers["Kunde"] == kunde]
        if not match.empty:
            address = match.iloc[0].get("Adresse", "")
            location_name = match.iloc[0].get("Location Name", "")

    text = (
        f"⏰ {row['Uhrzeit']} – {row['Aufgabe']}\n"
        f"👤 {row['Mitarbeiter']}\n"
        f"🚚 {row['Fahrzeug']}\n"
    )

    if kunde:
        text += f"🤝 {kunde}\n"

    if location_name:
        text += f"📍 {location_name}\n"

    if row.get("Information"):
        text += f"ℹ️ {row['Information']}\n"

    buttons = []

    if packliste_link:
        buttons.append(
            InlineKeyboardButton("🧰 Equipment", url=packliste_link)
        )

    if address:
        buttons.append(
            InlineKeyboardButton(
                "📍 Location",
                url=f"https://www.google.com/maps/dir/?api=1&destination={quote_plus(address)}"
            )
        )

    markup = InlineKeyboardMarkup([buttons]) if buttons else None

    await update.message.reply_text(text, reply_markup=markup)


# ================= MAIN =================

def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))

    # ✅ Reload Command
    app.add_handler(CommandHandler("reload", reload_data))

    # log view
    app.add_handler(CommandHandler("log", show_log))

    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    print("🤖 Bot läuft...")
    app.run_polling()

if __name__ == "__main__":
    main()
