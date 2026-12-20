"""The spoken / typed phrase parser (app/normalize/quick_entry.py).

"Now" is Thursday 26 November 2026, 3:30 p. m. in Lima.
"""

from datetime import datetime
from decimal import Decimal

import pytest

from app.config import LIMA_TZ
from app.normalize import categories as cat
from app.normalize.quick_entry import BAD_NUMBER, CARD, CASH, MULTIPLE_AMOUNTS, OTHER_METHOD, WALLET, parse_quick_entry
from app.web.strings import T

NOW = datetime(2026, 11, 26, 15, 30, tzinfo=LIMA_TZ)


def lima(*args) -> datetime:
    return datetime(*args, tzinfo=LIMA_TZ)


def parse(text, now=NOW):
    return parse_quick_entry(text, now)


# --- the example from the brief -----------------------------------------------------


def test_the_example_phrase_fills_everything():
    r = parse("Ayer gasté 25 soles en menú, pagué en efectivo")
    assert r.amount == Decimal("25.00") and r.currency == "PEN"
    assert r.merchant == "Menú" and r.category == cat.RESTAURANTS_DELIVERY
    assert r.method == CASH
    assert r.when == lima(2026, 11, 25, 12, 0) and r.when_has_time is False
    assert r.warnings == ()


def test_empty_phrase_understands_nothing():
    for text in ("", "   ", None):
        r = parse(text)
        assert (r.amount, r.currency, r.merchant, r.category, r.method, r.when) == (None,) * 6


def test_pieces_the_phrase_does_not_say_stay_empty():
    r = parse("taxi")
    assert r.merchant == "Taxi" and r.category == cat.TRANSPORT
    assert r.amount is None and r.method is None and r.when is None and r.currency is None


# --- amounts -----------------------------------------------------------------------


@pytest.mark.parametrize("text, amount, currency", [
    ("gasté 25 soles en pan", "25.00", "PEN"),
    ("gasté 1 sol en pan", "1.00", "PEN"),
    ("gasté un sol en pan", "1.00", "PEN"),
    ("S/ 25.50 en pan", "25.50", "PEN"),
    ("S/25 en pan", "25.00", "PEN"),
    ("S/. 4.00 en pan", "4.00", "PEN"),
    ("pan s/ 1,234.50", "1234.50", "PEN"),
    ("25.50 soles de pan", "25.50", "PEN"),
    ("25,50 soles de pan", "25.50", "PEN"),
    ("veinticinco soles de pan", "25.00", "PEN"),
    ("treinta y cinco soles de pan", "35.00", "PEN"),
    ("ciento veinte soles de pan", "120.00", "PEN"),
    ("dos mil quinientos soles de alquiler", "2500.00", "PEN"),
    ("mil soles de alquiler", "1000.00", "PEN"),
    ("2 mil soles de alquiler", "2000.00", "PEN"),
    ("2 mil 500 soles de alquiler", "2500.00", "PEN"),
    ("20 lucas en el Tambo", "20.00", "PEN"),
    ("veinte lucas en el Tambo", "20.00", "PEN"),
    ("una luca de pan", "1.00", "PEN"),
    ("2 gambas en ropa", "200.00", "PEN"),
    ("10 dólares en Steam", "10.00", "USD"),
    ("10 dolares americanos en Steam", "10.00", "USD"),
    ("diez dólares en Steam", "10.00", "USD"),
    ("US$ 12.00 en Steam", "12.00", "USD"),
    ("$12 en Steam", "12.00", "USD"),
    ("12 USD en Steam", "12.00", "USD"),
    ("25 soles con 50 en pan", "25.50", "PEN"),
    ("25 soles con cincuenta en pan", "25.50", "PEN"),
    ("veinte soles con 50 céntimos de pan", "20.50", "PEN"),
])
def test_amounts_with_a_currency(text, amount, currency):
    r = parse(text)
    assert (r.amount, r.currency) == (Decimal(amount), currency), text


@pytest.mark.parametrize("text, amount", [
    ("gasté 25 en menú", "25.00"),
    ("taxi 15.50", "15.50"),
    ("15 taxi", "15.00"),
    ("pan 4,50", "4.50"),
    ("pan 25 con 50", "25.50"),
])
def test_a_lone_number_is_the_amount_and_leaves_the_currency_open(text, amount):
    r = parse(text)
    assert r.amount == Decimal(amount) and r.currency is None, text


def test_currency_said_apart_from_the_number():
    assert parse("gasté 25 en Steam, fueron dólares").currency == "USD"
    assert parse("gasté 25 en pan, en soles").currency == "PEN"


def test_ambiguous_or_missing_numbers_give_no_amount():
    r = parse("gasté 1.234 en pan")  # 1.234 could be 1,234 or 1.234: never guessed
    assert r.amount is None and BAD_NUMBER in r.warnings
    assert parse("menú 25 mesa 3").amount is None  # two bare numbers: which one?
    assert parse("gasté en pan").amount is None


def test_zero_and_huge_amounts_are_not_accepted():
    assert parse("0 soles de pan").amount is None
    assert parse("99999999 soles de pan").amount is None


def test_several_amounts_use_the_first_and_warn():
    r = parse("10 soles de taxi y 5 soles de propina")
    assert r.amount == Decimal("10.00") and r.warnings == (MULTIPLE_AMOUNTS,)
    assert "5" not in (r.merchant or "")


def test_numbers_of_dates_and_times_are_not_amounts():
    r = parse("el 15 gasté 30 soles en pan a las 2")
    assert r.amount == Decimal("30.00")
    r = parse("pan el 15 a las 8:30 pm")
    assert r.amount is None
    r = parse("pan 12 el 20 de noviembre")
    assert r.amount == Decimal("12.00") and r.when.day == 20


# --- dates and times ----------------------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    ("hoy 5 soles en pan", lima(2026, 11, 26, 15, 30)),
    ("5 soles en pan", None),
    ("ayer 5 soles en pan", lima(2026, 11, 25, 12, 0)),
    ("anteayer 5 soles en pan", lima(2026, 11, 24, 12, 0)),
    ("antes de ayer 5 soles en pan", lima(2026, 11, 24, 12, 0)),
    ("anoche 5 soles en pan", lima(2026, 11, 25, 21, 0)),
    ("hace 3 días 5 soles en pan", lima(2026, 11, 23, 12, 0)),
    ("hace tres dias 5 soles en pan", lima(2026, 11, 23, 12, 0)),
    ("hace una semana 5 soles en pan", lima(2026, 11, 19, 12, 0)),
    ("hace 2 semanas 5 soles en pan", lima(2026, 11, 12, 12, 0)),
    ("el sábado 5 soles en pan", lima(2026, 11, 21, 12, 0)),
    ("el sabado pasado 5 soles en pan", lima(2026, 11, 21, 12, 0)),
    ("el lunes 5 soles en pan", lima(2026, 11, 23, 12, 0)),
    ("el miércoles 5 soles en pan", lima(2026, 11, 25, 12, 0)),
    ("el jueves 5 soles en pan", lima(2026, 11, 26, 15, 30)),  # today is Thursday
    ("el jueves pasado 5 soles en pan", lima(2026, 11, 19, 12, 0)),
    ("el 15 5 soles en pan", lima(2026, 11, 15, 12, 0)),
    ("el 30 5 soles en pan", lima(2026, 10, 30, 12, 0)),  # the 30th hasn't come yet this month
    ("el 31 5 soles en pan", lima(2026, 10, 31, 12, 0)),
    ("día 3 5 soles en pan", lima(2026, 11, 3, 12, 0)),
    ("el 15 de noviembre 5 soles en pan", lima(2026, 11, 15, 12, 0)),
    ("15 de noviembre de 2025 5 soles en pan", lima(2025, 11, 15, 12, 0)),
    ("el 3 de setiembre 5 soles en pan", lima(2026, 9, 3, 12, 0)),
    ("el 3 de septiembre 5 soles en pan", lima(2026, 9, 3, 12, 0)),
    ("5 soles en pan 15 nov", lima(2026, 11, 15, 12, 0)),
    ("el 15 de diciembre 5 soles en pan", lima(2025, 12, 15, 12, 0)),  # not in the future: last year's
    ("5 soles en pan 15/11", lima(2026, 11, 15, 12, 0)),
    ("5 soles en pan 15/11/2026", lima(2026, 11, 15, 12, 0)),
    ("5 soles en pan 15-11-26", lima(2026, 11, 15, 12, 0)),
])
def test_days(text, expected):
    assert parse(text).when == expected, text


@pytest.mark.parametrize("text, expected", [
    ("hoy a las 2 5 soles en pan", lima(2026, 11, 26, 14, 0)),   # 2 p. m. (2 a. m. would also have passed)
    ("hoy a las 8 5 soles en pan", lima(2026, 11, 26, 8, 0)),    # 8 p. m. hasn't come yet
    ("hoy a las 8 de la noche 5 soles en pan", lima(2026, 11, 26, 15, 30)),  # in the future: can't be
    ("ayer a las 8 de la noche 5 soles en pan", lima(2026, 11, 25, 20, 0)),
    ("ayer a las 8 de la mañana 5 soles en pan", lima(2026, 11, 25, 8, 0)),
    ("ayer a las 2 5 soles en pan", lima(2026, 11, 25, 14, 0)),  # 1 to 6 means afternoon
    ("ayer a las 9 5 soles en pan", lima(2026, 11, 25, 9, 0)),   # 7 to 11 means morning
    ("ayer a las 12 5 soles en pan", lima(2026, 11, 25, 12, 0)),
    ("ayer a las 8 pm 5 soles en pan", lima(2026, 11, 25, 20, 0)),
    ("ayer a las 8 p. m. 5 soles en pan", lima(2026, 11, 25, 20, 0)),
    ("ayer a las 8:15 a.m. 5 soles en pan", lima(2026, 11, 25, 8, 15)),
    ("ayer 8pm 5 soles en pan", lima(2026, 11, 25, 20, 0)),
    ("ayer 20:45 5 soles en pan", lima(2026, 11, 25, 20, 45)),
    ("ayer 8:45 pm 5 soles en pan", lima(2026, 11, 25, 20, 45)),
    ("ayer a las 14:30 5 soles en pan", lima(2026, 11, 25, 14, 30)),
    ("ayer a las dos 5 soles en pan", lima(2026, 11, 25, 14, 0)),
    ("ayer a la una 5 soles en pan", lima(2026, 11, 25, 13, 0)),
    ("ayer a las 2 y media 5 soles en pan", lima(2026, 11, 25, 14, 30)),
    ("ayer a las 3 y cuarto 5 soles en pan", lima(2026, 11, 25, 15, 15)),
    ("ayer a eso de las 8 de la noche 5 soles en pan", lima(2026, 11, 25, 20, 0)),
    ("ayer 12 de la noche 5 soles en pan", lima(2026, 11, 25, 0, 0)),
    ("ayer al mediodía 5 soles en pan", lima(2026, 11, 25, 12, 0)),
    ("ayer en la mañana 5 soles en pan", lima(2026, 11, 25, 9, 0)),
    ("ayer por la tarde 5 soles en pan", lima(2026, 11, 25, 15, 0)),
    ("ayer en la noche 5 soles en pan", lima(2026, 11, 25, 20, 0)),
    ("esta mañana 5 soles en pan", lima(2026, 11, 26, 9, 0)),
    ("a las 8 pm 5 soles en pan", lima(2026, 11, 25, 20, 0)),     # no day, and 8 p. m. hasn't come: yesterday
    ("a las 8 am 5 soles en pan", lima(2026, 11, 26, 8, 0)),
    ("hace 2 horas 5 soles en pan", lima(2026, 11, 26, 13, 30)),
    ("hace 20 minutos 5 soles en pan", lima(2026, 11, 26, 15, 10)),
    ("hace un rato 5 soles en pan", lima(2026, 11, 26, 15, 30)),
    ("el sábado a las 3 de la tarde 5 soles en pan", lima(2026, 11, 21, 15, 0)),
])
def test_times(text, expected):
    assert parse(text).when == expected, text


def test_has_time_tells_a_said_time_from_a_default():
    assert parse("ayer 5 soles en pan").when_has_time is False
    assert parse("hoy 5 soles en pan").when_has_time is False
    assert parse("ayer a las 3 5 soles en pan").when_has_time is True
    assert parse("ayer por la noche 5 soles en pan").when_has_time is True
    assert parse("anoche 5 soles en pan").when_has_time is True
    assert parse("hace 2 horas 5 soles en pan").when_has_time is True


def test_the_date_is_never_in_the_future():
    for text in ("hoy a las 11 pm 5 soles en pan", "el 27 5 soles en pan", "el viernes 5 soles en pan",
                 "esta noche 5 soles en pan"):
        when = parse(text).when
        assert when is not None and when <= NOW, text


def test_a_time_just_after_midnight_still_means_today():
    now = lima(2026, 11, 26, 0, 20)
    assert parse("a las 8 pm 5 soles en pan", now).when == lima(2026, 11, 25, 20, 0)
    assert parse("hoy a las 12 5 soles en pan", now).when == now  # noon hasn't come: now
    assert parse("ayer 5 soles en pan", now).when == lima(2026, 11, 25, 12, 0)


# --- payment method -------------------------------------------------------------------


@pytest.mark.parametrize("text, method", [
    ("5 soles en pan, pagué en efectivo", CASH),
    ("5 soles en pan en efectivo", CASH),
    ("5 soles en pan cash", CASH),
    ("5 soles en pan con yape", WALLET),
    ("5 soles en pan por Yape", WALLET),
    ("5 soles en pan, yapeé", WALLET),
    ("5 soles en pan con plin", WALLET),
    ("pagué con tarjeta 5 soles en pan", CARD),
    ("5 soles en pan con mi tarjeta de crédito", CARD),
    ("5 soles en pan con la tarjeta de débito", CARD),
    ("5 soles en pan con visa", CARD),
    ("5 soles en pan con transferencia", OTHER_METHOD),
    ("5 soles en pan, otro medio", OTHER_METHOD),
])
def test_payment_methods(text, method):
    r = parse(text)
    assert r.method == method, text
    assert r.merchant == "Pan", text  # the payment clause isn't part of the what


def test_methods_match_what_the_form_offers():
    assert {CASH, WALLET, CARD, OTHER_METHOD} <= set(T["pay_methods"])


# --- what, and its category ---------------------------------------------------------------


@pytest.mark.parametrize("text, merchant, category", [
    ("gasté 25 soles en menú", "Menú", cat.RESTAURANTS_DELIVERY),
    ("taxi 15 soles", "Taxi", cat.TRANSPORT),
    ("compré pan por 5 soles", "Pan", cat.FOOD_GROCERIES),
    ("20 lucas en el Tambo con yape", "Tambo", cat.CONVENIENCE_STORES),
    ("pagué 12 soles de taxi", "Taxi", cat.TRANSPORT),
    ("gasolina 80 soles", "Gasolina", cat.TRANSPORT),
    ("almuerzo de 18 soles en La Rosa Náutica", "Almuerzo La Rosa Náutica", cat.RESTAURANTS_DELIVERY),
    ("30 soles en Uber", "Uber", cat.TRANSPORT),
    ("30 soles en Rappi", "Rappi", cat.RESTAURANTS_DELIVERY),
    ("15 soles en Netflix", "Netflix", cat.SUBSCRIPTIONS),
    ("40 soles en la farmacia", "Farmacia", cat.HEALTH_PHARMACY),
    ("pagué el recibo de luz 90 soles", "Recibo de luz", cat.BILLS_SERVICES),
    ("12 soles en la bodega", "Bodega", cat.CONVENIENCE_STORES),
    ("cine 25 soles", "Cine", cat.ENTERTAINMENT),
    ("120 soles en zapatillas", "Zapatillas", cat.SHOPPING),
    ("40 soles en Inkafarma", "Inkafarma", cat.HEALTH_PHARMACY),
    ("pasajes 6 soles", "Pasajes", cat.TRANSPORT),
])
def test_what_and_category(text, merchant, category):
    r = parse(text)
    assert (r.merchant, r.category) == (merchant, category), text


def test_a_what_the_rules_dont_know_has_no_category():
    r = parse("gasté 25 soles en La Casa de Doña Pepa")
    assert r.merchant == "La Casa de Doña Pepa" and r.category is None


def test_the_category_can_come_from_words_outside_the_what():
    r = parse("ayer almorcé 25 soles")
    assert r.merchant == "Almuerzo" and r.category == cat.RESTAURANTS_DELIVERY
    r = parse("anoche cenamos 80 soles en La Rosa")
    assert r.merchant == "La Rosa" and r.category == cat.RESTAURANTS_DELIVERY


def test_the_what_keeps_the_casing_typed_and_drops_filler():
    assert parse("gasté 25 soles en El Chinito").merchant == "El Chinito"
    assert parse("Me gasté 25 soles en el Tambo").merchant == "Tambo"
    assert parse("gasté 25 soles en mi bodega favorita").merchant == "Bodega favorita"
    assert parse("Gasté 25 soles.").merchant is None


def test_the_what_is_capped():
    assert len(parse("gasté 5 soles en " + "palabra " * 40).merchant) <= 100


# --- whole sentences, the way people talk --------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    ("Hoy gasté 30 soles en el Tambo y pagué con Yape",
     dict(amount="30.00", merchant="Tambo", method=WALLET, category=cat.CONVENIENCE_STORES)),
    ("Ayer a las 8 de la noche pagué 45 soles de taxi con tarjeta",
     dict(amount="45.00", merchant="Taxi", method=CARD, category=cat.TRANSPORT,
          when=lima(2026, 11, 25, 20, 0))),
    ("el sábado 60 soles en el cine, en efectivo",
     dict(amount="60.00", merchant="Cine", method=CASH, category=cat.ENTERTAINMENT,
          when=lima(2026, 11, 21, 12, 0))),
    ("compré 10 dólares en Steam con tarjeta",
     dict(amount="10.00", currency="USD", merchant="Steam", method=CARD, category=cat.ENTERTAINMENT)),
    ("veinte lucas en menú anoche con efectivo",
     dict(amount="20.00", merchant="Menú", method=CASH, when=lima(2026, 11, 25, 21, 0))),
    ("hace dos días pagué 35 soles con 50 en el mercado",
     dict(amount="35.50", merchant="Mercado", category=cat.FOOD_GROCERIES, when=lima(2026, 11, 24, 12, 0))),
])
def test_whole_sentences(text, expected):
    r = parse(text)
    for key, value in expected.items():
        actual = getattr(r, key)
        assert actual == (Decimal(value) if key == "amount" else value), (text, key, actual)


def test_accents_and_capitals_do_not_matter():
    a = parse("AYER GASTÉ 25 SOLES EN MENÚ, PAGUÉ EN EFECTIVO")
    b = parse("ayer gaste 25 soles en menu, pague en efectivo")
    assert (a.amount, a.method, a.when, a.category) == (b.amount, b.method, b.when, b.category)
    assert b.merchant == "Menu"


def test_the_clock_defaults_to_lima_even_if_now_is_in_another_zone():
    from datetime import timezone

    utc_now = datetime(2026, 11, 26, 20, 30, tzinfo=timezone.utc)  # 3:30 p. m. in Lima
    assert parse("hoy 5 soles en pan", utc_now).when == lima(2026, 11, 26, 15, 30)


def test_never_crashes_on_odd_input():
    for text in ["!!!", "S/", "$", "a las", "hace", "el", "99/99/9999", "0:00", "25:99", "y y y", "S/ 1.2.3",
                 "á" * 400, "\x00 5 soles", "gasté cien mil millones de soles", "el 0", "el 99 de nov"]:
        parse(text)


# --- spoken forms: numbers in words, "ocho y trece", weekday before the date ---------------------


@pytest.mark.parametrize("text, expected", [
    ("el 22 de noviembre a las 8:13", lima(2026, 11, 22, 8, 13)),
    ("el 22 de noviembre a las 8:13 de la noche", lima(2026, 11, 22, 20, 13)),
    ("el 22 de noviembre a las 8 13", lima(2026, 11, 22, 8, 13)),
    ("el 22 de noviembre a las 8 y 13", lima(2026, 11, 22, 8, 13)),
    ("el 22 de noviembre a las ocho y trece de la noche", lima(2026, 11, 22, 20, 13)),
    ("veintidós de noviembre a las ocho y trece", lima(2026, 11, 22, 8, 13)),
    ("primero de noviembre a las 2 y media", lima(2026, 11, 1, 14, 30)),
    ("el domingo 22 de noviembre a las 8:13", lima(2026, 11, 22, 8, 13)),
    ("22 de noviembre del 2026 a las 8:13 pm", lima(2026, 11, 22, 20, 13)),
    ("el 22/11 a las 8:13 pm", lima(2026, 11, 22, 20, 13)),
])
def test_spoken_dates_and_times(text, expected):
    r = parse(text)
    assert r.when == expected, text
    assert r.merchant is None and r.amount is None, text  # nothing of it is left over as the "what"


def test_minutes_said_in_words_do_not_become_the_amount():
    r = parse("gasté 18 soles el 22 de noviembre a las 8 y 13")
    assert r.amount == Decimal("18.00") and r.when == lima(2026, 11, 22, 8, 13)


def test_words_after_an_hour_are_not_minutes():
    r = parse("gasté 20 soles a las 8 tres amigos")
    assert r.when == lima(2026, 11, 26, 8, 0) and r.merchant == "Tres amigos"


# --- money coming in ------------------------------------------------------------------------------


@pytest.mark.parametrize("text, amount, currency", [
    ("me pagaron 200 soles", "200.00", "PEN"),
    ("me depositaron 1,200 soles", "1200.00", "PEN"),
    ("recibí 50 dólares", "50.00", "USD"),
    ("cobré 80 soles el sábado", "80.00", "PEN"),
    ("me yapearon 30 soles", "30.00", "PEN"),
    ("me devolvieron 15 soles", "15.00", "PEN"),
])
def test_income_phrases(text, amount, currency):
    r = parse(text)
    assert (r.kind, r.amount, r.currency) == ("income", Decimal(amount), currency), text


def test_income_keeps_the_rest_and_does_not_make_the_verb_the_what():
    r = parse("me pagaron 200 soles de mi tío con yape")
    assert (r.kind, r.merchant, r.method) == ("income", "Tío", WALLET)
    assert parse("me pagaron 200 soles").merchant is None


def test_expenses_do_not_look_like_income():
    for text in ("gasté 20 soles en pan", "pagué 30 soles de taxi", "me cobraron 15 soles", "pago el recibo de luz 90 soles"):
        assert parse(text).kind is None, text
