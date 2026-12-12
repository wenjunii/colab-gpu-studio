"""Check Compute in a real browser using simulated account and balance replies."""

import json
import os
import re
import time
from urllib.parse import parse_qs, urlsplit

from offline_helpers import browser_launch_options, evidence_dir
from playwright.sync_api import expect, sync_playwright

VIEWPORTS = (360, 390, 1440)
# Initial settings and account lists wait for the other login requests to settle.
LOGIN_TIMEOUT_MS = 15_000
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
    offline = fail_refresh = fail_usage = False
    credit_reads = []
    usage = {
        "daily_limit": 10,
        "monthly_limit": 100,
        "unit_rate": 1,
        "daily_estimated_units": 3.25,
        "monthly_estimated_units": 12.25,
        "estimated_units": 19,
        "actual_units": 2.5,
    }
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
            "budget": {"daily_limit": 10, "daily_estimated_units": 9},
        }})

    def credits(route):
        assert route.request.method == "GET"
        account = parse_qs(urlsplit(route.request.url).query)["account_id"][0]
        credit_reads.append(account)
        if fail_refresh:
            route.fulfill(status=502, json={"error": {"message": "模拟：余额查询失败"}})
        else:
            route.fulfill(json={"data": {**BALANCES[account], "checked_at": time.time()}})

    def studio_usage(route):
        assert route.request.method == "GET"
        if fail_usage:
            route.fulfill(status=503, json={"error": {"message": "模拟：用量查询失败"}})
        else:
            route.fulfill(json={"data": usage})

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(**options)
        try:
            context = browser.new_context(viewport={"width": 390, "height": 844}, service_workers="block")
            context.route("**/*", restrict_to_demo)
            page = context.new_page()
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.route(base + "/api/gpu/settings", settings)
            page.route(base + "/api/gpu/accounts", lambda route: route.fulfill(json={"data": ACCOUNTS}))
            page.route(base + "/api/gpu/usage", studio_usage)
            page.route(base + "/api/gpu/compute/credits?*", credits)
            page.goto(base)
            page.locator("input[type=password]").fill("mock-local-only")
            page.get_by_role("button", name="进入工作台").click()
            compute = page.get_by_role("navigation").get_by_role("button", name="算力", exact=True)
            compute.click()

            card = page.locator("section").filter(has=page.get_by_role("heading", name="Colab 账户余额"))
            picker = card.get_by_label("Colab 账号")
            button = card.get_by_role("button", name="查询余额")
            expect(picker.locator("option")).to_have_count(3, timeout=LOGIN_TIMEOUT_MS)
            expect(picker.locator("option[value='disabled-test']")).to_have_count(0)
            expect(button).to_be_disabled()
            assert not credit_reads
            expect(page.get_by_text("Google 云盘", exact=True)).to_have_count(2, timeout=LOGIN_TIMEOUT_MS)
            budget = page.locator("section").filter(has=page.get_by_role("heading", name="Studio 用量与预算"))
            refresh_usage = budget.get_by_role("button", name="刷新 Studio 用量")
            daily = budget.get_by_role("meter", name="近 24 小时估算")
            monthly = budget.get_by_role("meter", name="近 31 天估算")
            expect(daily).to_have_attribute("aria-valuetext", "3.25 CU / 10 CU")
            expect(monthly).to_have_attribute("aria-valuetext", "12.25 CU / 100 CU")
            expect(budget.get_by_text("12.25 CU", exact=True)).to_be_visible()
            expect(budget.get_by_text("19.00 CU", exact=True)).to_have_count(0)
            expect(page.get_by_text("2.50 CU", exact=True)).to_be_visible()
            for width in VIEWPORTS:
                page.set_viewport_size({"width": width, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width

            usage.update(daily_estimated_units=0, monthly_estimated_units=102)
            refresh_usage.click()
            expect(daily).to_have_attribute("aria-valuenow", "0")
            expect(monthly).to_have_attribute("aria-valuenow", "100")
            expect(budget.get_by_text("102.00 CU", exact=True)).to_be_visible()
            expect(budget.get_by_text("超出预算", exact=True)).to_be_visible()
            fail_usage = True
            refresh_usage.click()
            expect(budget.get_by_role("alert")).to_contain_text("无法刷新 Studio 用量")
            fail_usage = False
            usage.update(unit_rate=None, daily_estimated_units=None, monthly_estimated_units=None)
            refresh_usage.click()
            expect(budget.get_by_text("暂未设置每分钟的 CU 费率", exact=False)).to_be_visible()
            expect(budget.get_by_role("alert")).to_have_count(0)
            expect(budget.get_by_role("meter")).to_have_count(0)
            expect(budget.get_by_text("100 CU", exact=True)).to_be_visible()

            page.get_by_role("button", name="打开设置").click()
            summary = page.locator("section").filter(has=page.get_by_role("heading", name="Studio 日预算"))
            expect(summary.get_by_text("— CU", exact=True)).to_be_visible()
            usage.update(unit_rate=1, daily_estimated_units=10, monthly_estimated_units=25)
            compute.click()
            expect(budget.get_by_text("已达预算", exact=True)).to_be_visible()
            expect(monthly).to_have_attribute("aria-valuetext", "25.00 CU / 100 CU")
            assert not credit_reads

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
            expect(card.get_by_text("离线模式下无法查询余额。")).to_be_visible(timeout=LOGIN_TIMEOUT_MS)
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
