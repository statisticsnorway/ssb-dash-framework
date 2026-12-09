from playwright.sync_api import Page
from playwright.sync_api import expect

from e2e.harness import Ctx


def customize(page: Page, ctx: Ctx) -> None:
    page.get_by_role("button", name="Vis variabler").click()
    expect(page.locator("#var-periode")).to_have_value("2026-06")
    expect(page.locator("#var-ident")).to_have_value("12222222")
    page.keyboard.press("Escape")
    expect(page.locator(".offcanvas.show")).to_have_count(0)

    expect(page.get_by_text("Turnover and employees in 2026-06")).to_be_visible()
    expect(page.get_by_text("Turnover for 12222222")).to_be_visible()
    expect(page.get_by_role("columnheader", name="antallAnsatte")).to_be_visible()

    page.get_by_role("button", name="More figures").click()
    expect(page.get_by_text("Turnover in 2026-06")).to_be_visible()
