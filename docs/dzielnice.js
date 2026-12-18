/* Przeglądarka pism rady dzielnicy: filtry + lista (dane z dane.json).
   Punkty na mapie dojdą później (po OCR) — ten skrypt obsługuje fazę metadanych. */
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

  function matches(d) {
    if (state.klub.size && !state.klub.has(d.klub || "")) return false;
    if (state.typ.size && !state.typ.has(d.typ || "")) return false;
    if (state.status.size && !state.status.has(d.status || "")) return false;
    if (state.radny && (d.radny || "") !== state.radny) return false;
    var m = monthOf(d.data);
    if (state.od && m < state.od) return false;
    if (state.do && m > state.do) return false;
    if (state.q) {
      var hay = [d.temat, d.radny, d.klub, d.numer, d.typ].join(" ").toLowerCase();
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
      radni[d.radny || ""] = (radni[d.radny || ""] || 0) + 1;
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
    Object.keys(radni).sort().forEach(function (r) {
      if (!r) return;
      var o = document.createElement("option");
      o.value = r;
      o.textContent = r + " (" + radni[r] + ")";
      sel.appendChild(o);
    });
    sel.addEventListener("change", function () { state.radny = sel.value; render(); });
  }

  function render() {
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
        '<p class="item-who">' + esc(d.radny) + (d.klub ? " · " + esc(d.klub) : "") + "</p>" +
        '<a class="pop-link" href="' + esc(d.url) + '" target="_blank" rel="noopener">BIP →</a>' +
        "</li>";
    }).join("");
    if (shown.length > 500) {
      list.innerHTML += '<li class="item"><p class="item-who">Pokazano pierwsze 500 z ' +
        shown.length + " — zawęź filtry.</p></li>";
    }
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
    var stan = document.getElementById("stan");
    if (stan && data.stan) stan.textContent = "stan: " + data.stan.slice(0, 10);
    buildFilters();
    wire();
    render();
  }).catch(function (err) {
    document.getElementById("count").textContent = "Błąd wczytywania danych: " + err;
  });
})();
