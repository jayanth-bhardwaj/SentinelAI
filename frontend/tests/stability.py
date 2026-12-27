"""Exercise polling under slow responses and a temporary outage on a disposable app."""

import os
from secrets import token_hex

from playwright.sync_api import expect, sync_playwright

url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")


def check(browser):
    page = browser.new_page()
    page.set_default_timeout(15000)
    page.clock.install()

    def click(label):
        page.get_by_role("button", name=label, exact=True).click()

    page.goto(url)
    click("Create an account")
    page.get_by_label("Username").fill("slow" + token_hex(6))
    page.get_by_label("Password").fill(token_hex(12))
    click("Create account")
    page.get_by_text("Inspect a file", exact=True).click()
    page.get_by_label("Choose a file").set_input_files(
        {
            "name": "host.csv",
            "mimeType": "text/csv",
            "buffer": b"timestamp,cpu_pct\n1700000000,32",
        }
    )
    click("Create and import")
    expect(page.locator("tbody tr")).to_have_count(1)
    requests = []

    def intercept(route):
        requests.append(route)
        if len(requests) == 2:
            route.fulfill(status=503, json={"detail": "Temporarily unavailable"})
        elif len(requests) > 2:
            route.continue_()

    page.route("**/api/projects/*?after=*", intercept)
    with page.expect_request(lambda r: "?after=" in r.url):
        click("Refresh")
    page.clock.fast_forward(10000)
    assert len(requests) == 1
    with page.expect_response(lambda r: "?after=" in r.url):
        requests[0].continue_()
    page.wait_for_timeout(150)
    with page.expect_response(lambda r: r.status == 503):
        click("Refresh")
    expect(page.get_by_role("alert")).to_contain_text("reconnecting")
    expect(page.locator("tbody tr")).to_have_count(1)
    page.clock.fast_forward(10000)
    assert len(requests) == 2
    with page.expect_response(lambda r: "?after=" in r.url):
        page.evaluate("window.dispatchEvent(new Event('online'))")
    expect(page.get_by_role("alert")).to_have_count(0)
    expect(page.locator("tbody tr")).to_have_count(1)
    assert len(requests) == 3
    print("Slow polling, stale readings, backoff and reconnection passed.")


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        check(browser)
        browser.close()
