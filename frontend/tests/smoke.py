"""Run against a local development server and an isolated test database."""

import os
from secrets import token_hex

from playwright.sync_api import expect, sync_playwright


def test_console(browser, strip_cookies=None):
    page = browser.new_page(viewport={"width": 1366, "height": 900})
    if strip_cookies:
        page.route("**/api/**", strip_cookies)
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")
    page.goto(url)
    expect(page.locator("h1")).to_have_text("Sign in")
    expect(page.get_by_text("Explore demo workspace")).to_have_count(0)
    page.goto(url + "/?demo=1")
    click("Explore demo workspace")
    expect(page.locator(".ring strong")).to_have_text("100%")
    click("Latency")
    page.get_by_label("Time range").select_option("30")
    click("Run simulation")
    click("Start simulation")
    expect(page.locator(".ring strong")).to_have_text("83%")
    expect(page.locator(".Degraded")).to_have_count(1)
    page.reload()
    expect(page.locator(".notice")).to_contain_text("High API traffic")
    click("Stop simulation")
    click("Confirm stop")
    expect(page.locator(".ring strong")).to_have_text("100%")
    click("Simulations")
    page.locator("summary").click()
    expect(page.locator(".history")).to_contain_text("After stop")
    click("Audit log")
    expect(page.locator(".audit")).to_have_count(3)
    click("Services")
    page.get_by_label("Search services").fill("auth")
    expect(page.locator("tbody tr")).to_have_count(1)
    click("Auth Service")
    page.get_by_role("dialog").get_by_text("Run simulation").click()
    page.locator("dialog select").nth(1).select_option(label="Service outage")
    click("Start simulation")
    expect(page.locator(".Offline")).to_have_count(1)
    page.set_viewport_size({"width": 390, "height": 844})
    click("Open menu")
    click("Overview")
    click("Stop simulation")
    click("Confirm stop")
    expect(page.locator(".ring strong")).to_have_text("100%")
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    click("Open menu")
    page.locator(".account").click()
    click("Leave demo and sign in")
    click("Create an account")
    username, password = "test" + token_hex(5), token_hex(12)
    for submit in ("Create account", "Sign in"):
        page.get_by_label("Username").fill(username)
        page.get_by_label("Password").fill(password)
        click(submit)
        expect(page.locator("h1")).to_have_text("What do you want to monitor?")
        page.reload()
        expect(page.locator("h1")).to_have_text("What do you want to monitor?")
        expect(page.locator(".account")).to_contain_text(username)
        expect(page.get_by_text("Run simulation")).to_have_count(0)
        assert page.evaluate("!!sessionStorage.getItem('sentinel.tab')") == bool(
            strip_cookies
        )
        click("Open menu")
        click("Sign out")
    expect(page.locator("h1")).to_have_text("Sign in")
    assert not page.evaluate("sessionStorage.getItem('sentinel.tab')")
    page.reload()
    expect(page.locator("h1")).to_have_text("Sign in")
    assert not errors, errors
    page.context.close()
    print("Desktop and mobile smoke tests passed.")


if __name__ == "__main__":
    with sync_playwright() as p:
        chromium = p.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        test_console(chromium)

        def strip_cookies(route):
            # Emulate a preview relay which never forwards Set-Cookie.
            upstream = p.request.new_context()
            try:
                response = upstream.fetch(route.request)
                headers = {
                    k: v
                    for k, v in response.headers.items()
                    if k not in {"set-cookie", "content-encoding", "content-length"}
                }
                route.fulfill(
                    status=response.status, headers=headers, body=response.body()
                )
            finally:
                upstream.dispose()

        test_console(chromium, strip_cookies)
        chromium.close()
