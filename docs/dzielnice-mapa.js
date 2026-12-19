/* Mapa na indexie rad dzielnic (dzielnice.html): guziki 18 dzielnic (nazwa + liczba
   pism), mapa Leaflet z granica wybranej dzielnicy i punktami jej pism oraz panel
   z lista pism obok mapy. Liste dzielnic wstrzykuje szablon (window.DZIELNICE);
   dane.json i granica.geojson ladowane sa LENIWIE per wybrana dzielnica, z cache
   w pamieci (fetch dopiero przy wyborze, powtorne wejście bez nowego requestu).
   Siatka kart pod mapa to zwykle linki — strona dziala bez JS i bez Leafleta;
   modul jest dodatkiem i nie rzuca wyjatkow (fallback: guziki + lista bez mapy). */
(function () {
  "use strict";

  var L = window.L || null;
  var DZIELNICE = window.DZIELNICE || [];
  var buttonsEl = document.getElementById("dz-index-buttons");
  var mapEl = document.getElementById("dz-index-map");
  var mapWrap = document.getElementById("dz-index-map-wrap");
  var listEl = document.getElementById("dz-index-list");
  var countEl = document.getElementById("dz-index-count");
  var fullEl = document.getElementById("dz-index-full");
  if (!buttonsEl || !DZIELNICE.length) return;

  var WARSZAWA = [52.2297, 21.0122];
  var LIST_CAP = 500; // jak w przegladarce dzielnicy (dzielnice.js)
  var bySlug = {};
  DZIELNICE.forEach(function (d) { bySlug[d.slug] = d; });

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  var selected = null;
  var cache = {}; // slug -> {dane: Promise, granica: Promise}
  var map = null, boundary = null, markers = null;

  // ----------------------------------------------------------- guziki dzielnic

  DZIELNICE.forEach(function (d) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "dz-btn";
    b.dataset.slug = d.slug;
    b.setAttribute("aria-pressed", "false");
    b.innerHTML = esc(d.nazwa) + ' <span class="n">' + esc(d.count) + "</span>";
    b.addEventListener("click", function () { select(d.slug, true); });
    buttonsEl.appendChild(b);
  });

  function syncButtons() {
    Array.prototype.forEach.call(buttonsEl.children, function (b) {
      var on = b.dataset.slug === selected;
      if (on) { b.classList.add("active"); } else { b.classList.remove("active"); }
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }

  // ----------------------------------------------------------- hash (#slug = deep-link)

  function slugFromHash() {
    var h = ((window.location && window.location.hash) || "").replace(/^#/, "");
    return bySlug[h] ? h : null;
  }

  if (window.addEventListener) {
    window.addEventListener("hashchange", function () {
      var slug = slugFromHash();
      if (slug) select(slug, false);
    });
  }

  // ----------------------------------------------------------- dane (leniwie + cache)

  function loadDane(slug) {
    var slot = cache[slug] || (cache[slug] = {});
    if (!slot.dane) {
      slot.dane = fetch("dzielnice/" + slug + "/dane.json").then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      });
    }
    return slot.dane;
  }

  function loadGranica(slug) {
    var slot = cache[slug] || (cache[slug] = {});
    if (!slot.granica) {
      slot.granica = fetch("dzielnice/" + slug + "/granica.geojson").then(function (r) {
        return r.ok ? r.json() : null;
      }).catch(function () { return null; }); // brak granicy — mapa dziala bez niej
    }
    return slot.granica;
  }

  // ----------------------------------------------------------- mapa (inicjalizowana raz)

  function initMap() {
    if (map || !L || !mapEl) return;
    try {
      map = L.map("dz-index-map");
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "&copy; <a href=\"https://www.openstreetmap.org/copyright\" target=\"_blank\" rel=\"noopener\">autorzy OpenStreetMap</a> (ODbL)",
      }).addTo(map);
      boundary = L.featureGroup().addTo(map);
      markers = L.featureGroup().addTo(map);
    } catch (e) {
      map = null; // mapa jest dodatkiem — lista dziala bez niej
      if (mapWrap) mapWrap.style.display = "none";
    }
  }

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

  function drawMap(docs, granica) {
    if (!map) return;
    boundary.clearLayers();
    markers.clearLayers();
    var bounds = null;
    (((granica || {}).features) || []).forEach(function (feature) {
      var latlngs = geometryToLatLngs(feature.geometry);
      if (!latlngs.length) return;
      var polygon = L.polygon(latlngs, {
        color: "#334155", weight: 2, fillColor: "#334155", fillOpacity: 0.05, interactive: false,
      }).addTo(boundary);
      var b = polygon.getBounds();
      bounds = bounds ? bounds.extend(b) : b;
    });
    drawMarkers(docs);
    if (bounds) {
      map.fitBounds(bounds, { padding: [16, 16] });
    } else if (markers.getBounds().isValid()) {
      map.fitBounds(markers.getBounds(), { padding: [16, 16] }); // brak granicy — widok na punkty
    } else {
      map.setView(WARSZAWA, 10); // ani granicy, ani punktow — domyslny widok Warszawy
    }
  }

  // ----------------------------------------------------------- panel z lista pism

  function renderList(docs, slug) {
    if (!listEl) return;
    listEl.innerHTML = docs.slice(0, LIST_CAP).map(function (d) {
      var tag = d.status === "udzielono"
        ? '<span class="tag ok">odpowiedź</span>'
        : (d.status ? '<span class="tag wait">bez odpowiedzi</span>' : "");
      return '<li class="item">' +
        '<div class="item-top"><b>' + esc(d.typ || "pismo") + " nr " + esc(d.numer) + "</b> · " +
        esc(d.data) + tag + "</div>" +
        '<p class="item-title">' + esc(d.temat) + "</p>" +
        '<p class="item-who">' + esc((d.radni || []).join(", ")) +
        (d.klub ? " · " + esc(d.klub) : "") + "</p>" +
        (d.url ? '<a class="pop-link" href="' + esc(d.url) +
          '" target="_blank" rel="noopener">BIP →</a>' : "") +
        "</li>";
    }).join("");
    if (docs.length > LIST_CAP) {
      listEl.innerHTML += '<li class="item"><p class="item-who">Pokazano pierwsze ' + LIST_CAP +
        " z " + docs.length + ' — <a href="dzielnice/' + esc(slug) +
        '/">pełna lista na stronie dzielnicy</a>.</p></li>';
    }
  }

  // ----------------------------------------------------------- wybor dzielnicy

  function select(slug, updateHash) {
    if (!bySlug[slug] || slug === selected) return;
    selected = slug;
    if (updateHash && window.location && window.location.hash !== "#" + slug) {
      window.location.hash = slug; // deep-link; hashchange odpali select ponownie, ale guard wyzej go zatrzyma
    }
    syncButtons();
    if (fullEl) fullEl.href = "dzielnice/" + slug + "/";
    if (countEl) countEl.textContent = "Wczytywanie…";
    if (listEl) listEl.innerHTML = "";
    initMap();
    Promise.all([
      loadDane(slug).then(function (data) { return { data: data }; },
                          function (err) { return { error: err }; }),
      loadGranica(slug),
    ]).then(function (results) {
      if (slug !== selected) return; // w miedzyczasie wybrano inna dzielnice — ignorujemy stale dane
      var res = results[0], granica = results[1];
      if (res.error) {
        if (countEl) countEl.textContent = "Błąd wczytywania danych: " + res.error;
        drawMap([], granica); // sama granica, jesli sie zaladowala
        return;
      }
      var docs = (res.data && res.data.dokumenty) || [];
      renderList(docs, slug);
      if (countEl) countEl.textContent = docs.length + " pism";
      drawMap(docs, granica);
    });
  }

  // ----------------------------------------------------------- start

  if (!L && mapWrap) mapWrap.style.display = "none"; // brak Leafleta (CDN) — lista i karty dzialaja dalej
  select(slugFromHash() || DZIELNICE[0].slug, false); // deep-link z hasha albo pierwsza alfabetycznie
})();
