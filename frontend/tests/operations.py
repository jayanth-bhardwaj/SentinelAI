"""Browser coverage for the service map. Run against a disposable instance only."""

import os
import time
from secrets import token_hex

from playwright.sync_api import expect, sync_playwright

url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")


def exercise(browser):
    page = browser.new_page(viewport={"width": 1390, "height": 960})
    page.set_default_timeout(7000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def click(text):
        page.get_by_role("button", name=text, exact=True).click()

    def capture(name):
        if os.getenv("SCREENSHOTS"):
            page.screenshot(
                path=os.path.join(os.environ["SCREENSHOTS"], name + ".png"),
                full_page=True,
            )

    page.goto(url)
    click("Create an account")
    page.get_by_label("Username").fill("ops" + token_hex(6))
    page.get_by_label("Password").fill(token_hex(16))
    click("Create account")
    expect(page.get_by_text("What do you want to monitor?")).to_be_visible()
    req = page.context.request

    def post(path, body):
        response = req.post(
            url + "/api/" + path, data=body, headers={"X-Sentinel": "1"}
        )
        assert response.ok, response.status
        return response.json()

    root = post("projects", {"name": "Shop", "kind": "api"})
    page.reload()
    page.locator("aside nav").get_by_text("Shop", exact=True).click()
    click("Operations")
    click("Add service")
    page.get_by_label("Service name").fill("Payments")
    click("Create service")
    expect(page.locator("h1")).to_have_text("Payments")
    click("Operations")
    click("Controls")
    page.get_by_role("checkbox", name="Shop", exact=True).check()
    page.get_by_label("Silence limit", exact=False).fill("120")
    click("Save service controls")
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    page.get_by_text(
        "On-call rotation, escalation and security thresholds", exact=True
    ).click()
    page.get_by_label("Responsible team").fill("Platform")
    click("Add escalation step")
    click("Save response policy")
    expect(page.get_by_text("Policy version 1", exact=True)).to_be_visible()
    service = next(
        p for p in post("workspace", {})["projects"] if p.get("parent_id") == root["id"]
    )
    path = f"projects/{service['id']}"
    key = post(path + "/key", {})["key"]
    now = int(time.time())
    msgs = [
        {
            "kind": "request",
            "route": "/checkout",
            "event_id": "r1",
            "trace_id": "trace1",
            "status": 200,
            "latency_ms": 13,
            "timestamp": now,
        },
        {
            "kind": "security",
            "actor": "member1",
            "event": "privilege_change",
            "event_id": "a1",
            "timestamp": now,
        },
    ]
    assert req.post(
        url + "/api/ingest",
        data={"events": msgs},
        headers={"Authorization": "Bearer " + key},
    ).ok
    click("Services")
    page.get_by_title("Refresh", exact=True).click()
    expect(page.get_by_text("Depends on", exact=False).first).to_be_visible()
    expect(page.locator(".ops-node.current .ops-status")).to_have_text(
        "Incident · Reporting"
    )
    expect(page.locator(".ops-graph .ops-box")).to_have_count(2)
    capture("services")
    click("Performance")
    expect(page.get_by_text("/checkout", exact=True)).to_be_visible()
    click("Event explorer")
    click("Trace trace1")
    expect(page.get_by_text("Trace · trace1", exact=True)).to_be_visible()
    click("App security")
    expect(page.get_by_role("button", name="Download report")).to_be_visible()
    page.locator(".ops-case .ops-row").first.click()
    page.get_by_text("Incident timeline and report", exact=True).click()
    with page.expect_download() as report:
        click("Download incident report")
    assert report.value.suggested_filename.endswith(".json")
    page.get_by_label("Group name").fill("Review")
    page.get_by_label("Resolution report").fill("Change request checked")
    page.get_by_label("Close with this resolution").check()
    click("Save case")
    expect(page.get_by_text("No matching cases.", exact=False)).to_be_visible()
    click("Response")
    page.get_by_label("Case status").select_option("closed")
    expect(page.get_by_text("Resolved", exact=False).first).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 844})
    for view in [
        "Services",
        "Controls",
        "App security",
        "Event explorer",
        "Performance",
        "Response",
    ]:
        click(view)
        assert page.evaluate(
            "document.documentElement.scrollWidth <= window.innerWidth"
        ), view
    capture("response")
    assert not errors, errors
    print(
        "Operations workspace, HTTP performance, trace, security triage and mobile layout passed."
    )
    page.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        exercise(browser)
        browser.close()
