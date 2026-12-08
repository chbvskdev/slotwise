import argparse
import csv
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DB = Path(os.environ.get("SLOTWISE_DB", ROOT / "data" / "slotwise.sqlite3"))
TZ = ZoneInfo(os.environ.get("SLOTWISE_TZ", "Europe/Kyiv"))
HOURS = (9 * 60, 18 * 60)
STEP = 30
STATUSES = ("confirmed", "completed", "cancelled", "no_show")
CURRENCY = os.environ.get("SLOTWISE_CURRENCY", "USD")


class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


@contextmanager
def connection():
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def now():
    return datetime.now(TZ).replace(tzinfo=None)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), 600000
    ).hex()


def init(password=None, demo=False):
    with connection() as con:
        con.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS admin (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                salt TEXT NOT NULL,
                password TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                csrf TEXT NOT NULL,
                expires TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS services (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                duration INTEGER NOT NULL CHECK (duration BETWEEN 15 AND 180),
                price INTEGER NOT NULL CHECK (price >= 0),
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
            );
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                phone TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS appointments (
                id INTEGER PRIMARY KEY,
                reference TEXT NOT NULL UNIQUE,
                customer_id INTEGER NOT NULL REFERENCES customers(id),
                service_id INTEGER NOT NULL REFERENCES services(id),
                service_name TEXT NOT NULL,
                price INTEGER NOT NULL,
                start TEXT NOT NULL,
                end TEXT NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN ('confirmed', 'completed', 'cancelled', 'no_show')
                ),
                notes TEXT NOT NULL DEFAULT '',
                created TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS appointments_time
            ON appointments(start, end, status);
            """
        )
        if not con.execute("SELECT 1 FROM admin").fetchone():
            if not password or len(password) < 12:
                raise SystemExit(
                    "First launch requires SLOTWISE_PASSWORD (at least 12 characters) or --demo."
                )
            salt = secrets.token_hex(16)
            con.execute(
                "INSERT INTO admin VALUES(1,?,?)", (salt, password_hash(password, salt))
            )
        if demo and not con.execute("SELECT 1 FROM services").fetchone():
            con.executemany(
                "INSERT INTO services(name,duration,price) VALUES(?,?,?)",
                [
                    ("Consultation", 30, 4500),
                    ("Signature session", 60, 8500),
                    ("Extended session", 90, 12000),
                    ("Follow-up", 30, 3500),
                ],
            )
            people = [
                ("Maya Chen", "maya@example.test", ""),
                ("Alex Morgan", "alex@example.test", ""),
                ("Sofia Patel", "sofia@example.test", ""),
                ("Jordan Lee", "jordan@example.test", ""),
                ("Noah Brooks", "noah@example.test", ""),
            ]
            con.executemany(
                "INSERT INTO customers(name,email,phone) VALUES(?,?,?)", people
            )
            day = now().date()
            samples = [
                (-5, 9, 1, 1, "completed"),
                (-3, 10, 2, 2, "completed"),
                (-1, 11, 3, 3, "completed"),
                (0, 9, 1, 4, "confirmed"),
                (0, 11, 2, 1, "confirmed"),
                (0, 14, 4, 5, "confirmed"),
                (1, 10, 3, 2, "confirmed"),
                (2, 13, 2, 3, "confirmed"),
                (3, 15, 1, 4, "cancelled"),
            ]
            for offset, hour, sid, cid, status in samples:
                target = day + timedelta(days=offset)
                while target.weekday() == 6:
                    target += timedelta(days=1)
                svc = con.execute(
                    "SELECT * FROM services WHERE id=?", (sid,)
                ).fetchone()
                start = datetime.combine(target, datetime.min.time()) + timedelta(
                    hours=hour
                )
                end = start + timedelta(minutes=svc["duration"])
                if status != "cancelled" and conflict(con, start, end):
                    continue
                con.execute(
                    "INSERT INTO appointments(reference,customer_id,service_id,service_name,price,start,end,"
                    "status,created) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        secrets.token_hex(8).upper(),
                        cid,
                        sid,
                        svc["name"],
                        svc["price"],
                        stamp(start),
                        stamp(end),
                        status,
                        stamp(now()),
                    ),
                )


def stamp(value):
    return value.isoformat(timespec="minutes")


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


def clean(data, key, limit, required=True):
    val = data.get(key, "")
    if (
        not isinstance(val, str)
        or len(val.strip()) > limit
        or (required and not val.strip())
    ):
        raise Problem(400, f"Invalid {key}.")
    return val.strip()


def integer(data, key, low, high):
    val = data.get(key)
    if type(val) is not int or not low <= val <= high:
        raise Problem(400, f"Invalid {key}.")
    return val


def parse_day(value):
    try:
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError()
        return date.fromisoformat(value)
    except ValueError:
        raise Problem(400, "Invalid date.")


def parse_start(value):
    try:
        if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", value
        ):
            raise ValueError()
        return datetime.fromisoformat(value)
    except ValueError:
        raise Problem(400, "Invalid appointment time.")


def conflict(con, start, end, exclude=0):
    return (
        con.execute(
            "SELECT 1 FROM appointments WHERE status!='cancelled' AND id!=? AND start<? AND end>? LIMIT 1",
            (exclude, stamp(end), stamp(start)),
        ).fetchone()
        is not None
    )


def service(con, sid):
    result = con.execute(
        "SELECT * FROM services WHERE id=? AND active=1", (sid,)
    ).fetchone()
    if not result:
        raise Problem(404, "Service not available.")
    return result


def valid_start(start, duration):
    minute = start.hour * 60 + start.minute
    if (
        start <= now()
        or start.date() > now().date() + timedelta(days=90)
        or start.weekday() == 6
        or minute % STEP
        or minute < HOURS[0]
        or minute + duration > HOURS[1]
    ):
        raise Problem(400, "Choose an available future time during opening hours.")


def slots(con, sid, day):
    svc = service(con, sid)
    if (
        day < now().date()
        or day > now().date() + timedelta(days=90)
        or day.weekday() == 6
    ):
        return []
    result = []
    for minute in range(HOURS[0], HOURS[1] - svc["duration"] + 1, STEP):
        start = datetime.combine(day, datetime.min.time()) + timedelta(minutes=minute)
        if start > now() and not conflict(
            con, start, start + timedelta(minutes=svc["duration"])
        ):
            result.append(stamp(start))
    return result


def create_booking(con, data):
    sid = integer(data, "service_id", 1, 2**31 - 1)
    name = clean(data, "name", 100)
    email = clean(data, "email", 254).lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise Problem(400, "Enter a valid email address.")
    phone = clean(data, "phone", 40, False)
    notes = clean(data, "notes", 500, False)
    start = parse_start(data.get("start"))
    con.execute("BEGIN IMMEDIATE")
    svc = service(con, sid)
    valid_start(start, svc["duration"])
    end = start + timedelta(minutes=svc["duration"])
    if conflict(con, start, end):
        raise Problem(409, "This time was just booked. Choose another slot.")
    con.execute(
        "INSERT INTO customers(name,email,phone) VALUES(?,?,?) ON CONFLICT(email) DO NOTHING",
        (name, email, phone),
    )
    cid = con.execute("SELECT id FROM customers WHERE email=?", (email,)).fetchone()[
        "id"
    ]
    reference = secrets.token_hex(8).upper()
    cur = con.execute(
        "INSERT INTO appointments(reference,customer_id,service_id,service_name,price,start,end,status,notes,created) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            reference,
            cid,
            sid,
            svc["name"],
            svc["price"],
            stamp(start),
            stamp(end),
            "confirmed",
            notes,
            stamp(now()),
        ),
    )
    con.commit()
    return {
        "id": cur.lastrowid,
        "reference": reference,
        "service": svc["name"],
        "start": stamp(start),
        "end": stamp(end),
        "price": svc["price"],
    }


APPOINTMENTS = """
SELECT a.*, c.name AS customer, c.email, c.phone
FROM appointments a
JOIN customers c ON c.id = a.customer_id
"""


def appointment_list(con, query):
    where = []
    params = []
    for key, op in [("from", ">="), ("to", "<=")]:
        if query.get(key):
            where.append(f"date(a.start){op}?")
            params.append(parse_day(query[key]).isoformat())
    status = query.get("status", "")
    if status:
        if not isinstance(status, str) or status not in STATUSES:
            raise Problem(400, "Invalid status.")
        where.append("a.status=?")
        params.append(status)
    term = query.get("q", "")[:100].strip()
    if term:
        where.append(
            "(c.name LIKE ? OR c.email LIKE ? OR a.reference LIKE ? OR a.service_name LIKE ?)"
        )
        params.extend(["%" + term + "%"] * 4)
    return rows(
        con.execute(
            APPOINTMENTS
            + (" WHERE " + " AND ".join(where) if where else "")
            + " ORDER BY a.start DESC LIMIT 1000",
            params,
        )
    )


def dashboard(con):
    today = now().date()
    month = today.replace(day=1).isoformat()
    day = today.isoformat()
    stats = dict(
        con.execute(
            """
            SELECT
                SUM(CASE WHEN date(start) = ? AND status != 'cancelled' THEN 1 ELSE 0 END) AS today,
                SUM(CASE WHEN start >= ? AND status = 'confirmed' THEN 1 ELSE 0 END) AS upcoming,
                COALESCE(
                    SUM(
                        CASE
                            WHEN date(start) >= ? AND date(start) <= ? AND status = 'completed'
                            THEN price
                            ELSE 0
                        END
                    ),
                    0
                ) AS revenue
            FROM appointments
            """,
            (day, stamp(now()), month, day),
        ).fetchone()
    )
    stats = {k: v or 0 for k, v in stats.items()}
    stats["customers"] = con.execute("SELECT count(*) FROM customers").fetchone()[0]
    dates = [(today + timedelta(days=i)).isoformat() for i in range(-3, 4)]
    activity = {
        r["day"]: r["total"]
        for r in con.execute(
            """
            SELECT date(start) AS day, count(*) AS total
            FROM appointments
            WHERE status != 'cancelled' AND date(start) BETWEEN ? AND ?
            GROUP BY date(start)
            """,
            (dates[0], dates[-1]),
        )
    }
    return {
        "stats": stats,
        "activity": [{"day": d, "total": activity.get(d, 0)} for d in dates],
        "upcoming": rows(
            con.execute(
                APPOINTMENTS
                + " WHERE a.status='confirmed' AND a.start>=? ORDER BY a.start LIMIT 8",
                (stamp(now()),),
            )
        ),
        "today": day,
        "currency": CURRENCY,
        "timezone": str(TZ),
    }


def update_appointment(con, aid, data):
    con.execute("BEGIN IMMEDIATE")
    item = con.execute("SELECT * FROM appointments WHERE id=?", (aid,)).fetchone()
    if not item:
        raise Problem(404, "Appointment not found.")
    if "status" in data:
        status = data["status"]
        if not isinstance(status, str) or status not in STATUSES:
            raise Problem(400, "Invalid status.")
        if item["status"] != "confirmed" and status != item["status"]:
            raise Problem(409, "Closed appointments cannot be changed.")
        if status in ("completed", "no_show") and parse_start(item["start"]) > now():
            raise Problem(400, "Appointment has not started yet.")
        con.execute("UPDATE appointments SET status=? WHERE id=?", (status, aid))
    elif "start" in data:
        if item["status"] != "confirmed":
            raise Problem(409, "Only confirmed appointments can be rescheduled.")
        start = parse_start(data["start"])
        duration = int(
            (parse_start(item["end"]) - parse_start(item["start"])).total_seconds() / 60
        )
        valid_start(start, duration)
        end = start + timedelta(minutes=duration)
        if conflict(con, start, end, aid):
            raise Problem(409, "Time overlaps another appointment.")
        con.execute(
            "UPDATE appointments SET start=?,end=? WHERE id=?",
            (stamp(start), stamp(end), aid),
        )
    else:
        raise Problem(400, "No change specified.")
    con.commit()
    return {"ok": True}


def save_service(con, data, sid=None):
    name = clean(data, "name", 100)
    duration = integer(data, "duration", 15, 180)
    price = integer(data, "price", 0, 100000000)
    if duration % 15:
        raise Problem(400, "Duration must be a multiple of 15 minutes.")
    active = data.get("active", True)
    if type(active) is not bool:
        raise Problem(400, "Invalid active flag.")
    try:
        if sid is None:
            con.execute(
                "INSERT INTO services(name,duration,price,active) VALUES(?,?,?,?)",
                (name, duration, price, int(active)),
            )
        elif not con.execute(
            "UPDATE services SET name=?,duration=?,price=?,active=? WHERE id=?",
            (name, duration, price, int(active), sid),
        ).rowcount:
            raise Problem(404, "Service not found.")
    except sqlite3.IntegrityError:
        raise Problem(409, "A service with that name already exists.")
    con.commit()
    return {"ok": True}


def save_customer(con, data, cid):
    name = clean(data, "name", 100)
    email = clean(data, "email", 254).lower()
    phone = clean(data, "phone", 40, False)
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise Problem(400, "Enter a valid email address.")
    try:
        if not con.execute(
            "UPDATE customers SET name=?,email=?,phone=? WHERE id=?",
            (name, email, phone, cid),
        ).rowcount:
            raise Problem(404, "Customer not found.")
    except sqlite3.IntegrityError:
        raise Problem(409, "A customer with that email already exists.")
    con.commit()
    return {"ok": True}


def safe_cell(value):
    val = str(value)
    return (
        "'" + val
        if val.lstrip().startswith(("=", "+", "-", "@"))
        or val.startswith(("\t", "\r", "\n"))
        else val
    )


class Handler(BaseHTTPRequestHandler):
    server_version = "Slotwise/1.0"
    sys_version = ""

    def response(
        self, status, body, typ="application/json; charset=utf-8", headers=None
    ):
        if typ.startswith("application/json"):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        for key, val in {
            "Content-Type": typ,
            "Content-Length": str(len(body)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data:; connect-src 'self'; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            ),
        }.items():
            self.send_header(key, val)
        for key, val in (headers or {}).items():
            self.send_header(key, val)
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            raise Problem(415, "Expected JSON.")
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16384:
                raise Problem(400, "Invalid request size.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except (ValueError, UnicodeDecodeError):
            raise Problem(400, "Invalid JSON.")

    def same_origin(self):
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc != self.headers.get("Host"):
            raise Problem(403, "Cross-origin request rejected.")
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise Problem(403, "Cross-origin request rejected.")

    def session(self, con, required=True):
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except Exception:
            pass
        token = jar["slotwise"].value if "slotwise" in jar else ""
        row = (
            con.execute(
                "SELECT * FROM sessions WHERE token=? AND expires>?",
                (digest(token), stamp(now())),
            ).fetchone()
            if token
            else None
        )
        if not row and required:
            raise Problem(401, "Sign in to continue.")
        if (
            row
            and self.command in ("POST", "PATCH", "DELETE")
            and not hmac.compare_digest(
                row["csrf"], self.headers.get("X-CSRF-Token", "")
            )
        ):
            raise Problem(403, "Invalid session token.")
        return row

    def cookie(self, value, age):
        return f"slotwise={value}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}" + (
            "; Secure" if os.environ.get("SLOTWISE_SECURE_COOKIE") == "1" else ""
        )

    def dispatch(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        method = self.command
        query = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
        if method == "GET" and path in (
            "/",
            "/book",
            "/admin",
            "/static/style.css",
            "/static/app.js",
        ):
            file = {
                "/": "book.html",
                "/book": "book.html",
                "/admin": "admin.html",
                "/static/style.css": "style.css",
                "/static/app.js": "app.js",
            }[path]
            typ = {
                "html": "text/html; charset=utf-8",
                "css": "text/css; charset=utf-8",
                "js": "application/javascript; charset=utf-8",
            }[file.split(".")[-1]]
            return self.response(200, (STATIC / file).read_bytes(), typ)
        if method != "GET":
            self.same_origin()
        with connection() as con:
            if method == "GET" and path == "/api/public/services":
                return self.response(
                    200,
                    {
                        "services": rows(
                            con.execute(
                                "SELECT * FROM services WHERE active=1 ORDER BY id"
                            )
                        ),
                        "today": now().date().isoformat(),
                        "timezone": str(TZ),
                        "currency": CURRENCY,
                    },
                )
            if method == "GET" and path == "/api/public/slots":
                try:
                    sid = int(query.get("service_id", ""))
                except ValueError:
                    raise Problem(400, "Invalid service.")
                return self.response(
                    200, {"slots": slots(con, sid, parse_day(query.get("date")))}
                )
            if method == "POST" and path == "/api/public/book":
                return self.response(201, create_booking(con, self.body()))
            if method == "POST" and path == "/api/login":
                data = self.body()
                password = clean(data, "password", 256)
                admin = con.execute("SELECT * FROM admin").fetchone()
                if not hmac.compare_digest(
                    password_hash(password, admin["salt"]), admin["password"]
                ):
                    raise Problem(401, "Incorrect password.")
                token = secrets.token_urlsafe(32)
                csrf = secrets.token_urlsafe(32)
                con.execute("DELETE FROM sessions WHERE expires<=?", (stamp(now()),))
                con.execute(
                    "INSERT INTO sessions VALUES(?,?,?)",
                    (digest(token), csrf, stamp(now() + timedelta(hours=8))),
                )
                con.commit()
                return self.response(
                    200,
                    {"csrf": csrf},
                    headers={"Set-Cookie": self.cookie(token, 28800)},
                )
            if method == "GET" and path == "/api/session":
                session = self.session(con, False)
                return self.response(
                    200, {"csrf": session["csrf"] if session else None}
                )
            if path.startswith("/api/admin/") or path == "/api/logout":
                session = self.session(con)
                if method == "POST" and path == "/api/logout":
                    con.execute(
                        "DELETE FROM sessions WHERE token=?", (session["token"],)
                    )
                    con.commit()
                    return self.response(
                        200, {"ok": True}, headers={"Set-Cookie": self.cookie("", 0)}
                    )
                if method == "GET" and path == "/api/admin/dashboard":
                    return self.response(200, dashboard(con))
                if method == "GET" and path == "/api/admin/appointments":
                    return self.response(
                        200, {"appointments": appointment_list(con, query)}
                    )
                if method == "POST" and path == "/api/admin/appointments":
                    return self.response(201, create_booking(con, self.body()))
                if method == "PATCH" and re.fullmatch(
                    r"/api/admin/appointments/\d+", path
                ):
                    return self.response(
                        200,
                        update_appointment(
                            con, int(path.rsplit("/", 1)[1]), self.body()
                        ),
                    )
                if method == "GET" and path == "/api/admin/services":
                    return self.response(
                        200,
                        {
                            "services": rows(
                                con.execute("SELECT * FROM services ORDER BY id")
                            )
                        },
                    )
                if method == "POST" and path == "/api/admin/services":
                    return self.response(201, save_service(con, self.body()))
                if method == "PATCH" and re.fullmatch(r"/api/admin/services/\d+", path):
                    return self.response(
                        200, save_service(con, self.body(), int(path.rsplit("/", 1)[1]))
                    )
                if method == "GET" and path == "/api/admin/customers":
                    return self.response(
                        200,
                        {
                            "customers": rows(
                                con.execute(
                                    """
                                    SELECT
                                        c.*,
                                        count(a.id) AS bookings,
                                        COALESCE(
                                            SUM(
                                                CASE
                                                    WHEN a.status = 'completed' THEN a.price
                                                    ELSE 0
                                                END
                                            ),
                                            0
                                        ) AS revenue,
                                        max(a.start) AS latest
                                    FROM customers c
                                    LEFT JOIN appointments a ON a.customer_id = c.id
                                    GROUP BY c.id
                                    ORDER BY c.name
                                    """
                                )
                            )
                        },
                    )
                if method == "PATCH" and re.fullmatch(
                    r"/api/admin/customers/\d+", path
                ):
                    return self.response(
                        200,
                        save_customer(con, self.body(), int(path.rsplit("/", 1)[1])),
                    )
                if method == "GET" and path == "/api/admin/export":
                    out = io.StringIO()
                    writer = csv.writer(out)
                    fields = [
                        "reference",
                        "customer",
                        "email",
                        "phone",
                        "service_name",
                        "start",
                        "end",
                        "status",
                        "price",
                        "notes",
                    ]
                    writer.writerow(fields)
                    for item in appointment_list(con, query):
                        writer.writerow([safe_cell(item[k]) for k in fields])
                    return self.response(
                        200,
                        out.getvalue().encode("utf-8-sig"),
                        "text/csv; charset=utf-8",
                        {
                            "Content-Disposition": 'attachment; filename="appointments.csv"'
                        },
                    )
            raise Problem(404, "Not found.")

    def handle_request(self):
        try:
            self.dispatch()
        except Problem as exc:
            self.response(exc.status, {"error": exc.message})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            import traceback

            traceback.print_exc()
            self.response(500, {"error": "Unexpected server error."})

    do_GET = do_POST = do_PATCH = handle_request


def main():
    parser = argparse.ArgumentParser(description="Slotwise booking studio")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("Development server must stay on loopback.")
    password = os.environ.get("SLOTWISE_PASSWORD") or (
        "slotwise-demo-2026" if args.demo else None
    )
    init(password, args.demo)
    print(f"Slotwise: http://{args.host}:{args.port}/book | Admin: /admin", flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
