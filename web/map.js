/* Kapatma haritası. Bu deponun index.html'i de portföy sitesi de bu dosyayı kullanır.

   Üstteki üç fonksiyon hesaptır, sayfaya dokunmaz ve Node'da da çalışır. tests/test_map.py
   sonuçlarını core.closure_table ile karşılaştırır. Alttaki mount() arayüzdür. */
(function (root) {
  "use strict";

  const BIG_ZONE = 0.005; // findings.py ile aynı: yolculukların binde beşine dokunan bölge "büyük"

  // slot = { day: "all" | "weekday" | "weekend", hour: null | 0..23 }
  // row  = 24 saatlik iki dizisi olan her şey (bölge ya da şehir toplamı)
  function trips(row, slot) {
    const days = slot.day === "all" ? [row.weekday, row.weekend] : [row[slot.day]];
    return days.reduce((sum, hours) => sum + (slot.hour === null ? hours.reduce((a, b) => a + b, 0) : hours[slot.hour]), 0);
  }

  // Bölgenin yükü, bitişik bölgelerin toplam yükünün kaç katı? core.closure_table'ın aynısı.
  function ratio(byId, id, slot) {
    const spare = byId[id].near.reduce((sum, z) => sum + (byId[z] ? trips(byId[z], slot) : 0), 0);
    return spare ? trips(byId[id], slot) / spare : Infinity;
  }

  // Kapanan bölgelerin yolculukları bitişik açık bölgelere, bugünkü yükleriyle orantılı dağılır.
  // Bitişiklerin hepsi kapalıysa bir sonraki halkaya geçilir. Hiç açık bölge yoksa ortada kalır.
  function close(byId, closed, slot) {
    const extra = {};
    let moved = 0, stranded = 0;
    for (const id of closed) {
      const own = trips(byId[id], slot);
      const seen = new Set([id]);
      let ring = [id], open = [], spare = 0;
      while (ring.length && !spare) {
        ring = [...new Set(ring.flatMap((z) => byId[z].near))].filter((z) => byId[z] && !seen.has(z));
        ring.forEach((z) => seen.add(z));
        open = ring.filter((z) => !closed.has(z));
        spare = open.reduce((sum, z) => sum + trips(byId[z], slot), 0);
      }
      if (!spare) { stranded += own; continue; }
      moved += own;
      open.forEach((z) => { extra[z] = (extra[z] || 0) + own * trips(byId[z], slot) / spare; });
    }
    const receivers = Object.keys(extra).map(Number).sort((a, b) => extra[b] - extra[a]);
    const today = receivers.reduce((sum, z) => sum + trips(byId[z], slot), 0);
    return { extra, receivers, moved, stranded, today, ratio: today ? moved / today : Infinity };
  }

  const api = { BIG_ZONE, trips, ratio, close };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }

  // ------------------------------------------------------------------ arayüz
  const TEXT = {
    tr: {
      locale: "tr-TR", time: "Zaman", all: "Tüm yıl", weekday: "Hafta içi", weekend: "Hafta sonu",
      hour: "Saat", allDay: "bütün gün", closing: "Kapanan bölge", reset: "Hepsini aç", routes: "En yoğun rotaları göster",
      none: "Hiçbir bölge kapalı değil. Haritadan ya da listeden bir bölge seç.",
      times: (r) => r + " kat", big: "komşulara binen ek yük, bugünkü yüklerine göre",
      sum: (a, n, b) => a + " yolculuk bölgesiz kalıyor. Bitişikteki " + n + " açık bölge bugün " + b + " yolculuk taşıyor.",
      stranded: (a) => a + " yolculuk ortada kalıyor, bitişikte açık bölge yok.",
      neighbour: "Komşu", now: "Bugün", then: "Kapanınca", more: (n) => "ve " + n + " bölge daha",
      list: "Sıralama", ratio: "Kapanınca komşuya binen yük", share: "Yolculuk payı", pagerank: "PageRank (tüm yıl)",
      pct: (x) => "%" + x, tip: "yolculuk", click: "tıkla: kapat", reopen: "tıkla: aç",
      note: "Bu bir talep modeli değil. Yolcunun gerçekten yan bölgeye gideceğini söylemez, mahallede yedek kapasite olup olmadığını gösterir.",
      legend: ["bugünkü yük", "komşu kapanınca", "kapalı"], error: "Harita verisi yüklenemedi.",
    },
    en: {
      locale: "en-US", time: "Time", all: "Whole year", weekday: "Weekdays", weekend: "Weekends",
      hour: "Hour", allDay: "all day", closing: "Closed zone", reset: "Reopen all", routes: "Show the busiest routes",
      none: "Nothing is closed. Pick a zone on the map or in the list.",
      times: (r) => r + "×", big: "extra load on the neighbours, relative to what they carry today",
      sum: (a, n, b) => a + " trips lose their zone. The " + n + " open zones next door carry " + b + " today.",
      stranded: (a) => a + " trips have nowhere to go, no open zone touches this one.",
      neighbour: "Neighbour", now: "Today", then: "After", more: (n) => "and " + n + " more zones",
      list: "Rank by", ratio: "Load pushed onto the neighbours", share: "Share of trips", pagerank: "PageRank (whole year)",
      pct: (x) => x + "%", tip: "trips", click: "click to close", reopen: "click to reopen",
      note: "This is not a demand model. It does not claim passengers would really go next door, it shows whether the neighbourhood has spare capacity.",
      legend: ["load today", "after the closure", "closed"], error: "The map data could not be loaded.",
    },
  };

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => {
      if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else if (v === true) node.setAttribute(k, "");
      else if (v !== false && v !== null) node.setAttribute(k, v);
    });
    node.append(...children);
    return node;
  }

  // host: boş bir öge. opt: { data, tiles, attribution, closed: [kimlik], quick: [kimlik] }
  function mount(host, opt) {
    const state = { day: "all", hour: null, closed: new Set(opt.closed || []), metric: "ratio", routes: false };
    const panel = el("div", { class: "scm-panel" });
    const box = el("div", { class: "scm-map" });
    host.append(panel, box);

    const map = L.map(box, { preferCanvas: true, scrollWheelZoom: !opt.page });
    L.tileLayer(opt.tiles, { attribution: opt.attribution, maxZoom: 16, minZoom: 9 }).addTo(map);
    const routes = L.layerGroup().addTo(map), zones = L.layerGroup().addTo(map);
    if (opt.page) { // sayfanın içindeki haritada tekerlek sayfayı kaydırsın, haritaya tıklayınca yakınlaştırsın
      map.on("click", () => map.scrollWheelZoom.enable());
      map.on("mouseout", () => map.scrollWheelZoom.disable());
    }

    let data, byId, t;
    const num = (x, digits) => x.toLocaleString(t.locale, { minimumFractionDigits: digits || 0, maximumFractionDigits: digits || 0 });
    const times = (r) => (r === Infinity ? "∞" : t.times(num(r, r >= 10 ? 1 : 2)));
    const slot = () => ({ day: state.day, hour: state.hour });

    function toggle(id, pan) {
      if (!state.closed.delete(id)) state.closed.add(id);
      if (pan) map.panTo([byId[id].lat, byId[id].lon]);
      draw();
    }

    function drawMap(result) {
      const css = getComputedStyle(host), color = (name) => css.getPropertyValue("--" + name).trim();
      const total = trips(data.trips, slot());
      const radius = (n) => Math.max(2, 62 * Math.sqrt(n / total)); // alan yükle orantılı
      zones.clearLayers();
      routes.clearLayers();
      if (state.routes) {
        data.edges.forEach((e) => {
          const a = byId[e.src], b = byId[e.dst], w = e.weight / data.edges[0].weight;
          if (state.closed.has(e.src) || state.closed.has(e.dst)) return;
          L.polyline([[a.lat, a.lon], [b.lat, b.lon]], { color: color("muted"), weight: 0.6 + 3 * w, opacity: 0.15 + 0.35 * w, interactive: false }).addTo(routes);
        });
      }
      // Sıra: ilgisiz bölgeler altta ve soluk, yük alanlar onların üstünde, kapananlar en üstte.
      const layer = (n) => (state.closed.has(n.id) ? 2 : result.extra[n.id] ? 1 : 0);
      const load = Object.fromEntries(data.nodes.map((n) => [n.id, trips(n, slot())]));
      data.nodes.slice().sort((a, b) => layer(a) - layer(b) || load[b.id] - load[a.id]).forEach((n) => {
        const own = load[n.id], at = [n.lat, n.lon], shut = layer(n) === 2, more = result.extra[n.id];
        if (more) L.circleMarker(at, { radius: radius(own + more), color: color("after"), weight: 2, fillColor: color("after"), fillOpacity: 0.28, interactive: false }).addTo(zones);
        L.circleMarker(at, shut
          ? { radius: Math.max(5, radius(own)), color: color("closed"), weight: 2.5, dashArray: "4 3", fillColor: color("surface"), fillOpacity: 0.55 }
          : { radius: radius(own), color: color("surface"), weight: 1, fillColor: color("today"), fillOpacity: more || !state.closed.size ? 0.8 : 0.35 })
          .bindTooltip(() => "<b>" + n.name + "</b><br>" + num(own) + " " + t.tip + (more ? " → " + num(own + more) : "") + "<br>" + (shut ? t.reopen : t.click))
          .on("click", () => toggle(n.id)).addTo(zones);
      });
    }

    function drawResult(result) {
      if (!state.closed.size) return [el("p", { class: "scm-dim" }, t.none)];
      const chips = [...state.closed].map((id) => el("button", { type: "button", class: "scm-chip", title: t.reopen, onclick: () => toggle(id) }, byId[id].name + " ×"));
      const out = [el("div", { class: "scm-chips" }, ...chips)];
      if (result.moved) {
        out.push(
          el("p", { class: "scm-big" + (result.ratio > 1 ? " scm-bad" : "") }, times(result.ratio)),
          el("p", { class: "scm-dim" }, t.big),
          el("p", {}, t.sum(num(result.moved), result.receivers.length, num(result.today))),
          el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, t.neighbour), el("th", {}, t.now), el("th", {}, t.then))),
            el("tbody", {}, ...result.receivers.slice(0, 6).map((z) => {
              const own = trips(byId[z], slot());
              return el("tr", {}, el("td", {}, byId[z].name), el("td", {}, num(own)), el("td", {}, num(own + result.extra[z])));
            }))));
        if (result.receivers.length > 6) out.push(el("p", { class: "scm-dim" }, t.more(result.receivers.length - 6)));
      }
      if (result.stranded) out.push(el("p", {}, t.stranded(num(result.stranded))));
      return out;
    }

    function drawList() {
      const total = trips(data.trips, slot());
      const metrics = {
        ratio: [data.nodes.filter((n) => n.near.length && trips(n, slot()) >= BIG_ZONE * total), (n) => ratio(byId, n.id, slot()), times],
        share: [data.nodes, (n) => 100 * trips(n, slot()) / total, (v) => t.pct(num(v, 1))],
        pagerank: [data.nodes.filter((n) => n.rank), (n) => n.pagerank, (v) => num(v, 4)],
      };
      const [rows, value, show] = metrics[state.metric];
      const top = rows.map((n) => [value(n), n]).sort((a, b) => b[0] - a[0]).slice(0, opt.page ? 8 : 15);
      return [
        el("label", { class: "scm-row" }, el("span", {}, t.list),
          el("select", { onchange: (e) => { state.metric = e.target.value; draw(); } },
            ...Object.keys(metrics).map((k) => el("option", { value: k, selected: k === state.metric }, t[k])))),
        el("ol", {}, ...top.map(([v, n]) => el("li", {}, el("button", { type: "button", "aria-pressed": String(state.closed.has(n.id)), onclick: () => toggle(n.id, true) },
          el("span", {}, n.name), el("span", {}, show(v)))))),
      ];
    }

    function drawTime() {
      const day = (key) => el("button", { type: "button", "aria-pressed": String(state.day === key), onclick: () => { state.day = key; draw(); } }, t[key]);
      const h = state.hour, two = (x) => String(x).padStart(2, "0");
      const slider = el("input", { type: "range", min: -1, max: 23, value: h === null ? -1 : h, "aria-label": t.hour });
      slider.addEventListener("input", () => { state.hour = +slider.value < 0 ? null : +slider.value; draw(true); });
      return [el("div", { class: "scm-seg", role: "group", "aria-label": t.time }, day("all"), day("weekday"), day("weekend")),
        el("label", { class: "scm-row" }, el("span", {}, t.hour), slider, el("output", {}, h === null ? t.allDay : two(h) + ":00-" + two(h) + ":59"))];
    }

    const part = (name) => el("section", { class: "scm-" + name });
    const parts = { time: part("time"), result: part("result"), list: part("list"), foot: part("foot") };
    parts.result.setAttribute("aria-live", "polite");
    panel.append(parts.time, parts.result, parts.list, parts.foot);

    // sliding: kaydırıcı sürüklenirken kendisi yeniden kurulmasın, yoksa fare elden kaçar
    function draw(sliding) {
      t = TEXT[document.documentElement.lang === "tr" ? "tr" : "en"];
      const result = close(byId, state.closed, slot());
      if (sliding) parts.time.querySelector("output").replaceWith(drawTime()[1].querySelector("output"));
      else parts.time.replaceChildren(...drawTime());
      parts.result.replaceChildren(...drawResult(result));
      parts.list.replaceChildren(...drawList());
      const quick = (opt.quick || []).map((id) => el("button", { type: "button", onclick: () => { state.closed = new Set([id]); draw(); } }, byId[id].name));
      parts.foot.replaceChildren(
        el("div", { class: "scm-chips" }, ...quick, el("button", { type: "button", disabled: !state.closed.size, onclick: () => { state.closed.clear(); draw(); } }, t.reset)),
        el("p", { class: "scm-legend" }, ...["today", "after", "closed"].map((k, i) => el("span", { class: "scm-key-" + k }, t.legend[i]))),
        el("label", { class: "scm-row" }, el("input", { type: "checkbox", checked: state.routes, onchange: (e) => { state.routes = e.target.checked; draw(); } }), t.routes),
        el("p", { class: "scm-dim" }, t.note));
      drawMap(result);
    }

    return fetch(opt.data).then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); }).then((d) => {
      data = d;
      byId = Object.fromEntries(d.nodes.map((n) => [n.id, n]));
      map.setView([d.city.center_lat, d.city.center_lon], d.city.zoom - (box.clientWidth < 500 ? 1 : 0)); // telefonda şehir bir adım uzaktan sığıyor
      draw();
      new MutationObserver(() => draw()).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
      return d;
    }).catch((e) => {
      t = TEXT[document.documentElement.lang === "tr" ? "tr" : "en"];
      panel.replaceChildren(el("p", {}, t.error), el("p", { class: "scm-dim" }, String(e.message || e)));
      throw e;
    });
  }

  root.ClosureMap = Object.assign(api, { mount });
})(typeof window === "undefined" ? globalThis : window);
