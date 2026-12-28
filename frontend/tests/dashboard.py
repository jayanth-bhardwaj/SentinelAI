"""Exercise monitoring screens against a disposable application."""

import os
import time
from secrets import token_hex

from playwright.sync_api import expect, sync_playwright

url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")


def exercise(browser):
    page = browser.new_page(viewport={"width": 1400, "height": 960})
    page.set_default_timeout(9000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    page.goto(url)
    click("Create an account")
    page.get_by_label("Username").fill("dash" + token_hex(5))
    page.get_by_label("Password").fill(token_hex(16))
    click("Create account")
    expect(page.get_by_text("What do you want to monitor?")).to_be_visible()
    r = page.context.request.post(
        url + "/api/projects",
        data={"name": "Store", "kind": "api"},
        headers={"X-Sentinel": "1"},
    )
    assert r.ok
    click("Dashboard")
    expect(page.locator(".dash-row")).to_have_count(1)
    page.get_by_label("Dashboard period").select_option("15")
    expect(page.locator(".dash-chart")).to_have_count(3)
    click("Layout")
    page.get_by_label("Requests", exact=True).uncheck()
    expect(page.locator(".dash-chart")).to_have_count(2)
    click("Full screen")
    page.set_viewport_size({"width": 375, "height": 800})
    assert page.locator(".dashboard").evaluate("e=>e.scrollWidth<=e.clientWidth")
    click("Exit full screen")
    assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
    page.set_viewport_size({"width": 1400, "height": 960})
    click("Connectors")
    page.get_by_text("Bulk onboarding", exact=True).click()
    page.get_by_label("Parent project").select_option(index=1)
    page.get_by_label("Service definitions").fill(
        "Billing,api,production\nCache,server,staging"
    )
    click("Preview services")
    click("Create 2 services")
    expect(page.locator(".dash-row")).to_have_count(3)
    page.get_by_label("Environment filter").select_option(label="staging")
    expect(page.locator(".dash-row")).to_have_count(1)
    page.get_by_label("Environment filter").select_option("")
    pid = r.json()["id"]
    key = page.context.request.post(
        url + f"/api/projects/{pid}/key", data={}, headers={"X-Sentinel": "1"}
    ).json()["key"]
    assert page.context.request.post(
        url + "/api/ingest",
        headers={"Authorization": "Bearer " + key},
        data={
            "events": [
                {
                    "kind": "security",
                    "event_id": "e1",
                    "actor": "alias",
                    "event": "privilege_change",
                    "timestamp": int(time.time()),
                }
            ]
        },
    ).ok
    page.get_by_title("Refresh", exact=True).click()
    expect(page.get_by_text("1 security case", exact=True)).to_be_visible()
    page.get_by_label("Health filter").select_option("Security")
    expect(page.get_by_role("heading", name="Application security")).to_be_visible()
    page.get_by_role("button", name="privilege change").click()
    expect(page.get_by_text("Incident timeline and report", exact=True)).to_be_visible()
    assert not errors, errors
    page.close()
    print("Dashboard layout, navigation, and phone view passed.")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        exercise(browser)
        browser.close()
