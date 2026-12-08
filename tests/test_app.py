import concurrent.futures
import http.cookiejar
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app


class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        app.DB = Path(cls.temp.name) / "test.sqlite3"
        app.init("slotwise-test-password", True)
        cls.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def setUp(self):
        self.client = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self.csrf = None

    def req(self, path, method="GET", body=None, headers=None, client=None):
        h = dict(headers or {})
        if self.csrf:
            h.setdefault("X-CSRF-Token", self.csrf)
        if body is not None:
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=h,
            method=method,
        )
        try:
            r = (client or self.client).open(req, timeout=10)
        except urllib.error.HTTPError as exc:
            r = exc
        with r:
            data = r.read()
            return r.status, json.loads(data) if "application/json" in r.headers.get(
                "Content-Type", ""
            ) else data

    def login(self):
        status, data = self.req(
            "/api/login", "POST", {"password": "slotwise-test-password"}
        )
        self.assertEqual(status, 200)
        self.csrf = data["csrf"]

    def day(self, offset=10):
        d = app.now().date() + timedelta(days=offset)
        if d.weekday() == 6:
            d += timedelta(days=1)
        return d.isoformat()

    def payload(self, offset=10, time="09:00", email="new@example.test"):
        return {
            "service_id": 1,
            "name": "New customer",
            "email": email,
            "start": self.day(offset) + "T" + time,
            "phone": "",
            "notes": "",
        }

    def test_01_private_routes(self):
        for path in ("dashboard", "appointments", "customers", "services", "export"):
            self.assertEqual(self.req("/api/admin/" + path)[0], 401)

    def test_02_login_logout(self):
        self.assertEqual(self.req("/api/login", "POST", {"password": "bad"})[0], 401)
        self.login()
        self.assertEqual(self.req("/api/session")[1]["csrf"], self.csrf)
        self.assertEqual(self.req("/api/logout", "POST", {})[0], 200)
        self.assertEqual(self.req("/api/admin/dashboard")[0], 401)

    def test_03_csrf_and_origin(self):
        self.login()
        self.assertEqual(
            self.req("/api/admin/services", "POST", {}, {"X-CSRF-Token": "invalid"})[0],
            403,
        )
        self.assertEqual(
            self.req("/api/public/book", "POST", {}, {"Origin": "https://other.test"})[
                0
            ],
            403,
        )

    def test_04_public_service_slots(self):
        self.assertEqual(len(self.req("/api/public/services")[1]["services"]), 4)
        day = self.day()
        self.assertIn(
            day + "T09:00",
            self.req("/api/public/slots?service_id=1&date=" + day)[1]["slots"],
        )

    def test_05_booking_and_conflict(self):
        p = self.payload()
        status, data = self.req("/api/public/book", "POST", p)
        self.assertEqual(status, 201)
        self.assertTrue(data["reference"])
        self.assertEqual(self.req("/api/public/book", "POST", p)[0], 409)
        self.assertNotIn(
            p["start"],
            self.req("/api/public/slots?service_id=1&date=" + self.day())[1]["slots"],
        )

    def test_06_validation(self):
        for change in (
            {"email": "invalid"},
            {"start": self.day() + "T08:30"},
            {"start": self.day() + "T09:15"},
            {"service_id": 999},
            {"name": ""},
            {"notes": "a" * 501},
        ):
            p = self.payload(15)
            p.update(change)
            self.assertIn(self.req("/api/public/book", "POST", p)[0], (400, 404))

    def test_07_concurrent_conflict(self):
        p = self.payload(19)

        def make(i):
            return self.req(
                "/api/public/book",
                "POST",
                dict(p, email=f"race{i}@example.test"),
                client=urllib.request.build_opener(),
            )[0]

        with concurrent.futures.ThreadPoolExecutor(5) as pool:
            result = list(pool.map(make, range(5)))
        self.assertEqual(sorted(result), [201, 409, 409, 409, 409])

    def test_08_reschedule_cancel(self):
        self.login()
        p = self.payload(24)
        status, data = self.req("/api/admin/appointments", "POST", p)
        self.assertEqual(status, 201)
        url = "/api/admin/appointments/" + str(data["id"])
        new = self.day(24) + "T10:00"
        self.assertEqual(self.req(url, "PATCH", {"start": new})[0], 200)
        self.assertEqual(self.req(url, "PATCH", {"status": "completed"})[0], 400)
        self.assertEqual(self.req(url, "PATCH", {"status": "cancelled"})[0], 200)
        self.assertIn(
            new,
            self.req("/api/public/slots?service_id=1&date=" + self.day(24))[1]["slots"],
        )
        self.assertEqual(self.req(url, "PATCH", {"status": "confirmed"})[0], 409)

    def test_09_services(self):
        self.login()
        p = {"name": "New service", "duration": 45, "price": 4900, "active": True}
        self.assertEqual(self.req("/api/admin/services", "POST", p)[0], 201)
        items = self.req("/api/admin/services")[1]["services"]
        sid = next(x["id"] for x in items if x["name"] == p["name"])
        self.assertEqual(
            self.req("/api/admin/services/" + str(sid), "PATCH", dict(p, active=False))[
                0
            ],
            200,
        )
        self.assertNotIn(
            sid, [s["id"] for s in self.req("/api/public/services")[1]["services"]]
        )
        self.assertEqual(self.req("/api/admin/services", "POST", p)[0], 409)

    def test_10_dashboard_customers_export(self):
        self.login()
        d = self.req("/api/admin/dashboard")[1]
        self.assertEqual(len(d["activity"]), 7)
        self.assertGreaterEqual(d["stats"]["customers"], 5)
        self.assertTrue(self.req("/api/admin/customers")[1]["customers"])
        status, data = self.req("/api/admin/export")
        self.assertEqual(status, 200)
        self.assertIn(b"reference,customer,email", data)
        self.assertEqual(app.safe_cell("=1+1"), "'=1+1")

    def test_11_filters_and_static(self):
        self.login()
        self.assertEqual(
            self.req("/api/admin/appointments?q=nonexistentcustomer")[1][
                "appointments"
            ],
            [],
        )
        self.assertEqual(self.req("/api/admin/appointments?status=invalid")[0], 400)
        self.assertIn(b"Slotwise", self.req("/admin")[1])
        self.assertIn(b"Book an appointment", self.req("/book")[1])

    def test_12_immutable_price(self):
        self.login()
        status, data = self.req("/api/admin/appointments", "POST", self.payload(35))
        self.assertEqual(status, 201)
        svc = self.req("/api/admin/services")[1]["services"][0]
        self.assertEqual(
            self.req(
                "/api/admin/services/1",
                "PATCH",
                {
                    "name": svc["name"],
                    "duration": svc["duration"],
                    "price": svc["price"] + 1000,
                    "active": True,
                },
            )[0],
            200,
        )
        item = next(
            a
            for a in self.req("/api/admin/appointments")[1]["appointments"]
            if a["id"] == data["id"]
        )
        self.assertEqual(item["price"], data["price"])

    def test_13_complete_appointment_and_update_revenue(self):
        self.login()
        status, data = self.req(
            "/api/admin/appointments",
            "POST",
            self.payload(40, email="complete@example.test"),
        )
        self.assertEqual(status, 201)
        start = app.datetime.combine(app.now().date(), app.datetime.min.time())
        with app.connection() as con:
            con.execute(
                "UPDATE appointments SET start=?,end=? WHERE id=?",
                (
                    app.stamp(start),
                    app.stamp(start + timedelta(minutes=30)),
                    data["id"],
                ),
            )
        before = self.req("/api/admin/dashboard")[1]["stats"]["revenue"]
        self.assertEqual(
            self.req(
                "/api/admin/appointments/" + str(data["id"]),
                "PATCH",
                {"status": "completed"},
            )[0],
            200,
        )
        after = self.req("/api/admin/dashboard")[1]["stats"]["revenue"]
        self.assertEqual(after, before + data["price"])

    def test_14_data_survives_database_reinitialization(self):
        payload = self.payload(45, email="persist@example.test")
        status, data = self.req("/api/public/book", "POST", payload)
        self.assertEqual(status, 201)
        app.init("ignored-after-initialization", True)
        with app.connection() as con:
            saved = con.execute(
                "SELECT a.start,a.price,c.email FROM appointments a "
                "JOIN customers c ON c.id=a.customer_id WHERE a.id=?",
                (data["id"],),
            ).fetchone()
        self.assertIsNotNone(saved)
        self.assertEqual(saved["start"], payload["start"])
        self.assertEqual(saved["price"], data["price"])
        self.assertEqual(saved["email"], "persist@example.test")

    def test_15_update_customer_contact(self):
        self.login()
        customers = self.req("/api/admin/customers")[1]["customers"]
        customer = next(c for c in customers if c["email"] == "maya@example.test")
        updated = {
            "name": "Maya Chen",
            "email": "maya.chen@example.test",
            "phone": "+1 555 012 3456",
        }
        self.assertEqual(
            self.req("/api/admin/customers/" + str(customer["id"]), "PATCH", updated)[
                0
            ],
            200,
        )
        saved = next(
            c
            for c in self.req("/api/admin/customers")[1]["customers"]
            if c["id"] == customer["id"]
        )
        self.assertEqual(
            (saved["name"], saved["email"], saved["phone"]),
            (updated["name"], updated["email"], updated["phone"]),
        )
        self.assertEqual(
            self.req(
                "/api/admin/customers/" + str(customer["id"]),
                "PATCH",
                dict(updated, email="alex@example.test"),
            )[0],
            409,
        )
        self.assertEqual(
            self.req(
                "/api/admin/customers/" + str(customer["id"]),
                "PATCH",
                dict(updated, email="not-an-email"),
            )[0],
            400,
        )


if __name__ == "__main__":
    unittest.main()
