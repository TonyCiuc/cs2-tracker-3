# CS2 Pattern Archive — data

This folder is the **data source** for the Pattern Archive tab. It's plain JSON so
it's easy to read, diff, hand-correct and load from the frontend — and it's fully
**static**, so it can never affect the live price app. The site loads the compiled
bundle **`archive.json`** (served by `server.py` at `/archive.json`).

## What's here
```
archive.json         ← COMPILED BUNDLE the frontend loads (188 entries, 12 families)
metadata.json        schema version, confidence legend, wear bands
weapons.json         every weapon + which pattern-families it actually has (from catalog.json)
collections.json     CS2 collections (from CSFloat schema)
index.json           manifest: bundle path + per-family counts
patterns/            case_hardened, doppler, gamma_doppler, fade, marble_fade,
                     slaughter, crimson_web, heat_treated .json
collectors/          float_sensitive, gloves, stickers, charms .json (+ souvenir/armory/crafts stubs)
fetch_sources.py     regenerates the two reference inputs (_collections.json, _skin_origin.json)
build.py             regenerates every JSON above from catalog.json + embedded sourced data
validate_archive.py  proves every entry maps to a real catalog.json item
```

## Coverage (188 entries)
| family | count | notes |
|--------|------:|-------|
| Case Hardened | 23 | AK-47, Five-SeveN, MAC-10 + 20 knives. **9 with full blue-gem tiers** (AK/Karambit/Five-SeveN/MAC-10/M9/Butterfly/Bayonet/Talon/Skeleton, cited), 12 with crown+Tier 1, 2 scaffolded. |
| Doppler | 18 | every knife, all phases (Ruby/Sapphire/Black Pearl/Phase 1-4), per-knife `paint_index` from catalog |
| Gamma Doppler | 11 | every knife + Glock, all phases (Emerald/Phase 1-4) |
| Fade | 27 | every Fade weapon (incl. new AWP/M4A1-S fades), % bands 100→80 |
| Marble Fade | 18 | every knife, grade structure (Fire & Ice etc.) |
| Slaughter | 20 | Diamond/Heart/Angel/Phoenix/Web patterns |
| Crimson Web | 24 | web-placement tiers |
| Heat Treated | 2 | Desert Eagle, Five-SeveN — gold/blue/purple/mixed |
| Float-sensitive | 13 | Fire Serpent, Wild Lotus, Dragon Lore, Printstream… (float, not seed) |
| Gloves | 7 | Crimson Kimono / Pandora / Vice / Emerald Web grades |
| Stickers | 9 | Kato 2014 holo/foil, Titan, iBUYPOWER… |
| Charms | 16 | Die-cast AK, Hot Howl, Baby Karat… |

## Entry schema
```jsonc
{ "id":"case-hardened-ak-47", "finish":"Case Hardened", "finish_family":"case_hardened",
  "weapon":"AK-47", "def_index":7, "paint_index":44, "category":"gun",
  "float_caps":{"min":0,"max":1}, "wears":["FN","MW","FT","WW","BS"],   // from float_caps (float-capped skins show fewer)
  "pattern_basis":"paint_seed",           // or "paint_index (phase)" for Doppler/Gamma
  "crown_seed":661,
  "tiers":[ { "rank":1, "label":"Tier 1 — 661 (Blue Top)", "seeds":[661], "count":1, "seeds_complete":true } ],
  // Doppler/Gamma use "phases":[ { "rank":1, "label":"Sapphire", "paint_index":416, "csfloat_search":"…" } ]
  "origin":{ "collections":["The Arms Deal Collection"], "crates":["CS:GO Weapon Case"] },
  "links":{ "steam_search":"…", "csfloat_search":"https://csfloat.com/search?category=1&type=buy_now&def_index=7&paint_index=44" },
  "confidence":"verified", "sources":["https://…"] }
```
The frontend builds a **per-seed** CSFloat link by appending `&paint_seed=<seed>`, and uses each phase's own `csfloat_search` for Doppler/Gamma.

## Confidence levels
`verified` (2+ sources agree) · `sourced` (one cited source) · `community` (subjective grading) ·
`seeds_pending` (tiers defined, exact seeds still to be sourced — **never fabricated**).

## Regenerate / validate
```
python fetch_sources.py     # refresh reference inputs (network)
python build.py             # rebuild every JSON + archive.json
python validate_archive.py  # PASS = every entry maps to a real catalog item
```
