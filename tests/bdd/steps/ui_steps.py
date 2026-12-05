import pytest
from pytest_bdd import scenarios, given, when, then

from tests.bdd.pages.base_page import BASE_URL
from tests.bdd.pages.login_page import LoginPage
from tests.bdd.pages.wallet_page import WalletPage
from tests.bdd.pages.mission_control_page import MissionControlPage

scenarios("../features/ui_mission_control.feature")


def _reachable():
    import urllib.request
    try:
        with urllib.request.urlopen(f"{BASE_URL}/health/ready", timeout=5) as r:
            return r.status == 200
    except Exception:
        return False


@given("the wallet home page is loaded", target_fixture="home")
def given_wallet_home(page):
    if not _reachable():
        pytest.skip("BASE_URL unreachable")
    return LoginPage.open(page)


@then("the header title is visible")
def then_header(home):
    assert home.is_loaded()


@when("alice switches to her workspace", target_fixture="home")
def when_switch_alice(home):
    home.switch_workspace("alice")
    return home


@when("alice creates a BTC account with balance 0", target_fixture="wallet")
def when_create_alice_account(home):
    wallet = WalletPage(home.page)
    wallet.create_account("BTC", "0")
    return wallet


@then("the account card appears")
def then_card(wallet):
    assert wallet.account_card_count() >= 1


@given("the Mission Control page is loaded", target_fixture="mc")
def given_mission_control(page):
    if not _reachable():
        pytest.skip("BASE_URL unreachable")
    return MissionControlPage(page).load()


@then("the mission feed is visible")
def then_feed(mc):
    assert mc.feed_visible() or mc.mission_control_ok()
