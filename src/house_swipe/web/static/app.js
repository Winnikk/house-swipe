const REASONS = [
  ["location", "lokalizacja"],
  ["looks", "wygląd"],
  ["layout", "układ"],
  ["price", "cena"],
  ["condition", "stan"],
  ["plot", "działka"],
  ["other", "inne"],
];
const REASON_LABEL = Object.fromEntries(REASONS);
const STATUS_LABEL = {
  to_call: "do telefonu",
  called: "po rozmowie",
  visit_planned: "wizyta umówiona",
  visited: "po wizycie",
  offer: "oferta",
  dropped: "odpada",
};
const BUILDING_LABEL = {
  detached: "wolnostojący",
  semi_detached: "bliźniak",
  ribbon: "szeregowiec",
  apartment_in_house: "mieszkanie w domu",
  apartment: "mieszkanie",
  other: "inne",
};
const CONDITION_LABEL = { new: "nowy / w budowie", ready: "do zamieszkania", renovation: "do remontu", shell: "stan surowy" };
const SOURCE_LABEL = {
  otodom: "Otodom",
  rynekpierwotny: "RynekPierwotny",
  gratka: "Gratka",
  morizon: "Morizon",
  "nieruchomosci-online": "Nieruchomości-online",
};
const ICON = {
  no: '<svg viewBox="0 0 24 24" fill="none" stroke-width="2.6" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  yes: '<svg viewBox="0 0 24 24" fill="none" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
  undo: '<svg viewBox="0 0 24 24" fill="none" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 010 12h-3"/></svg>',
};
const PRELOAD = 3;
const REFILL_BELOW = 5;

const state = {
  tab: "s1",
  config: { swipers: ["me"], s3_statuses: Object.keys(STATUS_LABEL) },
  s1: [],
  s2: [],
  s3: [],
  undo: [],
  busy: false,
  sort: "updated",
  gallery: null,
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const num = (value, unit = "") => (value == null ? "?" : Math.round(value).toLocaleString("pl-PL") + unit);
const actor = () => state.config.swipers[0] || "me";
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const api = async (path, body, tries = 3) => {
  const options = body
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : {};
  for (let attempt = 1; ; attempt++) {
    try {
      const res = await fetch(path, options);
      if (res.status === 409 || res.ok) return { ok: res.ok, status: res.status, data: await res.json() };
      throw new Error(`HTTP ${res.status}`);
    } catch (error) {
      if (attempt >= tries) throw error;
      await sleep(300 * attempt);
    }
  }
};

const photosOf = (item) => item.photo_urls || [];
const largeOf = (item) => (item.photos_large?.length ? item.photos_large : photosOf(item));
const img = (url, extra = "") =>
  `<img src="${esc(url)}" alt="" referrerpolicy="no-referrer" draggable="false" onerror="this.closest('.ph, .g-stage, .g-strip') && this.classList.add('broken')" ${extra}>`;

let toastTimer;
const toast = (text, action) => {
  const el = $("#toast");
  el.innerHTML = `<span>${esc(text)}</span>${action ? `<button type="button">${esc(action.label)}</button>` : ""}`;
  if (action) $("button", el).onclick = () => (el.classList.remove("on"), action.run());
  el.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("on"), action ? 4000 : 1600);
};

const score = (item) => item.verdicts.L3?.score ?? item.verdicts.L2?.score ?? null;
const scoreClass = (value) => (value == null ? "low" : value >= 7 ? "" : value >= 5 ? "mid" : "low");
const placeOf = (item) =>
  [item.district, item.town && item.town !== item.district && item.town !== "Szczecin" ? item.town : null, item.street]
    .filter(Boolean)
    .join(" · ") || item.location_text || "lokalizacja nieznana";

const mosaic = (item, max = 5) => {
  const urls = photosOf(item);
  if (!urls.length)
    return `<div class="nophoto"><a href="${esc(item.url)}" target="_blank" rel="noopener">zdjęcia na portalu ↗</a></div>`;
  const shown = urls.slice(0, max);
  const size = ["", "single", "two", "few", "four", ""][shown.length];
  const extra = urls.length - shown.length;
  return `<div class="mosaic ${size}" style="--n:${Math.max(1, shown.length - 1)}">${shown
    .map(
      (url, i) => `<div class="ph" data-photo="${i}">${img(i === 0 ? largeOf(item)[0] || url : url, `loading="${i === 0 ? "eager" : "lazy"}"`)}${
        i === shown.length - 1 && extra > 0 ? `<div class="more">+${extra}</div>` : ""
      }</div>`,
    )
    .join("")}</div>`;
};

const chips = (item) => {
  const chip = (text, kind = "") => `<span class="chip ${kind}">${esc(text)}</span>`;
  return [
    item.area_m2 && chip(`${num(item.area_m2)} m²`),
    item.bedrooms ? chip(`${item.bedrooms} sypialnie`) : item.rooms && chip(`${item.rooms} pokoje`),
    item.plot_m2 && chip(`działka ${num(item.plot_m2)} m²`),
    item.building_type && chip(BUILDING_LABEL[item.building_type] || item.building_type, ["detached", "semi_detached"].includes(item.building_type) ? "good" : "bad"),
    item.has_garage != null && chip(item.has_garage ? "garaż" : "bez garażu", item.has_garage ? "good" : "bad"),
    item.condition && chip(CONDITION_LABEL[item.condition] || item.condition),
    item.year_built && chip(`rok ${item.year_built}`),
  ]
    .filter(Boolean)
    .join("");
};

const badges = (item) => {
  const pill = (text, kind = "", href = "") =>
    href
      ? `<a class="pill link ${kind}" href="${esc(href)}" target="_blank" rel="noopener">${esc(text)}</a>`
      : `<span class="pill ${kind}">${esc(text)}</span>`;
  return [
    pill(SOURCE_LABEL[item.source] || item.source, "", item.url),
    ...item.also_on.map((copy) => pill(`też ${SOURCE_LABEL[copy.source] || copy.source}`, "", copy.url)),
    item.similar_units > 0 &&
      pill(
        `+${item.similar_units} podobne${item.similar_price_range ? ` (${num(item.similar_price_range[0] / 1000)}–${num(item.similar_price_range[1] / 1000)} tys.)` : ""}`,
      ),
    item.price_drop && pill("cena spadła", "drop"),
  ]
    .filter(Boolean)
    .join("");
};

const why = (item) =>
  ["L2", "L3"]
    .filter((layer) => item.verdicts[layer]?.reason)
    .map((layer) => `<div><b>${layer === "L2" ? "Opis" : "Zdjęcia"}</b>${esc(item.verdicts[layer].reason)}</div>`)
    .join("");

const map = (item) => {
  if (item.lat == null || item.lon == null) return "";
  const d = 0.012;
  const box = [item.lon - d, item.lat - d / 1.6, item.lon + d, item.lat + d / 1.6].join(",");
  return `<iframe class="map" loading="lazy" title="mapa" src="https://www.openstreetmap.org/export/embed.html?bbox=${box}&layer=mapnik&marker=${item.lat},${item.lon}"></iframe>`;
};

const card = (item, extra = "") => {
  const value = score(item);
  return `<article class="card ${extra}" data-id="${esc(item.id)}">
    <div class="stamp like">TAK</div><div class="stamp nope">NIE</div>
    ${mosaic(item)}
    <div class="info">
      <div class="badges">${badges(item)}</div>
      <div class="headline">
        <div><div class="price">${num(item.price_pln, " zł")}</div><div class="ppm">${num(item.price_per_m2, " zł/m²")}</div></div>
        <div class="score ${scoreClass(value)}" title="ocena LLM">${value ?? "–"}</div>
      </div>
      <div class="title">${esc(item.title)}</div>
      <div class="place">${esc(placeOf(item))}</div>
      <div class="chips">${chips(item)}</div>
      <div class="why">${why(item)}</div>
      ${item.description ? `<div class="desc">${esc(item.description)}</div>` : ""}
      ${map(item)}
    </div>
  </article>`;
};

const bar = () => `<div class="bar">
    <div class="actions">
      <button class="round small undo" data-act="undo" title="Cofnij (U)" ${state.undo.length ? "" : "disabled"}>${ICON.undo}</button>
      <button class="round no" data-act="reject" title="Odrzuć (←)">${ICON.no}</button>
      <button class="round yes" data-act="accept" title="Biorę (→)">${ICON.yes}</button>
    </div>
    <div class="tags">${REASONS.map(([key, label], i) => `<button class="tag" data-reason="${key}"><kbd>${i + 1}</kbd>${label}</button>`).join("")}</div>
    <input class="comment" id="comment" placeholder="komentarz do decyzji (opcjonalnie) — uczy filtr" maxlength="300">
    <div class="hint">→ biorę · ← odrzuć · 1–7 odrzuć z powodem · U cofnij · spacja zdjęcia · /, komentarz</div>
  </div>`;

const renderS1 = () => {
  const [top, next] = state.s1;
  if (!top)
    return `<div class="empty"><h2>Wszystko przejrzane</h2><p>Nowe ogłoszenia pojawią się po porannym przeglądzie.</p></div>${
      state.undo.length ? bar() : ""
    }`;
  return `<div class="deck">${next ? card(next, "behind") : ""}${card(top, "enter")}</div>${bar()}`;
};

const s2Sorts = {
  updated: (a, b) => (b.updated_at || "").localeCompare(a.updated_at || ""),
  score: (a, b) => (score(b) ?? -1) - (score(a) ?? -1),
  price: (a, b) => (a.price_pln ?? 1e12) - (b.price_pln ?? 1e12),
  ppm: (a, b) => (a.price_per_m2 ?? 1e9) - (b.price_per_m2 ?? 1e9),
};

const tileHead = (item) => `${mosaic(item)}
  <div class="body">
    <div class="headline"><div><div class="price">${num(item.price_pln, " zł")}</div><div class="ppm">${num(item.price_per_m2, " zł/m²")}</div></div>
    <div class="score ${scoreClass(score(item))}">${score(item) ?? "–"}</div></div>
    <div class="title"><a href="${esc(item.url)}" target="_blank" rel="noopener">${esc(item.title)}</a>${item.removed_at ? " · <b>nieaktualne</b>" : ""}</div>
    <div class="place">${esc(placeOf(item))}</div>
    <div class="chips">${chips(item)}</div>
    <div class="badges">${badges(item)}</div>`;

const renderS2 = () => {
  if (!state.s2.length) return `<div class="empty"><h2>Pusto</h2><p>Zaakceptowane w „Przeglądaj” trafią tutaj.</p></div>`;
  const items = [...state.s2].sort(s2Sorts[state.sort]);
  const sortButton = (key, label) => `<button class="btn ${state.sort === key ? "yes" : ""}" data-sort="${key}">${label}</button>`;
  return `<div class="toolbar"><div class="row">${sortButton("updated", "ostatnie")}${sortButton("score", "ocena")}${sortButton("price", "cena")}${sortButton("ppm", "zł/m²")}</div></div>
  <div class="grid">${items
    .map(
      (item) => `<section class="tile" data-id="${esc(item.id)}">${tileHead(item)}
      <textarea data-field="notes" placeholder="notatki (zapisują się same)">${esc(item.notes)}</textarea>
      <div class="row"><button class="btn yes" data-s2="promote">Do finału</button><button class="btn no" data-s2="drop">Odpada…</button></div>
      <div class="tags" data-drop hidden>${REASONS.map(([key, label]) => `<button class="tag" data-drop-reason="${key}">${label}</button>`).join("")}</div>
    </div></section>`,
    )
    .join("")}</div>`;
};

const renderS3 = () => {
  if (!state.s3.length) return `<div class="empty"><h2>Finał jest pusty</h2><p>Przenieś tu domy z „Wybrane”, żeby planować telefony i wizyty.</p></div>`;
  return `<div class="grid">${state.s3
    .map(
      (item) => `<section class="tile" data-id="${esc(item.id)}">${tileHead(item)}
      <div class="seg" role="radiogroup">${state.config.s3_statuses
        .map((s) => `<button class="tag ${s === item.status ? "on" : ""}" data-status="${s}">${STATUS_LABEL[s] || s}</button>`)
        .join("")}</div>
      <div class="row"><input data-field="contact" placeholder="kontakt" value="${esc(item.contact)}"><input type="date" data-field="visit_date" value="${esc(item.visit_date)}"></div>
      <textarea data-field="notes" placeholder="notatki z rozmów i wizyt">${esc(item.notes)}</textarea>
    </div></section>`,
    )
    .join("")}</div>`;
};

const renderCounts = () =>
  ["s1", "s2", "s3"].forEach((key) => ($("#c-" + key).textContent = state[key].length || ""));

const render = () => {
  $$(".tab").forEach((tab) => tab.classList.toggle("on", tab.dataset.tab === state.tab));
  renderCounts();
  $("#view").innerHTML = { s1: renderS1, s2: renderS2, s3: renderS3 }[state.tab]();
  if (state.tab === "s1") {
    bindDrag();
    preload();
  }
};

const preload = () =>
  state.s1.slice(1, 1 + PRELOAD).forEach((item) =>
    [largeOf(item)[0], ...photosOf(item).slice(1, 5)].filter(Boolean).forEach((url) => {
      const image = new Image();
      image.referrerPolicy = "no-referrer";
      image.src = url;
    }),
  );

const load = async (which = ["s1", "s2", "s3"]) => {
  const results = await Promise.all(which.map((key) => api(`/api/${key}${key === "s1" ? "?limit=40" : ""}`)));
  which.forEach((key, i) => {
    const fresh = results[i].data.items;
    state[key] = key === "s1" ? mergeQueue(state.s1, fresh) : fresh;
  });
};

const mergeQueue = (current, fresh) => {
  const seen = new Set(current.map((item) => item.id));
  return [...current, ...fresh.filter((item) => !seen.has(item.id))];
};

const refill = async () => {
  if (state.s1.length >= REFILL_BELOW) return;
  try {
    await load(["s1"]);
    if (state.tab === "s1" && !$(".card:not(.behind)")) render();
    renderCounts();
  } catch {}
};

const decide = async (decision, reason = "") => {
  if (state.busy || !state.s1.length) return;
  state.busy = true;
  const item = state.s1[0];
  const comment = ($("#comment")?.value || "").trim();
  const el = $(".card:not(.behind)");
  if (el) {
    el.classList.add(decision === "accept" ? "fly-right" : "fly-left");
    $(decision === "accept" ? ".stamp.like" : ".stamp.nope", el).style.opacity = 1;
    await sleep(200);
  }
  state.s1.shift();
  if (decision === "accept") state.s2.unshift(item);
  state.undo.push({ item, decision });
  state.busy = false;
  render();
  toast(decision === "accept" ? "Do wybranych" : reason ? `Odrzucone: ${REASON_LABEL[reason]}` : "Odrzucone", {
    label: "Cofnij",
    run: undo,
  });
  try {
    const res = await api(`/api/s1/${encodeURIComponent(item.id)}`, { actor: actor(), decision, reason, comment });
    if (!res.ok) toast("Ta oferta była już oceniona");
  } catch {
    state.undo = state.undo.filter((entry) => entry.item !== item);
    state.s1.unshift(item);
    state.s2 = state.s2.filter((other) => other.id !== item.id);
    render();
    toast("Brak połączenia — spróbuj jeszcze raz");
  }
  refill();
};

const undo = async () => {
  const last = state.undo.pop();
  if (!last) return;
  try {
    await api(`/api/s1/${encodeURIComponent(last.item.id)}/undo`, { actor: actor() });
    state.s1.unshift(last.item);
    state.s2 = state.s2.filter((other) => other.id !== last.item.id);
    state.tab = "s1";
    render();
    toast("Cofnięto");
  } catch {
    state.undo.push(last);
    toast("Nie udało się cofnąć");
  }
};

const bindDrag = () => {
  const el = $(".card:not(.behind)");
  if (!el) return;
  const like = $(".stamp.like", el);
  const nope = $(".stamp.nope", el);
  let start = null;
  let dx = 0;
  let moved = false;
  el.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || event.target.closest(".info, iframe, a")) return;
    start = { x: event.clientX, y: event.clientY };
    dx = 0;
    moved = false;
    el.classList.remove("snap", "enter");
  });
  el.addEventListener("pointermove", (event) => {
    if (!start) return;
    dx = event.clientX - start.x;
    const dy = event.clientY - start.y;
    if (!moved && Math.abs(dx) < 8) return;
    if (!moved && Math.abs(dy) > Math.abs(dx)) return (start = null);
    if (!moved) el.setPointerCapture(event.pointerId);
    moved = true;
    el.style.transform = `translateX(${dx}px) rotate(${dx / 22}deg)`;
    like.style.opacity = Math.max(0, Math.min(1, dx / 120));
    nope.style.opacity = Math.max(0, Math.min(1, -dx / 120));
  });
  const end = (event) => {
    if (!start) return;
    const target = event.target.closest(".ph");
    start = null;
    if (!moved) return target && openGallery(state.s1[0], +target.dataset.photo);
    const threshold = Math.min(140, el.offsetWidth * 0.22);
    if (Math.abs(dx) > threshold) {
      el.style.transform = "";
      return decide(dx > 0 ? "accept" : "reject");
    }
    el.classList.add("snap");
    el.style.transform = "";
    like.style.opacity = nope.style.opacity = 0;
  };
  el.addEventListener("pointerup", end);
  el.addEventListener("pointercancel", end);
};

const openGallery = (item, index = 0) => {
  const urls = largeOf(item);
  if (!urls.length) return;
  state.gallery = { urls, index: Math.max(0, Math.min(index, urls.length - 1)) };
  renderGallery();
};

const renderGallery = () => {
  const el = $("#gallery");
  const g = state.gallery;
  if (!g) return (el.hidden = true);
  el.hidden = false;
  el.innerHTML = `<div class="g-top"><span>${g.index + 1} / ${g.urls.length}</span><button class="g-close" data-g="close">Zamknij (Esc)</button></div>
    <div class="g-stage">${img(g.urls[g.index])}
      <button class="g-nav g-prev" data-g="prev">‹</button><button class="g-nav g-next" data-g="next">›</button></div>
    <div class="g-strip">${g.urls.map((url, i) => img(url, `data-g-index="${i}" class="${i === g.index ? "on" : ""}" loading="lazy"`)).join("")}</div>`;
  $(".g-strip img.on", el)?.scrollIntoView({ inline: "center", block: "nearest" });
  [g.urls[g.index + 1], g.urls[g.index - 1]].filter(Boolean).forEach((url) => {
    const image = new Image();
    image.referrerPolicy = "no-referrer";
    image.src = url;
  });
};

const stepGallery = (delta) => {
  const g = state.gallery;
  g.index = (g.index + delta + g.urls.length) % g.urls.length;
  renderGallery();
};

const closeGallery = () => {
  state.gallery = null;
  renderGallery();
};

let swipeX = null;
$("#gallery").addEventListener("pointerdown", (event) => (swipeX = event.clientX));
$("#gallery").addEventListener("pointerup", (event) => {
  if (swipeX != null && Math.abs(event.clientX - swipeX) > 50) stepGallery(event.clientX < swipeX ? 1 : -1);
  swipeX = null;
});
$("#gallery").addEventListener("click", (event) => {
  const el = event.target.closest("[data-g], [data-g-index]");
  if (!el) return event.target.classList.contains("g-stage") && closeGallery();
  if (el.dataset.gIndex) return ((state.gallery.index = +el.dataset.gIndex), renderGallery());
  ({ close: closeGallery, prev: () => stepGallery(-1), next: () => stepGallery(1) })[el.dataset.g]();
});

const timers = new Map();
const autosave = (id, field, value) => {
  const key = id + field;
  clearTimeout(timers.get(key));
  timers.set(
    key,
    setTimeout(async () => {
      try {
        await api(`/api/edit/${encodeURIComponent(id)}`, { actor: actor(), [field]: value });
        const item = [...state.s2, ...state.s3].find((other) => other.id === id);
        if (item) item[field] = value;
        toast("Zapisano");
      } catch {
        toast("Nie zapisano — brak połączenia");
      }
    }, 600),
  );
};

const moveS2 = async (id, decision, reason = "") => {
  const item = state.s2.find((other) => other.id === id);
  const res = await api(`/api/s2/${encodeURIComponent(id)}`, { actor: actor(), decision, reason });
  if (!res.ok) return toast("Nie udało się");
  state.s2 = state.s2.filter((other) => other.id !== id);
  if (decision === "promote") state.s3.unshift({ ...item, stage: "S3", status: "to_call" });
  render();
  toast(decision === "promote" ? "Do finału" : "Odpada");
};

const setStatus = async (id, status) => {
  const res = await api(`/api/edit/${encodeURIComponent(id)}`, { actor: actor(), status });
  if (!res.ok) return toast("Nie udało się");
  const item = state.s3.find((other) => other.id === id);
  item.status = status;
  render();
};

document.addEventListener("click", (event) => {
  const el = event.target.closest("[data-tab], [data-act], [data-reason], [data-sort], [data-s2], [data-drop-reason], [data-status], .desc, .tile .ph");
  if (!el) return;
  const tile = el.closest(".tile");
  if (el.dataset.tab) {
    state.tab = el.dataset.tab;
    return render();
  }
  if (el.dataset.act) return el.dataset.act === "undo" ? undo() : decide(el.dataset.act);
  if (el.dataset.reason) return decide("reject", el.dataset.reason);
  if (el.dataset.sort) return ((state.sort = el.dataset.sort), render());
  if (el.dataset.s2 === "promote") return moveS2(tile.dataset.id, "promote");
  if (el.dataset.s2 === "drop") return ($("[data-drop]", tile).hidden = !$("[data-drop]", tile).hidden);
  if (el.dataset.dropReason) return moveS2(tile.dataset.id, "drop", el.dataset.dropReason);
  if (el.dataset.status) return setStatus(tile.dataset.id, el.dataset.status);
  if (el.classList.contains("desc")) return el.classList.toggle("open");
  if (el.classList.contains("ph")) {
    const item = [...state.s2, ...state.s3].find((other) => other.id === tile.dataset.id);
    return openGallery(item, +el.dataset.photo);
  }
});

document.addEventListener("input", (event) => {
  const field = event.target.dataset?.field;
  const tile = event.target.closest(".tile");
  if (field && tile) autosave(tile.dataset.id, field, event.target.value);
});

document.addEventListener("keydown", (event) => {
  if (state.gallery) {
    const keys = { Escape: closeGallery, ArrowRight: () => stepGallery(1), ArrowLeft: () => stepGallery(-1), " ": () => stepGallery(1) };
    if (keys[event.key]) {
      event.preventDefault();
      keys[event.key]();
    }
    return;
  }
  const typing = event.target.matches("input, textarea, select");
  if (typing) {
    if (event.key === "Escape") event.target.blur();
    if (event.key === "Enter" && event.target.id === "comment") event.target.blur();
    return;
  }
  if ((event.metaKey || event.ctrlKey) && event.key === "z") {
    event.preventDefault();
    return undo();
  }
  if (event.metaKey || event.ctrlKey || event.altKey) return;
  if (state.tab !== "s1") return;
  const actions = {
    ArrowRight: () => decide("accept"),
    ArrowLeft: () => decide("reject"),
    u: undo,
    U: undo,
    Backspace: undo,
    " ": () => state.s1[0] && openGallery(state.s1[0], 0),
    "/": () => $("#comment")?.focus(),
    ",": () => $("#comment")?.focus(),
  };
  if (/^[1-7]$/.test(event.key)) actions[event.key] = () => decide("reject", REASONS[+event.key - 1][0]);
  if (actions[event.key]) {
    event.preventDefault();
    actions[event.key]();
  }
});

const start = async () => {
  try {
    const config = await api("/api/config");
    state.config = config.data;
    await load();
  } catch {
    toast("Serwer nie odpowiada");
  }
  render();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
};

document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && refill());
start();
