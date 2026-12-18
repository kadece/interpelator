// Test funkcjonalny static/dzielnice.js na stubie DOM (node scripts/test_dzielnice_js.js)
const fs = require('fs');
const path = require('path');

const root = path.join(__dirname, '..');
const dane = JSON.parse(fs.readFileSync(path.join(root, 'docs/dzielnice/rembertow/dane.json'), 'utf8'));
const total = dane.dokumenty.length;

function makeEl(id) {
  const listeners = {};
  const classes = new Set();
  const el = {
    id, dataset: {}, style: {}, value: '', textContent: '', innerHTML: '',
    children: [],
    classList: {
      add: c => classes.add(c),
      remove: c => classes.delete(c),
      toggle: c => { classes.has(c) ? classes.delete(c) : classes.add(c); },
      contains: c => classes.has(c),
    },
    addEventListener: (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); },
    dispatch: ev => (listeners[ev] || []).forEach(fn => fn()),
    appendChild: c => el.children.push(c),
    querySelectorAll: sel => {
      if (sel === '.chip') return el.children.filter(c => c.isChip);
      return [];
    },
  };
  return el;
}

const ids = ['q', 'f-klub', 'f-typ', 'f-status', 'f-radny', 'f-od', 'f-do', 'clear', 'count', 'list', 'stan'];
const els = {};
ids.forEach(id => { els[id] = makeEl(id); });
// statyczne chipy rodzaju/statusu z szablonu
[['f-typ', ['interpelacja', 'zapytanie', 'wniosek']], ['f-status', ['udzielono', 'nie udzielono']]].forEach(([id, values]) => {
  values.forEach(v => {
    const b = makeEl(id + '-' + v);
    b.isChip = true;
    b.dataset.value = v;
    els[id].children.push(b);
  });
});

global.document = {
  getElementById: id => els[id] || null,
  createElement: () => makeEl('dyn'),
  querySelectorAll: () => [],
};
global.window = {};
global.fetch = url => Promise.resolve({ json: () => Promise.resolve(dane) });

require(path.join(root, 'static/dzielnice.js'));

setTimeout(() => {
  const assert = require('assert');
  // 1. render początkowy
  assert.strictEqual(els.count.textContent, `${total} z ${total} pism`, 'render początkowy: ' + els.count.textContent);
  assert.ok(els.list.innerHTML.includes('BIP →'), 'lista ma linki BIP');
  const items = (els.list.innerHTML.match(/<li class="item">/g) || []).length;
  assert.strictEqual(items, Math.min(total, 500), 'liczba elementow listy');
  // chipy klubow zbudowane
  assert.ok(els['f-klub'].children.length > 0, 'chipy klubow istnieja');
  // select radnych zbudowany
  assert.ok(els['f-radny'].children.length > 1, 'select radnych ma opcje');

  // 2. filtr statusu: klik "udzielono"
  const udzielono = els['f-status'].children.find(c => c.dataset.value === 'udzielono');
  const expectedUdzielono = dane.dokumenty.filter(d => d.status === 'udzielono').length;
  udzielono.dispatch('click');
  assert.strictEqual(els.count.textContent, `${expectedUdzielono} z ${total} pism`, 'filtr statusu: ' + els.count.textContent);
  udzielono.dispatch('click'); // off

  // 3. szukanie w temacie
  const sample = dane.dokumenty[0];
  const word = sample.temat.split(' ').find(w => w.length > 5).toLowerCase();
  const expectedQ = dane.dokumenty.filter(d =>
    [d.temat, d.radny, d.klub, d.numer, d.typ].join(' ').toLowerCase().includes(word)).length;
  els.q.value = word;
  els.q.dispatch('input');
  assert.strictEqual(els.count.textContent, `${expectedQ} z ${total} pism`, 'szukanie: ' + els.count.textContent);

  // 4. wyczyszczenie filtrow
  els.clear.dispatch('click');
  assert.strictEqual(els.count.textContent, `${total} z ${total} pism`, 'po wyczyszczeniu');

  console.log('OK: render, filtry (status, szukanie), czyszczenie — wszystko dziala (' + total + ' pism)');
}, 50);
