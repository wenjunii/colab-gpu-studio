"""Check Compute in a real browser using simulated account and balance replies."""

import json
import os
import re
import time
from urllib.parse import parse_qs, urlsplit

from offline_helpers import browser_launch_options, evidence_dir
from playwright.sync_api import expect, sync_playwright

VIEWPORTS = (360, 390, 1440)
ACCOUNTS = [
    {"account_id": "web-test", "alias": "Web OAuth", "colab_status": "connected", "allow_allocation": False},
    {"account_id": "cli-test", "alias": "CLI OAuth", "colab_status": "connected"},
    {"account_id": "disabled-test", "alias": "Disabled", "colab_status": "connected", "enabled": False},
]
BALANCES = {
    "web-test": {"balance": None, "plan": "Pro"},
    "cli-test": {"balance": 0, "plan": None},
}


def check_compute(base):
    offline = fail_refresh = False
    credit_reads = []
    external_requests = []
    page_errors = []
    options = browser_launch_options()
    options["args"] = [*options.get("args", []), "--no-proxy-server", "--disable-background-networking"]

    def restrict_to_demo(route):
        if route.request.url.startswith(base + "/"):
            route.continue_()
        else:
            external_requests.append(route.request.url)
            route.abort()

    def settings(route):
        route.fulfill(json={"data": {
            "real_enabled": False,
            "offline_mode": offline,
            "model_cache": "drive",
            "storage": "drive",
        }})

    def credits(route):
        assert route.request.method == "GET"
        account = parse_qs(urlsplit(route.request.url).query)["account_id"][0]
        credit_reads.append(account)
        if fail_refresh:
            route.fulfill(status=502, json={"error": {"message": "模拟：余额查询失败"}})
        else:
            route.fulfill(json={"data": {**BALANCES[account], "checked_at": time.time()}})

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(**options)
        try:
            context = browser.new_context(viewport={"width": 390, "height": 844}, service_workers="block")
            context.route("**/*", restrict_to_demo)
            page = context.new_page()
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.route(base + "/api/gpu/settings", settings)
            page.route(base + "/api/gpu/accounts", lambda route: route.fulfill(json={"data": ACCOUNTS}))
            page.route(base + "/api/gpu/usage", lambda route: route.fulfill(json={"data": {
                "daily_limit": 10,
                "monthly_limit": 100,
                "daily_estimated_units": 3.25,
                "estimated_units": 19,
            }}))
            page.route(base + "/api/gpu/compute/credits?*", credits)
            page.goto(base)
            page.locator("input[type=password]").fill("mock-local-only")
            page.get_by_role("button", name="进入工作台").click()
            compute = page.get_by_role("navigation").get_by_role("button", name="算力", exact=True)
            compute.click()

            card = page.locator("section").filter(has=page.get_by_role("heading", name="Colab 账户余额"))
            picker = card.get_by_label("Colab 账号")
            button = card.get_by_role("button", name="查询余额")
            expect(picker.locator("option")).to_have_count(3)
            expect(picker.locator("option[value='disabled-test']")).to_have_count(0)
            expect(button).to_be_disabled()
            assert not credit_reads
            expect(page.get_by_text("Google 云盘", exact=True)).to_have_count(2)
            expect(page.get_by_text("3.25 CU", exact=True)).to_be_visible()
            expect(page.get_by_text("19.00 CU", exact=True)).to_have_count(0)
            expect(page.get_by_text("100 CU", exact=True)).to_be_visible()

            picker.select_option("web-test")
            button.click()
            expect(card.get_by_text("未提供", exact=True)).to_be_visible()
            expect(card.get_by_text("Colab Pro", exact=True)).to_be_visible()
            picker.select_option("cli-test")
            expect(card.get_by_text("Colab Pro", exact=True)).to_have_count(0)
            button.click()
            expect(card.get_by_text("0.00 CU", exact=True)).to_be_visible()

            fail_refresh = True
            button.click()
            expect(card.get_by_role("alert")).to_have_text("模拟：余额查询失败")
            expect(card.get_by_text("0.00 CU", exact=True)).to_have_count(0)
            for width in VIEWPORTS:
                page.set_viewport_size({"width": width, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width

            offline = True
            page.reload()
            compute.click()
            expect(card.get_by_text("离线模式下无法查询余额。")).to_be_visible()
            expect(button).to_have_count(0)
            assert credit_reads == ["web-test", "cli-test", "cli-test"], credit_reads
            assert not external_requests and not page_errors, (external_requests, page_errors)
        finally:
            browser.close()

    return {
        "passed": True,
        "checked_viewports": list(VIEWPORTS),
        "simulated_queries": credit_reads,
        "external_requests": external_requests,
        "page_errors": page_errors,
    }


def main():
    base = os.environ.get("OFFLINE_BROWSER_BASE", "http://127.0.0.1:18788").rstrip("/")
    if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}", base) or not 1024 <= urlsplit(base).port <= 65535:
        raise SystemExit("OFFLINE_BROWSER_BASE must be the loopback URL for the mock server")
    report = check_compute(base)
    (evidence_dir() / "compute-browser-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("PASS: Compute account selection, balance display, budgets, offline mode and layouts")


if __name__ == "__main__":
    main()
