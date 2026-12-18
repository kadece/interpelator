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
    children: [], hidden: false, open: false,
    classList: {
      add: c => classes.add(c),
      remove: c => classes.delete(c),
      toggle: c => { classes.has(c) ? classes.delete(c) : classes.add(c); },
      contains: c => classes.has(c),
    },
    addEventListener: (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); },
    dispatch: (ev, arg) => (listeners[ev] || []).forEach(fn => fn(arg)),
    appendChild: c => el.children.push(c),
    querySelectorAll: sel => {
      if (sel === '.chip') return el.children.filter(c => c.isChip || c.className === 'chip');
      return [];
    },
  };
  return el;
}

const ids = ['q', 'f-klub', 'f-typ', 'f-status', 'f-radny', 'f-od', 'f-do', 'clear', 'count', 'list', 'stan',
  'stats', 'stats-sum', 'stats-body', 'chart-time', 'chart-time-axis', 'chart-klub', 'chart-radny',
  'radny-all', 'radny-sub', 'tip'];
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
    [d.temat, (d.radni || []).join(' '), d.klub, d.numer, d.typ].join(' ').toLowerCase().includes(word)).length;
  els.q.value = word;
  els.q.dispatch('input');
  assert.strictEqual(els.count.textContent, `${expectedQ} z ${total} pism`, 'szukanie: ' + els.count.textContent);

  // 4. wyczyszczenie filtrow
  els.clear.dispatch('click');
  assert.strictEqual(els.count.textContent, `${total} z ${total} pism`, 'po wyczyszczeniu');

  // 5. podsumowanie statystyk (takze przy zwinietym panelu)
  const answered = dane.dokumenty.filter(d => d.status === 'udzielono').length;
  const pct = Math.round(100 * answered / total);
  assert.strictEqual(els['stats-sum'].textContent, `· ${total} pism, ${pct}% z odpowiedzią`,
    'podsumowanie statystyk: ' + els['stats-sum'].textContent);

  // 6. rozwiniecie panelu statystyk renderuje wykresy
  els.stats.open = true;
  els.stats.dispatch('toggle');
  assert.ok(els['chart-time'].innerHTML.includes('data-month'), 'wykres czasu ma kolumny');
  assert.ok(els['chart-klub'].innerHTML.includes('bar-row'), 'wykres klubow ma slupki');
  assert.ok(els['chart-radny'].innerHTML.includes('bar-row'), 'wykres radnych ma slupki');

  const countBy = key => {
    const c = {};
    dane.dokumenty.forEach(d => {
      const vals = key === 'radny' ? (d.radni || []) : [d[key]];
      vals.forEach(v => { if (v) c[v] = (c[v] || 0) + 1; });
    });
    return c;
  };
  const kluby = countBy('klub');
  const topKlub = Object.keys(kluby).sort((a, b) => kluby[b] - kluby[a])[0];
  assert.ok(els['chart-klub'].innerHTML.includes('data-value="' + topKlub.replace(/"/g, '&quot;') + '"'),
    'wyres klubow zawiera najliczniejszy klub: ' + topKlub);
  const radni = countBy('radny');
  const nRadnych = Object.keys(radni).length;
  const barsRadny = (els['chart-radny'].innerHTML.match(/class="bar-row"/g) || []).length;
  assert.strictEqual(barsRadny, Math.min(10, nRadnych), 'wykres radnych: top 10');
  assert.strictEqual(els['radny-all'].hidden, nRadnych <= 10, 'przycisk "wszyscy radni" widoczny tylko przy >10');

  // 7. klik w slupek klubu zawęża filtr i synchronizuje chip
  const row = { getAttribute: n => ({ 'data-key': 'klub', 'data-value': topKlub })[n] };
  els['stats-body'].dispatch('click', { target: { closest: sel => (sel === '.bar-row' ? row : null) } });
  assert.strictEqual(els.count.textContent, `${kluby[topKlub]} z ${total} pism`, 'klik w slupek klubu: ' + els.count.textContent);
  const chipKlub = els['f-klub'].children.find(c => c.dataset.value === topKlub);
  assert.ok(chipKlub.classList.contains('active'), 'chip klubu zsynchronizowany po kliknieciu w statystyke');
  // klik ponowny odfiltrowuje
  els['stats-body'].dispatch('click', { target: { closest: sel => (sel === '.bar-row' ? row : null) } });
  assert.strictEqual(els.count.textContent, `${total} z ${total} pism`, 'ponowny klik zdejmuje filtr klubu');

  // 8. klik w kolumne miesiaca ustawia filtr dat
  const months = dane.dokumenty.map(d => (d.data || '').slice(0, 7)).filter(Boolean).sort();
  const month = months[0];
  const expectedMonth = dane.dokumenty.filter(d => (d.data || '').slice(0, 7) === month).length;
  const col = { getAttribute: n => (n === 'data-month' ? month : null) };
  els['stats-body'].dispatch('click', { target: { closest: sel => (sel === '.col' ? col : null) } });
  assert.strictEqual(els['f-od'].value, month, 'klik w miesiac ustawia od');
  assert.strictEqual(els['f-do'].value, month, 'klik w miesiac ustawia do');
  assert.strictEqual(els.count.textContent, `${expectedMonth} z ${total} pism`, 'filtr miesiaca: ' + els.count.textContent);

  // 9. filtr radnego dziala po OSOBIE (list membership) i select pokazuje skrot klubu
  els.clear.dispatch('click'); // zdejmuje filtr miesiaca z sekcji 8
  const radniCount = countBy('radny');
  const topRadny = Object.keys(radniCount).sort((a, b) => radniCount[b] - radniCount[a])[0];
  const expectedRadny = dane.dokumenty.filter(d => (d.radni || []).includes(topRadny)).length;
  els['f-radny'].value = topRadny;
  els['f-radny'].dispatch('change');
  assert.strictEqual(els.count.textContent, `${expectedRadny} z ${total} pism`, 'filtr radnego (osoba): ' + els.count.textContent);
  const opt = els['f-radny'].children.find(o => o.value === topRadny);
  const skrot = (dane.radni_meta || {})[topRadny];
  if (skrot) {
    assert.ok(opt.textContent.includes('(' + skrot + ')'), 'select radnego pokazuje skrot klubu: ' + opt.textContent);
  }
  els.clear.dispatch('click');

  console.log('OK: render, filtry, statystyki, radni (osoby + skroty klubow) — wszystko dziala (' + total + ' pism)');
}, 50);
