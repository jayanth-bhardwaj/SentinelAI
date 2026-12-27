"""Check a private project, opt-in sharing, revocation and account security."""

import os
from secrets import token_hex

from playwright.sync_api import expect, sync_playwright

url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")


def exercise(browser):
    def click(page, text):
        page.get_by_role("button", name=text, exact=True).click()

    def register():
        page = browser.new_page()
        page.set_default_timeout(15000)
        name, password = "team" + token_hex(5), token_hex(16)
        page.goto(url)
        click(page, "Create an account")
        page.get_by_label("Username").fill(name)
        page.get_by_label("Password").fill(password)
        click(page, "Create account")
        expect(page.get_by_text("What do you want to monitor?")).to_be_visible()
        return page, name, password

    viewer, name, password = register()
    owner, _, _ = register()
    owner.get_by_text("Inspect a file", exact=True).click()
    owner.get_by_label("Choose a file").set_input_files(
        {
            "name": "machine.csv",
            "mimeType": "text/csv",
            "buffer": b"timestamp,cpu_pct\n1700000000,32",
        }
    )
    click(owner, "Create and import")
    expect(owner.locator("tbody tr")).to_have_count(1)
    click(owner, "Settings")
    owner.get_by_label("Viewer username").fill(name)
    click(owner, "Invite viewer")
    expect(owner.get_by_text("Pending · Expires", exact=False)).to_be_visible()
    viewer.reload()
    click(viewer, "Accept")
    viewer.locator(".project-list button").first.click()
    expect(viewer.get_by_text("Shared project · Read only")).to_be_visible()
    expect(viewer.locator("tbody tr")).to_have_count(1)
    expect(viewer.get_by_role("button", name="Connect", exact=True)).to_have_count(0)
    click(viewer, "Settings")
    expect(viewer.get_by_role("button", name="Delete project")).to_have_count(0)
    expect(viewer.get_by_role("button", name="Leave project")).to_be_visible()
    click(owner, "Overview")
    click(owner, "Settings")
    click(owner, "Revoke access")
    expect(owner.get_by_text("Private · No viewers", exact=False)).to_be_visible()
    click(viewer, "Refresh")
    expect(viewer.get_by_text("What do you want to monitor?")).to_be_visible()
    click(viewer, "Security Center")
    expect(viewer.get_by_text("Administration", exact=True)).to_have_count(0)
    viewer.set_viewport_size({"width": 390, "height": 844})
    assert viewer.evaluate("document.body.scrollWidth<=innerWidth")
    new = token_hex(18)
    viewer.get_by_label("Current password").fill(password)
    viewer.get_by_label("New password", exact=True).fill(new)
    viewer.get_by_label("Confirm new password").fill(new)
    click(viewer, "Change and sign out")
    expect(viewer.get_by_label("Username")).to_be_visible()
    viewer.get_by_label("Username").fill(name)
    viewer.get_by_label("Password").fill(new)
    click(viewer, "Sign in")
    expect(viewer.get_by_text("What do you want to monitor?")).to_be_visible()
    print("Private sharing, revocation, mobile password change and sign-in passed.")


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        exercise(browser)
        browser.close()
