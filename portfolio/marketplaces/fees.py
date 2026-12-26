"""
marketplaces/fees.py -- the one fee model (R18).

VENDORED from Track2 market/fees.py @ 977c688 (see VENDORED.md), verbatim
except: skinport_high_value_over() reads the stored rates from
core/fx.cross_rates() (Track2: db.cache_get('fx_USD'), the same USD-based
dict), and a 'dmarket' venue (slice 12) whose percentage is the fee DMarket's
own API gives (GET /exchange/v1/customized-fees), passed in as fee_percent:
without it there is no answer. The notes below are Track2's.

"What you'd receive after fees" is worked out here and nowhere else. Every
server calculation calls `proceeds()`, and the web app gets the same model as
data from GET /api/fees (`schedule()`), which one small function in
web/js/01-core.js (`feeProceeds`) applies. tools/check_fees.js runs that
function on this module's own worked examples, so the two cannot drift apart.

Each figure below was read on the provider's own page on the date next to it.
A figure that could not be read there says "unconfirmed" and keeps the value
it had before; the question for owner is in ticket 18's Notes.

Money comes in and goes out in major units (pounds, dollars, euros), and is
worked in whole cents inside, the way the providers work it.
"""
import math
from decimal import Decimal, ROUND_HALF_UP, ROUND_CEILING

CHECKED_ON = '2026-09-30'

# ── Steam Community Market ────────────────────────────────────────────────
# The buyer pays the seller's amount plus two fees, each worked out on the
# seller's amount on its own, rounded down to the cent, and never less than
# one cent: the Steam Transaction Fee (5%, minimum $0.01) and the
# Counter-Strike 2 Fee (10%). A buyer price is turned back into what the
# seller receives by Steam's own search (GetItemPriceFromTotal), copied below
# step for step.
#   Rates:   https://help.steampowered.com/en/faqs/view/61F0-72B7-9A18-C70B
#            ("currently 5% (with a minimum fee of $0.01)"; CS2 fee "10%"),
#            checked 2026-09-30, confirmed.
#   Rounding and the per-fee minimum: Steam's own sell-dialog script,
#            https://community.fastly.steamstatic.com/public/javascript/economy_common.js
#            (CalculateFee, ToValidMarketPrice, GetItemPriceFromTotal),
#            checked 2026-09-30, confirmed.
# Proceeds are Steam Wallet credit: "The funds cannot be withdrawn" (same FAQ).
STEAM_FEE_PCT = 0.05            # Steam Transaction Fee
STEAM_GAME_FEE_PCT = 0.10       # Counter-Strike 2 Fee
STEAM_MIN_FEE_CENTS = 1         # each fee's minimum (wallet_market_minimum)
STEAM_SOURCES = [
    'https://help.steampowered.com/en/faqs/view/61F0-72B7-9A18-C70B',
    'https://community.fastly.steamstatic.com/public/javascript/economy_common.js',
]

# ── Skinport ──────────────────────────────────────────────────────────────
# "The regular sales fee is 8% of the selling price", 6% for high-value
# items, 2% for private sales. "The fee is always rounded up to the nearest
# Eurocent ... the minimum fee for a sale is at least EUR 0.01."
#   https://skinport.com/faq/sales-fee, checked 2026-09-30, confirmed.
# The 6% line: "Items over 1000EUR qualify for a 6% fee."
#   https://skinport.com/blog/lower-fees-for-everybody, checked 2026-09-30,
#   confirmed in euros. The FAQ says the line "depends on your currency";
#   in pounds and dollars it is taken as EUR 1,000 at today's rate
#   (unconfirmed, a question for owner).
# Payouts: "we don't charge any fees for payouts".
#   https://skinport.com/faq/payout-fees, checked 2026-09-30, confirmed.
SKINPORT_FEE_PCT = 8.0
SKINPORT_HIGH_VALUE_FEE_PCT = 6.0
SKINPORT_HIGH_VALUE_OVER_EUR = 1000.0
SKINPORT_PRIVATE_FEE_PCT = 2.0  # private listings; Track2 never prices one
SKINPORT_PAYOUT_FEE_PCT = 0.0
SKINPORT_SOURCES = [
    'https://skinport.com/faq/sales-fee',
    'https://skinport.com/blog/lower-fees-for-everybody',
    'https://skinport.com/faq/payout-fees',
]

# ── CSFloat ───────────────────────────────────────────────────────────────
# "a 2% fee of the total listing price ... rounded up to the next USD-cent
# (for example, a $0.03 item will have a $0.01 fee)." What is left is the
# CSFloat balance ("net to balance").
#   https://csfloat.com/faq#seller/fees, checked 2026-09-30, confirmed.
# Turning the balance into cash: a withdrawal fee of 2.5% below $2,500 of
# lifetime sales (2.0% from $2,500, 1.5% from $10,000, 1.0% from $50,000,
# 0.5% from $100,000), plus "an additional 0.6%-1% conversion fee" on a
# payout not in USD.
#   https://csfloat.com/faq (Withdrawals: "What are the withdraw fees?"),
#   checked 2026-09-30, confirmed.
# Track2 takes the first tier (the owner's lifetime volume isn't known here) and
# the top of the conversion range (a GBP payout), and rounds both up to the
# cent: CSFloat doesn't say how it rounds them. Questions for owner.
CSFLOAT_FEE_PCT = 2.0
CSFLOAT_WITHDRAW_PCT = 2.5
CSFLOAT_WITHDRAW_TIERS = [(0, 2.5), (2500, 2.0), (10000, 1.5), (50000, 1.0), (100000, 0.5)]
CSFLOAT_FX_PCT = 1.0
CSFLOAT_PAYOUT_CURRENCY = 'GBP'     # the owner's bank: a payout not in USD pays the conversion fee
CSFLOAT_SOURCES = ['https://csfloat.com/faq']

# The headline percentage of each fee, which is what Settings' boxes show and
# what a saved browser setting overrides.
DEFAULT_PERCENT = {'steam': 15.0, 'skinport': SKINPORT_FEE_PCT, 'csfloat': CSFLOAT_FEE_PCT}

# The web app's retired fee table (web/js/01-core.js before R18). Kept only so
# a browser's saved settings can be migrated: a saved value equal to its old
# default was never customised, and moves to the new default. The migration
# reads only the three priced venues; a saved fee for any other is dropped.
RETIRED_BROWSER_DEFAULTS = {'csfloat': 2.0, 'steam': 15.0, 'skinport': 12.0}

VENUES = ('steam', 'skinport', 'csfloat')


# ── Money helpers ─────────────────────────────────────────────────────────
def _cents(amount):
    return int(Decimal(str(amount)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) * 100)


def _major(cents):
    return round(cents / 100.0, 2)


def _pct_up(cents, pct):
    """pct% of an amount in cents, rounded up to the next cent."""
    if cents <= 0 or not pct:
        return 0
    return int((Decimal(cents) * Decimal(str(pct)) / 100).to_integral_value(rounding=ROUND_CEILING))


def percent_fee(amount, pct):
    """A plain percentage fee on one sale, rounded up to the cent -- how both
    Skinport and CSFloat round. Used where the percentage is the user's own
    (the disposal dialog), so it is worked the same way as a venue's."""
    if amount is None or amount <= 0:
        return 0.0
    return _major(_pct_up(_cents(amount), pct))


# ── Steam: Steam's own functions, step for step ───────────────────────────
def _steam_valid(n):
    # ToValidMarketPrice with wallet_market_minimum = wallet_currency_increment = 1
    return STEAM_MIN_FEE_CENTS if n <= STEAM_MIN_FEE_CENTS else n


def steam_fee_parts(base_cents, steam_pct=STEAM_FEE_PCT, game_pct=STEAM_GAME_FEE_PCT):
    """(Steam fee, game fee) in cents on a seller's amount: CalculateFee."""
    sf = _steam_valid(math.floor(base_cents * steam_pct)) if steam_pct > 0 else 0
    gf = _steam_valid(math.floor(base_cents * game_pct)) if game_pct > 0 else 0
    return sf, gf


def steam_buyer_pays(base_cents, steam_pct=STEAM_FEE_PCT, game_pct=STEAM_GAME_FEE_PCT):
    """GetTotalWithFees: what the buyer pays for a seller's amount."""
    sf, gf = steam_fee_parts(base_cents, steam_pct, game_pct)
    return _steam_valid(base_cents) + sf + gf


def steam_seller_receives(total_cents, steam_pct=STEAM_FEE_PCT, game_pct=STEAM_GAME_FEE_PCT):
    """GetItemPriceFromTotal: what the seller receives when the buyer pays
    `total_cents`. Its answer is the largest amount whose price with fees
    doesn't pass the buyer's price."""
    guess = math.floor(total_cents / (1.0 + game_pct + steam_pct))
    max_base = total_cents - 2 * STEAM_MIN_FEE_CENTS
    base = _steam_valid(min(guess, max_base))
    for _ in range(3):
        calc = steam_buyer_pays(base, steam_pct, game_pct)
        if calc == total_cents:
            return base
        if calc < total_cents:
            base += 1
        else:
            base -= 1
            break
    return max(STEAM_MIN_FEE_CENTS, base)


def _steam_rates(fee_percent):
    """A saved Steam fee (Settings) is the two fees together. 15 is Steam's
    own rule exactly; anything else keeps the 5% Steam fee and moves the
    rest into the game fee."""
    if fee_percent is None:
        return STEAM_FEE_PCT, STEAM_GAME_FEE_PCT
    total = max(0.0, float(fee_percent)) / 100.0
    steam = min(STEAM_FEE_PCT, total)
    return steam, round(total - steam, 6)


# ── Skinport's 6% line in the price's own currency ────────────────────────
def skinport_high_value_over(currency, rates=None):
    """EUR 1,000 in `currency`, from the stored exchange rates (never a
    network call). None when no rate is stored: then nothing gets the 6%,
    which can only understate what you receive."""
    currency = (currency or 'GBP').upper()
    if currency == 'EUR':
        return SKINPORT_HIGH_VALUE_OVER_EUR
    if rates is None:
        # Track2 read db.cache_get('fx_USD') here; this app keeps its
        # Frankfurter rates in core/fx.py (the same {USD, GBP, EUR} dict).
        try:
            from core import fx
            rates = fx.cross_rates()
        except Exception:
            rates = None
    try:
        eur, cur = float(rates['EUR']), float(rates[currency])
    except (TypeError, KeyError, ValueError):
        return None
    if eur <= 0 or cur <= 0:
        return None
    return round(SKINPORT_HIGH_VALUE_OVER_EUR * cur / eur, 2)


# ── CSFloat: turning a balance into cash ──────────────────────────────────
def _csfloat_payout_cents(balance_cents):
    """(withdrawal fee, conversion fee) in cents on one withdrawal of
    `balance_cents`. The conversion fee follows the PAYOUT's currency (the owner's
    bank), not the currency a figure is shown in."""
    if balance_cents <= 0:
        return 0, 0
    withdraw = _pct_up(balance_cents, CSFLOAT_WITHDRAW_PCT)
    fx = (_pct_up(balance_cents - withdraw, CSFLOAT_FX_PCT)
          if CSFLOAT_PAYOUT_CURRENCY != 'USD' else 0)
    return withdraw, fx


def csfloat_payout(balance):
    """What one withdrawal of a CSFloat `balance` (major units) reaches your
    bank as: {'withdraw', 'fx', 'cash'}.

    Both fees are charged on the amount withdrawn, not on each sale. So a
    total -- Quick Cash Out, the Portfolio hero -- is this function on the
    summed balance, never the sum of each item's own `cash`: that would round
    up once per item, and a 2p sticker's cash rounds to nothing."""
    cents = _cents(balance) if balance else 0
    withdraw, fx = _csfloat_payout_cents(cents)
    return {'withdraw': _major(withdraw), 'fx': _major(fx),
            'cash': _major(max(0, cents - withdraw - fx))}


# ── The one function ──────────────────────────────────────────────────────
def proceeds(venue, price, currency='GBP', fee_percent=None, high_value_over=None):
    """What a seller receives from one sale at `price` on `venue`.

    Returns None for no price, else:
      gross      the price the Marketplace quotes (what the buyer pays)
      fees       [{'name', 'amount'}], each fee taken from the sale
      net        what lands in your account there: Steam Wallet credit, your
                 Skinport balance, or your CSFloat balance ("net to balance")
      cash       what reaches your bank after payout fees; None for Steam,
                 whose credit can't be withdrawn
      is_cash    whether `net` itself can become cash
      pct        the headline percentage used, for labels

    `fee_percent` is a saved Settings override of the headline percentage.
    `high_value_over` is Skinport's 6% line in `currency`; worked out from
    the stored rates when not given, and only looked up for prices that
    could pass it.
    """
    if price is None:
        return None
    try:
        price = float(price)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(price) or price <= 0:
        return None
    cents = _cents(price)
    if cents <= 0:
        return None
    currency = (currency or 'GBP').upper()
    out = {'venue': venue, 'currency': currency, 'gross': _major(cents)}

    if venue == 'steam':
        steam_pct, game_pct = _steam_rates(fee_percent)
        net = steam_seller_receives(cents, steam_pct, game_pct)
        sf, gf = steam_fee_parts(net, steam_pct, game_pct)
        out.update(fees=[{'name': 'Steam Transaction Fee', 'amount': _major(sf)},
                         {'name': 'Counter-Strike 2 Fee', 'amount': _major(gf)}],
                   net=_major(net), cash=None, is_cash=False,
                   pct=round((steam_pct + game_pct) * 100, 4))
        return out

    if venue == 'skinport':
        if fee_percent is not None:
            pct = float(fee_percent)
        else:
            pct = SKINPORT_FEE_PCT
            if price >= 500:        # no supported currency puts EUR 1,000 below 500
                line = (high_value_over if high_value_over is not None
                        else skinport_high_value_over(currency))
                if line is not None and price > line:
                    pct = SKINPORT_HIGH_VALUE_FEE_PCT
        fee = max(1, _pct_up(cents, pct)) if pct > 0 else 0
        net = cents - fee
        out.update(fees=[{'name': 'Skinport sales fee', 'amount': _major(fee)}],
                   net=_major(net), cash=_major(net), is_cash=True, pct=pct)
        return out

    if venue == 'csfloat':
        pct = CSFLOAT_FEE_PCT if fee_percent is None else float(fee_percent)
        fee = _pct_up(cents, pct)
        net = cents - fee
        withdraw, fx = _csfloat_payout_cents(net)
        out.update(fees=[{'name': 'CSFloat sale fee', 'amount': _major(fee)}],
                   payout_fees=[{'name': 'CSFloat withdrawal fee', 'amount': _major(withdraw)},
                                {'name': 'Currency conversion', 'amount': _major(fx)}],
                   net=_major(net), cash=_major(net - withdraw - fx), is_cash=True, pct=pct)
        return out

    if venue in ('dmarket', 'waxpeer'):
        # The fee the marketplace's own API lists (slice 12: DMarket's default
        # fee; slice 9c: Waxpeer's per-account sell_fees); none read = no answer.
        if fee_percent is None:
            return None
        pct = float(fee_percent)
        fee = _pct_up(cents, pct) if pct > 0 else 0
        out.update(fees=[{'name': ('DMarket' if venue == 'dmarket' else 'Waxpeer') + ' fee', 'amount': _major(fee)}],
                   net=_major(cents - fee), cash=None, is_cash=True, pct=fee_percent)
        return out

    return None


def net(venue, price, currency='GBP', fee_percent=None):
    """proceeds()'s `net`, or None."""
    p = proceeds(venue, price, currency, fee_percent)
    return p['net'] if p else None


def cash(venue, price, currency='GBP', fee_percent=None):
    """proceeds()'s `cash` (None for Steam credit), or None."""
    p = proceeds(venue, price, currency, fee_percent)
    return p['cash'] if p else None


# ── What GET /api/fees hands the web app ──────────────────────────────────
def schedule(rates=None):
    """The whole model as data: the rules web/js/01-core.js applies, where
    each figure came from, and the browser-settings defaults."""
    lines = {c: skinport_high_value_over(c, rates) for c in ('GBP', 'USD', 'EUR')}
    return {
        'checked': CHECKED_ON,
        'venues': {
            'steam': {
                'label': 'Steam Community Market', 'rule': 'steam',
                'steam_pct': STEAM_FEE_PCT, 'game_pct': STEAM_GAME_FEE_PCT,
                'min_fee_cents': STEAM_MIN_FEE_CENTS, 'pct': DEFAULT_PERCENT['steam'],
                'is_cash': False, 'sources': STEAM_SOURCES, 'checked': CHECKED_ON,
                'confirmed': True,
                'note': '5% Steam fee + 10% Counter-Strike 2 fee, each on the '
                        "seller's amount, rounded down, at least 1 cent. Paid as "
                        'Steam Wallet credit, which cannot be withdrawn.'},
            'skinport': {
                'label': 'Skinport', 'rule': 'percent', 'pct': SKINPORT_FEE_PCT,
                'high_value_pct': SKINPORT_HIGH_VALUE_FEE_PCT,
                'high_value_over': lines, 'payout_pct': SKINPORT_PAYOUT_FEE_PCT,
                'is_cash': True, 'sources': SKINPORT_SOURCES, 'checked': CHECKED_ON,
                'confirmed': True,
                'note': '8% (6% over EUR 1,000), rounded up to the cent. Free payouts. '
                        'The 6% line in pounds or dollars is EUR 1,000 at today\'s rate '
                        '(unconfirmed).'},
            'csfloat': {
                'label': 'CSFloat', 'rule': 'percent', 'pct': CSFLOAT_FEE_PCT,
                'withdraw_pct': CSFLOAT_WITHDRAW_PCT, 'fx_pct': CSFLOAT_FX_PCT,
                'withdraw_tiers': CSFLOAT_WITHDRAW_TIERS,
                'payout_currency': CSFLOAT_PAYOUT_CURRENCY,
                'is_cash': True, 'sources': CSFLOAT_SOURCES, 'checked': CHECKED_ON,
                'confirmed': True,
                'note': '2% sale fee, rounded up to the cent, leaves your CSFloat '
                        'balance. Cash out: 2.5% withdrawal fee, then 1% currency '
                        'conversion for a pound payout.'},
        },
        'defaults': dict(DEFAULT_PERCENT),
        'retired_browser_defaults': dict(RETIRED_BROWSER_DEFAULTS),
    }
