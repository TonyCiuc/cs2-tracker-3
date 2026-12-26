"""core/troubleshoot.py -- the troubleshooting map: what went wrong, in plain
English, and what to do about it. Pure: no DB, no network.

  classify(source, status, ...)  -> a code from CODES
  explain(code, source=..., ...) -> {'code', 'title', 'fix'}
  table()                        -> every symptom, its class and its fix,
                                    for the Fetch status panel

From the research note §3.2. Valve documents none of Steam's community
limits or blocks, so the Steam texts say "wait and see", never "banned".
"""
from core import backoff

LONG_WAIT_S = 3600

# code -> (symptom, title, fix template). Placeholders: {who} (the source's
# name), {until} (a clock time), {name} (an account), {date}, {host}.
CODES = {
    'rate_limited': (
        'A 429, or the inventory\'s bare `null` reply',
        'Rate limited',
        '{who} asked this computer to slow down. Nothing is wrong with your account. Waiting until {until}; '
        'no action needed. If this happens every day, lower "Steam requests per hour" in Settings.'),
    'soft_block': (
        'A Steam wait of an hour or more (Steam-off)',
        'Steam is refusing this network for now',
        'Steam is refusing this network for now. Waits of hours usually end on their own. Don\'t restart '
        'repeatedly, which resets nothing. A VPN or another network is your call.'),
    'session_expired': (
        'A sign-in redirect on a signed-in Steam page',
        'Steam sign-in ended',
        'Your Steam sign-in for {name} ended. Scan the QR again (Settings, Steam accounts).'),
    'token_ageing': (
        'A sign-in that expires within 14 days',
        'Sign-in ageing',
        'Re-scan before {date} to keep history syncing.'),
    'brotli_missing': (
        'Skinport answers 406, or brotli is not installed',
        'Brotli missing',
        'Install brotli: `pip install brotli` (Pi: `sudo apt install python3-brotli`), then restart the app.'),
    'bad_key': (
        'A 401 or 403 from a marketplace',
        'Key rejected',
        '{who} rejected the key. Check that it was copied whole, and that it has read permissions.'),
    'hard_throttle': (
        'A marketplace wait longer than an hour',
        'Paused by the marketplace',
        '{who} paused us until {until}. Nothing to do; it carries on by itself.'),
    'offline': (
        'A DNS or connection error',
        'Offline',
        "Can't reach {host}. Check the internet connection."),
    'server_error': (
        'A 5xx answer',
        'Server trouble',
        '{who} had a problem on its side (HTTP 5xx). It is tried again on the next run.'),
    'http_error': (
        'Any other unexpected answer',
        'Unexpected answer',
        '{who} answered with an error. It is tried again on the next run; if it repeats, check the app is up to date.'),
    'units': (
        "A price list whose prices don't sit with the other marketplaces'",
        'Prices not used',
        "{who}'s prices don't look like the currency its list was taken to be in, next to the other "
        'marketplaces\' prices for the same items, so they are not used. It is checked again on the next read.'),
    'no_fx': (
        'An exchange-rate failure',
        'No exchange rate',
        'Non-GBP purchases will be costed when exchange rates are back.'),
}

HOSTS = {'steam': 'Steam (steamcommunity.com)', 'skinport': 'api.skinport.com',
         'frankfurter': 'api.frankfurter.dev'}


def classify(source, status=None, *, soft_limited=False, wait_s=None, login_redirect=False):
    """The class of one failed request."""
    status = int(status or 0)
    if login_redirect:
        return 'session_expired'
    if status == 0:
        return 'offline'
    if status == 429 or soft_limited:
        if wait_s is not None and wait_s >= LONG_WAIT_S:
            return 'soft_block' if source == 'steam' else 'hard_throttle'
        return 'rate_limited'
    if status == 406:
        return 'brotli_missing'
    if status in (401, 403) and source != 'steam':
        return 'bad_key'
    if 500 <= status < 600:
        return 'server_error'
    return 'http_error'


def explain(code, *, source='steam', until=None, name=None, date=None, host=None):
    symptom, title, fix = CODES.get(code, CODES['http_error'])
    who = backoff.source_name(source)
    fix = fix.format(who=who, until=backoff.clock_time(until) if until else 'the wait ends',
                     name=name or 'this account', date=date or 'the expiry date',
                     host=host or HOSTS.get(source, who))
    return {'code': code, 'title': title, 'fix': fix}


def table():
    return [{'code': c, 'symptom': s, 'title': t, 'fix': explain(c, source='steam' if c in (
        'rate_limited', 'soft_block', 'session_expired', 'token_ageing', 'no_fx') else 'skinport')['fix']}
        for c, (s, t, _) in CODES.items()]
