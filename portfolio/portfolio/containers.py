"""portfolio/containers.py -- what kind of thing was opened, and what kind of
item came out (v1.1, owner 2026-10-01: Unboxing tabs).

Steam's inventory history names what went in ("Kilowatt Case", "Paris 2023
Legends Sticker Capsule", "Genesis Terminal", "Paris 2023 Mirage Souvenir
Package"); the container's kind is read from that name, in this order:
  souvenir   "... Souvenir Package"
  terminal   "... Terminal"
  capsule    any "Capsule" (sticker, autograph, patch and pin capsules)
  case       "... Case" or "... Case <number>" (weapon cases)
  other      anything else opened (graffiti boxes, music kit boxes, gift and
             X-Ray packages ...): listed under Other unboxables, never dropped.
The table is tested in tests/test_unbox_tabs.py.
"""
import re

KINDS = ('case', 'capsule', 'terminal', 'souvenir', 'other')
# tab -> container kinds shown in it
TABS = {'cases': ('case', 'capsule'), 'terminals': ('terminal',), 'souvenirs': ('souvenir',), 'other': ('other',)}

_CASE = re.compile(r'\bcase(\s+\d+)?$')


def classify(name):
    n = re.sub(r'\s+', ' ', str(name or '')).strip().lower()
    if not n:
        return 'other'
    if n.endswith('souvenir package'):
        return 'souvenir'
    if n.endswith('terminal'):
        return 'terminal'
    if 'capsule' in n:
        return 'capsule'
    if _CASE.search(n):
        return 'case'
    return 'other'


def tab_of(kind):
    return next((t for t, ks in TABS.items() if kind in ks), 'other')


def skin_type(name, steam_type=None):
    """Steam's own type ("Remarkable Sticker") when a read saw the item;
    else from the name: the part before " | " for stickers, patches,
    graffiti, charms; "Souvenir package"; otherwise "Skin"."""
    if steam_type:
        return steam_type
    n = str(name or '').strip()
    if n.lower().endswith('souvenir package'):
        return 'Souvenir package'
    if ' | ' in n:
        head = n.split(' | ', 1)[0]
        if head in ('Sticker', 'Patch', 'Sealed Graffiti', 'Graffiti', 'Charm', 'Music Kit'):
            return head
    if classify(n) in ('case', 'capsule', 'terminal'):
        return classify(n).capitalize()
    return 'Skin'
