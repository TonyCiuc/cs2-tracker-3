"""The currencies the app can show prices in (2026-10-08).

Only currencies BOTH sides support: Steam can price an item in it (its
ECurrencyCode, the `currency=` number on priceoverview), and Frankfurter (ECB
reference rates) can convert it, so anything stored in GBP can be shown in it
at that day's rate. Stored money stays in GBP; this is only what you SEE.

    code: (Steam's currency number, symbol, name)
"""

CURRENCIES = {
    'GBP': (2, '£', 'British pound'),
    'EUR': (3, '€', 'Euro'),
    'USD': (1, '$', 'US dollar'),
    'AUD': (21, 'A$', 'Australian dollar'),
    'BRL': (7, 'R$', 'Brazilian real'),
    'CAD': (20, 'C$', 'Canadian dollar'),
    'CHF': (4, 'CHF ', 'Swiss franc'),
    'CNY': (23, '¥', 'Chinese yuan'),
    'HKD': (29, 'HK$', 'Hong Kong dollar'),
    'IDR': (10, 'Rp ', 'Indonesian rupiah'),
    'ILS': (35, '₪', 'Israeli new shekel'),
    'INR': (24, '₹', 'Indian rupee'),
    'JPY': (8, '¥', 'Japanese yen'),
    'KRW': (16, '₩', 'South Korean won'),
    'MXN': (19, 'Mex$', 'Mexican peso'),
    'MYR': (11, 'RM', 'Malaysian ringgit'),
    'NOK': (9, 'kr ', 'Norwegian krone'),
    'NZD': (22, 'NZ$', 'New Zealand dollar'),
    'PHP': (12, '₱', 'Philippine peso'),
    'PLN': (6, 'zł ', 'Polish złoty'),
    'SGD': (13, 'S$', 'Singapore dollar'),
    'THB': (14, '฿', 'Thai baht'),
    'TRY': (17, '₺', 'Turkish lira'),
    'ZAR': (28, 'R ', 'South African rand'),
}

STEAM_CODES = {c: v[0] for c, v in CURRENCIES.items()}
DEFAULT = 'GBP'


def valid(code):
    return str(code or '').upper() in CURRENCIES


def options():
    """For a currency picker: [{code, symbol, name}], GBP, EUR, USD first."""
    return [{'code': c, 'symbol': v[1], 'name': v[2]} for c, v in CURRENCIES.items()]
