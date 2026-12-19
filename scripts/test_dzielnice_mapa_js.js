// Test funkcjonalny static/dzielnice-mapa.js (nowy widok mapy na indexie dzielnice.html)
// na stubach DOM + Leaflet + fetch: node scripts/test_dzielnice_mapa_js.js
// Samodzielny — male fixture danych w pliku (nie wymaga wczesniejszego builda).
const path = require('path');
const assert = require('assert');

const root = path.join(__dirname, '..');
const modulePath = path.join(root, 'static/dzielnice-mapa.js');

// kolejnosc jak w config/dzielnice.yml (alfabetyczna)
const DZIELNICE = [
  { slug: 'bemowo', nazwa: 'Bemowo', count: 1119 },
  { slug: 'bialoleka', nazwa: 'Białołęka', count: 1679 },
  { slug: 'bielany', nazwa: 'Bielany', count: 1114 },
  { slug: 'mokotow', nazwa: 'Mokotów', count: 599 },
  { slug: 'ochota', nazwa: 'Ochota', count: 514 },
  { slug: 'praga-polnoc', nazwa: 'Praga-Północ', count: 1726 },
  { slug: 'praga-poludnie', nazwa: 'Praga-Południe', count: 1184 },
  { slug: 'rembertow', nazwa: 'Rembertów', count: 155 },
  { slug: 'srodmiescie', nazwa: 'Śródmieście', count: 770 },
  { slug: 'targowek', nazwa: 'Targówek', count: 852 },
  { slug: 'ursus', nazwa: 'Ursus', count: 914 },
  { slug: 'ursynow', nazwa: 'Ursynów', count: 658 },
  { slug: 'wawer', nazwa: 'Wawer', count: 542 },
  { slug: 'wesola', nazwa: 'Wesoła', count: 196 },
  { slug: 'wilanow', nazwa: 'Wilanów', count: 438 },
  { slug: 'wlochy', nazwa: 'Włochy', count: 509 },
  { slug: 'wola', nazwa: 'Wola', count: 1219 },
  { slug: 'zoliborz', nazwa: 'Żoliborz', count: 527 },
];

function dane(slug, dokumenty) {
  return { dzielnica: slug, slug, stan: '2026-12-19T08:00:00', radni_meta: {}, dokumenty };
}

const DANE = {
  bemowo: dane('bemowo', [
    { id: 'jan-kowalski-interpelacja-nr-1', typ: 'interpelacja', numer: 1, data: '2026-12-01',
      temat: 'Remont chodnika na Bemowie', radni: ['Kowalski Jan'], klub: 'Koalicja Obywatelska',
      status: 'udzielono', url: 'https://bip.warszawa.pl/web/bemowo/-/jan-kowalski-interpelacja-nr-1',
      pyt: 'Kiedy remont?', odp: 'W przyszlym roku.', pts: [[52.26, 20.94], [52.27, 20.95]] },
    { id: 'anna-nowak-zapytanie-nr-2', typ: 'zapytanie', numer: 2, data: '2026-11-20',
      temat: 'Oswietlenie ulicy', radni: ['Nowak Anna'], klub: 'Prawo i Sprawiedliwosc',
      status: 'nie udzielono', url: 'https://bip.warszawa.pl/web/bemowo/-/anna-nowak-zapytanie-nr-2',
      pts: [[52.28, 20.96]] },
  ]),
  wola: dane('wola', [
    { id: 'piotr-wisniewski-interpelacja-nr-3', typ: 'interpelacja', numer: 3, data: '2026-12-05',
      temat: 'Zielen na Woli', radni: ['Wisniewski Piotr'], klub: 'Koalicja Obywatelska',
      status: 'udzielono', url: 'https://bip.warszawa.pl/web/wola/-/piotr-wisniewski-interpelacja-nr-3',
      pts: [[52.23, 20.98]] },
  ]),
};

function granica(lon, lat) {
  return {
    type: 'FeatureCollection',
    features: [{
      type: 'Feature', properties: { nazwa: 'test' },
      geometry: { type: 'Polygon', coordinates: [[[lon, lat], [lon + 0.04, lat], [lon + 0.04, lat + 0.04], [lon, lat + 0.04], [lon, lat]]] },
    }],
  };
}
const GRANICE = {};
DZIELNICE.forEach((d, i) => { GRANICE[d.slug] = granica(20.9 + i * 0.01, 52.2 + i * 0.01); });

// ---------------------------------------------------------------- stub Leafleta
function makeBounds(points) {
  const pts = points.slice();
  return {
    pts,
    extend(other) { other.pts.forEach(p => pts.push(p)); return this; },
    isValid() { return pts.length > 0; },
  };
}

function boundsOfLatLngs(latlngs) {
  const pts = [];
  (function walk(x) {
    if (typeof x[0] === 'number') { pts.push(x); return; }
    x.forEach(walk);
  })(latlngs);
  return makeBounds(pts);
}

function makeL() {
  const calls = { map: [], tileLayer: [], polygon: [], marker: [], fitBounds: [], setView: [], groups: [] };
  const L = {
    calls,
    map(id) {
      const map = {
        id,
        fitBounds(bounds, opts) { calls.fitBounds.push({ bounds, opts }); },
        setView(ll, zoom) { calls.setView.push({ ll, zoom }); },
        addLayer(layer) { return layer; },
      };
      calls.map.push(map);
      return map;
    },
    tileLayer(url, opts) {
      calls.tileLayer.push({ url, opts });
      return { addTo(map) { return map; } };
    },
    featureGroup() {
      const group = {
        layers: [],
        addTo(map) { return group; },
        addLayer(layer) { group.layers.push(layer); },
        clearLayers() { group.layers.length = 0; },
        getBounds() { return makeBounds(group.layers.map(l => l.ll).filter(Boolean)); },
      };
      calls.groups.push(group);
      return group;
    },
    polygon(latlngs, opts) {
      const polygon = {
        latlngs, opts,
        addTo(target) { if (target && typeof target.addLayer === 'function') target.addLayer(polygon); return polygon; },
        getBounds() { return boundsOfLatLngs(latlngs); },
      };
      calls.polygon.push(polygon);
      return polygon;
    },
    marker(ll) {
      const marker = {
        ll, popup: null,
        bindPopup(html) { marker.popup = html; return marker; },
        addTo(target) { if (target && typeof target.addLayer === 'function') target.addLayer(marker); return marker; },
      };
      calls.marker.push(marker);
      return marker;
    },
  };
  return L;
}

// ---------------------------------------------------------------- stub DOM + fetch
function makeEl(id) {
  const listeners = {};
  const classes = new Set();
  const attrs = {};
  const el = {
    id, dataset: {}, style: {}, textContent: '', innerHTML: '', href: '', type: '', className: '',
    children: [],
    classList: {
      add: c => classes.add(c),
      remove: c => classes.delete(c),
      contains: c => classes.has(c),
    },
    setAttribute: (k, v) => { attrs[k] = String(v); },
    getAttribute: k => (k in attrs ? attrs[k] : null),
    addEventListener: (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); },
    dispatch: (ev, arg) => (listeners[ev] || []).forEach(fn => fn(arg)),
    appendChild: c => { el.children.push(c); return c; },
  };
  return el;
}

function makeFetch(calls, opts) {
  return url => {
    calls.push(url);
    let m = url.match(/^dzielnice\/([a-z-]+)\/dane\.json$/);
    if (m) {
      if (opts.failDane && opts.failDane.indexOf(m[1]) !== -1) {
        return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve(null) });
      }
      const data = DANE[m[1]] || dane(m[1], []);
      return Promise.resolve({ ok: true, json: () => Promise.resolve(data) });
    }
    m = url.match(/^dzielnice\/([a-z-]+)\/granica\.geojson$/);
    if (m) {
      if (opts.noGranica && opts.noGranica.indexOf(m[1]) !== -1) {
        return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve(null) });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(GRANICE[m[1]] || null) });
    }
    return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve(null) });
  };
}

function setup(opts) {
  opts = opts || {};
  const els = {};
  ['dz-index-buttons', 'dz-index-map', 'dz-index-map-wrap', 'dz-index-list', 'dz-index-count', 'dz-index-full']
    .forEach(id => { els[id] = makeEl(id); });
  const fetchCalls = [];
  const listeners = {};
  global.document = {
    getElementById: id => els[id] || null,
    createElement: () => makeEl('dyn'),
  };
  global.window = {
    location: { hash: opts.hash || '' },
    addEventListener: (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); },
    dispatch: ev => (listeners[ev] || []).forEach(fn => fn()),
  };
  if (!opts.noData) global.window.DZIELNICE = DZIELNICE;
  if (opts.L !== false) global.window.L = makeL();
  global.fetch = makeFetch(fetchCalls, opts);
  return { els, fetchCalls, L: global.window.L, window: global.window };
}

function loadModule() {
  delete require.cache[require.resolve(modulePath)];
  require(modulePath);
}

function tick() { return new Promise(resolve => setTimeout(resolve, 10)); }

function button(els, slug) {
  return els['dz-index-buttons'].children.find(b => b.dataset.slug === slug);
}

async function main() {
  // ------------------------------------------------ scenariusz 1: start bez hasha (domyslnie Bemowo)
  {
    const { els, fetchCalls, L } = setup();
    loadModule();
    await tick();

    const buttons = els['dz-index-buttons'].children;
    assert.strictEqual(buttons.length, 18, 'wyrenderowano 18 guzikow');
    buttons.forEach((b, i) => {
      assert.strictEqual(b.dataset.slug, DZIELNICE[i].slug, 'kolejnosc guzikow jak w config');
      assert.ok(b.innerHTML.includes(DZIELNICE[i].nazwa), 'guzik ma nazwe: ' + DZIELNICE[i].nazwa);
      assert.ok(b.innerHTML.includes(String(DZIELNICE[i].count)), 'guzik ma liczbe pism');
    });

    // leniwe ladowanie: fetch TYLKO dla domyslnej (pierwszej) dzielnicy
    assert.deepStrictEqual(fetchCalls.sort(), ['dzielnice/bemowo/dane.json', 'dzielnice/bemowo/granica.geojson'],
      'fetch tylko dane.json + granica.geojson Bemowa (zadnych innych dzielnic)');

    assert.ok(button(els, 'bemowo').classList.contains('active'), 'domyslnie aktywne Bemowo');
    assert.strictEqual(button(els, 'bemowo').getAttribute('aria-pressed'), 'true', 'aria-pressed na aktywnym');
    assert.ok(!button(els, 'wola').classList.contains('active'), 'inne guziki nieaktywne');

    assert.strictEqual(els['dz-index-count'].textContent, '2 pism', 'licznik pism wybranej dzielnicy');
    const list = els['dz-index-list'].innerHTML;
    assert.ok(list.includes('Remont chodnika na Bemowie'), 'lista ma temat');
    assert.ok(list.includes('interpelacja nr 1'), 'lista ma typ+numer');
    assert.ok(list.includes('2026-12-01'), 'lista ma date');
    assert.ok(list.includes('Kowalski Jan'), 'lista ma radnych');
    assert.ok(list.includes('Koalicja Obywatelska'), 'lista ma klub');
    assert.ok(list.includes('odpowiedź') && list.includes('bez odpowiedzi'), 'lista ma status (tagi)');
    assert.ok(list.includes('https://bip.warszawa.pl/web/bemowo/-/jan-kowalski-interpelacja-nr-1'), 'lista ma link do BIP');
    assert.ok(list.includes('BIP →'), 'lista ma etykiete linku BIP');
    assert.strictEqual(els['dz-index-full'].href, 'dzielnice/bemowo/', 'link do pelnej strony dzielnicy');

    assert.strictEqual(L.calls.map.length, 1, 'mapa zainicjalizowana raz');
    assert.strictEqual(L.calls.map[0].id, 'dz-index-map', 'mapa w kontenerze #dz-index-map');
    assert.strictEqual(L.calls.tileLayer.length, 1, 'podklad OSM dodany');
    assert.ok(L.calls.tileLayer[0].url.includes('openstreetmap.org'), 'podklad to OSM');
    assert.strictEqual(L.calls.polygon.length, 1, 'granica narysowana jako polygon');
    assert.deepStrictEqual(L.calls.polygon[0].latlngs[0][0], [52.2, 20.9], 'konwersja [lon,lat] -> [lat,lon]');
    assert.strictEqual(L.calls.fitBounds.length, 1, 'fitBounds po wyborze dzielnicy');
    assert.deepStrictEqual(L.calls.fitBounds[0].opts.padding, [16, 16], 'fitBounds z paddingiem');
    assert.strictEqual(L.calls.setView.length, 0, 'przy granicy nie ma domyslnego setView');

    assert.strictEqual(L.calls.marker.length, 3, 'markery = suma pts dokumentow Bemowa');
    assert.strictEqual(L.calls.groups[1].layers.length, 3, 'markery w warstwie markerow');
    const popup = L.calls.marker[0].popup;
    assert.ok(popup.includes('Dokument w BIP →'), 'popup ma link do BIP');
    assert.ok(popup.includes('interpelacja') && popup.includes('nr 1'), 'popup ma typ i numer');
    assert.ok(popup.includes('2026-12-01') && popup.includes('udzielono'), 'popup ma date i status');
    assert.ok(popup.includes('Remont chodnika na Bemowie'), 'popup ma temat');
    assert.ok(popup.includes('Kowalski Jan') && popup.includes('Koalicja Obywatelska'), 'popup ma radnych i klub');
    assert.ok(popup.includes('Kiedy remont?') && popup.includes('W przyszlym roku.'), 'popup ma pyt/odp');
    console.log('OK scenariusz 1: 18 guzikow, domyslnie Bemowo, leniwy fetch, lista + mapa + popupy');
  }

  // ------------------------------------------------ scenariusz 2: klik w inny guzik + hash + cache
  {
    const { els, fetchCalls, L, window } = setup();
    loadModule();
    await tick();

    button(els, 'wola').dispatch('click');
    await tick();

    assert.strictEqual(window.location.hash.replace(/^#/, ''), 'wola', 'klik zmienia hash na #wola');
    assert.ok(fetchCalls.includes('dzielnice/wola/dane.json'), 'fetch dane.json nowej dzielnicy');
    assert.ok(fetchCalls.includes('dzielnice/wola/granica.geojson'), 'fetch granica.geojson nowej dzielnicy');
    assert.ok(button(els, 'wola').classList.contains('active'), 'aktywny guzik przeniesiony na Wole');
    assert.ok(!button(els, 'bemowo').classList.contains('active'), 'Bemowo juz nieaktywne');
    assert.strictEqual(els['dz-index-count'].textContent, '1 pism', 'licznik po przelaczeniu');
    assert.ok(els['dz-index-list'].innerHTML.includes('Zielen na Woli'), 'lista pokazuje dokumenty Woli');
    assert.ok(!els['dz-index-list'].innerHTML.includes('Remont chodnika'), 'lista nie pokazuje dokumentow Bemowa');
    assert.strictEqual(els['dz-index-full'].href, 'dzielnice/wola/', 'link pelnej strony zaktualizowany');
    assert.strictEqual(L.calls.map.length, 1, 'mapa nadal zainicjalizowana tylko raz');
    assert.strictEqual(L.calls.fitBounds.length, 2, 'fitBounds po kazdym wyborze');
    assert.strictEqual(L.calls.groups[1].layers.length, 1, 'warstwa markerow wyczyszczona i narysowana od nowa');
    assert.strictEqual(L.calls.groups[0].layers.length, 1, 'warstwa granicy wyczyszczona i narysowana od nowa');

    // powrot do Bemowa: cache w pamieci — bez ponownego fetch
    button(els, 'bemowo').dispatch('click');
    await tick();
    assert.strictEqual(fetchCalls.filter(u => u === 'dzielnice/bemowo/dane.json').length, 1, 'cache: bez nowego fetch dane.json');
    assert.strictEqual(fetchCalls.filter(u => u === 'dzielnice/bemowo/granica.geojson').length, 1, 'cache: bez nowego fetch granica.geojson');
    assert.strictEqual(els['dz-index-count'].textContent, '2 pism', 'po powrocie licznik Bemowa');
    assert.strictEqual(window.location.hash.replace(/^#/, ''), 'bemowo', 'hash wraca na #bemowo');
    assert.strictEqual(L.calls.fitBounds.length, 3, 'mapa fokusuje sie przy kazdym wyborze (takze z cache)');
    console.log('OK scenariusz 2: klik zmienia hash + fetch nowego slug, cache przy powrocie');
  }

  // ------------------------------------------------ scenariusz 3: deep-link #slug przy wejsciu
  {
    const { els, fetchCalls, window } = setup({ hash: '#wola' });
    loadModule();
    await tick();

    assert.deepStrictEqual(fetchCalls.sort(), ['dzielnice/wola/dane.json', 'dzielnice/wola/granica.geojson'],
      'deep-link: fetch tylko wskazanej dzielnicy');
    assert.strictEqual(window.location.hash, '#wola', 'hash nietkniety przy wejsciu');
    assert.ok(button(els, 'wola').classList.contains('active'), 'aktywna dzielnica z hasha');
    assert.strictEqual(els['dz-index-count'].textContent, '1 pism', 'licznik dzielnicy z hasha');
    assert.ok(els['dz-index-list'].innerHTML.includes('Zielen na Woli'), 'lista dzielnicy z hasha');
    console.log('OK scenariusz 3: deep-link #wola przy wejsciu');
  }

  // ------------------------------------------------ scenariusz 4: hashchange (rekczna zmiana hasha)
  {
    const { els, fetchCalls, window } = setup();
    loadModule();
    await tick();
    const before = fetchCalls.length;

    window.location.hash = '#ursus';
    window.dispatch('hashchange');
    await tick();
    assert.ok(fetchCalls.includes('dzielnice/ursus/dane.json'), 'hashchange ładuje nowa dzielnice');
    assert.ok(button(els, 'ursus').classList.contains('active'), 'aktywny guzik po hashchange');
    assert.strictEqual(els['dz-index-count'].textContent, '0 pism', 'ursus bez dokumentow w fixture');

    const afterUrsus = fetchCalls.length;
    window.location.hash = '#nieistniejaca';
    window.dispatch('hashchange');
    await tick();
    assert.strictEqual(fetchCalls.length, afterUrsus, 'nieprawidlowy hash ignorowany (brak fetch)');
    assert.ok(button(els, 'ursus').classList.contains('active'), 'selekcja bez zmian przy blednym hash');
    assert.ok(afterUrsus > before, 'hashchange faktycznie dladowal dane');
    console.log('OK scenariusz 4: hashchange dziala, bledny hash ignorowany');
  }

  // ------------------------------------------------ scenariusz 5: fallback bez Leafleta
  {
    const { els, fetchCalls, window } = setup({ L: false });
    loadModule();
    await tick();

    assert.strictEqual(els['dz-index-buttons'].children.length, 18, 'bez L guziki nadal sie renderuja');
    assert.strictEqual(els['dz-index-map-wrap'].style.display, 'none', 'bez L kontener mapy ukryty');
    assert.ok(fetchCalls.includes('dzielnice/bemowo/dane.json'), 'bez L lista laduje dane');
    assert.strictEqual(els['dz-index-count'].textContent, '2 pism', 'bez L licznik dziala');
    assert.ok(els['dz-index-list'].innerHTML.includes('Remont chodnika na Bemowie'), 'bez L lista dziala');
    assert.strictEqual(els['dz-index-full'].href, 'dzielnice/bemowo/', 'bez L link pelnej strony dziala');

    button(els, 'wola').dispatch('click');
    await tick();
    assert.strictEqual(window.location.hash.replace(/^#/, ''), 'wola', 'bez L klik nadal zmienia hash');
    assert.ok(els['dz-index-list'].innerHTML.includes('Zielen na Woli'), 'bez L przelaczanie listy dziala');
    console.log('OK scenariusz 5: brak Leafleta — guziki + lista dzialaja, mapa ukryta, bez wyjatkow');
  }

  // ------------------------------------------------ scenariusz 6: blad fetch dane.json
  {
    const { els, L } = setup({ failDane: ['bemowo'] });
    loadModule();
    await tick();

    assert.ok(els['dz-index-count'].textContent.includes('Błąd wczytywania danych'), 'komunikat bledu w liczniku');
    assert.strictEqual(els['dz-index-list'].innerHTML, '', 'lista pusta przy bledzie danych');
    assert.strictEqual(L.calls.polygon.length, 1, 'granica nadal rysowana mimo bledu danych');
    assert.strictEqual(L.calls.fitBounds.length, 1, 'mapa fokusuje sie na granicy mimo bledu danych');
    console.log('OK scenariusz 6: blad fetch dane.json — gracjazny fallback (granica + komunikat)');
  }

  // ------------------------------------------------ scenariusz 7: brak granica.geojson
  {
    const { els, L } = setup({ noGranica: ['wola', 'ursus'] });
    loadModule();
    await tick();
    assert.strictEqual(L.calls.polygon.length, 1, 'granica Bemowa narysowana');

    button(els, 'wola').dispatch('click'); // wola: brak granicy, ale ma punkty
    await tick();
    assert.strictEqual(L.calls.polygon.length, 1, 'brak nowego polygonu bez granicy');
    assert.strictEqual(L.calls.fitBounds.length, 2, 'fitBounds do markerow gdy brak granicy');
    assert.strictEqual(L.calls.fitBounds[1].bounds.pts.length, 1, 'widok obejmuje punkty Woli');
    assert.strictEqual(L.calls.groups[1].layers.length, 1, 'marker Woli narysowany bez granicy');

    button(els, 'ursus').dispatch('click'); // ursus: brak granicy i brak punktow
    await tick();
    assert.strictEqual(L.calls.setView.length, 1, 'domyslny widok gdy ani granicy ani punktow');
    assert.deepStrictEqual(L.calls.setView[0].ll, [52.2297, 21.0122], 'domyslny widok to Warszawa');
    assert.strictEqual(L.calls.setView[0].zoom, 10, 'domyslny zoom');
    console.log('OK scenariusz 7: brak granica.geojson — markery / domyslny widok Warszawy');
  }

  // ------------------------------------------------ scenariusz 8: brak window.DZIELNICE — cichy return
  {
    const { fetchCalls } = setup({ noData: true });
    loadModule();
    await tick();
    assert.strictEqual(fetchCalls.length, 0, 'bez danych o dzielnicach modul nic nie robi');
    console.log('OK scenariusz 8: brak window.DZIELNICE — strona (karty) dziala bez modulu');
  }

  console.log('OK: dzielnice-mapa.js — wszystkie scenariusze przeszly');
}

main().catch(err => { console.error(err); process.exit(1); });
