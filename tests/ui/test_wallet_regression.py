import base64
import os
import re

import allure
import pytest
from playwright.sync_api import sync_playwright

BASE_URL = os.getenv("UI_BASE_URL", "http://127.0.0.1:8088")


@pytest.mark.regression
@allure.feature("Wallet UI")
@allure.story("Regression")
def test_full_flow_deposit_withdraw_swap_overdraft():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(BASE_URL, timeout=20000)
        with allure.step("Switch to carol workspace"):
            page.get_by_test_id("owner-btn-carol").click()
            page.locator("h2", has_text="Workspace: carol").wait_for(state="visible", timeout=15000)
        with allure.step("Create two distinct asset accounts"):
            created_ids = []
            prev_short = None
            for _ in range(2):
                page.select_option('[data-testid="create-form"] select[name=asset]', index=0)
                page.fill('[data-testid="create-form"] input[name=balance]', "0")
                page.click('[data-testid="create-form"] button[type=submit]')
                page.locator('[data-testid="banner"]', has_text="Account created:").wait_for(state="visible", timeout=15000)
                if prev_short:
                    page.wait_for_function(
                        f'() => !document.querySelector("[data-testid=banner]").innerText.includes("{prev_short}")',
                        timeout=15000,
                    )
                short_id = page.get_by_test_id("banner").inner_text().split("(")[1].split(")")[0]
                prev_short = short_id
                card = page.locator(f'[data-testid="account-card"][data-account-id^="{short_id}"]')
                created_ids.append(card.get_attribute("data-account-id"))
        src_id, dst_id = created_ids[0], created_ids[1]
        with allure.step("Deposit 1.5 into the first account"):
            src_card = page.locator(f'[data-testid="account-card"][data-account-id="{src_id}"]')
            src_card.locator('[data-testid="tx-form"]').nth(0).locator("input.amt").fill("1.5")
            src_card.locator('[data-testid="tx-form"]').nth(0).locator("button").click()
            page.locator('[data-testid="banner"]', has_text="DEPOSIT settled").wait_for(state="visible", timeout=15000)
        with allure.step("Withdraw 0.5 from the first account"):
            src_card = page.locator(f'[data-testid="account-card"][data-account-id="{src_id}"]')
            src_card.locator('[data-testid="tx-form"]').nth(1).locator("input.amt").fill("0.5")
            src_card.locator('[data-testid="tx-form"]').nth(1).locator("button").click()
            page.locator('[data-testid="banner"]', has_text="WITHDRAWAL settled").wait_for(state="visible", timeout=15000)
        with allure.step("Swap 0.25 between the two accounts"):
            page.select_option('[data-testid="swap-form"] select[name=from_account_id]', src_id)
            page.select_option('[data-testid="swap-form"] select[name=to_account_id]', dst_id)
            page.locator('[data-testid="swap-form"] input.amt').nth(0).fill("0.25")
            page.click('[data-testid="swap-form"] button[type=submit]')
            page.locator('[data-testid="banner"]', has_text=re.compile(r"swap settled", re.IGNORECASE)).wait_for(state="visible", timeout=15000)
        with allure.step("Verify overdraft rejection banner"):
            dst_card = page.locator(f'[data-testid="account-card"][data-account-id="{dst_id}"]')
            wd_form = dst_card.locator('[data-testid="tx-form"]').nth(1)
            wd_form.locator("input.amt").fill("999999999")
            wd_form.locator("button").click()
            page.locator('[data-testid="banner"]', has_text="Overdraft").wait_for(state="visible", timeout=15000)
        with allure.step("Verify journal table shows transactions"):
            assert page.get_by_test_id("journal-table").is_visible()
            assert "SWAP" in page.content() or "WITHDRAWAL" in page.content() or "DEPOSIT" in page.content()
        browser.close()


@pytest.mark.regression
@allure.feature("Wallet UI")
@allure.story("Regression")
def test_haproxy_and_grafana_health():
    import urllib.request
    if ":8088" in BASE_URL:
        with allure.step("Check K8s API readiness on :8088"):
            with urllib.request.urlopen(f"{BASE_URL}/health/ready", timeout=5) as r:
                assert r.status == 200
    else:
        with allure.step("Check HAProxy stats on :8404"):
            req = urllib.request.Request("http://localhost:8404/", headers={
                "Authorization": "Basic " + base64.b64encode(b"admin:admin").decode()})
            with urllib.request.urlopen(req, timeout=5) as r:
                assert r.status == 200
    try:
        with allure.step("Check Grafana on :3000"):
            with urllib.request.urlopen("http://localhost:3000/api/health", timeout=5) as r:
                assert r.status == 200
    except Exception as exc:
        pytest.skip(f"Grafana not reachable: {exc}")
