"""Run only against a disposable application with registration enabled."""

import os
from secrets import token_hex

from playwright.sync_api import expect, sync_playwright

url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")


def exercise(browser):
    page = browser.new_page(viewport={"width": 1320, "height": 900})
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    page.goto(url)
    click("Create an account")
    page.get_by_label("Username").fill("rep" + token_hex(4))
    page.get_by_label("Password").fill(token_hex(12))
    click("Create account")
    expect(page.get_by_text("What do you want to monitor?")).to_be_visible()
    req = page.context.request
    headers = {"X-Sentinel": "1"}
    p = req.post(
        url + "/api/projects",
        data={
            "name": "Payments",
            "kind": "server",
            "records": [{"cpu_pct": 45, "memory_pct": 22}],
        },
        headers=headers,
    )
    assert p.ok
    page.reload()
    click("Reports")
    expect(page.get_by_text("No checks", exact=True)).to_be_visible()
    page.get_by_label("Availability target").fill("99.9")
    click("Save report settings")
    expect(page.get_by_text("Target 99.9%")).to_be_visible()
    page.get_by_role("combobox", name="Period", exact=True).select_option("monthly")
    expect(page.get_by_text("Average 45", exact=False)).to_be_visible()
    for fmt in ("PDF", "CSV"):
        with page.expect_download() as d:
            click(fmt)
        assert d.value.suggested_filename.endswith(fmt.lower())
        if fmt == "PDF" and os.getenv("REPORT_SAMPLE"):
            d.value.save_as(os.environ["REPORT_SAMPLE"])
    page.set_viewport_size({"width": 375, "height": 800})
    assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
    assert not errors, errors
    page.close()
    print("Report settings, trend, PDF, CSV and mobile layout passed.")


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        exercise(browser)
        browser.close()
