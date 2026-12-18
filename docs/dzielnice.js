/* Przeglądarka pism rady dzielnicy: filtry + lista + statystyki (dane z dane.json).
   Statystyki jak w widoku Rady Warszawy (mapa.js): pisma w czasie, klub, radny —
   liczone dla pism pasujących do filtrów, klik w słupek zawęża filtr.
   Mapa dzielnicy to osobny modul (dzielnica-mapa.js); render() przekazuje mu
   przefiltrowana liste przez window.DZMap.update, gdy modul jest obecny. */
(function () {
  "use strict";

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  function monthOf(iso) { return (iso || "").slice(0, 7); }

  var state = { q: "", klub: new Set(), typ: new Set(), status: new Set(), radny: "", od: "", do: "" };
  var docs = [];
  var radniMeta = {};
  var showAllRadni = false;

  function matches(d) {
    if (state.klub.size && !state.klub.has(d.klub || "")) return false;
    if (state.typ.size && !state.typ.has(d.typ || "")) return false;
    if (state.status.size && !state.status.has(d.status || "")) return false;
    if (state.radny && (d.radni || []).indexOf(state.radny) === -1) return false;
    var m = monthOf(d.data);
    if (state.od && m < state.od) return false;
    if (state.do && m > state.do) return false;
    if (state.q) {
      var hay = [d.temat, (d.radni || []).join(" "), d.klub, d.numer, d.typ].join(" ").toLowerCase();
      if (hay.indexOf(state.q) === -1) return false;
    }
    return true;
  }

  function chip(container, value, label, count, onToggle) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "chip";
    b.dataset.value = value;
    b.innerHTML = esc(label) + ' <span class="n">' + count + "</span>";
    b.addEventListener("click", function () {
      b.classList.toggle("active");
      onToggle(value, b.classList.contains("active"));
      render();
    });
    container.appendChild(b);
  }

  function buildFilters() {
    var kluby = {};
    var radni = {};
    var typy = {};
    docs.forEach(function (d) {
      kluby[d.klub || ""] = (kluby[d.klub || ""] || 0) + 1;
      (d.radni || []).forEach(function (r) { radni[r] = (radni[r] || 0) + 1; });
      typy[d.typ || ""] = (typy[d.typ || ""] || 0) + 1;
    });
    var fKlub = document.getElementById("f-klub");
    Object.keys(kluby).sort(function (a, b) { return kluby[b] - kluby[a]; }).forEach(function (k) {
      if (!k) return;
      chip(fKlub, k, k.replace(/^Klub( radnych)?\s*/i, ""), kluby[k], function (v, on) {
        on ? state.klub.add(v) : state.klub.delete(v);
      });
    });
    var fTyp = document.getElementById("f-typ");
    Array.prototype.forEach.call(fTyp.querySelectorAll(".chip"), function (b) {
      var v = b.dataset.value;
      if (!typy[v]) { b.style.display = "none"; return; }
      b.addEventListener("click", function () {
        b.classList.toggle("active");
        b.classList.contains("active") ? state.typ.add(v) : state.typ.delete(v);
        render();
      });
    });
    var fStatus = document.getElementById("f-status");
    Array.prototype.forEach.call(fStatus.querySelectorAll(".chip"), function (b) {
      b.addEventListener("click", function () {
        b.classList.toggle("active");
        var v = b.dataset.value;
        b.classList.contains("active") ? state.status.add(v) : state.status.delete(v);
        render();
      });
    });
    var sel = document.getElementById("f-radny");
    Object.keys(radni).sort(function (a, b) { return radni[b] - radni[a] || a.localeCompare(b, "pl"); }).forEach(function (r) {
      if (!r) return;
      var o = document.createElement("option");
      o.value = r;
      o.textContent = r + (radniMeta[r] ? " (" + radniMeta[r] + ")" : "") + " (" + radni[r] + ")";
      sel.appendChild(o);
    });
    sel.addEventListener("change", function () { state.radny = sel.value; render(); });
  }

  function syncChips() {
    // odzwierciedla stan filtrow w chipach (takze po kliknieciach w statystykach)
    [["f-klub", state.klub], ["f-typ", state.typ], ["f-status", state.status]].forEach(function (pair) {
      var box = document.getElementById(pair[0]);
      if (!box) return;
      Array.prototype.forEach.call(box.querySelectorAll(".chip"), function (b) {
        if (pair[1].has(b.dataset.value)) b.classList.add("active");
        else b.classList.remove("active");
      });
    });
  }

  function render() {
    syncChips();
    var list = document.getElementById("list");
    var shown = docs.filter(matches);
    document.getElementById("count").textContent =
      shown.length + " z " + docs.length + " pism";
    list.innerHTML = shown.slice(0, 500).map(function (d) {
      var tag = d.status === "udzielono"
        ? '<span class="tag ok">odpowiedź</span>'
        : (d.status ? '<span class="tag wait">bez odpowiedzi</span>' : "");
      return '<li class="item">' +
        '<div class="item-top"><b>nr ' + esc(d.numer) + "</b> · " + esc(d.data) +
        " · " + esc(d.typ) + tag + "</div>" +
        '<p class="item-title">' + esc(d.temat) + "</p>" +
        (d.pyt ? '<p class="item-who">' + esc(d.pyt) + "</p>" : "") +
        '<p class="item-who">' + esc((d.radni || []).join(", ")) + (d.klub ? " · " + esc(d.klub) : "") + "</p>" +
        '<a class="pop-link" href="' + esc(d.url) + '" target="_blank" rel="noopener">BIP →</a>' +
        "</li>";
    }).join("");
    if (shown.length > 500) {
      list.innerHTML += '<li class="item"><p class="item-who">Pokazano pierwsze 500 z ' +
        shown.length + " — zawęź filtry.</p></li>";
    }
    renderStats(shown);
    if (window.DZMap && window.DZMap.update) { window.DZMap.update(shown); } // mapa dzielnicy (opcjonalna)
  }

  // -------------------------------------------------------------- statystyki

  var MONTHS = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"];
  var collatorPl = new Intl.Collator("pl", { sensitivity: "base" });

  function klubLabel(k) { return k.replace(/^Klub( radnych)?\s*/i, ""); }

  function statValues(d, key) {
    if (key === "klub") return d.klub ? [d.klub] : [];
    if (key === "radny") return d.radni || [];
    return [];
  }

  function isActive(key, value) {
    if (key === "radny") return state.radny === value;
    return state.klub.has(value);
  }

  function barChart(id, key, list, limit) {
    var counts = {};
    list.forEach(function (d) { statValues(d, key).forEach(function (v) { counts[v] = (counts[v] || 0) + 1; }); });
    var entries = Object.keys(counts).map(function (k) { return [k, counts[k]]; });
    entries.sort(function (a, b) { return b[1] - a[1] || collatorPl.compare(a[0], b[0]); });
    if (limit) entries = entries.slice(0, limit);
    var box = document.getElementById(id);
    if (!entries.length) { box.innerHTML = '<p class="none">Brak danych dla wybranych filtrów.</p>'; return; }
    var max = entries[0][1];
    var total = list.length || 1;
    box.innerHTML = entries.map(function (entry) {
      var label = key === "klub" ? klubLabel(entry[0])
        : (key === "radny" && radniMeta[entry[0]] ? entry[0] + " (" + radniMeta[entry[0]] + ")" : entry[0]);
      var share = Math.round(100 * entry[1] / total);
      return '<button type="button" class="bar-row" data-key="' + key + '" data-value="' + esc(entry[0]) + '"' +
        ' aria-pressed="' + isActive(key, entry[0]) + '"' +
        ' aria-label="' + esc(entry[0] + ": " + entry[1] + " pism (" + share + "%)") + '"' +
        ' data-tip="' + esc("<b>" + esc(entry[0]) + "</b><br>" + entry[1] + " pism · " + share + "% wybranych") + '">' +
        '<span class="name">' + esc(label) + "</span>" +
        '<span class="track"><span class="fill" data-w="' + (100 * entry[1] / max).toFixed(1) + '"></span></span>' +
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
    var answered = filtered.filter(function (d) { return d.status === "udzielono"; }).length;
    var sum = document.getElementById("stats-sum");
    if (sum) {
      sum.textContent = "· " + filtered.length + " pism, " +
        (filtered.length ? Math.round(100 * answered / filtered.length) : 0) + "% z odpowiedzią";
    }
    var details = document.getElementById("stats");
    if (!details || !details.open) return;
    timeChart(filtered);
    barChart("chart-klub", "klub", filtered);
    barChart("chart-radny", "radny", filtered, showAllRadni ? 0 : 10);
    var nRadnych = {};
    filtered.forEach(function (d) { (d.radni || []).forEach(function (r) { nRadnych[r] = 1; }); });
    var radnyAll = document.getElementById("radny-all");
    if (radnyAll) {
      radnyAll.hidden = Object.keys(nRadnych).length <= 10;
      radnyAll.textContent = showAllRadni ? "Pokaż tylko 10 najaktywniejszych" : "Pokaż wszystkich radnych";
    }
    var radnySub = document.getElementById("radny-sub");
    if (radnySub) radnySub.textContent = showAllRadni ? "· wszyscy radni" : "· 10 najaktywniejszych";
  }

  function bindStats() {
    var details = document.getElementById("stats");
    var body = document.getElementById("stats-body");
    var tip = document.getElementById("tip");
    if (!details || !body) return;
    try { if (localStorage.getItem("dz-stats") === "1") details.open = true; } catch (e) { /* brak dostępu */ }
    details.addEventListener("toggle", function () {
      try { localStorage.setItem("dz-stats", details.open ? "1" : "0"); } catch (e) { /* brak dostępu */ }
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
      if (key === "radny") {
        state.radny = state.radny === value ? "" : value;
        document.getElementById("f-radny").value = state.radny;
      } else if (state.klub.has(value)) {
        state.klub.delete(value);
      } else {
        state.klub.add(value);
      }
      render();
    });
    var radnyAll = document.getElementById("radny-all");
    if (radnyAll) {
      radnyAll.addEventListener("click", function () {
        showAllRadni = !showAllRadni;
        render();
      });
    }
    if (!tip) return;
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

  function wire() {
    var q = document.getElementById("q");
    q.addEventListener("input", function () {
      state.q = q.value.trim().toLowerCase();
      render();
    });
    ["f-od", "f-do"].forEach(function (id) {
      var el = document.getElementById(id);
      el.addEventListener("change", function () {
        state[id === "f-od" ? "od" : "do"] = el.value;
        render();
      });
    });
    document.getElementById("clear").addEventListener("click", function () {
      state = { q: "", klub: new Set(), typ: new Set(), status: new Set(), radny: "", od: "", do: "" };
      q.value = "";
      document.getElementById("f-od").value = "";
      document.getElementById("f-do").value = "";
      document.getElementById("f-radny").value = "";
      Array.prototype.forEach.call(document.querySelectorAll(".chip.active"), function (b) {
        b.classList.remove("active");
      });
      render();
    });
  }

  fetch("dane.json").then(function (r) { return r.json(); }).then(function (data) {
    docs = data.dokumenty || [];
    radniMeta = data.radni_meta || {};
    var stan = document.getElementById("stan");
    if (stan && data.stan) stan.textContent = "stan: " + data.stan.slice(0, 10);
    buildFilters();
    wire();
    bindStats();
    render();
  }).catch(function (err) {
    document.getElementById("count").textContent = "Błąd wczytywania danych: " + err;
  });
})();
