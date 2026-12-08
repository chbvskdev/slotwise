# Slotwise

Slotwise is a self-hosted appointment booking and management demo for independent studios and other single-resource service businesses. It pairs a public booking page with a private workspace for managing appointments, services, customers, and business activity. The project uses fictional sample data and is not a deployed client engagement.

## Product preview

![Slotwise dashboard](screenshots/dashboard.png)

| Weekly calendar | Customer booking | Mobile dashboard |
| --- | --- | --- |
| ![Weekly calendar](screenshots/calendar.png) | ![Customer booking page](screenshots/booking.png) | ![Mobile dashboard](screenshots/mobile-dashboard.png) |

More captures: [appointments](screenshots/appointments.png), [services](screenshots/services.png), [customers](screenshots/customers.png), [customer edit form](screenshots/customer-edit.png), [mobile booking](screenshots/mobile-booking.png), [booking confirmation](screenshots/confirmation.png), and [tablet dashboard](screenshots/tablet-dashboard.png).

## Features

- Public appointment booking with available times calculated from service duration, opening hours, existing appointments, and the studio timezone.
- Admin sign-in with expiring sessions, CSRF checks, and session-bound browser requests.
- Dashboard with today's appointments, upcoming bookings, completed-service revenue, and seven-day activity.
- Weekly calendar and searchable appointment history with rescheduling, cancellation, and completion controls.
- Service catalogue with duration, price, and visibility settings. Existing appointments keep the service name and price saved when booked.
- Customer directory with searchable booking history and editable contact details; appointment CSV export is protected against spreadsheet formula injection.
- SQLite persistence, serialized booking writes, and overlap checks to prevent double bookings.
- Optional Telegram companion for opt-in reminders, booking links, and unsubscribe commands.
- Responsive HTML, CSS, and vanilla JavaScript. The interface does not load external fonts, libraries, or CDNs.

## Technology

Python 3.10 or newer, SQLite, the Python standard library, HTML, CSS, and vanilla JavaScript. Playwright is used only by the optional browser QA runner.

## Run the demo

Python with timezone data is required. The application has no third-party runtime packages.

```sh
python3 app.py --demo
```

Open the customer booking page at `http://127.0.0.1:8000/book` and the admin dashboard at `http://127.0.0.1:8000/admin`. The demo uses a known local-only password: `slotwise-demo-2026`. Do not reuse this credential or bind the demo server to a public interface. Stop the server with `Ctrl+C`. Use `--port 8001` if port 8000 is already in use.

The demo creates a local SQLite database under `data/`. Booking, service, and customer records persist across restarts. To start an empty studio with your own password, choose a fresh database path:

```sh
mkdir -p data
export SLOTWISE_DB="$PWD/data/studio.sqlite3"
read -rs -p 'Admin password (12+ characters): ' SLOTWISE_PASSWORD; printf '\n'
export SLOTWISE_PASSWORD
python3 app.py
```

The initial password is saved only when a new database is created. Changing `SLOTWISE_PASSWORD` later does not reset an existing account.

## Run the checks

Run the automated QA workflow from the project directory:

```sh
bash CHECK_ALL.sh
```

The runner executes the Python server/integration suite, prepares its isolated Playwright environment and browser when needed, starts a disposable demo database, runs desktop, tablet, and mobile browser scenarios, and saves results, logs, and screenshots under `reports/`. Python dependencies are cached in `.qa-venv/`; the browser is reused from Playwright's standard user cache. Live Telegram delivery is not part of the automated run.

The QA environment pins Playwright 1.65.0. Its bundled Chromium supports Ubuntu 26.04 and is reused from Playwright's browser cache on subsequent runs; older Playwright 1.57.0 cannot install Chromium on Ubuntu 26.04. See the [Playwright Python installation guide](https://playwright.dev/python/docs/intro) and [browser management guide](https://playwright.dev/python/docs/browsers).

To run the server and simulated Telegram tests directly:

```sh
python3 -m unittest discover -s tests -v
```

The GitHub Actions workflow runs this server test suite on supported Python versions. Browser automation is run locally by `CHECK_ALL.sh` and depends on browser availability in the host environment.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `SLOTWISE_DB` | `data/slotwise.sqlite3` | SQLite database path |
| `SLOTWISE_TZ` | `Europe/Kyiv` | Studio timezone |
| `SLOTWISE_CURRENCY` | `USD` | ISO currency code used in the admin interface |
| `SLOTWISE_PASSWORD` | unset | Initial admin password for a new database; at least 12 characters |
| `SLOTWISE_SECURE_COOKIE` | unset | Set to `1` only when serving through a correctly configured HTTPS proxy |
| `TELEGRAM_BOT_TOKEN` | unset | Optional Telegram bot token |
| `SLOTWISE_BOOKING_URL` | unset | Public HTTPS booking URL required by the Telegram companion |

## Optional Telegram reminders

The companion requires a Telegram bot token and a public HTTPS booking page. Run it against the same database and timezone as the web application, and use only one companion process per database.

```sh
export TELEGRAM_BOT_TOKEN='your-token'
export SLOTWISE_BOOKING_URL='https://your-domain.example/book'
python3 telegram_bot.py
```

Customers start the bot with `/start`, book through the web page, and opt in with `/link REFERENCE`. `/book` shares the booking page and `/stop` unsubscribes. The companion checks for confirmed appointments entering the next 24 hours. Reminder logic is covered by a simulated transport in the server test suite; no live Telegram delivery has been verified. Delivery is best effort: if the process stops after a message is sent but before recording it, a duplicate reminder may be sent.

## Scope and limitations

Slotwise is intentionally a single-resource demonstration. Its default schedule is Monday through Saturday, 09:00–18:00, with appointment start times in 30-minute increments. It has no payments, email delivery, customer accounts, or self-service cancellation. Dashboard revenue totals appointments marked completed; it does not represent collected payments. Lists and exports are capped at 1,000 appointments.

Customer records are created or matched by email when a booking is made. The admin directory supports search and contact edits. Customer deletion is not included so booking history remains intact.

The bundled HTTP server binds to `127.0.0.1` by default and is intended for local review. It does not provide production hosting, rate limiting, backups, account recovery, or operational monitoring. A real deployment would need an HTTPS reverse proxy and a separate security, privacy, and accessibility review. Keep database files and bot tokens out of public repositories.
