import os
import secrets
import time
import random
import json
from functools import wraps
from math import isfinite, radians, cos, sin, asin, sqrt
from pathlib import Path

from flask import Flask, abort, g, jsonify, request, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

ROOT = Path(__file__).resolve().parent
app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("VICE_SECRET") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("VICE_HTTPS") == "1",
    MAX_CONTENT_LENGTH=16 * 1024,
)

DATABASE_URL = os.environ.get("DATABASE_URL")
USE_POSTGRES = bool(DATABASE_URL)

if USE_POSTGRES:
    import psycopg2
    from psycopg2.extras import RealDictCursor
else:
    import sqlite3


def db():
    if "db" not in g:
        if USE_POSTGRES:
            db_url = DATABASE_URL
            if "?sslmode=" not in db_url and "&sslmode=" not in db_url:
                separator = "&" if "?" in db_url else "?"
                db_url = db_url + separator + "sslmode=require"
            g.db = psycopg2.connect(db_url, cursor_factory=RealDictCursor)
        else:
            conn = sqlite3.connect(ROOT / "vice.db", timeout=10)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(error):
    db_conn = g.pop("db", None)
    if db_conn is not None:
        db_conn.close()


def generate_partner_code():
    letters = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(4))
    digits = "".join(secrets.choice("23456789") for _ in range(4))
    return letters + "-" + digits


def distance_meters(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = map(radians, [lat1, lng1, lat2, lng2])
    dlat = lat2 - lat1
    dlng = lng2 - lng1
    a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlng / 2) ** 2
    c = 2 * asin(sqrt(a))
    return 6371000 * c


BUSINESS_TYPES = {
    "kiosk": {"title": "📰 Киоск", "price": 500, "income": 50, "interval": 600},
    "cafe": {"title": "☕ Кофейня", "price": 1500, "income": 150, "interval": 600},
    "fastfood": {"title": "🍔 Фастфуд", "price": 3500, "income": 350, "interval": 600},
    "shop": {"title": "🏪 Магазин", "price": 8000, "income": 800, "interval": 600},
    "office": {"title": "🏢 Офис", "price": 20000, "income": 2000, "interval": 600},
}

ITEMS = {
    "wood": {"name": "🪵 Дерево", "type": "resource", "description": "Строительный материал"},
    "stone": {"name": "🪨 Камень", "type": "resource", "description": "Крепкий камень"},
    "metal": {"name": "⚙️ Металл", "type": "resource", "description": "Металлический слиток"},
    "hammer": {"name": "🔨 Молоток", "type": "tool", "description": "Инструмент для крафта"},
    "saw": {"name": "🪚 Пила", "type": "tool", "description": "Для распила дерева"},
    "bread": {"name": "🍞 Хлеб", "type": "food", "description": "Восстанавливает 20 энергии", "energy": 20},
    "meat": {"name": "🍖 Мясо", "type": "food", "description": "Восстанавливает 40 энергии", "energy": 40},
    "medkit": {"name": "💊 Аптечка", "type": "medicine", "description": "Восстанавливает 50 HP"},
    "key": {"name": "🗝️ Ключ", "type": "key", "description": "Открывает сундуки"},
    "artifact": {"name": "🔮 Артефакт", "type": "quest", "description": "Загадочный предмет из старого мира"},
    "map_piece": {"name": "🗺️ Фрагмент карты", "type": "quest", "description": "Часть карты сокровищ"},
}

RECIPES = {
    "hammer": {"name": "🔨 Молоток", "ingredients": {"metal": 2, "wood": 1}, "result": 1},
    "saw": {"name": "🪚 Пила", "ingredients": {"metal": 1, "wood": 2}, "result": 1},
    "bread": {"name": "🍞 Хлеб", "ingredients": {"wood": 1}, "result": 2},
    "medkit": {"name": "💊 Аптечка", "ingredients": {"metal": 1, "stone": 1}, "result": 1},
}

STORY_CHAPTERS = [
    {
        "id": "chapter_1",
        "title": "🌅 Глава 1: Пробуждение",
        "description": "Ты очнулся в заброшенном городе. Старик у костра говорит, что знает тебя...",
        "npc": "old_man",
        "dialogue": [
            {"speaker": "old_man", "text": "Эй, ты! Наконец-то очнулся. Я ждал тебя три дня."},
            {"speaker": "old_man", "text": "Мир изменился. Города опустели. Но есть надежда."},
            {"speaker": "old_man", "text": "Найди 3 фрагмента карты. Они у разных торговцев."},
        ],
        "objectives": [
            {"type": "collect", "item": "map_piece", "count": 3, "description": "Собери 3 фрагмента карты"},
        ],
        "reward_cash": 500,
        "reward_hearts": 5,
        "reward_xp": 200,
        "reward_items": {"artifact": 1},
    },
    {
        "id": "chapter_2",
        "title": "🤝 Глава 2: Первый контакт",
        "description": "Торговец в северном городе готов обменять фрагмент карты на редкий ресурс.",
        "npc": "trader",
        "dialogue": [
            {"speaker": "trader", "text": "Приветствую, путник. У меня есть то, что тебе нужно."},
            {"speaker": "trader", "text": "Но просто так не отдам. Принеси мне 5 металла."},
        ],
        "objectives": [
            {"type": "collect", "item": "metal", "count": 5, "description": "Принеси 5 металла торговцу"},
        ],
        "reward_cash": 1000,
        "reward_hearts": 10,
        "reward_xp": 300,
        "reward_items": {"map_piece": 1},
    },
    {
        "id": "chapter_3",
        "title": "🔮 Глава 3: Тайна старого мира",
        "description": "Таинственный незнакомец предлагает сделку: артефакт в обмен на услугу.",
        "npc": "stranger",
        "dialogue": [
            {"speaker": "stranger", "text": "Тсс... Не оборачивайся. Я знаю, зачем ты здесь."},
            {"speaker": "stranger", "text": "Выполни одно задание — доставь посылку на юг. Тогда поговорим."},
        ],
        "objectives": [
            {"type": "task", "task_type": "delivery", "count": 1, "description": "Выполни 1 задание на доставку"},
        ],
        "reward_cash": 2000,
        "reward_hearts": 15,
        "reward_xp": 500,
        "reward_items": {"artifact": 1},
    },
    {
        "id": "chapter_4",
        "title": "⚖️ Глава 4: Выбор пути",
        "description": "Два лидера предлагают разные пути. Выбери wisely.",
        "npc": "leader",
        "dialogue": [
            {"speaker": "leader", "text": "Мир можно восстановить двумя путями."},
            {"speaker": "leader", "text": "Путь силы — собери 10000₽. Путь мудрости — достигни 10 уровня."},
        ],
        "objectives": [
            {"type": "choice", "options": [
                {"id": "power", "description": "Путь силы: накопи 10000₽", "check": "cash", "value": 10000},
                {"id": "wisdom", "description": "Путь мудрости: достигни 10 уровня", "check": "level", "value": 10},
            ]},
        ],
        "reward_cash": 5000,
        "reward_hearts": 25,
        "reward_xp": 1000,
        "reward_items": {"artifact": 2},
    },
    {
        "id": "chapter_5",
        "title": "👑 Глава 5: Финал",
        "description": "Все артефакты собраны. Время изменить мир.",
        "npc": "old_man",
        "dialogue": [
            {"speaker": "old_man", "text": "Ты справился. Артефакты в твоих руках."},
            {"speaker": "old_man", "text": "Используй их мудро. Мир зависит от тебя."},
            {"speaker": "old_man", "text": "Поздравляю! Ты прошёл сюжетную линию!"},
        ],
        "objectives": [
            {"type": "collect", "item": "artifact", "count": 4, "description": "Собери 4 артефакта"},
        ],
        "reward_cash": 10000,
        "reward_hearts": 50,
        "reward_xp": 2000,
        "reward_items": {},
        "final": True,
    },
]

NPC_INFO = {
    "old_man": {"name": "👴 Старик", "location": "Центр города", "avatar": "👴"},
    "trader": {"name": "🧔 Торговец", "location": "Северный рынок", "avatar": "🧔"},
    "stranger": {"name": "🕵️ Незнакомец", "location": "Тёмный переулок", "avatar": "🕵️"},
    "leader": {"name": "👑 Лидер", "location": "Ратуша", "avatar": "👑"},
}


def init_db():
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL, lat REAL, lng REAL, located_at INTEGER,
                hearts INTEGER NOT NULL DEFAULT 0,
                cash INTEGER NOT NULL DEFAULT 5000,
                xp INTEGER NOT NULL DEFAULT 0,
                partner_code TEXT UNIQUE,
                partner_id INTEGER REFERENCES users(id)
            )
        """)
        conn.commit()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS friendships (
                a INTEGER NOT NULL REFERENCES users(id), b INTEGER NOT NULL REFERENCES users(id),
                sender INTEGER NOT NULL REFERENCES users(id), accepted INTEGER NOT NULL DEFAULT 0,
                CHECK (a < b), PRIMARY KEY (a, b)
            )
        """)
        conn.commit()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id SERIAL PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id),
                assignee INTEGER NOT NULL REFERENCES users(id), type TEXT NOT NULL DEFAULT 'reach',
                title TEXT NOT NULL, hearts INTEGER NOT NULL DEFAULT 1,
                reward TEXT NOT NULL DEFAULT '',
                cash INTEGER NOT NULL DEFAULT 0,
                lat REAL NOT NULL, lng REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending', done INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.commit()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS random_events (
                id SERIAL PRIMARY KEY, type TEXT NOT NULL, title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '', hearts INTEGER NOT NULL DEFAULT 0,
                cash INTEGER NOT NULL DEFAULT 0,
                lat REAL NOT NULL, lng REAL NOT NULL,
                expires_at INTEGER NOT NULL, claimed_by INTEGER
            )
        """)
        conn.commit()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS businesses (
                id SERIAL PRIMARY KEY, owner_id INTEGER NOT NULL REFERENCES users(id),
                type TEXT NOT NULL, title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                price INTEGER NOT NULL, income INTEGER NOT NULL,
                lat REAL NOT NULL, lng REAL NOT NULL,
                purchased_at INTEGER NOT NULL,
                last_collect INTEGER NOT NULL
            )
        """)
        conn.commit()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS inventory (
                user_id INTEGER NOT NULL REFERENCES users(id),
                item_id TEXT NOT NULL,
                quantity INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, item_id)
            )
        """)
        conn.commit()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS market (
                id SERIAL PRIMARY KEY, seller_id INTEGER NOT NULL REFERENCES users(id),
                item_id TEXT NOT NULL, quantity INTEGER NOT NULL,
                price INTEGER NOT NULL, created_at INTEGER NOT NULL
            )
        """)
        conn.commit()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_stats (
                user_id INTEGER PRIMARY KEY REFERENCES users(id),
                tasks_done INTEGER NOT NULL DEFAULT 0,
                events_claimed INTEGER NOT NULL DEFAULT 0,
                dates_done INTEGER NOT NULL DEFAULT 0,
                businesses_owned INTEGER NOT NULL DEFAULT 0,
                deliveries_done INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.commit()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_achievements (
                user_id INTEGER NOT NULL REFERENCES users(id),
                achievement_id TEXT NOT NULL,
                earned_at INTEGER NOT NULL,
                PRIMARY KEY (user_id, achievement_id)
            )
        """)
        conn.commit()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS story_progress (
                user_id INTEGER NOT NULL REFERENCES users(id),
                chapter_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'locked',
                choice TEXT,
                started_at INTEGER,
                completed_at INTEGER,
                PRIMARY KEY (user_id, chapter_id)
            )
        """)
        conn.commit()
        migrations = [
            "ALTER TABLE users ADD COLUMN hearts INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN cash INTEGER NOT NULL DEFAULT 5000",
            "ALTER TABLE users ADD COLUMN xp INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN partner_code TEXT UNIQUE",
            "ALTER TABLE users ADD COLUMN partner_id INTEGER REFERENCES users(id)",
            "ALTER TABLE tasks ADD COLUMN hearts INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE tasks ADD COLUMN cash INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE tasks ADD COLUMN reward TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE tasks ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'",
            "ALTER TABLE random_events ADD COLUMN cash INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE user_stats ADD COLUMN deliveries_done INTEGER NOT NULL DEFAULT 0",
        ]
        for col_sql in migrations:
            try:
                cur.execute(col_sql)
                conn.commit()
            except Exception:
                conn.rollback()
        cur.close()
    else:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, lat REAL, lng REAL, located_at INTEGER, hearts INTEGER NOT NULL DEFAULT 0, cash INTEGER NOT NULL DEFAULT 5000, xp INTEGER NOT NULL DEFAULT 0, partner_code TEXT UNIQUE, partner_id INTEGER REFERENCES users(id));
            CREATE TABLE IF NOT EXISTS friendships (a INTEGER NOT NULL REFERENCES users(id), b INTEGER NOT NULL REFERENCES users(id), sender INTEGER NOT NULL REFERENCES users(id), accepted INTEGER NOT NULL DEFAULT 0, CHECK (a < b), PRIMARY KEY (a, b));
            CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id), assignee INTEGER NOT NULL REFERENCES users(id), type TEXT NOT NULL DEFAULT 'reach', title TEXT NOT NULL, hearts INTEGER NOT NULL DEFAULT 1, cash INTEGER NOT NULL DEFAULT 0, reward TEXT NOT NULL DEFAULT '', lat REAL NOT NULL, lng REAL NOT NULL, status TEXT NOT NULL DEFAULT 'pending', done INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS random_events (id INTEGER PRIMARY KEY, type TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', hearts INTEGER NOT NULL DEFAULT 0, cash INTEGER NOT NULL DEFAULT 0, lat REAL NOT NULL, lng REAL NOT NULL, expires_at INTEGER NOT NULL, claimed_by INTEGER);
            CREATE TABLE IF NOT EXISTS businesses (id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL REFERENCES users(id), type TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', price INTEGER NOT NULL, income INTEGER NOT NULL, lat REAL NOT NULL, lng REAL NOT NULL, purchased_at INTEGER NOT NULL, last_collect INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS inventory (user_id INTEGER NOT NULL REFERENCES users(id), item_id TEXT NOT NULL, quantity INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user_id, item_id));
            CREATE TABLE IF NOT EXISTS market (id INTEGER PRIMARY KEY, seller_id INTEGER NOT NULL REFERENCES users(id), item_id TEXT NOT NULL, quantity INTEGER NOT NULL, price INTEGER NOT NULL, created_at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS user_stats (user_id INTEGER PRIMARY KEY REFERENCES users(id), tasks_done INTEGER NOT NULL DEFAULT 0, events_claimed INTEGER NOT NULL DEFAULT 0, dates_done INTEGER NOT NULL DEFAULT 0, businesses_owned INTEGER NOT NULL DEFAULT 0, deliveries_done INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS user_achievements (user_id INTEGER NOT NULL REFERENCES users(id), achievement_id TEXT NOT NULL, earned_at INTEGER NOT NULL, PRIMARY KEY (user_id, achievement_id));
            CREATE TABLE IF NOT EXISTS story_progress (user_id INTEGER NOT NULL REFERENCES users(id), chapter_id TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'locked', choice TEXT, started_at INTEGER, completed_at INTEGER, PRIMARY KEY (user_id, chapter_id));
        """)


with app.app_context():
    init_db()


@app.before_request
def json_only():
    if request.path.startswith("/api/") and request.method == "POST":
        if request.mimetype != "application/json" or not isinstance(request.get_json(silent=True), dict):
            abort(400, "Некорректный JSON.")


@app.errorhandler(HTTPException)
def http_error(error):
    if request.path.startswith("/api/"):
        return jsonify(error=error.description), error.code
    return error


@app.after_request
def no_cache(response):
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "uid" not in session:
            abort(401, "Войдите в аккаунт.")
        return fn(*args, **kwargs)
    return wrapper


def text_field(name, minimum, maximum, label):
    value = request.json.get(name)
    if not isinstance(value, str):
        abort(400, "Заполните поле «" + label + "».")
    value = value.strip()
    if not minimum <= len(value) <= maximum:
        abort(400, "«" + label + "»: от " + str(minimum) + " до " + str(maximum) + " символов.")
    return value


def coordinates():
    lat, lng = request.json.get("lat"), request.json.get("lng")
    for value, limit in ((lat, 85.0511), (lng, 180)):
        if type(value) not in (float, int) or not -limit <= value <= limit or not isfinite(value):
            abort(400, "Некорректные координаты.")
    return lat, lng


def pair(x, y):
    return min(x, y), max(x, y)


def xp_for_level(level):
    return 500 * level


def level_from_xp(xp):
    level = 1
    while xp >= xp_for_level(level):
        xp -= xp_for_level(level)
        level += 1
    return level, xp


def add_xp(uid, amount):
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("UPDATE users SET xp = xp + %s WHERE id = %s", (amount, uid))
        cur.execute("SELECT xp FROM users WHERE id = %s", (uid,))
        row = cur.fetchone()
        conn.commit()
        cur.close()
        return row["xp"]
    else:
        conn.execute("UPDATE users SET xp = xp + ? WHERE id = ?", (amount, uid))
        row = conn.execute("SELECT xp FROM users WHERE id = ?", (uid,)).fetchone()
        conn.commit()
        return row["xp"]


def inc_stat(uid, stat_name, amount=1):
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM user_stats WHERE user_id = %s", (uid,))
        if not cur.fetchone():
            cur.execute("INSERT INTO user_stats(user_id) VALUES(%s)", (uid,))
        cur.execute("UPDATE user_stats SET " + stat_name + " = " + stat_name + " + %s WHERE user_id = %s", (amount, uid))
        conn.commit()
        cur.close()
    else:
        if not conn.execute("SELECT 1 FROM user_stats WHERE user_id = ?", (uid,)).fetchone():
            conn.execute("INSERT INTO user_stats(user_id) VALUES(?)", (uid,))
        conn.execute("UPDATE user_stats SET " + stat_name + " = " + stat_name + " + ? WHERE user_id = ?", (amount, uid))
        conn.commit()


def get_inventory(uid):
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT item_id, quantity FROM inventory WHERE user_id = %s", (uid,))
        items = {r["item_id"]: r["quantity"] for r in cur.fetchall()}
        cur.close()
    else:
        rows = conn.execute("SELECT item_id, quantity FROM inventory WHERE user_id = ?", (uid,)).fetchall()
        items = {r["item_id"]: r["quantity"] for r in rows}
    return items


def add_to_inventory(uid, item_id, quantity):
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO inventory(user_id, item_id, quantity) VALUES(%s, %s, %s)
            ON CONFLICT (user_id, item_id) DO UPDATE SET quantity = inventory.quantity + %s
        """, (uid, item_id, quantity, quantity))
        conn.commit()
        cur.close()
    else:
        existing = conn.execute("SELECT quantity FROM inventory WHERE user_id = ? AND item_id = ?", (uid, item_id)).fetchone()
        if existing:
            conn.execute("UPDATE inventory SET quantity = quantity + ? WHERE user_id = ? AND item_id = ?", (quantity, uid, item_id))
        else:
            conn.execute("INSERT INTO inventory(user_id, item_id, quantity) VALUES(?, ?, ?)", (uid, item_id, quantity))
        conn.commit()


def remove_from_inventory(uid, item_id, quantity):
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT quantity FROM inventory WHERE user_id = %s AND item_id = %s", (uid, item_id))
        row = cur.fetchone()
        if not row or row["quantity"] < quantity:
            cur.close()
            return False
        cur.execute("UPDATE inventory SET quantity = quantity - %s WHERE user_id = %s AND item_id = %s", (quantity, uid, item_id))
        conn.commit()
        cur.close()
    else:
        row = conn.execute("SELECT quantity FROM inventory WHERE user_id = ? AND item_id = ?", (uid, item_id)).fetchone()
        if not row or row["quantity"] < quantity:
            return False
        conn.execute("UPDATE inventory SET quantity = quantity - ? WHERE user_id = ? AND item_id = ?", (quantity, uid, item_id))
        conn.commit()
    return True


def generate_random_event(center_lat, center_lng, radius_km=2):
    event_types = [
        {"type": "find", "title": "🎁 Находка", "description": "Ты нашёл кошелёк!", "cash": (100, 300), "hearts": (1, 2), "time": 600, "items": {"wood": (1, 3)}},
        {"type": "bonus", "title": "⭐ Удача", "description": "Удача улыбнулась!", "cash": (200, 500), "hearts": (2, 3), "time": 300, "items": {"stone": (1, 2)}},
        {"type": "quest", "title": "🎯 Мини-квест", "description": "Дойди за 3 минуты!", "cash": (300, 800), "hearts": (3, 4), "time": 180, "items": {"metal": (1, 2)}},
        {"type": "rare", "title": "💎 Редкое", "description": "Большая награда!", "cash": (1000, 3000), "hearts": (4, 5), "time": 900, "items": {"key": (1, 1)}},
        {"type": "mystery", "title": "👻 Мистика", "description": "Странное место...", "cash": (200, 600), "hearts": (2, 3), "time": 480, "items": {"medkit": (1, 1)}},
    ]
    event = random.choice(event_types)
    angle = random.uniform(0, 2 * 3.14159)
    distance = random.uniform(0.1, radius_km)
    lat_offset = (distance / 111) * cos(angle)
    lng_offset = (distance / (111 * cos(radians(center_lat)))) * sin(angle)
    event_lat = center_lat + lat_offset
    event_lng = center_lng + lng_offset
    cash = random.randint(event["cash"][0], event["cash"][1])
    hearts = random.randint(event["hearts"][0], event["hearts"][1])
    items_found = {}
    for item_id, (min_q, max_q) in event.get("items", {}).items():
        items_found[item_id] = random.randint(min_q, max_q)
    return {
        "type": event["type"],
        "title": event["title"],
        "description": event["description"],
        "cash": cash,
        "hearts": hearts,
        "items": items_found,
        "lat": event_lat,
        "lng": event_lng,
        "expires_at": int(time.time()) + event["time"]
    }


@app.get("/")
def home():
    return app.send_static_file("index.html")


@app.post("/api/register")
def register():
    name = text_field("name", 2, 28, "Ник")
    password = request.json.get("password")
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        abort(400, "Пароль от 8 до 128 символов.")
    code = generate_partner_code()
    try:
        conn = db()
        if USE_POSTGRES:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO users(name,name_key,password_hash,hearts,cash,xp,partner_code) VALUES(%s,%s,%s,0,5000,0,%s) RETURNING id",
                (name, name.casefold(), generate_password_hash(password), code),
            )
            row = cur.fetchone()
            uid = row["id"]
            # Создаём запись только для первой главы
            cur.execute("INSERT INTO story_progress(user_id, chapter_id, status, started_at) VALUES(%s, 'chapter_1', 'available', %s)", (uid, int(time.time())))
            conn.commit()
            cur.close()
        else:
            cur = conn.execute(
                "INSERT INTO users(name,name_key,password_hash,hearts,cash,xp,partner_code) VALUES(?,?,?,0,5000,0,?)",
                (name, name.casefold(), generate_password_hash(password), code),
            )
            uid = cur.lastrowid
            # Создаём запись только для первой главы
            conn.execute("INSERT INTO story_progress(user_id, chapter_id, status, started_at) VALUES(?, 'chapter_1', 'available', ?)", (uid, int(time.time())))
            conn.commit()
    except Exception as e:
        if "unique" in str(e).lower() or "duplicate" in str(e).lower():
            abort(409, "Этот ник уже занят.")
        raise
    session.clear()
    session["uid"] = uid
    return jsonify(ok=True, partner_code=code)


@app.post("/api/login")
def login():
    name = text_field("name", 2, 28, "Ник")
    password = request.json.get("password")
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE name_key=%s", (name.casefold(),))
        user = cur.fetchone()
        cur.close()
    else:
        user = conn.execute("SELECT * FROM users WHERE name_key=?", (name.casefold(),)).fetchone()
    if not user or not check_password_hash(user["password_hash"], password):
        abort(401, "Неверный ник или пароль.")
    session.clear()
    session["uid"] = user["id"]
    return jsonify(ok=True)


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.get("/api/state")
@auth
def state():
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT id,name,lat,lng,located_at,hearts,cash,xp,partner_code,partner_id FROM users WHERE id=%s", (uid,))
        me = cur.fetchone()
        if me is None:
            cur.close()
            session.clear()
            abort(401, "Пользователь не найден. Войдите заново.")
        level, xp_in_level = level_from_xp(me["xp"])
        me_dict = dict(me)
        me_dict["level"] = level
        me_dict["xp_in_level"] = xp_in_level
        me_dict["xp_for_next"] = xp_for_level(level)
        cur.execute("""
            SELECT u.id,u.name,f.accepted,f.sender,
                   CASE WHEN f.accepted = 1 THEN u.lat END AS lat,
                   CASE WHEN f.accepted = 1 THEN u.lng END AS lng,
                   CASE WHEN f.accepted = 1 THEN u.located_at END AS located_at,
                   CASE WHEN f.accepted = 1 THEN u.hearts END AS hearts,
                   CASE WHEN f.accepted = 1 THEN u.cash END AS cash
            FROM friendships f
            JOIN users u ON u.id=CASE WHEN f.a=%s THEN f.b ELSE f.a END
            WHERE f.a=%s OR f.b=%s
            ORDER BY u.name
        """, (uid, uid, uid))
        links = cur.fetchall()
        cur.execute("""
            SELECT t.*,o.name AS owner_name,a.name AS assignee_name
            FROM tasks t
            JOIN users o ON o.id=t.owner
            JOIN users a ON a.id=t.assignee
            WHERE t.owner=%s OR t.assignee=%s
            ORDER BY t.id DESC
        """, (uid, uid))
        tasks = cur.fetchall()
        partner_info = None
        partner_nearby = False
        if me["partner_id"]:
            cur.execute("SELECT id,name,lat,lng,located_at,hearts,cash FROM users WHERE id=%s", (me["partner_id"],))
            partner = cur.fetchone()
            if partner:
                partner_info = dict(partner)
                if me["lat"] and me["lng"] and partner["lat"] and partner["lng"]:
                    dist = distance_meters(me["lat"], me["lng"], partner["lat"], partner["lng"])
                    partner_nearby = dist <= 100
        cur.close()
    else:
        me = conn.execute("SELECT id,name,lat,lng,located_at,hearts,cash,xp,partner_code,partner_id FROM users WHERE id=?", (uid,)).fetchone()
        if me is None:
            session.clear()
            abort(401, "Пользователь не найден. Войдите заново.")
        level, xp_in_level = level_from_xp(me["xp"])
        me_dict = dict(me)
        me_dict["level"] = level
        me_dict["xp_in_level"] = xp_in_level
        me_dict["xp_for_next"] = xp_for_level(level)
        links = conn.execute("""
            SELECT u.id,u.name,f.accepted,f.sender,
                   CASE WHEN f.accepted = 1 THEN u.lat END AS lat,
                   CASE WHEN f.accepted = 1 THEN u.lng END AS lng,
                   CASE WHEN f.accepted = 1 THEN u.located_at END AS located_at,
                   CASE WHEN f.accepted = 1 THEN u.hearts END AS hearts,
                   CASE WHEN f.accepted = 1 THEN u.cash END AS cash
            FROM friendships f
            JOIN users u ON u.id=CASE WHEN f.a=? THEN f.b ELSE f.a END
            WHERE f.a=? OR f.b=?
            ORDER BY u.name
        """, (uid, uid, uid)).fetchall()
        tasks = conn.execute("""
            SELECT t.*,o.name AS owner_name,a.name AS assignee_name
            FROM tasks t
            JOIN users o ON o.id=t.owner
            JOIN users a ON a.id=t.assignee
            WHERE t.owner=? OR t.assignee=?
            ORDER BY t.id DESC
        """, (uid, uid)).fetchall()
        partner_info = None
        partner_nearby = False
        if me["partner_id"]:
            partner = conn.execute("SELECT id,name,lat,lng,located_at,hearts,cash FROM users WHERE id=?", (me["partner_id"],)).fetchone()
            if partner:
                partner_info = dict(partner)
                if me["lat"] and me["lng"] and partner["lat"] and partner["lng"]:
                    dist = distance_meters(me["lat"], me["lng"], partner["lat"], partner["lng"])
                    partner_nearby = dist <= 100
    inventory = get_inventory(uid)
    return jsonify(
        me=me_dict,
        links=[dict(r) for r in links],
        tasks=[dict(r) for r in tasks],
        partner=partner_info,
        partner_nearby=partner_nearby,
        inventory=inventory,
    )


@app.get("/api/partner/code")
@auth
def get_partner_code():
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT partner_code FROM users WHERE id=%s", (uid,))
        row = cur.fetchone()
        cur.close()
    else:
        row = conn.execute("SELECT partner_code FROM users WHERE id=?", (uid,)).fetchone()
    if not row or not row["partner_code"]:
        abort(404, "Код не найден")
    return jsonify(code=row["partner_code"])


@app.post("/api/partner/link")
@auth
def link_partner():
    uid = session["uid"]
    code = request.json.get("code")
    if not isinstance(code, str):
        abort(400, "Введите код партнёра.")
    code = code.strip().upper()
    if len(code) != 9 or code[4] != "-":
        abort(400, "Неверный формат кода. Пример: ABCD-1234")
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT id,name FROM users WHERE partner_code=%s AND id!=%s", (code, uid))
        other = cur.fetchone()
        if not other:
            cur.close()
            abort(404, "Игрок с таким кодом не найден.")
        cur.execute("SELECT partner_id FROM users WHERE id=%s", (uid,))
        me = cur.fetchone()
        if me and me["partner_id"]:
            cur.close()
            abort(400, "У вас уже есть партнёр. Сначала разорвите связь.")
        cur.execute("UPDATE users SET partner_id=%s WHERE id=%s", (other["id"], uid))
        cur.execute("UPDATE users SET partner_id=%s WHERE id=%s", (uid, other["id"]))
        conn.commit()
        cur.close()
    else:
        other = conn.execute("SELECT id,name FROM users WHERE partner_code=? AND id!=?", (code, uid)).fetchone()
        if not other:
            abort(404, "Игрок с таким кодом не найден.")
        me = conn.execute("SELECT partner_id FROM users WHERE id=?", (uid,)).fetchone()
        if me and me["partner_id"]:
            abort(400, "У вас уже есть партнёр. Сначала разорвите связь.")
        conn.execute("UPDATE users SET partner_id=? WHERE id=?", (other["id"], uid))
        conn.execute("UPDATE users SET partner_id=? WHERE id=?", (uid, other["id"]))
        conn.commit()
    return jsonify(ok=True, partner_name=other["name"])


@app.post("/api/partner/unlink")
@auth
def unlink_partner():
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT partner_id FROM users WHERE id=%s", (uid,))
        me = cur.fetchone()
        cur.execute("UPDATE users SET partner_id=NULL WHERE id=%s", (uid,))
        if me and me["partner_id"]:
            cur.execute("UPDATE users SET partner_id=NULL WHERE id=%s", (me["partner_id"],))
        conn.commit()
        cur.close()
    else:
        me = conn.execute("SELECT partner_id FROM users WHERE id=?", (uid,)).fetchone()
        conn.execute("UPDATE users SET partner_id=NULL WHERE id=?", (uid,))
        if me and me["partner_id"]:
            conn.execute("UPDATE users SET partner_id=NULL WHERE id=?", (me["partner_id"],))
        conn.commit()
    return jsonify(ok=True)


@app.post("/api/friends")
@auth
def add_friend():
    uid = session["uid"]
    name = text_field("name", 2, 28, "Ник")
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT id FROM users WHERE name_key=%s", (name.casefold(),))
        other = cur.fetchone()
        cur.close()
    else:
        other = conn.execute("SELECT id FROM users WHERE name_key=?", (name.casefold(),)).fetchone()
    if not other or other["id"] == uid:
        abort(400, "Игрок не найден или это вы.")
    a, b = pair(uid, other["id"])
    try:
        conn = db()
        if USE_POSTGRES:
            cur = conn.cursor()
            cur.execute("INSERT INTO friendships(a,b,sender) VALUES(%s,%s,%s)", (a, b, uid))
            conn.commit()
            cur.close()
        else:
            conn.execute("INSERT INTO friendships(a,b,sender) VALUES(?,?,?)", (a, b, uid))
            conn.commit()
    except Exception as e:
        if "unique" in str(e).lower() or "duplicate" in str(e).lower():
            abort(409, "Связь уже существует.")
        raise
    return jsonify(ok=True)


@app.post("/api/friends/<int:other>/accept")
@auth
def accept_friend(other):
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("""
            UPDATE friendships SET accepted=1
            WHERE a=%s AND b=%s AND sender=%s AND accepted=0
        """, (*pair(uid, other), other))
        count = cur.rowcount
        conn.commit()
        cur.close()
    else:
        cur = conn.execute("""
            UPDATE friendships SET accepted=1
            WHERE a=? AND b=? AND sender=? AND accepted=0
        """, (*pair(uid, other), other))
        count = cur.rowcount
        conn.commit()
    if not count:
        abort(404, "Заявка не найдена.")
    return jsonify(ok=True)


@app.post("/api/location")
@auth
def location():
    uid = session["uid"]
    values = (None, None, None, uid) if request.json.get("hide") else (*coordinates(), int(time.time()), uid)
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("UPDATE users SET lat=%s,lng=%s,located_at=%s WHERE id=%s", values)
        conn.commit()
        cur.close()
    else:
        conn.execute("UPDATE users SET lat=?,lng=?,located_at=? WHERE id=?", values)
        conn.commit()
    return jsonify(ok=True)


@app.post("/api/tasks")
@auth
def create_task():
    uid = session["uid"]
    assignee = request.json.get("assignee")
    if type(assignee) is not int:
        abort(400, "Выберите исполнителя.")
    task_type = request.json.get("type")
    if task_type not in ("delivery", "pickup", "reach", "talk", "date"):
        abort(400, "Неверный тип задания.")
    title = text_field("title", 1, 180, "Описание")
    hearts = request.json.get("hearts")
    if type(hearts) is not int or not 1 <= hearts <= 5:
        abort(400, "Выберите от 1 до 5 сердечек.")
    cash = request.json.get("cash", 0)
    if type(cash) is not int or cash < 0:
        cash = 0
    lat, lng = coordinates()
    reward_str = "❤️" * hearts + (" + " + str(cash) + "₽" if cash > 0 else "")
    conn = db()
    if task_type == "date":
        if USE_POSTGRES:
            cur = conn.cursor()
            cur.execute("SELECT partner_id FROM users WHERE id=%s", (uid,))
            me = cur.fetchone()
            if not me or not me["partner_id"]:
                cur.close()
                abort(403, "Нужно сначала связаться с партнёром.")
            if me["partner_id"] != assignee:
                cur.close()
                abort(403, "Исполнителем свидания может быть только ваш партнёр.")
            cur.execute("""
                INSERT INTO tasks(owner,assignee,type,title,hearts,cash,reward,lat,lng,status)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending')
            """, (uid, assignee, task_type, title, hearts, cash, reward_str, lat, lng))
            conn.commit()
            cur.close()
        else:
            me = conn.execute("SELECT partner_id FROM users WHERE id=?", (uid,)).fetchone()
            if not me or not me["partner_id"]:
                abort(403, "Нужно сначала связаться с партнёром.")
            if me["partner_id"] != assignee:
                abort(403, "Исполнителем свидания может быть только ваш партнёр.")
            conn.execute("""
                INSERT INTO tasks(owner,assignee,type,title,hearts,cash,reward,lat,lng,status)
                VALUES(?,?,?,?,?,?,?,?,?,'pending')
            """, (uid, assignee, task_type, title, hearts, cash, reward_str, lat, lng))
            conn.commit()
    else:
        if USE_POSTGRES:
            cur = conn.cursor()
            cur.execute("""
                SELECT 1 FROM friendships WHERE a=%s AND b=%s AND accepted=1
            """, pair(uid, assignee))
            friend = cur.fetchone()
            if not friend:
                cur.close()
                abort(403, "Только для друзей.")
            cur.execute("""
                INSERT INTO tasks(owner,assignee,type,title,hearts,cash,reward,lat,lng,status)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending')
            """, (uid, assignee, task_type, title, hearts, cash, reward_str, lat, lng))
            conn.commit()
            cur.close()
            if task_type == "delivery":
                inc_stat(uid, "deliveries_done")
        else:
            friend = conn.execute("""
                SELECT 1 FROM friendships WHERE a=? AND b=? AND accepted=1
            """, pair(uid, assignee)).fetchone()
            if not friend:
                abort(403, "Только для друзей.")
            conn.execute("""
                INSERT INTO tasks(owner,assignee,type,title,hearts,cash,reward,lat,lng,status)
                VALUES(?,?,?,?,?,?,?,?,?,'pending')
            """, (uid, assignee, task_type, title, hearts, cash, reward_str, lat, lng))
            conn.commit()
            if task_type == "delivery":
                inc_stat(uid, "deliveries_done")
    return jsonify(ok=True)


@app.post("/api/tasks/<int:task_id>/accept")
@auth
def accept_task(task_id):
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT status FROM tasks WHERE id=%s AND assignee=%s", (task_id, uid))
        task = cur.fetchone()
        if not task:
            cur.close()
            abort(404, "Задание не найдено")
        if task["status"] != "pending":
            cur.close()
            abort(400, "Задание уже принято или выполнено")
        cur.execute("SELECT id FROM tasks WHERE assignee=%s AND status='accepted'", (uid,))
        if cur.fetchone():
            cur.close()
            abort(400, "У вас уже есть принятое задание.")
        cur.execute("UPDATE tasks SET status='accepted' WHERE id=%s", (task_id,))
        conn.commit()
        cur.close()
    else:
        task = conn.execute("SELECT status FROM tasks WHERE id=? AND assignee=?", (task_id, uid)).fetchone()
        if not task:
            abort(404, "Задание не найдено")
        if task["status"] != "pending":
            abort(400, "Задание уже принято или выполнено")
        active = conn.execute("SELECT id FROM tasks WHERE assignee=? AND status='accepted'", (uid,)).fetchone()
        if active:
            abort(400, "У вас уже есть принятое задание.")
        conn.execute("UPDATE tasks SET status='accepted' WHERE id=?", (task_id,))
        conn.commit()
    return jsonify(ok=True)


@app.post("/api/tasks/<int:task_id>/decline")
@auth
def decline_task(task_id):
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("UPDATE tasks SET status='pending' WHERE id=%s AND assignee=%s AND status='accepted'", (task_id, uid))
        count = cur.rowcount
        conn.commit()
        cur.close()
    else:
        cur = conn.execute("UPDATE tasks SET status='pending' WHERE id=? AND assignee=? AND status='accepted'", (task_id, uid))
        count = cur.rowcount
        conn.commit()
    if not count:
        abort(400, "Не удалось отказаться")
    return jsonify(ok=True)


@app.post("/api/tasks/<int:task_id>/done")
@auth
def complete_task(task_id):
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("""
            UPDATE tasks SET status='done', done=1 WHERE id=%s AND assignee=%s AND status='accepted'
        """, (task_id, session["uid"]))
        count = cur.rowcount
        conn.commit()
        cur.close()
    else:
        cur = conn.execute("""
            UPDATE tasks SET status='done', done=1 WHERE id=? AND assignee=? AND status='accepted'
        """, (task_id, session["uid"]))
        count = cur.rowcount
        conn.commit()
    if not count:
        abort(409, "Недоступно.")
    return jsonify(ok=True)


@app.post("/api/tasks/<int:task_id>/remove")
@auth
def remove_task(task_id):
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT hearts, cash, assignee FROM tasks WHERE id=%s AND owner=%s AND done=1", (task_id, session["uid"]))
        task = cur.fetchone()
        if not task:
            cur.close()
            abort(403, "Недоступно.")
        hearts = task["hearts"]
        cash = task["cash"]
        assignee_id = task["assignee"]
        cur.execute("DELETE FROM tasks WHERE id=%s AND owner=%s AND done=1", (task_id, session["uid"]))
        count = cur.rowcount
        if count:
            if hearts > 0:
                cur.execute("UPDATE users SET hearts=hearts+%s WHERE id=%s", (hearts, assignee_id))
            if cash > 0:
                cur.execute("UPDATE users SET cash=cash+%s WHERE id=%s", (cash, assignee_id))
            inc_stat(assignee_id, "tasks_done")
            add_xp(assignee_id, 50)
        conn.commit()
        cur.close()
    else:
        task = conn.execute("SELECT hearts, cash, assignee FROM tasks WHERE id=? AND owner=? AND done=1", (task_id, session["uid"])).fetchone()
        if not task:
            abort(403, "Недоступно.")
        hearts = task["hearts"]
        cash = task["cash"]
        assignee_id = task["assignee"]
        cur = conn.execute("DELETE FROM tasks WHERE id=? AND owner=? AND done=1", (task_id, session["uid"]))
        count = cur.rowcount
        if count:
            if hearts > 0:
                conn.execute("UPDATE users SET hearts=hearts+? WHERE id=?", (hearts, assignee_id))
            if cash > 0:
                conn.execute("UPDATE users SET cash=cash+? WHERE id=?", (cash, assignee_id))
            inc_stat(assignee_id, "tasks_done")
            add_xp(assignee_id, 50)
        conn.commit()
    if not count:
        abort(403, "Недоступно.")
    return jsonify(ok=True)


@app.post("/api/tasks/<int:task_id>/date-arrive")
@auth
def date_arrive(task_id):
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("""
            SELECT t.*, u.partner_id
            FROM tasks t
            JOIN users u ON u.id = t.owner
            WHERE t.id = %s AND t.type = 'date' AND (t.owner = %s OR t.assignee = %s)
        """, (task_id, uid, uid))
        task = cur.fetchone()
        if not task:
            cur.close()
            abort(404, "Свидание не найдено")
        if task["status"] != "accepted":
            cur.close()
            abort(400, "Свидание ещё не принято")
        partner_id = task["partner_id"]
        if not partner_id:
            cur.close()
            abort(400, "У автора свидания нет партнёра")
        cur.execute("SELECT lat, lng FROM users WHERE id = %s", (uid,))
        me = cur.fetchone()
        cur.execute("SELECT lat, lng FROM users WHERE id = %s", (partner_id,))
        partner = cur.fetchone()
        if not me["lat"] or not me["lng"] or not partner["lat"] or not partner["lng"]:
            cur.close()
            abort(400, "Оба должны опубликовать позицию")
        dist_me = distance_meters(me["lat"], me["lng"], task["lat"], task["lng"])
        dist_partner = distance_meters(partner["lat"], partner["lng"], task["lat"], task["lng"])
        if dist_me > 100:
            cur.close()
            abort(400, "Вы слишком далеко от точки (" + str(int(dist_me)) + "м). Нужно < 100м")
        if dist_partner > 100:
            cur.close()
            abort(400, "Партнёр ещё не дошёл до точки (" + str(int(dist_partner)) + "м)")
        hearts = task["hearts"] * 3
        cur.execute("UPDATE tasks SET status='done', done=1 WHERE id=%s", (task_id,))
        cur.execute("UPDATE users SET hearts=hearts+%s WHERE id=%s", (hearts, uid))
        cur.execute("UPDATE users SET hearts=hearts+%s WHERE id=%s", (hearts, partner_id))
        inc_stat(uid, "dates_done")
        inc_stat(partner_id, "dates_done")
        add_xp(uid, 200)
        add_xp(partner_id, 200)
        conn.commit()
        cur.close()
    else:
        task = conn.execute("""
            SELECT t.*, u.partner_id
            FROM tasks t
            JOIN users u ON u.id = t.owner
            WHERE t.id = ? AND t.type = 'date' AND (t.owner = ? OR t.assignee = ?)
        """, (task_id, uid, uid)).fetchone()
        if not task:
            abort(404, "Свидание не найдено")
        if task["status"] != "accepted":
            abort(400, "Свидание ещё не принято")
        partner_id = task["partner_id"]
        if not partner_id:
            abort(400, "У автора свидания нет партнёра")
        me = conn.execute("SELECT lat, lng FROM users WHERE id = ?", (uid,)).fetchone()
        partner = conn.execute("SELECT lat, lng FROM users WHERE id = ?", (partner_id,)).fetchone()
        if not me["lat"] or not me["lng"] or not partner["lat"] or not partner["lng"]:
            abort(400, "Оба должны опубликовать позицию")
        dist_me = distance_meters(me["lat"], me["lng"], task["lat"], task["lng"])
        dist_partner = distance_meters(partner["lat"], partner["lng"], task["lat"], task["lng"])
        if dist_me > 100:
            abort(400, "Вы слишком далеко от точки (" + str(int(dist_me)) + "м). Нужно < 100м")
        if dist_partner > 100:
            abort(400, "Партнёр ещё не дошёл до точки (" + str(int(dist_partner)) + "м)")
        hearts = task["hearts"] * 3
        conn.execute("UPDATE tasks SET status='done', done=1 WHERE id=?", (task_id,))
        conn.execute("UPDATE users SET hearts=hearts+? WHERE id=?", (hearts, uid))
        conn.execute("UPDATE users SET hearts=hearts+? WHERE id=?", (hearts, partner_id))
        inc_stat(uid, "dates_done")
        inc_stat(partner_id, "dates_done")
        add_xp(uid, 200)
        add_xp(partner_id, 200)
        conn.commit()
    return jsonify(ok=True, hearts_earned=hearts)


@app.get("/api/events")
@auth
def get_events():
    uid = session["uid"]
    now = int(time.time())
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("DELETE FROM random_events WHERE expires_at < %s", (now,))
        conn.commit()
        cur.execute("SELECT * FROM random_events WHERE claimed_by IS NULL ORDER BY expires_at ASC")
        events = cur.fetchall()
        cur.close()
    else:
        conn.execute("DELETE FROM random_events WHERE expires_at < ?", (now,))
        conn.commit()
        events = conn.execute("SELECT * FROM random_events WHERE claimed_by IS NULL ORDER BY expires_at ASC").fetchall()
    return jsonify(events=[dict(e) for e in events])


@app.post("/api/events/<int:event_id>/claim")
@auth
def claim_event(event_id):
    uid = session["uid"]
    conn = db()
    now = int(time.time())
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT * FROM random_events WHERE id = %s", (event_id,))
        event = cur.fetchone()
        if not event:
            cur.close()
            abort(404, "Событие не найдено")
        if event["expires_at"] < now:
            cur.close()
            abort(400, "Событие истекло")
        if event["claimed_by"] and event["claimed_by"] != uid:
            cur.close()
            abort(400, "Событие уже забрано")
        cur.execute("SELECT lat, lng FROM users WHERE id = %s", (uid,))
        me = cur.fetchone()
        if not me or not me["lat"] or not me["lng"]:
            cur.close()
            abort(400, "Нужно опубликовать позицию")
        dist = distance_meters(me["lat"], me["lng"], event["lat"], event["lng"])
        if dist > 50:
            cur.close()
            abort(400, "Вы слишком далеко (" + str(int(dist)) + "м). Нужно < 50м")
        cash = event["cash"]
        hearts = event["hearts"]
        items_found = event.get("items", {})
        cur.execute("UPDATE random_events SET claimed_by = %s WHERE id = %s", (uid, event_id))
        if cash > 0:
            cur.execute("UPDATE users SET cash = cash + %s WHERE id = %s", (cash, uid))
        if hearts > 0:
            cur.execute("UPDATE users SET hearts = hearts + %s WHERE id = %s", (hearts, uid))
        for item_id, qty in items_found.items():
            add_to_inventory(uid, item_id, qty)
        inc_stat(uid, "events_claimed")
        add_xp(uid, 30)
        conn.commit()
        cur.close()
    else:
        event = conn.execute("SELECT * FROM random_events WHERE id = ?", (event_id,)).fetchone()
        if not event:
            abort(404, "Событие не найдено")
        if event["expires_at"] < now:
            abort(400, "Событие истекло")
        if event["claimed_by"] and event["claimed_by"] != uid:
            abort(400, "Событие уже забрано")
        me = conn.execute("SELECT lat, lng FROM users WHERE id = ?", (uid,)).fetchone()
        if not me or not me["lat"] or not me["lng"]:
            abort(400, "Нужно опубликовать позицию")
        dist = distance_meters(me["lat"], me["lng"], event["lat"], event["lng"])
        if dist > 50:
            abort(400, "Вы слишком далеко (" + str(int(dist)) + "м). Нужно < 50м")
        cash = event["cash"]
        hearts = event["hearts"]
        items_found = event.get("items", {})
        conn.execute("UPDATE random_events SET claimed_by = ? WHERE id = ?", (uid, event_id))
        if cash > 0:
            conn.execute("UPDATE users SET cash = cash + ? WHERE id = ?", (cash, uid))
        if hearts > 0:
            conn.execute("UPDATE users SET hearts = hearts + ? WHERE id = ?", (hearts, uid))
        for item_id, qty in items_found.items():
            add_to_inventory(uid, item_id, qty)
        inc_stat(uid, "events_claimed")
        add_xp(uid, 30)
        conn.commit()
    return jsonify(ok=True, cash_earned=cash, hearts_earned=hearts, items_found=items_found)


@app.post("/api/events/generate")
@auth
def generate_event():
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT lat, lng FROM users WHERE id = %s", (uid,))
        me = cur.fetchone()
        if not me or not me["lat"] or not me["lng"]:
            cur.close()
            abort(400, "Нужно опубликовать позицию")
        event = generate_random_event(me["lat"], me["lng"], radius_km=2)
        cur.execute("""
            INSERT INTO random_events(type, title, description, cash, hearts, lat, lng, expires_at)
            VALUES(%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
        """, (event["type"], event["title"], event["description"], event["cash"], event["hearts"], event["lat"], event["lng"], event["expires_at"]))
        new_id = cur.fetchone()["id"]
        conn.commit()
        cur.close()
    else:
        me = conn.execute("SELECT lat, lng FROM users WHERE id = ?", (uid,)).fetchone()
        if not me or not me["lat"] or not me["lng"]:
            abort(400, "Нужно опубликовать позицию")
        event = generate_random_event(me["lat"], me["lng"], radius_km=2)
        cur = conn.execute("""
            INSERT INTO random_events(type, title, description, cash, hearts, lat, lng, expires_at)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?)
        """, (event["type"], event["title"], event["description"], event["cash"], event["hearts"], event["lat"], event["lng"], event["expires_at"]))
        new_id = cur.lastrowid
        conn.commit()
    return jsonify(ok=True, event_id=new_id)


@app.get("/api/businesses")
@auth
def get_businesses():
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT b.*, u.name AS owner_name FROM businesses b JOIN users u ON u.id = b.owner_id ORDER BY b.id DESC")
        businesses = cur.fetchall()
        cur.close()
    else:
        businesses = conn.execute("SELECT b.*, u.name AS owner_name FROM businesses b JOIN users u ON u.id = b.owner_id ORDER BY b.id DESC").fetchall()
    result = []
    for b in businesses:
        row = dict(b)
        bt = BUSINESS_TYPES.get(b["type"], {})
        interval = bt.get("interval", 600)
        now = int(time.time())
        elapsed = now - b["last_collect"]
        periods = max(0, elapsed // interval)
        pending = periods * b["income"]
        row["pending_income"] = pending
        row["is_owner"] = (b["owner_id"] == uid)
        result.append(row)
    return jsonify(businesses=result)


@app.get("/api/businesses/my")
@auth
def get_my_businesses():
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT * FROM businesses WHERE owner_id = %s ORDER BY id DESC", (uid,))
        businesses = cur.fetchall()
        cur.close()
    else:
        businesses = conn.execute("SELECT * FROM businesses WHERE owner_id = ? ORDER BY id DESC", (uid,)).fetchall()
    result = []
    for b in businesses:
        row = dict(b)
        bt = BUSINESS_TYPES.get(b["type"], {})
        interval = bt.get("interval", 600)
        now = int(time.time())
        elapsed = now - b["last_collect"]
        periods = max(0, elapsed // interval)
        pending = periods * b["income"]
        row["pending_income"] = pending
        result.append(row)
    return jsonify(businesses=result)


@app.post("/api/businesses/<int:business_id>/buy")
@auth
def buy_business(business_id):
    uid = session["uid"]
    btype = request.json.get("type")
    if btype not in BUSINESS_TYPES:
        abort(400, "Неверный тип бизнеса")
    bt = BUSINESS_TYPES[btype]
    lat = request.json.get("lat")
    lng = request.json.get("lng")
    if type(lat) not in (float, int) or type(lng) not in (float, int):
        abort(400, "Некорректные координаты")
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT cash FROM users WHERE id = %s", (uid,))
        me = cur.fetchone()
        if not me or me["cash"] < bt["price"]:
            cur.close()
            abort(400, "Недостаточно денег. Нужно " + str(bt["price"]) + "₽")
        cur.execute("""
            INSERT INTO businesses(owner_id, type, title, description, price, income, lat, lng, purchased_at, last_collect)
            VALUES(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
        """, (uid, btype, bt["title"], bt["title"], bt["price"], bt["income"], lat, lng, int(time.time()), int(time.time())))
        new_id = cur.fetchone()["id"]
        if bt["price"] > 0:
            cur.execute("UPDATE users SET cash = cash - %s WHERE id = %s", (bt["price"], uid))
        inc_stat(uid, "businesses_owned")
        add_xp(uid, 100)
        conn.commit()
        cur.close()
    else:
        me = conn.execute("SELECT cash FROM users WHERE id = ?", (uid,)).fetchone()
        if not me or me["cash"] < bt["price"]:
            abort(400, "Недостаточно денег. Нужно " + str(bt["price"]) + "₽")
        cur = conn.execute("""
            INSERT INTO businesses(owner_id, type, title, description, price, income, lat, lng, purchased_at, last_collect)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (uid, btype, bt["title"], bt["title"], bt["price"], bt["income"], lat, lng, int(time.time()), int(time.time())))
        new_id = cur.lastrowid
        if bt["price"] > 0:
            conn.execute("UPDATE users SET cash = cash - ? WHERE id = ?", (bt["price"], uid))
        inc_stat(uid, "businesses_owned")
        add_xp(uid, 100)
        conn.commit()
    return jsonify(ok=True, business_id=new_id)


@app.post("/api/businesses/<int:business_id>/collect")
@auth
def collect_business(business_id):
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT * FROM businesses WHERE id = %s AND owner_id = %s", (business_id, uid))
        b = cur.fetchone()
        if not b:
            cur.close()
            abort(404, "Бизнес не найден")
        bt = BUSINESS_TYPES.get(b["type"], {})
        interval = bt.get("interval", 600)
        now = int(time.time())
        elapsed = now - b["last_collect"]
        periods = max(0, elapsed // interval)
        if periods == 0:
            cur.close()
            abort(400, "Доход ещё не накопился")
        income = periods * b["income"]
        cur.execute("UPDATE businesses SET last_collect = %s WHERE id = %s", (now, business_id))
        cur.execute("UPDATE users SET cash = cash + %s WHERE id = %s", (income, uid))
        add_xp(uid, 10 * periods)
        conn.commit()
        cur.close()
    else:
        b = conn.execute("SELECT * FROM businesses WHERE id = ? AND owner_id = ?", (business_id, uid)).fetchone()
        if not b:
            abort(404, "Бизнес не найден")
        bt = BUSINESS_TYPES.get(b["type"], {})
        interval = bt.get("interval", 600)
        now = int(time.time())
        elapsed = now - b["last_collect"]
        periods = max(0, elapsed // interval)
        if periods == 0:
            abort(400, "Доход ещё не накопился")
        income = periods * b["income"]
        conn.execute("UPDATE businesses SET last_collect = ? WHERE id = ?", (now, business_id))
        conn.execute("UPDATE users SET cash = cash + ? WHERE id = ?", (income, uid))
        add_xp(uid, 10 * periods)
        conn.commit()
    return jsonify(ok=True, income=income)


@app.get("/api/inventory")
@auth
def get_inventory_api():
    uid = session["uid"]
    inventory = get_inventory(uid)
    result = []
    for item_id, qty in inventory.items():
        item = ITEMS.get(item_id, {})
        result.append({
            "item_id": item_id,
            "name": item.get("name", item_id),
            "type": item.get("type", "unknown"),
            "description": item.get("description", ""),
            "quantity": qty,
        })
    return jsonify(inventory=result)


@app.post("/api/inventory/use")
@auth
def use_item():
    uid = session["uid"]
    item_id = request.json.get("item_id")
    if item_id not in ITEMS:
        abort(400, "Предмет не найден")
    item = ITEMS[item_id]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT quantity FROM inventory WHERE user_id = %s AND item_id = %s", (uid, item_id))
        row = cur.fetchone()
        if not row or row["quantity"] <= 0:
            cur.close()
            abort(400, "Предмет не найден в инвентаре")
        if item["type"] == "food" and "energy" in item:
            cur.execute("SELECT energy, max_energy FROM users WHERE id = %s", (uid,))
            me = cur.fetchone()
            if not me:
                cur.close()
                abort(404, "Пользователь не найден")
            new_energy = min(me["max_energy"], me["energy"] + item["energy"])
            cur.execute("UPDATE users SET energy = %s WHERE id = %s", (new_energy, uid))
        cur.execute("UPDATE inventory SET quantity = quantity - 1 WHERE user_id = %s AND item_id = %s", (uid, item_id))
        conn.commit()
        cur.close()
    else:
        row = conn.execute("SELECT quantity FROM inventory WHERE user_id = ? AND item_id = ?", (uid, item_id)).fetchone()
        if not row or row["quantity"] <= 0:
            abort(400, "Предмет не найден в инвентаре")
        if item["type"] == "food" and "energy" in item:
            me = conn.execute("SELECT energy, max_energy FROM users WHERE id = ?", (uid,)).fetchone()
            if not me:
                abort(404, "Пользователь не найден")
            new_energy = min(me["max_energy"], me["energy"] + item["energy"])
            conn.execute("UPDATE users SET energy = ? WHERE id = ?", (new_energy, uid))
        conn.execute("UPDATE inventory SET quantity = quantity - 1 WHERE user_id = ? AND item_id = ?", (uid, item_id))
        conn.commit()
    return jsonify(ok=True)


@app.post("/api/craft")
@auth
def craft_item():
    uid = session["uid"]
    recipe_id = request.json.get("recipe_id")
    if recipe_id not in RECIPES:
        abort(400, "Рецепт не найден")
    recipe = RECIPES[recipe_id]
    inventory = get_inventory(uid)
    for item_id, needed in recipe["ingredients"].items():
        if inventory.get(item_id, 0) < needed:
            abort(400, "Недостаточно ресурсов: " + ITEMS.get(item_id, {}).get("name", item_id))
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        for item_id, needed in recipe["ingredients"].items():
            cur.execute("UPDATE inventory SET quantity = quantity - %s WHERE user_id = %s AND item_id = %s", (needed, uid, item_id))
        cur.execute("""
            INSERT INTO inventory(user_id, item_id, quantity) VALUES(%s, %s, %s)
            ON CONFLICT (user_id, item_id) DO UPDATE SET quantity = inventory.quantity + %s
        """, (uid, recipe_id, recipe["result"], recipe["result"]))
        conn.commit()
        cur.close()
    else:
        for item_id, needed in recipe["ingredients"].items():
            conn.execute("UPDATE inventory SET quantity = quantity - ? WHERE user_id = ? AND item_id = ?", (needed, uid, item_id))
        existing = conn.execute("SELECT quantity FROM inventory WHERE user_id = ? AND item_id = ?", (uid, recipe_id)).fetchone()
        if existing:
            conn.execute("UPDATE inventory SET quantity = quantity + ? WHERE user_id = ? AND item_id = ?", (recipe["result"], uid, recipe_id))
        else:
            conn.execute("INSERT INTO inventory(user_id, item_id, quantity) VALUES(?, ?, ?)", (uid, recipe_id, recipe["result"]))
        conn.commit()
    return jsonify(ok=True, crafted=recipe["name"], quantity=recipe["result"])


@app.get("/api/market")
@auth
def get_market():
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("""
            SELECT m.*, u.name AS seller_name FROM market m
            JOIN users u ON u.id = m.seller_id
            WHERE m.seller_id != %s
            ORDER BY m.created_at DESC
        """, (uid,))
        listings = cur.fetchall()
        cur.close()
    else:
        listings = conn.execute("""
            SELECT m.*, u.name AS seller_name FROM market m
            JOIN users u ON u.id = m.seller_id
            WHERE m.seller_id != ?
            ORDER BY m.created_at DESC
        """, (uid,)).fetchall()
    result = []
    for l in listings:
        row = dict(l)
        item = ITEMS.get(l["item_id"], {})
        row["item_name"] = item.get("name", l["item_id"])
        result.append(row)
    return jsonify(listings=result)


@app.post("/api/market/sell")
@auth
def sell_on_market():
    uid = session["uid"]
    item_id = request.json.get("item_id")
    quantity = request.json.get("quantity", 1)
    price = request.json.get("price", 0)
    if item_id not in ITEMS:
        abort(400, "Предмет не найден")
    if type(quantity) is not int or quantity <= 0:
        abort(400, "Неверное количество")
    if type(price) is not int or price < 0:
        abort(400, "Неверная цена")
    inventory = get_inventory(uid)
    if inventory.get(item_id, 0) < quantity:
        abort(400, "Недостаточно предметов в инвентаре")
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("UPDATE inventory SET quantity = quantity - %s WHERE user_id = %s AND item_id = %s", (quantity, uid, item_id))
        cur.execute("""
            INSERT INTO market(seller_id, item_id, quantity, price, created_at)
            VALUES(%s, %s, %s, %s, %s) RETURNING id
        """, (uid, item_id, quantity, price, int(time.time())))
        new_id = cur.fetchone()["id"]
        conn.commit()
        cur.close()
    else:
        conn.execute("UPDATE inventory SET quantity = quantity - ? WHERE user_id = ? AND item_id = ?", (quantity, uid, item_id))
        cur = conn.execute("""
            INSERT INTO market(seller_id, item_id, quantity, price, created_at)
            VALUES(?, ?, ?, ?, ?)
        """, (uid, item_id, quantity, price, int(time.time())))
        new_id = cur.lastrowid
        conn.commit()
    return jsonify(ok=True, listing_id=new_id)


@app.post("/api/market/<int:listing_id>/buy")
@auth
def buy_from_market(listing_id):
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT * FROM market WHERE id = %s", (listing_id,))
        listing = cur.fetchone()
        if not listing:
            cur.close()
            abort(404, "Объявление не найдено")
        if listing["seller_id"] == uid:
            cur.close()
            abort(400, "Нельзя купить у себя")
        cur.execute("SELECT cash FROM users WHERE id = %s", (uid,))
        me = cur.fetchone()
        if not me or me["cash"] < listing["price"]:
            cur.close()
            abort(400, "Недостаточно денег")
        cur.execute("DELETE FROM market WHERE id = %s", (listing_id,))
        add_to_inventory(uid, listing["item_id"], listing["quantity"])
        cur.execute("UPDATE users SET cash = cash - %s WHERE id = %s", (listing["price"], uid))
        cur.execute("UPDATE users SET cash = cash + %s WHERE id = %s", (listing["price"], listing["seller_id"]))
        conn.commit()
        cur.close()
    else:
        listing = conn.execute("SELECT * FROM market WHERE id = ?", (listing_id,)).fetchone()
        if not listing:
            abort(404, "Объявление не найдено")
        if listing["seller_id"] == uid:
            abort(400, "Нельзя купить у себя")
        me = conn.execute("SELECT cash FROM users WHERE id = ?", (uid,)).fetchone()
        if not me or me["cash"] < listing["price"]:
            abort(400, "Недостаточно денег")
        conn.execute("DELETE FROM market WHERE id = ?", (listing_id,))
        add_to_inventory(uid, listing["item_id"], listing["quantity"])
        conn.execute("UPDATE users SET cash = cash - ? WHERE id = ?", (listing["price"], uid))
        conn.execute("UPDATE users SET cash = cash + ? WHERE id = ?", (listing["price"], listing["seller_id"]))
        conn.commit()
    return jsonify(ok=True)


@app.get("/api/recipes")
@auth
def get_recipes():
    result = []
    for recipe_id, recipe in RECIPES.items():
        row = dict(recipe)
        row["recipe_id"] = recipe_id
        row["ingredients_detail"] = []
        for item_id, qty in recipe["ingredients"].items():
            item = ITEMS.get(item_id, {})
            row["ingredients_detail"].append({
                "item_id": item_id,
                "name": item.get("name", item_id),
                "quantity": qty,
            })
        result.append(row)
    return jsonify(recipes=result)


@app.get("/api/items")
@auth
def get_items():
    result = []
    for item_id, item in ITEMS.items():
        row = dict(item)
        row["item_id"] = item_id
        result.append(row)
    return jsonify(items=result)


@app.get("/api/story/chapters")
@auth
def get_story_chapters():
    uid = session["uid"]
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT chapter_id, status, choice, started_at, completed_at FROM story_progress WHERE user_id = %s", (uid,))
        progress = {r["chapter_id"]: dict(r) for r in cur.fetchall()}
        cur.close()
    else:
        rows = conn.execute("SELECT chapter_id, status, choice, started_at, completed_at FROM story_progress WHERE user_id = ?", (uid,)).fetchall()
        progress = {r["chapter_id"]: dict(r) for r in rows}
    result = []
    for i, chapter in enumerate(STORY_CHAPTERS):
        row = dict(chapter)
        row["index"] = i + 1
        prog = progress.get(chapter["id"], {"status": "locked"})
        row["status"] = prog["status"]
        row["choice"] = prog.get("choice")
        row["started_at"] = prog.get("started_at")
        row["completed_at"] = prog.get("completed_at")
        row["npc_info"] = NPC_INFO.get(chapter["npc"], {})
        result.append(row)
    return jsonify(chapters=result)


@app.post("/api/story/<chapter_id>/start")
@auth
def start_story_chapter(chapter_id):
    uid = session["uid"]
    chapter = next((c for c in STORY_CHAPTERS if c["id"] == chapter_id), None)
    if not chapter:
        abort(404, "Глава не найдена")
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT status FROM story_progress WHERE user_id = %s AND chapter_id = %s", (uid, chapter_id))
        row = cur.fetchone()
        if not row:
            cur.execute("INSERT INTO story_progress(user_id, chapter_id, status, started_at) VALUES(%s, %s, 'active', %s)", (uid, chapter_id, int(time.time())))
        elif row["status"] == "locked":
            cur.execute("UPDATE story_progress SET status = 'active', started_at = %s WHERE user_id = %s AND chapter_id = %s", (int(time.time()), uid, chapter_id))
        else:
            cur.close()
            abort(400, "Глава уже начата или завершена")
        conn.commit()
        cur.close()
    else:
        row = conn.execute("SELECT status FROM story_progress WHERE user_id = ? AND chapter_id = ?", (uid, chapter_id)).fetchone()
        if not row:
            conn.execute("INSERT INTO story_progress(user_id, chapter_id, status, started_at) VALUES(?, ?, 'active', ?)", (uid, chapter_id, int(time.time())))
        elif row["status"] == "locked":
            conn.execute("UPDATE story_progress SET status = 'active', started_at = ? WHERE user_id = ? AND chapter_id = ?", (int(time.time()), uid, chapter_id))
        else:
            abort(400, "Глава уже начата или завершена")
        conn.commit()
    return jsonify(ok=True)


@app.post("/api/story/<chapter_id>/complete")
@auth
def complete_story_chapter(chapter_id):
    uid = session["uid"]
    chapter = next((c for c in STORY_CHAPTERS if c["id"] == chapter_id), None)
    if not chapter:
        abort(404, "Глава не найдена")
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT status, choice FROM story_progress WHERE user_id = %s AND chapter_id = %s", (uid, chapter_id))
        prog = cur.fetchone()
        if not prog or prog["status"] != "active":
            cur.close()
            abort(400, "Глава не активна")
        if not check_chapter_objectives(uid, chapter, prog.get("choice")):
            cur.close()
            abort(400, "Цели главы не выполнены")
        cur.execute("UPDATE story_progress SET status = 'completed', completed_at = %s WHERE user_id = %s AND chapter_id = %s", (int(time.time()), uid, chapter_id))
        if chapter["reward_cash"] > 0:
            cur.execute("UPDATE users SET cash = cash + %s WHERE id = %s", (chapter["reward_cash"], uid))
        if chapter["reward_hearts"] > 0:
            cur.execute("UPDATE users SET hearts = hearts + %s WHERE id = %s", (chapter["reward_hearts"], uid))
        if chapter["reward_xp"] > 0:
            cur.execute("UPDATE users SET xp = xp + %s WHERE id = %s", (chapter["reward_xp"], uid))
        for item_id, qty in chapter.get("reward_items", {}).items():
            add_to_inventory(uid, item_id, qty)
        next_chapter = get_next_chapter(chapter_id)
        if next_chapter:
            cur.execute("INSERT INTO story_progress(user_id, chapter_id, status, started_at) VALUES(%s, %s, 'available', %s) ON CONFLICT (user_id, chapter_id) DO UPDATE SET status = 'available'", (uid, next_chapter, int(time.time())))
        conn.commit()
        cur.close()
    else:
        prog = conn.execute("SELECT status, choice FROM story_progress WHERE user_id = ? AND chapter_id = ?", (uid, chapter_id)).fetchone()
        if not prog or prog["status"] != "active":
            abort(400, "Глава не активна")
        if not check_chapter_objectives(uid, chapter, prog.get("choice")):
            abort(400, "Цели главы не выполнены")
        conn.execute("UPDATE story_progress SET status = 'completed', completed_at = ? WHERE user_id = ? AND chapter_id = ?", (int(time.time()), uid, chapter_id))
        if chapter["reward_cash"] > 0:
            conn.execute("UPDATE users SET cash = cash + ? WHERE id = ?", (chapter["reward_cash"], uid))
        if chapter["reward_hearts"] > 0:
            conn.execute("UPDATE users SET hearts = hearts + ? WHERE id = ?", (chapter["reward_hearts"], uid))
        if chapter["reward_xp"] > 0:
            conn.execute("UPDATE users SET xp = xp + ? WHERE id = ?", (chapter["reward_xp"], uid))
        for item_id, qty in chapter.get("reward_items", {}).items():
            add_to_inventory(uid, item_id, qty)
        next_chapter = get_next_chapter(chapter_id)
        if next_chapter:
            existing = conn.execute("SELECT 1 FROM story_progress WHERE user_id = ? AND chapter_id = ?", (uid, next_chapter)).fetchone()
            if existing:
                conn.execute("UPDATE story_progress SET status = 'available' WHERE user_id = ? AND chapter_id = ?", (uid, next_chapter))
            else:
                conn.execute("INSERT INTO story_progress(user_id, chapter_id, status, started_at) VALUES(?, ?, 'available', ?)", (uid, next_chapter, int(time.time())))
        conn.commit()
    return jsonify(ok=True, rewards={
        "cash": chapter["reward_cash"],
        "hearts": chapter["reward_hearts"],
        "xp": chapter["reward_xp"],
        "items": chapter.get("reward_items", {}),
    })


@app.post("/api/story/<chapter_id>/choice")
@auth
def make_story_choice(chapter_id):
    uid = session["uid"]
    choice_id = request.json.get("choice")
    if not choice_id:
        abort(400, "Выбор не указан")
    chapter = next((c for c in STORY_CHAPTERS if c["id"] == chapter_id), None)
    if not chapter:
        abort(404, "Глава не найдена")
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("UPDATE story_progress SET choice = %s WHERE user_id = %s AND chapter_id = %s", (choice_id, uid, chapter_id))
        conn.commit()
        cur.close()
    else:
        conn.execute("UPDATE story_progress SET choice = ? WHERE user_id = ? AND chapter_id = ?", (choice_id, uid, chapter_id))
        conn.commit()
    return jsonify(ok=True)


def get_next_chapter(current_id):
    for i, chapter in enumerate(STORY_CHAPTERS):
        if chapter["id"] == current_id and i + 1 < len(STORY_CHAPTERS):
            return STORY_CHAPTERS[i + 1]["id"]
    return None


def check_chapter_objectives(uid, chapter, choice=None):
    conn = db()
    for obj in chapter.get("objectives", []):
        if obj["type"] == "collect":
            inventory = get_inventory(uid)
            if inventory.get(obj["item"], 0) < obj["count"]:
                return False
        elif obj["type"] == "task":
            if USE_POSTGRES:
                cur = conn.cursor()
                cur.execute("SELECT " + obj["task_type"] + "_done FROM user_stats WHERE user_id = %s", (uid,))
                row = cur.fetchone()
                cur.close()
                if not row or row.get(obj["task_type"] + "_done", 0) < obj["count"]:
                    return False
            else:
                row = conn.execute("SELECT " + obj["task_type"] + "_done FROM user_stats WHERE user_id = ?", (uid,)).fetchone()
                if not row or row[obj["task_type"] + "_done"] < obj["count"]:
                    return False
        elif obj["type"] == "choice":
            if not choice:
                return False
            for opt in obj["options"]:
                if opt["id"] == choice:
                    if opt["check"] == "cash":
                        if USE_POSTGRES:
                            cur = conn.cursor()
                            cur.execute("SELECT cash FROM users WHERE id = %s", (uid,))
                            me = cur.fetchone()
                            cur.close()
                            if not me or me["cash"] < opt["value"]:
                                return False
                        else:
                            me = conn.execute("SELECT cash FROM users WHERE id = ?", (uid,)).fetchone()
                            if not me or me["cash"] < opt["value"]:
                                return False
                    elif opt["check"] == "level":
                        if USE_POSTGRES:
                            cur = conn.cursor()
                            cur.execute("SELECT xp FROM users WHERE id = %s", (uid,))
                            me = cur.fetchone()
                            cur.close()
                            if not me:
                                return False
                            level, _ = level_from_xp(me["xp"])
                            if level < opt["value"]:
                                return False
                        else:
                            me = conn.execute("SELECT xp FROM users WHERE id = ?", (uid,)).fetchone()
                            if not me:
                                return False
                            level, _ = level_from_xp(me["xp"])
                            if level < opt["value"]:
                                return False
                    break
            else:
                return False
    return True


@app.get("/api/npc/<npc_id>/dialogue")
@auth
def get_npc_dialogue(npc_id):
    if npc_id not in NPC_INFO:
        abort(404, "NPC не найден")
    npc_chapters = [c for c in STORY_CHAPTERS if c["npc"] == npc_id]
    result = {
        "npc": NPC_INFO[npc_id],
        "chapters": [],
    }
    for chapter in npc_chapters:
        result["chapters"].append({
            "id": chapter["id"],
            "title": chapter["title"],
            "dialogue": chapter["dialogue"],
        })
    return jsonify(result)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
