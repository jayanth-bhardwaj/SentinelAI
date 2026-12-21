"""Run the host collector and the project UI against a disposable server."""

import os
import subprocess
import sys
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")
collector = Path(__file__).resolve().parents[1] / "public" / "sentinel_collector.py"


def check(browser, folder):
    page = browser.new_page(viewport={"width": 1366, "height": 900})
    page.set_default_timeout(15000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def click(label):
        page.get_by_role("button", name=label, exact=True).click()

    def shot(name):
        if path := os.getenv("SCREENSHOTS"):
            page.screenshot(path=Path(path) / (name + ".png"), full_page=True)

    page.goto(url)
    click("Create an account")
    page.get_by_label("Username").fill("host" + token_hex(6))
    page.get_by_label("Password").fill(token_hex(12))
    click("Create account")
    search = page.get_by_label("Describe your work")
    search.fill("disk")
    expect(page.get_by_role("option").first).to_contain_text("Disk usage")
    search.press("Escape")
    page.get_by_text("Inspect a file", exact=True).click()
    path = Path(folder) / "Development server.csv"
    subprocess.run([sys.executable, collector, "host", "--out", path], check=True)
    page.get_by_label("Choose a file").set_input_files(path)
    expect(page.locator(".chips")).to_contain_text("Incoming traffic")
    click("Create and import")
    expect(page.locator(".realcards")).to_contain_text("Disk (%)")
    page.locator(".project-tabs").get_by_text("Connect").click()
    click("Generate key")
    key = page.locator(".copybox code").last
    expect(key).to_contain_text("sai_")
    env = {
        **os.environ,
        "SENTINEL_KEY": key.inner_text(),
        "SENTINEL_INGEST": url + "/api/ingest",
    }
    click("Overview")
    for n in range(2):
        subprocess.run(
            [sys.executable, collector, "host", "--push"], check=True, env=env
        )
        click("Refresh")
        expect(page.locator("tbody tr")).to_have_count(n + 2)
    with page.expect_response(lambda r: "?after=" in r.url) as poll:
        click("Refresh")
    assert not poll.value.json()["readings"]
    expect(page.locator("tbody tr")).to_have_count(3)
    page.get_by_label("Trend measurement").select_option("net_rx_bytes_s")
    page.get_by_label("Trend source").select_option("api")
    page.get_by_label("Trend period").select_option("3600")
    expect(page.locator(".trend")).to_contain_text("2 dated readings")
    shot("server")
    page.set_viewport_size({"width": 390, "height": 844})
    shot("server-mobile")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    assert page.locator(".readings .scroll").evaluate(
        "el=>el.scrollWidth<=el.clientWidth"
    )
    click("Incidents")
    click("Edit rules")
    page.get_by_label("Disk (%)", exact=True).fill("95")
    click("Save rules")
    expect(page.get_by_text("Alert rules saved")).to_be_visible()
    click("Settings")
    page.get_by_label("Reading retention").select_option("1000")
    expect(page.get_by_role("button", name="Save retention")).to_be_disabled()
    page.get_by_role("checkbox").check()
    click("Save retention")
    expect(page.get_by_text("Retention saved", exact=False)).to_be_visible()
    shot("settings-mobile")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    click("Import file")
    page.get_by_label("Choose a file").set_input_files(
        {
            "name": "outcome.log",
            "mimeType": "text/plain",
            "buffer": b"INFO service started\nERROR test failure",
        }
    )
    click("Import readings")
    click("Readings")
    page.get_by_label("Event level").select_option("error")
    expect(page.locator("tbody tr")).to_have_count(1)
    expect(page.locator("tbody")).to_contain_text("error")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    click("Settings")
    click("Delete project")
    click("Confirm")
    expect(page.get_by_text("What do you want to monitor?")).to_be_visible()
    assert not errors, errors
    print(
        "Host import, live readings, polling, charts, rules, retention and severity filters passed."
    )


if __name__ == "__main__":
    with sync_playwright() as pw, TemporaryDirectory() as folder:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        check(browser, folder)
        browser.close()
