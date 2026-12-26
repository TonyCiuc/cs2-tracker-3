#!/usr/bin/env python3
"""
CS2 Pattern Archive — full builder.
Generates every pattern/collector JSON from catalog.json (+ embedded, cited
seed data) and compiles them into archive.json for the frontend. Never
fabricates seeds: where a seed list isn't sourced, tiers carry the structure
and are flagged. Run:  python build.py   then:  python validate_archive.py
"""
import json, os, re, datetime, urllib.parse, math

HERE   = os.path.dirname(os.path.abspath(__file__))
ROOT   = os.path.abspath(os.path.join(HERE, "..", ".."))
catalog = json.load(open(os.path.join(ROOT, "catalog.json"), encoding="utf-8"))
skins   = catalog["skins"]
by_name = {s["n"]: s for s in skins}
ORIGIN  = {}
_op = os.path.join(HERE, "_skin_origin.json")
if os.path.exists(_op): ORIGIN = json.load(open(_op, encoding="utf-8"))
NOW = datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
os.makedirs(os.path.join(HERE, "patterns"), exist_ok=True)
os.makedirs(os.path.join(HERE, "collectors"), exist_ok=True)

WEAR_BANDS = [("FN",0.00,0.07),("MW",0.07,0.15),("FT",0.15,0.38),("WW",0.38,0.45),("BS",0.45,1.00)]
def wears_for(mn,mx): return [c for c,lo,hi in WEAR_BANDS if mn < hi and mx > lo]
def base(n): return n.split(" | ")[0].strip()
def slug(*p): return re.sub(r"[^a-z0-9]+","-","__".join(p).lower()).strip("-")
def csf(defi, paint=None, cat=1, seed=None):
    u=f"https://csfloat.com/search?category={cat}&type=buy_now&def_index={defi}"
    if paint is not None: u+=f"&paint_index={paint}"
    if seed  is not None: u+=f"&paint_seed={seed}"
    return u
def steam(name): return "https://steamcommunity.com/market/search?appid=730&q="+urllib.parse.quote(name.replace(" | "," "))
def origin_of(full):
    o = ORIGIN.get(full) or {}
    colls, crates = o.get("collections") or [], o.get("crates") or []
    return {"collections": colls, "crates": crates[:3]}
def write(rel, obj):
    with open(os.path.join(HERE, rel), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

def dedupe_tiers(tiers):
    """tiers = list of (label, seeds, complete). Keep each seed only in its
    highest tier — and only once within that tier (source guides sometimes
    repeat a seed in the same list). Keeps validator + UI consistent."""
    seen, out = set(), []
    for label, seeds, complete in tiers:
        kept = []
        for s in seeds:
            if s in seen: continue
            seen.add(s); kept.append(s)
        out.append((label, kept, complete))
    return out

# ════════════════════════════════════════════════════════
#  CASE HARDENED  (blue-gem tiers, sourced + cited)
# ════════════════════════════════════════════════════════
SRC_CSGO = "https://csgoskins.gg/blog/{}-case-hardened-blue-gem-seed-patterns"
SRC_ULT  = "https://csgoskins.gg/blog/ultimate-blue-gem-guide-best-patterns-for-all-cs2-skins"
SRC_HOT  = "https://www.hotspawn.com/counter-strike/news/cs2-ak-47-case-hardened-blue-gem-patterns-tiers"

# weapon -> dict(crown, confidence, coverage, sources, tiers=[(label,seeds,complete)])
CH = {
 "AK-47": dict(crown=661, confidence="verified", coverage="full",
   sources=[SRC_HOT, SRC_CSGO.format("ak-47")], tiers=[
   ("Tier 1 — 661 (Blue Top / crown)",[661],True),
   ("Tier 2",[151,179,321,387,670,955],True),
   ("Tier 3",[4,13,168,429,592,905],True),
   ("Tier 4",[11,74,82,92,103,112,139,147,172,189,228,236,278,310,322,363,375,426,430,434,442,450,463,497,512,555,690,695,698,708,711,713,721,733,750,760,782,791,823,828,844,849,862,868,887,917,950,961,969,978,996],True),
   ("Tier 5",[2,28,32,34,65,73,126,130,169,178,182,194,200,205,209,230,242,248,256,269,296,306,325,341,344,381,397,407,418,420,428,431,447,453,456,458,468,470,479,481,493,494,507,522,525,526,532,541,557,575,577,605,622,627,648,664,681,685,689,694,715,724,770,775,788,795,798,803,809,842,847,872,878,879,888,891,922,927,935,965,985,1000],True)]),
 "Karambit": dict(crown=387, confidence="sourced", coverage="full",
   sources=[SRC_CSGO.format("karambit")], tiers=[
   ("God Tier — 387 (full blue play side)",[387],True),
   ("Tier 1",[442,269,321,73,955,853,902,507,776],True),
   ("Tier 2",[905,698,670,130,375,664,828,74,282,453,868,377,891,798,341,541,713,661,494,4,182,823,273,838,917,82,721,510,809,470,179],True),
   ("Tier 3",[262,322,30,256,139,782,989,888,11,844,92,919,112,770,330,463,306,34,429,965,811,522,803,20,575,638,914,580,236,310,916,515,631,407,371,841,555,711,632,398,598,420,283,856,202],True),
   ("Tier 4",[25,38,335,694,424,852,849,152,727,468,106,265,194,961,138,708,942,323,325,652,749,622,334,187,974,615,405,499,432,450,643,800,381,509,426,244,935,793,913,185,945,116,434,695,151,32,177,103,588,797,401,879,839,28,497,690,363,689,875,278,775,418,259,284,595,490,286,928,985,655,953,791],True)]),
 "Five-SeveN": dict(crown=278, confidence="sourced", coverage="full",
   sources=[SRC_CSGO.format("five-seven")], tiers=[
   ("Tier 1 — 278 (best)",[278,690,868,363,670,768],True),
   ("Tier 2",[823,321,879,770,555,661,387,13,905,927,844,126,103,955,434,557,468,151,872,344,273,592,396],True),
   ("Tier 3",[325,381,888,532,795,724,632,187,526,685,689,902,828,791,935,628,112,577,809,428,168,497,179,447,174,430,180,429,627,512,426,985,14,262,887,648,948,61,969,862,849,922,4,874,215,456,189,413,383,715,750,414,700,333],True),
   ("Tier 4 (partial — large low tier)",[],False)]),
 "MAC-10": dict(crown=667, confidence="sourced", coverage="full",
   sources=[SRC_CSGO.format("mac-10")], tiers=[
   ("Tier 1",[667,114,406,18,546,587,222,95,239,898,315],True),
   ("Tier 2",[503,959,924,29,147,414,311,195,328,652,251,570,379,964,400,598,199,807,885,788,475,899,285,889,6,972,358,381,182,345,629,292,80,144],True),
   ("Tier 3",[34,831,808,346,41,295,811,208,309,644,436,933,108,464,657,58,72,705,960,528,858,376,378,561,19,119,553,944,241,801,153,76,523,501,313,566,349,871,458,214,525,880,699,602,669,369,138,748,402,390,434,835,579,633,720,111,127,604,473,156,107,658,457,8,242,10,190,707,573,185,716,502,735,117,453,255,399,751,881,424,403],True),
   ("Tier 4 (partial — large low tier)",[],False)]),
 "M9 Bayonet": dict(crown=601, confidence="sourced", coverage="full",
   sources=[SRC_CSGO.format("m9-bayonet")], tiers=[
   ("Tier 1 (best — #601)",[601,417],True),
   ("Tier 2",[58,503,523,406,349,403],True),
   ("Tier 3",[239,107,150,897,837,715,345,224,346,281,915,430,610,202,698,585,750,59,449,959,113],True)]),
 "Butterfly Knife": dict(crown=182, confidence="sourced", coverage="full",
   sources=[SRC_CSGO.format("butterfly-knife")], tiers=[
   ("Tier 1 (best — #182)",[182,652,398,838,29,494],True),
   ("Tier 2",[371,881,721,638,283,330,868,891,917,749,839,214,147,919,73],True),
   ("Tier 3 (partial)",[798,358,664,424,618,458,928,858,130,112],False)]),
 "Bayonet": dict(crown=555, confidence="sourced", coverage="full",
   sources=[SRC_CSGO.format("bayonet")], tiers=[
   ("Tier 1 — 555 (best)",[555,592,670,151,179],True),
   ("Tier 2",[695,955,321,661,228,969,828,168,209,387],True),
   ("Tier 3",[760,868,905,844,750,103,325,922,137,996,617,512,363,13,823,733,532,678,894,82,791,202,797,790,887,493,4,112,537,710,872,430,281,715],True)]),
 "Talon Knife": dict(crown=55, confidence="sourced", coverage="full",
   sources=[SRC_CSGO.format("talon-knife")], tiers=[
   ("Tier 1 — 55 (best)",[55,923,241,602,899,316,180,222,528,10,837],True),
   ("Tier 2",[185,3,14,80,114,351,866,311,176,170,199,805,819,299,357,56,609,501,707,468,657,379,365,345,583,283,807,506,576,116,570],True),
   ("Tier 3",[873,95,203,891,367,19,533,941,693,473,374,658,18,111,976,130,137,291,516,456,621,186,505,669,660,883,599,328,749,488,491,815,761,798,960,58,46,830],True)]),
 "Skeleton Knife": dict(crown=403, confidence="sourced", coverage="full",
   sources=[SRC_CSGO.format("skeleton-knife")], tiers=[
   ("Tier 1 — 403 (best)",[403,456,169,681,316,577,58],True),
   ("Tier 2",[704,55,281,922,668,449,556,351,447,583,262,180,880,210,345,850],True),
   ("Tier 3",[634,601,496,170,915,585,916,67,628,383,239,698,372,533,336,588,442,202,837,166,116,700,954,187,797,429,632,529,516,157,547,14,294,103,525,624,503],True)]),
 "Stiletto Knife": dict(crown=182, confidence="verified", coverage="full",
   sources=["https://csgoskins.gg/blog/stiletto-knife-case-hardened-blue-gem-seed-patterns",
            "https://www.hotspawn.com/counter-strike/news/cs2-stiletto-knife-case-hardened-blue-gem-patterns-tiers"], tiers=[
   ("Tier 1 — 182 (the ultimate Stiletto Blue Gem)",[182],True),
   ("Tier 1 — #2",[398,928],True),
   ("Tier 1 — remainder",[407,965,838,371,749,214,283,330,913,494],True),
   ("Tier 2",[74,713,917,868,92,453,322,112,798,891,664],True),
   ("Tier 3",[263,721,321,139,488,905,522,803,387,269,638,147,420,73,463,256,809,29,510,782,442,130,375,853,964,273,839,208,242,335,244,776,788,507,11,919,82,282,470,358,332,341,670,694,194,248,811,842,770,632,720,478,846],True),
   ("Tier 4",[661,690,902,881,541,955,655,773,306,652,401,698,34,978,598,885,823,695,4,466,612,30,888,67,515,727,499,377,849,418,575,800,989,426,32,547,630,622,717,877,631,72,711,555,179,974,767,450,768,914,942,414,856,924,889,236,136,797,151,405,429,975,808,27,458,61,310,411,799,424,884,265,775,254,228,38,950,648,13,216,844,172,642,42,841,138,658,205,497,858,592,323,262,230,457,708,517,793,135,852],True)]),
 "Kukri Knife": dict(crown=494, confidence="verified", coverage="full",
   sources=["https://pricempire.com/guides/kukri-case-hardened-guide",
            "https://steamcommunity.com/sharedfiles/filedetails/?id=3229119705"], tiers=[
   ("Tier 1 — 494 (the #1 Kukri Blue Gem)",[494],True),
   ("Tier 1 — #2",[575,770],True),
   ("Tier 1 — remainder",[652,618,917,844,112,891,838,868,510,330,631,985,808],True),
   ("Tier 2",[130,283,335,721,798,702,841,371,38,881,638,811,643,682,61],True),
   ("Tier 3",[664,858,907,576,61,841,248,38,182,749,528,854,961,73,505,334,306,989,823,630,116,56,
              426,916,612,985,411,547,375,883,657,282,14,188,442,919,658,902,776,522,108,853,347,
              414,256,642,305],True),
   ("Tier 4",[107,150,253,349,354,406,417,449,503,517,523,550,585,634,675,897,946,21,91,117,166,167,
              202,224,269,281,288,336,346,355,366,430,613,628,715,793,813,867,880,4,41,59,88,108,124,
              141,157,173,204,210,227,229,243,249,286,293,295,298,319,345,356,372,393,476,490,525,529,
              533,546,553,598,610,790,821,837,859,866,887,908,910,915,933,959],True)]),
 # crown + Tier 1 only (from the Ultimate Blue Gem guide); deeper tiers pending
 "Navaja Knife":  dict(crown=398, confidence="sourced", coverage="crown+tier1", sources=[SRC_ULT], tiers=[("Tier 1 (top — #398)",[398,407,838],True)]),
 "Shadow Daggers":dict(crown=56,  confidence="sourced", coverage="crown+tier1", sources=[SRC_ULT], tiers=[("Tier 1 (top — #56)",[56,505],True)]),
 "Falchion Knife":dict(crown=494, confidence="sourced", coverage="crown+tier1", sources=[SRC_ULT], tiers=[("Tier 1 (top — #494)",[494,838,638],True)]),
 "Bowie Knife":   dict(crown=182, confidence="sourced", coverage="crown+tier1", sources=[SRC_ULT], tiers=[("Tier 1 (top — #182)",[182,398],True)]),
 "Gut Knife":     dict(crown=567, confidence="sourced", coverage="crown+tier1", sources=[SRC_ULT], tiers=[("Tier 1 (top — #567)",[567,962],True)]),
 "Classic Knife": dict(crown=403, confidence="sourced", coverage="crown+tier1", sources=[SRC_ULT], tiers=[("Tier 1 (top — #403)",[403,58,681],True)]),
 "Flip Knife":    dict(crown=670, confidence="sourced", coverage="crown+tier1", sources=[SRC_ULT], tiers=[("Tier 1 (top — #670)",[670,321],True)]),
 "Huntsman Knife":dict(crown=618, confidence="sourced", coverage="crown+tier1", sources=[SRC_ULT], tiers=[("Tier 1 (top — #618)",[618,652],True)]),
 "Survival Knife":dict(crown=403, confidence="sourced", coverage="crown+tier1", sources=[SRC_ULT], tiers=[("Tier 1 (top — #403)",[403,456],True)]),
 "Paracord Knife":dict(crown=403, confidence="sourced", coverage="crown+tier1", sources=[SRC_ULT], tiers=[("Tier 1 (top — #403)",[403,316],True)]),
 "Ursus Knife":   dict(crown=494, confidence="sourced", coverage="crown+tier1", sources=[SRC_ULT], tiers=[("Tier 1 (top — #494)",[494],True)]),
 "Nomad Knife":   dict(crown=456, confidence="sourced", coverage="crown+tier1", sources=[SRC_ULT], tiers=[("Tier 1 (top — #456)",[456,577,169],True)]),
}

def ch_premium(rank):
    """Blue-gem tiers are listed best-first, so position IS the rarity. Without
    this the crown seeds (AK #661, Karambit #387 …) carried no premium at all
    and rendered as the lowest grade everywhere they were surfaced."""
    return ["extreme","very high","high","medium","low"][min(max(rank,1)-1, 4)]

def build_case_hardened():
    entries=[]
    ch_skins=[s for s in skins if s["n"].endswith("| Case Hardened") and s["c"]!="gloves"]
    for s in sorted(ch_skins, key=lambda x:(x["c"]!="gun", x["n"])):
        w=base(s["n"]); d=CH.get(w)
        tiers=[]
        if d:
            for i,(label,seeds,complete) in enumerate(dedupe_tiers(d["tiers"]),1):
                tiers.append({"rank":i,"label":label,"seeds":seeds,"count":len(seeds),
                              "seeds_complete":complete,"premium":ch_premium(i)})
        entry={
          "id":slug("case_hardened",w),"finish":"Case Hardened","finish_family":"case_hardened",
          "weapon":w,"def_index":s["d"],"paint_index":s["p"],"category":s["c"],
          "float_caps":{"min":s["mn"],"max":s["mx"]},"wears":wears_for(s["mn"],s["mx"]),
          "pattern_basis":"paint_seed",
          "crown_seed": d["crown"] if d else None,
          "coverage": d["coverage"] if d else "none",
          "description":f"{w} Case Hardened 'Blue Gem' — blue vs gold coverage is set by the paint seed (1-1000); more blue on the play side = higher tier.",
          "tiers":tiers,"origin":origin_of(s["n"]),
          "links":{"steam_search":steam(s["n"]),"csfloat_search":csf(s["d"],s["p"])},
          "confidence": d["confidence"] if d else "seeds_pending",
          "sources": d["sources"] if d else [],
        }
        if not d: entry["note_internal"]="Blue-gem tiers to be sourced (per-weapon seeds differ; never fabricated)."
        entries.append(entry)
    write("patterns/case_hardened.json",{
      "finish_family":"case_hardened","finish":"Case Hardened","pattern_basis":"paint_seed",
      "description":"Case Hardened 'Blue Gem' patterns. Blue vs gold coverage on the play side is set by the paint seed. Seeds are weapon-specific.",
      "seed_url_template":"https://csfloat.com/search?category=1&type=buy_now&def_index={def_index}&paint_index={paint_index}&paint_seed={seed}",
      "count":len(entries),"entries":entries})
    return len(entries)

# ════════════════════════════════════════════════════════
#  DOPPLER + GAMMA DOPPLER  (catalog-driven; phase = paint_index)
# ════════════════════════════════════════════════════════
DOPPLER_PHASES={
 "Sapphire":(1,"Pure blue 'gem' phase, no black — among the rarest, most valuable outcomes.","extreme"),
 "Ruby":(2,"Deep red 'gem' phase, no black — elite tier alongside Sapphire.","extreme"),
 "Black Pearl":(3,"Dark swirling iridescent 'gem' phase — rarity/price vary by knife.","very high"),
 "Phase 2":(4,"Mostly pink with minimal black — the most sought standard phase.","high"),
 "Phase 4":(5,"Heavy pink/magenta — highly desirable standard phase.","high"),
 "Phase 1":(6,"Pink and black mix — solid standard phase.","medium"),
 "Phase 3":(7,"Blue, black and pink — least pink standard phase.","medium"),
}
GAMMA_PHASES={
 "Emerald":(1,"Deep green 'gem' phase — the rarest and most valuable Gamma Doppler.","extreme"),
 "Phase 1":(2,"Most green/gold — the most sought standard Gamma phase.","high"),
 "Phase 4":(3,"Green with black — desirable.","high"),
 "Phase 2":(4,"Green and black mix.","medium"),
 "Phase 3":(5,"Least green.","medium"),
}
def build_doppler(family, finish, prefix, phase_map, path):
    weapons=sorted(set(base(s["n"]) for s in skins if s["n"].startswith(prefix)))
    entries=[]
    for w in weapons:
        rows=[s for s in skins if s["n"].startswith(f"{w} | {finish} (")]
        if not rows: continue
        r0=rows[0]; phases=[]
        for s in rows:
            ph=s["n"].split("(")[1].rstrip(")").strip()
            rank,note,prem=phase_map.get(ph,(50,"",""))
            phases.append({"rank":rank,"label":ph,"paint_index":s["p"],"note":note,"premium":prem,
                           "csfloat_search":csf(s["d"],s["p"])})
        phases.sort(key=lambda p:p["rank"])
        entries.append({
          "id":slug(family,w),"finish":finish,"finish_family":family,
          "weapon":w,"def_index":r0["d"],"category":r0["c"],
          "float_caps":{"min":r0["mn"],"max":r0["mx"]},"wears":wears_for(r0["mn"],r0["mx"]),
          "pattern_basis":"paint_index (phase)",
          "description":f"{w} {finish} — the phase is identified by paint_index (differs per knife), not paint seed.",
          "phases":phases,"origin":origin_of(f"{w} | {finish}"),
          "links":{"steam_search":steam(f"{w} | {finish}"),"csfloat_search":csf(r0["d"],None)},
          "confidence":"verified","phase_ordering_confidence":"community",
          "sources":["catalog.json (csfloat.com/api/v1/schema)"]})
    write(path,{"finish_family":family,"finish":finish,"pattern_basis":"paint_index (phase)",
      "description":f"{finish} phases by knife. Phase is set by paint_index (per-knife) — taken from catalog.json.",
      "count":len(entries),"entries":entries})
    return len(entries)

# ════════════════════════════════════════════════════════
#  STRUCTURAL FAMILIES (fade %, marble F&I, slaughter, CW, heat)
#  — real weapons + real indices from catalog; grade STRUCTURE described.
#    Seeds flagged seeds_pending (never fabricated).
# ════════════════════════════════════════════════════════
FADE_BANDS=[("100% Fade","Full gradient across the whole surface — the most valuable.","extreme"),
 ("99% Fade","Near-perfect coverage.","very high"),("98% Fade","","high"),("97% Fade","","high"),
 ("95% Fade","","medium"),("90% Fade","","medium"),("85% Fade","","low"),("80% Fade","Minimum recognised fade grade.","low")]
MARBLE_GRADES=[("Max Fire & Ice","Red & blue only, no yellow, balanced — the top grade (knife-specific).","extreme"),
 ("Fire & Ice","Red+blue dominant, minimal yellow.","very high"),("Fake Fire & Ice","Reads as F&I from one side only.","high"),
 ("Ice & Fire","Blue-then-red ordering variant.","high"),("Blue Tip","Blue concentrated at the tip.","medium"),
 ("Red Tip","Red concentrated at the tip.","medium"),("Tricolour / Fade","Balanced red/blue/yellow marbling.","low")]
SLAUGHTER_PATTERNS=[("Diamond","A clean diamond formation — top Slaughter pattern.","very high"),
 ("Heart","A heart-shaped marbling.","very high"),("Angel","Angel/wings-like formation.","high"),
 ("Phoenix","Phoenix-like formation.","high"),("Web","Web-like marbling.","medium")]
CW_PATTERNS=[("Tier 1 — Centred Web","A full web centred on the main visible face.","very high"),
 ("Tier 2 — Clean Web","Good coverage, slightly off-centre.","high"),
 ("Tier 3 — Back / Partial Web","Web on the back or only partial.","medium")]
HEAT_GRADES=[("Gold Heavy","Slide/blade dominated by gold.","very high"),("Blue Heavy","Dominated by blue.","high"),
 ("Purple","Strong purple presence.","high"),("Mixed","Balanced mix of tones.","medium")]

def build_structural(family, finish, grades, path, note):
    rows=[s for s in skins if s["n"].endswith(f"| {finish}") and s["c"]!="gloves"]
    entries=[]
    for s in sorted(rows,key=lambda x:(x["c"]!="gun",x["n"])):
        w=base(s["n"])
        tiers=[{"rank":i,"label":g[0],"seeds":[],"count":0,"seeds_complete":False,"note":g[1],"premium":g[2]}
               for i,g in enumerate(grades,1)]
        entries.append({
          "id":slug(family,w),"finish":finish,"finish_family":family,
          "weapon":w,"def_index":s["d"],"paint_index":s["p"],"category":s["c"],
          "float_caps":{"min":s["mn"],"max":s["mx"]},"wears":wears_for(s["mn"],s["mx"]),
          "pattern_basis":"paint_seed","description":f"{w} {finish}. {note}",
          "tiers":tiers,"origin":origin_of(s["n"]),
          "links":{"steam_search":steam(s["n"]),"csfloat_search":csf(s["d"],s["p"])},
          "confidence":"community","sources":[]})
    write(path,{"finish_family":family,"finish":finish,"pattern_basis":"paint_seed",
      "seed_url_template":"https://csfloat.com/search?category=1&type=buy_now&def_index={def_index}&paint_index={paint_index}&paint_seed={seed}",
      "description":f"{finish} — {note} Grade structure listed for every {finish} weapon; exact seed lists to be sourced.",
      "count":len(entries),"entries":entries})
    return len(entries)

def build_fade():
    """Fade % is DETERMINISTIC from the paint seed (Valve's open-sourced algorithm).
    We fill exact seed lists per % band using the community-standard calculator's
    pre-generated data (covers every Fade weapon incl. M4A1-S/AWP). 100% = the
    single best seed; we list seeds for 95-100% (the range collectors track)."""
    calc = {}
    cp = os.path.join(HERE, "_fade_calc.json")
    if os.path.exists(cp): calc = json.load(open(cp, encoding="utf-8"))
    BANDS=[(100,"100% Fade","extreme"),(99,"99% Fade","very high"),(98,"98% Fade","high"),
           (97,"97% Fade","high"),(96,"96% Fade","medium"),(95,"95% Fade","medium")]
    rows=[s for s in skins if s["n"].endswith("| Fade") and s["c"]!="gloves"]
    entries=[]
    for s in sorted(rows,key=lambda x:(x["c"]!="gun",x["n"])):
        w=base(s["n"]); wc=calc.get(w)
        tiers=[]; crown=None; conf="seeds_pending"; srcs=[]
        if wc:
            pct={int(k):v["percentage"] for k,v in wc.items()}
            crown=max(pct, key=lambda k: pct[k])
            conf="verified"
            srcs=["https://github.com/chescos/csgo-fade-percentage-calculator","https://github.com/Helyux/cs2fade"]
            for rank,(lo,label,prem) in enumerate(BANDS,1):
                band=sorted([k for k,p in pct.items() if math.floor(p)==lo], key=lambda k:-pct[k])
                note=f"#{crown} is the single 100.0% fade." if (lo==100 and band) else ""
                tiers.append({"rank":rank,"label":label,"seeds":band,"count":len(band),
                              "seeds_complete":True,"note":note,"premium":prem})
            below=[k for k,p in pct.items() if p<95]
            tiers.append({"rank":7,"label":"Below 95%","seeds":[],"count":0,"seeds_complete":True,
                          "note":f"{len(below)} seeds from 80–95% — lower fades, not individually tracked.","premium":"low"})
        else:
            for rank,(lo,label,prem) in enumerate(BANDS,1):
                tiers.append({"rank":rank,"label":label,"seeds":[],"count":0,"seeds_complete":False,"note":"","premium":prem})
        entries.append({
          "id":slug("fade",w),"finish":"Fade","finish_family":"fade",
          "weapon":w,"def_index":s["d"],"paint_index":s["p"],"category":s["c"],
          "float_caps":{"min":s["mn"],"max":s["mx"]},"wears":wears_for(s["mn"],s["mx"]),
          "pattern_basis":"paint_seed","crown_seed":crown,
          "description":f"{w} Fade — the fade % is computed from the paint seed via Valve's algorithm; 100% is the single best seed. Seeds listed for the 95-100% range.",
          "tiers":tiers,"origin":origin_of(s["n"]),
          "links":{"steam_search":steam(s["n"]),"csfloat_search":csf(s["d"],s["p"])},
          "confidence":conf,"sources":srcs})
    write("patterns/fade.json",{"finish_family":"fade","finish":"Fade","pattern_basis":"paint_seed",
      "seed_url_template":"https://csfloat.com/search?category=1&type=buy_now&def_index={def_index}&paint_index={paint_index}&paint_seed={seed}",
      "description":"Fade % by paint seed, computed from Valve's algorithm (chescos / Helyux fade calculator). 100% = single best seed; exact seeds listed for 95-100%.",
      "count":len(entries),"entries":entries})
    return len(entries)

# ════════════════════════════════════════════════════════
#  MARBLE FADE  (paint-seed pattern tiers, from the community guide)
#  Fire & Ice knives → ranked "Nth Max" Fire & Ice seed lists.
#  Tip knives        → Max Red/Blue/Orange/Yellow-tip tiers + fakes.
#  Seeds are real & sourced; 3 knives without guide data stay structural.
# ════════════════════════════════════════════════════════
# Knives whose guide section labelled the tip COLOURS ambiguously (an empty
# "Max Red Tip" header followed by unlabelled tier groups). Their seeds and
# quality ranking are exact; the colour names are approximate — flagged so.
MARBLE_APPROX = {"M9 Bayonet","Stiletto Knife","Ursus Knife","Falchion Knife","Bowie Knife"}
MARBLE_GUIDE  = "Community Marble Fade Fire & Ice / max-tip pattern guide (per-knife seed lists)"
# The only knives that can show a TRUE Fire & Ice (Karambit/Bayonet/Flip/Gut, all
# sharing #412 as #1 Max) plus Talon (near-F&I, #763) — seed lists cross-checked
# against multiple independent public tier lists, so they carry "verified".
MARBLE_VERIFIED = {"Karambit","Bayonet","Flip Knife","Gut Knife","Talon Knife"}
MARBLE_SRC_VERIFIED = [MARBLE_GUIDE,
  "https://hellcase.com/blog/skinopedia/karambit-marble-fade-fire-and-ice-patterns/",
  "https://csgoskins.gg/blog/flip-knife-marble-fade-fire-and-ice-seed-patterns",
  "https://skin.land/blog/marble-fade-talon-knife-fire-and-ice-pattern-tier-list/"]
MARBLE_SRC_SOURCED = [MARBLE_GUIDE,
  "https://steamcommunity.com/sharedfiles/filedetails/?id=3339886623"]

def marble_premium(label):
    l = label.lower()
    m = re.search(r"(\d+)(?:st|nd|rd|th)\s+max", l)
    if "fire & ice" in l and m:
        n = int(m.group(1))
        return "extreme" if n <= 2 else ("very high" if n <= 5 else "high")
    if "fire & ice" in l: return "very high"      # unnumbered F&I
    if "fake" in l:       return "low"
    if "other bta" in l:  return "low"
    if "red tip" in l:    return "very high"
    if "blue tip" in l:   return "high"
    if "orange tip" in l: return "medium"
    if "yellow tip" in l: return "medium"
    return "medium"

def build_marble():
    mf = {}
    mp = os.path.join(HERE, "_marble_fade.json")
    if os.path.exists(mp): mf = json.load(open(mp, encoding="utf-8"))
    rows=[s for s in skins if s["n"].endswith("| Marble Fade") and s["c"]!="gloves"]
    # See build_motif_family: skins with real seed tiers in guide_patterns must
    # not also emit a seeds_pending placeholder here (two cards, one skin).
    covered=guide_pattern_names()
    entries=[]; sourced=0
    for s in sorted(rows,key=lambda x:(x["c"]!="gun",x["n"])):
        if s["n"] in covered: continue
        w=base(s["n"]); data=mf.get(w)
        tiers=[]; crown=None; conf="seeds_pending"; note_extra=""
        if data:
            # dedupe seeds across tiers (validator: a seed lives in ONE tier —
            # its highest-ranked/best identity). Drop tiers fully absorbed.
            raw=dedupe_tiers([(t["label"], t["seeds"], True) for t in sorted(data,key=lambda t:t["rank"])])
            absorbed=[]
            rank=1
            for (label,seeds,complete),orig in zip(raw,sorted(data,key=lambda t:t["rank"])):
                if not seeds and orig["seeds"]:
                    absorbed.append(label); continue           # fully shared with a higher tier
                tiers.append({"rank":rank,"label":label,"seeds":seeds,"count":len(seeds),
                              "seeds_complete":True,"note":"","premium":marble_premium(label)})
                rank+=1
            if tiers and tiers[0]["count"]==1: crown=tiers[0]["seeds"][0]   # single best (Fire&Ice knives)
            conf="verified" if w in MARBLE_VERIFIED else "sourced"; sourced+=1
            is_fi=any("Fire & Ice" in t["label"] for t in tiers)
            if is_fi:
                desc=(f"{w} Marble Fade — the coveted 'Fire & Ice' patterns (red & blue with no yellow "
                      f"reaching the tip) are set by the paint seed. Tiers ranked best-first"
                      + (f"; #{crown} is the #1 'Max' Fire & Ice." if crown else "."))
            else:
                desc=(f"{w} Marble Fade — graded by which colour reaches the tip "
                      f"(Red → Blue → Orange → Yellow, best to least) plus 'Fake' look-alikes; "
                      f"all set by the paint seed.")
            if absorbed:
                desc+=(" Note: the back/other side of the top tier reads as "
                       + ", ".join(f"'{a}'" for a in absorbed) + " (same seeds).")
            if w in MARBLE_APPROX:
                note_extra=(" The guide labelled this knife's tip COLOURS ambiguously; the seeds and their "
                            "quality ranking are exact, the colour names are a best-effort read.")
        else:
            tiers=[{"rank":i,"label":g[0],"seeds":[],"count":0,"seeds_complete":False,"note":g[1],"premium":g[2]}
                   for i,g in enumerate(MARBLE_GRADES,1)]
            desc=f"{w} Marble Fade. Named grades (Fire & Ice etc.) are set by the paint seed; per-seed lists for this knife are not in the guide yet."
        entries.append({
          "id":slug("marble_fade",w),"finish":"Marble Fade","finish_family":"marble_fade",
          "weapon":w,"def_index":s["d"],"paint_index":s["p"],"category":s["c"],
          "float_caps":{"min":s["mn"],"max":s["mx"]},"wears":wears_for(s["mn"],s["mx"]),
          "pattern_basis":"paint_seed","crown_seed":crown,
          "description":desc+note_extra,"tiers":tiers,"origin":origin_of(s["n"]),
          "links":{"steam_search":steam(s["n"]),"csfloat_search":csf(s["d"],s["p"])},
          "confidence":conf,
          "sources":((MARBLE_SRC_VERIFIED if w in MARBLE_VERIFIED else MARBLE_SRC_SOURCED) if data else [])})
    write("patterns/marble_fade.json",{"finish_family":"marble_fade","finish":"Marble Fade","pattern_basis":"paint_seed",
      "seed_url_template":"https://csfloat.com/search?category=1&type=buy_now&def_index={def_index}&paint_index={paint_index}&paint_seed={seed}",
      "description":"Marble Fade patterns by paint seed. 'Fire & Ice' (no yellow at the tip) is the grail on some knives; "
                    "others are graded by which colour reaches the tip. Seed lists are per-knife (from the community pattern guide); "
                    f"{sourced} knives carry full seed data, the rest list the grade structure.",
      "count":len(entries),"entries":entries})
    return len(entries)

# ════════════════════════════════════════════════════════
#  GEM-PATTERN FAMILIES from the user-supplied guide scrape
#  (Aphrodite / Heat Treated tiers, Kami named patterns).
#  Aphrodite + Heat Treated use the "case hardening" paint style, so their
#  TOP tiers occupy the same seed space (verified: Desert Eagle's top blue
#  gems are a strict subset of Aphrodite's & Five-SeveN's) while the lower
#  colour categories are ranked per-skin.
# ════════════════════════════════════════════════════════
MORE = {}
_mp = os.path.join(HERE, "_more_patterns.json")
if os.path.exists(_mp): MORE = json.load(open(_mp, encoding="utf-8"))
MORE_SRC = "Community gem-pattern guides (user-supplied scrape: morepatterns.txt)"

def gem_premium(label):
    l = label.lower()
    if "#1" in l:            return "extreme"
    if "#2" in l:            return "very high"
    if "pink gem" in l and "top pink" not in l: return "extreme"
    if "blue gem" in l:
        for n, p in ((" rank 1", "very high"), (" rank 2", "high"), (" rank 3", "medium"),
                     (" rank 4", "medium"), (" rank 5", "low")):
            if n in l: return p
        return "very high"
    if "purple" in l:        return "high"
    if "top pink line" in l: return "high"
    if "gold" in l:          return "medium"
    if "bronze" in l:        return "low"
    if "dust" in l:          return "low"
    return "medium"

def build_gem_family(family, finish, path, blurb, basis_note):
    """Tier-based gem families whose seeds come from _more_patterns.json.
    Catalog skins of this finish with no guide data stay structural."""
    rows = [s for s in skins if s["n"].endswith(f"| {finish}") and s["c"] != "gloves"]
    entries, sourced = [], 0
    for s in sorted(rows, key=lambda x: (x["c"] != "gun", x["n"])):
        w = base(s["n"]); data = MORE.get(s["n"])
        tiers = []; crown = None; conf = "seeds_pending"; desc = f"{w} {finish}. {basis_note}"
        if data and data.get("kind") == "tiers":
            raw = dedupe_tiers([(t["label"], t["seeds"], True)
                                for t in sorted(data["tiers"], key=lambda t: t["rank"])])
            rank = 1
            for label, seeds, _ in raw:
                if not seeds: continue
                tiers.append({"rank": rank, "label": label, "seeds": seeds, "count": len(seeds),
                              "seeds_complete": True, "note": "", "premium": gem_premium(label)})
                rank += 1
            if tiers and tiers[0]["count"] == 1: crown = tiers[0]["seeds"][0]
            conf = "sourced"; sourced += 1
            desc = (f"{w} {finish} — {basis_note} Tiers are listed best-first"
                    + (f"; #{crown} is the single best pattern." if crown else ".")
                    + (" " + data.get("note", "") if data.get("note") else ""))
        else:
            for i, g in enumerate(HEAT_GRADES, 1):
                tiers.append({"rank": i, "label": g[0], "seeds": [], "count": 0,
                              "seeds_complete": False, "note": g[1], "premium": g[2]})
            desc += " Per-seed lists for this skin are not in the guide yet."
        entries.append({
          "id": slug(family, w), "finish": finish, "finish_family": family,
          "weapon": w, "def_index": s["d"], "paint_index": s["p"], "category": s["c"],
          "float_caps": {"min": s["mn"], "max": s["mx"]}, "wears": wears_for(s["mn"], s["mx"]),
          "pattern_basis": "paint_seed", "crown_seed": crown,
          "description": desc, "tiers": tiers, "origin": origin_of(s["n"]),
          "links": {"steam_search": steam(s["n"]), "csfloat_search": csf(s["d"], s["p"])},
          "confidence": conf, "sources": ([MORE_SRC] if data else [])})
    write(path, {"finish_family": family, "finish": finish, "pattern_basis": "paint_seed",
      "seed_url_template": "https://csfloat.com/search?category=1&type=buy_now&def_index={def_index}&paint_index={paint_index}&paint_seed={seed}",
      "description": blurb + f" {sourced} of {len(entries)} carry full seed data.",
      "count": len(entries), "entries": entries})
    return len(entries)

# ════════════════════════════════════════════════════════
#  SLAUGHTER — per-knife motif tiers (Diamond / Heart / Angel / Phoenix …)
#  Seeds are NEVER copied between knife models: measured overlap is 7/7 between
#  Bayonet and Flip (similar blade UV) but ZERO between Bayonet/Flip and
#  Karambit, Falchion or Butterfly, so a Diamond seed on one knife implies
#  nothing on another. Knives with only a documented HIERARCHY get the real
#  motif order with no seeds; knives with nothing keep the generic structure.
# ════════════════════════════════════════════════════════
SLAUGHTER_SRC = "Community Slaughter pattern guides (user-supplied research, cross-checked)"
SLAUGHTER_GUIDES = {
 "Flip Knife": "https://steamcommunity.com/sharedfiles/filedetails/?id=3572572686",
 "Bayonet":    "https://steamcommunity.com/sharedfiles/filedetails/?id=3580332424",
 "Karambit":   "https://steamcommunity.com/sharedfiles/filedetails/?id=3599271558",
}
SLAUGHTER_GENERAL = "https://steamcommunity.com/sharedfiles/filedetails/?id=2566200984"

def slaughter_premium(label, pos):
    """The MOTIF sets a base rarity, then the tier/qualifier demotes from it —
    keying straight off keywords scored a motif's Tier 1 and Tier 2 identically."""
    l = label.lower()
    LV = ["extreme", "very high", "high", "medium", "low"]
    if "candidate" in l:                              return "low"
    if "legendary" in l or "double heart" in l:       b = 0
    elif "diamond + heart" in l or "lozenge" in l:    b = 1
    elif "angel" in l or "phoenix" in l:              b = 1
    elif "diamond" in l:                              b = 1
    elif "named patterns" in l:                       b = 1
    elif "heart" in l:                                b = 2
    elif "dogbone" in l or "helmet" in l:             b = 3
    else:                                             b = 2
    if re.search(r"\btier\s*2\b", l):                     b += 1
    if re.search(r"\btier\s*3\b", l) or "partial" in l:   b += 2
    if "smaller" in l or "all documented" in l:           b += 2
    if "older guide" in l:                                b += 1
    return LV[min(b, 4)]

def crimson_premium(label, pos):
    """Web COUNT sets the base, then tier/qualifier demotes — a badly clipped
    triple can be worse than a clean double, so count alone is not the ranking."""
    l = label.lower()
    LV = ["extreme", "very high", "high", "medium", "low"]
    # "notable" first: a label like "#280 … (not a triple)" contains the word
    # "triple" and would otherwise be scored as one.
    if "notable" in l:                                    b = 2
    elif "fake triple" in l:                              b = 2
    elif "triple" in l:                                   b = 0
    elif "double" in l:                                   b = 1
    elif "centred" in l or "centered" in l:               b = 1
    elif "single" in l:                                   b = 2
    else:                                                 b = 2
    if "other" in l:                                      b += 1
    if re.search(r"\btier\s*2\b", l):                     b += 1
    if re.search(r"\btier\s*3\b", l):                     b += 2
    return LV[min(b, 4)]

def build_motif_family(family, finish, datafile, fallback_grades, premium_fn,
                       guides, general_src, motifs, src_label, blurb):
    """Shared builder for the motif families (Slaughter, Crimson Web): per-knife
    tiers where available, the documented motif ranking where only that exists,
    and the generic structure otherwise. Seeds are never copied between knives."""
    data = {}
    sp = os.path.join(HERE, datafile)
    if os.path.exists(sp): data = json.load(open(sp, encoding="utf-8"))
    rows = [s for s in skins if s["n"].endswith(f"| {finish}") and s["c"] != "gloves"]
    # Same guard build_gloves() uses: once a skin has real seed tiers in
    # guide_patterns, this family must NOT also emit its seeds_pending
    # placeholder, or the same skin renders as two cards — one seeded, one
    # "needs seeds".
    covered = guide_pattern_names()
    entries, seeded = [], 0
    for s in sorted(rows, key=lambda x: x["n"]):
        if s["n"] in covered: continue
        w = base(s["n"]); d = data.get(w, {})
        conf = d.get("confidence", "seeds_pending")
        tiers, crown, rank = [], None, 1
        # A knife can have BOTH: a documented ranking (no seeds published) AND a
        # few individually observed seeds. Show the ranking first, then the
        # observed examples — an earlier version let seeds hide the hierarchy.
        for h in d.get("hierarchy", []):
            tiers.append({"rank":rank, "label":h["label"], "seeds":[], "count":0,
                          "seeds_complete":False,
                          "note":"Ranking is documented; exact seeds are not published yet.",
                          "premium":h["premium"]})
            rank += 1
        if d.get("tiers"):
            raw = dedupe_tiers([(t["label"], t["seeds"], True) for t in d["tiers"]])
            first = len(tiers)
            for label, sd, _ in raw:
                if not sd: continue
                rec = {"rank":rank, "label":label, "seeds":sd, "count":len(sd),
                       "seeds_complete":True, "note":"", "premium":premium_fn(label, rank - first)}
                if d.get("named"):
                    nm = {str(x): d["named"][str(x)] for x in sd if str(x) in d["named"]}
                    if nm: rec["seed_names"] = nm
                tiers.append(rec); rank += 1
            if tiers and tiers[first:] and tiers[first]["count"] == 1 and not d.get("hierarchy"):
                crown = tiers[first]["seeds"][0]
            seeded += 1
        if d.get("tiers") and d.get("hierarchy"):
            desc = (f"{w} {finish} — the RANKING below is documented but its seed tables are not "
                    f"published; a few individually observed seeds are listed under it.")
        elif d.get("tiers"):
            desc = (f"{w} {finish} — the {motifs} and how well it is placed are set by the "
                    f"paint seed. Tiers best-first.")
        elif d.get("hierarchy"):
            desc = (f"{w} {finish} — the RANKING below is documented, but no trustworthy "
                    f"seed-by-seed list exists for this knife yet.")
        else:
            tiers = [{"rank":i, "label":g[0], "seeds":[], "count":0, "seeds_complete":False,
                      "note":g[1], "premium":g[2]} for i, g in enumerate(fallback_grades, 1)]
            desc = f"{w} {finish}. Placement is set by the paint seed; no seed list sourced yet."
        if d.get("note"): desc += " " + d["note"]
        srcs = []
        if d.get("tiers") or d.get("hierarchy"):
            srcs = [src_label]
            if w in guides: srcs.append(guides[w])
            elif d.get("tiers") and general_src: srcs.append(general_src)
        entries.append({
          "id":slug(family, w), "finish":finish, "finish_family":family,
          "weapon":w, "def_index":s["d"], "paint_index":s["p"], "category":s["c"],
          "float_caps":{"min":s["mn"],"max":s["mx"]}, "wears":wears_for(s["mn"],s["mx"]),
          "pattern_basis":"paint_seed", "crown_seed":crown,
          "description":desc, "tiers":tiers, "origin":origin_of(s["n"]),
          "links":{"steam_search":steam(s["n"]),"csfloat_search":csf(s["d"],s["p"])},
          "confidence":conf, "sources":srcs})
    write(f"patterns/{family}.json", {"finish_family":family, "finish":finish,
      "pattern_basis":"paint_seed",
      "seed_url_template":"https://csfloat.com/search?category=1&type=buy_now&def_index={def_index}&paint_index={paint_index}&paint_seed={seed}",
      "description":(blurb + f" {seeded} of {len(entries)} weapons have published seed lists; the rest "
                     "show the documented ranking only. Seeds are never shared between knife models — "
                     "the texture is shared but each knife's UV layout differs."),
      "count":len(entries), "entries":entries})
    return len(entries)

CW_SRC = "Community Crimson Web pattern guides (user-supplied research, cross-checked)"
CW_GUIDES = {
 "M9 Bayonet": "https://steamcommunity.com/sharedfiles/filedetails/?id=2973876979",
 "Karambit":   "https://steamcommunity.com/sharedfiles/filedetails/?id=2980565820",
}
# knives whose only data is the collector-showcase observation
_CW_OBS = "https://steamcommunity.com/sharedfiles/filedetails/?id=2555653869"
for _k in ("Bayonet","Bowie Knife","Huntsman Knife","Falchion Knife","Paracord Knife",
           "Shadow Daggers","Skeleton Knife","Stiletto Knife","Survival Knife","Talon Knife",
           "Ursus Knife","Gut Knife","Navaja Knife","Classic Knife","Nomad Knife"):
    CW_GUIDES.setdefault(_k, _CW_OBS)

def build_slaughter():
    return build_motif_family(
      "slaughter", "Slaughter", "_slaughter_patterns.json", SLAUGHTER_PATTERNS,
      slaughter_premium, SLAUGHTER_GUIDES, SLAUGHTER_GENERAL,
      "motif (Diamond, Diamond + Heart, Heart, Angel, Phoenix, Dogbone)",
      SLAUGHTER_SRC,
      "Slaughter motifs by paint seed, per knife.")

def build_crimson_web():
    return build_motif_family(
      "crimson_web", "Crimson Web", "_crimson_web_patterns.json", CW_PATTERNS,
      crimson_premium, CW_GUIDES, None,
      "number of real web centres (Triple / Double / Single) and how well they are centred",
      CW_SRC,
      "Crimson Web patterns by paint seed, per knife. Web COUNT alone is not the ranking — a "
      "clipped Triple can be worse than a clean Double, and on small blades like the Karambit a "
      "big centred Single often beats a cramped Double.")

def build_kami():
    """Kami patterns are catalogued by what they LOOK like (community names),
    not ranked by quality — so they live in one tier with per-seed names."""
    rows = [s for s in skins if s["n"].endswith("| Kami")]
    # See build_motif_family: guide_patterns wins where it has real seeds.
    covered = guide_pattern_names()
    entries, sourced = [], 0
    for s in sorted(rows, key=lambda x: x["n"]):
        if s["n"] in covered: continue
        w = base(s["n"]); data = MORE.get(s["n"])
        tiers = []; conf = "seeds_pending"
        desc = f"{w} Kami — collectors track individual paint seeds by the shape the pattern forms."
        if data and data.get("kind") == "named":
            named = sorted(data["named"], key=lambda x: x[0])
            tiers = [{"rank": 1, "label": "Named patterns", "seeds": [n for n, _ in named],
                      "count": len(named), "seeds_complete": True,
                      "seed_names": {str(n): nm for n, nm in named if nm},
                      "note": data.get("note", ""), "premium": "high"}]
            conf = "community"; sourced += 1
            desc += f" {len(named)} catalogued patterns, {sum(1 for _, nm in named if nm)} with a community name."
        else:
            tiers = [{"rank": 1, "label": "Named patterns", "seeds": [], "count": 0,
                      "seeds_complete": False, "note": "Pattern list for this weapon not sourced yet.", "premium": ""}]
            desc += " Its pattern list is not in the guide yet."
        entries.append({
          "id": slug("kami", w), "finish": "Kami", "finish_family": "kami",
          "weapon": w, "def_index": s["d"], "paint_index": s["p"], "category": s["c"],
          "float_caps": {"min": s["mn"], "max": s["mx"]}, "wears": wears_for(s["mn"], s["mx"]),
          "pattern_basis": "paint_seed (named pattern)", "crown_seed": None,
          "description": desc, "tiers": tiers, "origin": origin_of(s["n"]),
          "links": {"steam_search": steam(s["n"]), "csfloat_search": csf(s["d"], s["p"])},
          "confidence": conf, "sources": ([MORE_SRC] if data else [])})
    write("patterns/kami.json", {"finish_family": "kami", "finish": "Kami", "pattern_basis": "paint_seed (named pattern)",
      "seed_url_template": "https://csfloat.com/search?category=1&type=buy_now&def_index={def_index}&paint_index={paint_index}&paint_seed={seed}",
      "description": "Kami paint seeds catalogued by the shape the pattern forms (community names), not ranked by quality.",
      "count": len(entries), "entries": entries})
    return len(entries)

# ════════════════════════════════════════════════════════
#  COLLECTOR FILES (curated, community confidence)
# ════════════════════════════════════════════════════════
def cat_lookup(full):  # returns skin dict or None
    return by_name.get(full)

def build_float_sensitive():
    # (full_name, [(label, note)]) — float, not seed, drives value
    FS=[("AK-47 | Fire Serpent",[("FN < 0.04","Richest reds; the cleanest serpent."),("FN 0.04-0.07","Still strong.")]),
        ("AK-47 | Wild Lotus",[("FN < 0.04","Cleanest lotus petals.")]),
        ("M4A4 | Howl",[("FN (< 0.07)","Full colour saturation; contraband."),("MW","Very clean.")]),
        ("AWP | Dragon Lore",[("FN < 0.03","Vivid dragon; pristine."),("Any FN","Colour pops most low-float.")]),
        ("AWP | Gungnir",[("FN low","Deep blues cleanest low-float.")]),
        ("Desert Eagle | Blaze",[("FN < 0.04","No pattern variation — float is everything.")]),
        ("M4A1-S | Hyper Beast",[("FN low","Sharpest linework and colour.")]),
        ("M4A1-S | Printstream",[("FN < 0.02","Pearlescent intensity peaks near 0.")]),
        # Glock-18 | Fade deliberately NOT here: this family asserts "value is
        # driven by FLOAT, not paint seed", which is false for a Fade — the fade
        # % is computed FROM the seed, and it already has 261 seeds in `fade`.
        # Listing it here rendered it a second time as "not seed-based".
        ("AWP | Asiimov",[("MW / low FT","Black scope + clean white body.")]),
        ("AK-47 | Vulcan",[("FN < 0.03","Bluest, cleanest.")]),
        ("AK-47 | Hydroponic",[("FN low","Crisp lines.")]),
        ("USP-S | Kill Confirmed",[("FN low","Sharp linework.")])]
    entries=[]
    for full,tiers in FS:
        s=cat_lookup(full)
        if not s: continue
        w=base(full)
        entries.append({"id":slug("float",full),"finish":full.split(" | ")[1],"finish_family":"float_sensitive",
          "weapon":w,"def_index":s["d"],"paint_index":s["p"],"category":s["c"],
          "float_caps":{"min":s["mn"],"max":s["mx"]},"wears":wears_for(s["mn"],s["mx"]),
          "pattern_basis":"float","description":f"{full} — value is driven by FLOAT (wear), not paint seed.",
          "tiers":[{"rank":i,"label":t[0],"seeds":[],"count":0,"seeds_complete":True,"note":t[1],"premium":""} for i,t in enumerate(tiers,1)],
          "origin":origin_of(full),"links":{"steam_search":steam(full),"csfloat_search":csf(s["d"],s["p"])},
          "confidence":"community","sources":[]})
    write("collectors/float_sensitive.json",{"finish_family":"float_sensitive","pattern_basis":"float",
      "description":"Skins where FLOAT (not paint seed) drives collector value — lower float = cleaner/rarer.",
      "count":len(entries),"entries":entries})
    return len(entries)

def guide_pattern_names():
    """Skins that build_guide_patterns() will cover with real seeds.

    Read straight from its source files so other builders can defer to it
    without depending on build order."""
    names=set()
    for f in ("_scraped_patterns.json","_user_patterns.json"):
        p=os.path.join(HERE,f)
        if os.path.exists(p): names |= set(json.load(open(p,encoding="utf-8")))
    return names

def build_gloves():
    # These are hand-written PLACEHOLDER grades with no seeds. Once a glove has
    # real seed tiers in guide_patterns the placeholder must not also be emitted,
    # or the same skin renders as two cards — one seeded, one "needs seeds".
    covered=guide_pattern_names()
    G=[("Specialist Gloves | Crimson Kimono",[("Full Red Right Hand","Right panel fully red."),("Full Red Left Hand","Left panel fully red."),("Max Red Pair","Both hands maximally red — the grail.")]),
       ("Sport Gloves | Pandora's Box",[("Perfect knuckles","No black wear on knuckles."),("Minimal black wear","Clean overall."),("Symmetric purple","Even purple swirl both hands.")]),
       ("Sport Gloves | Vice",[("Pink dominance","Pink-heavy panels."),("Blue dominance","Blue-heavy panels."),("Clean knuckles","No black fingertips.")]),
       ("Specialist Gloves | Emerald Web",[("Centred web","Web centred on the panel."),("Double web","Two clear webs."),("Large web","Oversized web coverage.")]),
       ("Sport Gloves | Amphibious",[("Blue dominance","Blue-heavy."),("Clean knuckles","Minimal wear.")]),
       ("Hand Wraps | Cobalt Skulls",[("Clean skulls","Sharp blue skull detail, low float.")]),
       ("Specialist Gloves | Fade",[("Full fade panels","Maximum fade coverage.")])]
    entries=[]
    for full,grades in G:
        if full in covered: continue          # superseded by real seed tiers
        s=cat_lookup(full)
        if not s: continue
        w=base(full)
        entries.append({"id":slug("gloves",full),"finish":full.split(" | ")[1],"finish_family":"gloves",
          "weapon":w,"def_index":s["d"],"paint_index":s["p"],"category":"gloves",
          "float_caps":{"min":s["mn"],"max":s["mx"]},"wears":wears_for(s["mn"],s["mx"]),
          "pattern_basis":"pattern","description":f"{full} — graded by pattern placement/colour dominance (community terms).",
          "tiers":[{"rank":i,"label":g[0],"seeds":[],"count":0,"seeds_complete":False,"note":g[1],"premium":""} for i,g in enumerate(grades,1)],
          "origin":origin_of(full),"links":{"steam_search":steam(full),"csfloat_search":csf(s["d"],s["p"])},
          "confidence":"community","sources":[]})
    write("collectors/gloves.json",{"finish_family":"gloves","pattern_basis":"pattern",
      "description":"Glove pattern grades — collectors grade by colour dominance / knuckle cleanliness / web placement (subjective community terms).",
      "count":len(entries),"entries":entries})
    return len(entries)

def build_stickers():
    # notable high-value stickers by market_hash_name -> sticker_index from catalog
    st_by_name={s["n"]:s for s in catalog["stickers"]}
    # (name, note) — confirmed to exist in catalog; the legendary Kato team holos
    # are represented by their (Gold) autograph / event variants in the schema.
    NOTABLE=[("Sticker | Katowice 2014 (Holo)","Event holo from the birthplace of stickers — legendary, extremely valuable unscraped."),
      ("Sticker | Katowice 2014 (Foil)","Kato 2014 foil — top-tier collector sticker."),
      ("Sticker | Katowice 2014","Kato 2014 paper — still highly prized."),
      ("Sticker | Katowice 2015 (Holo)","Kato 2015 holo — elite collector tier."),
      ("Sticker | Katowice 2019 (Holo)","Kato 2019 holo — modern classic."),
      ("Sticker | Titan (Gold)","Titan — disbanded team, one of the most sought sticker brands."),
      ("Sticker | iBUYPOWER (Gold)","iBUYPOWER — banned team; iconic and rare."),
      ("Sticker | Vitality (Holo)","Popular modern holo."),
      ("Sticker | DreamHack 2014 (Gold)","DreamHack 2014 — early, scarce.")]
    entries=[]
    for name,note in NOTABLE:
        s=st_by_name.get(name)
        if not s: continue
        entries.append({"id":slug("sticker",name),"finish_family":"stickers","name":name,
          "sticker_index":s["s"],"category":"sticker","confidence":"community","note":note,
          "links":{"steam_search":steam(name),"csfloat_search":f"https://csfloat.com/search?type=buy_now&sticker_index={s['s']}"}})
    write("collectors/stickers.json",{"finish_family":"stickers",
      "description":"Notable high-value stickers (Katowice 2014 holos, Crown/Howl foil). Sticker index links straight to CSFloat.",
      "count":len(entries),"entries":entries})
    return len(entries)

def build_charms():
    ch_by_name={c["n"]:c for c in catalog["charms"]}
    # Most collectible charms — value driven by pattern/colourway variants (e.g. gem
    # tones) that CSFloat's schema doesn't split out, so we list the base charm and
    # note that variants exist. Only names confirmed present are included.
    NOTABLE=["Charm | Die-cast AK","Charm | Hot Howl","Charm | Semi-Precious","Charm | Baby Karat T",
      "Charm | Baby Karat CT","Charm | Diamond Dog","Charm | Lil' Squirt","Charm | Pocket AWP",
      "Charm | Titeenium AWP","Charm | Glamour Shot","Charm | That's Bananas","Charm | Disco MAC",
      "Charm | Whittle Knife","Charm | Stitch-Loaded","Charm | Backsplash","Charm | Big Kev"]
    entries=[]
    for name in NOTABLE:
        c=ch_by_name.get(name)
        if not c: continue
        entries.append({"id":slug("charm",name),"finish_family":"charms","name":name,
          "keychain_index":c["k"],"category":"charm","confidence":"community",
          "note":"Collectible charm — value varies by colourway / gem-tone variant and pattern position.",
          "links":{"steam_search":steam(name),"csfloat_search":f"https://csfloat.com/search?type=buy_now&keychain_index={c['k']}"}})
    write("collectors/charms.json",{"finish_family":"charms",
      "description":"Notable charms (gem / gold variants). Charm pattern/position grading is a newer, sparser area.",
      "count":len(entries),"entries":entries})
    return len(entries)

def build_stub(name, desc):
    write(f"collectors/{name}.json",{"finish_family":name,"description":desc,"count":0,"entries":[]})

# ════════════════════════════════════════════════════════
#  GUIDE PATTERNS — per-skin seed tiers scraped from the community
#  guides linked by the "Pattern Skins - Complete List" catalogue.
#  Categorised exactly like Aphrodite / Heat Treated: the guide author's own
#  colour/tier wording, ordered best-first, with the source guide linked.
# ════════════════════════════════════════════════════════
# SSS > SS > S > A > B > C > D — a common guide convention (Bronze Deco,
# Brake Light). SSS is the guide's single best pattern, so it ranks with "#1".
GRADE_TIER = {"sss":"extreme", "ss":"very high", "s":"high",
              "a":"medium", "b":"low", "c":"low", "d":"low"}

def scraped_premium(label, rank):
    l = label.lower()
    # Low-value categories are checked FIRST: "the best example of the commonest
    # look" is not a grail, so it must not pick up the "best"/"max" boost below.
    if re.search(r"\bcommon\b", l): return "low"        # not "uncommon"
    if "fake" in l: return "medium"
    # An explicit LOWER tier number must beat a category keyword. "Max Black —
    # Tier 3" is a third-tier entry in a category named "Max Black", not a
    # maximum of anything; without this it scored "extreme" off the word "max".
    # Read the FIRST ordinal in the label, never just any occurrence: a label
    # like "Rank 4 — as rank 3 with the flowers switched" describes rank 4 and
    # must not be scored off the "rank 3" in its own description. "rank" and
    # "tier" are the same ordinal — guides use both interchangeably.
    mo = re.search(r"\b(?:tier|rank)\s*([1-9])\b|\bt([1-3])\b", l)
    ordn = int(mo.group(1) or mo.group(2)) if mo else None
    if ordn == 2: return "high"
    if ordn == 3: return "medium"
    if ordn and ordn >= 4: return "low"
    m = re.search(r"\b(sss|ss|s|a|b|c|d)\s+tier\b", l)
    if m: return GRADE_TIER[m.group(1)]
    if ordn == 1:                                          return "very high"
    # Leftover buckets outrank the superlative for the same reason: '"Max White"
    # Patterns — OTHER BTA PATTERNS' is the dregs of the Max White group, but
    # the word "max" was scoring it "extreme". This sits BELOW the tier checks
    # so "Other T1 Patterns" still reads as the tier-1 group it belongs to.
    if "other" in l or "bta" in l or "notable" in l:       return "low"
    # Comment-derived seeds are explicitly weaker than the author's own ranking
    # and must not sit level with it. Match "unverified"/"community-reported"
    # precisely, NOT bare "community" — P2000 Oceanic's only tier is "Named
    # patterns (community names)", where community describes who NAMED them.
    if "unverified" in l or "community-reported" in l:     return "low"
    if re.search(r"#\s*1\b", l) or "best" in l or "max " in l or l.endswith(" max"): return "extreme"
    return ["very high","high","medium","low","low"][min(rank-1,4)]

USER_SRC = "User-collected pattern data (Missing-patterns-data.txt)"

def build_guide_patterns():
    data = {}
    sp = os.path.join(HERE, "_scraped_patterns.json")
    if os.path.exists(sp): data = json.load(open(sp, encoding="utf-8"))
    # Hand-collected data for skins whose guides were image-only/deleted — it is
    # curated, so it WINS over anything scraped for the same skin.
    up = os.path.join(HERE, "_user_patterns.json")
    if os.path.exists(up):
        for k, v in json.load(open(up, encoding="utf-8")).items():
            data[k] = {**v, "guide_url": USER_SRC, "guide_title": "", "user": True}
    # doppler_seeds is the purpose-built family for Doppler/Gamma phases (one
    # entry per weapon+phase, each with its own paint_index). The master-guide
    # scrape put EVERY Glock Gamma phase on one page, so it filed Phase 1/3/4
    # seeds under (Emerald) — the wrong skin. Defer to the specialised family.
    dp = os.path.join(HERE, "_doppler_patterns.json")
    dopp = set(json.load(open(dp, encoding="utf-8"))) if os.path.exists(dp) else set()
    entries = []
    for full in sorted(data):
        if full in dopp: continue
        s = by_name.get(full)
        if not s: continue
        d = data[full]
        raw = dedupe_tiers([(t["label"], t["seeds"], True)
                            for t in sorted(d["tiers"], key=lambda t: t["rank"])])
        # Rank the premium WITHIN each category, not across the whole entry —
        # parallel groups ("Blue Hives" / "Orange Hives") each start again at 1,
        # otherwise the second group's best tier gets scored as if it were last.
        # Split on either dash: hand-collected labels use ASCII "-", scraped
        # ones use "—", and matching only one silently made every label its own
        # group, pinning the whole entry at position 1.
        tiers, rank, gpos = [], 1, {}
        for label, seeds, _ in raw:
            if not seeds: continue
            g = label.split(" — ")[0]
            gpos[g] = gpos.get(g, 0) + 1
            tiers.append({"rank":rank, "label":label, "seeds":seeds, "count":len(seeds),
                          "seeds_complete":True, "note":"",
                          "premium":scraped_premium(label, gpos[g])})
            rank += 1
        if not tiers: continue
        w = base(full); crown = tiers[0]["seeds"][0] if tiers[0]["count"] == 1 else None
        entries.append({
          "id":slug("guidepat", full, str(s["p"])), "finish":full.partition(" | ")[2],
          "finish_family":"guide_patterns",
          "weapon":w, "def_index":s["d"], "paint_index":s["p"], "category":s["c"],
          "float_caps":{"min":s["mn"],"max":s["mx"]}, "wears":wears_for(s["mn"],s["mx"]),
          "pattern_basis":"paint_seed", "crown_seed":crown,
          "description":(f"{full} — paint-seed tiers "
                         + (("collected by hand for this archive"
                             + (" from the sources linked below. " if d.get("sources")
                                else " (its Steam guide was image-only or has been taken down). "))
                            if d.get("user")
                            else f"from the community guide “{d.get('guide_title','')}”. ")
                         + "Categories keep the source's own wording, ordered best-first"
                         + (f"; #{crown} is the single best pattern." if crown else ".")
                         + (f" {d['note']}" if d.get("note") else "")),
          "tiers":tiers, "origin":origin_of(full),
          "links":{"steam_search":steam(full),"csfloat_search":csf(s["d"],s["p"])},
          # hand-collected entries may carry their own real source URLs; fall
          # back to the generic label only when none were recorded
          "confidence":"sourced", "sources":(d.get("sources") or [d["guide_url"]])})
    write("patterns/guide_patterns.json", {"finish_family":"guide_patterns","finish":"Guide patterns",
      "pattern_basis":"paint_seed",
      "seed_url_template":"https://csfloat.com/search?category=1&type=buy_now&def_index={def_index}&paint_index={paint_index}&paint_seed={seed}",
      "description":("Per-skin paint-seed tiers scraped from the community pattern guides and matched to "
                     "catalog.json. Each entry keeps the guide author's own category names (gem tiers, "
                     "colour groups, 'other BTA' etc.) and links back to the guide it came from."),
      "count":len(entries), "entries":entries})
    return len(entries)

# ════════════════════════════════════════════════════════
#  DOPPLER / GAMMA DOPPLER SEED RANKINGS
#  The doppler + gamma_doppler families map PHASE -> paint_index. This adds the
#  layer underneath: which paint SEEDS are best *within* one phase (Max Pearl,
#  Max Ruby, Max Emerald ...). One entry per weapon+phase because that is one
#  real catalog skin — phases must NOT be merged, since the same seed number
#  legitimately appears in several phases (each has its own paint_index).
# ════════════════════════════════════════════════════════
def doppler_premium(label, rank):
    """These guides already list tiers best-first (High Tier > Rank I > II > III),
    so position is the reliable signal — matching on the label alone scored both
    'High Tier' and 'Rank I' as extreme."""
    l = label.lower()
    if "other" in l or "bta" in l or "back side" in l: return "low"
    return ["extreme","very high","high","medium","low"][min(rank-1,4)]

def build_doppler_seeds():
    data = {}
    dp = os.path.join(HERE, "_doppler_patterns.json")
    if os.path.exists(dp): data = json.load(open(dp, encoding="utf-8"))
    entries = []
    for full in sorted(data):
        s = by_name.get(full)
        if not s: continue
        d = data[full]
        raw = dedupe_tiers([(t["label"], t["seeds"], True)
                            for t in sorted(d["tiers"], key=lambda t: t["rank"])])
        tiers, rank = [], 1
        for label, seeds, _ in raw:
            if not seeds: continue
            tiers.append({"rank":rank, "label":label, "seeds":seeds, "count":len(seeds),
                          "seeds_complete":True, "note":"",
                          "premium":doppler_premium(label, rank)})
            rank += 1
        if not tiers: continue
        w, _, fin = full.partition(" | ")
        entries.append({
          "id":slug("dopplerseed", full, str(s["p"])), "finish":fin,
          "finish_family":"doppler_seeds",
          "weapon":w, "def_index":s["d"], "paint_index":s["p"], "category":s["c"],
          "float_caps":{"min":s["mn"],"max":s["mx"]}, "wears":wears_for(s["mn"],s["mx"]),
          "pattern_basis":"paint_seed (within a phase)", "crown_seed":None,
          "phase":d.get("phase"),
          "description":(f"{full} — how the paint SEED ranks inside this phase. The phase itself is "
                         f"set by paint_index; these tiers rank how much of the phase's signature "
                         f"colour a given seed shows. Best-first, from the community guide "
                         f"“{d.get('guide_title','')}”."),
          "tiers":tiers, "origin":origin_of(full),
          "links":{"steam_search":steam(full),"csfloat_search":csf(s["d"],s["p"])},
          "confidence":"sourced", "sources":[d["guide_url"]]})
    write("patterns/doppler_seeds.json", {"finish_family":"doppler_seeds",
      "finish":"Doppler seed ranks", "pattern_basis":"paint_seed (within a phase)",
      "seed_url_template":"https://csfloat.com/search?category=1&type=buy_now&def_index={def_index}&paint_index={paint_index}&paint_seed={seed}",
      "description":("Paint-seed rankings WITHIN each Doppler / Gamma Doppler phase (Black Pearl, "
                     "Sapphire, Ruby, Emerald, Phase 1-4). The phase is chosen by paint_index; these "
                     "tiers say which seeds show the most of that phase's colour. One entry per "
                     "weapon+phase, each linked to its source guide."),
      "count":len(entries), "entries":entries})
    return len(entries)

# ════════════════════════════════════════════════════════
#  PATTERN INDEX — scraped + validated from the Steam
#  "Pattern Skins - Complete List with Guides" catalogue.
#  Every row was matched to a real catalog.json skin (unmatched rows dropped),
#  so this is a coverage layer: which skins are pattern-affected, how strongly,
#  and a link to that skin's dedicated guide. NOT seed data.
# ════════════════════════════════════════════════════════
PIDX_SRC = "https://steamcommunity.com/sharedfiles/filedetails/?id=700399956"
# The guide's own scale (I = least pattern impact … V = most)
RATING_MEANING = {
 "I":  ("Has a pattern, but you can't really tell them apart.", "low"),
 "II": ("Pattern moves around — almost unnoticeable.", "low"),
 "III":("Noticeable pattern presence/absence, or slight alignment features.", "medium"),
 "IV": ("Noticeable colour changes or alignment features, with community-recognised patterns.", "high"),
 "V":  ("Night-and-day differences — effectively two skins under one name.", "very high"),
}

def build_pattern_index(covered):
    rows = []
    gp = os.path.join(HERE, "_guide_index.json")
    if os.path.exists(gp): rows = json.load(open(gp, encoding="utf-8"))
    entries, seen = [], set()
    for r in sorted(rows, key=lambda x: (x["category"] != "gun", x["name"])):
        name = r["name"]
        if name in covered or name in seen:   # already has a richer, seed-level entry
            continue
        s = by_name.get(name)
        if not s: continue
        seen.add(name)
        rating = r.get("rating")
        meaning, prem = RATING_MEANING.get(rating, ("Pattern-affected skin.", ""))
        guides = [g for g in (r.get("guides") or []) if g.startswith("http")]
        # weapon/finish MUST come from the resolved catalog name (the guide's own
        # spelling can differ in case), or "<weapon> | <finish>" won't round-trip.
        w_cat, _, f_cat = name.partition(" | ")
        entries.append({
          # paint_index keeps the id unique where names differ only by a CJK
          # suffix (e.g. Sunset Storm 壱 / 弐), which slugging would strip.
          "id": slug("patternidx", name, str(s["p"])), "finish": f_cat, "finish_family": "pattern_index",
          "weapon": w_cat, "def_index": s["d"], "paint_index": s["p"], "category": s["c"],
          "float_caps": {"min": s["mn"], "max": s["mx"]}, "wears": wears_for(s["mn"], s["mx"]),
          "pattern_basis": "paint_seed", "crown_seed": None, "rating": rating,
          "description": (f"{name} — pattern impact {rating}: {meaning}" if rating
                          else f"{name} — a pattern-affected skin."),
          "tiers": [{"rank":1, "label": f"Pattern impact {rating}" if rating else "Pattern-affected",
                     "seeds": [], "count": 0, "seeds_complete": False,
                     "note": meaning + (" A dedicated seed guide exists — see the link below."
                                        if guides else " No per-seed list sourced yet."),
                     "premium": prem}],
          "origin": origin_of(name),
          "links": {"steam_search": steam(name), "csfloat_search": csf(s["d"], s["p"])},
          "confidence": "community",
          "sources": [PIDX_SRC] + guides})
    write("collectors/pattern_index.json", {"finish_family":"pattern_index",
      "finish":"Pattern index", "pattern_basis":"paint_seed",
      "description":("Which CS2 skins are pattern-affected and how strongly, rated I (can't tell them apart) "
                     "to V (night-and-day, effectively two skins). Scraped from the community 'Pattern Skins — "
                     "Complete List' catalogue and matched row-by-row to catalog.json; unmatched rows were dropped. "
                     "Coverage layer only — no seed lists."),
      "count":len(entries), "entries":entries})
    return len(entries)

# ════════════════════════════════════════════════════════
#  RUN
# ════════════════════════════════════════════════════════
counts={}
counts["case_hardened"]=build_case_hardened()
def build_doppler_all():
    weapons=sorted(set(base(s["n"]) for s in skins if "| Doppler (" in s["n"] and "Gamma" not in s["n"]))
    entries=[]
    for w in weapons:
        rows=[s for s in skins if s["n"].startswith(f"{w} | Doppler (")]
        r0=rows[0]; phases=[]
        for s in rows:
            ph=s["n"].split("(")[1].rstrip(")").strip()
            rank,note,prem=DOPPLER_PHASES.get(ph,(50,"",""))
            phases.append({"rank":rank,"label":ph,"paint_index":s["p"],"note":note,"premium":prem,"csfloat_search":csf(s["d"],s["p"])})
        phases.sort(key=lambda p:p["rank"])
        entries.append({"id":slug("doppler",w),"finish":"Doppler","finish_family":"doppler","weapon":w,
          "def_index":r0["d"],"category":r0["c"],"float_caps":{"min":r0["mn"],"max":r0["mx"]},"wears":wears_for(r0["mn"],r0["mx"]),
          "pattern_basis":"paint_index (phase)","description":f"{w} Doppler — phase identified by paint_index (differs per knife).",
          "phases":phases,"origin":origin_of(f"{w} | Doppler"),
          "links":{"steam_search":steam(f"{w} | Doppler"),"csfloat_search":csf(r0["d"],None)},
          "confidence":"verified","phase_ordering_confidence":"community","sources":["catalog.json (csfloat.com/api/v1/schema)"]})
    write("patterns/doppler.json",{"finish_family":"doppler","finish":"Doppler","pattern_basis":"paint_index (phase)",
      "description":"Doppler phases (Ruby/Sapphire/Black Pearl/Phase 1-4) by knife. Phase = paint_index, per knife, from catalog.json.",
      "count":len(entries),"entries":entries})
    return len(entries)
def build_gamma_all():
    weapons=sorted(set(base(s["n"]) for s in skins if "| Gamma Doppler (" in s["n"]))
    entries=[]
    for w in weapons:
        rows=[s for s in skins if s["n"].startswith(f"{w} | Gamma Doppler (")]
        r0=rows[0]; phases=[]
        for s in rows:
            ph=s["n"].split("(")[1].rstrip(")").strip()
            rank,note,prem=GAMMA_PHASES.get(ph,(50,"",""))
            phases.append({"rank":rank,"label":ph,"paint_index":s["p"],"note":note,"premium":prem,"csfloat_search":csf(s["d"],s["p"])})
        phases.sort(key=lambda p:p["rank"])
        entries.append({"id":slug("gamma_doppler",w),"finish":"Gamma Doppler","finish_family":"gamma_doppler","weapon":w,
          "def_index":r0["d"],"category":r0["c"],"float_caps":{"min":r0["mn"],"max":r0["mx"]},"wears":wears_for(r0["mn"],r0["mx"]),
          "pattern_basis":"paint_index (phase)","description":f"{w} Gamma Doppler — phase identified by paint_index.",
          "phases":phases,"origin":origin_of(f"{w} | Gamma Doppler"),
          "links":{"steam_search":steam(f"{w} | Gamma Doppler"),"csfloat_search":csf(r0["d"],None)},
          "confidence":"verified","phase_ordering_confidence":"community","sources":["catalog.json (csfloat.com/api/v1/schema)"]})
    write("patterns/gamma_doppler.json",{"finish_family":"gamma_doppler","finish":"Gamma Doppler","pattern_basis":"paint_index (phase)",
      "description":"Gamma Doppler phases (Emerald/Phase 1-4) by knife/weapon. Phase = paint_index, from catalog.json.",
      "count":len(entries),"entries":entries})
    return len(entries)

# The old doppler / gamma_doppler families only mapped phase -> paint_index and
# carried NO seeds, so they showed up as empty cards next to the real thing.
# `doppler_seeds` supersedes them: one entry per weapon+phase, WITH seed tiers
# and the same paint_index. Builders kept below in case the index is wanted back.
# counts["doppler"]=build_doppler_all()
# counts["gamma_doppler"]=build_gamma_all()
counts["fade"]=build_fade()
counts["marble_fade"]=build_marble()
counts["slaughter"]=build_slaughter()
counts["crimson_web"]=build_crimson_web()
counts["heat_treated"]=build_gem_family("heat_treated","Heat Treated","patterns/heat_treated.json",
  "Heat Treated is painted in the 'case hardening' style — blue/purple/gold coverage is set by the paint seed.",
  "Blue coverage (the 'Blue Gem') is set by the paint seed.")
counts["aphrodite"]=build_gem_family("aphrodite","Aphrodite","patterns/aphrodite.json",
  "Aphrodite uses the 'case hardening' paint style in pink/purple/gold — the Pink Gem is the grail.",
  "Pink, purple and gold coverage is set by the paint seed.")
counts["kami"]=build_kami()
counts["float_sensitive"]=build_float_sensitive()
counts["gloves"]=build_gloves()
counts["stickers"]=build_stickers()
counts["charms"]=build_charms()
counts["guide_patterns"]=build_guide_patterns()
counts["doppler_seeds"]=build_doppler_seeds()

# Pattern index last: it only covers skins no richer family already documents.
_covered=set()
for _rel in ["patterns/case_hardened.json",
             "patterns/fade.json","patterns/marble_fade.json","patterns/slaughter.json",
             "patterns/crimson_web.json","patterns/heat_treated.json","patterns/aphrodite.json",
             "patterns/kami.json","patterns/guide_patterns.json",
             "patterns/doppler_seeds.json","collectors/float_sensitive.json","collectors/gloves.json"]:
    for _e in json.load(open(os.path.join(HERE,_rel),encoding="utf-8")).get("entries",[]):
        if _e.get("weapon") and _e.get("finish"):
            _covered.add(f"{_e['weapon']} | {_e['finish']}")
counts["pattern_index"]=build_pattern_index(_covered)

for stub,desc in [("souvenir","Souvenir skins with premium stickers/crafts — planned."),
                  ("armory","Armory / newer collection skins of note — planned."),
                  ("crafts","Notable sticker crafts (Titan Kato AK, IBP crafts, etc.) — planned.")]:
    build_stub(stub,desc); counts[stub]=0

# ── weapons.json / collections.json / metadata.json (foundation) ──
FAMILIES={"case_hardened":lambda n:n.endswith("| Case Hardened"),"doppler":lambda n:"| Doppler (" in n,
 "gamma_doppler":lambda n:"| Gamma Doppler (" in n,"marble_fade":lambda n:n.endswith("| Marble Fade"),
 "fade":lambda n:n.endswith("| Fade"),"crimson_web":lambda n:n.endswith("| Crimson Web"),
 "slaughter":lambda n:n.endswith("| Slaughter"),"heat_treated":lambda n:n.endswith("| Heat Treated"),
 "aphrodite":lambda n:n.endswith("| Aphrodite"),"kami":lambda n:n.endswith("| Kami")}
wmap={}
for s in skins:
    key=(s["d"],base(s["n"]),s["c"]); w=wmap.setdefault(key,{"weapon":key[1],"def_index":key[0],"category":key[2],"skin_count":0,"archive_finishes":set()})
    w["skin_count"]+=1
    for fam,test in FAMILIES.items():
        if test(s["n"]): w["archive_finishes"].add(fam)
weapons=[{**w,"archive_finishes":sorted(w["archive_finishes"])} for w in sorted(wmap.values(),key=lambda x:(x["category"],x["weapon"]))]
write("weapons.json",{"description":"Every weapon + which archive pattern-families it supports (from catalog.json).","count":len(weapons),"weapons":weapons})
if os.path.exists(os.path.join(os.path.dirname(HERE),"archive","_collections.json")): pass
_cl=os.path.join(os.path.dirname(os.path.abspath(__file__)),"_collections.json")
coll=json.load(open(_cl,encoding="utf-8")) if os.path.exists(_cl) else []
write("collections.json",{"description":"CS2 collections (from CSFloat schema).","count":len(coll),"collections":coll})
write("metadata.json",{"archive":"CS2 Pattern Archive","schema_version":"1.0","generated":NOW,
  "catalog_source":"catalog.json (csfloat.com/api/v1/schema)",
  "confidence_levels":{"verified":"cross-referenced across 2+ independent sources","sourced":"from an authoritative source, cited",
    "community":"community consensus / subjective grading","seeds_pending":"tiers defined, exact seeds to be sourced — never fabricated"},
  "wear_bands":{c:[lo,hi] for c,lo,hi in WEAR_BANDS},
  "notes":"Blue-gem seeds are weapon-specific. Doppler/Gamma phases are identified by paint_index, per knife (e.g. Butterfly Black Pearl=617)."})

# ── compile archive.json (frontend bundle) ──
def load(rel): return json.load(open(os.path.join(HERE,rel),encoding="utf-8"))

# Skins the owner has manually searched and confirmed have NO pattern data.
# Recorded in _checked_no_data.json with suppress=true rather than deleted, so
# the dead end stays auditable and a later scrape can see it was already
# checked. Filtered HERE — one place, so no family builder can miss it.
_cnd_path=os.path.join(HERE,"_checked_no_data.json")
SUPPRESSED=set()
if os.path.exists(_cnd_path):
    SUPPRESSED={k for k,v in json.load(open(_cnd_path,encoding="utf-8")).items()
                if isinstance(v,dict) and v.get("suppress")}

families=[]
_suppressed_hits=[]
def add_family(rel):
    d=load(rel); fam=d.get("finish_family")
    kept=[]
    for e in d.get("entries",[]):
        nm=f"{e.get('weapon','')} | {e.get('finish','')}"
        if nm in SUPPRESSED:
            _suppressed_hits.append((fam,nm)); continue
        kept.append(e)
    families.append({"family":fam,"finish":d.get("finish",fam),"pattern_basis":d.get("pattern_basis"),
      "description":d.get("description",""),"count":len(kept),"entries":kept})
for rel in ["patterns/case_hardened.json",
            "patterns/fade.json","patterns/marble_fade.json","patterns/slaughter.json",
            "patterns/crimson_web.json","patterns/heat_treated.json",
            "patterns/aphrodite.json","patterns/kami.json","patterns/guide_patterns.json",
            "patterns/doppler_seeds.json",
            "collectors/float_sensitive.json","collectors/gloves.json",
            "collectors/stickers.json","collectors/charms.json",
            "collectors/pattern_index.json"]:
    add_family(rel)
total=sum(f["count"] for f in families)
archive={"archive":"CS2 Pattern Archive","schema_version":"1.0","generated":NOW,
  "confidence_levels":load("metadata.json")["confidence_levels"],
  "wear_bands":load("metadata.json")["wear_bands"],
  "collections":coll,"family_count":len(families),"entry_count":total,"families":families}
write("archive.json",archive)

# ── index.json manifest ──
write("index.json",{"archive":"CS2 Pattern Archive","schema_version":"1.0","generated":NOW,
  "bundle":"archive.json","entry_count":total,"counts":counts})

print("BUILD OK — total entries:",total)
for k,v in counts.items(): print(f"  {k:16s}: {v}")
if _suppressed_hits:
    print(f"\n  suppressed {len(_suppressed_hits)} card(s) — manually confirmed no pattern data:")
    from collections import Counter as _C
    for _fam,_n in sorted(_suppressed_hits): print(f"    {_fam:16s} {_n}")
    _unused=SUPPRESSED-{n for _,n in _suppressed_hits}
    if _unused: print(f"  (in ledger but produced no card anyway: {len(_unused)})")
