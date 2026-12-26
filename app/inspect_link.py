"""inspect_link.py -- what a CS2 inspect link says about its item (31 Oct
2026, owner: "so I can inspect any item ... understand the wearability within
the gameplay, attached on a gun or the mechanics valve set in place").

Since March 2026 every CS2 inspect link carries the item itself: after
csgo_econ_action_preview comes one hex blob, Valve's item preview message
(CEconItemPreviewDataBlock), each byte XORed with the blob's first byte and
4 check bytes at the end. CS2 reads it with no lookup, and so can we:

  decode(link) -> {defindex, paintindex, paintseed, paintwear, stickers, charms, music}
                  or None (an older S..A..D link, or not a link)
  looks(link)  -> {'sticker': id} for a sticker, {'charm': id, 'pattern': n}
                  for a charm, else {} -- the ids other sites name them by
  preview(defindex, paintindex, paintwear, paintseed, stickers, charms[, rarity])
               -> a Preview's link (1 Nov 2026, owner: "Yes, labelled Preview"):
                  the same message with no XOR key (0x00, as tools make them),
                  shown only in the 3D viewer and always called a Preview

Reads what a link says; builds a link only for a Preview, never one passed off
as a real copy. Never raises.
"""
import re
import struct
import zlib

_HEX = re.compile(r'csgo_econ_action_preview(?:%20| )([0-9A-Fa-f]{20,4000})$')
STICKER, CHARM = 1209, 1355          # the defindex of a sticker and of a charm on its own
_TOP = {3: 'defindex', 4: 'paintindex', 7: 'paintwear', 8: 'paintseed', 17: 'music'}
_PART = {1: 'slot', 2: 'id', 3: 'wear', 10: 'pattern'}


def _varint(b, i):
    out = shift = 0
    while True:
        x = b[i]
        i += 1
        out |= (x & 0x7F) << shift
        shift += 7
        if x < 0x80:
            return out, i
        if shift > 63:
            raise ValueError('varint too long')


def _fields(b):
    """(field, value) pairs of one protobuf message: ints, floats (fixed32 as
    a float), bytes for nested messages."""
    i, out = 0, []
    while i < len(b):
        key, i = _varint(b, i)
        f, wire = key >> 3, key & 7
        if wire == 0:
            v, i = _varint(b, i)
        elif wire == 2:
            n, i = _varint(b, i)
            if i + n > len(b):
                raise ValueError('cut short')
            v, i = b[i:i + n], i + n
        elif wire == 5:
            v, i = struct.unpack('<f', b[i:i + 4])[0], i + 4
        elif wire == 1:
            v, i = None, i + 8
        else:
            raise ValueError(f'wire type {wire}')
        out.append((f, v))
    return out


def _part(b):
    """A sticker or charm on the item: {slot, id, wear, pattern} as present."""
    return {_PART[f]: v for f, v in _fields(b) if f in _PART and not isinstance(v, bytes)}


def decode(link):
    m = _HEX.search(link or '') if isinstance(link, str) else None
    if not m:
        return None
    try:
        raw = bytes.fromhex(m.group(1))
        key = raw[0]
        out = {'stickers': [], 'charms': []}
        for f, v in _fields(bytes(x ^ key for x in raw[1:-4])):
            if f in (12, 20) and isinstance(v, bytes):
                (out['stickers'] if f == 12 else out['charms']).append(_part(v))
            elif f == 7 and isinstance(v, int):          # the float, sent as its 32 bits
                out['paintwear'] = struct.unpack('<f', struct.pack('<I', v & 0xFFFFFFFF))[0]
            elif f in _TOP and isinstance(v, int):
                out[_TOP[f]] = v
        return out if 'defindex' in out else None
    except (ValueError, IndexError, struct.error):
        return None


def looks(link):
    d = decode(link)
    if not d:
        return {}
    first = lambda xs: xs[0] if xs and isinstance(xs[0].get('id'), int) and 0 < xs[0]['id'] < 10 ** 7 else None
    if d['defindex'] == STICKER and first(d['stickers']):
        return {'sticker': first(d['stickers'])['id']}
    if d['defindex'] == CHARM and first(d['charms']):
        c = first(d['charms'])
        return {'charm': c['id'], **({'pattern': c['pattern']} if isinstance(c.get('pattern'), int) else {})}
    return {}


# ── Previews (1 Nov 2026) ──
# The checksum CS2 checks (github.com/vlydev/cs2-masked-inspect-python, MIT, its
# README's "Checksum algorithm"): CRC-32 of a zero byte and the message, its low
# 16 bits XOR (the message's length x the CRC), big-endian.
PREVIEW_HEAD = 'steam://run/730//+csgo_econ_action_preview%20'
MAX_STICKERS, MAX_CHARMS = 5, 1      # Valve: five stickers on a gun, one charm


def _vint(n):
    out = bytearray()
    n &= 0xFFFFFFFFFFFFFFFF
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _f32(f):
    return struct.pack('<f', float(f))


def _part_bytes(p, charm):
    """One sticker or charm: slot, id, then wear (a sticker) or pattern (a charm)."""
    out = _vint(1 << 3) + _vint(int(p.get('slot') or 0)) + _vint(2 << 3) + _vint(int(p['id']))
    if not charm and p.get('wear') is not None:
        out += _vint(3 << 3 | 5) + _f32(p['wear'])
    if charm and p.get('pattern') is not None:
        out += _vint(10 << 3) + _vint(int(p['pattern']))
    return out


def preview(defindex, paintindex=0, paintwear=None, paintseed=None, stickers=(), charms=(), rarity=None):
    """A Preview's inspect link, or None for what can't be one (bad numbers,
    more than five stickers or one charm). Fields in number order, as CS2 and
    the tools write them."""
    try:
        d, p = int(defindex), int(paintindex or 0)
        if not 0 < d < 1 << 20 or not 0 <= p < 1 << 20:
            return None
        if paintwear is not None and not 0 <= float(paintwear) <= 1:
            return None
        if paintseed is not None and not 0 <= int(paintseed) <= 1000:
            return None
        stickers, charms = list(stickers or ()), list(charms or ())
        if len(stickers) > MAX_STICKERS or len(charms) > MAX_CHARMS:
            return None
        if any(not 0 < int(x['id']) < 10 ** 7 for x in stickers + charms):
            return None
        if any(x.get('wear') is not None and not 0 <= float(x['wear']) <= 1 for x in stickers):
            return None
        msg = _vint(3 << 3) + _vint(d)
        if p:
            msg += _vint(4 << 3) + _vint(p)
        if rarity is not None:
            msg += _vint(5 << 3) + _vint(int(rarity))
        if paintwear is not None:
            msg += _vint(7 << 3) + _vint(struct.unpack('<I', _f32(paintwear))[0])
        if paintseed is not None:
            msg += _vint(8 << 3) + _vint(int(paintseed))
        for x in stickers:
            b = _part_bytes(x, False)
            msg += _vint(12 << 3 | 2) + _vint(len(b)) + b
        for x in charms:
            b = _part_bytes(x, True)
            msg += _vint(20 << 3 | 2) + _vint(len(b)) + b
        crc = zlib.crc32(b'\x00' + msg) & 0xFFFFFFFF
        check = struct.pack('>I', ((crc & 0xFFFF) ^ (len(msg) * crc)) & 0xFFFFFFFF)
        return PREVIEW_HEAD + (b'\x00' + msg + check).hex().upper()
    except (TypeError, ValueError, KeyError, OverflowError, struct.error):
        return None
