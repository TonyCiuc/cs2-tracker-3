"""steam/routes.py -- the HTTP routes for Steam sign-in and accounts."""
import os

import app
from app import HttpError, ok, route
from core import config, http, vault as secrets
from steam import accounts, auth, icons, trade_offers  # trade_offers: its job registers on import


def _boot():
    secrets.ensure()
    if os.environ.get('TRACK2P_FAKE_STEAM', '').strip() == '1':
        from marketplaces import fake as mfake
        from steam import fake
        global _FAKE
        _FAKE = fake.FakeSteam(polls_waiting=4, polls_scanned=2)
        http.set_transport(mfake.Router(mfake.FakeSkinport(demo=True), mfake.FakeDMarket(demo=True),
                                        mfake.FakeWaxpeer(demo=True), mfake.FakeCSFloat(), mfake.FakeSteamApis(),
                                        mfake.FakeFeeds(), mfake.FakeFrankfurter(), _FAKE))


_FAKE = None


def _fake_on():
    return os.environ.get('TRACK2P_FAKE_STEAM', '').strip() == '1'


def _health():
    return {'secrets_private': secrets.private(), 'data_dir': config.data_dir(),
            'fake_steam': os.environ.get('TRACK2P_FAKE_STEAM', '').strip() == '1'}


app._BOOT_HOOKS.append(_boot)
app._HEALTH_EXTRAS.append(_health)
app.STATIC_HANDLERS.append(('/icons/', icons.serve))     # the pictures phase: copies kept on the Pi


def _steamid(req):
    sid = str(req.json().get('steamid') or '').strip()
    if not sid.isdigit() or len(sid) != 17:
        raise HttpError(400, 'A 17-digit steamid is required.')
    return sid


def _accounts_payload():
    from steam import authfetch
    return {'accounts': accounts.list_accounts(), 'current': accounts.current(),
            'secrets_private': secrets.private(), 'secrets_encrypted': secrets.encrypted(),
            'signed_in_auto': authfetch.signed_in_auto(),
            'storage': _storage_payload(), 'trade_offers': trade_offers.status()}


def _storage_payload():
    """Full build: per account, the Steam-client sign-in for Storage Unit reads
    and the latest read (steam/storage_read.py). Never a token."""
    from steam import storage_read
    return storage_read.overview()


@route('POST', '/api/steam/signed_in_auto')
def signed_in_auto_set(req):
    """Merged app (security review): background reads of signed-in pages on/off."""
    from steam import authfetch
    authfetch.set_signed_in_auto(req.json().get('on') is True)
    return ok(_accounts_payload())


@route('POST', '/api/steam/qr/start')
def qr_start(req):
    # full build: {"for": "storage"} is the Steam-client sign-in for Storage Unit reads
    kind = req.json().get('for') if req.body else None
    if kind not in (None, '', 'web', 'storage'):
        raise HttpError(400, 'for must be web or storage.')
    try:
        return ok(auth.begin_qr(auth.PLATFORM_STEAM_CLIENT if kind == 'storage' else auth.PLATFORM_WEB_BROWSER))
    except auth.SecretsNotPrivate as e:
        raise HttpError(409, str(e))
    except auth.AuthError as e:
        raise HttpError(502, str(e))


@route('GET', '/api/steam/qr/poll')
def qr_poll(req):
    return ok(auth.poll(req.arg('handle', '')))


@route('GET', '/api/accounts')
def list_accounts(req):
    return ok(_accounts_payload())


@route('POST', '/api/accounts/switch')
def switch(req):
    try:
        accounts.switch(_steamid(req))
    except accounts.AccountError as e:
        raise HttpError(400, str(e))
    return ok(_accounts_payload())


RESOLVE = None    # merged app: fn(text) -> SteamID64 or None (the tracker's profile-link resolver; watched accounts)


# ── platform step 2: watched accounts (watch-only; never in the Portfolio) ──

@route('GET', '/api/watched')
def watched_list(req):
    from steam import watched
    return ok({'watched': watched.listing(), 'max': watched.MAX})


@route('POST', '/api/watched')
def watched_act(req):
    """action 'add' (id: a SteamID64 or a profile link; name), 'rename'
    (steamid, name) or 'remove' (steamid)."""
    from steam import watched
    j = req.json()
    action = j.get('action')
    try:
        if action == 'add':
            text = str(j.get('id') or '').strip()
            sid = text if (text.isdigit() and len(text) == 17) else None
            if sid is None and RESOLVE:
                try:
                    sid = RESOLVE(text)
                except Exception:
                    sid = None
            return ok({'watched': watched.add(sid or text, j.get('name')), 'added': sid, 'max': watched.MAX})
        if action == 'rename':
            return ok({'watched': watched.rename(str(j.get('steamid') or ''), j.get('name')), 'max': watched.MAX})
        if action == 'remove':
            return ok({'watched': watched.remove(str(j.get('steamid') or '')), 'max': watched.MAX})
    except watched.WatchError as e:
        raise HttpError(400, str(e))
    raise HttpError(400, f'Unknown action: {action!r}')


@route('POST', '/api/accounts/remove')
def remove(req):
    try:
        accounts.remove(_steamid(req))
    except accounts.AccountError as e:
        raise HttpError(400, str(e))
    return ok(_accounts_payload())


@route('POST', '/api/fake/advance')
def fake_advance(req):
    """Offline demo only (TRACK2P_FAKE_STEAM=1): change the fake inventory,
    inventory history and Market history as if a day had passed."""
    if not _fake_on() or _FAKE is None:
        raise HttpError(404, 'Not found.')
    from core import clock
    from steam import fake
    return ok(fake.advance_demo(_FAKE, clock.now()))


@route('POST', '/api/fake/price_history')
def fake_price_history(req):
    """Offline demo only (TRACK2P_FAKE_STEAM=1): made-up daily prices for the
    90 days before each latest read, so the charts have shape."""
    if not _fake_on():
        raise HttpError(404, 'Not found.')
    from marketplaces import fake as mfake
    from portfolio import price_history
    n = mfake.seed_price_history(days=90)
    price_history.rollup()
    return ok({'added': n})


@route('POST', '/api/steam/prices/resume')
def steam_prices_resume(req):
    """Turn Steam prices back on after they turned themselves off (v1.2)."""
    from steam import prices as sprices
    return ok({'state': sprices.resume()})


# ── Full build: Storage Units, read through CS2's Game Coordinator ──

@route('POST', '/api/storage/sign_out')
def storage_sign_out(req):
    """Forget one account's Steam-client sign-in (the web one stays)."""
    sid = _steamid(req)
    return ok({'signed_out': auth.client_sign_out(sid), **_accounts_payload()})


@route('POST', '/api/storage/read')
def storage_read_start(req):
    """A button press: read this account's Storage Units in the background."""
    from steam import storage_read
    j = req.json()
    return ok(storage_read.start(_steamid(req), dry_run=j.get('dry_run') is not False))


@route('POST', '/api/trade_offers/check')
def trade_offers_check(req):
    """Full build, Step 5: a button press: every account's trade offers now
    (a web sign-in may be used, the switch notwithstanding: you pressed it)."""
    return ok({sid: trade_offers.sync_account(sid, by_button=True) for sid in trade_offers.checkable()})


@route('POST', '/api/trade_offers/auto_gift')
def trade_offers_auto_gift(req):
    """1 Nov 2026: accept gifts by themselves on this account, on or off (Settings)."""
    from steam import authfetch
    j = req.json()
    sid = _steamid(req)
    if sid not in accounts.active_steamids():
        raise HttpError(400, 'That account is not in your Portfolio.')
    on = j.get('on') is True
    if on and not authfetch.signed_in_auto():
        raise HttpError(400, 'Switch on "Read my signed-in Steam pages by themselves" first: offers are only read by themselves then.')
    trade_offers.set_auto(sid, on)
    return ok(_accounts_payload())


@route('POST', '/api/trade_offers/owner')
def trade_offers_owner(req):
    """Which account the Steam Web API key belongs to ('' = none of them)."""
    sid = str(req.json().get('steamid') or '').strip()
    if sid and sid not in accounts.active_steamids():
        raise HttpError(400, 'That account is not in your Portfolio.')
    trade_offers.set_owner(sid)
    return ok(trade_offers.status())


@route('GET', '/api/storage/reads')
def storage_reads_list(req):
    """Platform step 2: one account's Storage Units reads, newest first, each
    with its report and whether it can be undone (the newest applied one)."""
    from portfolio import confirmations
    sid = str(req.arg('steamid') or '').strip()
    if not (sid.isdigit() and len(sid) == 17):
        raise HttpError(400, 'A 17-digit steamid is required.')
    return ok({'reads': confirmations.storage_reads(sid)})


@route('GET', '/api/storage/status')
def storage_read_status(req):
    from steam import storage_read
    sid = str(req.arg('steamid') or '').strip()
    if not (sid.isdigit() and len(sid) == 17):
        raise HttpError(400, 'A 17-digit steamid is required.')
    return ok(storage_read.status(sid))
