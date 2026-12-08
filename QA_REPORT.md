# Slotwise QA Report

- **Run date:** 2026-12-08
- **Environment:** Ubuntu 26.04.1 LTS, Python 3.14.4
- **Result:** PASS

## Automated results

- 21/21 Python tests passed: 15 application integration tests, one server restart persistence test, and five simulated Telegram tests.
- Playwright Chromium setup passed. The browser was already cached on the final run and was reused without downloading it again.
- Browser end-to-end workflow passed on desktop (1440×1000), tablet (820×1000), and mobile (390×844) viewports.
- The browser workflow exercised public booking, admin login and logout, dashboard, calendar, service creation and editing, appointment creation, rescheduling and cancellation, customer search and contact editing, and CSV download.
- No JavaScript exceptions, unexpected console errors, unexpected failed requests, or HTTP responses with status 400 or higher were observed. The CSV response was verified as a completed browser download.
- The restart test relaunched the application against the same temporary SQLite file and verified that the booking remained available through the admin API.
- Ten E2E screenshots were produced under the generated run report. The portfolio screenshots under `screenshots/` were captured separately from fictional demonstration data and visually inspected.

## Chromium installation

The original QA environment used Playwright 1.57.0, whose installer returned `Playwright does not support chromium on ubuntu26.04-x64`. The QA dependency is now pinned to Playwright 1.65.0. Its bundled Chromium installer succeeded on Ubuntu 26.04 and downloaded Chrome for Testing 158.0.8127.18 from the Playwright browser distribution. The Playwright Python setup and browser cache are reused on later runs. See the [Playwright Python installation guide](https://playwright.dev/python/docs/intro) and [browser management guide](https://playwright.dev/python/docs/browsers).

The system browser inventory contained Mozilla Firefox 149.0.2 from Snap and no system Chrome or Chromium executable. The QA workflow uses Playwright's matching Chromium build rather than the system Firefox package.

## Security review

- Admin passwords use PBKDF2-HMAC-SHA256 with 600,000 iterations and a random per-database salt.
- Session cookies are opaque, `HttpOnly`, `SameSite=Strict`, and expire after eight hours. Session tokens are stored as SHA-256 digests; mutating authenticated requests require a CSRF token and same-origin checks.
- SQL statements use bound parameters. Booking and rescheduling checks run inside immediate SQLite transactions to serialize overlap checks.
- CSV cells are prefixed to reduce spreadsheet formula execution. Dynamic interface content is escaped, and the response policy sets a restrictive content security policy.
- The project scan found no `.env` files, SQLite databases, real bot credentials, or non-demo customer data in the deliverable source. Demo addresses use the reserved `.test` domain.
- No critical vulnerability was identified in this code review. This review is not a third-party penetration test.

## Fixes included

- Replaced the incompatible Playwright 1.57.0 QA pin with 1.65.0 and made the browser use the standard Playwright cache for repeat runs.
- Expanded the one-command QA runner to check server tests, browser installation, desktop/tablet/mobile flows, screenshots, JavaScript errors, failed requests, and HTTP errors.
- Added coverage for completed appointments and revenue, database reinitialization, application restart persistence, and customer contact updates.
- Added authenticated customer contact editing with email validation, duplicate-email handling, and CSRF protection.
- Reworked the small-screen navigation into a responsive grid so all section labels remain visible; adjusted tablet dashboard layout and added a booking loading/retry state.
- Added English portfolio documentation, a Russian quick-start guide, screenshots, a GitHub Actions workflow, and ignore rules for local data and QA caches.
- Reformatted Python, JavaScript, HTML, and CSS sources and expanded long SQL statements and embedded page templates for readability. No application dependencies or runtime behavior were changed.

## Remaining limits

- Live Telegram delivery was not tested because it requires a real bot token and deployment. Reminder behavior passed five simulated-transport tests.
- The GitHub Actions workflow was added but not run by GitHub: this workspace has no Git repository metadata or remote, and the project was not published.
- Visual checks used Chromium emulation, not physical phones or tablets and not Safari or Firefox.
- Slotwise remains a loopback-only, single-resource demo with a Monday–Saturday 09:00–18:00 schedule and 30-minute start increments. Customer deletion, customer accounts, payments, email delivery, self-service cancellation, backups, recovery, rate limiting, and production hosting are not included.
- Dashboard revenue represents appointments marked completed, not collected payments. Appointment lists and exports are capped at 1,000 rows.
- Reminder delivery is best effort; a process interruption after Telegram accepts a message but before its delivery marker is saved could cause a duplicate.
