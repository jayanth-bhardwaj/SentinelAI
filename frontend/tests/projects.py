"""End-to-end test with real HTTP measurements from an isolated local instance."""

import os
import subprocess
import sys
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

url = os.environ.get("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")
collector = Path(__file__).resolve().parents[1] / "public" / "sentinel_collector.py"


def capture(page, name):
    if directory := os.getenv("SCREENSHOTS"):
        page.screenshot(path=Path(directory) / f"{name}.png", full_page=True)


def projects(browser, folder):
    page = browser.new_page(viewport={"width": 1366, "height": 850})
    page.set_default_timeout(12000)
    issues = []
    page.on("pageerror", lambda e: issues.append(str(e)))

    def click(text):
        page.get_by_role("button", name=text, exact=True).click()

    page.goto(url)
    click("Create an account")
    page.get_by_label("Username").fill("work" + token_hex(6))
    page.get_by_label("Password").fill(token_hex(14))
    click("Create account")
    expect(page.get_by_text("What do you want to monitor?")).to_be_visible()
    capture(page, "home")
    search = page.get_by_role("combobox", name="Describe your work")
    search.fill("web")
    expect(page.get_by_role("option").first).to_contain_text("Website uptime")
    search.press("Escape")
    expect(page.get_by_role("listbox")).not_to_be_visible()
    search.press("ArrowDown")
    search.press("Enter")
    expect(page.locator(".advisor article h3")).to_have_text("Website or API")
    search.fill("github")
    page.get_by_role("option").first.click()
    expect(page.locator(".advisor article h3")).to_have_text("Builds and deployments")
    search.fill("site.example/health")
    page.get_by_role("option").first.click()
    address = page.get_by_label("Website address")
    expect(address).to_have_value("site.example/health")
    verify = page.get_by_role("button", name="Verify and create project")
    expect(verify).to_be_disabled()
    page.get_by_role("checkbox").check()
    expect(verify).to_be_enabled()
    address.fill("http://localhost")
    expect(verify).to_be_disabled()
    page.get_by_role("checkbox").check()
    verify.click()
    expect(page.get_by_role("alert")).to_contain_text("public HTTPS")
    click("Cancel")
    page.get_by_label("Describe your work").fill(
        "Python API on AWS with GitHub Actions"
    )
    click("Suggest setup")
    expect(page.locator(".advisor article section")).to_have_count(3)
    capture(page, "advice")
    page.locator(".advisor article").get_by_role("button", name="Set up").first.click()
    page.get_by_label("Project name").fill("First API")
    click("Create project")
    expect(page.get_by_text("Download Python collector")).to_be_visible()
    click("Overview")
    expect(page.get_by_text("Waiting for your first reading")).to_be_visible()
    click("Settings")
    click("Delete project")
    click("Confirm")
    expect(page.get_by_text("What do you want to monitor?")).to_be_visible()
    page.get_by_text("Inspect a file", exact=True).click()
    source = Path(folder) / "Health check.csv"
    env = {**os.environ, "SENTINEL_TARGET": url + "/api/health"}
    subprocess.run(
        [sys.executable, collector, "http", "--out", source], env=env, check=True
    )
    page.get_by_label("Choose a file").set_input_files(source)
    expect(page.get_by_text("1 of 1 rows", exact=False)).to_be_visible()
    capture(page, "map")
    click("Create and import")
    expect(page.get_by_text("HTTP status · 200", exact=False)).to_be_visible()
    click("Import file")
    page.get_by_label("Choose a file").set_input_files(source)
    click("Import readings")
    expect(page.get_by_text("0 saved · 1 duplicates skipped")).to_be_visible()
    page.locator(".project-tabs").get_by_text("Connect").click()
    click("Generate key")
    secret = page.locator(".copybox code").last
    expect(secret).to_contain_text("sai_")
    env.update(SENTINEL_INGEST=url + "/api/ingest", SENTINEL_KEY=secret.inner_text())
    subprocess.run([sys.executable, collector, "http", "--push"], env=env, check=True)
    click("Overview")
    page.reload()
    page.get_by_role("button", name="Health check", exact=True).click()
    expect(page.get_by_text("Receiving data")).to_be_visible()
    expect(page.locator("tbody tr")).to_have_count(2)
    capture(page, "live")
    page.set_viewport_size({"width": 390, "height": 844})
    capture(page, "live-mobile")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    page.locator(".project-tabs").get_by_text("Connect").click()
    click("Revoke key")
    click("Confirm")
    expect(page.get_by_text("Generate key")).to_be_visible()
    click("Settings")
    click("Delete project")
    click("Confirm")
    expect(page.get_by_text("What do you want to monitor?")).to_be_visible()
    capture(page, "home-mobile")
    search.fill("site")
    expect(page.get_by_role("listbox")).to_be_visible()
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    search.fill("run.log")
    page.get_by_role("option").first.click()

    def inspect(name, content):
        page.get_by_label("Choose a file").set_input_files(
            {"name": name, "mimeType": "text/plain", "buffer": content.encode()}
        )

    inspect("run.log", "ERROR sensitive text\nINFO logged")
    expect(page.get_by_text("2 of 2 rows", exact=False)).to_be_visible()
    inspect(
        "jobs.json",
        '[{"timestamp":1700000000,"conclusion":"success","password":"sensitive text"}]',
    )
    expect(page.locator(".sample")).to_contain_text('"level":"ok"')
    assert "sensitive text" not in page.locator("body").inner_text()
    inspect("source.zip", "not read")
    expect(page.get_by_role("alert")).to_contain_text("Source files")
    assert not issues, issues
    print(
        "Project creation, inspection, HTTP collector, CSV, duplicate retry, live ingest, reload, revocation, deletion and mobile checks passed."
    )


if __name__ == "__main__":
    with sync_playwright() as playwright, TemporaryDirectory() as folder:
        browser = playwright.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        projects(browser, folder)
        browser.close()
