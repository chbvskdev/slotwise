import http.cookiejar
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class RestartPersistence(unittest.TestCase):
    def request(self, opener, base, path, method="GET", data=None, headers=None):
        request_headers = {"Accept": "application/json", **(headers or {})}
        payload = None
        if data is not None:
            payload = json.dumps(data).encode()
            request_headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            base + path, data=payload, headers=request_headers, method=method
        )
        try:
            response = opener.open(req, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return response.status, json.loads(response.read())

    def start_server(self, database, port):
        env = os.environ.copy()
        for key in tuple(env):
            if key.startswith("SLOTWISE_") or key.startswith("TELEGRAM_"):
                env.pop(key)
        env["SLOTWISE_DB"] = str(database)
        process = subprocess.Popen(
            [sys.executable, "app.py", "--demo", "--port", str(port)],
            cwd=ROOT,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
        )
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            if process.poll() is not None:
                self.fail("Demo server exited before becoming ready.")
            try:
                with urllib.request.urlopen(
                    base + "/api/public/services", timeout=1
                ) as response:
                    if response.status == 200:
                        return process, base
            except OSError:
                time.sleep(0.1)
        process.terminate()
        process.wait(timeout=5)
        self.fail("Demo server did not become ready.")

    def test_booking_survives_server_restart(self):
        with tempfile.TemporaryDirectory(prefix="slotwise-restart-") as directory:
            database = Path(directory) / "restart.sqlite3"
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            process, base = self.start_server(database, port)
            try:
                target = date.today() + timedelta(days=20)
                while target.weekday() == 6:
                    target += timedelta(days=1)
                payload = {
                    "service_id": 1,
                    "name": "Restart Customer",
                    "email": "restart@example.test",
                    "phone": "",
                    "notes": "",
                    "start": target.isoformat() + "T13:30",
                }
                status, booking = self.request(
                    urllib.request.build_opener(),
                    base,
                    "/api/public/book",
                    "POST",
                    payload,
                )
                self.assertEqual(status, 201)
            finally:
                process.terminate()
                process.wait(timeout=5)

            process, base = self.start_server(database, port)
            try:
                opener = urllib.request.build_opener(
                    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
                )
                status, session = self.request(
                    opener,
                    base,
                    "/api/login",
                    "POST",
                    {"password": "slotwise-demo-2026"},
                )
                self.assertEqual(status, 200)
                status, result = self.request(
                    opener,
                    base,
                    "/api/admin/appointments?q=Restart%20Customer",
                    headers={"X-CSRF-Token": session["csrf"]},
                )
                self.assertEqual(status, 200)
                self.assertEqual(len(result["appointments"]), 1)
                self.assertEqual(
                    result["appointments"][0]["reference"], booking["reference"]
                )
                self.assertEqual(
                    result["appointments"][0]["email"], "restart@example.test"
                )
            finally:
                process.terminate()
                process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
