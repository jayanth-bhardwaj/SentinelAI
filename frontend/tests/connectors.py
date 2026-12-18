"""Exercise provider setup, snapshot import and account security on a disposable server."""

import json
import os
import time
from pathlib import Path
from secrets import token_hex

from playwright.sync_api import expect, sync_playwright

url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")


def run(browser):
    page = browser.new_page(viewport={"width": 1366, "height": 900})
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def click(text):
        page.get_by_role("button", name=text, exact=True).click()

    def shot(name):
        if path := os.getenv("SCREENSHOTS"):
            page.screenshot(path=Path(path) / (name + ".png"), full_page=True)

    page.goto(url)
    click("Create an account")
    username, password = "connect" + token_hex(6), token_hex(14)
    page.get_by_label("Username").fill(username)
    page.get_by_label("Password").fill(password)
    click("Create account")

    def choose(query):
        page.get_by_label("Describe your work").fill(query)
        page.get_by_role("option").first.click()
        click("Set up")

    choose("https://github.com/cli/cli")
    expect(page.get_by_label("Repository")).to_have_value("cli/cli")
    click("Create project")
    expect(page.locator(".provider")).to_contain_text("GitHub Actions")
    shot("github")
    if not os.getenv("LIVE_PUBLIC_GITHUB"):
        page.route(
            "**/public-runs",
            lambda route: route.fulfill(
                json={
                    "provider": "github",
                    "target": "cli/cli",
                    "records": [
                        {
                            "timestamp": 1700000000,
                            "event_id": "run-1-1",
                            "level": "ok",
                            "value": 30,
                        }
                    ],
                }
            ),
        )
    click("Fetch public runs")
    expect(page.locator(".provider")).to_contain_text("successful", timeout=18000)
    page.get_by_text("Private repository or local collector").click()
    with page.expect_download() as download:
        page.get_by_text("Download sentinel_connect.py").click()
    assert download.value.suggested_filename == "sentinel_connect.py"
    now = int(time.time()) - 60
    data = {
        "provider": "github",
        "target": "cli/cli",
        "records": [
            {"timestamp": now, "event_id": "run-28-1", "level": "ok", "value": 60}
        ],
    }

    def import_report(data):
        page.get_by_label("Choose connector report").set_input_files(
            {
                "name": "sentinel-github.json",
                "mimeType": "application/json",
                "buffer": json.dumps(data).encode(),
            }
        )

    import_report({**data, "target": "cli/other"})
    expect(page.get_by_role("alert")).to_contain_text("different resource")
    if report := os.getenv("GH_REPORT"):
        data = json.loads(Path(report).read_text())
    import_report(data)
    click("Import snapshot")
    expect(page.locator("tbody tr").first).to_contain_text("GitHub Actions")
    shot("overview")
    click("All projects")
    choose("aws")
    expect(page.get_by_role("combobox", name="Data source")).to_have_value("aws")
    page.get_by_label("EC2 region and instance ID").fill(
        "us-east-1:i-0123456789abcdef0"
    )
    click("Create project")
    expect(page.locator(".provider")).to_contain_text(
        "sentinel_connect.py aws us-east-1:i-0123456789abcdef0"
    )
    click("All projects")
    choose("docker")
    page.get_by_label("Container name or ID").fill("sentinelai-mysql-1")
    click("Create project")
    expect(page.locator(".provider")).to_contain_text("Docker")
    click("Generate key")
    secret = page.locator(".copybox code").last
    expect(secret).to_contain_text("sai_")
    if container := os.getenv("DOCKER_TARGET"):
        import subprocess
        import sys

        connector = (
            Path(__file__).resolve().parents[1] / "public" / "sentinel_connect.py"
        )
        env = {
            **os.environ,
            "SENTINEL_INGEST": url + "/api/ingest",
            "SENTINEL_KEY": secret.inner_text(),
        }
        subprocess.run(
            [sys.executable, connector, "docker", container, "--push"],
            env=env,
            check=True,
        )
        click("Refresh")
        expect(page.locator(".provider")).to_contain_text("Last received")
        click("Overview")
        expect(page.locator("tbody tr").first).to_contain_text("Docker")
        shot("docker")
    peer = browser.new_context()
    headers = {"X-Sentinel": "1"}
    assert peer.request.post(
        url + "/api/login",
        data={"username": username, "password": password},
        headers=headers,
    ).ok
    click("Security Center")
    expect(page.locator(".security")).to_contain_text("sentinelai-mysql-1")
    shot("security")
    click("Sign out other sessions")
    click("Confirm sign out")
    expect(page.get_by_role("status")).to_contain_text("revoked")
    assert peer.request.get(url + "/api/me").status == 401
    page.set_viewport_size({"width": 390, "height": 844})
    page.locator(".security .link").first.click()
    expect(page.locator(".provider")).to_be_visible()
    shot("connector-mobile")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    assert not errors, errors
    print(
        "Connector setup, download, report validation, import and session revocation passed."
    )


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
        run(browser)
        browser.close()
