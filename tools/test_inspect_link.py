#!/usr/bin/env python3
"""What a CS2 inspect link says about its item (31 Oct 2026, owner: "inspect
any item ... understand the wearability within the gameplay, attached on a
gun or the mechanics valve set in place"): app/inspect_link.py, and the id
Steam's listing rows now carry (app/steam_listings.py).

Links made here the way CS2's 2026 ones are (Valve's item preview message,
XORed with its first byte, 4 check bytes after); no network:
  * a gun: its defindex, finish, pattern and float, its stickers and its charm;
  * a sticker: its id; a charm: its id and pattern; graffiti, a music kit:
    read, but no id worth naming (only stickers and charms have pages);
  * any XOR key, %20 or a space before the blob;
  * an older S..A..D link, a placeholder, junk, a cut-short blob: None, {}
    -- never an error;
  * a Steam listing row: its `looks`, from its own link.

    python -X utf8 tools/test_inspect_link.py
"""
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import inspect_link as il  # noqa: E402
import steam_listings as sl  # noqa: E402

fails = []


def chk(label, ok, extra=''):
    print(('  ok   ' if ok else '  FAIL ') + label + (f'  {extra}' if extra != '' else ''))
    if not ok:
        fails.append(label)


def varint(n):
    out = b''
    while True:
        b, n = n & 0x7F, n >> 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def field(f, v):
    if isinstance(v, float):
        return varint(f << 3 | 5) + struct.pack('<f', v)
    if isinstance(v, bytes):
        return varint(f << 3 | 2) + varint(len(v)) + v
    return varint(f << 3) + varint(v)


def link(fields, key=0x5A, sep='%20'):
    body = b''.join(field(f, v) for f, v in fields)
    blob = bytes([key]) + bytes(x ^ key for x in body) + b'\x01\x02\x03\x04'
    return 'steam://run/730//+csgo_econ_action_preview' + sep + blob.hex().upper()


def wear_bits(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


print('a gun')
stk = field(1, 0) + field(2, 4916) + field(3, 0.25)
charm = field(1, 0) + field(2, 52) + field(10, 56997)
gun = link([(1, 123456), (2, 999), (3, 7), (4, 282), (5, 3), (6, 4), (7, wear_bits(0.1534)), (8, 661), (12, stk), (20, charm)])
d = il.decode(gun)
chk('defindex, finish, pattern', d and (d['defindex'], d['paintindex'], d['paintseed']) == (7, 282, 661), d)
chk('the float, from its 32 bits', d and abs(d['paintwear'] - 0.1534) < 1e-6, d and d.get('paintwear'))
chk('its sticker (id, slot, scrape) and its charm (id, pattern)', d and d['stickers'] == [{'slot': 0, 'id': 4916, 'wear': 0.25}]
    and d['charms'] == [{'slot': 0, 'id': 52, 'pattern': 56997}], d)
chk('a gun is no sticker or charm page', il.looks(gun) == {})

print('stickers, charms, the rest')
st = link([(3, 1209), (4, 0), (12, field(1, 0) + field(2, 4916))], key=0xA9)
chk('a sticker: its id', il.looks(st) == {'sticker': 4916}, il.looks(st))
ch = link([(3, 1355), (20, field(1, 0) + field(2, 52) + field(10, 36614))], key=0x00, sep=' ')
chk('a charm: its id and pattern (any key, a space before the blob)', il.looks(ch) == {'charm': 52, 'pattern': 36614}, il.looks(ch))
ch2 = link([(3, 1355), (20, field(1, 0) + field(2, 78))])
chk('... no pattern: its id', il.looks(ch2) == {'charm': 78})
gr = link([(3, 1348), (12, field(1, 0) + field(2, 1683) + field(6, 8))])
mk = link([(3, 1314), (17, 93)])
chk('graffiti, a music kit: read, no page id', il.decode(gr)['defindex'] == 1348 and il.decode(mk)['music'] == 93
    and il.looks(gr) == {} and il.looks(mk) == {})

print('not one')
for label, x in (('an older S..A..D link', 'steam://rungame/730/76561202255233023/+csgo_econ_action_preview%20S1A2D3'),
                 ('a placeholder left in', 'steam://run/730//+csgo_econ_action_preview%20%propid:6%'),
                 ('junk hex', 'steam://run/730//+csgo_econ_action_preview%20' + 'FF' * 30),
                 ('cut short', st[:-20]), ('no defindex', link([(4, 1)])), ('None', None), ('a number', 42), ('empty', '')):
    chk(f'{label}: None, {{}}', il.decode(x) is None and il.looks(x) == {}, il.decode(x))

print('a Steam listing row')
row = sl._row({'listingid': '1', 'unPrice': 300, 'unFee': 45, 'eCurrency': 2,
               'description': {'market_hash_name': 'Sticker | Wingsuit (Holo)', 'icon_url': 'abc',
                               'actions': [{'link': 'steam://run/730//+csgo_econ_action_preview%20%propid:6%', 'name': 'Inspect in Game...'}]},
               'asset': {'id': '9', 'asset_properties': [{'propertyid': 6, 'string_value': st.split('%20')[1]}]}})
chk('its link, and the sticker\'s id from it', row and row['inspect'] == st and row['looks'] == {'sticker': 4916}, row and (row['inspect'], row['looks']))
row = sl._row({'listingid': '2', 'unPrice': 300, 'unFee': 45, 'eCurrency': 2,
               'description': {'market_hash_name': 'Revolution Case', 'actions': []}, 'asset': {'id': '8'}})
chk('no link: no looks', row and row['inspect'] is None and row['looks'] == {})

print()
print('PASS' if not fails else f'FAIL ({len(fails)})')
sys.exit(1 if fails else 0)
