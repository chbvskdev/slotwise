import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import timedelta
from urllib.parse import urlsplit
import app


def init_bot():
    with app.connection() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS telegram_subscriptions (
                appointment_id INTEGER PRIMARY KEY REFERENCES appointments(id),
                chat_id INTEGER NOT NULL,
                notified_start TEXT,
                linked TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS telegram_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                offset INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO telegram_state VALUES (1, 0);
            """
        )


class Telegram:
    def __init__(self, token):
        if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token):
            raise ValueError("Invalid bot token format.")
        self.endpoint = "https://api.telegram.org/bot" + token + "/"

    def call(self, method, data):
        req = urllib.request.Request(
            self.endpoint + method,
            data=json.dumps(data).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                result = json.load(r)
        except (OSError, ValueError) as exc:
            raise RuntimeError("Telegram request failed.") from None
        if not result.get("ok"):
            raise RuntimeError("Telegram rejected request.")
        return result["result"]

    def send(self, chat, text):
        return self.call(
            "sendMessage",
            {
                "chat_id": chat,
                "text": text,
                "link_preview_options": {"is_disabled": True},
            },
        )


def process_message(message, send, booking_url):
    chat = message.get("chat", {})
    if chat.get("type") != "private" or type(chat.get("id")) is not int:
        return
    cid = chat["id"]
    text = message.get("text", "")
    if not isinstance(text, str):
        return
    pieces = text.strip().split(maxsplit=1)
    if not pieces:
        return
    command = pieces[0].split("@")[0].lower()
    if command in ("/start", "/help"):
        send(
            cid,
            "Welcome to Slotwise. Book a session here: "
            + booking_url
            + "\n\nAfter booking, send /link YOUR_REFERENCE to receive a reminder here. "
            "Keep your reference private. Send /stop to unsubscribe.",
        )
    elif command == "/book":
        send(cid, "Choose a service and time: " + booking_url)
    elif command == "/stop":
        with app.connection() as con:
            con.execute("DELETE FROM telegram_subscriptions WHERE chat_id=?", (cid,))
        send(cid, "Reminders disabled.")
    elif command == "/link":
        reference = pieces[1].strip().upper() if len(pieces) > 1 else ""
        if not re.fullmatch(r"[A-F0-9]{16}", reference):
            send(
                cid,
                "Use /link followed by the private reference from your booking confirmation.",
            )
            return
        with app.connection() as con:
            item = con.execute(
                """
                SELECT a.id, s.chat_id
                FROM appointments a
                LEFT JOIN telegram_subscriptions s ON s.appointment_id = a.id
                WHERE a.reference = ? AND a.status = 'confirmed' AND a.start > ?
                """,
                (reference, app.stamp(app.now())),
            ).fetchone()
            if not item or (item["chat_id"] is not None and item["chat_id"] != cid):
                result = "Booking not available for linking."
            else:
                con.execute(
                    "INSERT OR IGNORE INTO telegram_subscriptions(appointment_id,chat_id,linked) VALUES(?,?,?)",
                    (item["id"], cid, app.stamp(app.now())),
                )
                result = "Reminder enabled. You will receive a message within 24 hours before your appointment."
        send(cid, result)
    else:
        send(
            cid,
            "Use /book to book a session, /link to enable a reminder, or /stop to unsubscribe.",
        )


def send_reminders(send):
    start = app.stamp(app.now())
    end = app.stamp(app.now() + timedelta(hours=24))
    with app.connection() as con:
        items = app.rows(
            con.execute(
                """
                SELECT a.id, a.service_name, a.start, s.chat_id
                FROM appointments a
                JOIN telegram_subscriptions s ON s.appointment_id = a.id
                WHERE a.status = 'confirmed'
                    AND a.start > ?
                    AND a.start <= ?
                    AND (s.notified_start IS NULL OR s.notified_start != a.start)
                """,
                (start, end),
            )
        )
    for item in items:
        try:
            send(
                item["chat_id"],
                f"Appointment reminder: {item['service_name']} on {item['start'].replace('T', ' at ')} ({app.TZ}).",
            )
        except RuntimeError:
            continue
        with app.connection() as con:
            con.execute(
                "UPDATE telegram_subscriptions SET notified_start=? WHERE appointment_id=? AND chat_id=?",
                (item["start"], item["id"], item["chat_id"]),
            )
    return len(items)


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    url = os.environ.get("SLOTWISE_BOOKING_URL", "")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise SystemExit("Set SLOTWISE_BOOKING_URL to the public HTTPS booking page.")
    if not app.DB.exists():
        raise SystemExit("Initialize Slotwise before running the bot.")
    bot = Telegram(token)
    init_bot()
    while True:
        try:
            with app.connection() as con:
                offset = con.execute(
                    "SELECT offset FROM telegram_state WHERE id=1"
                ).fetchone()[0]
            for update in bot.call(
                "getUpdates",
                {"offset": offset, "timeout": 20, "allowed_updates": ["message"]},
            ):
                process_message(update.get("message", {}), bot.send, url)
                with app.connection() as con:
                    con.execute(
                        "UPDATE telegram_state SET offset=? WHERE id=1",
                        (update["update_id"] + 1,),
                    )
            send_reminders(bot.send)
        except RuntimeError:
            print("Telegram temporarily unavailable; retrying.", flush=True)
            time.sleep(15)


if __name__ == "__main__":
    main()
