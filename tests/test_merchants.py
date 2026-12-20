import pytest

from app.normalize.merchants import clean_merchant


@pytest.mark.parametrize(
    "raw, merchant, processor, category",
    [
        ("IZI*TAMBO DELCA*0010392", "Tambo", "Izipay", "Convenience stores"),
        ("NIUBIZ*RAPPI PERU", "Rappi", "Niubiz", "Restaurants & delivery"),
        ("MP*PEDIDOSYA", "PedidosYa", "Mercado Pago", "Restaurants & delivery"),
        ("UBER *EATS PENDING", "Uber Eats", None, "Restaurants & delivery"),
        ("UBER *TRIP HELP.UBER.COM", "Uber", None, "Transport"),
        ("NETFLIX.COM", "Netflix", None, "Subscriptions"),
        ("PLAZA VEA SAN ISIDRO", "Plaza Vea", None, "Food & groceries"),
        ("INKAFARMA 1234567", "Inkafarma", None, "Health & pharmacy"),
        ("CULQI*BODEGA DON PEPE 000123", "Bodega Don Pepe", "Culqi", "Other"),
        ("SB118 - WONG SAN MIGUEL", "Wong", None, "Food & groceries"),
        ("798 MASS EJERCITO9 MA M", "Mass", None, "Food & groceries"),
        ("MFA465 ROCCA DE VERGALL", "Rocca De Vergall", None, "Other"),
        ("CRISOL _ PLAZA LIMA NOR", "Crisol", None, "Shopping & clothing"),
        ("DLC*RAPPI PERU", "Rappi", "dLocal", "Restaurants & delivery"),
        ("Okt*Betano PE", "Betano", None, "Entertainment"),
        ("Steamgames", "Steam", None, "Entertainment"),
        ("PANADERIA AYACUCHO", "Panaderia Ayacucho", None, "Food & groceries"),
        ("MEDITERRANEO", "Mediterraneo", None, "Restaurants & delivery"),
        ("7-ELEVEN MIRAFLORES", "7-Eleven Miraflores", None, "Other"),
    ],
)
def test_clean_merchant(raw, merchant, processor, category):
    result = clean_merchant(raw)
    assert result.merchant == merchant
    assert result.payment_processor == processor
    assert result.category == category
