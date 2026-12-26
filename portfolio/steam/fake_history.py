"""steam/fake_history.py -- a fake Steam Market history, paged as Steam pages
`market/myhistory/?norender=1&count=&start=` (newest first, by offset).

The reply shape follows Track2's measured notes (steam/market_account.py's
docstring): {success, pagesize, total_count, start, assets, events,
purchases, listings}; event_type 3 = sold, 4 = bought; a purchase's
`asset.id` is the market context's ("16"), its `new_id` the inventory one;
amounts in minor units, currencyid 2000 + Steam's currency number. Every id,
name, time and amount here is invented.

Used by the tests and by steam/fake.py (TRACK2P_FAKE_STEAM=1).
"""
import copy

EVENT_TYPE = {'sale': 3, 'purchase': 4, 'listed': 1, 'cancelled': 2}
KINDS = ('purchase', 'sale', 'sale', 'listed', 'cancelled')
BASE_TS = 1_700_000_000
GBP, USD = '2002', '2001'


def built(n, steamid, kind=None, name=None, new_id=None, paid=None, currencyid=GBP, failed=False, ts=None):
    """Event number n: (event, purchase or None, asset or None)."""
    kind = kind or KINDS[n % len(KINDS)]
    lid, pid = str(600000000000000000 + 2 * n), str(600000000000000001 + 2 * n)
    ts = ts or BASE_TS + 3600 * n
    event = {'listingid': lid, 'purchaseid': pid, 'event_type': EVENT_TYPE[kind], 'time_event': ts,
             'time_event_fraction': 1000 * n, 'steamid_actor': steamid, 'date_event': 'fake'}
    if kind not in ('sale', 'purchase'):
        event.pop('purchaseid')
        return event, None, None
    aid = str(70000000000 + n)
    name = name or f'Sticker | Fake {n}'
    buyer = steamid if kind == 'purchase' else '76561190000009999'
    purchase = {'listingid': lid, 'purchaseid': pid, 'time_sold': ts, 'steamid_purchaser': buyer,
                'needs_rollback': 0, 'failed': 1 if failed else 0,
                'asset': {'currency': 0, 'appid': 730, 'contextid': '16', 'id': aid, 'classid': '9000',
                          'instanceid': '0', 'amount': '1', 'status': 2,
                          'new_id': new_id or str(80000000000 + n), 'new_contextid': '2'},
                'paid_amount': paid if paid is not None else 100 + n, 'paid_fee': 15,
                'currencyid': currencyid, 'steam_fee': 5, 'publisher_fee': 10,
                'received_amount': (paid if paid is not None else 100 + n) - 15,
                'received_currencyid': currencyid}
    asset = {'currency': 0, 'appid': 730, 'contextid': '2', 'id': aid, 'classid': '9000', 'instanceid': '0',
             'amount': '0', 'status': 4, 'name': name, 'market_name': name, 'market_hash_name': name}
    return event, purchase, asset


class History:
    """events oldest-first; new events go on the end."""

    def __init__(self, steamid, n=0, special=None):
        self.steamid = steamid
        self.events = []
        self.next = 0
        for item in special or []:                  # the oldest events
            self.events.append(built(self.next, steamid, **item))
            self.next += 1
        self.add(n)
        self.asked = []

    def add(self, k=1, **kw):
        for _ in range(k):
            self.events.append(built(self.next, self.steamid, **kw))
            self.next += 1

    def insert(self, pos):
        self.events.insert(pos, built(self.next, self.steamid))
        self.next += 1

    def reply(self, start, count):
        newest = self.events[::-1]
        chunk = newest[start:start + count]
        out = {'success': True, 'pagesize': count, 'total_count': len(newest), 'start': start,
               'events': [], 'purchases': {}, 'listings': {}, 'assets': {'730': {'2': {}}}}
        for e, p, a in chunk:
            out['events'].append(copy.deepcopy(e))
            if p:
                out['purchases'][f"{p['listingid']}_{p['purchaseid']}"] = copy.deepcopy(p)
                out['assets']['730']['2'][a['id']] = copy.deepcopy(a)
        return out


def demo(steamid):
    """The offline demo's history for fake account 1: 600 events (12 pages), the
    oldest of which bought the two AK-47s (GBP) and the AWP (USD) that are in
    its fake inventory, so only the older-history read finds their costs."""
    if not steamid.endswith('1'):
        return History(steamid, 40)
    return History(steamid, 597, special=[
        {'kind': 'purchase', 'name': 'AK-47 | Redline (Field-Tested)', 'new_id': '40000000001', 'paid': 1150},
        {'kind': 'purchase', 'name': 'AK-47 | Redline (Field-Tested)', 'new_id': '40000000002', 'paid': 1250},
        {'kind': 'purchase', 'name': 'AWP | Asiimov (Battle-Scarred)', 'new_id': '40000000003', 'paid': 6400,
         'currencyid': USD},
    ])
