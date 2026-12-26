"""
steam/tokens.py -- CS2 Major tournament tokens: what you paid for them (the
Steam store's purchase history) and what you redeemed them for (the GCPD
"Credits Audit" page, one row per item, with its asset id).

VENDORED from Track2 steam_tokens.py @ 977c688 (see VENDORED.md).
Verbatim: TOKEN_LINE_PATTERN, CURRENCY_SYMBOLS, AMOUNT_PATTERN, DATE_PATTERN,
the month tables, _ACCOUNT_TITLE_PATTERN, _extract_display_name, the URLs and
page caps, every parser (_TransactionRowExtractor, _parse_date,
_parse_amount, GAME_GUARD_PATTERN, parse_token_purchases,
_CreditsAuditRowExtractor, _parse_credits_audit_date,
_extract_tournament_from_description, parse_credits_audit,
_credits_audit_continue_token, is_refund, _history_cursor), TOKEN_VALUE_GBP
(100 tokens = £0.75), redemption_cost_gbp and compute_dedup_key.
Rewritten: the fetches go through steam/authfetch.py as (steam, tokens) --
Steam-off, the family wait, the hourly budget, the request log -- and the
sync writes this app's token_purchases / token_redemptions / token_meta
(migration 8). Left behind: the cookie-paste session store (QR is the only
sign-in here), the new_item_queue hand-off and the legacy backfills.

Track2's measured notes, kept: the purchase history is a real
`wallet_history_table` (one <tr> per transaction, a transid in its
onclick); "Load More" POSTs g_historyCursor to AjaxLoadMoreHistory and gets
{html, cursor}; the Credits Audit page is a `generic_kv_table` of six cells
(date, Item ID = a real asset id, description, tokens, action, balance),
paged by g_sGcContinueToken through `?ajax=1&continue_token=` JSON replies;
a refund is a second row for the same asset id with positive tokens.
"""
import hashlib
import json
import re
import time
import urllib.parse
from html.parser import HTMLParser

from core import clock, db
from steam import authfetch

FAMILY = 'tokens'
HISTORY_URL = 'https://store.steampowered.com/account/history/'
SYNC_INTERVAL_SECONDS = 24 * 60 * 60

# Confirmed against a real authenticated fetch (2026-09-09): Steam names the
# token product per-tournament -- "100 Cologne 2026 Tokens", not a fixed
# "Tournament Tokens"/"Major Tokens" string. The literal-name pattern this
# replaced never matched ANY real Major, on any account -- this generic
# "<count> <anything> Tokens" shape is the actual invariant, confirmed
# across 8 real purchases spanning one tournament so far.
# Anchored carefully: the Items cell text is "<game name> <count> <label>
# Tokens" (e.g. "Counter-Strike 2 100 Cologne 2026 Tokens"), and the game
# name itself can end in a digit ("Counter-Strike 2") -- an earlier version
# of this pattern let that trailing "2" match as the quantity, with "100
# Cologne 2026" swallowed whole into the label group. Fixed by requiring
# the quantity be preceded by whitespace/start (not glued to a preceding
# word) and the label start with a letter, never a digit.
TOKEN_LINE_PATTERN = re.compile(r'(?:^|\s)(\d[\d,]*)\s+([A-Za-z][\w \'-]*?)\s+Tokens\b', re.IGNORECASE)
CURRENCY_SYMBOLS = {'£': 'GBP', '$': 'USD', '€': 'EUR'}
AMOUNT_PATTERN = re.compile(r'([£$€])\s?(-?\d[\d,]*\.\d{2})')
DATE_PATTERN = re.compile(r'(\d{1,2})\s+([A-Za-z]+)(?:,?\s+(\d{4}))?')
# Confirmed against a real fetch (2026-09-09): Steam's wht_date cells use
# abbreviated month names ("31 Aug, 2026"), not full names -- keyed by both
# so a full-name variant elsewhere would still resolve.
_MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
                'August', 'September', 'October', 'November', 'December']
_MONTHS = {m.lower(): i for i, m in enumerate(_MONTH_NAMES, start=1)}
_MONTHS.update({m[:3].lower(): i for i, m in enumerate(_MONTH_NAMES, start=1)})

# The purchase-history page's own <title> states the account's real Steam
# persona name (e.g. "reddead00700's Account") -- reused to label each
# connected account by its actual Steam account, per the owner's request,
# rather than asking him to type a label for every one he adds.
_ACCOUNT_TITLE_PATTERN = re.compile(r"<title>\s*(.*?)'s Account\s*</title>", re.IGNORECASE)


def _extract_display_name(html):
    m = _ACCOUNT_TITLE_PATTERN.search(html or '')
    return m.group(1).strip() if m else None


# The purchase-history page shows only the newest rows; "Load More" POSTs the
# page's g_historyCursor to AjaxLoadMoreHistory (Track2, confirmed live 2026-09-18).
HISTORY_MORE_URL = 'https://store.steampowered.com/account/AjaxLoadMoreHistory/'
PURCHASE_HISTORY_MAX_PAGES = 50
_HISTORY_CURSOR_RE = re.compile(r'g_historyCursor\s*=\s*(\{.*?\})\s*;', re.S)

CREDITS_AUDIT_URL = 'https://steamcommunity.com/profiles/{steamid}/gcpd/730?tab=creditsaudit'


# ── pure parsing (no DB/network -- directly unit-testable) ────────────────

# Cell classes worth capturing text from, keyed by the FIRST class token
# (Steam's real markup sometimes trails extra whitespace/stray characters
# after the meaningful class, e.g. `class="wht_items "`) -- confirmed
# against a real authenticated fetch, 2026-09-09.
_INTERESTING_TD_CLASSES = ('wht_date', 'wht_items', 'wht_base_price', 'wht_total')


class _TransactionRowExtractor(HTMLParser):
    """Walks Steam's real `wallet_history_table` structure directly.

    Replaces an earlier port of beta's cheerio-based flat-text-line
    approach, which assumed a transaction's date/description/price all sat
    in one line of text. The real page is a genuine multi-column table --
    <tr><td class="wht_date">...</td><td class="wht_items">...</td>
    <td class="wht_base_price">...</td>...<td class="wht_total">...</td>
    </tr> -- so this walks per-<tr>, capturing each interesting cell's text
    separately and yielding one dict per transaction row. That structural
    mismatch (not just a wrong keyword) is why the previous version never
    matched a single real transaction on first live connect.
    """
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.transactions = []
        self._in_tr = False
        self._cur = {}
        self._td_class = None
        self._buf = []
        # The Items cell's second <div class="wth_payment"> holds the actual
        # purchased description on its own (the first <div> is just the game
        # name, e.g. "Counter-Strike 2") -- captured separately via a depth
        # counter (not a full tag stack: this div is never seen with further
        # nested <div>s in the real page) so the stored description doesn't
        # carry a redundant game-name prefix on every row.
        self._payment_depth = 0
        self._payment_buf = []

    def handle_starttag(self, tag, attrs):
        if tag == 'tr':
            self._in_tr = True
            self._cur = {}
            self._payment_depth = 0
            self._payment_buf = []
            # Each real transaction row carries its own Steam transaction id
            # in its onclick handler (help-wizard link) -- the only genuinely
            # unique-per-purchase value available. Two separate real
            # purchases of the same token bundle on the same day produce an
            # identical date/description/amount otherwise, which would
            # silently collide and drop one under compute_dedup_key()'s
            # ON CONFLICT DO NOTHING if this weren't captured.
            onclick = dict(attrs).get('onclick') or ''
            m = re.search(r'transid=(\d+)', onclick)
            if m:
                self._cur['transid'] = m.group(1)
            return
        if tag == 'td' and self._in_tr:
            classes = (dict(attrs).get('class') or '').split()
            self._td_class = next((c for c in _INTERESTING_TD_CLASSES if c in classes), None)
            self._buf = []
            return
        if not self._td_class:
            return
        if self._payment_depth:
            self._payment_depth += 1
        elif tag == 'div' and 'wth_payment' in (dict(attrs).get('class') or '').split():
            self._payment_depth = 1
        # A new child element (e.g. the Items cell's two <div>s: game name,
        # then the actual purchased description) starting inside a captured
        # cell. Force a separator regardless of whether the source HTML
        # happens to have incidental whitespace between them -- a real
        # fetch (2026-09-09) was pretty-printed and this worked by
        # accident; a minified page (or any future markup change) would
        # otherwise glue adjacent elements' text directly together -- e.g.
        # "Counter-Strike 2" + "100 Cologne 2026 Tokens" silently becoming
        # "...2100...", turning the trailing digit of the game name into
        # part of the token count. Caught by test_steam_tokens.py's
        # synthetic (minified) fixture, not by the one real page sample
        # alone.
        self._buf.append(' ')
        if self._payment_depth:
            self._payment_buf.append(' ')

    def handle_endtag(self, tag):
        if tag == 'div' and self._payment_depth:
            self._payment_depth -= 1
            if self._payment_depth == 0 and self._td_class:
                self._cur['wth_payment'] = re.sub(r'\s+', ' ', ''.join(self._payment_buf)).strip()
            return
        if tag == 'td' and self._in_tr and self._td_class:
            text = re.sub(r'\s+', ' ', ''.join(self._buf)).strip()
            # The Items cell holds two <div>s (game name, then the actual
            # purchased description) -- concatenate rather than overwrite,
            # so both stay searchable under one key.
            prev = self._cur.get(self._td_class, '')
            self._cur[self._td_class] = (prev + ' ' + text).strip() if prev else text
            self._td_class = None
        elif tag == 'tr' and self._in_tr:
            if self._cur:
                self.transactions.append(self._cur)
            self._in_tr = False
            self._cur = {}

    def handle_data(self, data):
        if self._td_class:
            self._buf.append(data)
            if self._payment_depth:
                self._payment_buf.append(data)


def _parse_date(text, fallback_year):
    """`text` is a whole wht_date cell, e.g. '31 Aug, 2026' -- unlike the
    heading this replaced, the real page states a full date on every row,
    not a once-per-group heading, so no cross-row date-carry state is
    needed here."""
    m = DATE_PATTERN.search(text or '')
    if not m:
        return None
    day, month_name, year = m.groups()
    month = _MONTHS.get(month_name.lower())
    if not month:
        return None
    try:
        import datetime as _dt
        y = int(year) if year else fallback_year
        parsed = _dt.datetime(y, month, int(day))
    except ValueError:
        return None
    ts = int(parsed.timestamp())
    # Defensive fallback only -- real rows always carry a year (verified),
    # but guard against a future page variant that omits it the way the
    # date-heading format on other Steam pages does.
    if not year and ts > time.time():
        parsed = parsed.replace(year=parsed.year - 1)
        ts = int(parsed.timestamp())
    return ts


def _parse_amount(text):
    """Returns None (not a fabricated positive) for a negative amount --
    Steam shows a refund as a negative total on the SAME kind of row a
    purchase uses, and blindly abs()-ing it (the original behaviour) would
    silently record a refund as a second real purchase, inflating the
    ledger total. The exact real refund markup hasn't been observed yet
    (no refund exists in the one real page fetched so far), so this
    doesn't commit to one unverified minus-sign position -- a literal '-'
    ANYWHERE in the cell (before the currency symbol, or between it and
    the digits) is treated as a refund signal, since a genuine positive
    price cell never contains one. A real refund is simply excluded rather
    than netted out; see parse_token_purchases()'s docstring."""
    text = text or ''
    m = AMOUNT_PATTERN.search(text)
    if not m:
        return None
    symbol, numeric = m.group(1), m.group(2)
    currency = CURRENCY_SYMBOLS.get(symbol)
    if not currency:
        return None
    try:
        amount = float(numeric.replace(',', ''))
    except ValueError:
        return None
    if amount <= 0 or '-' in text:
        return None
    return {'amount': amount, 'currency': currency}



# The purchase-history page covers the WHOLE Steam account, not just CS2 --
# any other game/DLC that happens to sell something literally named "N ...
# Tokens" would otherwise be misattributed into this CS2-specific ledger.
# Not hit by any real row seen so far, but a real architectural gap the
# original per-tournament-name match alone doesn't close.
GAME_GUARD_PATTERN = re.compile(r'Counter-Strike 2', re.IGNORECASE)


def parse_token_purchases(html):
    """Given raw purchase-history HTML, returns only transaction rows that
    clearly match a CS2 token purchase. Never invents a row: a row missing
    a parseable date or amount, a refund (negative amount), or a token-
    shaped line from a different game is skipped, not guessed."""
    extractor = _TransactionRowExtractor()
    extractor.feed(html)

    results = []
    current_year = time.localtime().tm_year

    for row in extractor.transactions:
        items_text = row.get('wht_items', '')
        if not GAME_GUARD_PATTERN.search(items_text):
            continue
        m = TOKEN_LINE_PATTERN.search(items_text)
        if not m:
            continue
        purchased_at = _parse_date(row.get('wht_date', ''), current_year)
        if purchased_at is None:
            continue
        # wht_total is what actually left the wallet (post-tax/shipping);
        # fall back to wht_base_price only if a row's total cell is empty,
        # which real rows so far never show but a future page variant might.
        amount_text = row.get('wht_total') or row.get('wht_base_price') or ''
        parsed_amount = _parse_amount(amount_text)
        if not parsed_amount:
            continue
        try:
            quantity = int(m.group(1).replace(',', ''))
        except ValueError:
            quantity = None
        # The Items cell's own wth_payment div (e.g. "100 Cologne 2026
        # Tokens") is the real description -- items_text also carries the
        # game-name prefix ("Counter-Strike 2 ..."), which would otherwise
        # show as redundant noise on every single row in the ledger.
        description = row.get('wth_payment') or items_text.strip()
        # TOKEN_LINE_PATTERN's own label group (e.g. "Cologne 2026") --
        # reused rather than re-derived, so this is never out of sync with
        # what actually matched. Feeds Portfolio cross-referencing
        # (2026-09-10, per owner): matching token spend for a tournament
        # against the combined value of holdings whose name mentions that
        # same tournament -- an aggregate sanity comparison, NOT proof any
        # specific holding came from redeeming these specific tokens (see
        # server.py's token_portfolio_comparison()).
        tournament = m.group(2).strip()
        results.append({
            'purchased_at': purchased_at,
            'description': description,
            'quantity': quantity,
            'amount': parsed_amount['amount'],
            'currency': parsed_amount['currency'],
            'transid': row.get('transid'),
            'tournament': tournament,
        })
    return results


# ── Credits Audit (per-item redemption trail, 2026-09-13) ──────────────────
# Steam's GCPD "Credits Audit" page (see CREDITS_AUDIT_URL /
# _fetch_credits_audit_page above) is a DIFFERENT page from the purchase-
# history one parsed above: a plain <table class="generic_kv_table">, six
# <td> per row (Transaction Date, Item ID, Item Description, Tokens, Action,
# Balance), the Item ID cell holding one <a class="csgo_itemidlink"> whose
# text is a bare Steam asset id. Confirmed against a real authenticated
# fetch, 2026-09-13 -- 'Item ID' checked against a live steam_inventory()
# call, still present. The page shows 20 rows and paginates: inline script
# holds g_sGcContinueToken, and GET .../gcpd/730?ajax=1&tab=creditsaudit&
# continue_token=<token>&sessionid=<sessionid> answers JSON {success, html,
# continue_token, continue_text} whose html is another table of the same
# shape, until no continue_token comes back (confirmed live 2026-09-18).
# Amounts can carry thousands separators ("-1,887"), and a refund is a
# second row for the SAME asset id (action 'Refund', tokens positive).
_CREDITS_TABLE_CLASS = 'generic_kv_table'


class _CreditsAuditRowExtractor(HTMLParser):
    """Walks the Credits Audit table directly, the same one-parser-per-real-
    page-shape approach as _TransactionRowExtractor above. Skips the header
    row (built of <th>, not <td>) by clearing _in_tr the moment a <th> is
    seen inside one -- a data row never contains a <th>."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self._in_table = False
        self._table_depth = 0
        self._in_tr = False
        self._in_td = False
        self._cells = []
        self._buf = []

    def handle_starttag(self, tag, attrs):
        if tag == 'table':
            classes = (dict(attrs).get('class') or '').split()
            if _CREDITS_TABLE_CLASS in classes:
                self._in_table = True
                self._table_depth = 1
            elif self._in_table:
                self._table_depth += 1
            return
        if not self._in_table:
            return
        if tag == 'tr':
            self._in_tr = True
            self._cells = []
            return
        if tag == 'th' and self._in_tr:
            self._in_tr = False
            return
        if tag == 'td' and self._in_tr:
            self._in_td = True
            self._buf = []

    def handle_endtag(self, tag):
        if tag == 'table' and self._in_table:
            self._table_depth -= 1
            if self._table_depth <= 0:
                self._in_table = False
            return
        if not self._in_table:
            return
        if tag == 'td' and self._in_td:
            self._cells.append(re.sub(r'\s+', ' ', ''.join(self._buf)).strip())
            self._in_td = False
            return
        if tag == 'tr' and self._in_tr:
            if len(self._cells) == 6:
                self.rows.append(self._cells)
            self._in_tr = False
            self._cells = []

    def handle_data(self, data):
        if self._in_td:
            self._buf.append(data)


def _parse_credits_audit_date(text):
    """'2026-08-12 10:34:35 GMT' -> unix ts. Every real row seen so far is
    GMT (Steam's own account-history pages are UTC-only) -- treated as such
    rather than assuming the viewer's local timezone."""
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2}):(\d{2})', text or '')
    if not m:
        return None
    import datetime as _dt
    try:
        dt = _dt.datetime(*(int(g) for g in m.groups()), tzinfo=_dt.timezone.utc)
    except ValueError:
        return None
    return int(dt.timestamp())


def _extract_tournament_from_description(text):
    """Best-effort tournament name from a redeemed item's own description,
    e.g. 'Sticker | Bymas (Foil, Ranked) | Cologne 2026' -> 'Cologne 2026'.
    Same '<Name> <4-digit year>' shape TOKEN_LINE_PATTERN already relies on
    elsewhere in this file (Cologne 2026, Budapest 2025, Austin 2025,
    Shanghai 2024, Paris 2023, Antwerp 2022 all match it). Returns None
    rather than guessing when the description doesn't end that way."""
    m = re.search(r"\|\s*([A-Za-z][\w'-]*\s(?:19|20)\d{2})\s*$", text or '')
    return m.group(1).strip() if m else None


def parse_credits_audit(html):
    """Given raw Credits Audit HTML, returns a list of dicts: {asset_id,
    transaction_date (unix ts), item_description, tokens (signed int,
    negative for a spend), action, balance_after, tournament}. Never invents
    a row: one missing a parseable date, asset id, or tokens value is
    skipped, not guessed. Works on the first page and on each load-more
    reply's html alike -- both are the same table."""
    extractor = _CreditsAuditRowExtractor()
    extractor.feed(html)
    out = []
    for date_text, item_id_text, desc, tokens_text, action, balance_text in extractor.rows:
        ts = _parse_credits_audit_date(date_text)
        id_m = re.search(r'\d+', item_id_text)
        asset_id = id_m.group(0) if id_m else None
        try:
            tokens = int(tokens_text.replace(',', '').replace('+', ''))
        except (TypeError, ValueError):
            tokens = None
        if ts is None or not asset_id or tokens is None:
            continue
        # Code-review fix (2026-09-13): guarded like the tokens field above
        # -- balance_after is display-only (never shown in the UI, per
        # the owner's own column spec) and must never be allowed to crash the
        # whole sync over one malformed cell (e.g. text producing 2+ minus
        # signs, which int() rejects).
        balance_digits = re.sub(r'[^-\d]', '', balance_text or '')
        try:
            balance_after = int(balance_digits) if balance_digits not in ('', '-') else None
        except ValueError:
            balance_after = None
        out.append({
            'asset_id': asset_id,
            'transaction_date': ts,
            'item_description': desc,
            'tokens': tokens,
            'action': (action or '').strip() or None,
            'balance_after': balance_after,
            'tournament': _extract_tournament_from_description(desc),
        })
    return out


CREDITS_AUDIT_MAX_PAGES = 200          # safety stop; the two real accounts needed 30 and 25
CREDITS_AUDIT_PAGE_PAUSE = 2.0         # seconds between page requests, to be gentle with Steam
_CONTINUE_TOKEN_RE = re.compile(r"g_sGcContinueToken\s*=\s*'(\d+)'")


def _credits_audit_continue_token(html):
    """The first page's continue_token, or None when there is no more history."""
    m = _CONTINUE_TOKEN_RE.search(html or '')
    return m.group(1) if m else None


def is_refund(row):
    """A refund row: Steam gives the tokens back, positive, against the SAME
    asset id as the earlier redemption."""
    return row['tokens'] > 0 or (row.get('action') or '').strip().lower() == 'refund'


# the owner's own stated, fixed conversion rate (2026-09-13): 100 tokens = £0.75.
# The same rate this file's earlier docstring already says was independently
# confirmed "to within a penny" across 8 real token purchases -- not a new
# assumption, just now also used to price what a redemption cost. Applied
# uniformly regardless of tournament, since owner gave it as one fixed rate,
# not a per-tournament one -- deliberately NOT derived from averaging this
# account's own purchase history (an earlier draft of this feature did that;
# owner asked for the flat, exact calculation instead).
TOKEN_VALUE_GBP = 0.0075


def redemption_cost_gbp(tokens):
    """Exact, deterministic real-money cost of spending `tokens` tokens --
    never an estimate. `tokens` may be negative (a spend row's own sign in
    the Credits Audit table); the cost is always the absolute value."""
    try:
        return round(abs(tokens) * TOKEN_VALUE_GBP, 2)
    except TypeError:
        return None


def compute_dedup_key(row, steamid=None):
    # transid (Steam's own per-purchase transaction id, when captured) makes
    # this genuinely unique even when two separate real purchases share an
    # identical date/description/amount -- e.g. buying the same 100-token
    # bundle twice in one day. transid is globally unique across Steam's
    # own id space, so it does not need steamid mixed in even under multi-
    # account support.
    #
    # Falls back to the old date|description|amount|currency shape when
    # transid is unavailable (a row from before this was captured, or a
    # page variant that omits it) -- found by independent review
    # (2026-09-10) to be a real, if currently unlikely, cross-account
    # collision risk once multi-account support existed: two DIFFERENT
    # connected accounts making an identical-looking purchase on the same
    # day would silently collapse to one row via ON CONFLICT DO NOTHING.
    # steamid is mixed into this fallback (never the transid branch, to
    # avoid changing every already-recorded row's key) to close that gap.
    if row.get('transid'):
        raw = f"txn:{row['transid']}"
    else:
        raw = f"{steamid or ''}|{row['purchased_at']}|{row['description']}|{row['amount']}|{row['currency']}"
    return hashlib.sha1(raw.encode('utf-8')).hexdigest()


def _history_cursor(html):
    """The purchase-history page's load-more cursor as a dict, or None when
    there is no more history (the page says `g_historyCursor = null`)."""
    m = _HISTORY_CURSOR_RE.search(html or '')
    if not m:
        return None
    try:
        cursor = json.loads(m.group(1))
    except ValueError:
        return None
    return cursor if isinstance(cursor, dict) and cursor else None


# ── fetching (this app: through steam/authfetch.py) ───────────────────────

def _fetch_history_page(steamid):
    """(ok, html, reason) -- the store cookie: store.steampowered.com's page."""
    ok, body, reason = authfetch.get(steamid, HISTORY_URL, FAMILY, needs='store')
    if not ok:
        return False, None, reason
    return True, body.decode('utf-8', errors='replace'), None


def _fetch_history_more(steamid, cursor):
    """One load-more reply -> (ok, data, reason), data being {html, cursor?}."""
    form = {f'cursor[{k}]': v for k, v in cursor.items()}
    ok, body, reason = authfetch.post(steamid, HISTORY_MORE_URL, form, FAMILY, needs='store', timeout=60)
    if not ok:
        return False, None, reason
    try:
        data = json.loads(body.decode('utf-8', errors='replace'))
    except ValueError:
        return False, None, 'unexpected_reply'
    if not isinstance(data, dict) or 'html' not in data:
        return False, None, 'unexpected_reply'
    return True, data, None


def _fetch_credits_audit_page(steamid):
    ok, body, reason = authfetch.get(steamid, CREDITS_AUDIT_URL.format(steamid=steamid), FAMILY, needs='community')
    if not ok:
        return False, None, reason
    return True, body.decode('utf-8', errors='replace'), None


def _fetch_credits_audit_more(steamid, continue_token):
    from steam import sessions
    session = sessions.load_sessions().get(steamid) or {}
    query = urllib.parse.urlencode({'ajax': 1, 'tab': 'creditsaudit', 'continue_token': continue_token,
                                    'sessionid': session.get('sessionid') or ''})
    url = CREDITS_AUDIT_URL.format(steamid=steamid) + '&' + query
    ok, body, reason = authfetch.get(steamid, url, FAMILY, needs='community')
    if not ok:
        return False, None, reason
    try:
        data = json.loads(body.decode('utf-8', errors='replace'))
    except ValueError:
        return False, None, 'unexpected_reply'
    if not isinstance(data, dict) or not data.get('success'):
        return False, None, 'unexpected_reply'
    return True, data, None


def _pause(seconds):
    time.sleep(seconds)


def read_purchase_history(steamid, first_page_html):
    """Follows the load-more cursor from the first page (Track2's loop)."""
    purchases = list(parse_token_purchases(first_page_html))
    cursor = _history_cursor(first_page_html)
    for _ in range(PURCHASE_HISTORY_MAX_PAGES):
        if not cursor:
            return {'ok': True, 'reason': None, 'purchases': purchases, 'reached_end': True}
        _pause(CREDITS_AUDIT_PAGE_PAUSE)
        ok, data, reason = _fetch_history_more(steamid, cursor)
        if not ok:
            return {'ok': False, 'reason': reason, 'purchases': purchases, 'reached_end': False}
        purchases.extend(parse_token_purchases(data.get('html') or ''))
        cursor = data.get('cursor') if isinstance(data.get('cursor'), dict) else None
    return {'ok': True, 'reason': None, 'purchases': purchases, 'reached_end': False}


def read_credits_audit_history(steamid, known_keys=frozenset(), complete=False):
    """Reads the Credits Audit history, newest first (Track2's loop): once an
    earlier read reached the end, it stops at the first page with nothing new."""
    ok, html, reason = _fetch_credits_audit_page(steamid)
    if not ok:
        return {'ok': False, 'reason': reason, 'rows': [], 'first_page_rows': 0, 'reached_end': False}
    rows = parse_credits_audit(html)
    first_page_rows = len(rows)
    page = rows
    token = _credits_audit_continue_token(html)
    for _ in range(CREDITS_AUDIT_MAX_PAGES):
        if complete and page and all((r['asset_id'], is_refund(r)) in known_keys for r in page):
            return {'ok': True, 'reason': None, 'rows': rows, 'first_page_rows': first_page_rows, 'reached_end': False}
        if not token:
            return {'ok': True, 'reason': None, 'rows': rows, 'first_page_rows': first_page_rows, 'reached_end': True}
        _pause(CREDITS_AUDIT_PAGE_PAUSE)
        ok, data, reason = _fetch_credits_audit_more(steamid, token)
        if not ok:
            return {'ok': False, 'reason': reason, 'rows': rows, 'first_page_rows': first_page_rows, 'reached_end': False}
        page = parse_credits_audit(data.get('html') or '')
        rows.extend(page)
        token = data.get('continue_token')
        if not page:
            return {'ok': True, 'reason': None, 'rows': rows, 'first_page_rows': first_page_rows, 'reached_end': not token}
    return {'ok': True, 'reason': None, 'rows': rows, 'first_page_rows': first_page_rows, 'reached_end': False}


# ── the sync (this app's tables) ─────────────────────────────────────────

def _meta(conn, steamid):
    conn.execute('INSERT OR IGNORE INTO token_meta (steamid) VALUES (?)', (steamid,))
    return dict(conn.execute('SELECT * FROM token_meta WHERE steamid=?', (steamid,)).fetchone())


def _set_meta(conn, steamid, **fields):
    _meta(conn, steamid)
    for k, v in fields.items():
        conn.execute(f'UPDATE token_meta SET {k}=? WHERE steamid=?', (v, steamid))


def sync_purchases(steamid):
    """The token purchases in the store's purchase history. -> {ok, reason, stored}
    Every page is read before anything is written: no write transaction is
    open while a request is out (the request log writes to the same DB)."""
    conn = db.connect()
    try:
        with conn:
            complete = bool(_meta(conn, steamid)['purchases_complete'])
    finally:
        conn.close()
    ok, html, reason = _fetch_history_page(steamid)
    parsed, read_ok, reached_end = [], ok, False
    if ok:
        if complete:
            parsed = parse_token_purchases(html)
        else:
            r = read_purchase_history(steamid, html)
            parsed, read_ok, reached_end, reason = r['purchases'], r['ok'], r['reached_end'], r['reason']
    now = int(clock.now())
    conn = db.connect()
    try:
        if not ok:
            if reason != 'held':
                _set_meta(conn, steamid, purchases_checked_at=now, purchases_error=reason)
            conn.commit()
            return {'ok': False, 'reason': reason, 'stored': 0}
        stored = 0
        for row in parsed:
            cur = conn.execute(
                'INSERT INTO token_purchases (steamid, purchased_at, description, amount, currency, quantity, '
                'tournament, dedup_key, recorded_at) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(dedup_key) DO NOTHING',
                (steamid, row['purchased_at'], row['description'], row['amount'], row['currency'],
                 row.get('quantity'), row.get('tournament'), compute_dedup_key(row, steamid), now))
            stored += cur.rowcount or 0
        _set_meta(conn, steamid, purchases_checked_at=now, display_name=_extract_display_name(html),
                  purchases_error=None if read_ok else reason)
        if read_ok:
            _set_meta(conn, steamid, purchases_success_at=now)
            if reached_end:
                _set_meta(conn, steamid, purchases_complete=1)
        conn.commit()
        return {'ok': read_ok, 'reason': reason, 'stored': stored}
    finally:
        conn.close()


def sync_redemptions(steamid):
    """The Credits Audit trail. -> {ok, reason, stored, refunds}"""
    conn = db.connect()
    try:
        with conn:
            meta = _meta(conn, steamid)
        known = {(r['asset_id'], False) for r in conn.execute(
            'SELECT asset_id FROM token_redemptions WHERE steamid=?', (steamid,))}
        known |= {(r['asset_id'], True) for r in conn.execute(
            'SELECT asset_id FROM token_redemptions WHERE steamid=? AND refunded_tokens IS NOT NULL', (steamid,))}
    finally:
        conn.close()
    result = read_credits_audit_history(steamid, known, bool(meta['redemptions_complete']))
    now = int(clock.now())
    conn = db.connect()
    try:
        if not result['ok'] and not result['rows']:
            if result['reason'] != 'held':
                _set_meta(conn, steamid, redemptions_checked_at=now, redemptions_error=result['reason'])
            conn.commit()
            return {'ok': False, 'reason': result['reason'], 'stored': 0, 'refunds': 0}
        stored = refunds = 0
        for row in [r for r in result['rows'] if not is_refund(r)]:
            cur = conn.execute(
                'INSERT INTO token_redemptions (steamid, asset_id, transaction_date, item_description, tokens, '
                'action, balance_after, tournament, recorded_at) VALUES (?,?,?,?,?,?,?,?,?) '
                'ON CONFLICT(steamid, asset_id) DO NOTHING',
                (steamid, row['asset_id'], row['transaction_date'], row['item_description'], row['tokens'],
                 row.get('action'), row.get('balance_after'), row.get('tournament'), now))
            stored += cur.rowcount or 0
        for row in [r for r in result['rows'] if is_refund(r)]:
            cur = conn.execute('UPDATE token_redemptions SET refunded_at=?, refunded_tokens=? '
                               'WHERE steamid=? AND asset_id=? AND refunded_tokens IS NULL',
                               (row['transaction_date'], row['tokens'], steamid, row['asset_id']))
            refunds += cur.rowcount or 0
        _set_meta(conn, steamid, redemptions_checked_at=now,
                  redemptions_error=None if result['ok'] else result['reason'])
        if result['ok']:
            _set_meta(conn, steamid, redemptions_success_at=now)
            if result['reached_end']:
                _set_meta(conn, steamid, redemptions_complete=1)
        conn.commit()
        return {'ok': result['ok'], 'reason': result['reason'], 'stored': stored, 'refunds': refunds}
    finally:
        conn.close()


def sync_account(steamid):
    return {'steamid': steamid, 'purchases': sync_purchases(steamid), 'redemptions': sync_redemptions(steamid)}


def get_purchases(steamid=None):
    conn = db.connect()
    try:
        q = 'SELECT * FROM token_purchases' + (' WHERE steamid=?' if steamid else '') + ' ORDER BY purchased_at DESC'
        purchases = [dict(r) for r in conn.execute(q, (steamid,) if steamid else ())]
    finally:
        conn.close()
    totals = {}
    for r in purchases:
        totals[r['currency']] = round(totals.get(r['currency'], 0) + r['amount'], 2)
    return {'purchases': purchases, 'totals': totals}


def get_redemptions(steamid=None):
    conn = db.connect()
    try:
        q = 'SELECT * FROM token_redemptions' + (' WHERE steamid=?' if steamid else '') + ' ORDER BY transaction_date DESC'
        return [dict(r) for r in conn.execute(q, (steamid,) if steamid else ())]
    finally:
        conn.close()


def meta(steamid=None):
    conn = db.connect()
    try:
        q = 'SELECT * FROM token_meta' + (' WHERE steamid=?' if steamid else '')
        return {r['steamid']: dict(r) for r in conn.execute(q, (steamid,) if steamid else ())}
    finally:
        conn.close()
