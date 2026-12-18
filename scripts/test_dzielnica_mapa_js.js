// Test funkcjonalny static/dzielnica-mapa.js na stubach DOM + Leaflet (node scripts/test_dzielnica_mapa_js.js)
// Wymaga wczesniejszego builda (czyta docs/dzielnice/rembertow/dane.json jak test_dzielnice_js.js).
const fs = require('fs');
const path = require('path');
const assert = require('assert');

const root = path.join(__dirname, '..');
const modulePath = path.join(root, 'static/dzielnica-mapa.js');
const dane = JSON.parse(fs.readFileSync(path.join(root, 'docs/dzielnice/rembertow/dane.json'), 'utf8'));

// przed OCR payload nie ma punktow — doklejamy sztuczne pts do kilku dokumentow
const docs = dane.dokumenty.slice(0, 3).map((d, i) => Object.assign({}, d, {
  pts: [[52.26 + i * 0.01, 21.10 + i * 0.01], [52.29, 21.15]],
}));
const daneZPts = Object.assign({}, dane, { dokumenty: docs });
const expectedMarkers = docs.reduce((n, d) => n + d.pts.length, 0);

const GRANICA = {
  type: 'FeatureCollection',
  features: [{
    type: 'Feature',
    properties: { nazwa: 'Rembertów' },
    geometry: {
      type: 'Polygon',
      coordinates: [[[21.10, 52.26], [21.16, 52.26], [21.16, 52.30], [21.10, 52.30], [21.10, 52.26]]],
    },
  }],
};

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
        getBounds() { return makeBounds(group.layers.map(m => m.ll)); },
      };
      calls.groups.push(group);
      return group;
    },
    polygon(latlngs, opts) {
      const polygon = {
        latlngs, opts,
        addTo(map) { return polygon; },
        getBounds() { return boundsOfLatLngs(latlngs); },
      };
      calls.polygon.push(polygon);
      return polygon;
    },
    marker(ll) {
      const marker = {
        ll, popup: null,
        bindPopup(html) { marker.popup = html; return marker; },
        addTo(group) { group.addLayer(marker); return marker; },
      };
      calls.marker.push(marker);
      return marker;
    },
  };
  return L;
}

function loadModule() {
  delete require.cache[require.resolve(modulePath)];
  require(modulePath);
}

function tick() { return new Promise(resolve => setTimeout(resolve, 10)); }

async function main() {
  // ------------------------------------------------ scenariusz 1: granica + punkty
  {
    const L = makeL();
    global.window = { L };
    global.document = { getElementById: id => (id === 'dz-map' ? {} : null) };
    global.fetch = url => {
      if (url === 'dane.json') return Promise.resolve({ ok: true, json: () => Promise.resolve(daneZPts) });
      if (url === 'granica.geojson') return Promise.resolve({ ok: true, json: () => Promise.resolve(GRANICA) });
      return Promise.resolve({ ok: false, json: () => Promise.resolve(null) });
    };
    loadModule();
    assert.ok(global.window.DZMap && typeof global.window.DZMap.update === 'function', 'DZMap.update wystawione');
    await tick();

    assert.strictEqual(L.calls.map.length, 1, 'mapa zainicjalizowana');
    assert.strictEqual(L.calls.map[0].id, 'dz-map', 'mapa w kontenerze #dz-map');
    assert.strictEqual(L.calls.tileLayer.length, 1, 'podklad OSM dodany');
    assert.ok(L.calls.tileLayer[0].url.includes('openstreetmap.org'), 'podklad to OSM');
    assert.ok(L.calls.tileLayer[0].opts.attribution.includes('OpenStreetMap'), 'atrybucja OSM (ODbL)');

    assert.strictEqual(L.calls.polygon.length, 1, 'granica narysowana jako polygon');
    const ring = L.calls.polygon[0].latlngs[0];
    assert.deepStrictEqual(ring[0], [52.26, 21.10], 'konwersja [lon,lat] -> [lat,lon]');
    assert.strictEqual(L.calls.fitBounds.length, 1, 'fitBounds do granicy');
    assert.deepStrictEqual(L.calls.fitBounds[0].opts.padding, [16, 16], 'fitBounds z paddingiem');
    assert.strictEqual(L.calls.setView.length, 0, 'przy granicy nie ma domyslnego setView');

    assert.strictEqual(L.calls.marker.length, expectedMarkers, 'liczba markerow = suma pts dokumentow');
    const group = L.calls.groups[0];
    assert.strictEqual(group.layers.length, expectedMarkers, 'markery w warstwie');
    assert.ok(L.calls.marker[0].popup.includes('Dokument w BIP →'), 'popup ma link do BIP');
    assert.ok(L.calls.marker[0].popup.includes('nr ' + docs[0].numer), 'popup ma numer pisma');
    assert.ok(L.calls.marker[0].popup.includes(docs[0].typ), 'popup ma typ pisma');

    // DZMap.update(fragment) przerysowuje markery
    const fragment = [docs[0]];
    const fragmentMarkers = fragment.reduce((n, d) => n + d.pts.length, 0);
    global.window.DZMap.update(fragment);
    assert.strictEqual(group.layers.length, fragmentMarkers, 'update zmniejsza liczbe markerow');
    assert.strictEqual(L.calls.marker.length, expectedMarkers + fragmentMarkers, 'update dodaje markery od nowa');
    assert.strictEqual(L.calls.fitBounds.length, 1, 'update nie zmienia widoku mapy');
    console.log('OK scenariusz 1: granica + punkty + DZMap.update (' + expectedMarkers + ' markerow)');
  }

  // ------------------------------------------------ scenariusz 2: brak granica.geojson (404)
  {
    const L = makeL();
    global.window = { L };
    global.document = { getElementById: id => (id === 'dz-map' ? {} : null) };
    global.fetch = url => {
      if (url === 'dane.json') return Promise.resolve({ ok: true, json: () => Promise.resolve(daneZPts) });
      return Promise.resolve({ ok: false, json: () => Promise.resolve(null) }); // granica.geojson: 404
    };
    loadModule();
    await tick();

    assert.strictEqual(L.calls.map.length, 1, 'mapa dziala bez granicy');
    assert.strictEqual(L.calls.polygon.length, 0, 'brak polygonu bez granicy');
    assert.strictEqual(L.calls.marker.length, expectedMarkers, 'markery rysowane bez granicy');
    assert.strictEqual(L.calls.fitBounds.length, 1, 'fitBounds do markerow gdy brak granicy');
    assert.strictEqual(L.calls.fitBounds[0].bounds.pts.length, expectedMarkers, 'widok obejmuje wszystkie punkty');
    console.log('OK scenariusz 2: brak granica.geojson — mapa z markerami dziala');
  }

  // ------------------------------------------------ scenariusz 3: przed OCR (brak pts) + blad sieci granicy
  {
    const L = makeL();
    const daneBezPts = Object.assign({}, dane, {
      dokumenty: dane.dokumenty.slice(0, 2).map(d => Object.assign({}, d, { pts: [] })),
    });
    global.window = { L };
    global.document = { getElementById: id => (id === 'dz-map' ? {} : null) };
    global.fetch = url => {
      if (url === 'dane.json') return Promise.resolve({ ok: true, json: () => Promise.resolve(daneBezPts) });
      return Promise.reject(new Error('brak sieci')); // granica.geojson: blad polaczenia
    };
    loadModule();
    await tick();

    assert.strictEqual(L.calls.map.length, 1, 'szkielet mapy dziala przed OCR');
    assert.strictEqual(L.calls.polygon.length, 0, 'brak granicy po bledzie sieci');
    assert.strictEqual(L.calls.marker.length, 0, 'brak markerow bez pts');
    assert.strictEqual(L.calls.fitBounds.length, 0, 'brak fitBounds bez granicy i punktow');
    assert.strictEqual(L.calls.setView.length, 1, 'domyslny widok Warszawy');
    assert.deepStrictEqual(L.calls.setView[0].ll, [52.2297, 21.0122], 'domyslny widok to Warszawa');
    global.window.DZMap.update([]);
    assert.strictEqual(L.calls.groups[0].layers.length, 0, 'update([]) nie rzuca');
    console.log('OK scenariusz 3: szkielet mapy przed OCR (domyslny widok Warszawy)');
  }

  // ------------------------------------------------ scenariusz 4: brak Leafleta — cichy return
  {
    global.window = {};
    global.document = { getElementById: () => ({}) };
    global.fetch = () => { throw new Error('fetch nie powinien byc wywolany bez Leafleta'); };
    loadModule();
    await tick();
    assert.strictEqual(global.window.DZMap, undefined, 'bez Leafleta nie ma DZMap');
    console.log('OK scenariusz 4: brak Leafleta — strona z lista dziala bez mapy');
  }

  console.log('OK: dzielnica-mapa.js — wszystkie scenariusze przejaly');
}

main().catch(err => { console.error(err); process.exit(1); });
