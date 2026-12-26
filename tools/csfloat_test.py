#!/usr/bin/env python3
"""
csfloat_test.py — verify your LIVE CSFloat connection on THIS machine.

The sandbox that built this feature has no internet access to CSFloat, so this
one-shot script lets you confirm the real API works from your own PC. It reads
CSFLOAT_API_KEY from the environment / .env (the key is NEVER printed in full),
fetches one item's cheapest listing, and prints the resulting GBP valuation.

Run:
    python csfloat_test.py
    python csfloat_test.py "AK-47 | Redline (Field-Tested)"
"""
import sys
import os

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app'))
import csfloat_adapter as csf  # noqa: E402

name = sys.argv[1] if len(sys.argv) > 1 else "AK-47 | Redline (Field-Tested)"

key = csf._api_key()
print("CSFloat key detected:", "yes" if key else "NO — add CSFLOAT_API_KEY to your .env file")
if key:
    print(f"  key (masked): {key[:2]}…{key[-2:]}  (length {len(key)})")

print("FX USD->GBP:", csf.get_usd_to_gbp())
print(f"\nFetching cheapest CSFloat listing for: {name}")
r = csf.price_for(name, use_cache=False)

if r.get('status') == 'ok':
    print(f"  OK  £{r['price_gbp']}   (${r['price_usd']} · {r.get('fx')})")
    print(f"      source: {r['source']} · fetched {r['fetched']}")
    for k in ('float_value', 'wear_name', 'paint_seed', 'paint_index', 'inspect_link'):
        if r.get(k) is not None:
            print(f"      {k}: {r[k]}")
else:
    print(f"  UNAVAILABLE — {r['reason']}")
    print("      (Expected if the exact item name has no CSFloat listing, or if")
    print("       the key/network is refusing the request. £0.00 is never shown.)")
