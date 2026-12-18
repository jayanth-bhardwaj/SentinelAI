"""End-to-end ML and Copilot checks against a disposable instance."""

import os
from pathlib import Path
from secrets import token_hex

from playwright.sync_api import expect, sync_playwright

url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")


def check(browser):
    page = browser.new_page(viewport={"width": 1366, "height": 920})
    page.set_default_timeout(20000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def shot(name):
        if folder := os.getenv("SCREENSHOTS"):
            page.screenshot(path=Path(folder) / (name + ".png"), full_page=True)

    page.goto(url)
    click("Create an account")
    page.get_by_label("Username").fill("metrics" + token_hex(6))
    page.get_by_label("Password").fill(token_hex(14))
    click("Create account")
    page.get_by_text("Inspect a file", exact=True).click()
    csv = "timestamp,latency_ms,cpu_pct,status\n"
    for n in range(40):
        csv += f"{1700000000 + n * 60},{102 + n % 9},{32 + n % 6},200\n"
    csv += "1700002400,940,97,200\n"
    page.get_by_label("Choose a file").set_input_files(
        {"name": "Checkout.csv", "mimeType": "text/csv", "buffer": csv.encode()}
    )
    click("Create and import")
    click("ML Analytics")
    expect(page.locator(".finding")).to_have_count(2, timeout=25000)
    shot("ml")
    latency = page.locator(".finding").filter(has_text="Response time")
    latency.get_by_role("button", name="Confirm anomaly").click()
    expect(page.locator(".review-confirmed")).to_have_count(1)
    latency.get_by_role("button", name="Investigate").click()
    expect(page.locator(".answer")).to_contain_text("940 ms", timeout=50000)
    expect(page.locator(".answer")).to_contain_text("Resource pressure")
    if os.getenv("CHECK_LLM"):
        expect(page.locator(".answer")).to_contain_text("Qwen2.5")
    shot("copilot")
    page.set_viewport_size({"width": 390, "height": 844})
    shot("copilot-mobile")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    page.locator(".citation").first.click()
    expect(page.locator("tbody tr")).to_have_count(1)
    expect(page.locator("tbody")).to_contain_text("940")
    click("All readings")
    expect(page.locator("tbody tr")).to_have_count(41)
    click("ML Analytics")
    expect(page.locator(".review-confirmed")).to_have_count(1)
    shot("ml-mobile")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    click("AI Copilot")
    page.get_by_label("Ask Copilot").fill("Which checks failed?")
    click("Send question")
    expect(page.locator(".answer")).to_contain_text("0 failures", timeout=50000)
    click("Settings")
    click("Delete project")
    click("Confirm")
    expect(page.get_by_text("What do you want to monitor?")).to_be_visible()
    assert not errors, errors
    print("ML, labels, Copilot, citations, mobile and project deletion passed.")


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        check(browser)
        browser.close()
