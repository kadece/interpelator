/* Mapa na stronie dzielnicy: granica dzielnicy + punkty pism (payload dane.json).
   Dodatek do przegladarki (dzielnice.js) — lista i filtry dzialaja bez Leafleta.
   Punkty pochodza z OCR (pole pts = [[lat, lon], ...]); przed OCR mapa pokazuje
   sama granice dzielnicy. Filtry listy przerysowuja markery przez window.DZMap.update. */
(function () {
  "use strict";

  if (!window.L) return; // brak Leafleta (CDN niedostepny) — strona z lista dziala dalej
  var mapEl = document.getElementById("dz-map");
  if (!mapEl) return;
  var L = window.L;

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  var WARSZAWA = [52.2297, 21.0122];
  var map = L.map("dz-map");
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: "&copy; <a href=\"https://www.openstreetmap.org/copyright\" target=\"_blank\" rel=\"noopener\">autorzy OpenStreetMap</a> (ODbL)",
  }).addTo(map);
  var markers = L.featureGroup().addTo(map);
  var pending = null; // ostatnia lista przekazana przez DZMap.update przed zaladowaniem danych

  function popupHtml(d) {
    var html = '<div class="pop">' +
      '<div class="pop-head"><strong>' + esc(d.typ || "pismo") + " nr " + esc(d.numer) + "</strong>" +
      (d.data ? " · " + esc(d.data) : "") +
      (d.status ? " · " + esc(d.status) : "") + "</div>" +
      '<p class="pop-topic">' + esc(d.temat) + "</p>" +
      '<p class="pop-who">' + esc((d.radni || []).join(", ")) +
      (d.klub ? " · " + esc(d.klub) : "") + "</p>";
    if (d.pyt) html += "<p><b>Pytanie:</b> " + esc(d.pyt) + "</p>";
    if (d.odp) html += "<p><b>Odpowiedź:</b> " + esc(d.odp) + "</p>";
    if (d.url) {
      html += '<a class="pop-link" href="' + esc(d.url) +
        '" target="_blank" rel="noopener">Dokument w BIP →</a>';
    }
    return html + "</div>";
  }

  function drawMarkers(docs) {
    markers.clearLayers();
    (docs || []).forEach(function (d) {
      (d.pts || []).forEach(function (pt) {
        if (!pt || pt[0] == null || pt[1] == null) return; // pts to [lat, lon]
        L.marker([pt[0], pt[1]]).bindPopup(popupHtml(d)).addTo(markers);
      });
    });
  }

  // GeoJSON (lon, lat) -> latlngs Leafleta (lat, lon); MultiPolygon spłaszczamy do listy pierścieni
  function ringToLatLngs(ring) {
    return (ring || []).map(function (p) { return [p[1], p[0]]; });
  }

  function geometryToLatLngs(geometry) {
    if (!geometry) return [];
    if (geometry.type === "Polygon") return (geometry.coordinates || []).map(ringToLatLngs);
    if (geometry.type === "MultiPolygon") {
      var rings = [];
      (geometry.coordinates || []).forEach(function (polygon) {
        (polygon || []).forEach(function (ring) { rings.push(ringToLatLngs(ring)); });
      });
      return rings;
    }
    return [];
  }

  window.DZMap = {
    // hak z dzielnice.js render(): przerysuj markery dla przefiltrowanej listy
    update: function (docs) {
      pending = docs;
      drawMarkers(docs);
    },
  };

  Promise.all([
    fetch("dane.json").then(function (r) { return r.json(); }),
    fetch("granica.geojson").then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; }), // brak granicy — mapa dziala bez niej
  ]).then(function (results) {
    var data = results[0] || {};
    var granica = results[1];
    var boundaryBounds = null;
    (((granica || {}).features) || []).forEach(function (feature) {
      var latlngs = geometryToLatLngs(feature.geometry);
      if (!latlngs.length) return;
      var polygon = L.polygon(latlngs, {
        color: "#334155", weight: 2, fillColor: "#334155", fillOpacity: 0.05, interactive: false,
      }).addTo(map);
      var bounds = polygon.getBounds();
      boundaryBounds = boundaryBounds ? boundaryBounds.extend(bounds) : bounds;
    });
    var docs = pending || data.dokumenty || [];
    drawMarkers(docs);
    if (boundaryBounds) {
      map.fitBounds(boundaryBounds, { padding: [16, 16] });
    } else if (markers.getBounds().isValid()) {
      map.fitBounds(markers.getBounds(), { padding: [16, 16] }); // brak granicy — widok na punkty
    } else {
      map.setView(WARSZAWA, 10); // ani granicy, ani punktow (przed OCR) — domyslny widok Warszawy
    }
  }).catch(function () { /* mapa jest dodatkiem — lista dziala bez niej */ });
})();
