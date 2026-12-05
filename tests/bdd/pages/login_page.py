from .base_page import BasePage, BASE_URL


class LoginPage(BasePage):
    def load_home(self):
        self.page.goto(BASE_URL, timeout=30000)
        return self

    def is_loaded(self) -> bool:
        return self.page.get_by_test_id("header-title").is_visible()

    def switch_workspace(self, owner: str):
        self.page.get_by_test_id(f"owner-btn-{owner}").click()
        self.page.wait_for_selector('[data-testid="workspace"]', timeout=15000)
        return self
