import os
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = Path(os.environ.get("SLOTWISE_SCREENSHOTS", str(ROOT / "screenshots")))
BASE = os.environ.get("SLOTWISE_TEST_URL", "http://127.0.0.1:8769")
SHOTS.mkdir(parents=True, exist_ok=True)


def business_day(today, offset):
    result = date.fromisoformat(today) + timedelta(days=offset)
    while result.weekday() == 6:
        result += timedelta(days=1)
    return result.isoformat()


def watch_browser(page, errors, failed_requests, bad_responses):
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "console",
        lambda message: (
            errors.append(message.text) if message.type == "error" else None
        ),
    )
    page.on(
        "requestfailed",
        lambda request: (
            failed_requests.append(f"{request.method} {request.url}: {request.failure}")
            if urlsplit(request.url).path != "/api/admin/export"
            else None
        ),
    )
    page.on(
        "response",
        lambda response: (
            bad_responses.append(f"{response.status} {response.url}")
            if response.status >= 400
            else None
        ),
    )


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    errors = []
    failed_requests = []
    bad_responses = []
    page = None
    mobile = None
    tablet = None
    try:
        page = browser.new_page(
            viewport={"width": 1440, "height": 1000}, device_scale_factor=1
        )
        watch_browser(page, errors, failed_requests, bad_responses)

        page.goto(BASE + "/book", wait_until="networkidle")
        expect(page.locator("select[name=service_id]")).to_be_visible()
        public = page.request.get(BASE + "/api/public/services").json()
        booking_day = business_day(public["today"], 8)
        page.locator("input[name=date]").fill(booking_day)
        slot = page.locator(f'[data-slot^="{booking_day}T"]').first
        expect(slot).to_be_visible()
        slot.click()
        page.screenshot(path=SHOTS / "booking.png", full_page=True)
        page.locator("input[name=name]").fill("Browser Customer")
        page.locator("input[name=email]").fill("browser@example.test")
        page.get_by_role("button", name="Confirm appointment").click()
        expect(page.get_by_role("heading", name="You're booked!")).to_be_visible()
        page.screenshot(path=SHOTS / "confirmation.png", full_page=True)

        page.goto(BASE + "/admin", wait_until="networkidle")
        page.locator("input[name=password]").fill("slotwise-demo-2026")
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("heading", name="Good to see you.")).to_be_visible()
        page.screenshot(path=SHOTS / "dashboard.png", full_page=True)

        page.locator("[data-view=calendar]").click()
        expect(page.get_by_role("heading", name="Calendar", exact=True)).to_be_visible()
        page.screenshot(path=SHOTS / "calendar.png", full_page=True)

        page.locator("[data-view=services]").click()
        expect(page.get_by_role("heading", name="Services", exact=True)).to_be_visible()
        page.screenshot(path=SHOTS / "services.png", full_page=True)
        page.get_by_role("button", name="Add service").click()
        page.locator("input[name=name]").fill("Browser test session")
        page.locator("input[name=price]").fill("59")
        page.get_by_role("button", name="Save service").click()
        expect(page.get_by_role("heading", name="Browser test session")).to_be_visible()
        test_service = page.locator(".service-card").filter(
            has_text="Browser test session"
        )
        test_service.get_by_role("button", name="Edit service").click()
        page.locator("input[name=price]").fill("61")
        page.get_by_role("button", name="Save service").click()
        expect(test_service.get_by_text("$61.00")).to_be_visible()

        page.locator("[data-view=appointments]").click()
        expect(
            page.get_by_role("heading", name="Appointments", exact=True)
        ).to_be_visible()
        page.locator("input[name=q]").fill("Browser Customer")
        page.get_by_role("button", name="Apply").click()
        expect(page.get_by_text("Browser Customer", exact=True)).to_be_visible()
        page.screenshot(path=SHOTS / "appointments.png", full_page=True)

        page.get_by_role("button", name="Details").click()
        new_start = business_day(public["today"], 15) + "T10:00"
        page.locator("#reschedule input[name=start]").fill(new_start)
        page.get_by_role("button", name="Save new time").click()
        expect(page.get_by_text("Appointment updated.")).to_be_visible()
        updated = page.request.get(
            BASE + "/api/admin/appointments?q=Browser%20Customer"
        ).json()["appointments"]
        assert len(updated) == 1 and updated[0]["start"] == new_start, updated

        page.get_by_role("button", name="Details").first.click()
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="Cancel appointment").click()
        expect(page.get_by_text("Appointment updated.")).to_be_visible()
        cancelled = page.request.get(
            BASE + "/api/admin/appointments?q=Browser%20Customer"
        ).json()["appointments"]
        assert len(cancelled) == 1 and cancelled[0]["status"] == "cancelled", cancelled

        page.locator("[data-view=customers]").click()
        expect(
            page.get_by_role("heading", name="Customers", exact=True)
        ).to_be_visible()
        page.locator("#customer-search").fill("Browser Customer")
        expect(page.get_by_role("cell", name="browser@example.test")).to_be_visible()
        page.screenshot(path=SHOTS / "customers.png", full_page=True)
        page.get_by_role("button", name="Edit", exact=True).click()
        page.locator("#modal input[name=phone]").fill("+1 555 010 0000")
        page.get_by_role("button", name="Save customer").click()
        expect(page.get_by_text("Customer updated.")).to_be_visible()
        edited_customer = page.request.get(BASE + "/api/admin/customers").json()[
            "customers"
        ]
        edited_customer = next(
            customer
            for customer in edited_customer
            if customer["email"] == "browser@example.test"
        )
        assert edited_customer["phone"] == "+1 555 010 0000", edited_customer

        page.locator("[data-view=appointments]").click()
        expect(
            page.get_by_role("heading", name="Appointments", exact=True)
        ).to_be_visible()
        page.locator("#new-booking").click()
        admin_day = business_day(public["today"], 22)
        page.locator("#modal input[name=date]").fill(admin_day)
        admin_slot = page.locator(f'#modal [data-slot^="{admin_day}T"]').first
        expect(admin_slot).to_be_visible()
        admin_slot.click()
        page.locator("#modal input[name=name]").fill("Admin Browser Customer")
        page.locator("#modal input[name=email]").fill("admin-browser@example.test")
        page.get_by_role("button", name="Create appointment").click()
        expect(page.get_by_text("Appointment created.")).to_be_visible()
        admin_booking = page.request.get(
            BASE + "/api/admin/appointments?q=Admin%20Browser%20Customer"
        ).json()["appointments"]
        assert (
            len(admin_booking) == 1
            and admin_booking[0]["email"] == "admin-browser@example.test"
        ), admin_booking
        expect(
            page.get_by_role("heading", name="Appointments", exact=True)
        ).to_be_visible()
        with page.expect_download() as download_info:
            page.get_by_role("link", name="Export CSV").click()
        download = download_info.value
        assert download.suggested_filename == "appointments.csv"
        assert download.path() is not None
        assert b"admin-browser@example.test" in Path(download.path()).read_bytes()

        page.get_by_role("button", name="Sign out").click()
        expect(page.get_by_role("heading", name="Welcome back.")).to_be_visible()

        mobile = browser.new_page(
            viewport={"width": 390, "height": 844},
            device_scale_factor=1,
            is_mobile=True,
            has_touch=True,
        )
        watch_browser(mobile, errors, failed_requests, bad_responses)
        mobile.goto(BASE + "/book", wait_until="networkidle")
        expect(mobile.locator("select[name=service_id]")).to_be_visible()
        mobile_public = mobile.request.get(BASE + "/api/public/services").json()
        mobile_day = business_day(mobile_public["today"], 16)
        mobile.locator("input[name=date]").fill(mobile_day)
        mobile_slot = mobile.locator(f'[data-slot^="{mobile_day}T"]').first
        expect(mobile_slot).to_be_visible()
        mobile_slot.click()
        assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth")
        mobile.screenshot(path=SHOTS / "mobile-booking.png", full_page=True)
        mobile.goto(BASE + "/admin", wait_until="networkidle")
        mobile.locator("input[name=password]").fill("slotwise-demo-2026")
        mobile.get_by_role("button", name="Sign in").click()
        expect(mobile.get_by_role("heading", name="Good to see you.")).to_be_visible()
        assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth")
        mobile.screenshot(path=SHOTS / "mobile-dashboard.png", full_page=True)
        mobile.locator("[data-view=services]").click()
        expect(
            mobile.get_by_role("heading", name="Services", exact=True)
        ).to_be_visible()
        assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth")

        tablet = browser.new_page(
            viewport={"width": 820, "height": 1000}, device_scale_factor=1
        )
        watch_browser(tablet, errors, failed_requests, bad_responses)
        tablet.goto(BASE + "/admin", wait_until="networkidle")
        tablet.locator("input[name=password]").fill("slotwise-demo-2026")
        tablet.get_by_role("button", name="Sign in").click()
        expect(tablet.get_by_role("heading", name="Good to see you.")).to_be_visible()
        assert tablet.evaluate("document.documentElement.scrollWidth <= innerWidth")
        tablet.screenshot(path=SHOTS / "tablet-dashboard.png", full_page=True)

        assert not errors, errors
        assert not failed_requests, failed_requests
        assert not bad_responses, bad_responses
    except BaseException:
        for name, target in (("desktop", page), ("mobile", mobile), ("tablet", tablet)):
            if target is not None:
                try:
                    target.screenshot(
                        path=SHOTS / f"failure-{name}.png", full_page=True, timeout=5000
                    )
                except Exception:
                    pass
        raise
    finally:
        browser.close()

print(
    "Chromium desktop, tablet, mobile, booking, appointment management, CSV export, "
    "JavaScript, and network checks: PASS"
)
