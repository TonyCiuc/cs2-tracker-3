#!/usr/bin/env node
// portfolio/gc/read_storage.js -- read every Storage Unit of one Steam account
// through CS2's Game Coordinator (full build, 19 Oct 2026).
//
// Run by steam/storage_read.py, never by hand. Input: ONE JSON line on stdin,
//   {"refresh_token": "...", "steamid": "7656...", "mode": "storage"}
//   {"refresh_token": "...", "steamid": "7656...", "mode": "inspect", "link": "steam://rungame/730/..."}
// The token arrives only on stdin: never in argv, the environment, a file or
// any output line.
//
// Output: JSON lines on stdout, one object each, and nothing else:
//   {"type":"stage","stage":"logon"|"playing"|"gc"|"units"|"done"}
//   {"type":"account","steamid":"7656..."}
//   {"type":"inventory","items":[...]}            the main inventory (not storage contents)
//   {"type":"unit","unit_id":"...","name":"...","item_count":N,"loaded":M,"items":[...]}
//   {"type":"inspect","item":{...}}
//   {"type":"error","code":"in_game"|"token_rejected"|"timeout"|"no_gc"|"unit_failed"|"steam","message":"..."}
//   {"type":"done","units":N}
//
// Safety, by construction:
//   * read-only: nothing here moves, renames, trades or deletes an item;
//   * never kicks a game: gamesPlayed() without `force`, never
//     kickPlayingSession(). If the account plays a game elsewhere (CS2 open on
//     the PC), it stops with code "in_game" before asking for anything;
//   * invisible to friends; nothing written to disk (dataDirectory null);
//   * one overall timeout, then it plays nothing, logs off and exits.
'use strict';

const SteamUser = require('steam-user');
const GlobalOffensive = require('globaloffensive');

const OVERALL_MS = 170 * 1000;
const GC_MS = 60 * 1000;
const UNIT_MS = 40 * 1000;
const PLAYING_STATE_MS = 6 * 1000;
const STORAGE_UNIT_DEF = 1201;

function out(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
}

let client = null;
let finished = false;

function finish(code) {
  if (finished) return;
  finished = true;
  try { if (client) { client.gamesPlayed([]); client.logOff(); } } catch (e) { /* leaving anyway */ }
  // give the log-off a moment to go out, then leave whatever is still open
  setTimeout(() => process.exit(code), 1500).unref();
}

function fail(code, message) {
  out({type: 'error', code, message: String(message || code).slice(0, 300)});
  finish(1);
}

function attrBytes(a) {
  if (!a) return null;
  const v = a.value_bytes;
  if (!v) return null;
  try {
    if (Buffer.isBuffer(v)) return v.toString('base64');
    if (v.buffer) return Buffer.from(v.toBuffer ? v.toBuffer() : v.buffer).toString('base64');
  } catch (e) { /* not decodable: left out */ }
  return null;
}

function slim(it) {
  // only what naming, pricing and matching need; never the owner's other data
  const s = {
    id: String(it.id),
    def_index: it.def_index,
    paint_index: it.paint_index != null ? it.paint_index : null,
    paint_wear: it.paint_wear != null ? it.paint_wear : null,
    paint_seed: it.paint_seed != null ? it.paint_seed : null,
    quality: it.quality,
    rarity: it.rarity,
    origin: it.origin,
    custom_name: it.custom_name || null,
    kill_eater_value: it.kill_eater_value != null ? it.kill_eater_value : null,
    tradable_after: it.tradable_after instanceof Date && !isNaN(it.tradable_after) ? Math.floor(it.tradable_after.getTime() / 1000) : null,
    casket_id: it.casket_id || null,
    casket_contained_item_count: it.casket_contained_item_count != null ? it.casket_contained_item_count : null,
    stickers: (it.stickers || []).map(x => ({slot: x.slot, sticker_id: x.sticker_id, wear: x.wear != null ? x.wear : null})),
    keychains: (it.keychains || []).map(x => ({slot: x.slot, sticker_id: x.sticker_id, pattern: x.pattern != null ? x.pattern : null})),
    attribute: (it.attribute || []).map(a => ({def_index: a.def_index, value: a.value != null ? a.value : null, bytes: attrBytes(a)})),
  };
  return s;
}

function readInput() {
  return new Promise((resolve, reject) => {
    let buf = '';
    process.stdin.setEncoding('utf8');
    process.stdin.on('data', d => {
      buf += d;
      if (buf.length > 64 * 1024) reject(new Error('input too large'));
    });
    process.stdin.on('end', () => {
      try { resolve(JSON.parse(buf.split('\n')[0] || '{}')); } catch (e) { reject(new Error('input is not JSON')); }
    });
    process.stdin.on('error', reject);
  });
}

function waitFor(emitter, event, ms) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => { emitter.removeListener(event, on); reject(new Error('timeout:' + event)); }, ms);
    function on(...args) { clearTimeout(t); resolve(args); }
    emitter.once(event, on);
  });
}

function casketContents(csgo, id) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error('timeout')), UNIT_MS);
    csgo.getCasketContents(id, (err, items) => {
      clearTimeout(t);
      if (err) reject(err); else resolve(items || []);
    });
  });
}

async function main() {
  const input = await readInput();
  const token = String(input.refresh_token || '');
  const steamid = String(input.steamid || '');
  if (!token || !/^\d{17}$/.test(steamid)) return fail('bad_input', 'a refresh token and a 17-digit steamid are needed');
  setTimeout(() => fail('timeout', 'the read took longer than ' + Math.round(OVERALL_MS / 1000) + ' s'), OVERALL_MS).unref();

  client = new SteamUser({dataDirectory: null, autoRelogin: false, renewRefreshTokens: false});
  const csgo = new GlobalOffensive(client);
  let playing = {blocked: false, appid: 0};
  let gcReady = false;

  client.on('error', err => {
    const r = err && err.eresult;
    const rejected = r === SteamUser.EResult.InvalidPassword || r === SteamUser.EResult.AccessDenied
      || r === SteamUser.EResult.Expired || r === SteamUser.EResult.Revoked || /token/i.test(String(err && err.message));
    fail(rejected ? 'token_rejected' : 'steam', rejected ? 'Steam refused the sign-in: sign in for Storage Units again'
      : 'Steam: ' + String((err && err.message) || err));
  });
  client.on('playingState', (blocked, appid) => {
    playing = {blocked: !!blocked, appid: appid || 0};
    if (blocked && !finished) {
      // CS2 (or another game) started elsewhere on this account: stop, never kick it
      fail('in_game', 'This account is playing a game on another computer. Close CS2 and try again.');
    }
  });
  csgo.on('connectedToGC', () => { gcReady = true; });

  out({type: 'stage', stage: 'logon'});
  // a random logonID, so this session never replaces the PC's own (same public IP)
  client.logOn({refreshToken: token, steamID: steamid, logonID: Math.floor(Math.random() * 0x7fffffff) + 1,
                machineName: 'cs2tracker'});
  await waitFor(client, 'loggedOn', 30 * 1000).catch(() => { throw Object.assign(new Error('Steam did not answer the sign-in'), {code: 'steam'}); });
  if (finished) return;
  out({type: 'account', steamid: client.steamID ? client.steamID.getSteamID64() : steamid});
  try { client.setPersona(SteamUser.EPersonaState.Invisible); } catch (e) { /* stays offline: fine */ }

  // Steam says whether another session plays a game right after the logon
  await waitFor(client, 'playingState', PLAYING_STATE_MS).catch(() => null);
  if (finished) return;
  if (playing.blocked) return fail('in_game', 'This account is playing a game on another computer. Close CS2 and try again.');

  out({type: 'stage', stage: 'playing'});
  client.gamesPlayed([730]);        // no `force`: a game running elsewhere is never kicked
  if (!gcReady) await waitFor(csgo, 'connectedToGC', GC_MS).catch(() => { throw Object.assign(new Error("CS2's Game Coordinator did not answer"), {code: 'no_gc'}); });
  if (finished) return;
  out({type: 'stage', stage: 'gc'});

  if (input.mode === 'inspect') {
    const link = String(input.link || '');
    const item = await new Promise((resolve, reject) => {
      const t = setTimeout(() => reject(Object.assign(new Error('the inspect request timed out'), {code: 'timeout'})), 15 * 1000);
      csgo.inspectItem(link, it => { clearTimeout(t); resolve(it); });
    });
    out({type: 'inspect', item: {defindex: item.defindex, paintindex: item.paintindex, paintwear: item.paintwear,
                                 paintseed: item.paintseed, quality: item.quality, rarity: item.rarity,
                                 killeatervalue: item.killeatervalue, itemid: String(item.itemid || '')}});
    out({type: 'done', units: 0});
    return finish(0);
  }

  const inv = csgo.inventory || [];
  const units = inv.filter(it => it.def_index === STORAGE_UNIT_DEF && it.casket_contained_item_count != null);
  out({type: 'inventory', items: inv.filter(it => !it.casket_id).map(slim)});
  out({type: 'stage', stage: 'units'});
  for (const u of units) {
    if (finished) return;
    const id = String(u.id);
    let items;
    try {
      items = await casketContents(csgo, id);
    } catch (e) {
      out({type: 'unit', unit_id: id, name: u.custom_name || null, item_count: u.casket_contained_item_count,
           loaded: 0, items: [], error: String((e && e.message) || e).slice(0, 200)});
      continue;
    }
    // the GC may also have loaded some into `inventory`: everything with this casket id counts once
    const byId = new Map();
    for (const it of items.concat((csgo.inventory || []).filter(x => String(x.casket_id || '') === id))) {
      if (String(it.casket_id || id) === id) byId.set(String(it.id), it);
    }
    const list = [...byId.values()].map(slim);
    out({type: 'unit', unit_id: id, name: u.custom_name || null, item_count: u.casket_contained_item_count,
         loaded: list.length, items: list});
  }
  out({type: 'done', units: units.length});
  finish(0);
}

main().catch(e => fail((e && e.code) || 'steam', (e && e.message) || e));
