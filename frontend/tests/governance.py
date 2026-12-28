"""Check delegated incident response using two disposable accounts."""

import os
from secrets import token_hex

from playwright.sync_api import expect, sync_playwright

url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")


def exercise(browser):
    def click(page, name):
        page.get_by_role("button", name=name, exact=True).click()

    def register():
        page = browser.new_page()
        page.set_default_timeout(12000)
        name = "team" + token_hex(5)
        page.goto(url)
        click(page, "Create an account")
        page.get_by_label("Username").fill(name)
        page.get_by_label("Password").fill(token_hex(16))
        click(page, "Create account")
        expect(page.get_by_text("What do you want to monitor?")).to_be_visible()
        return page, name

    owner, _ = register()
    viewer, name = register()

    def post(path, body):
        response = owner.request.post(
            url + "/api/" + path, headers={"X-Sentinel": "1"}, data=body
        )
        assert response.ok
        return response.json()

    pid = post("projects", {"name": "Orders", "kind": "api"})["id"]
    project = f"projects/{pid}/"
    key = post(project + "key", {})["key"]
    for i in (1, 2):
        assert owner.request.post(
            url + "/api/ingest",
            headers={"Authorization": "Bearer " + key},
            data={"event_id": str(i), "status": 500},
        ).ok
    post(project + "access", {"action": "invite", "username": name})
    viewer.reload()
    click(viewer, "Accept")
    click(owner, "Security Center")
    click(owner, "Organization and teams")
    owner.get_by_label("Team name").fill("Support")
    owner.get_by_label("Incident permissions").select_option("responder")
    click(owner, "Create team")
    expect(owner.get_by_text("Team created.", exact=True)).to_be_visible()
    owner.get_by_role("combobox", name=name).select_option(index=1)
    click(owner, "Apply access")
    expect(owner.get_by_text("Access updated for " + name + ".")).to_be_visible()
    viewer.locator(".project-list button").first.click()
    expect(viewer.get_by_text("Shared project · Responder")).to_be_visible()
    click(viewer, "Incidents")
    expect(viewer.get_by_role("button", name="Edit rules")).to_have_count(0)
    if not viewer.get_by_role("button", name="Acknowledge").count():
        viewer.locator(".alert-list button").first.click()
    click(viewer, "Acknowledge")
    expect(viewer.locator(".incident-state")).to_have_text("Acknowledged")
    expect(viewer.get_by_role("button", name="Dismiss incident")).to_have_count(0)
    click(owner, "Remove team")
    click(owner, "Confirm removal")
    expect(owner.get_by_text("Team removed.")).to_be_visible()
    click(viewer, "Refresh")
    expect(viewer.get_by_text("Shared project · Read only")).to_be_visible()
    expect(viewer.get_by_label("Investigation note")).to_have_count(0)
    click(owner, "Background jobs")
    expect(owner.get_by_text("No scheduled reports.")).to_be_visible()
    owner.set_viewport_size({"width": 375, "height": 800})
    assert owner.evaluate("document.documentElement.scrollWidth<=innerWidth")
    print("Team assignment, limited response, removal and job visibility passed.")


if __name__ == "__main__":
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        exercise(browser)
        browser.close()
