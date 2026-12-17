"""Exercise the sign-in panel inside a real second site in Chromium."""

import os
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from secrets import token_hex
from threading import Thread

from playwright.sync_api import expect, sync_playwright

url = os.getenv("SENTINEL_TEST_URL", "http://localhost:8100").rstrip("/")


class Frame(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(
            f'<iframe width="810" height="780" src="{escape(url)}/?signin=1"></iframe>'.encode()
        )


def check_preview(browser, parent):
    page = browser.new_page(viewport={"width": 834, "height": 850})
    username, password = "frame" + token_hex(6), token_hex(16)
    created = page.request.post(
        url + "/api/register",
        data={"username": username, "password": password},
        headers={"X-Sentinel": "1"},
    )
    assert created.ok
    page.context.clear_cookies()
    page.goto(parent)
    app = page.frame_locator("iframe")
    expect(app.locator("h1")).to_have_text("Sign in", timeout=10000)
    app.get_by_label("Username").fill(username)
    app.get_by_label("Password").fill(password)

    # One proxy error just after login must not silently sign the user out.
    page.route(
        "**/api/workspace",
        lambda route: route.fulfill(status=401, body="Preview unavailable"),
        times=1,
    )
    app.get_by_role("button", name="Sign in", exact=True).click()
    expect(app.locator("h1")).to_have_text(
        "What do you want to monitor?", timeout=12000
    )
    expect(app.locator(".account")).to_contain_text(username)
    with page.expect_response("**/api/workspace", timeout=12000) as poll:
        pass
    assert poll.value.status == 200
    page.reload()
    expect(app.locator("h1")).to_have_text(
        "What do you want to monitor?", timeout=12000
    )
    expect(app.locator(".account")).to_contain_text(username)
    app.get_by_role("button", name="Open menu").click()
    app.get_by_role("button", name="Sign out").click()
    expect(app.locator("h1")).to_have_text("Sign in")
    page.reload()
    expect(app.locator("h1")).to_have_text("Sign in")
    page.context.close()
    print(
        "Embedded sign-in, first-request retry, live refresh, reload and logout passed."
    )


if __name__ == "__main__":
    with (
        ThreadingHTTPServer(("127.0.0.1", 0), Frame) as host,
        sync_playwright() as play,
    ):
        Thread(target=host.serve_forever, daemon=True).start()
        browser = play.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        try:
            check_preview(browser, f"http://127.0.0.1:{host.server_port}/")
        finally:
            browser.close()
            host.shutdown()
