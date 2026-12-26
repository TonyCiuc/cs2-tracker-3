#!/usr/bin/env python3
"""
CS2 Pattern Archive validator (all families).
Validates archive.json (the compiled frontend bundle) against catalog.json:
every entry maps to a real item, indices/seeds/wears are consistent, ids unique.
Run:  python validate_archive.py     Exit 0 = clean, 1 = problems.
"""
import json, os, sys

HERE    = os.path.dirname(os.path.abspath(__file__))
ROOT    = os.path.abspath(os.path.join(HERE, "..", ".."))
catalog = json.load(open(os.path.join(ROOT, "catalog.json"), encoding="utf-8"))
by_name = {s["n"]: s for s in catalog["skins"]}
STICKER_IX = {s["s"] for s in catalog["stickers"]}
CHARM_IX   = {c["k"] for c in catalog["charms"]}

WEAR_BANDS=[("FN",0.00,0.07),("MW",0.07,0.15),("FT",0.15,0.38),("WW",0.38,0.45),("BS",0.45,1.00)]
def wears_for(mn,mx): return [c for c,lo,hi in WEAR_BANDS if mn < hi and mx > lo]
ALLOWED_CONF={"verified","sourced","community","seeds_pending"}

def main():
    errors, warnings = [], []
    arc = json.load(open(os.path.join(HERE, "archive.json"), encoding="utf-8"))
    seen_ids=set(); checked=0; total_declared=0

    for fam in arc["families"]:
        family=fam["family"]; declared=fam["count"]; total_declared+=declared
        if declared != len(fam["entries"]):
            errors.append(f"[{family}] count {declared} != {len(fam['entries'])} entries")
        for e in fam["entries"]:
            checked+=1
            eid=e.get("id","?"); where=f"{family}/{eid}"
            if eid in seen_ids: errors.append(f"[{where}] duplicate id")
            seen_ids.add(eid)
            if "confidence" in e and e["confidence"] not in ALLOWED_CONF:
                errors.append(f"[{where}] bad confidence '{e['confidence']}'")

            if "phases" in e:                              # doppler / gamma
                for ph in e["phases"]:
                    full=f"{e['weapon']} | {e['finish']} ({ph['label']})"
                    cat=by_name.get(full)
                    if not cat: errors.append(f"[{where}] phase '{full}' not in catalog"); continue
                    if cat["d"]!=e["def_index"]: errors.append(f"[{where}] {ph['label']} def_index mismatch")
                    if cat["p"]!=ph["paint_index"]: errors.append(f"[{where}] {ph['label']} paint_index {ph['paint_index']}!=catalog {cat['p']}")
                exp=wears_for(e["float_caps"]["min"],e["float_caps"]["max"])
                if e["wears"]!=exp: errors.append(f"[{where}] wears {e['wears']}!=expected {exp}")

            elif "sticker_index" in e:                     # stickers
                if e["sticker_index"] not in STICKER_IX: errors.append(f"[{where}] sticker_index {e['sticker_index']} not in catalog")
            elif "keychain_index" in e:                    # charms
                if e["keychain_index"] not in CHARM_IX: errors.append(f"[{where}] keychain_index {e['keychain_index']} not in catalog")

            elif "weapon" in e and "def_index" in e:       # seed / weapon families
                full=f"{e['weapon']} | {e['finish']}"
                cat=by_name.get(full)
                if not cat: errors.append(f"[{where}] '{full}' not in catalog"); continue
                if cat["d"]!=e["def_index"]:   errors.append(f"[{where}] def_index {e['def_index']}!=catalog {cat['d']}")
                if e.get("paint_index") is not None and cat["p"]!=e["paint_index"]:
                    errors.append(f"[{where}] paint_index {e['paint_index']}!=catalog {cat['p']}")
                exp=wears_for(cat["mn"],cat["mx"])
                if e["wears"]!=exp: errors.append(f"[{where}] wears {e['wears']}!=expected {exp}")
                seed_seen={}
                for t in e.get("tiers",[]):
                    if t.get("count") != len(t.get("seeds",[])):
                        errors.append(f"[{where}] tier '{t['label']}' count!=len(seeds)")
                    for s in t.get("seeds",[]):
                        if not (0<=s<=1000): errors.append(f"[{where}] seed {s} out of range")
                        if s in seed_seen: errors.append(f"[{where}] seed {s} in two tiers ('{seed_seen[s]}','{t['label']}')")
                        seed_seen[s]=t["label"]

    if total_declared != arc.get("entry_count"):
        errors.append(f"entry_count {arc.get('entry_count')} != sum of families {total_declared}")

    print(f"Validated {checked} entries across {len(arc['families'])} families; {len(seen_ids)} unique ids.")
    for w in warnings: print("  WARN:", w)
    if errors:
        print(f"\nFAIL — {len(errors)} problem(s):")
        for e in errors[:60]: print("  ERROR:", e)
        return 1
    print("\nPASS — every entry maps to a real catalog item; indices/seeds/wears/ids all consistent.")
    return 0

if __name__=="__main__":
    sys.exit(main())
