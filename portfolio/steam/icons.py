"""steam/icons.py -- a picture for every item, by name (v1.5).

Item pictures used to come only from inventory reads (holdings.icon), so an
item the app never saw in an inventory (sold before the app started, a token
redemption no longer held, an opened case, an old purchase) had a blank tile.
Steam's other replies the app ALREADY receives carry the same picture
(`icon_url` beside the item's name): Market history pages (`assets`), the
inventory history (`descriptions`) and Steam's trade history
(`descriptions`). Every one is remembered here, once per name, at no extra
request. Pictures are public CDN paths, never a secret.

  remember(pairs)   [(market_hash_name, full_url)] -> stored (newest wins)
  harvest(obj)      walks any reply for {market_hash_name|name, icon_url}
  lookup(names)     {name: url} for the names known
  get(name)         one name's url or None
  pictures(names)   {name: what a page shows, or None} -- the one call a page
                    needs (25 Oct 2026, owner: "a photo already loaded ... all
                    sections"): the copy kept here, else Steam's address; a
                    picture that can't be shown yet is copied soon (want)
"""
import hashlib
import json
import os
import re
import threading
import time
import urllib.parse

from core import clock, config, db, http, ratelimit, scheduler
from steam import itemlist

_cache = {'all': None, 'path': None}
_lock = threading.Lock()

STEAM_IMG = 'https://community.cloudflare.steamstatic.com/economy/image/'


def _url(icon_url):
    s = str(icon_url or '').strip()
    if not s:
        return None
    return s if s.startswith('https://') else STEAM_IMG + s.lstrip('/')


# The pictures phase: the hosts Steam serves item pictures from, and the hash
# that names a picture (a size suffix such as /360fx360f may follow it).
STEAM_HOSTS = {'community.cloudflare.steamstatic.com', 'community.akamai.steamstatic.com',
               'community.fastly.steamstatic.com', 'steamcommunity-a.akamaihd.net'}
_HASH = re.compile(r'^[A-Za-z0-9_-]{16,1024}$')
_CLASS = re.compile(r'^class/730/\d{1,20}')          # Steam's picture by class number
# Waxpeer hosts 98% of its price list's pictures itself (seen 9 Oct 2026):
# used only as a copy kept on the Pi (owner, 2026-10-09), never shown from there.
WAXPEER_HOSTS = {'images.waxpeer.com'}
_WAX_PATH = re.compile(r'^/i/[A-Za-z0-9._-]{1,200}\.(webp|png|jpg|jpeg)$')


def _split(url):
    try:
        return urllib.parse.urlsplit(str(url or '').strip())
    except ValueError:
        return None


def steam_picture(url):
    """A picture from Steam's image servers as its base address on
    STEAM_IMG (no size suffix: the pages add one), by hash or by class
    number, or None for anything else."""
    u = _split(url)
    if not u or u.scheme != 'https' or (u.hostname or '') not in STEAM_HOSTS \
            or not u.path.startswith('/economy/image/'):
        return None
    rest = u.path[len('/economy/image/'):]
    m = _CLASS.match(rest)
    if m:
        return STEAM_IMG + m.group(0)
    h = rest.split('/')[0]
    return STEAM_IMG + h if _HASH.match(h) else None


def picture_source(url):
    """Where a picture may be copied from: steam_picture(url), or a picture
    on Waxpeer's image server; None for anything else."""
    s = steam_picture(url)
    if s:
        return s
    u = _split(url)
    if u and u.scheme == 'https' and (u.hostname or '') in WAXPEER_HOSTS and _WAX_PATH.match(u.path):
        return f'https://{u.hostname}{u.path}'
    return None


def remember(pairs, replace=True):
    """Store (name, url) pairs. replace=False only fills names not known yet
    (a marketplace's whole-market list never replaces Steam's own picture)."""
    rows = [(str(n), u, int(clock.now())) for n, u in pairs if n and u]
    if not rows:
        return 0
    conn = db.connect()
    try:
        with conn:
            conn.executemany('INSERT INTO item_icons (market_hash_name, icon, seen_at) VALUES (?,?,?) '
                             + ('ON CONFLICT(market_hash_name) DO UPDATE SET icon=excluded.icon, seen_at=excluded.seen_at'
                                if replace else 'ON CONFLICT(market_hash_name) DO NOTHING'),
                             rows)
    finally:
        conn.close()
    _cache['all'] = None
    return len(rows)


def _walk(obj, out, depth=0):
    if depth > 8:
        return
    if isinstance(obj, dict):
        if obj.get('icon_url') and (obj.get('market_hash_name') or obj.get('name')):
            out.append((obj.get('market_hash_name') or obj.get('name'), _url(obj['icon_url'])))
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _walk(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _walk(v, out, depth + 1)


def harvest(obj):
    """Remember every item picture found in a reply. Never raises."""
    try:
        found = []
        _walk(obj, found)
        return remember(found)
    except Exception:          # a picture must never break a read
        return 0


def lookup(names):
    names = list({n for n in names if n})
    if not names:
        return {}
    conn = db.connect()
    try:
        out = {}
        for i in range(0, len(names), 500):
            chunk = names[i:i + 500]
            out.update({r[0]: r[1] for r in conn.execute(
                'SELECT market_hash_name, icon FROM item_icons WHERE market_hash_name IN (%s)'
                % ','.join('?' * len(chunk)), chunk)})
        return out
    finally:
        conn.close()


def get(name):
    """One name's picture, from an in-process copy of the table (read once,
    dropped whenever a picture is remembered): many rows, one query."""
    if not name:
        return None
    with _lock:
        if _cache['all'] is None or _cache['path'] != config.db_path():
            conn = db.connect()
            try:
                _cache['all'] = {r[0]: r[1] for r in conn.execute('SELECT market_hash_name, icon FROM item_icons')}
                _cache['path'] = config.db_path()
            finally:
                conn.close()
        return _cache['all'].get(name)


# ── the pictures phase: a copy of each held item's picture kept on the Pi ──
# Downloaded once from Steam's image server through the request seam, as its
# own source (2 a second, never the Steam allowance), at twice the size the
# pages show; served at icons/<key> (any size suffix after it is ignored).
SOURCE, FAMILY = 'steamimg', 'picture'
WAX_SOURCE = 'waxpeerimg'                # Waxpeer's image server, its own window
ratelimit.register(SOURCE, 2, 1)
ratelimit.register(WAX_SOURCE, 2, 1)
SIZE = '/192fx144f'              # the pages show 96fx72f: twice that is sharp on a phone
MAX_BYTES = 512 * 1024
PER_TICK = 60
FILL_PER_RUN = 1100              # fill(): every picture known, about 9 minutes a run at 2 a second
RETRY_S = 86400                  # a picture that failed is asked again a day later
FAILED_KEY = 'icons.failed'
_KEY = re.compile(r'^[0-9a-f]{40}$')
_KINDS = ((b'\x89PNG\r\n\x1a\n', 'image/png'), (b'\xff\xd8\xff', 'image/jpeg'), (b'GIF8', 'image/gif'))


def folder():
    return os.path.join(config.data_dir(), 'icons')


def _key(url):
    return hashlib.sha1(url.encode('utf-8')).hexdigest()


def _kind(data):
    """The picture's type from its first bytes, or None (not a picture)."""
    for magic, kind in _KINDS:
        if data.startswith(magic):
            return kind
    return 'image/webp' if data[:4] == b'RIFF' and data[8:12] == b'WEBP' else None


def local(url):
    """'icons/<key>' when a copy of this picture is kept here, else `url`."""
    if not url:
        return url
    k = _key(url)
    return f'icons/{k}' if os.path.isfile(os.path.join(folder(), k)) else url


def shown(url):
    """What a page shows: the copy kept here, else a Steam address (the page
    adds its size), else nothing: a Waxpeer picture is shown only as a copy."""
    got = local(url)
    if got and got.startswith('icons/'):
        return got
    return url if url and url.startswith(STEAM_IMG) else None


def pictures(names):
    """{name: shown(...) or None} for every name asked. A picture that can
    only be shown as a copy (Waxpeer's) and has none yet is copied in the
    background, so the page shows it the next time."""
    names = [n for n in dict.fromkeys(names or ()) if n]
    if not names:
        return {}
    got = lookup(names)
    out = {n: shown(got.get(n)) for n in names}
    missing = [n for n in names if not out[n] and picture_source(got.get(n))]
    if missing:
        want(missing)
    return out


def _sleep(seconds):
    time.sleep(seconds)


# Market Search (23 Oct 2026): items shown on its cards with no picture that
# can be shown yet (a Waxpeer one is shown only as a copy kept here): kept by
# the next tick too, and one is started at once (want()).
_wanted = []
WANTED_MAX = 300
_tick_lock = threading.Lock()


def want(names):
    """Keep these items' pictures here soon, in the background."""
    with _lock:
        for n in names:
            if n and n not in _wanted:
                _wanted.append(n)
        del _wanted[:-WANTED_MAX]
    threading.Thread(target=cache_tick, daemon=True, name='icons.want').start()


def cache_tick(limit=PER_TICK, fill=False):
    """Download the pictures of held items (and those want() was asked for)
    that have no copy here yet, at most `limit`, paced to the source's
    window. fill: then every other picture known (item_icons) that can only
    be shown as a copy, so every item in every section has one. One at a
    time: a tick already running leaves this one to it (left None: that one
    is counting). -> {sent, kept, left}"""
    if not _tick_lock.acquire(blocking=False):
        return {'sent': 0, 'kept': 0, 'left': None}
    try:
        return _cache_tick(limit, fill)
    except Exception as e:             # a busy database (25 Oct: twice) ends this run, not the copying
        print(f'[ICONS] copying stopped for now: {type(e).__name__}: {e}', flush=True)
        return {'sent': 0, 'kept': 0, 'left': None, 'error': type(e).__name__}
    finally:
        _tick_lock.release()


def fill():
    """The background job (every 10 minutes): one cache_tick(FILL_PER_RUN,
    fill=True) on its own thread, so the one scheduler thread isn't held for
    minutes. A run still going is left to finish."""
    if _tick_lock.locked():
        return {'started': False}
    threading.Thread(target=cache_tick, args=(FILL_PER_RUN, True), daemon=True, name='icons.fill').start()
    return {'started': True}


def _kept(url):
    return os.path.isfile(os.path.join(folder(), _key(url)))


def _urls(names_icons, known):
    return [picture_source(icon or known.get(n)) for n, icon in names_icons]


def _cache_tick(limit, fill=False):
    conn = db.connect()
    try:
        rows = [(r['market_hash_name'], r['icon'])
                for r in conn.execute('SELECT market_hash_name, icon FROM holdings WHERE quantity>0')]
        rest = [r[0] for r in conn.execute('SELECT icon FROM item_icons')] if fill else []
    finally:
        conn.close()
    with _lock:
        wanted = list(_wanted)
    known = lookup([n for n, icon in rows if not icon] + wanted)
    try:
        failed = json.loads(db.get_setting(FAILED_KEY) or '{}')
    except ValueError:
        failed = {}
    now = clock.now()
    failed = {u: t for u, t in failed.items() if now - t < RETRY_S}

    def todo_of(urls):
        return sorted({u for u in urls if u and u not in failed and not _kept(u)})
    first = todo_of(_urls(rows, known) + _urls([(n, None) for n in wanted], known))
    seen = set(first)
    # the whole list: only pictures shown as a copy (Steam's are shown from Steam)
    todo = first + [u for u in todo_of(picture_source(i) for i in rest)
                    if u not in seen and steam_picture(u) != u]
    sent = kept = 0
    held, skipped = set(), []                    # a server with a wait running: the rest next time
    asked = set(wanted)
    i = 0
    while todo and sent < limit:
        if fill:                                 # cards on screen asked for since: before the rest
            with _lock:
                new = [n for n in _wanted if n not in asked]
            if new:
                asked.update(new)
                more = lookup(new)
                todo[:0] = todo_of(picture_source(more.get(n)) for n in new)    # a later duplicate is skipped
                known.update(more)
                wanted += new
        url = todo.pop(0)
        if _kept(url) or url in failed:
            continue
        steam = steam_picture(url) == url
        src = SOURCE if steam else WAX_SOURCE
        if src in held:
            skipped.append(url)
            continue
        if i:
            _sleep(0.5)
        i += 1
        for _ in range(10):                      # its window is full for a moment: wait, don't give up the run
            if not ratelimit.admit(src):
                break
            _sleep(0.3)
        r = http.request(src, FAMILY, 'GET', url + SIZE if steam else url, budgeted=False)
        if r.status == http.SKIPPED:
            held.add(src)
            skipped.append(url)
            continue
        sent += 1
        kind = _kind(r.body) if r.ok else None
        if kind and len(r.body) <= MAX_BYTES:
            os.makedirs(folder(), exist_ok=True)
            path = os.path.join(folder(), _key(url))
            with open(path + '.part', 'wb') as f:
                f.write(r.body)
            os.replace(path + '.part', path)
            kept += 1
        else:
            failed[url] = now
    db.set_setting(FAILED_KEY, json.dumps(failed))

    def finished(n):                   # kept, failed (asked again a day later) or no picture to keep
        u = picture_source(known.get(n))
        return not u or u in failed or _kept(u)
    done = {n for n in wanted if finished(n)}
    with _lock:
        _wanted[:] = [n for n in _wanted if n not in done]
    return {'sent': sent, 'kept': kept, 'left': len({u for u in todo + skipped if not _kept(u) and u not in failed})}


def serve(path):
    """GET /icons/<key>[/size]: a kept copy, or None (the router answers 404)."""
    parts = path.split('/')
    if len(parts) < 3 or not _KEY.match(parts[2]):
        return None
    full = os.path.join(folder(), parts[2])
    if not os.path.isfile(full):
        return None
    with open(full, 'rb') as f:
        body = f.read()
    return 200, {'Content-Type': _kind(body) or 'application/octet-stream',
                 'Cache-Control': 'public, max-age=31536000, immutable'}, body


scheduler.register('icons.cache', 600, fill)


# ── every item's Steam picture (25 Oct 2026) ───────────────────────────────
# Market Search lists about 29,000 items, but a picture was known only for an
# item seen in a Steam reply or listed on Waxpeer: 85% of stickers and 77% of
# charms had none. A public list of every CS2 item, built from the game files
# (ByMykel's CSGO-API on GitHub), carries Steam's own picture address for
# about 42,000 names (it filled 12,163 of 12,397 missing, measured). Fetched
# once a week, 1 file a second; an unchanged file costs nothing (ETag). Steam's
# picture replaces a Waxpeer one (shown from Steam, the same look as every
# other Steam picture), never a Steam picture the app learned itself.
LIST_SOURCE = 'itemlist'
LIST_URL = 'https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/{}.json'
LIST_FILES = ('skins_not_grouped', 'stickers', 'sticker_slabs', 'keychains', 'crates', 'highlights',
              'agents', 'collectibles', 'graffiti', 'music_kits', 'patches', 'keys', 'pets', 'tools',
              'skins',    # 31 Oct 2026: for Browse's collections and cases (steam/itemlist.py)
              'collections')    # 1 Nov 2026: Browse's Collections (steam/itemlist.collections)
LIST_EVERY_S = 7 * 86400
LIST_AT_KEY, LIST_ETAGS_KEY = 'icons.list_at', 'icons.list_etags'
LIST_CHUNK = 500
ratelimit.register(LIST_SOURCE, 1, 1)
_list_lock = threading.Lock()


def list_pairs(items):
    """[(name, Steam picture)] from one file of the list: its market name
    (else its name), and only a picture on Steam's image servers."""
    out = []
    for x in items if isinstance(items, list) else ():
        if not isinstance(x, dict):
            continue
        n, u = x.get('market_hash_name') or x.get('name'), steam_picture(x.get('image') or '')
        if isinstance(n, str) and n and u:
            out.append((n, u))
    return out


def remember_steam(pairs):
    """Store Steam pictures: a name with no picture, or only a Waxpeer one,
    takes it; a Steam picture already known stays. LIST_CHUNK rows a write
    (a long write locks every other one out: pricing.store_points)."""
    rows = [(str(n), u, int(clock.now())) for n, u in pairs if n and u]
    conn = db.connect()
    try:
        for k in range(0, len(rows), LIST_CHUNK):
            with conn:
                conn.executemany('INSERT INTO item_icons (market_hash_name, icon, seen_at) VALUES (?,?,?) '
                                 'ON CONFLICT(market_hash_name) DO UPDATE SET icon=excluded.icon, seen_at=excluded.seen_at '
                                 'WHERE substr(item_icons.icon, 1, ?) != ?',
                                 [r + (len(STEAM_IMG), STEAM_IMG) for r in rows[k:k + LIST_CHUNK]])
    finally:
        conn.close()
    _cache['all'] = None
    return len(rows)


def list_tick(force=False):
    """Fetch the list (a week after the last full fetch, or force) and
    remember its Steam pictures. A file that fails is asked again an hour
    later. -> {files, unchanged, pictures, failed}"""
    if not _list_lock.acquire(blocking=False):
        return {'files': 0, 'unchanged': 0, 'pictures': 0, 'failed': None}
    try:
        now = clock.now()
        # 31 Oct 2026: Browse keeps a slim copy of each file (steam/itemlist.py); one missing (the
        # first run after an update) is read whole, without its ETag, before the week is up
        whole = set(itemlist.missing())
        if not force and not whole and now - float(db.get_setting(LIST_AT_KEY) or 0) < LIST_EVERY_S:
            return {'files': 0, 'unchanged': 0, 'pictures': 0, 'failed': []}
        try:
            etags = json.loads(db.get_setting(LIST_ETAGS_KEY) or '{}')
        except ValueError:
            etags = {}
        got = unchanged = pictures = 0
        failed = []
        for i, name in enumerate(LIST_FILES):
            if i:
                _sleep(1)
            for _ in range(10):
                if not ratelimit.admit(LIST_SOURCE):
                    break
                _sleep(0.3)
            r = http.request(LIST_SOURCE, FAMILY, 'GET', LIST_URL.format(name),
                             headers={'If-None-Match': etags[name]} if etags.get(name) and name not in whole else None,
                             timeout=120, budgeted=False)
            if r.status == 304:
                unchanged += 1
                continue
            try:
                items = json.loads(r.body) if r.ok else None
            except ValueError:
                items = None
            if not isinstance(items, list):            # a file with no Steam picture in it is still read
                failed.append(name)
                continue
            if name in itemlist.FILES:
                try:
                    itemlist.keep(name, items)
                except OSError as e:          # Browse waits for the next run; the pictures don't
                    print(f'[ICONS] item list: {name} not kept for Browse: {type(e).__name__}', flush=True)
            pairs = list_pairs(items)
            pictures += remember_steam(pairs)
            got += 1
            etags[name] = r.header('ETag') or ''
        db.set_setting(LIST_ETAGS_KEY, json.dumps(etags))
        if not failed:
            db.set_setting(LIST_AT_KEY, int(now))
        print(f'[ICONS] item list: {got} files read, {unchanged} unchanged, {pictures:,} Steam pictures'
              + (f'; not read: {", ".join(failed)} (asked again in an hour)' if failed else ''), flush=True)
        return {'files': got, 'unchanged': unchanged, 'pictures': pictures, 'failed': failed}
    except Exception as e:             # a picture must never break anything else
        print(f'[ICONS] item list: stopped for now: {type(e).__name__}: {e}', flush=True)
        return {'files': 0, 'unchanged': 0, 'pictures': 0, 'failed': None, 'error': type(e).__name__}
    finally:
        _list_lock.release()


def list_job():
    """The background job (hourly; list_tick waits a week between full
    fetches): on its own thread, so the scheduler isn't held for minutes."""
    if _list_lock.locked():
        return {'started': False}
    threading.Thread(target=list_tick, daemon=True, name='icons.list').start()
    return {'started': True}


scheduler.register('icons.list', 3600, list_job)


# ── copies nothing points to any more (26 Oct 2026) ───────────────────────
# The item list gave most items Steam's own picture in place of a Waxpeer one,
# so their Waxpeer copies (a few hundred MB) were kept for nothing. A copy is
# removed when no picture known (item_icons) or held (holdings) is it, and it
# is over PRUNE_AGE_S old (never one being saved now).
PRUNE_AGE_S = 2 * 86400


def prune(now=None):
    """Remove kept copies nothing points to. -> {removed, freed, kept}"""
    now = time.time() if now is None else now
    conn = db.connect()
    try:
        urls = [r[0] for r in conn.execute('SELECT icon FROM item_icons')]
        urls += [r[0] for r in conn.execute('SELECT icon FROM holdings WHERE icon IS NOT NULL')]
    finally:
        conn.close()
    wanted = set()
    for u in urls:
        if u and u.startswith('icons/'):             # stored as the copy itself
            wanted.add(u[6:].split('/')[0])
            continue
        for v in (u, picture_source(u)):
            if v:
                wanted.add(_key(v))
    removed = freed = kept = 0
    try:
        files = os.listdir(folder())
    except FileNotFoundError:
        return {'removed': 0, 'freed': 0, 'kept': 0}
    for f in files:
        if not _KEY.match(f):
            continue                                 # a .part being written, or not ours
        path = os.path.join(folder(), f)
        try:
            st = os.stat(path)
            if f in wanted or now - st.st_mtime < PRUNE_AGE_S:
                kept += 1
                continue
            os.remove(path)
            removed += 1
            freed += st.st_size
        except OSError:
            continue
    if removed:
        print(f'[ICONS] removed {removed:,} picture copies nothing uses ({freed / 1e6:.0f} MB); kept {kept:,}', flush=True)
    return {'removed': removed, 'freed': freed, 'kept': kept}


def prune_job():
    try:
        return prune()
    except Exception as e:             # a clean-up must never break anything else
        print(f'[ICONS] clean-up skipped: {type(e).__name__}: {e}', flush=True)
        return {'error': type(e).__name__}


scheduler.register('icons.prune', 86400, prune_job)
