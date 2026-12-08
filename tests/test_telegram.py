import sys
import tempfile
import unittest
from datetime import timedelta, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import telegram_bot as bot


class BotTests(unittest.TestCase):
    def setUp(self):
        self.old_db = app.DB
        self.temp = tempfile.TemporaryDirectory()
        app.DB = Path(self.temp.name) / "test.db"
        app.init("telegram-test-password", False)
        bot.init_bot()
        self.messages = []
        self.clock = patch.object(app, "now", return_value=datetime(2026, 12, 8, 8, 0))
        self.clock.start()
        with app.connection() as con:
            app.save_service(con, {"name": "Session", "duration": 30, "price": 4500})
            self.booking = app.create_booking(
                con,
                {
                    "name": "Test",
                    "email": "test@example.test",
                    "service_id": 1,
                    "start": "2026-12-08T10:00",
                },
            )

    def tearDown(self):
        self.clock.stop()
        app.DB = self.old_db
        self.temp.cleanup()

    def send(self, chat, text):
        self.messages.append((chat, text))

    def command(self, text, chat=100, kind="private"):
        bot.process_message(
            {"chat": {"type": kind, "id": chat}, "text": text},
            self.send,
            "https://example.test/book",
        )

    def link(self):
        self.command("/link " + self.booking["reference"])

    def test_start_and_private_only(self):
        self.command("/start")
        self.assertIn("https://example.test/book", self.messages[-1][1])
        n = len(self.messages)
        self.command("/start", kind="group")
        self.assertEqual(len(self.messages), n)

    def test_link_and_single_reminder(self):
        self.link()
        self.assertIn("enabled", self.messages[-1][1])
        self.command("/link " + self.booking["reference"], 200)
        self.assertIn("not available", self.messages[-1][1])
        bot.send_reminders(self.send)
        self.assertIn("Appointment reminder", self.messages[-1][1])
        n = len(self.messages)
        bot.send_reminders(self.send)
        self.assertEqual(len(self.messages), n)

    def test_unsubscribe(self):
        self.link()
        self.command("/stop")
        n = len(self.messages)
        bot.send_reminders(self.send)
        self.assertEqual(len(self.messages), n)

    def test_cancelled_no_reminder(self):
        self.link()
        with app.connection() as con:
            app.update_appointment(con, self.booking["id"], {"status": "cancelled"})
        n = len(self.messages)
        bot.send_reminders(self.send)
        self.assertEqual(len(self.messages), n)

    def test_retry_failed_send(self):
        self.link()

        def fail(*args):
            raise RuntimeError("unavailable")

        bot.send_reminders(fail)
        bot.send_reminders(self.send)
        self.assertIn("Appointment reminder", self.messages[-1][1])


if __name__ == "__main__":
    unittest.main()
