# Slotwise — Appointment Booking and Studio Management

**Short project description**

Slotwise is a self-hosted scheduling demo for independent service studios. Customers can book appointments from a public page while studio owners manage their calendar, services, customer records, and completed-service revenue in a responsive admin workspace.

**Portfolio summary**

This independent demonstration project combines a Python and SQLite backend with a lightweight browser interface built using HTML, CSS, and vanilla JavaScript. It includes timezone-aware availability, booking conflict protection, session-based admin access, service management, appointment workflows, customer search, CSV export, and an optional Telegram reminder companion. The sample records are fictional; this project is not presented as a commercial client engagement.

**Selected capabilities**

- Public service selection, availability lookup, and appointment booking.
- Admin dashboard, weekly calendar, appointment search, rescheduling, cancellation, and completion.
- Service duration, price, and visibility management.
- Customer search, contact editing, booking history, and CSV export.
- SQLite persistence and serialized booking writes to reject overlapping reservations.
- Optional opt-in Telegram reminders, verified with a simulated transport.
- Desktop and mobile browser workflows through the Playwright QA runner.

**Technology**

Python 3.10+, SQLite, Python standard library HTTP server, HTML, CSS, vanilla JavaScript, and Playwright for browser QA.

**Run locally**

```sh
python3 app.py --demo
```

Then open `http://127.0.0.1:8000/book` or `http://127.0.0.1:8000/admin`. The demo account is for local review only. See [README.md](README.md) for setup, QA, environment configuration, and project limitations.

**Validation**

The repository includes server, integration, and simulated Telegram tests, plus browser scenarios for the booking page, dashboard, appointment management, services, customers, logout, and mobile layout. Use `bash CHECK_ALL.sh` to run the local QA workflow. Actual run results are recorded in the generated QA report; live Telegram delivery is not included.
