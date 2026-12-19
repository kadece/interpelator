/* Mapa interpelacji Rady m.st. Warszawy - Leaflet + markercluster, bez frameworków. */
"use strict";
(function () {
  // wersja danych z index.html: po aktualizacji przeglądarka nie bierze starej kopii z pamięci podręcznej
  var VER = window.MAPA_WERSJA ? "?v=" + window.MAPA_WERSJA : "";
  var DATA = null;
  var CLUBS = {};
  var ORDER = [];
  var docs = [];
  var byId = {};
  var CHIP_KEYS = ["klub", "msi", "kat", "typ", "status"];
  function emptyState() { return { klub: [], msi: [], kat: [], typ: [], status: [], radny: "", od: "", do: "", q: "", bez: false, tylkoBez: false }; }
  // Pisma bez wskazanego miejsca pokazujemy zbiorczo przy siedzibie Rady (pl. Bankowy 3/5); punkt z dane.json.
  var URZAD = [52.24333, 21.00051];
  var officeMarkers;
  var state = emptyState();
  var msiLayers = {};
  var map, cluster, markers = {};
  // jedna interpelacja może mieć wiele punktów - przy fokusie podświetlamy wszystkie
  var highlighted = null;
  function setHighlight(id) {
    if (highlighted === id) return;
    if (highlighted) (markers[highlighted] || []).forEach(function (m) {
      var el = m.getElement && m.getElement();
      if (el) el.classList.remove("mk-hl");
    });
    highlighted = id || null;
    if (highlighted) (markers[highlighted] || []).forEach(function (m) {
      var el = m.getElement && m.getElement();
      if (el) el.classList.add("mk-hl");
    });
  }
  var LIST_STEP = 200;
  function popupWidth() { return Math.max(220, Math.min(340, window.innerWidth - 70)); }
  var listLimit = LIST_STEP;
  var showAllRadni = false;

  var PREC = {
    adres: "adres",
    adres_przyblizony: "adres (najbliższy znany numer)",
    ulica: "ulica (punkt w połowie)",
    skrzyzowanie: "skrzyżowanie",
    obiekt: "obiekt",
    obszar: "osiedle (orientacyjnie)",
    reczna: "wskazane ręcznie"
  };
  var TYPES = ["interpelacja", "zapytanie", "wniosek"];

  // ------------------------------------------------------------ pomocnicze

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  // polska typografia (sieroty, skróty, wdowy) - jak pipeline/typografia.py
  function typo(value, widow) {
    var s = String(value == null ? "" : value)
      .replace(/(^|[\s(„"])([aiouwzAIOUWZ]) (?=\S)/g, "$1$2 ")
      .replace(/(^|[\s(„"])([aiouwzAIOUWZ]) (?=\S)/g, "$1$2 ")
      .replace(/(^|\s)(nr|Nr|ul\.|al\.|Al\.|pl\.|os\.|ok\.|np\.|św\.|im\.|pkt) (?=\S)/g, "$1$2 ");
    if (widow && s.split(/\s+/).length >= 4) s = s.replace(/(\S) (\S{1,14})\s*$/, "$1 $2");
    return s;
  }
  function plain(text) {
    return String(text || "").toLowerCase().replace(/ł/g, "l").normalize("NFD").replace(/[̀-ͯ]/g, "");
  }
  function fmtDate(iso) {
    if (!iso) return "";
    var p = iso.slice(0, 10).split("-");
    return p.length === 3 ? p[2] + "." + p[1] + "." + p[0] : iso;
  }
  function daysSince(iso) {
    if (!iso) return null;
    var then = new Date(iso + "T00:00:00");
    return Math.max(0, Math.round((Date.now() - then.getTime()) / 86400000));
  }
  function clubColor(code) { return (CLUBS[code] || CLUBS.inne || { kolor: "#888" }).kolor; }
  function clubLabel(code) { return scope ? clubShort(code) : code === "inne" ? "Niezrzeszeni" : code; }
  function clubShort(code) {
    if (code === "inne") return "Niezrzeszeni";
    var meta = CLUBS[code] || {};
    return meta.skrot || code;
  }
  // klub radnego = klub, w ktorym podpisal najwiecej pism (na wypadek zmiany klubu w kadencji)
  var RADNY_CLUB = null;
  function radnyClubOf(name) {
    if (!RADNY_CLUB) {
      RADNY_CLUB = {};
      var votes = {};
      docs.forEach(function (d) {
        if (scope && d.kluby.length > 1) return;
        var code = (d.kluby || ["inne"])[0];
        (d.radni || []).forEach(function (n) { (votes[n] = votes[n] || {})[code] = (votes[n][code] || 0) + 1; });
      });
      Object.keys(votes).forEach(function (n) {
        RADNY_CLUB[n] = Object.keys(votes[n]).sort(function (a, b) { return votes[n][b] - votes[n][a]; })[0] || "inne";
      });
    }
    return RADNY_CLUB[name] || (scope ? "Brak danych" : "inne");
  }
  function radnyClubLabel(code) { if (scope && (code === "Niezrzeszeni" || code === "Brak danych")) return code; return code === "inne" ? "Niezrzeszeni" : "Klub " + clubShort(code); }
  function typeOf(doc) { return TYPES.indexOf(doc.typ) >= 0 ? doc.typ : "interpelacja"; }
  function cap(text) { text = String(text || ""); return text.charAt(0).toUpperCase() + text.slice(1); }
  function answered(doc) { return (scope && !!doc.odp) || doc.status === "udzielono"; }

  // --------------------------------------------------------------- znaczniki

  function shapeSvg(type, attrs) {
    if (type === "zapytanie") return '<rect x="3.5" y="3.5" width="17" height="17" rx="3" ' + attrs + "/>";
    if (type === "wniosek") return '<path d="M12 1.8 22.2 12 12 22.2 1.8 12Z" ' + attrs + "/>";
    return '<circle cx="12" cy="12" r="9" ' + attrs + "/>";
  }

  function markerHtml(doc, approx) {
    var colors = doc.kluby.map(clubColor);
    var fill = colors[0];
    var defs = "";
    if (colors.length > 1) {
      // kilku autorów z różnych klubów: znacznik podzielony na pionowe pasy
      var id = "g" + colors.join("").replace(/#/g, "");
      var stops = "";
      colors.forEach(function (color, index) {
        var a = (index / colors.length * 100).toFixed(1), b = ((index + 1) / colors.length * 100).toFixed(1);
        stops += '<stop offset="' + a + '%" stop-color="' + color + '"/><stop offset="' + b + '%" stop-color="' + color + '"/>';
      });
      defs = '<defs><linearGradient id="' + id + '">' + stops + "</linearGradient></defs>";
      fill = "url(#" + id + ")";
    }
    var attrs = approx
      ? 'fill="' + fill + '" fill-opacity="0.35" stroke="' + colors[0] + '" stroke-width="2" stroke-dasharray="3 2"'
      : 'fill="' + fill + '" stroke="#fff" stroke-width="2"';
    return '<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true">' + defs + shapeSvg(typeOf(doc), attrs) + "</svg>";
  }

  function makeIcon(doc, approx) {
    return L.divIcon({ className: "mk", html: markerHtml(doc, approx), iconSize: [24, 24], iconAnchor: [12, 12], popupAnchor: [0, -10] });
  }

  function clusterIcon(group) {
    var children = group.getAllChildMarkers();
    var counts = {};
    children.forEach(function (marker) {
      var clubs = marker.options.clubs || ["inne"];
      clubs.forEach(function (code) { counts[code] = (counts[code] || 0) + 1 / clubs.length; });
    });
    var total = children.length;
    var start = 0, parts = [];
    ORDER.forEach(function (code) {
      if (!counts[code]) return;
      var end = start + counts[code] / total * 360;
      parts.push(clubColor(code) + " " + start.toFixed(1) + "deg " + end.toFixed(1) + "deg");
      start = end;
    });
    const breakdown = ORDER.filter(c => counts[c]).map(c =>
      clubLabel(c) + " " + Number(counts[c].toFixed(2)).toLocaleString("pl")).join(" · ");
    var size = total < 10 ? 34 : total < 50 ? 40 : 48;
    return L.divIcon({
      className: "cl",
      html: '<div title="' + esc("Punkty: " + total + " · " + breakdown) + '" style="background: conic-gradient(' + parts.join(",") + ')"><span>' + total + "</span></div>",
      iconSize: [size, size]
    });
  }

  // ----------------------------------------------------------------- okienko

  function popupHtml(doc, pointIndex) {
    var clubs = doc.kluby.map(function (code) {
      return '<span class="club-tag" style="--c:' + clubColor(code) + '" title="' + esc((CLUBS[code] || {}).nazwa) + '">' + esc(clubLabel(code)) + "</span>";
    }).join("");
    var answer;
    if (doc.odp) answer = esc(typo(doc.odp, true));
    else if (answered(doc)) answer = "udzielono — treść w BIP";
    else if (doc.status === "przedluzono") answer = "<em>urząd przedłużył termin odpowiedzi (pismo w BIP)</em>";
    else {
      var days = daysSince(doc.data);
      answer = "<em>brak odpowiedzi" + (days != null ? " (od " + days + " dni)" : "") + "</em>";
    }
    var point = doc.pts[pointIndex];
    var tags = (doc.msi || []).map(function (m) { return "<span>" + esc(m) + "</span>"; })
      .concat((doc.tem || []).map(function (k) { return "<span>" + esc(k) + "</span>"; })).join("");
    var place = point && !point[3] ? '<div class="pop-place">Miejsce ' + (pointIndex + 1) + ' z ' + doc.pts.length + '</div>' : point ? '<div class="pop-place">📍 ' + esc(point[3]) + " · " + esc(PREC[point[2]] || point[2]) +
      (doc.pts.length > 1 ? " · miejsc w piśmie: " + doc.pts.length : "") + "</div>" : "";
    return '<div class="pop">' +
      '<div class="pop-head">' + clubs + "<strong>" + esc(cap(doc.typ)) + " nr " + esc(doc.nr) + "</strong>· " + esc(fmtDate(doc.data)) + "</div>" +
      '<div class="pop-who">' + esc((doc.radni || []).join(", ")) + "</div>" +
      (doc.temat ? '<div class="pop-topic">W sprawie: ' + esc(typo(doc.temat, true)) + "</div>" : "") +
      (tags ? '<div class="pop-tags">' + tags + "</div>" : "") +
      (doc.pyt ? "<p><b>Pytanie:</b> " + esc(typo(doc.pyt, true)) + "</p>" : "") +
      "<p><b>Odpowiedź:</b> " + answer + "</p>" +
      place +
      (doc.url ? '<a class="pop-link" href="' + esc(doc.url) + '" target="_blank" rel="noopener">Dokument w BIP →</a>' : "") +
      ((doc.pyt || doc.odp) ? '<div class="pop-note">Streszczenie automatyczne — rozstrzyga dokument w BIP.</div>' : "") +
      "</div>";
  }

  // -------------------------------------------------------------- statystyki

  var MONTHS = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"];
  var collatorPl = new Intl.Collator("pl", { sensitivity: "base" });

  function placeName(point) {
    // adres "Ulica 12" liczymy jako ulicę, żeby numery nie rozbijały statystyki
    var name = point[3] || "";
    if (point[2] === "adres" || point[2] === "adres_przyblizony") name = name.replace(/\s+\d+[a-zA-Z]?(\s*[\/-]\s*\d+[a-zA-Z]?)?$/, "");
    return name;
  }

  function statValues(doc, key) {
    if (key === "klub") return doc.kluby;
    if (key === "msi") {
      // jedno pismo = jedna dzielnica w statystyce, nawet gdy ma tam wiele punktów
      var seen = {}, out = [];
      (doc.msi || []).forEach(function (m) { if (!seen[m]) { seen[m] = 1; out.push(m); } });
      return out.length ? out : ["Ogólne"];
    }
    if (key === "kat") return doc.tem || [];
    if (key === "radny") return doc.radni || [];
    if (key === "miejsca") {
      var seen = {};
      return doc.pts.map(placeName).filter(function (n) { if (!n || seen[n]) return false; seen[n] = 1; return true; });
    }
    return [];
  }

  function isActive(key, value) {
    if (key === "radny") return state.radny === value;
    return CHIP_KEYS.indexOf(key) >= 0 && state[key].indexOf(value) >= 0;
  }

  function barChart(id, key, list, limit) {
    var counts = {};
    list.forEach(function (doc) { statValues(doc, key).forEach(function (v) { counts[v] = (counts[v] || 0) + 1; }); });
    var entries = Object.keys(counts).map(function (k) { return [k, counts[k]]; });
    entries.sort(function (a, b) { return b[1] - a[1] || collatorPl.compare(a[0], b[0]); });
    if (limit) entries = entries.slice(0, limit);
    var box = document.getElementById(id);
    if (!entries.length) { box.innerHTML = '<p class="none">Brak danych dla wybranych filtrów.</p>'; return; }
    var max = entries[0][1];
    var total = list.length || 1;
    box.innerHTML = entries.map(function (entry) {
      var label = key === "klub" ? clubLabel(entry[0]) : entry[0];
      var share = Math.round(100 * entry[1] / total);
      var color = "";
      var full = label;
      if (key === "klub") {
        color = ' style="--bar:' + clubColor(entry[0]) + '"';
        full = CLUBS[entry[0]] ? CLUBS[entry[0]].nazwa : label;
      }
      if (key === "radny") {
        var rc = radnyClubOf(entry[0]);
        label = entry[0] + " (" + radnyClubLabel(rc) + ")";
        color = ' style="--bar:' + clubColor(rc) + '"';
        full = entry[0] + " — " + (CLUBS[rc] ? CLUBS[rc].nazwa : rc);
      }
      return '<button type="button" class="bar-row" data-key="' + key + '" data-value="' + esc(entry[0]) + '"' +
        (key !== "miejsca" ? ' aria-pressed="' + isActive(key, entry[0]) + '"' : "") +
        ' aria-label="' + esc(full + ": " + entry[1] + " pism (" + share + "%)") + '"' +
        ' data-tip="' + esc("<b>" + esc(full) + "</b><br>" + entry[1] + " pism · " + share + "% wybranych") + '">' +
        '<span class="name">' + esc(label) + "</span>" +
        '<span class="track"><span class="fill"' + color + ' data-w="' + (100 * entry[1] / max).toFixed(1) + '"></span></span>' +
        '<span class="val">' + entry[1] + "</span></button>";
    }).join("");
    Array.prototype.forEach.call(box.querySelectorAll(".fill"), function (el) { el.style.width = el.getAttribute("data-w") + "%"; });
  }

  function timeChart(list) {
    var box = document.getElementById("chart-time");
    var axis = document.getElementById("chart-time-axis");
    var months = docs.map(function (d) { return (d.data || "").slice(0, 7); }).filter(Boolean).sort();
    if (!months.length) { box.innerHTML = ""; axis.innerHTML = ""; return; }
    var first = months[0].split("-").map(Number), last = months[months.length - 1].split("-").map(Number);
    var keys = [];
    for (var y = first[0], m = first[1]; y < last[0] || (y === last[0] && m <= last[1]); m++) {
      if (m > 12) { m = 1; y++; }
      keys.push(y + "-" + (m < 10 ? "0" : "") + m);
    }
    var counts = {};
    list.forEach(function (d) { var k = (d.data || "").slice(0, 7); if (k) counts[k] = (counts[k] || 0) + 1; });
    var max = Math.max.apply(null, keys.map(function (k) { return counts[k] || 0; }).concat([1]));
    var fmt = function (k) { var p = k.split("-"); return MONTHS[Number(p[1]) - 1] + " " + p[0]; };
    box.innerHTML = keys.map(function (k) {
      var n = counts[k] || 0;
      return '<button type="button" class="col' + (n ? "" : " is-zero") + '" data-month="' + k + '"' +
        ' aria-pressed="' + (state.od === k && state.do === k) + '"' +
        ' aria-label="' + fmt(k) + ": " + n + ' pism" data-tip="' + esc("<b>" + fmt(k) + "</b><br>" + n + " pism") + '">' +
        '<span data-h="' + (n ? Math.max(2, 100 * n / max) : 1) + '"></span></button>';
    }).join("");
    Array.prototype.forEach.call(box.querySelectorAll(".col span"), function (el) { el.style.height = el.getAttribute("data-h") + "%"; });
    axis.innerHTML = "<span>" + fmt(keys[0]) + "</span><span>maks. " + max + " w miesiącu</span><span>" + fmt(keys[keys.length - 1]) + "</span>";
  }

  function renderStats(filtered) {
    var answeredCount = filtered.filter(answered).length;
    document.getElementById("stats-sum").textContent = "· " + filtered.length + " pism, " +
      (filtered.length ? Math.round(100 * answeredCount / filtered.length) : 0) + "% z odpowiedzią";
    if (!document.getElementById("stats").open) return;
    timeChart(filtered);
    barChart("chart-klub", "klub", filtered);
    barChart("chart-msi", "msi", filtered);
    var hasKat = docs.some(function (d) { return (d.tem || []).length; });
    document.getElementById("chart-kat-box").hidden = !hasKat;
    if (hasKat) barChart("chart-kat", "kat", filtered, 10);
    barChart("chart-radny", "radny", filtered, showAllRadni ? 0 : 10);
    var nRadnych = {};
    filtered.forEach(function (d) { (d.radni || []).forEach(function (r) { nRadnych[r] = 1; }); });
    var radnyAll = document.getElementById("radny-all");
    radnyAll.hidden = Object.keys(nRadnych).length <= 10;
    radnyAll.textContent = showAllRadni ? "Pokaż tylko 10 najaktywniejszych" : "Pokaż wszystkich radnych";
    document.getElementById("radny-sub").textContent = showAllRadni ? "· wszyscy radni" : "· 10 najaktywniejszych";
    barChart("chart-miejsca", "miejsca", filtered, 10);
  }

  function bindStats() {
    var details = document.getElementById("stats");
    var body = document.getElementById("stats-body");
    var tip = document.getElementById("tip");
    try { if (localStorage.getItem("mapa-stats") === "1") details.open = true; } catch (e) { /* brak dostępu */ }
    details.addEventListener("toggle", function () {
      try { localStorage.setItem("mapa-stats", details.open ? "1" : "0"); } catch (e) { /* brak dostępu */ }
      if (details.open) render();
    });
    body.addEventListener("click", function (event) {
      var col = event.target.closest(".col");
      if (col) {
        var month = col.getAttribute("data-month");
        var same = state.od === month && state.do === month;
        state.od = same ? "" : month; state.do = same ? "" : month;
        document.getElementById("f-od").value = state.od;
        document.getElementById("f-do").value = state.do;
        render();
        return;
      }
      var row = event.target.closest(".bar-row");
      if (!row) return;
      var key = row.getAttribute("data-key"), value = row.getAttribute("data-value");
      if (scope && key === "msi") {
        const slug = Object.keys(districts).find(s => districts[s] === value);
        if (slug) switchScope(slug);
        return;
      }
      if (key === "radny") {
        state.radny = state.radny === value ? "" : value;
        document.getElementById("f-radny").value = state.radny;
      } else if (key === "miejsca") {
        var q = document.getElementById("q");
        q.value = q.value === value ? "" : value;
        state.q = plain(q.value);
      } else {
        var i = state[key].indexOf(value);
        if (i >= 0) state[key].splice(i, 1); else state[key].push(value);
      }
      listLimit = LIST_STEP;
      render();
    });
    document.getElementById("radny-all").addEventListener("click", function () {
      showAllRadni = !showAllRadni;
      render();
    });
    function show(x, y, html) {
      var box = body.getBoundingClientRect();
      tip.innerHTML = html;
      tip.hidden = false;
      tip.style.left = Math.max(8, Math.min(x - box.left + 12, box.width - tip.offsetWidth - 8)) + "px";
      tip.style.top = (y - box.top - tip.offsetHeight - 10) + "px";
    }
    body.addEventListener("mousemove", function (event) {
      var target = event.target.closest("[data-tip]");
      if (target) show(event.clientX, event.clientY, target.getAttribute("data-tip")); else tip.hidden = true;
    });
    body.addEventListener("mouseleave", function () { tip.hidden = true; });
    body.addEventListener("focusin", function (event) {
      var target = event.target.closest("[data-tip]");
      if (!target) return;
      var r = target.getBoundingClientRect();
      show(r.left + r.width / 2, r.top, target.getAttribute("data-tip"));
    });
    body.addEventListener("focusout", function () { tip.hidden = true; });
  }

  // ----------------------------------------------------------------- filtry

  function matches(doc, skip) {
    if (skip !== "klub" && state.klub.length && !doc.kluby.some(function (c) { return state.klub.indexOf(c) >= 0; })) return false;
    if (skip !== "msi" && state.msi.length) {
      var docMsi = doc.msi || [];
      // "Ogólne" = pisma bez dzielnicy (zbiorczy znacznik przy pl. Bankowym)
      if (!state.msi.some(function (m) { return m === "Ogólne" ? docMsi.length === 0 : docMsi.indexOf(m) >= 0; })) return false;
    }
    if (skip !== "kat" && state.kat.length && !(doc.tem || []).some(function (k) { return state.kat.indexOf(k) >= 0; })) return false;
    if (state.typ.length && state.typ.indexOf(typeOf(doc)) < 0) return false;
    if (state.status.length) {
      var status = answered(doc) ? "udzielono" : "brak";
      if (state.status.indexOf(status) < 0) return false;
    }
    if (state.radny && (doc.radni || []).indexOf(state.radny) < 0) return false;
    var month = (doc.data || "").slice(0, 7);
    if (state.od && (!month || month < state.od)) return false;
    if (state.do && (!month || month > state.do)) return false;
    if (state.q) {
      if (doc._hay.indexOf(state.q) < 0) return false;
    }
    return true;
  }

  function prepare(doc) {
    doc.kluby = doc.kluby && doc.kluby.length ? doc.kluby : ["inne"];
    doc.pts = doc.pts || [];
    doc._hay = plain([doc.temat, doc.pyt, doc.odp, (doc.radni || []).join(" "), doc.typ, doc.nr, doc.id,
      doc.kluby.map(clubLabel).join(" "), doc.pts.map(function (p) { return p[3]; }).join(" "), doc.kluby.join(" "),
      (doc.msi || []).join(" "), (doc.tem || []).join(" ")].join(" "));
  }

  // ------------------------------------------------------------------ render

  function render() {
    if (!DATA) return;
    var filtered = docs.filter(function (d) { return matches(d); });
    var onMap = filtered.filter(function (d) { return d.pts.length; });

    cluster.clearLayers();
    setHighlight(null);
    var layers = [];
    onMap.forEach(function (doc) { layers.push(...markers[doc.id]); });
    cluster.addLayers(layers);

    // liczniki klubów: przy pozostałych filtrach, bez filtra klubu
    var counts = {};
    docs.forEach(function (d) {
      if (!matches(d, "klub")) return;
      d.kluby.forEach(function (code) { counts[code] = (counts[code] || 0) + 1; });
    });
    Array.prototype.forEach.call(document.querySelectorAll("[data-count]"), function (el) {
      el.textContent = counts[el.getAttribute("data-count")] || 0;
    });
    [["msi", "msi"], ["kat", "tem"]].forEach(function (pair) {
      var tally = {};
      docs.forEach(function (d) {
        if (!matches(d, pair[0])) return;
        var values = d[pair[1]] || [];
        // "Ogólne" = pisma bez dzielnicy (zbiorczy znacznik przy pl. Bankowym)
        if (pair[0] === "msi" && !values.length) values = ["Ogólne"];
        var seen = {};
        values.forEach(function (v) { if (!seen[v]) { seen[v] = 1; tally[v] = (tally[v] || 0) + 1; } });
      });
      Array.prototype.forEach.call(document.querySelectorAll("[data-count-" + pair[0] + "]"), function (el) {
        el.textContent = tally[el.getAttribute("data-count-" + pair[0])] || 0;
      });
    });
    Object.keys(msiLayers).forEach(function (name) {
      var active = scope ? districts[scope] === name : state.msi.indexOf(name) >= 0;
      msiLayers[name].setStyle({ weight: active ? 2.5 : 1, opacity: active ? 0.9 : 0.5, fillColor: active ? "#0d9488" : "#64748b", fillOpacity: active ? 0.09 : scope && scope !== "all" ? 0.13 : 0 });
    });
    syncChips();
    renderStats(filtered);

    var withoutPlace = filtered.length - onMap.length;
    const noPlaceNow = filtered.filter(function (d) { return !d.pts.length; });
    updateOffices(noPlaceNow);
    document.getElementById("count").textContent =
      scope ? "Pisma na mapie: " + onMap.length + " · punkty: " + layers.length + " · bez miejsca: " + withoutPlace :
      "Na mapie: " + onMap.length + " pism · bez miejsca (przy pl. Bankowym): " + withoutPlace + " · wszystkich: " + docs.length;
    document.getElementById("only-bez").hidden = !state.tylkoBez;

    const selectedOffice = state.tylkoBez;
    el("only-bez").firstChild.textContent = "Lista: tylko pisma bez miejsca · " +
      (districts[selectedOffice] || "pl. Bankowy") + ". ";
    const listed = selectedOffice ? noPlaceNow.filter(d => (d.officeSlug || "city") === selectedOffice)
      : state.bez ? filtered : onMap;
    var list = document.getElementById("list");
    var html = listed.slice(0, listLimit).map(function (doc) {
      var tag = !doc.pts.length ? '<span class="tag nomap">bez miejsca</span>'
        : answered(doc) ? '<span class="tag ok">odpowiedź</span>' : '<span class="tag wait">czeka</span>';
      return '<li class="item" tabindex="0" data-id="' + esc(doc.id) + '" style="--c:' + clubColor(doc.kluby[0]) + '">' +
        '<div class="item-top"><b>' + esc(doc.kluby.map(clubLabel).join("+")) + "</b>" +
        "<span>" + esc(doc.typ || "") + " nr " + esc(doc.nr) + " · " + esc(fmtDate(doc.data)) + "</span>" + tag + "</div>" +
        '<p class="item-title">' + esc(typo(doc.temat || doc.pyt || "", true)) + "</p>" +
        '<p class="item-who">' + esc((doc.radni || []).join(", ")) +
        (doc.pts.length && doc.pts[0][3] ? " · " + esc(doc.pts[0][3]) : "") + ((doc.msi || []).length ? " · " + esc(doc.msi.join(", ")) : "") + "</p></li>";
    }).join("");
    if (listed.length > listLimit) {
      html += '<li><button type="button" class="link" id="more">Pokaż więcej (' + (listed.length - listLimit) + ")</button></li>";
    }
    list.innerHTML = html || '<li class="none">Brak pism do wyświetlenia.</li>';
    var more = document.getElementById("more");
    if (more) more.addEventListener("click", function () { listLimit += LIST_STEP; render(); });
    writeHash();
  }

  function syncChips() {
    CHIP_KEYS.forEach(function (key) {
      Array.prototype.forEach.call(document.querySelectorAll("#f-" + key + " .chip"), function (chip) {
        chip.classList.toggle("active", state[key].indexOf(chip.getAttribute("data-value")) >= 0);
        chip.setAttribute("aria-pressed", state[key].indexOf(chip.getAttribute("data-value")) >= 0 ? "true" : "false");
      });
    });
  }

  // ------------------------------------------------- pisma bez miejsca (urząd)

  // OpenStreetMap, data/geo/gazetteer.json.gz, amenity=townhall.
  // Punkty zbiorcze nie zmieniają współrzędnych pism ani statystyk miejsc.
  const townHalls = {
    "bemowo": { point: [52.238728, 20.91406], address: "Powstańców Śląskich 70" },
    "bialoleka": { point: [52.321046, 20.970499], address: "Modlińska 197" },
    "bielany": { point: [52.276265, 20.948018], address: "Stefana Żeromskiego 29" },
    "mokotow": { point: [52.208454, 21.01497], address: "Rakowiecka 25/27" },
    "ochota": { point: [52.22164, 20.98658], address: "Grójecka 17A" },
    "praga-polnoc": { point: [52.250793, 21.03179], address: "Księdza Ignacego Kłopotowskiego 15" },
    "praga-poludnie": { point: [52.246612, 21.068654], address: "Grochowska 274" },
    "rembertow": { point: [52.2589, 21.16184], address: "Aleja Generała Antoniego Chruściela „Montera” 28" },
    "srodmiescie": { point: [52.227856, 21.010886], address: "Nowogrodzka 43" },
    "targowek": { point: [52.291178, 21.049301], address: "Ludwika Kondratowicza 20" },
    "ursus": { point: [52.200787, 20.893542], address: "Plac Czerwca 1976 roku 1" },
    "ursynow": { point: [52.14894, 21.045699], address: "Aleja Komisji Edukacji Narodowej 61" },
    "wawer": { point: [52.206156, 21.171154], address: "Żegańska 1" },
    "wesola": { point: [52.245754, 21.223523], address: "1 Praskiego Pułku WP 33" },
    "wilanow": { point: [52.164609, 21.082653], address: "Franciszka Klimczaka 2" },
    "wlochy": { point: [52.192292, 20.959289], address: "Aleja Krakowska 257" },
    "wola": { point: [52.240395, 20.987356], address: "Aleja „Solidarności” 90" },
    "zoliborz": { point: [52.270069, 20.9833], address: "Juliusza Słowackiego 6/8" }
  };

  function office(slug) {
    if (!slug) return { point: URZAD, label: "Rada m.st. Warszawy · pl. Bankowy" };
    const hall = townHalls[slug];
    return { point: hall.point, label: "Urząd Dzielnicy " + districts[slug] + " · " + hall.address };
  }

  function officeIcon(n) {
    const compact = scope === "all";
    const size = compact ? 30 : 44;
    return L.divIcon({
      className: compact ? "urzad compact" : "urzad",
      html: '<div class="urzad-pin"><img src="syrenka.png' + VER + '" alt="">' +
        '<span class="urzad-n">' + n + "</span></div>",
      iconSize: [size, size], popupAnchor: [0, -size / 2]
    });
  }

  function officePopup(label, list) {
    const box = document.createElement("div");
    box.className = "pop";
    const latest = list.slice(0, 5).map(d =>
      '<li><a href="#" data-doc="' + esc(d.id) + '">' + esc(cap(d.typ)) + " nr " + esc(d.nr) + "</a> · " + esc(typo(d.temat || "", true)) + "</li>"
    ).join("");
    const counts = new Map();
    for (const doc of list) {
      for (const club of doc.kluby) counts.set(club, (counts.get(club) || 0) + 1);
    }
    const tags = ORDER.filter(c => counts.has(c)).map(c =>
      '<span class="club-tag" style="--c:' + clubColor(c) + '">' + esc(clubLabel(c)) + ' ' + counts.get(c) + '</span>'
    ).join(" ");
    box.innerHTML = '<div class="pop-head"><strong>' + esc(label) + '</strong></div>' +
      '<p>Pisma bez wskazanego miejsca: <b>' + list.length + '</b>. Ratusz to punkt zbiorczy.</p>' +
      '<div class="pop-head">' + tags + '</div><ul class="pop-list">' + latest + '</ul>' +
      '<button type="button" class="link">Pokaż na liście (' + list.length + ')</button>';
    box.addEventListener("click", event => {
      const link = event.target.closest("[data-doc]");
      if (link) { event.preventDefault(); focusDoc(link.dataset.doc); return; }
      if (!event.target.closest("button")) return;
      state.tylkoBez = list[0].officeSlug || "city";
      listLimit = LIST_STEP;
      render();
      if (el("panel").classList.contains("collapsed")) el("panel-toggle").click();
      el("only-bez").scrollIntoView({ block: "start" });
    });
    return box;
  }

  function updateOffices(list) {
    officeMarkers.clearLayers();
    const groups = new Map();
    for (const doc of list) {
      const key = doc.officeSlug;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(doc);
    }
    for (const [slug, group] of groups) {
      const { point, label } = office(slug);
      const title = label + " · bez miejsca: " + group.length;
      L.marker(point, { icon: officeIcon(group.length), title, alt: title, zIndexOffset: 1000 })
        .bindPopup(() => officePopup(label, group), { maxWidth: popupWidth(), maxHeight: Math.max(140, map.getSize().y - 100), autoPanPadding: [12, 12] })
        .addTo(officeMarkers);
    }
  }

  function focusDoc(id, fromHash) {
    var doc = byId[id];
    if (!doc) return;
    setHighlight(id);
    var layer = (markers[id] || [])[0];
    if (!layer) {
      const { point, label } = office(doc.officeSlug);
      if (!fromHash) map.setView(point, Math.max(map.getZoom(), 15), { animate: false });
      L.popup({ maxWidth: popupWidth(), maxHeight: Math.max(140, map.getSize().y - 100),
        autoPanPadding: [12, 12], offset: [0, -18] }).setLatLng(point)
        .setContent(popupHtml(doc, -1).replace('<div class="pop">', '<div class="pop"><div class="pop-nomap">Bez miejsca · punkt zbiorczy: ' + esc(label) + '</div>'))
        .openOn(map);
      return;
    }
    if (!cluster.hasLayer(layer)) {
      // pismo ukryte przez filtry - pokazujemy samo okienko
      L.popup({ maxWidth: popupWidth(), autoPanPadding: [12, 12] }).setLatLng(layer.getLatLng()).setContent(popupHtml(doc, 0)).openOn(map);
      map.setView(layer.getLatLng(), Math.max(map.getZoom(), 16));
      return;
    }
    cluster.zoomToShowLayer(layer, function () { layer.openPopup(); });
  }

  // -------------------------------------------------------------- stan w URL

  function writeHash() {
    var parts = scope ? ["rada=" + scope] : [];
    CHIP_KEYS.forEach(function (key) {
      if (state[key].length) parts.push(key + "=" + state[key].map(encodeURIComponent).join(","));
    });
    ["radny", "od", "do"].forEach(function (key) {
      if (state[key]) parts.push(key + "=" + encodeURIComponent(state[key]));
    });
    var q = document.getElementById("q").value.trim();
    if (q) parts.push("q=" + encodeURIComponent(q));
    if (state.bez !== !!scope) parts.push("bez=" + Number(state.bez));
    if (state.tylkoBez) parts.push("tylkobez=" + (scope ? state.tylkoBez : "1"));
    var hash = parts.join("&");
    if (("#" + hash) !== window.location.hash && !(hash === "" && window.location.hash === "")) {
      window.history.replaceState(null, "", hash ? "#" + hash : window.location.pathname + window.location.search);
    }
  }

  function readHash() {
    var result = { doc: null };
    window.location.hash.replace(/^#/, "").split("&").forEach(function (pair) {
      if (!pair) return;
      var index = pair.indexOf("=");
      var key = pair.slice(0, index), value = decodeURIComponent(pair.slice(index + 1));
      if (CHIP_KEYS.indexOf(key) >= 0) state[key] = value.split(",").filter(Boolean);
      else if (key === "radny" || key === "od" || key === "do") state[key] = value;
      else if (key === "q") { document.getElementById("q").value = value; state.q = plain(value); }
      else if (key === "bez") state.bez = value === "1";
      else if (key === "tylkobez") {
        if (!scope && value === "1") state.tylkoBez = "city";
        else if (Object.hasOwn(townHalls, value) && (scope === "all" || scope === value)) state.tylkoBez = value;
      }
      else if (key === "doc") result.doc = value;
    });
    document.getElementById("f-radny").value = state.radny;
    document.getElementById("f-od").value = state.od;
    document.getElementById("f-do").value = state.do;
    document.getElementById("f-bez").checked = state.bez;
    return result;
  }

  // ------------------------------------------------------------- inicjalizacja

  function bindControls() {
    CHIP_KEYS.forEach(function (key) {
      var box = document.getElementById("f-" + key);
      if (!box) return;
      box.addEventListener("click", function (event) {
        var chip = event.target.closest(".chip");
        if (!chip) return;
        var value = chip.getAttribute("data-value");
        var index = state[key].indexOf(value);
        if (index >= 0) state[key].splice(index, 1); else state[key].push(value);
        listLimit = LIST_STEP;
        render();
      });
    });
    var timer;
    document.getElementById("q").addEventListener("input", function (event) {
      clearTimeout(timer);
      timer = setTimeout(function () { state.q = plain(event.target.value.trim()); listLimit = LIST_STEP; render(); }, 150);
    });
    document.getElementById("f-radny").addEventListener("change", function (e) { state.radny = e.target.value; render(); });
    document.getElementById("f-od").addEventListener("change", function (e) { state.od = e.target.value; render(); });
    document.getElementById("f-do").addEventListener("change", function (e) { state.do = e.target.value; render(); });
    document.getElementById("f-bez").addEventListener("change", function (e) { state.bez = e.target.checked; render(); });
    document.getElementById("only-bez-off").addEventListener("click", function () { state.tylkoBez = false; render(); });
    document.getElementById("clear").addEventListener("click", function () {
      state = emptyState();
      state.bez = !!scope;
      document.getElementById("q").value = "";
      document.getElementById("f-radny").value = "";
      document.getElementById("f-od").value = "";
      document.getElementById("f-do").value = "";
      document.getElementById("f-bez").checked = state.bez;
      render();
    });
    var list = document.getElementById("list");
    list.addEventListener("click", function (event) {
      var item = event.target.closest(".item");
      if (item) focusDoc(item.getAttribute("data-id"));
    });
    list.addEventListener("keydown", function (event) {
      var item = event.target.closest(".item");
      if (item && (event.key === "Enter" || event.key === " ")) { event.preventDefault(); focusDoc(item.getAttribute("data-id")); }
    });
    var panel = document.getElementById("panel");
    var toggle = document.getElementById("panel-toggle");
    toggle.addEventListener("click", function () {
      var collapsed = panel.classList.toggle("collapsed");
      toggle.textContent = collapsed ? "Filtry i lista" : "Ukryj panel";
      toggle.setAttribute("aria-expanded", collapsed ? "false" : "true");
      setTimeout(function () { map.invalidateSize(); }, 50);
    });
  }

  function fillRadni() {
    var counts = {};
    docs.forEach(function (d) { (d.radni || []).forEach(function (name) { counts[name] = (counts[name] || 0) + 1; }); });
    var collator = new Intl.Collator("pl", { sensitivity: "base" });
    var select = document.getElementById("f-radny");
    Object.keys(counts).sort(collator.compare).forEach(function (name) {
      var club = radnyClubOf(name);
      var option = document.createElement("option");
      option.value = name;
      option.textContent = name + " (" + radnyClubLabel(club) + ", " + counts[name] + ")";
      option.style.color = clubColor(club);
      select.appendChild(option);
    });
  }

  function buildMarkers() {
    docs.forEach(function (doc) {
      markers[doc.id] = doc.pts.map(function (point, index) {
        var marker = L.marker([point[0], point[1]], {
          icon: makeIcon(doc, point[2] === "obszar"),
          clubs: doc.kluby,
          title: doc.kluby.map(clubLabel).join(" + ") + " · " + cap(doc.typ) + " nr " + doc.nr + " — " + (doc.temat || ""),
          keyboard: true
        });
        marker.bindPopup(function () { return popupHtml(doc, index); }, { maxWidth: popupWidth(), autoPanPadding: [12, 12] });
        marker.on("popupopen", function () {
          setHighlight(doc.id);
          var item = document.querySelector('.item[data-id="' + doc.id + '"]');
          Array.prototype.forEach.call(document.querySelectorAll(".item.focus"), function (el) { el.classList.remove("focus"); });
          if (item) { item.classList.add("focus"); item.scrollIntoView({ block: "nearest" }); }
        });
        return marker;
      });
    });
  }

  function initMap(boundary, msi) {
    map = L.map("map", { zoomControl: true, preferCanvas: false }).setView([52.23, 21.01], 11);
    // legenda leży nad warstwą okienek - chowamy ją, gdy okienko jest otwarte (nie zasłoni linku do BIP)
    var legendEl = document.getElementById("legend");
    if (legendEl) {
      map.on("popupopen", function () { legendEl.classList.add("legend-hidden"); });
      map.on("popupclose", function () {
        // po zakończeniu zamykania; przy przełączeniu na inne okienko legenda zostaje schowana
        setTimeout(function () { if (!map._popup || !map.hasLayer(map._popup)) legendEl.classList.remove("legend-hidden"); }, 0);
      });
    }
    // Podkłady bez klucza API. Domyślnie OSM wyciszony filtrem CSS (kolory klubów są czytelne);
    // jeśli serwer kafelków odmówi (np. polityka Referer), przechodzimy na kolejny.
    var osmAttribution = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';
    var providers = [
      ["https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: osmAttribution }],
      ["https://{s}.tile.openstreetmap.fr/osmfr/{z}/{x}/{y}.png", { subdomains: "abc", maxZoom: 20,
        attribution: osmAttribution + ' &copy; <a href="https://www.openstreetmap.fr/">OpenStreetMap France</a>' }],
      ["https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        { maxZoom: 16, attribution: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap" }]
    ];
    function baseLayer(index, muted) {
      var options = L.Util.extend({}, providers[index][1], muted ? { className: "tiles-muted" } : {});
      var layer = L.tileLayer(providers[index][0], options);
      var loaded = false, errors = 0;
      layer.on("tileload", function () { loaded = true; });
      layer.on("tileerror", function () {
        errors += 1;
        if (!loaded && errors === 4 && index + 1 < providers.length && map.hasLayer(layer)) {
          map.removeLayer(layer);
          baseLayer(index + 1, muted).addTo(map);
        }
      });
      return layer;
    }
    var light = baseLayer(0, true).addTo(map);
    var osm = baseLayer(0, false);
    officeMarkers = L.layerGroup().addTo(map);
    L.control.layers({ "Mapa wyciszona": light, "OpenStreetMap": osm },
      { "Pisma bez miejsca przy ratuszach": officeMarkers }, { position: "topright" }).addTo(map);

    if (boundary && boundary.features && boundary.features.length) {
      var geometry = boundary.features[0].geometry;
      var rings = geometry.type === "Polygon" ? geometry.coordinates : geometry.coordinates.map(function (p) { return p[0]; });
      var latlngRings = rings.map(function (ring) { return ring.map(function (c) { return [c[1], c[0]]; }); });
      var world = [[85, -180], [85, 180], [-85, 180], [-85, -180]];
      L.polygon([world].concat(latlngRings), { stroke: false, fillColor: "#ffffff", fillOpacity: 0.5, interactive: false }).addTo(map);
      var outline = L.polygon(latlngRings, { color: "#334155", weight: 2, dashArray: "6 4", fill: false, interactive: false }).addTo(map);
      cityBounds = outline.getBounds();
      map.fitBounds(cityBounds, { padding: [16, 16] });
    }

    const labels = map.createPane("districtLabels");
    labels.style.zIndex = "450";
    labels.style.pointerEvents = "none";
    if (msi && msi.features) {
      msi.features.forEach(function (feature) {
        var rings = feature.geometry.coordinates.map(function (ring) { return ring.map(function (c) { return [c[1], c[0]]; }); });
        var name = feature.properties.nazwa;
        var layer = L.polygon(rings, { color: "#64748b", weight: 1, opacity: 0.5, dashArray: "2 4", fillColor: "#64748b", fillOpacity: 0, interactive: true }).addTo(map);
        layer.bindTooltip(name, { pane: "districtLabels", permanent: true, direction: "center", className: "msi-label", interactive: false });
        msiLayers[name] = layer;
      });
    }

    cluster = L.markerClusterGroup({
      iconCreateFunction: clusterIcon,
      showCoverageOnHover: false,
      maxClusterRadius: 45,
      spiderfyOnMaxZoom: true,
      chunkedLoading: false
    });
    map.addLayer(cluster);
  }


  const districts = {
    "bemowo": "Bemowo",
    "bialoleka": "Białołęka",
    "bielany": "Bielany",
    "mokotow": "Mokotów",
    "ochota": "Ochota",
    "praga-polnoc": "Praga-Północ",
    "praga-poludnie": "Praga-Południe",
    "rembertow": "Rembertów",
    "srodmiescie": "Śródmieście",
    "targowek": "Targówek",
    "ursus": "Ursus",
    "ursynow": "Ursynów",
    "wawer": "Wawer",
    "wesola": "Wesoła",
    "wilanow": "Wilanów",
    "wlochy": "Włochy",
    "wola": "Wola",
    "zoliborz": "Żoliborz"
  };
  // Osobne klucze dla klubów o identycznych skrótach w różnych radach.
  const localClubs = {
    "Koalicja Obywatelska": ["KO","#D7263D"],
    "Prawo i Sprawiedliwość": ["PiS","#1F5FBF"],
    "Niezrzeszeni": ["niez.","#8A8F98"],
    "Miasto Jest Nasze": ["MJN","#b58900"],
    "Porozumienie dla Pragi / Nowa Lewica / Miasto Jest Nasze": ["PdP/NL/MJN","#ce6507"],
    "Lewica / Razem / Miasto Jest Nasze": ["L/R/MJN","#9c2889"],
    "Razem / Wspólne Jutro / Miasto Jest Nasze": ["R/WJ/MJN","#8d5ed1"],
    "Razem / Miasto Jest Nasze / Wspólne Jutro": ["R/MJN/WJ","#d44788"],
    "Kocham Pragę": ["KP","#008880"],
    "Zawsze z Ochotą": ["ZzO","#167d52"],
    "Razem dla Białołęki": ["Razem dla Białołęki","#7b4ab3"],
    "Razem dla Bielan": ["Razem dla Bielan","#047782"],
    "Razem dla Wawra": ["Razem dla Wawra","#a95614"],
    "Razem dla Wesołej": ["Razem dla Wesołej","#328041"],
    "Rembertów Bezpośrednio": ["RB","#008886"],
    "Klub Radnych Forum dla Rembertów": ["FdR","#d96e00"],
    "Bezpieczny i Zielony Ursus": ["BiZU","#00844d"],
    "Stowarzyszenie Obywatelskie w Ursusie": ["SOwU","#8741ad"],
    "Projekt Ursynów": ["PU","#018a92"],
    "Koalicyjny Klub Radnych": ["KKR","#935524"],
    "Wspólnota Mieszkańców Dzielnicy Włochy": ["WMW","#ad5d00"],
    "Żoliborz Ma Głos!": ["ŻMG","#008057"],
    "Wybieramy Bemowo": ["WB","#6e49bc"]
  };
  const el = id => document.getElementById(id);
  const city = {};
  let scope = "", cityBounds, request = 0;
  const cache = new Map();

  function districtData(payloads) {
    const kluby = Object.create(null), counts = Object.create(null), dokumenty = [];
    for (const data of payloads) {
      for (const d of data.dokumenty) {
        const codes = [...new Set((d.klub || "Brak danych").split(/,\s*/).filter(Boolean))];
        for (const code of codes) {
          const [skrot, kolor] = localClubs[code] || [code.replace(/^Klub Radnych /, ""), "#64748b"];
          kluby[code] = { nazwa: code, skrot, kolor };
          counts[code] = (counts[code] || 0) + 1;
        }
        dokumenty.push({ ...d, id: data.slug + ":" + d.id, nr: d.numer,
          officeSlug: data.slug, msi: [data.dzielnica], kluby: codes, pts: d.pts || [] });
      }
    }
    const kolejnosc = Object.keys(kluby).sort((a,b) => counts[b] - counts[a]);
    return { dokumenty, kluby, kolejnosc, stan: payloads.map(d => d.stan).filter(Boolean).sort().pop() };
  }

  function loadDistrict(slug) {
    if (!cache.has(slug)) {
      cache.set(slug, fetch("dzielnice/" + slug + "/dane.json", { cache: "no-cache" })
        .then(r => { if (!r.ok) throw Error(districts[slug]); return r.json(); })
        .catch(error => { cache.delete(slug); throw error; }));
    }
    return cache.get(slug);
  }

  function updatePanel() {
    const local = !!scope;
    el("q").placeholder = local ? "Szukaj: temat, radny, klub, numer…" : city.placeholder;
    el("app").classList.toggle("district-mode", local);
    el("rady").hidden = !local;
    el("rady").value = scope || "all";
    for (const button of document.querySelectorAll("[data-scope]")) {
      const active = !!button.dataset.scope === local;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", active);
    }
    el("f-msi").closest("fieldset").hidden = local;
    el("f-kat").closest("fieldset").hidden = local;
    el("chart-miejsca").closest("figure").hidden = local;
    el("chart-msi").closest("figure").hidden = local && scope !== "all";
    el("f-klub").innerHTML = !local ? city.chips : ORDER.map(code =>
      '<button type="button" class="chip club-chip" data-value="' + esc(code) + '" style="--c:' + clubColor(code) +
      '" title="' + esc(code) + '"><span class="dot"></span>' + esc(clubLabel(code)) +
      ' <span class="n" data-count="' + esc(code) + '"></span></button>').join("");
    el("legend").innerHTML = !local ? city.legend :
      (scope === "all" ? '<span>Kolory klubów w panelu</span>' :
        ORDER.map(c => '<span><i style="background:' + clubColor(c) + '"></i>' + esc(clubLabel(c)) + '</span>').join("")) +
      '<span><b class="shape s-circle"></b>interpelacja</span><span><b class="shape s-square"></b>zapytanie</span><span><b class="urzad-key"></b>bez miejsca przy ratuszu</span>';
    el("panel").querySelector(".panel-head .sub").innerHTML = local ?
      'Kliknij dzielnicę na mapie lub wybierz ją z listy. <span id="stan"></span>' : city.subtitle;
    el("stan").textContent = DATA.stan ? "Stan na " + fmtDate(DATA.stan) : "";
    el("panel").querySelector("footer").innerHTML = local ?
      'Serwis nieoficjalny. Źródło: <a href="https://bip.warszawa.pl/" target="_blank" rel="noopener">BIP Warszawy</a>. ' +
      'Pisma bez lokalizacji zebrano przy ratuszach dzielnic. Jedno pismo może mieć kilka punktów. Statystyki obejmują również pisma bez lokalizacji. Streszczenia są automatyczne.' : city.footer;
    document.title = "Interpelator — " + (districts[scope] || (local ? "Rady dzielnic" : "Rada m.st. Warszawy"));
    el("panel-body").scrollTop = 0;
  }

  async function switchScope(next, initial = false) {
    const token = ++request;
    const status = el("load-status");
    status.textContent = "Wczytywanie pism…";
    el("rady").hidden = !next;
    el("rady").value = next || "all";
    let data;
    try {
      const payloads = next && await Promise.all((next === "all" ? Object.keys(districts) : [next]).map(loadDistrict));
      if (token !== request) return;
      data = next ? districtData(payloads) : city.data;
    } catch (error) {
      if (token !== request) return;
      status.textContent = "Nie udało się pobrać pism. Wybierz radę ponownie.";
      el("rady").value = scope || "all";
      if (initial && next) {
        await switchScope("");
        status.textContent = "Nie udało się pobrać pism dzielnicy. Spróbuj ponownie.";
      }
      return;
    }
    status.textContent = "";
    map.stop().closePopup();
    cluster.clearLayers();
    scope = next;
    DATA = data;
    CLUBS = data.kluby || {};
    ORDER = data.kolejnosc || Object.keys(CLUBS);
    docs = data.dokumenty.slice();
    docs.sort((a,b) => (b.data || "").localeCompare(a.data || "") || String(b.id).localeCompare(String(a.id)));
    markers = {}; byId = {}; RADNY_CLUB = null;
    docs.forEach(d => { prepare(d); byId[d.id] = d; });
    state = emptyState();
    state.bez = !!scope;
    listLimit = LIST_STEP;
    showAllRadni = false;
    el("q").value = "";
    el("f-radny").options.length = 1;
    updatePanel();
    fillRadni();
    buildMarkers();
    if (!initial) window.history.replaceState(null, "", location.pathname + location.search);
    const hash = readHash();
    if (scope) { state.msi = []; state.kat = []; }
    map.invalidateSize();
    const area = msiLayers[districts[scope]];
    if (area || cityBounds) map.fitBounds(area ? area.getBounds() : cityBounds, { padding: [14,14], animate: false });
    render();
    if (hash.doc) focusDoc(hash.doc, true);
  }

  function setupCouncils(data) {
    city.data = data;
    city.placeholder = el("q").placeholder;
    city.chips = el("f-klub").innerHTML;
    city.legend = el("legend").innerHTML;
    city.subtitle = el("panel").querySelector(".panel-head .sub").innerHTML;
    city.footer = el("panel").querySelector("footer").innerHTML;
    if (data.urzad) URZAD = data.urzad;
    for (const [slug, name] of Object.entries(districts)) {
      el("rady").add(new Option(name, slug));
      const layer = msiLayers[name];
      if (layer) layer.on("click", event => {
        if (scope) {
          if (scope !== slug) switchScope(slug);
          return;
        }
        const button = document.createElement("button");
        button.className = "site-nav-btn";
        button.textContent = "Rada Dzielnicy " + name + " →";
        button.onclick = () => switchScope(slug);
        L.popup().setLatLng(event.latlng).setContent(button).openOn(map);
      });
    }
    document.querySelectorAll("[data-scope]").forEach(b => b.addEventListener("click", () => switchScope(b.dataset.scope)));
    el("rady").addEventListener("change", e => switchScope(e.target.value));
    const requested = new URLSearchParams(location.hash.slice(1)).get("rada");
    return switchScope(requested === "all" || Object.hasOwn(districts, requested) ? requested : "", true);
  }

  function init() {
    Promise.all([
      fetch("dane.json" + VER).then(function (r) { return r.json(); }),
      fetch("granica.geojson" + VER).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }),
      fetch("msi.geojson" + VER).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; })
    ]).then(function (results) {
      initMap(results[1], results[2]);
      bindControls();
      bindStats();
      return setupCouncils(results[0]);
    }).catch(function (error) {
      document.getElementById("count").textContent = "Nie udało się wczytać danych: " + error;
    });
  }

  init();
})();
