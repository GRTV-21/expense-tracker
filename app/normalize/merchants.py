"""Turn raw merchant strings like "IZI*TAMBO DELCA*0010392" into "Tambo".

Phase 0 uses only the built-in rules below. Phase 1 adds the user's MerchantRule
table, which is checked first.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.normalize import categories as cat
from app.parsers.base import fold

# Prefix before "*" -> payment processor name.
PROCESSORS = {
    "IZI": "Izipay",
    "NIUBIZ": "Niubiz",
    "VISANET": "Niubiz",
    "CULQI": "Culqi",
    "MP": "Mercado Pago",
    "MERPAGO": "Mercado Pago",
    "PAYU": "PayU",
    "DLC": "dLocal",
    "PAYPAL": "PayPal",
}

# (keyword as a whole word, clean name, category). First match wins, so put the
# more specific keyword first (UBER EATS before UBER).
BRANDS: list[tuple[str, str, str]] = [
    ("TAMBO", "Tambo", cat.CONVENIENCE_STORES),
    ("OXXO", "Oxxo", cat.CONVENIENCE_STORES),
    ("LISTO", "Listo", cat.CONVENIENCE_STORES),
    ("REPSOL", "Repsol", cat.TRANSPORT),
    ("PRIMAX", "Primax", cat.TRANSPORT),
    ("RAPPI", "Rappi", cat.RESTAURANTS_DELIVERY),
    ("PEDIDOSYA", "PedidosYa", cat.RESTAURANTS_DELIVERY),
    ("UBER EATS", "Uber Eats", cat.RESTAURANTS_DELIVERY),
    ("UBER", "Uber", cat.TRANSPORT),
    ("CABIFY", "Cabify", cat.TRANSPORT),
    ("DIDI", "DiDi", cat.TRANSPORT),
    ("INDRIVE", "inDrive", cat.TRANSPORT),
    ("NETFLIX", "Netflix", cat.SUBSCRIPTIONS),
    ("SPOTIFY", "Spotify", cat.SUBSCRIPTIONS),
    ("DISNEY", "Disney+", cat.SUBSCRIPTIONS),
    ("YOUTUBE", "YouTube", cat.SUBSCRIPTIONS),
    ("WONG", "Wong", cat.FOOD_GROCERIES),
    ("PLAZA VEA", "Plaza Vea", cat.FOOD_GROCERIES),
    ("PLAZAVEA", "Plaza Vea", cat.FOOD_GROCERIES),
    ("TOTTUS", "Tottus", cat.FOOD_GROCERIES),
    ("METRO", "Metro", cat.FOOD_GROCERIES),
    ("VIVANDA", "Vivanda", cat.FOOD_GROCERIES),
    ("MAKRO", "Makro", cat.FOOD_GROCERIES),
    ("INKAFARMA", "Inkafarma", cat.HEALTH_PHARMACY),
    ("MIFARMA", "Mifarma", cat.HEALTH_PHARMACY),
    ("SAGA FALABELLA", "Saga Falabella", cat.SHOPPING),
    ("RIPLEY", "Ripley", cat.SHOPPING),
    ("CINEPLANET", "Cineplanet", cat.ENTERTAINMENT),
    ("CINEMARK", "Cinemark", cat.ENTERTAINMENT),
    ("MASS", "Mass", cat.FOOD_GROCERIES),
    ("HAVANNA", "Havanna", cat.RESTAURANTS_DELIVERY),
    ("PUKU PUKU", "Puku Puku", cat.RESTAURANTS_DELIVERY),
    ("BARLETTO", "Barletto", cat.RESTAURANTS_DELIVERY),
    ("MEDITERRANEO", "Mediterraneo", cat.RESTAURANTS_DELIVERY),  # confirmed by the owner
    ("CRISOL", "Crisol", cat.SHOPPING),
    ("STEAMGAMES", "Steam", cat.ENTERTAINMENT),
    ("STEAM", "Steam", cat.ENTERTAINMENT),
    ("EPIC GAMES", "Epic Games", cat.ENTERTAINMENT),
    ("NINTENDO", "Nintendo", cat.ENTERTAINMENT),
    ("BETANO", "Betano", cat.ENTERTAINMENT),
]

# Generic words: keep the cleaned merchant name, only set the category.
CATEGORY_KEYWORDS: list[tuple[str, str]] = [
    ("PANADERIA", cat.FOOD_GROCERIES),
    ("POLLERIA", cat.RESTAURANTS_DELIVERY),
    ("CEVICHERIA", cat.RESTAURANTS_DELIVERY),
    ("CHIFA", cat.RESTAURANTS_DELIVERY),
    ("PIZZERIA", cat.RESTAURANTS_DELIVERY),
    ("RESTAURANTE", cat.RESTAURANTS_DELIVERY),
    ("RESTAURANT", cat.RESTAURANTS_DELIVERY),
    ("BOTICA", cat.HEALTH_PHARMACY),
    ("FARMACIA", cat.HEALTH_PHARMACY),
]


@dataclass(frozen=True)
class MerchantInfo:
    merchant: str
    payment_processor: str | None
    category: str


def _split_processor(raw: str) -> tuple[str, str | None]:
    head, sep, rest = raw.partition("*")
    if sep and head.strip().upper() in PROCESSORS:
        return rest, PROCESSORS[head.strip().upper()]
    return raw, None


# Leading store code before the name: "SB118 - WONG SAN MIGUEL", "MFA465 ROCCA", "798 MASS".
_LEADING_CODE_RE = re.compile(r"^[A-Za-z]*\d[A-Za-z0-9]*\s*-?\s+(?=\S)")


def _strip_codes(name: str) -> str:
    name = re.sub(r"\*\s*\d+", " ", name)  # *0010392
    name = re.sub(r"\b\d{4,}\b", " ", name)  # long digit runs (store/terminal IDs)
    name = name.replace("*", " ").replace("_", " ")
    name = _LEADING_CODE_RE.sub("", name.strip())
    return re.sub(r"\s+", " ", name).strip()


def _has_word(keyword: str, text: str) -> bool:
    return re.search(rf"\b{re.escape(keyword)}\b", text) is not None


def clean_merchant(raw: str) -> MerchantInfo:
    rest, processor = _split_processor(raw.strip())
    cleaned = _strip_codes(rest)
    upper = fold(cleaned).upper()
    for keyword, name, category in BRANDS:
        if _has_word(keyword, upper):
            return MerchantInfo(name, processor, category)
    name = cleaned.title() or raw.strip()
    for keyword, category in CATEGORY_KEYWORDS:
        if _has_word(keyword, upper):
            return MerchantInfo(name, processor, category)
    return MerchantInfo(name, processor, cat.OTHER)
