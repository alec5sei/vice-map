import os
import secrets
import time
from functools import wraps
from math import isfinite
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

def init_db():
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL, lat REAL, lng REAL, located_at INTEGER,
                hearts INTEGER NOT NULL DEFAULT 10
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS friendships (
                a INTEGER NOT NULL REFERENCES users(id), b INTEGER NOT NULL REFERENCES users(id),
                sender INTEGER NOT NULL REFERENCES users(id), accepted INTEGER NOT NULL DEFAULT 0,
                CHECK (a < b), PRIMARY KEY (a, b)
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id SERIAL PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id),
                assignee INTEGER NOT NULL REFERENCES users(id), type TEXT NOT NULL DEFAULT 'reach',
                title TEXT NOT NULL, hearts INTEGER NOT NULL DEFAULT 1,
                lat REAL NOT NULL, lng REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending', done INTEGER NOT NULL DEFAULT 0
            )
        """)
        # Миграции
        try:
            cur.execute("ALTER TABLE users ADD COLUMN hearts INTEGER NOT NULL DEFAULT 10")
            conn.commit()
        except Exception:
            pass
        try:
            cur.execute("ALTER TABLE tasks ADD COLUMN hearts INTEGER NOT NULL DEFAULT 1")
            conn.commit()
        except Exception:
            pass
        try:
            cur.execute("ALTER TABLE tasks ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'")
            conn.commit()
        except Exception:
            pass
        cur.close()
    else:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, lat REAL, lng REAL, located_at INTEGER, hearts INTEGER NOT NULL DEFAULT 10);
            CREATE TABLE IF NOT EXISTS friendships (a INTEGER NOT NULL REFERENCES users(id), b INTEGER NOT NULL REFERENCES users(id), sender INTEGER NOT NULL REFERENCES users(id), accepted INTEGER NOT NULL DEFAULT 0, CHECK (a < b), PRIMARY KEY (a, b));
            CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id), assignee INTEGER NOT NULL REFERENCES users(id), type TEXT NOT NULL DEFAULT 'reach', title TEXT NOT NULL, hearts INTEGER NOT NULL DEFAULT 1, lat REAL NOT NULL, lng REAL NOT NULL, status TEXT NOT NULL DEFAULT 'pending', done INTEGER NOT NULL DEFAULT 0);
        """)
        try:
            conn.execute("ALTER TABLE users ADD COLUMN hearts INTEGER NOT NULL DEFAULT 10")
            conn.commit()
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE tasks ADD COLUMN hearts INTEGER NOT NULL DEFAULT 1")
            conn.commit()
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE tasks ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'")
            conn.commit()
        except Exception:
            pass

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
        abort(400, f"Заполните поле «{label}».")
    value = value.strip()
    if not minimum <= len(value) <= maximum:
        abort(400, f"«{label}»: от {minimum} до {maximum} символов.")
    return value

def coordinates():
    lat, lng = request.json.get("lat"), request.json.get("lng")
    for value, limit in ((lat, 85.0511), (lng, 180)):
        if type(value) not in (float, int) or not -limit <= value <= limit or not isfinite(value):
            abort(400, "Некорректные координаты.")
    return lat, lng

def pair(x, y):
    return min(x, y), max(x, y)

@app.get("/")
def home():
    return app.send_static_file("index.html")

@app.post("/api/register")
def register():
    name = text_field("name", 2, 28, "Ник")
    password = request.json.get("password")
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        abort(400, "Пароль от 8 до 128 символов.")
    try:
        conn = db()
        if USE_POSTGRES:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO users(name,name_key,password_hash,hearts) VALUES(%s,%s,%s,10) RETURNING id",
                (name, name.casefold(), generate_password_hash(password)),
            )
            row = cur.fetchone()
            uid = row['id']
            conn.commit()
            cur.close()
        else:
            cur = conn.execute(
                "INSERT INTO users(name,name_key,password_hash,hearts) VALUES(?,?,?,10)",
                (name, name.casefold(), generate_password_hash(password)),
            )
            uid = cur.lastrowid
            conn.commit()
    except Exception as e:
        if "unique" in str(e).lower() or "duplicate" in str(e).lower():
            abort(409, "Этот ник уже занят.")
        raise
    session.clear()
    session["uid"] = uid
    return jsonify(ok=True)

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
        user = conn.execute(
            "SELECT * FROM users WHERE name_key=?", (name.casefold(),)
        ).fetchone()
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
        cur.execute("SELECT id,name,lat,lng,located_at,hearts FROM users WHERE id=%s", (uid,))
        me = cur.fetchone()
        if me is None:
            cur.close()
            abort(401, "Пользователь не найден.")
        cur.execute("""
            SELECT u.id,u.name,f.accepted,f.sender,
                   CASE WHEN f.accepted = 1 THEN u.lat END AS lat,
                   CASE WHEN f.accepted = 1 THEN u.lng END AS lng,
                   CASE WHEN f.accepted = 1 THEN u.located_at END AS located_at,
                   CASE WHEN f.accepted = 1 THEN u.hearts END AS hearts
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
        cur.close()
    else:
        me = conn.execute(
            "SELECT id,name,lat,lng,located_at,hearts FROM users WHERE id=?", (uid,)
        ).fetchone()
        if me is None:
            abort(401, "Пользователь не найден.")
        links = conn.execute("""
            SELECT u.id,u.name,f.accepted,f.sender,
                   CASE WHEN f.accepted = 1 THEN u.lat END AS lat,
                   CASE WHEN f.accepted = 1 THEN u.lng END AS lng,
                   CASE WHEN f.accepted = 1 THEN u.located_at END AS located_at,
                   CASE WHEN f.accepted = 1 THEN u.hearts END AS hearts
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
    return jsonify(
        me=dict(me),
        links=[dict(r) for r in links],
        tasks=[dict(r) for r in tasks],
    )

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
        other = conn.execute(
            "SELECT id FROM users WHERE name_key=?", (name.casefold(),)
        ).fetchone()
    if not other or other["id"] == uid:
        abort(400, "Игрок не найден или это вы.")
    a, b = pair(uid, other["id"])
    try:
        conn = db()
        if USE_POSTGRES:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO friendships(a,b,sender) VALUES(%s,%s,%s)", (a, b, uid)
            )
            conn.commit()
            cur.close()
        else:
            conn.execute(
                "INSERT INTO friendships(a,b,sender) VALUES(?,?,?)", (a, b, uid)
            )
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
        cur.execute(
            "UPDATE users SET lat=%s,lng=%s,located_at=%s WHERE id=%s", values
        )
        conn.commit()
        cur.close()
    else:
        conn.execute(
            "UPDATE users SET lat=?,lng=?,located_at=? WHERE id=?", values
        )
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
    if task_type not in ("delivery", "pickup", "reach", "talk"):
        abort(400, "Неверный тип задания.")
    title = text_field("title", 1, 180, "Описание")
    hearts = request.json.get("hearts")
    if type(hearts) is not int or not 1 <= hearts <= 5:
        abort(400, "Выберите от 1 до 5 сердечек.")
    lat, lng = coordinates()
    conn = db()
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute("SELECT hearts FROM users WHERE id=%s", (uid,))
        me = cur.fetchone()
        if not me or me["hearts"] < hearts:
            cur.close()
            abort(400, f"Недостаточно сердечек. У вас: {me['hearts'] if me else 0}")
        cur.execute("""
            SELECT 1 FROM friendships WHERE a=%s AND b=%s AND accepted=1
        """, pair(uid, assignee))
        friend = cur.fetchone()
        if not friend:
            cur.close()
            abort(403, "Только для друзей.")
        reward_str = "❤️" * hearts
        cur.execute("""
            INSERT INTO tasks(owner,assignee,type,title,hearts,reward,lat,lng,status)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'pending')
        """, (uid, assignee, task_type, title, hearts, reward_str, lat, lng))
        cur.execute("UPDATE users SET hearts=hearts-%s WHERE id=%s", (hearts, uid))
        conn.commit()
        cur.close()
    else:
        me = conn.execute("SELECT hearts FROM users WHERE id=?", (uid,)).fetchone()
        if not me or me["hearts"] < hearts:
            abort(400, f"Недостаточно сердечек. У вас: {me['hearts'] if me else 0}")
        friend = conn.execute("""
            SELECT 1 FROM friendships WHERE a=? AND b=? AND accepted=1
        """, pair(uid, assignee)).fetchone()
        if not friend:
            abort(403, "Только для друзей.")
        reward_str = "❤️" * hearts
        conn.execute("""
            INSERT INTO tasks(owner,assignee,type,title,hearts,reward,lat,lng,status)
            VALUES(?,?,?,?,?,?,?,?,'pending')
        """, (uid, assignee, task_type, title, hearts, reward_str, lat, lng))
        conn.execute("UPDATE users SET hearts=hearts-? WHERE id=?", (hearts, uid))
        conn.commit()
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
        cur = conn.execute("SELECT status FROM tasks WHERE id=? AND assignee=?", (task_id, uid))
        task = cur.fetchone()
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
        cur.execute("SELECT hearts FROM tasks WHERE id=%s AND owner=%s AND done=1", (task_id, session["uid"]))
        task = cur.fetchone()
        if not task:
            cur.close()
            abort(403, "Недоступно.")
        hearts = task["hearts"]
        cur.execute("DELETE FROM tasks WHERE id=%s AND owner=%s AND done=1", (task_id, session["uid"]))
        count = cur.rowcount
        if count:
            cur.execute("UPDATE users SET hearts=hearts+%s WHERE id=%s", (hearts, session["uid"]))
        conn.commit()
        cur.close()
    else:
        cur = conn.execute("SELECT hearts FROM tasks WHERE id=? AND owner=? AND done=1", (task_id, session["uid"]))
        task = cur.fetchone()
        if not task:
            abort(403, "Недоступно.")
        hearts = task["hearts"]
        cur = conn.execute("DELETE FROM tasks WHERE id=? AND owner=? AND done=1", (task_id, session["uid"]))
        count = cur.rowcount
        if count:
            conn.execute("UPDATE users SET hearts=hearts+? WHERE id=?", (hearts, session["uid"]))
        conn.commit()
    if not count:
        abort(403, "Недоступно.")
    return jsonify(ok=True)

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
