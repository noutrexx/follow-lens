const test = require('node:test');
const assert = require('node:assert');
const { deflateRawSync } = require('node:zlib');
const { parseList, readExport, addSnapshot, cleanSaved, restore, toTarget } = require('./lists.js');

// a real ZIP layout, one deflated entry per file
function zip(files) {
  const body = [], dir = [];
  let at = 0;
  for (const [name, text] of Object.entries(files)) {
    const n = Buffer.from(name), raw = Buffer.from(text), data = deflateRawSync(raw);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0); local.writeUInt16LE(8, 8); local.writeUInt16LE(n.length, 26);
    const c = Buffer.alloc(46);
    c.writeUInt32LE(0x02014b50, 0); c.writeUInt16LE(8, 10); c.writeUInt32LE(data.length, 20);
    c.writeUInt32LE(raw.length, 24); c.writeUInt16LE(n.length, 28); c.writeUInt32LE(at, 42);
    body.push(local, n, data); dir.push(c, n); at += 30 + n.length + data.length;
  }
  const d = Buffer.concat(dir), end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt32LE(d.length, 12); end.writeUInt32LE(at, 16);
  return Buffer.concat([...body, d, end]);
}
const dir = 'connections/followers_and_following/';
const follower = (value, timestamp) => ({ title: '', string_list_data: [{ value, timestamp }] });
const followed = (title, timestamp) => ({ title, string_list_data: [{ href: 'https://www.instagram.com/_u/' + title, timestamp }] });

test('reads both lists from a ZIP, newest first, and ignores the other files', async () => {
  const f = new File([zip({
    [dir + 'followers_1.json']: JSON.stringify([follower('ann', 1), follower('bob', 5)]),
    [dir + 'followers_2.json']: JSON.stringify([follower('cem', 9)]),
    [dir + 'following.json']: JSON.stringify({ relationships_following: [followed('bob', 2)] }),
    [dir + 'following_hashtags.json']: JSON.stringify([follower('nope', 1)]),
  })], 'instagram-my.name-2026-03-04-AbC.zip', { lastModified: 0 });
  assert.deepStrictEqual(await readExport([f]), {
    account: 'my.name', at: '2026-03-04T00:00:00', following: ['bob'], followers: ['cem', 'bob', 'ann'],
  });
});

test('reads the HTML format', () => {
  const html = '<a target="_blank" href="https://www.instagram.com/ann">ann</a><a href="https://www.instagram.com/_u/bob">bob</a><a href="https://help.example/">x</a>';
  assert.deepStrictEqual(parseList(html, 'html').map(r => r[0]), ['ann', 'bob']);
});

test('drops names that could carry markup', () => {
  assert.deepStrictEqual(parseList(JSON.stringify([follower('<img onerror=x>', 1)]), 'json'), []);
});

test('refuses an export without both lists, and a broken ZIP', async () => {
  await assert.rejects(readExport([new File(['[]'], 'followers_1.json')]), /lists/);
  await assert.rejects(readExport([new File(['not a zip'], 'a.zip')]), /zip/);
});

test('checks what browser storage hands back', () => {
  const ok = { at: '2026-01-01T00:00:00', following: ['a', '<b>'], followers: [] };
  assert.deepStrictEqual(cleanSaved({ me: [ok, { at: '<i>' }], "x'y": [ok] }),
    { me: [{ at: ok.at, following: ['a'], followers: [] }] });
  assert.deepStrictEqual(cleanSaved(null), {});
});

test('restores a backup into what is already saved', () => {
  const snap = at => ({ at, following: ['a'], followers: ['b'] });
  const file = JSON.stringify({ followlens: 1, exports: { me: [snap('2026-01-01')], you: [snap('2026-01-01')] } });
  const out = restore({ me: [snap('2026-02-01')] }, file);
  assert.deepStrictEqual(out.me.map(s => s.at), ['2026-01-01', '2026-02-01']);
  assert.deepStrictEqual(Object.keys(out), ['me', 'you']);
  for (const other of ['[]', 'null', 'x', '{"followlens":1}']) assert.strictEqual(restore({}, other), null);
});

test('diffs snapshots and counts mutuals', () => {
  let s = addSnapshot([], { at: '2026-02', following: ['a', 'b'], followers: ['b', 'c'] });
  s = addSnapshot(s, { at: '2026-01', following: ['a'], followers: ['a', 'c'] });
  s = addSnapshot(s, { at: '2026-02', following: ['a', 'b'], followers: ['b', 'c'] });
  const t = toTarget('me', s);
  assert.strictEqual(t.followers.scans, 2);
  assert.deepStrictEqual(t.followers.history, [{ at: '2026-02', added: ['b'], removed: ['a'] }]);
  assert.deepStrictEqual(t.compare, { not_following_back: ['a'], not_followed_back: ['c'] });
  assert.deepStrictEqual(t.stats, { following: 2, followers: 2, mutual: 1 });
});
