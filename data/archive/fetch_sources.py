#!/usr/bin/env python3
"""
Fetch the two reference datasets build.py needs, into this folder:
  _collections.json  — CS2 collections (from CSFloat schema)
  _skin_origin.json  — skin -> {collections, crates} map (from ByMykel CSGO-API)
Run once before build.py (re-run to refresh). Network required.
"""
import urllib.request, gzip, json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
H = {"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"}
def get(url, timeout=90):
    with urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=timeout) as r:
        raw = r.read()
        if r.info().get("Content-Encoding") == "gzip": raw = gzip.decompress(raw)
        return raw

# 1) collections from CSFloat schema
sch = json.loads(get("https://csfloat.com/api/v1/schema"))
coll = [{"id": v.get("key"), "name": v.get("name"), "has_crate": bool(v.get("has_crate"))}
        for v in sch.get("collections", []) if isinstance(v, dict)]
json.dump(coll, open(os.path.join(HERE, "_collections.json"), "w", encoding="utf-8"), ensure_ascii=False)
print("collections:", len(coll))

# 2) skin -> origin (collections + crates) from ByMykel
data = json.loads(get("https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/skins.json"))
def norm(n): return re.sub(r"\s+", " ", n.replace("★", "").replace("StatTrak™", "").replace("Souvenir", "")).strip()
m = {}
for s in data:
    name = norm(s.get("name", ""))
    colls = [c["name"] for c in (s.get("collections") or [])]
    crates = [c["name"] for c in (s.get("crates") or [])]
    if name and (colls or crates):
        m.setdefault(name, {"collections": colls, "crates": crates})
json.dump(m, open(os.path.join(HERE, "_skin_origin.json"), "w", encoding="utf-8"), ensure_ascii=False)
print("origin map:", len(m))

# 3) exact Fade % per seed, per weapon (Valve's open-sourced algorithm, via the
#    community-standard calculator). Covers every Fade weapon incl. M4A1-S/AWP.
fade = get("https://raw.githubusercontent.com/Helyux/cs2fade/master/generated/fade.json")
open(os.path.join(HERE, "_fade_calc.json"), "wb").write(fade)
print("fade calc weapons:", len(json.loads(fade)))
print("done.")
