"""The main flows, as a person uses them in the browser.

Amounts come from app/testing/personas.py (today's alerts only, so the day of the
month doesn't change them). The same tests run on desktop and phone layouts.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from playwright.sync_api import Page, expect

from app.config import LIMA_TZ


def today_tile(page: Page):
    return page.locator(".tile").filter(has=page.locator(".label", has_text=re.compile(r"^Hoy$")))


def tx_row(page: Page, merchant: str):
    return page.locator(".tx-row").filter(has=page.locator(".tx-name strong", has_text=merchant))


def test_without_session_goes_to_login(page: Page):
    page.goto("/")
    expect(page).to_have_url(re.compile(r"/login$"))
    expect(page.get_by_role("link", name="Entrar con Google")).to_be_visible()
    expect(page.get_by_role("link", name=re.compile("Entrar con Microsoft"))).to_be_visible()


def test_home_shows_today_and_the_unreadable_email(login):
    page = login("ana")
    expect(page.get_by_role("heading", name="Hola, Ana")).to_be_visible()
    expect(today_tile(page)).to_contain_text("S/ 36.50")
    expect(today_tile(page)).to_contain_text("2 movimientos")

    page.get_by_role("link", name=re.compile(r"1 correo\(s\) del banco no se pudieron leer")).click()
    expect(page).to_have_url(re.compile(r"/review$"))
    expect(page.get_by_role("heading", name="Correos que no se pudieron leer")).to_be_visible()


def test_same_alert_in_two_inboxes_is_saved_once(login):
    page = login("ana")
    page.goto("/transactions")
    expect(tx_row(page, "Tambo")).to_have_count(1)
    expect(tx_row(page, "Tambo")).to_contain_text("S/ 4.00")


def test_add_an_expense_by_hand(login):
    page = login("ana")
    page.goto("/transactions/new")
    page.get_by_label("Monto").fill("12.50")
    page.locator(".cat-tile", has_text="Transporte").click()
    page.locator("#merchant").fill("Taxi al trabajo")
    page.get_by_role("button", name="Guardar gasto").click()

    expect(page.get_by_text("Gasto agregado.")).to_be_visible()
    page.goto("/")
    expect(today_tile(page)).to_contain_text("S/ 49.00")  # 36.50 + 12.50
    expect(tx_row(page, "Taxi al trabajo")).to_contain_text("S/ 12.50")


def test_recategorize_and_always_for_that_merchant(login):
    page = login("ana")
    page.goto("/transactions")
    tx_row(page, "Rappi").click()
    page.locator("form[action$='/category']").get_by_role("button", name="Salud y farmacia").click()
    page.get_by_role("button", name="Sí, siempre").click()
    expect(page.get_by_text(re.compile(r"movimiento\(s\) de «Rappi»"))).to_be_visible()


def test_plin_to_own_yape_is_not_spending(login):
    page = login("bruno")
    expect(today_tile(page)).to_contain_text("S/ 59.60")  # 35.70 Wong + 23.90 Plin; the S/ 200 to his Yape doesn't count
    page.goto("/transactions")
    expect(page.get_by_text("1 movimiento no suma al gasto")).to_be_visible()


def test_dollars_are_shown_in_soles_or_waiting_for_a_rate(login):
    page = login("carla")
    expect(today_tile(page)).to_contain_text("S/ 1,449.50")  # 18.00 + 409.00 × 3.500

    page.goto("/transactions")
    amazon = tx_row(page, "Amazon")
    expect(amazon).to_contain_text("S/ 1,431.50")
    expect(amazon).to_contain_text("(US$ 409.00)")

    yesterday = datetime.now(LIMA_TZ) - timedelta(days=1)
    page.goto(f"/transactions?month={yesterday:%Y-%m}")
    netflix = tx_row(page, "Netflix")
    expect(netflix).to_contain_text("US$ 12.00")
    expect(netflix).to_contain_text("sin TC")


def test_a_shared_card_shows_up_for_both_people(login):
    month = (datetime.now(LIMA_TZ) - timedelta(days=3)).strftime("%Y-%m")
    for who in ["bruno", "carla"]:
        page = login(who)
        page.goto(f"/transactions?month={month}")
        expect(tx_row(page, "Cineplanet")).to_have_count(1)
        expect(tx_row(page, "Cineplanet")).to_contain_text("S/ 42.00")


def test_over_budget_message(login):
    page = login("diego")
    expect(page.get_by_text("Te pasaste de tu presupuesto por S/ 130.00.").first).to_be_visible()
    page.goto("/budget")
    expect(page.get_by_text("Te pasaste de tu presupuesto por S/ 130.00.").first).to_be_visible()


def test_expired_inbox_offers_reconnect(login):
    page = login("elena")
    banner = page.locator("a.banner", has_text="elena.antigua@e2e.test")
    expect(banner).to_contain_text("El acceso venció")
    expect(banner).to_contain_text("Reconectar")


def test_onboarding_confirms_a_sample_and_imports(login):
    page = login("elena")
    page.goto("/accounts")
    inbox = page.locator(".account-row", has=page.locator(".email", has_text=re.compile(r"^elena@")))
    inbox.locator("summary").click()  # the bank setup sits in a collapsed block
    inbox.get_by_role("link", name="Elegir bancos").click()
    for bank in ["Interbank", "Plin (Interbank)"]:
        page.locator("label.bank-card", has_text=re.compile(rf"^\s*{re.escape(bank)}")).locator("input").uncheck()
    page.get_by_role("button", name="Buscar correos").click()

    expect(page.get_by_role("heading", name="¿Son estos tus avisos de compra?")).to_be_visible()
    expect(page.locator(".kv").first).to_contain_text("S/ 28.00")  # newest BCP alert: Cineplanet, today
    page.get_by_role("button", name="Guardar e importar").click()
    expect(page.get_by_text("Listo. Estamos importando tus movimientos")).to_be_visible()

    # The import runs in the background: reload until it shows up.
    for _ in range(20):
        if "S/ 28.00" in today_tile(page).inner_text():
            break
        page.wait_for_timeout(500)
        page.goto("/")
    expect(today_tile(page)).to_contain_text("S/ 28.00")


def test_nobody_can_open_someone_elses_movement(login):
    page = login("ana")
    page.goto("/transactions")
    tx_row(page, "Tambo").click()
    tambo_url = page.url

    login("bruno")
    response = page.goto(tambo_url)
    assert response is not None and response.status == 404


def test_look_through_a_mailbox_again(login):
    page = login("ana")
    page.goto("/accounts")
    inbox = page.locator(".account-row", has=page.locator(".email", has_text=re.compile(r"^ana@")))
    inbox.locator("summary").click()
    inbox.get_by_label("Buscar de nuevo en los últimos").select_option("90")
    inbox.get_by_role("button", name="Volver a buscar").click()
    expect(page.get_by_text("Buscando de nuevo en ana@e2e.test, últimos 90 días.")).to_be_visible()
    page.goto("/transactions")
    expect(tx_row(page, "Tambo")).to_have_count(1)  # nothing saved twice
