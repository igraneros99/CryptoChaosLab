from .base_page import BasePage


class WalletPage(BasePage):
    def create_account(self, asset: str, balance: str):
        self.page.select_option('[data-testid="create-form"] select[name=asset]', asset)
        self.page.fill('[data-testid="create-form"] input[name=balance]', balance)
        self.page.click('[data-testid="create-form"] button[type=submit]')
        self.page.wait_for_selector('[data-testid="account-card"]', timeout=15000)

    def deposit(self, amount: str):
        card = self.page.get_by_test_id("account-card").first
        card.locator('[data-testid="tx-form"]').first.locator("input.amt").fill(amount)
        card.locator('[data-testid="tx-form"]').first.locator("button").click()
        self.page.wait_for_selector('[data-testid="banner"]', timeout=15000)

    def banner_text(self) -> str:
        return self.page.get_by_test_id("banner").inner_text()

    def account_card_count(self) -> int:
        return self.page.get_by_test_id("account-card").count()
