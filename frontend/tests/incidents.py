"""Exercise incident handling on a disposable local instance with the real ingest API."""

import os
from pathlib import Path
from secrets import token_hex

from playwright.sync_api import expect, sync_playwright

url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")


def check(browser):
    page = browser.new_page(viewport={"width": 1366, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(10000)

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def shot(name):
        if folder := os.getenv("SCREENSHOTS"):
            page.screenshot(path=Path(folder) / (name + ".png"), full_page=True)

    # Exercise browser notification dispatch without showing system popups.
    page.add_init_script("""window.sentAlerts=[];
      window.Notification=class {
        static async requestPermission(){return 'granted'}
        constructor(title,opts){window.sentAlerts.push(title)}
      }""")
    page.goto(url)
    click("Create an account")
    page.get_by_label("Username").fill("alerts" + token_hex(6))
    page.get_by_label("Password").fill(token_hex(14))
    click("Create account")
    page.get_by_label("Describe your work").fill("web")
    page.get_by_role("option").first.click()
    click("Set up")
    page.get_by_label("Project name").fill("Checkout service")
    click("Create project")
    click("Generate key")
    secret = page.locator(".copybox code").last
    expect(secret).to_contain_text("sai_")
    key = secret.inner_text()

    def send(ms):
        r = page.request.post(
            url + "/api/ingest",
            headers={"Authorization": "Bearer " + key},
            data={"event_id": token_hex(8), "status": 200, "latency_ms": ms},
        )
        assert r.ok and r.json()["accepted"] == 1

    click("Incidents")
    click("Edit rules")
    page.get_by_label("Latency (ms)").fill("750")
    shot("rules")
    click("Save rules")
    expect(page.get_by_text("Alert rules saved")).to_be_visible()
    click("Notifications · 0 unread")
    click("Enable desktop alerts")
    expect(page.get_by_role("button", name="Disable desktop alerts")).to_be_visible()
    send(800)
    send(1200)
    click("Refresh")
    expect(page.locator(".incident-toast")).to_be_visible()
    click("Hide notification")
    assert page.evaluate("window.sentAlerts") == ["SentinelAI · Open"]
    expect(page.locator(".alert-list")).to_contain_text("High latency")
    shot("inbox")
    page.locator(".alert-list>button").first.click()
    expect(page.locator(".incident-details")).to_contain_text("1200 ms")
    expect(page.locator(".incident-details")).to_contain_text("800 ms")
    click("Acknowledge")
    expect(page.locator(".incident-state")).to_have_text("Acknowledged")
    page.get_by_label("Investigation note").fill("Reviewed deployment timing")
    click("Add note")
    expect(page.locator(".incident-details ol")).to_contain_text(
        "Reviewed deployment timing"
    )
    shot("incident")
    send(400)
    send(450)
    click("Refresh")
    expect(page.locator(".incident-state")).to_have_text("Recovered")
    click("Hide notification")
    assert page.evaluate("window.sentAlerts") == [
        "SentinelAI · Open",
        "SentinelAI · Recovered",
    ]
    click("Mark read")
    expect(page.get_by_role("button", name="Notifications · 0 unread")).to_be_visible()
    page.reload()
    click("Notifications · 0 unread")
    page.locator(".alert-list>button").first.click()
    expect(page.locator(".incident-details")).to_contain_text(
        "Recovered after two healthy readings"
    )
    click("Investigate with Copilot")
    expect(page.locator(".answer")).to_contain_text("Recovered", timeout=50000)
    expect(page.locator(".answer")).to_contain_text("750 ms")
    page.locator(".answer .link").click()
    expect(page.locator(".incident-state")).to_have_text("Recovered")
    page.set_viewport_size({"width": 390, "height": 844})
    shot("recovered-mobile")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    click("Settings")
    click("Delete project")
    click("Confirm")
    expect(page.get_by_text("What do you want to monitor?")).to_be_visible()
    assert not errors, errors
    print(
        "Rule edit, notification, incident evidence, acknowledgement, note, recovery, reload and mobile checks passed."
    )


if __name__ == "__main__":
    with sync_playwright() as play:
        browser = play.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        check(browser)
        browser.close()
