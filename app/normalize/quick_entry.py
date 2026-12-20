"""Understand one spoken or typed Spanish (Peru) phrase as an expense.

    "Ayer gasté 25 soles en menú, pagué en efectivo"
      -> S/ 25.00, "Menú", Restaurants & delivery, Efectivo, yesterday

Rules only, no network. The form shows the result to the person, who always
reviews it and taps "Guardar gasto"; nothing here saves anything.

How it works: the phrase is folded (lowercase, no accents, same length) and each
kind of piece is found with regexes in a fixed order. A piece that is found is
blanked out of the working text, so later steps can't read the same words twice
(the "15" in "el 15" is a date, not an amount). What is left is the "what".

Never guesses silently: an ambiguous number ("1.234") or two bare numbers give no
amount, and a phrase with several amounts keeps the first and says so in `warnings`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.config import LIMA_TZ
from app.normalize import categories as cat
from app.normalize.dates import MONTHS
from app.normalize.merchants import clean_merchant
from app.normalize.money import CENT, MoneyParseError, parse_number
from app.parsers.base import fold

# Values the form's "¿Cómo pagaste?" chips use (strings.py has the same list; a test checks).
CASH, WALLET, CARD, OTHER_METHOD = "Efectivo", "Yape / Plin", "Tarjeta", "Otro"

EXPENSE, INCOME = "expense", "income"

MULTIPLE_AMOUNTS = "multiple_amounts"  # warning: the phrase has more than one amount; the first is used
BAD_NUMBER = "bad_number"  # warning: a number was there but is ambiguous ("1.234"), so no amount

_GAP = "\x00"  # replaces text that has been understood


@dataclass(frozen=True)
class QuickEntry:
    amount: Decimal | None = None
    currency: str | None = None  # "PEN" / "USD"; None = the phrase didn't say
    merchant: str | None = None
    category: str | None = None  # a default category name, or None when no rule knows it
    method: str | None = None
    kind: str | None = None  # INCOME for "me pagaron 200"; None = not said, keep the form's choice
    when: datetime | None = None  # Lima-aware
    when_has_time: bool = False  # False: only the day was said, the time is a default
    warnings: tuple[str, ...] = field(default=())


# --- number words ---------------------------------------------------------------

_SMALL = {
    "cero": 0, "un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
    "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14,
    "quince": 15, "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20,
    "veintiun": 21, "veintiuno": 21, "veintiuna": 21, "veintidos": 22, "veintitres": 23,
    "veinticuatro": 24, "veinticinco": 25, "veintiseis": 26, "veintisiete": 27, "veintiocho": 28,
    "veintinueve": 29, "treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70,
    "ochenta": 80, "noventa": 90,
    "cien": 100, "ciento": 100, "doscientos": 200, "doscientas": 200, "trescientos": 300,
    "trescientas": 300, "cuatrocientos": 400, "cuatrocientas": 400, "quinientos": 500,
    "quinientas": 500, "seiscientos": 600, "seiscientas": 600, "setecientos": 700, "setecientas": 700,
    "ochocientos": 800, "ochocientas": 800, "novecientos": 900, "novecientas": 900,
}
_NUM_ALT = "|".join(sorted([*_SMALL, "mil"], key=len, reverse=True))
# "veinticinco", "treinta y cinco", "dos mil quinientos"
_WORDS = rf"(?:{_NUM_ALT})(?:\s+(?:y\s+)?(?:{_NUM_ALT}))*"
_HOUR_WORDS = {"una": 1, "un": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
               "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12}
_HOUR_ALT = "|".join(sorted(_HOUR_WORDS, key=len, reverse=True))


def _words_value(text: str) -> int:
    total = cur = 0
    for token in text.split():
        if token == "y":
            continue
        if token == "mil":
            total += (cur or 1) * 1000
            cur = 0
        else:
            cur += _SMALL[token]
    return total + cur


def _number_value(text: str) -> Decimal:
    """'25.50', '2 mil 500' or 'veinte' -> Decimal. Raises MoneyParseError when ambiguous."""
    text = text.strip()
    if text[0].isdigit():
        m = re.fullmatch(r"(\d[\d.,]*)\s+mil(?:\s+(\d{1,3}))?", text)
        if m:
            return parse_number(m.group(1)) * 1000 + Decimal(m.group(2) or 0)
        return parse_number(text)
    return Decimal(_words_value(text))


# --- amounts --------------------------------------------------------------------

# word -> (currency, how many soles/dollars it is). In Peru a "luca" is one sol and a
# "gamba" is a hundred.
_CURRENCY_WORDS = {
    "sol": ("PEN", 1), "soles": ("PEN", 1), "nuevos soles": ("PEN", 1),
    "luca": ("PEN", 1), "lucas": ("PEN", 1), "gamba": ("PEN", 100), "gambas": ("PEN", 100),
    "dolar": ("USD", 1), "dolares": ("USD", 1), "dolares americanos": ("USD", 1), "usd": ("USD", 1),
}
_CUR_ALT = "|".join(sorted((w.replace(" ", r"\s+") for w in _CURRENCY_WORDS), key=len, reverse=True))
_DIGITS = r"\d[\d.,]*(?:\s+mil(?:\s+\d{1,3})?)?"
_CENT_WORDS = r"veinticinco|setenta\s+y\s+cinco|veinte|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa"

# S/ 25.50, S/25, US$ 12, $ 10, usd 10
_SYMBOL_RE = re.compile(r"(?<![a-z])(?P<sym>s/\.?|us\$|usd|\$)\s*(?P<num>\d[\d.,]*)")
# 25 soles, 20 lucas, veinticinco soles, 10 dolares, 25 soles con 50
_WORD_RE = re.compile(
    rf"(?<![\d.,a-z])(?P<num>{_DIGITS}|{_WORDS})\s*(?P<cur>{_CUR_ALT})\b"
    rf"(?:\s+con\s+(?P<cents>\d{{2}}\b|{_CENT_WORDS}\b)(?:\s*(?:centimos|centavos)\b)?)?"
)
# 25 con 50 (soles and cents said without the currency)
_CON_RE = re.compile(r"(?<![\d.,])(?P<num>\d{1,5})\s+con\s+(?P<cents>\d{2})\b(?=\s*(?:centimos|centavos|[,.;])|\s*$)")
_BARE_RE = re.compile(r"(?<![\w/:.,-])\d[\d.,]*(?![\w/:])")
_CURRENCY_ONLY_RE = re.compile(r"\b(?P<usd>dolares|dolar|usd)\b|\b(?P<pen>soles|sol)\b")


def _cents_value(text: str) -> Decimal:
    return Decimal(int(text) if text.isdigit() else _words_value(text)) / 100


def _unit_currency(word: str) -> tuple[str, int]:
    return _CURRENCY_WORDS[re.sub(r"\s+", " ", word)]


# --- clock and calendar ------------------------------------------------------------

_AMPM = r"(?:[ap]\.\s?m\.?|[ap]m)(?![a-z])"
_PART = r"(?:manana|tarde|noche|madrugada)"
_PART_HOURS = {"manana": 9, "tarde": 15, "noche": 20, "madrugada": 2}
_PART_OF_DAY = rf"(?:\s+(?:de|en|por)\s+la\s+(?P<part>{_PART}))?"

_AT_RE = re.compile(  # a las 2, a la una, a las 8:30 pm, a las 2 y media, como a las 8 de la noche
    rf"\b(?:como\s+)?a\s+(?:eso\s+de\s+)?(?:las|la)\s+(?P<h>\d{{1,2}}|{_HOUR_ALT})"
    # minutes: "8:13", "8.13", "8 13", "8 y 13", "ocho y trece"; or "2 y media"
    rf"(?:(?:[:.h]|\s+)(?P<m>\d{{2}})(?!\d)|\s+(?:y|con)\s+(?P<mw>\d{{1,2}}(?!\d)|{_WORDS}))?"
    rf"(?:\s+y\s+(?P<frac>media|cuarto))?(?:\s*(?P<ap>{_AMPM}))?{_PART_OF_DAY}"
)
_CLOCK_RE = re.compile(  # 14:30, 8:15 pm
    rf"(?<![\d.,:/])(?P<h>\d{{1,2}}):(?P<m>\d{{2}})(?!\d)(?:\s*(?P<ap>{_AMPM}))?{_PART_OF_DAY}"
)
_AMPM_RE = re.compile(rf"(?<![\d.,:/])(?P<h>\d{{1,2}})\s*(?P<ap>{_AMPM})")  # 8 pm, 8pm
_HOUR_PART_RE = re.compile(rf"(?<![\d.,:/])(?P<h>\d{{1,2}})\s+(?:de|en|por)\s+la\s+(?P<part>{_PART})\b")
_NOON_RE = re.compile(r"\b(?:al\s+)?(?P<noon>mediodia|medianoche)\b")
_PART_RE = re.compile(rf"\b(?:esta|en\s+la|por\s+la|de\s+la|a\s+la)\s+(?P<part>{_PART})\b")
_LAST_NIGHT_RE = re.compile(r"\banoche\b")
_AGO_TIME_RE = re.compile(rf"\bhace\s+(?P<n>\d{{1,3}}|{_WORDS})\s+(?P<unit>horas?|minutos?|mins?)\b")
_JUST_NOW_RE = re.compile(r"\bhace\s+(?:un\s+rato|poco|un\s+momento|unos\s+minutos)\b|\bahorita\b|\bahora\s+mismo\b")

_WEEKDAYS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
_MONTH_ALT = "|".join(sorted(MONTHS, key=len, reverse=True))

_TODAY_RE = re.compile(r"\bhoy\b")
_YESTERDAY_RE = re.compile(r"\bayer\b")
_BEFORE_YESTERDAY_RE = re.compile(r"\b(?:anteayer|antier|antes\s+de\s+ayer)\b")
_AGO_DAYS_RE = re.compile(rf"\bhace\s+(?P<n>\d{{1,3}}|{_WORDS})\s+(?P<unit>dias?|semanas?)\b")
_AGO_WEEK_RE = re.compile(r"\bhace\s+una\s+semana\b")
_WEEKDAY_RE = re.compile(rf"\b(?:(?:el|este|ese)\s+)?(?P<wd>{'|'.join(_WEEKDAYS)})(?:\s+(?P<past>pasado))?\b")
_DAY_MONTH_RE = re.compile(  # 15 de noviembre, 15 nov, 3 de setiembre de 2026
    rf"\b(?:el\s+)?(?P<d>\d{{1,2}}|primero|{_WORDS})\s+(?:de\s+)?(?P<mon>{_MONTH_ALT})\b\.?(?:\s+(?:de|del)\s+(?P<y>\d{{4}}))?"
)
_NUMERIC_DATE_RE = re.compile(r"(?<![\d.,:/])(?P<d>\d{1,2})[/-](?P<mon>\d{1,2})(?:[/-](?P<y>\d{4}|\d{2}))?(?![\d/:])")
_DAY_OF_MONTH_RE = re.compile(r"\b(?:el\s+)?dia\s+(?P<d>\d{1,2})\b|\bel\s+(?P<d2>\d{1,2})\b(?!\s*(?:/|:))")


# --- payment, filler, categories ----------------------------------------------------

_PAY_PREFIX = (
    r"(?:(?:y\s+)?(?:lo\s+)?(?:pague|pago|pagamos|pagando|pagado|cancele|me\s+cobraron|cobraron)\s+)?"
    r"(?:(?:en|con|por|mediante|usando|via|a\s+traves\s+de)\s+)?(?:(?:mi|mis|la|el|un|una)\s+)?"
)
_METHOD_WORDS = [
    (CASH, r"efectivo|cash"),
    (WALLET, r"yap\w*|plin\w*"),
    (CARD, r"tarjeta(?:\s+de\s+(?:debito|credito))?|debito|credito|visa|mastercard|master\s*card"),
    (OTHER_METHOD, r"transferencia|transferi\w*|deposito|interbancaria|cheque|otro\s+medio"),
]
_METHOD_RE = re.compile(
    rf"{_PAY_PREFIX}\b(?P<m>{'|'.join(f'(?P<k{i}>{words})' for i, (_, words) in enumerate(_METHOD_WORDS))})\b"
)

# "me pagaron 200", "recibí 50": money coming in, not going out
_INCOME_RE = re.compile(
    r"\bme\s+(?:pago|pagaron|depositaron|deposito|yapearon|yapeo|plinearon|transfirieron|transfirio|devolvieron|"
    r"devolvio|abonaron|abono|enviaron|envio|mandaron|mando)\b|\b(?:recibi|recibimos|cobre|cobramos|ingreso|ingresaron)\b"
)

_VERBS = set("""pagaron depositaron deposito recibi recibimos cobre cobramos ingreso ingresaron devolvieron devolvio
    abonaron abono enviaron envio mandaron mando transfirieron transfirio plinearon gaste gasto gastamos gastaron gastar pague pago pagamos pagando pagado pagar compre compro compramos
    comprando consumi consumimos cancele costo cuesta salio cobraron cobro deje dejamos puse di dimos fue fueron fui
    fuimos total""".split())
_FILLER = set("me se nos y e o u que ya pues tambien solo nomas mas no".split())
_PREPS = set("en por de del para a al con hacia".split())
_ARTICLES = set("el la los las un una unos unas mi mis tu su sus ese esa este esta esos esas".split())
_EDGE_PUNCT = " \t\n,.;:!¡¿?()\"'"

# "almorcé 25 soles" has nothing else to say about the what: use the meal itself.
_MEAL_VERBS = {"almorce": "Almuerzo", "almorzamos": "Almuerzo", "cene": "Cena", "cenamos": "Cena",
               "desayune": "Desayuno", "desayunamos": "Desayuno", "lonche": "Lonche"}

# Everyday words people say instead of a store name. The bank-merchant rules
# (merchants.py: Tambo, Rappi, Uber...) are tried first.
_EVERYDAY: list[tuple[str, tuple[str, ...]]] = [
    (cat.RESTAURANTS_DELIVERY, ("menu", "almuerzo", "desayuno", "cena", "comida", "lonche", "cafe", "cafeteria",
        "restaurante", "chifa", "pollo", "pollada", "ceviche", "cevicheria", "hamburguesa", "pizza", "sandwich",
        "helado", "jugo", "delivery", "almorce", "almorzamos", "cene", "cenamos", "desayune", "desayunamos",
        "salchipapa", "anticucho", "chicharron", "broaster")),
    (cat.TRANSPORT, ("taxi", "combi", "bus", "micro", "pasaje", "pasajes", "gasolina", "combustible", "peaje",
        "estacionamiento", "cochera", "mototaxi", "moto", "tren", "colectivo", "pasaje")),
    (cat.CONVENIENCE_STORES, ("bodega", "bodeguita", "minimarket", "kiosko", "kiosco")),
    (cat.FOOD_GROCERIES, ("mercado", "supermercado", "verduras", "frutas", "fruta", "pan", "panaderia", "carne",
        "abarrotes", "huevos", "leche", "menestras", "pescado")),
    (cat.HEALTH_PHARMACY, ("farmacia", "botica", "medicina", "medicinas", "pastillas", "doctor", "consulta",
        "dentista", "clinica", "analisis")),
    (cat.ENTERTAINMENT, ("cine", "entrada", "entradas", "concierto", "videojuego", "videojuegos", "discoteca",
        "apuesta", "cerveza", "cervezas", "chela", "chelas", "trago", "tragos", "karaoke")),
    (cat.SUBSCRIPTIONS, ("suscripcion", "membresia", "hbo", "icloud", "prime")),
    (cat.BILLS_SERVICES, ("luz", "agua", "internet", "recibo", "alquiler", "renta", "telefono", "recarga", "cable",
        "arbitrios", "mantenimiento")),
    (cat.SHOPPING, ("ropa", "zapatillas", "zapatos", "polo", "camisa", "pantalon", "regalo", "libro", "libreria",
        "juguete", "mueble", "celular")),
    (cat.CASH_WITHDRAWALS, ("retiro", "cajero")),
]
_EVERYDAY_RES = [(name, re.compile(rf"\b(?:{'|'.join(words)})(?:e?s)?\b")) for name, words in _EVERYDAY]


def category_for_text(text: str) -> str | None:
    """A default category name for a "what", or None when no rule knows it."""
    folded = fold(text)
    brand = clean_merchant(text).category
    if brand != cat.OTHER:
        return brand
    for name, pattern in _EVERYDAY_RES:
        if pattern.search(folded):
            return name
    return None


# --- the parser -----------------------------------------------------------------------


class _Work:
    """The folded phrase with the pieces already understood blanked out."""

    def __init__(self, original: str):
        self.original = original
        self.chars = list(fold(original))

    @property
    def text(self) -> str:
        return "".join(self.chars)

    def blank(self, start: int, end: int) -> None:
        self.chars[start:end] = _GAP * (end - start)

    def take(self, match: re.Match) -> None:
        self.blank(match.start(), match.end())


def _find_amounts(work: _Work) -> tuple[list[tuple[Decimal, str | None]], list[str]]:
    """Every amount with a currency sign or word, in the order said."""
    found: list[tuple[int, Decimal, str | None]] = []
    problems: list[str] = []
    text = work.text

    def add(pos: int, value, currency, match):
        found.append((pos, value, currency))
        work.take(match)

    for m in _SYMBOL_RE.finditer(text):
        try:
            sym = m.group("sym")
            add(m.start(), parse_number(m.group("num")), "USD" if sym in ("us$", "usd", "$") else "PEN", m)
        except MoneyParseError:
            problems.append("bad_number")
            work.take(m)
    text = work.text
    for m in _WORD_RE.finditer(text):
        currency, unit = _unit_currency(m.group("cur"))
        try:
            value = _number_value(m.group("num")) * unit
        except MoneyParseError:
            problems.append("bad_number")
            work.take(m)
            continue
        if m.group("cents"):
            value += _cents_value(m.group("cents"))
        add(m.start(), value, currency, m)
    text = work.text
    for m in _CON_RE.finditer(text):
        add(m.start(), Decimal(m.group("num")) + _cents_value(m.group("cents")), None, m)
    found.sort(key=lambda item: item[0])
    return [(value, currency) for _, value, currency in found], problems


def _pick_hour(h: int, m: int, ap: str | None, part: str | None, day: date | None, now: datetime) -> tuple[int, int]:
    """Turn what was said ("las 2", "8 de la noche", "8 pm") into a 24-hour time."""
    if ap:
        pm = ap.startswith("p")
        if 1 <= h <= 12:
            return (h % 12) + (12 if pm else 0), m
    elif part and 1 <= h <= 12:
        if part == "manana" or part == "madrugada":
            return h % 12, m
        return (0 if h == 12 and part == "noche" else h % 12 + 12 if h != 12 else 12), m
    if h == 0 or h >= 13 or not 1 <= h <= 12:
        return h % 24, m
    if h == 12:
        return 12, m
    morning, afternoon = h, h + 12
    if day is None or day == now.date():
        past = [c for c in (morning, afternoon) if (c, m) <= (now.hour, now.minute)]
        return (max(past), m) if past else (morning, m)
    return (afternoon if h <= 6 else morning), m


@dataclass
class _Clock:
    hour: int | None = None
    minute: int = 0
    ap: str | None = None
    part: str | None = None
    delta: timedelta | None = None  # "hace 2 horas"


def _find_clock(work: _Work) -> _Clock | None:
    text = work.text
    if m := _AGO_TIME_RE.search(text):
        n = int(_number_value(m.group("n")))
        work.take(m)
        return _Clock(delta=timedelta(hours=n) if m.group("unit").startswith("h") else timedelta(minutes=n))
    if m := _JUST_NOW_RE.search(text):
        work.take(m)
        return _Clock(delta=timedelta(0))
    for regex in (_AT_RE, _CLOCK_RE, _AMPM_RE, _HOUR_PART_RE):
        for m in regex.finditer(text):
            raw_h = m.group("h")
            h = int(raw_h) if raw_h.isdigit() else _HOUR_WORDS[raw_h]
            groups = m.groupdict()
            minute = 0
            if groups.get("m"):
                minute = int(groups["m"])
            elif groups.get("mw"):
                minute = int(_number_value(groups["mw"]))
            if groups.get("frac"):
                minute = 30 if groups["frac"] == "media" else 15
            if h > 24 or minute > 59:
                continue
            work.take(m)
            return _Clock(hour=h, minute=minute, ap=(groups.get("ap") or "")[:1] or None, part=groups.get("part"))
    if m := _NOON_RE.search(text):
        work.take(m)
        return _Clock(hour=12 if m.group("noon") == "mediodia" else 0)
    if m := _PART_RE.search(text):
        work.take(m)
        return _Clock(part=m.group("part"))
    return None


def _nth_back(today: date, day: int, month: int | None, year: int | None) -> date | None:
    """The most recent date with this day (and month / year) that isn't in the future."""
    try:
        if year is not None:
            return date(year, month, day)
        if month is not None:
            d = date(today.year, month, day)
            return d if d <= today else date(today.year - 1, month, day)
        y, mo = today.year, today.month
        for _ in range(3):  # this month, or the last ones, when the day hasn't come yet
            try:
                d = date(y, mo, day)
                if d <= today:
                    return d
            except ValueError:
                pass
            y, mo = (y, mo - 1) if mo > 1 else (y - 1, 12)
    except ValueError:
        return None
    return None


def _drop_weekday(work: _Work) -> None:
    """"el domingo 22 de noviembre": the date says it all, so the weekday isn't part of the what."""
    if m := _WEEKDAY_RE.search(work.text):
        work.take(m)


def _find_day(work: _Work, today: date) -> tuple[date | None, bool]:
    """(day, said_last_night). The day is None when the phrase doesn't say."""
    text = work.text
    if m := _BEFORE_YESTERDAY_RE.search(text):
        work.take(m)
        return today - timedelta(days=2), False
    if m := _YESTERDAY_RE.search(text):
        work.take(m)
        return today - timedelta(days=1), False
    if m := _LAST_NIGHT_RE.search(text):
        work.take(m)
        return today - timedelta(days=1), True
    if m := _TODAY_RE.search(text):
        work.take(m)
        return today, False
    if m := _AGO_WEEK_RE.search(text):
        work.take(m)
        return today - timedelta(days=7), False
    if m := _AGO_DAYS_RE.search(text):
        n = int(_number_value(m.group("n")))
        work.take(m)
        return today - timedelta(days=n * (7 if m.group("unit").startswith("sem") else 1)), False
    for m in _DAY_MONTH_RE.finditer(text):
        raw = m.group("d")
        day = 1 if raw == "primero" else int(_number_value(raw))
        d = _nth_back(today, day, MONTHS[m.group("mon")], int(m.group("y")) if m.group("y") else None)
        if d:
            work.take(m)
            _drop_weekday(work)
            return d, False
    for m in _NUMERIC_DATE_RE.finditer(text):
        year = m.group("y")
        if year and len(year) == 2:
            year = "20" + year
        d = _nth_back(today, int(m.group("d")), int(m.group("mon")), int(year) if year else None)
        if d and int(m.group("mon")) <= 12:
            work.take(m)
            _drop_weekday(work)
            return d, False
    if m := _WEEKDAY_RE.search(text):
        back = (today.weekday() - _WEEKDAYS.index(m.group("wd"))) % 7
        if m.group("past") and back == 0:
            back = 7
        work.take(m)
        return today - timedelta(days=back), False
    for m in _DAY_OF_MONTH_RE.finditer(text):
        d = _nth_back(today, int(m.group("d") or m.group("d2")), None, None)
        if d:
            work.take(m)
            return d, False
    return None, False


def _find_method(work: _Work) -> str | None:
    m = _METHOD_RE.search(work.text)
    if not m:
        return None
    work.take(m)
    for i, (name, _) in enumerate(_METHOD_WORDS):
        if m.group(f"k{i}"):
            return name
    return None


def _build_when(day: date | None, last_night: bool, clock: _Clock | None, now: datetime) -> tuple[datetime | None, bool]:
    if clock and clock.delta is not None:
        return (now - clock.delta).replace(second=0, microsecond=0), True
    if day is None and clock is None:
        return None, False
    explicit_day = day is not None
    if day is None:
        day = now.date()
    time_said = clock is not None or last_night
    if clock and clock.hour is not None:
        hour, minute = _pick_hour(clock.hour, clock.minute, clock.ap, clock.part, day if explicit_day else None, now)
    elif clock and clock.part:
        hour, minute = _PART_HOURS[clock.part], 0
    elif last_night:
        hour, minute = 21, 0
    elif day == now.date():
        hour, minute = now.hour, now.minute
    else:
        hour, minute = 12, 0
    when = datetime(day.year, day.month, day.day, hour, minute, tzinfo=LIMA_TZ)
    if when > now:
        # Said "a las 8 pm" with no day, and it's still morning: that was yesterday.
        # Said "hoy" or just a time of day that hasn't come: it can't be later than now.
        when = when - timedelta(days=1) if not explicit_day and clock and clock.hour is not None else now.replace(second=0, microsecond=0)
    return when, time_said


def _clean_segment(original: str) -> str:
    """One run of leftover words -> the part that names the expense ('en el Tambo' -> 'Tambo')."""
    tokens = [t.strip(_EDGE_PUNCT) for t in original.split()]
    tokens = [t for t in tokens if t]
    folded = [fold(t) for t in tokens]

    def drop_first():
        tokens.pop(0)
        folded.pop(0)

    def is_article() -> bool:
        # "en el Tambo" -> Tambo, but "en El Chinito" keeps its capital-letter article: it's the name.
        return bool(tokens) and folded[0] in _ARTICLES and tokens[0].islower()

    while tokens:
        if folded[0] in _VERBS or folded[0] in _MEAL_VERBS or folded[0] in _FILLER:
            drop_first()
        elif folded[0] in _PREPS:
            drop_first()
        elif is_article():
            drop_first()
        else:
            break
    while tokens and (folded[-1] in _PREPS or folded[-1] in _FILLER or folded[-1] in _ARTICLES or folded[-1] in _VERBS):
        tokens.pop()
        folded.pop()
    return " ".join(tokens)


def _find_merchant(work: _Work) -> str | None:
    pieces, start = [], 0
    text = work.text
    # Walk the original text, cutting at every blanked-out run.
    for run in re.finditer(f"{_GAP}+", text):
        pieces.append(work.original[start:run.start()])
        start = run.end()
    pieces.append(work.original[start:])
    parts = [p for p in (_clean_segment(piece) for piece in pieces) if p]
    if not parts:
        for token in fold(work.original).split():
            word = token.strip(_EDGE_PUNCT)
            if word in _MEAL_VERBS:
                return _MEAL_VERBS[word]
        return None
    name = " ".join(parts)[:100].strip()
    first = name.split()[0]
    return name[:1].upper() + name[1:] if first.islower() else name


def parse_quick_entry(text: str, now: datetime | None = None) -> QuickEntry:
    """Read one phrase. `now` defaults to the current Lima time (tests pass their own)."""
    now = (now or datetime.now(LIMA_TZ)).astimezone(LIMA_TZ)
    text = (text or "")[:300]
    if not text.strip():
        return QuickEntry()
    work = _Work(text)
    warnings: list[str] = []

    amounts, problems = _find_amounts(work)
    clock = _find_clock(work)
    day, last_night = _find_day(work, now.date())

    amount: Decimal | None = None
    currency: str | None = None
    if amounts:
        amount, currency = amounts[0]
        if len(amounts) > 1:
            warnings.append(MULTIPLE_AMOUNTS)
    elif not problems:
        bare = list(_BARE_RE.finditer(work.text))
        if len(bare) == 1:
            work.take(bare[0])
            try:
                amount = parse_number(bare[0].group())
            except MoneyParseError:
                problems.append("bad_number")
    if problems:
        warnings.append(BAD_NUMBER)
    if amount is not None and not (Decimal(0) < amount <= Decimal("9999999")):
        amount = None
    if amount is not None:
        amount = amount.quantize(CENT)

    kind = INCOME if _INCOME_RE.search(work.text) else None
    method = _find_method(work)

    if currency is None:
        if m := _CURRENCY_ONLY_RE.search(work.text):
            currency = "USD" if m.group("usd") else "PEN"
            work.take(m)

    when, has_time = _build_when(day, last_night, clock, now)
    merchant = _find_merchant(work)
    category = (category_for_text(merchant) if merchant else None) or category_for_text(fold(text))
    return QuickEntry(amount=amount, currency=currency, merchant=merchant, category=category,
                      method=method, kind=kind, when=when, when_has_time=has_time, warnings=tuple(warnings))
