# ═══════════════════════════════════════════════════════
#  CS2 Tracker
#
#  Market/trending/inventory data comes from the Steam
#  Community Market — public pages, no API key needed.
#
#  CSFloat is used ONLY to value your own Investments
#  holdings (and to read floats of items you own). It is
#  never called for market-wide trending or search. That
#  needs a key; it lives in .env, never in this file.
#
#  Secrets: put them in .env (git-ignored). Nothing in this
#  file is printed or logged.
# ═══════════════════════════════════════════════════════

import os as _os


def _load_dotenv():
    """Populate os.environ from a local .env (KEY=VALUE) next to this file,
    without printing any values. Existing environment variables always win, and
    a malformed .env can never crash startup or surface its contents.

    This is the ONLY place secrets enter the app. .gitignore excludes .env, so
    keys never land in the repo or in a distribution zip."""
    # .env sits at the PROJECT ROOT, not beside this module. The
    # module-dir fallback keeps an app/.env working too, so an existing
    # setup cannot break just because the file moved.
    from paths import ROOT as _ROOT
    path = _os.path.join(_ROOT, '.env')
    if not _os.path.exists(path):
        path = _os.path.join(_os.path.dirname(__file__), '.env')
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                k, v = line.split('=', 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k and k not in _os.environ:
                    _os.environ[k] = v
    except FileNotFoundError:
        pass
    except Exception:
        pass


_load_dotenv()

# Steam Web API key — only used to resolve vanity profile URLs (/id/name) to a
# SteamID64 in the My Inventory tab. Market reads and inventory reads are public
# and need no key at all, so the app is fully functional without one.
#
# Preferred: put it in .env as  STEAM_API_KEY=...
# Fallback:  paste it into _STEAM_API_KEY_LOCAL below.
_STEAM_API_KEY_LOCAL = ""

# This key was revoked long ago and is kept only so an old copy of config.py
# can't silently feed a dead key into /api/status and report "key present".
_DEAD_KEYS = {"DEAD3B239E3F9DEAD"}

STEAM_API_KEY = (_os.environ.get('STEAM_API_KEY', '').strip()
                 or _STEAM_API_KEY_LOCAL.strip())
if STEAM_API_KEY.upper() in _DEAD_KEYS:
    STEAM_API_KEY = ""

# How long to keep price/volume history in SQLite (days).
# It's a ROLLING window: every write also deletes anything older than this, so
# at 90 days, day 91 naturally pushes day 1 out. Longer history makes the
# Market Pulse tab better — a pump is only obvious against a long baseline.
# Storage is tiny (a few hundred KB a year), so raising this is cheap.
HISTORY_DAYS = 90

# ── trust boundary for ANALYSIS (Market Pulse, percentile) ──
# Rows recorded before this instant are kept on disk but never fed to the
# analytics. Before 27 Jul 2026 the pipeline stored two wrong things:
#   price  — the search page's FX-converted "starting at" number, not the exact
#            regional price, which read as a ~33% swing whenever the two
#            interleaved (56 flips clustered at 1.3298, stdev 0.033)
#   volume — the LISTING count, in the column meant for 24h SALES (median
#            volume across the boundary falls to 0.224 of its prior value)
# Mixing those into a baseline invents price drops that never happened.
# Set to None to use everything, or push it forward after any future pipeline
# change that alters what a stored row MEANS.
HISTORY_TRUSTED_FROM = "2026-07-27T12:00:00"

# Server port — change if 5000 is taken
PORT = 5000

# Cache durations (seconds)
# Kept long so that browsing between categories and the auto-refresh serve from
# cache instead of re-fetching from Steam every time (fewer requests = no rate
# limiting). 15 min is plenty fresh for skin prices, which barely move hour to
# hour, and comfortably outlasts the 10-min auto-refresh so it stays a cache hit.
# ⚠ These two together decide whether touring the category tabs costs
# requests. Going All -> Guns -> Knives -> Gloves -> Stickers -> Charms with a
# safe pause between each takes about 20 minutes; at 15 minutes the first
# category had already expired by the time you came back to it, so the tour
# re-pulled everything it had just pulled.
#
# One hour covers a full pass with room to spare. Both matter: the list cache
# holds the top 8 prices, and the per-item cache is what progressive enrichment
# spends on rows 9-20, so a short TTL on either re-opens the tap.
#
# The Refresh button sends fresh=1, which bypasses both, and the trending
# header states the age — so a deliberate refresh is always available and a
# cached view is never mistaken for a live one.
CACHE_PRICE_OVERVIEW  = 3600      # 1 hour — spot prices
CACHE_PRICE_HISTORY   = 3600      # 1 hour — historical charts
CACHE_TOP_ITEMS       = 3600      # 1 hour — trending/volume

# ── Inventory: the strictest endpoint Valve runs ────────
# /inventory/ is metered PER IP, separately from the market and far harder:
# on 17 Sep 2026 every inventory request returned 429 — including strangers'
# inventories — while market priceoverview answered 200 on the same IP and
# second. Worse, Valve re-arms the block on every request made while blocked,
# so the old 5-minute cache actively hurt: opening the Inventory tab refetched,
# and Retry (fresh=1) skipped the cache entirely, extending the user's own ban.
#
# A day is the right default because an inventory barely changes and everything
# built on it (floats, seeds, pattern hits, craft value) works from stored data.
# The UI can override this per user (Settings → Inventory cache); the server
# clamps whatever it is sent to the bounds below.
CACHE_INVENTORY       = 86400     # 24 hours — default; user-configurable
CACHE_INVENTORY_MIN   = 300       # 5 min — the old behaviour, if anyone wants it
CACHE_INVENTORY_MAX   = 604800    # 7 days
# A stale copy stays usable as a FALLBACK for this long after it expires, shown
# only when Steam refuses, and always labelled with its age. Better a clearly
# dated inventory than an empty tab.
INVENTORY_STALE_MAX   = 1209600   # 14 days

# ── Steam request pacing ────────────────────────────────
# Simple cap: at most this many Steam requests per second, shared across the
# whole app. This is fast (a trending load is a second or two) while staying
# under Steam's flood threshold.
#
#   • Set 0 to DISABLE pacing entirely (fire as fast as possible) — useful for
#     seeing Steam's raw behaviour in the console when diagnosing.
#   • Lower it (e.g. 10) if you ever see sustained 429s; raise it for faster
#     loads. ~20/s is a sensible middle ground.
#
# NOTE: 429s only pile up after a LOT of requests in a short time (a heavy
# testing session). That's a temporary Steam IP block that clears on its own
# after the app is left closed a while — this setting doesn't cause it.
STEAM_MAX_PER_SECOND = 2

# ── priceoverview gets its OWN, much stricter budget ────
# Measured on this machine: search/render kept answering 200 all day while
# EVERY priceoverview came back 429. They are not the same limit, and pacing
# them together meant the generous endpoint's allowance was being spent on the
# strict one. This caps price lookups on their own clock.
#
# Requests per MINUTE (not per second). 10 = one every 6 seconds.
# Was 30 until 30 Sep 2026: 20 lookups in 82s at that pace started a block
# that lasted over a day. Steam's tolerance is not a fixed number (earlier days
# took 22 in a minute without complaint), so stay well under it.
STEAM_PRICE_PER_MINUTE = 10

# Rolling cap on price lookups per HOUR. Once spent, lookups are skipped and
# the last known price is shown until the hour rolls on. Survives restarts
# (it is counted from price_history). Background list refreshes may only use
# the first half. Raise carefully — the heaviest hour that went unpunished
# was 96. 0 = no hourly cap.
STEAM_PRICE_PER_HOUR = 60

# A price lookup that would have to wait longer than this many seconds for its
# slot is skipped instead of queued, so requests never pile up and then drain
# at full speed.
STEAM_PRICE_MAX_WAIT = 12

# Never fire more than this many Steam requests at the same instant. Community
# reports describe a Market block after "half a dozen" rapid requests, and this
# app used to open SIX priceoverview connections simultaneously on every
# category load — which is very likely what tripped it from cold.
STEAM_MAX_CONCURRENT = 2

# ── circuit breaker ─────────────────────────────────────
# A Steam Market block reportedly lasts hours AND re-arms every time you hit it
# while blocked. Retrying into a block is therefore the worst possible move: it
# is what turns a short throttle into an all-day outage. After this many
# consecutive 429s the app STOPS calling Steam entirely for a cooling period,
# then lets a single probe through to test the water.
# The pause is saved in the database, so closing and reopening the app no
# longer resets it (a restart used to fire a fresh burst into the block).
STEAM_BREAKER_TRIP = 2          # consecutive 429s before opening
STEAM_BREAKER_COOLDOWN = 1800   # seconds to stay open (30 min)
STEAM_BREAKER_MAX_COOLDOWN = 21600  # doubles on each re-trip, capped here (6 h)

# ── Console logging for Steam requests ──────────────────
# How much the black terminal window tells you about what the app is pulling.
# Useful for watching for 429s (rate limiting) as you browse.
#
#   0 = quiet    — only errors and 429s
#   1 = normal   — one line per LIVE Steam request (default)
#   2 = verbose  — also logs cache HITS, so you can see when the app
#                  answered without touching Steam at all
#
# Every line is one request, so at level 1 a busy moment prints at most
# STEAM_MAX_PER_SECOND lines a second.
STEAM_LOG = 1

# How many of the trending items to look up individually for their exact price
# + real 24h "units sold" volume (one Steam request each). Steam's price
# endpoint only tolerates ~20 requests/minute, so keep this LOW — the rest of
# the list uses the price that already comes free with the trending search
# (shown as "listed" instead of "sold"). Set 0 to disable per-item lookups
# entirely (lightest possible; no 24h-volume figures). Raise it only if you're
# sure you won't hit 429s. At 10/min, 8 took ~45s — longer than the page waits
# for a list — so 4 (~20s); the page confirms the rest a batch at a time.
STEAM_ENRICH_TOP = 4

# ── My Inventory tab ────────────────────────────────────
# Optional: your SteamID64 or profile URL, used as the default in the
# "My Inventory" tab (you can also just type it into the tab). Your CS2
# inventory must be set to PUBLIC (Steam → Edit Profile → Privacy →
# Inventory → Public). No API key needed — it reads your public inventory.
#   e.g. STEAM_ID = "76561198012345678"   or   "https://steamcommunity.com/id/yourname"
STEAM_ID = ""

# ═══════════════════════════════════════════════════════
#  INVESTMENTS PORTFOLIO  (CSFloat live valuation)
# ═══════════════════════════════════════════════════════
#  The Investments tab values YOUR OWN portfolio only, using the CSFloat API.
#  SECURITY: the CSFloat key is read ONLY from the environment. It is never
#  hard-coded here, never printed, never logged, never committed. Put it in a
#  local ".env" file (which .gitignore excludes) or set it as an OS env var:
#
#      CSFLOAT_API_KEY=your_key_here
#
#  A ".env" file next to this file is loaded automatically (see top).

# (the .env loader lives at the top of this file)


# Read the key from the environment ONLY. Empty string => Investments valuation
# is disabled gracefully (holdings still load; prices show "unavailable").
CSFLOAT_API_KEY = _os.environ.get('CSFLOAT_API_KEY', '').strip()

# CSFloat REST base + endpoint (portfolio valuation ONLY — never used for
# market-wide trending, arbitrage, or general search).
CSFLOAT_API_BASE = 'https://csfloat.com/api/v1'

# Your investment workbook (source of holdings/buy prices). A blank template
# ships with this build — open it in Excel and add your items. investments.py
# also falls back to any "CS2 * Book.xlsx" in this folder if this name is absent.
INVESTMENTS_XLSX = 'CS2 Inventory Book.xlsx'

# Cache live CSFloat prices this long (seconds). Skin prices barely move minute
# to minute, so a long cache keeps refreshes fast and stays well under CSFloat's
# rate limit.
CACHE_CSFLOAT_PRICE = 1800        # 30 min

# CSFloat rate-limit budget (requests/minute) for the throttled batch refresh.
# Conservative by default; the batch paces itself to stay under this.
CSFLOAT_MAX_PER_MINUTE = 30

# How many listings to sample per item when picking the cheapest valid price.
CSFLOAT_SAMPLE_LISTINGS = 10

# ═══════════════════════════════════════════════════════
#  FLOAT / PATTERN / TRENDS FEATURE SETTINGS
#  One typed, centralised settings object (config.SETTINGS). Every value can
#  be overridden from the environment / .env using the UPPER_SNAKE name shown
#  in os.environ.get() below. No API keys live here — keys stay in .env only.
# ═══════════════════════════════════════════════════════
from dataclasses import dataclass as _dataclass


def _env_float(name, default):
    try:
        return float(_os.environ.get(name, '') or default)
    except (TypeError, ValueError):
        return default


def _env_int(name, default):
    try:
        return int(float(_os.environ.get(name, '') or default))
    except (TypeError, ValueError):
        return default


def _env_str(name, default=''):
    return (_os.environ.get(name, '') or default).strip()


def _env_bool(name, default):
    v = (_os.environ.get(name, '') or '').strip().lower()
    if v in ('1', 'true', 'yes', 'on'):
        return True
    if v in ('0', 'false', 'no', 'off'):
        return False
    return default


@_dataclass(frozen=True)
class FeatureSettings:
    # ── Two Steam accounts (SteamID64s, comma-separated in .env) ──
    steam_accounts: tuple = ()

    # ── Float-aware CSFloat valuation ──
    normal_float_band: float = 0.010
    boundary_float_band: float = 0.005
    rare_low_float_band: float = 0.002
    high_value_float_band: float = 0.005
    min_float_comparables: int = 3
    max_float_comparables: int = 20
    valuation_undercut_percent: float = 1.5
    valuation_max_cache_minutes: int = 15
    # Generic price (pence) at/above which the tighter high-value band is used.
    high_value_threshold_pence: int = 50000
    # Wear-boundary proximity (float distance) that selects the boundary band.
    boundary_proximity: float = 0.005
    # Floats below this (or within it of the item's float cap) use the
    # rare-low band.
    rare_low_threshold: float = 0.010
    # Manual-entry archive matching: a CS2 float is a 6-decimal value, so 0.001
    # is a tight "essentially the same float" window — near-match, never exact
    # string equality. (Live market comparables still use the valuation bands
    # above; this governs archive float-reference comparison only.)
    archive_float_tolerance: float = 0.001

    # ── Trend calculation (local snapshots) ──
    trend_sideways_percent: float = 1.0     # |change| below this = SIDEWAYS
    trend_min_points_24h: int = 2
    trend_min_points_7d: int = 4
    trend_min_points_30d: int = 8

    # ── Scheduler ──
    refresh_interval_minutes: int = 15

    # ── Inspect provider (per-owned-asset float resolution) ──
    inspect_enabled: bool = True
    inspect_api_base: str = 'https://api.csfloat.com'

    # ── Completed-sale history provider ──
    # Empty = LOCAL_SNAPSHOTS only (no paid API required). Name a provider and
    # put MARKET_HISTORY_API_KEY in .env to enable an external adapter.
    market_history_provider: str = ''

    # ── Diagnostics screen (local developer tool) ──
    diagnostics_enabled: bool = True


def _load_feature_settings():
    accounts = tuple(a.strip() for a in _env_str('STEAM_ACCOUNTS').split(',') if a.strip())
    return FeatureSettings(
        steam_accounts=accounts,
        normal_float_band=_env_float('NORMAL_FLOAT_BAND', 0.010),
        boundary_float_band=_env_float('BOUNDARY_FLOAT_BAND', 0.005),
        rare_low_float_band=_env_float('RARE_LOW_FLOAT_BAND', 0.002),
        high_value_float_band=_env_float('HIGH_VALUE_FLOAT_BAND', 0.005),
        min_float_comparables=_env_int('MIN_FLOAT_COMPARABLES', 3),
        max_float_comparables=_env_int('MAX_FLOAT_COMPARABLES', 20),
        valuation_undercut_percent=_env_float('VALUATION_UNDERCUT_PERCENT', 1.5),
        valuation_max_cache_minutes=_env_int('VALUATION_MAX_CACHE_MINUTES', 15),
        high_value_threshold_pence=_env_int('HIGH_VALUE_THRESHOLD_PENCE', 50000),
        boundary_proximity=_env_float('BOUNDARY_PROXIMITY', 0.005),
        rare_low_threshold=_env_float('RARE_LOW_THRESHOLD', 0.010),
        archive_float_tolerance=_env_float('ARCHIVE_FLOAT_TOLERANCE', 0.001),
        trend_sideways_percent=_env_float('TREND_SIDEWAYS_PERCENT', 1.0),
        trend_min_points_24h=_env_int('TREND_MIN_POINTS_24H', 2),
        trend_min_points_7d=_env_int('TREND_MIN_POINTS_7D', 4),
        trend_min_points_30d=_env_int('TREND_MIN_POINTS_30D', 8),
        refresh_interval_minutes=_env_int('REFRESH_INTERVAL_MINUTES', 15),
        inspect_enabled=_env_bool('INSPECT_ENABLED', True),
        inspect_api_base=_env_str('INSPECT_API_BASE', 'https://api.csfloat.com'),
        market_history_provider=_env_str('MARKET_HISTORY_PROVIDER', ''),
        diagnostics_enabled=_env_bool('DIAGNOSTICS_ENABLED', True),
    )


SETTINGS = _load_feature_settings()

# Key for an optional licensed sale-history provider — env only, never logged.
MARKET_HISTORY_API_KEY = _os.environ.get('MARKET_HISTORY_API_KEY', '').strip()


# ═══════════════════════════════════════════════════════
#  SKINPORT — second market source (bulk, unauthenticated, no key)
#
#  Two full-dump endpoints, both ETag-cached, so an unchanged day costs 0 bytes.
#  First run pulls ~730 KB of listings + ~1.8 MB of sales history (brotli);
#  after that a restart normally costs nothing at all.
#
#  This data NEVER enters price_history — it is Skinport's market, not Steam's,
#  and mixing them would corrupt every Steam-based figure in the app.
# ═══════════════════════════════════════════════════════
SKINPORT_ENABLED = 1            # 0 disables all Skinport traffic
SKINPORT_CURRENCY = 'GBP'       # matches HISTORY_CURRENCY, so no conversion
SKINPORT_INTERVAL_HOURS = 0.15  # live listings: re-check at most this often (9 min: the 10-minute loop never
                                # slips a read; 24 Oct 2026, was 12 h. Skinport: 8 requests / 5 min, cached 5 min)
SKINPORT_LOOP_S = 600           # the background loop's pause between reads
SKINPORT_SALES_INTERVAL_HOURS = 20   # 2026-10-14: under a day, so every day gets the market value's
                                     # reading (at 24 the hourly check slipped past midnight about 1 day in 4)
SKINPORT_FEE_PERCENT = 8.0      # seller fee fallback (skinport.com FAQ: 8%; the Portfolio's fee table and Settings come first)


# ═══════════════════════════════════════════════════════
#  CSROI — container ROI reference data (csroi.com)
#
#  Read-only third source: 409 cases/collections with unbox ROI, investing ROI
#  over several horizons, drop odds and content values, across 5 marketplaces.
#
#  Their robots.txt allows general agents and signals `use=reference`, so this
#  polls once a day at most, identifies itself honestly, and honours ETag — an
#  unchanged day costs zero bytes. The data is NEVER redistributed: it stays in
#  the local database and is excluded from the shareable zip.
# ═══════════════════════════════════════════════════════
CSROI_ENABLED = 1
CSROI_INTERVAL_HOURS = 24
