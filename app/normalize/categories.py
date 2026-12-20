"""Default spending categories (section 9 of CLAUDE.md)."""

FOOD_GROCERIES = "Food & groceries"
RESTAURANTS_DELIVERY = "Restaurants & delivery"
CONVENIENCE_STORES = "Convenience stores"
TRANSPORT = "Transport"
SHOPPING = "Shopping & clothing"
SUBSCRIPTIONS = "Subscriptions"
HEALTH_PHARMACY = "Health & pharmacy"
ENTERTAINMENT = "Entertainment"
BILLS_SERVICES = "Bills & services"
TRANSFERS_TO_PEOPLE = "Transfers to people"
CASH_WITHDRAWALS = "Cash withdrawals"
OTHER = "Other"

# Not spending: money moved between the user's own accounts. Excluded from totals.
OWN_TRANSFERS = "Own account transfers"

DEFAULT_CATEGORIES = [
    FOOD_GROCERIES,
    RESTAURANTS_DELIVERY,
    CONVENIENCE_STORES,
    TRANSPORT,
    SHOPPING,
    SUBSCRIPTIONS,
    HEALTH_PHARMACY,
    ENTERTAINMENT,
    BILLS_SERVICES,
    TRANSFERS_TO_PEOPLE,
    CASH_WITHDRAWALS,
    OTHER,
]
