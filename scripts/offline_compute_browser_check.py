"""Check Compute in a real browser using simulated account and balance replies."""

import argparse
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from offline_helpers import browser_launch_options, evidence_dir

try:
    from playwright.sync_api import expect, sync_playwright
except ModuleNotFoundError as exc:
    raise SystemExit("Run this check with the checkout's Python test environment (Playwright required).") from exc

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


def check_compute(base, *, installed=None):
    offline = fail_refresh = fail_usage = False
    balances = BALANCES.copy()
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
    loaded = set()
    page_errors = []
    options = browser_launch_options()
    options["args"] = [*options.get("args", []), "--no-proxy-server", "--disable-background-networking"]

    def restrict_to_demo(route):
        request = route.request
        if request.url.startswith(base + "/"):
            if installed is None:
                return route.continue_()
            # The installed page has no server. Serve only the selected files and mock login data.
            path = urlsplit(request.url).path
            if request.method == "GET" and path in installed:
                loaded.add(path)
                return route.fulfill(path=installed[path])
            if request.method == "POST" and path == "/api/auth/login":
                return route.fulfill(json={"data": {"access_token": "mock-local-only"}})
            if request.method == "GET" and path == "/api/gpu/auth/google/config":
                return route.fulfill(json={"data": {"configured": False}})
            if request.method == "GET" and path in {
                "/api/gpu/projects", "/api/gpu/models", "/api/gpu/workflows", "/api/gpu/presets", "/api/gpu/instances",
            }:
                return route.fulfill(json={"data": []})
        external_requests.append(request.url)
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
            route.fulfill(json={"data": {**balances[account], "checked_at": time.time()}})

    def studio_usage(route):
        assert route.request.method == "GET"
        if fail_usage:
            route.fulfill(status=503, json={"error": {"message": "模拟：用量查询失败"}})
        else:
            route.fulfill(json={"data": usage})

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(**options)
        try:
            context = browser.new_context(
                viewport={"width": 390, "height": 844}, service_workers="block", offline=installed is not None,
            )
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
            planner = card.locator("#cu-planner")
            toggle = planner.locator("summary")
            rate = planner.get_by_label("费率（CU/小时）")
            duration = planner.get_by_label("计划时长（分钟）")
            manual = planner.get_by_label("手动余额（CU，可选）")
            quote = planner.get_by_role("status", name="CU 估算结果")
            toggle.click()
            expect(rate).to_have_value("60")
            rate.fill("2.5")
            duration.fill("90")
            expect(quote.get_by_text("3.75 CU", exact=True)).to_be_visible()
            expect(quote.get_by_text("预计剩余")).to_have_count(0)
            manual.fill("5")
            expect(quote.get_by_text("1.25 CU", exact=True)).to_be_visible()
            expect(quote.get_by_text("2 小时", exact=True)).to_be_visible()
            for width in VIEWPORTS:
                page.set_viewport_size({"width": width, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
                assert planner.evaluate("el => el.scrollWidth <= el.clientWidth"), width
            duration.fill("0")
            expect(quote).to_contain_text("正整数分钟数")
            expect(quote).not_to_contain_text("3.75 CU")
            duration.fill("90")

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
            expect(rate).to_have_value("2.5")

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
            toggle.click()
            manual.fill("15")
            expect(quote).to_contain_text("15 分钟")
            picker.select_option("cli-test")
            expect(card.get_by_text("Colab Pro", exact=True)).to_have_count(0)
            toggle.click()
            expect(manual).to_have_value("")
            button.click()
            expect(card.get_by_text("0.00 CU", exact=True)).to_be_visible()
            expect(manual).to_have_count(0)
            expect(quote).to_contain_text("余额不足")
            expect(quote).to_contain_text("0 分钟")

            balances["cli-test"] = {"balance": 95, "plan": "Pro"}
            button.click()
            expect(quote).to_contain_text("1 小时 35 分钟")
            expect(quote).to_contain_text("35.00 CU")
            fail_refresh = True
            button.click()
            expect(card.get_by_role("alert")).to_have_text("模拟：余额查询失败")
            expect(card.get_by_text("95.00 CU", exact=True)).to_have_count(0)
            expect(quote).not_to_contain_text("35.00 CU")
            expect(manual).to_have_value("")
            for width in VIEWPORTS:
                page.set_viewport_size({"width": width, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width

            offline = True
            usage.update(unit_rate=None)
            page.reload()
            compute.click()
            expect(card.get_by_text("离线模式下无法查询余额。")).to_be_visible(timeout=LOGIN_TIMEOUT_MS)
            expect(button).to_have_count(0)
            toggle.click()
            expect(rate).to_have_value("")
            rate.fill("3")
            manual.fill("0.01")
            expect(quote).to_contain_text("不足 1 分钟")
            assert credit_reads == ["web-test", "cli-test", "cli-test", "cli-test"], credit_reads
            assert not external_requests and not page_errors, (external_requests, page_errors)
            if installed is not None:
                assert loaded == set(installed), f"Files not loaded: {set(installed) - loaded}"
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed", nargs="+", type=Path, help="Active web files from the standalone updater")
    args = parser.parse_args()
    if args.installed:
        files = {"/" if path.name == "index.html" else "/assets/" + path.name: path for path in args.installed}
        check_compute("https://studio.invalid", installed=files)
        print("PASS: Installed CU calculator, simulated balances, rolling budgets and layouts verified offline.")
        return
    base = os.environ.get("OFFLINE_BROWSER_BASE", "http://127.0.0.1:18788").rstrip("/")
    if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}", base) or not 1024 <= urlsplit(base).port <= 65535:
        raise SystemExit("OFFLINE_BROWSER_BASE must be the loopback URL for the mock server")
    report = check_compute(base)
    (evidence_dir() / "compute-browser-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("PASS: Compute account selection, balance display, CU planner, budgets, offline mode and layouts")


if __name__ == "__main__":
    main()
