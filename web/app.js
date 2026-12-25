// Runs after the dashboard's own script and replaces the parts that talk to the
// local server. The dashboard's functions are globals, so assigning to them is
// enough and the template stays the same for both. MODE and SITE come from build.py.

for (const [lang, t] of Object.entries(I18N)) {
  const s = SITE[lang];
  Object.assign(t, {
    refresh: s.up, stopTracking: s.wipe, confirmRemove: s.wipeQ,
    // an export is always the visitor's own account
    recipOtherA: t.recipSelfA, recipOtherB: t.recipSelfB,
  }, s);
}
document.body.dataset.mode = MODE;
trackable = () => null;                       // no server, so nothing to add by name
const rf = document.getElementById('rf');

if (MODE === 'demo') {
  scan = () => {};
  // the accounts are invented; do not send anyone to whoever owns the name
  document.addEventListener('click', e => { if (e.target.closest('#main a')) e.preventDefault(); });
  const note = document.createElement('div');
  note.className = 'demo-bar';
  document.getElementById('accts').before(note);
  const paint = paintChrome;
  paintChrome = () => {
    paint();
    note.innerHTML = '<span>' + tx('demoNote') + '</span><a href="/app/">' + tx('cta_try') + '</a>';
  };
  paintChrome();
} else {
  const KEY = 'fl-exports';
  // On a shared computer the lists go to sessionStorage, which the browser
  // empties when the tab closes. "shared" is that choice.
  let saved = {}, shared = false;
  try {
    shared = !!sessionStorage.getItem(KEY);
    saved = cleanSaved(JSON.parse((shared ? sessionStorage : localStorage).getItem(KEY)));
  } catch (e) { /* start empty */ }
  const store = () => {
    try {
      const box = shared ? sessionStorage : localStorage;
      if (Object.keys(saved).length) box.setItem(KEY, JSON.stringify(saved)); else box.removeItem(KEY);
      return true;
    } catch (e) { return false; }
  };

  const input = document.createElement('input');
  input.type = 'file'; input.multiple = true; input.accept = '.zip,.json,.html'; input.hidden = true;
  document.body.append(input);
  rf.querySelector('svg').innerHTML = '<path d="M12 16V4M7 9l5-5 5 5M4 20h16"/>';
  scan = () => input.click();

  const draw = build;
  build = () => {
    DATA.targets = Object.fromEntries(Object.entries(saved).map(([n, s]) => [n, toTarget(n, s)]));
    draw();
    const empty = !Object.keys(saved).length;
    document.body.classList.toggle('blank', empty);
    if (!empty) {
      const p = document.createElement('p');
      p.className = 'safe';
      p.innerHTML = '<button class="tact" id="backup">' + tx('backup') + '</button> ' + tx('backupHint');
      document.getElementById('main').append(p);
      p.firstChild.onclick = () => {
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob([JSON.stringify({ followlens: 1, exports: saved })], { type: 'application/json' }));
        a.download = 'followlens-backup-' + stamp(Date.now()).slice(0, 10) + '.json';
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1500);
      };
      return;
    }
    const step = i => '<li><b>' + tx('s' + i + '_t') + '</b><span>' + tx('s' + i + '_d') + '</span></li>';
    document.getElementById('main').innerHTML = '<button class="drop" onclick="scan()"><b>' + tx('drop') + '</b><span>' + tx('drop2')
      + '</span></button><label class="safe pick"><input type="checkbox" id="shared"' + (shared ? ' checked' : '') + '>' + tx('sharedPc')
      + '</label><p class="safe"><b>' + tx('priv_h') + '.</b> ' + tx('priv_d') + '</p><ol class="steps">' + [1, 2, 3].map(step).join('')
      + '</ol><p class="safe"><a href="' + (LANG === 'tr' ? '/tr/guide/' : '/guide/') + '">' + tx('guide') + '</a> &nbsp; <a href="/demo/">' + tx('cta_demo') + '</a></p>';
    document.getElementById('shared').onchange = e => { shared = e.target.checked; };
  };

  const open = async files => {
    if (!files.length) return;
    try {
      const back = files.length === 1 && /\.json$/i.test(files[0].name) ? restore(saved, await files[0].text()) : null;
      if (back) {
        saved = back;
        const ok = store();
        build();
        toast(tx(ok ? 'restored' : 'errFull'), ok ? 0 : 9000);
        return;
      }
      const x = await readExport(files), names = Object.keys(saved);
      // loose files do not say whose they are; with one account saved, assume that one
      const who = x.account || (names.length === 1 ? names[0] : 'my_account');
      saved[who] = addSnapshot(saved[who], { at: x.at, following: x.following, followers: x.followers });
      const kept = store();
      build(); show(who);
      toast(kept ? tx('added', { n: who }) : tx('errFull'), kept ? 0 : 9000);
    } catch (e) {
      toast(tx(e.message === 'lists' ? 'errLists' : 'errZip'), 9000);
    }
  };
  input.onchange = () => { open([...input.files]).then(() => { input.value = ''; }); };
  for (const type of ['dragover', 'dragleave', 'drop']) {
    document.addEventListener(type, e => {
      e.preventDefault();
      document.body.classList.toggle('over', type === 'dragover');
      if (type === 'drop') open([...e.dataTransfer.files]);
    });
  }
  untrack = n => {
    if (!confirm(tx('confirmRemove', { n }))) return;
    delete saved[n]; store(); build();
  };
  paintChrome(); build();
}
