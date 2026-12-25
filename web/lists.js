// Reads an Instagram data export in the browser and turns it into the structure
// the dashboard draws. No DOM state and no network here, so node can test it.

const NAME = /^[A-Za-z0-9._]{1,30}$/;
const LIST_FILE = /(?:^|\/)(followers|following)(?:_\d+)?\.(json|html)$/i;

const fromHref = h => (/instagram\.com\/(?:_u\/)?([^/?#]+)\/?(?:[?#].*)?$/i.exec(h || '') || [])[1];

// Usernames end up in markup, so anything that is not shaped like one is dropped.
function parseList(text, type) {
  const rows = [];
  if (type === 'html') {
    for (const m of text.matchAll(/<a\b[^>]*?\bhref="([^"]+)"/gi)) rows.push([fromHref(m[1]), 0]);
  } else {
    const json = JSON.parse(text);
    const list = Array.isArray(json) ? json : Object.values(json).find(Array.isArray) || [];
    for (const e of list) {
      const d = (e.string_list_data || [])[0] || {};
      // "following" files carry the name in title, "followers" files in value
      rows.push([[d.value, e.title, fromHref(d.href)].find(n => NAME.test(n || '')), d.timestamp || 0]);
    }
  }
  return rows.filter(r => NAME.test(r[0] || ''));
}

// Minimal ZIP reader: central directory, then only the entries asked for. The
// file is sliced, never loaded whole, so an export full of photos still opens.
async function unzip(file, want) {
  const view = async (a, b) => new DataView(await file.slice(a, b).arrayBuffer());
  const tailAt = Math.max(0, file.size - 65557), tail = await view(tailAt, file.size);
  let e = tail.byteLength - 22;
  while (e >= 0 && tail.getUint32(e, true) !== 0x06054b50) e--;
  if (e < 0) throw new Error('zip');
  const size = tail.getUint32(e + 12, true), start = tail.getUint32(e + 16, true);
  // ponytail: no ZIP64 (exports over 4 GB); the page tells people to unzip those first
  if (start === 0xffffffff || start + size > file.size) throw new Error('zip');
  const dir = await view(start, start + size), out = [];
  for (let p = 0; p + 46 <= dir.byteLength && dir.getUint32(p, true) === 0x02014b50;) {
    const method = dir.getUint16(p + 10, true), packed = dir.getUint32(p + 20, true);
    const nameLen = dir.getUint16(p + 28, true), at = dir.getUint32(p + 42, true);
    const name = new TextDecoder().decode(new Uint8Array(dir.buffer, p + 46, nameLen));
    p += 46 + nameLen + dir.getUint16(p + 30, true) + dir.getUint16(p + 32, true);
    if (!want.test(name)) continue;
    const head = await view(at, at + 30);
    const from = at + 30 + head.getUint16(26, true) + head.getUint16(28, true);
    let body = file.slice(from, from + packed).stream();
    if (method === 8) body = body.pipeThrough(new DecompressionStream('deflate-raw'));
    else if (method !== 0) throw new Error('zip');
    out.push({ name, text: await new Response(body).text() });
  }
  return out;
}

const pad = n => String(n).padStart(2, '0');
function stamp(ms) {
  const d = new Date(ms);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

// One export (a ZIP, or the loose list files) -> {account, at, following, followers}
async function readExport(files) {
  const parts = [];
  let account = null, at = null;
  for (const f of files) {
    const m = /^instagram-([A-Za-z0-9._]{1,30})-(\d{4}-\d\d-\d\d)/.exec(f.name);
    if (m) { account = m[1].toLowerCase(); at = m[2]; }
    if (/\.zip$/i.test(f.name)) parts.push(...await unzip(f, LIST_FILE));
    else if (LIST_FILE.test(f.name)) parts.push({ name: f.name, text: await f.text() });
  }
  const got = { followers: [], following: [] }, seen = new Set();
  for (const { name, text } of parts) {
    const [, kind, type] = LIST_FILE.exec(name);
    seen.add(kind.toLowerCase());
    got[kind.toLowerCase()].push(...parseList(text, type.toLowerCase()));
  }
  if (seen.size < 2 || !(got.followers.length + got.following.length)) throw new Error('lists');
  const names = rows => [...new Set(rows.sort((a, b) => b[1] - a[1]).map(r => r[0].toLowerCase()))];
  // The date in the file name survives copying; the file's own clock adds the time.
  const saved = stamp(files[0].lastModified);
  return {
    account, at: at && !saved.startsWith(at) ? at + 'T00:00:00' : saved,
    following: names(got.following), followers: names(got.followers),
  };
}

// Same export again replaces itself instead of adding an empty scan.
function addSnapshot(list, snap) {
  return [...(list || []).filter(s => s.at !== snap.at), snap].sort((a, b) => a.at < b.at ? -1 : 1);
}

// What comes back from browser storage is checked again before it reaches markup.
function cleanSaved(all) {
  const names = l => (Array.isArray(l) ? l : []).filter(n => NAME.test(n)), out = {};
  for (const [who, snaps] of Object.entries(all || {})) {
    const good = (Array.isArray(snaps) ? snaps : []).filter(s => s && /^[\dT:-]{7,19}$/.test(s.at))
      .map(s => ({ at: s.at, following: names(s.following), followers: names(s.followers) }));
    if (NAME.test(who) && good.length) out[who] = good;
  }
  return out;
}

// Adds a backup file's snapshots to what is already here; null if it is not a backup.
function restore(saved, text) {
  let file;
  try { file = JSON.parse(text); } catch (e) { return null; }
  const back = file && file.followlens === 1 ? cleanSaved(file.exports) : {};
  if (!Object.keys(back).length) return null;
  const out = { ...saved };
  for (const [who, snaps] of Object.entries(back)) for (const s of snaps) out[who] = addSnapshot(out[who], s);
  return out;
}

const minus = (a, b) => { const s = new Set(b); return a.filter(x => !s.has(x)).sort(); };

// Snapshots (oldest first) -> the entry report_html.py builds on the server side
function toTarget(account, snaps) {
  const kind = k => {
    const history = [];
    snaps.forEach((s, i) => {
      if (!i) return;
      const added = minus(s[k], snaps[i - 1][k]), removed = minus(snaps[i - 1][k], s[k]);
      if (added.length || removed.length) history.unshift({ at: s.at, added, removed });
    });
    const last = snaps[snaps.length - 1];
    return {
      current: { at: last.at, count: last[k].length, usernames: last[k] },
      history, series: snaps.map(s => ({ at: s.at, count: s[k].length })), scans: snaps.length,
    };
  };
  const { following, followers } = snaps[snaps.length - 1], oneWay = minus(following, followers);
  return {
    display: account, tracked: true, following: kind('following'), followers: kind('followers'),
    compare: { not_following_back: oneWay, not_followed_back: minus(followers, following) },
    stats: { following: following.length, followers: followers.length, mutual: following.length - oneWay.length },
  };
}

if (typeof module !== 'undefined') module.exports = { parseList, readExport, addSnapshot, cleanSaved, restore, toTarget };
