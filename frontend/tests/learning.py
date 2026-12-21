"""Exercise database reports, saved models and privacy-safe log grouping."""

import json
import os
from pathlib import Path
from secrets import token_hex

from playwright.sync_api import expect, sync_playwright

url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")


def report(start):
    if folder := os.getenv("SENTINEL_REPORT_DIR"):
        return Path(folder) / f"observed-pgsql-{start}.json"
    rows = [
        {
            "timestamp": t,
            "event_id": f"db-{t}",
            "level": "ok",
            "db_pct": 20,
            "latency_ms": 10 + t % 5,
        }
        for t in range(1700000000 + start, 1700000025 + start)
    ]
    return {
        "name": "report.json",
        "mimeType": "application/json",
        "buffer": json.dumps(
            {"provider": "pgsql", "target": "reporting", "records": rows}
        ).encode(),
    }


def check(browser):
    page = browser.new_page(viewport={"width": 1366, "height": 900})
    page.set_default_timeout(15000)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def shot(name):
        if directory := os.getenv("SCREENSHOTS"):
            page.screenshot(path=Path(directory) / (name + ".png"), full_page=True)

    page.goto(url)
    click("Create an account")
    page.get_by_label("Username").fill("model" + token_hex(6))
    page.get_by_label("Password").fill(token_hex(12))
    click("Create account")
    page.get_by_label("Describe your work").fill("postgres")
    page.get_by_role("option").first.click()
    click("Set up")
    expect(page.get_by_role("combobox", name="Data source")).to_have_value("pgsql")
    page.get_by_label("Database alias").fill("reporting")
    page.get_by_label("Project name").fill("Reporting DB")
    click("Create project")
    for start in (0, 25, 50):
        if start:
            page.locator(".project-tabs").get_by_text("Connect").click()
        page.get_by_label("Choose connector report").set_input_files(report(start))
        click("Import snapshot")
        expect(page.locator("tbody tr").first).to_contain_text("PostgreSQL")
    click("ML Analytics")
    click("Train now")
    expect(page.locator(".validation")).to_contain_text("60 earlier readings")
    page.get_by_label("Model stream").select_option("pgsql-log-latency_ms")
    expect(page.locator(".validation")).to_contain_text("Isolation Forest")
    click("Pause retraining")
    expect(page.locator(".learning")).to_contain_text("Resume retraining")
    shot("training")
    page.reload()
    click("Reporting DB")
    click("ML Analytics")
    expect(page.locator(".validation")).to_contain_text("15 later readings")
    click("Resume retraining")
    expect(page.locator(".learning")).to_contain_text("Pause retraining")
    page.set_viewport_size({"width": 390, "height": 844})
    shot("training-mobile")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    click("All projects")
    page.get_by_text("Inspect a file", exact=True).click()
    page.get_by_label("Choose a file").set_input_files(
        {
            "name": "support.log",
            "mimeType": "text/plain",
            "buffer": b"2026-01-10T12:00:00Z ERROR timeout PRIVATE_MARKER\n2026-01-10T12:01:00Z ERROR timeout\n2026-01-10T12:02:00Z WARN delayed",
        }
    )
    with page.expect_request(
        lambda r: r.url.endswith("/api/projects") and r.method == "POST"
    ) as submitted:
        click("Create and import")
    assert "PRIVATE_MARKER" not in submitted.value.post_data
    expect(page.locator(".log-analysis")).to_contain_text("timeout · 2")
    expect(page.locator(".log-peak")).to_contain_text("2 errors")
    shot("logs-mobile")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    page.locator(".issue-line button").first.click()
    expect(page.locator("tbody tr")).to_have_count(1)
    expect(page.locator("tbody")).to_contain_text("timeout")
    click("All projects")
    page.get_by_text("Inspect a file", exact=True).click()
    rows = ["timestamp,disk_pct,memory_pct"] + [
        f"{1700000000 + 60 * i},{50 + 0.75 * i},{20 if i < 38 else 70}"
        for i in range(50)
    ]
    page.get_by_label("Choose a file").set_input_files(
        {
            "name": "capacity.csv",
            "mimeType": "text/csv",
            "buffer": "\n".join(rows).encode(),
        }
    )
    click("Create and import")
    click("ML Analytics")
    expect(page.locator(".learning")).to_contain_text("projects 100%")
    expect(page.locator(".learning")).to_contain_text("Possible drift")
    shot("capacity-mobile")
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    assert not errors, errors
    print(
        "Database import, model validation, reload, training controls, log privacy and mobile checks passed."
    )


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        check(browser)
        browser.close()
