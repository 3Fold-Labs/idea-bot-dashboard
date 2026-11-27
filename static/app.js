"use strict";
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const state = { data: null, byId: new Map(), scope: "current", cat: "", view: localStorage.getItem("ideas.view") || "grid", tab: "overview", list: [], sel: null };

  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k === "text") n.textContent = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? "" : String(v));
    }
    for (const c of kids.flat(Infinity)) if (c != null && c !== false) n.append(c instanceof Node ? c : document.createTextNode(String(c)));
    return n;
  }
  function shareIcon() {
    const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
    for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: "19", height: "19", fill: "none", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true", focusable: "false", class: "share-icon" })) svg.setAttribute(k, v);
    for (const d of ["M12 3v12", "M8 7l4-4 4 4", "M8.5 10H6.5A1.5 1.5 0 0 0 5 11.5v8A1.5 1.5 0 0 0 6.5 21h11a1.5 1.5 0 0 0 1.5-1.5v-8A1.5 1.5 0 0 0 17.5 10h-2"]) { const p = document.createElementNS(NS, "path"); p.setAttribute("d", d); svg.append(p); }
    return svg;
  }
  const shareBtn = (c, stop) => el("button", { type: "button", class: "btn icon-btn", "data-act": "share", "aria-label": "Share idea", title: "Share", onclick: (e) => { if (stop) e.stopPropagation(); openShare(c); } }, shareIcon());
  const outsidePanel = (d, e) => { const r = d.getBoundingClientRect(); return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom; };
  function openModal(d, fallbackSel) {
    d._opener = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
    d._fallback = fallbackSel || null;
    d.showModal();
  }
  function makeDismissible(d) {
    let downOutside = false;
    d.addEventListener("pointerdown", (e) => { downOutside = e.target === d && outsidePanel(d, e); });
    d.addEventListener("click", (e) => { const was = downOutside; downOutside = false; if (was && e.target === d && outsidePanel(d, e)) d.close(); });
    d.addEventListener("keydown", (e) => { if (e.key === "Escape" && d.open) { e.preventDefault(); e.stopPropagation(); d.close(); } });
    d.addEventListener("close", () => {
      let back = d._opener && d._opener.isConnected ? d._opener : null;
      if (!back && d._fallback) back = document.querySelector(d._fallback);
      d._opener = d._fallback = null;
      if (back && back.focus && !back.closest("[hidden]")) back.focus({ preventScroll: true });
    });
  }
  document.querySelectorAll("dialog").forEach(makeDismissible);
  const viewer = (() => {
    const d = el("dialog", { id: "viewer", class: "viewer", "aria-label": "Picture viewer" });
    const count = el("span", { class: "vw-count", "aria-live": "polite" }), cap = el("span", { class: "vw-cap" });
    const dl = el("a", { class: "vw-btn vw-dl", download: "", title: "Download" }, "Download");
    const close = el("button", { type: "button", class: "vw-btn vw-close", "aria-label": "Close viewer", title: "Close (Esc)" }, "✕");
    const prev = el("button", { type: "button", class: "vw-nav vw-prev", "aria-label": "Previous picture" }, "‹");
    const next = el("button", { type: "button", class: "vw-nav vw-next", "aria-label": "Next picture" }, "›");
    const stage = el("div", { class: "vw-stage" });
    d.append(el("div", { class: "vw-bar" }, count, cap, dl, close), el("div", { class: "vw-main" }, stage, prev, next));
    document.body.append(d);
    let items = [], i = 0, opener = null, media = null, cache = [];
    const isOpen = () => d.open;
    function stopMedia() { if (media && media.tagName === "VIDEO") { media.pause(); media.removeAttribute("src"); media.load(); } }
    function show(n) {
      if (!items.length) return;
      i = (n + items.length) % items.length;
      const it = items[i];
      stopMedia(); d.classList.remove("zoomed");
      media = it.kind === "video"
        ? el("video", { class: "vw-media", src: it.url, controls: true, playsinline: true, preload: "metadata" })
        : el("img", { class: "vw-media", src: it.url, alt: it.name || "Picture", draggable: "false", decoding: "async" });
      if (media.tagName === "IMG") media.addEventListener("load", () => media.classList.toggle("can-zoom", media.naturalWidth > media.clientWidth + 2 || media.naturalHeight > media.clientHeight + 2));
      stage.replaceChildren(media); stage.scrollLeft = stage.scrollTop = 0;
      const many = items.length > 1;
      count.textContent = many ? `${i + 1} of ${items.length}` : ""; count.hidden = !many;
      cap.textContent = it.name || ""; prev.hidden = next.hidden = !many;
      if (it.dl) { dl.href = it.dl; dl.hidden = false; } else { dl.removeAttribute("href"); dl.hidden = true; }
      cache = many ? [items[(i + 1) % items.length], items[(i - 1 + items.length) % items.length]].filter((x) => x.kind === "image").map((x) => { const p = new Image(); p.src = x.url; return p; }) : [];
    }
    function open(list, n, from, play) {
      items = list; opener = from || document.activeElement;
      document.documentElement.classList.add("vw-lock");
      if (!d.open) d.showModal();
      show(n); close.focus({ preventScroll: true });
      if (play && media && media.tagName === "VIDEO") { const pr = media.play(); if (pr && pr.catch) pr.catch(() => {}); }
    }
    d.addEventListener("close", () => {
      stopMedia(); media = null; cache = []; stage.replaceChildren(); d.classList.remove("zoomed");
      document.documentElement.classList.remove("vw-lock");
      if (opener && opener.isConnected && opener.focus) opener.focus({ preventScroll: true }); opener = null;
    });
    for (const [b, act] of [[prev, () => show(i - 1)], [next, () => show(i + 1)], [close, () => d.close()]]) {
      b.addEventListener("click", act);
      b.addEventListener("touchend", (e) => { if (e.changedTouches.length === 1) { e.preventDefault(); act(); } });
    }
    d.addEventListener("cancel", (e) => { e.preventDefault(); d.close(); });
    d.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); d.close(); }
      else if ((e.key === "ArrowRight" || e.key === "ArrowLeft") && !(e.target.tagName === "VIDEO") && items.length > 1) { e.preventDefault(); show(i + (e.key === "ArrowRight" ? 1 : -1)); }
    });
    let downOn = null;
    d.addEventListener("pointerdown", (e) => { downOn = e.target; });
    d.addEventListener("click", (e) => {
      const t = e.target, started = downOn; downOn = null;
      if (t === media && media.tagName === "IMG") {
        if (!media.classList.contains("can-zoom") && !d.classList.contains("zoomed")) return;
        const r = media.getBoundingClientRect(), fx = (e.clientX - r.left) / r.width, fy = (e.clientY - r.top) / r.height;
        d.classList.toggle("zoomed");
        if (d.classList.contains("zoomed")) { stage.scrollLeft = fx * stage.scrollWidth - stage.clientWidth / 2; stage.scrollTop = fy * stage.scrollHeight - stage.clientHeight / 2; }
        return;
      }
      if (t !== started) return;
      if (t === d || t === stage || (t.classList && (t.classList.contains("vw-main") || t.classList.contains("vw-bar")))) d.close();
    });
    let sx = null, sy = 0;
    stage.addEventListener("touchstart", (e) => { sx = e.touches.length === 1 && !d.classList.contains("zoomed") ? e.touches[0].clientX : null; sy = e.touches[0].clientY; }, { passive: true });
    stage.addEventListener("touchmove", (e) => { if (e.touches.length > 1) sx = null; }, { passive: true });
    stage.addEventListener("touchend", (e) => {
      if (sx == null || items.length < 2) return;
      const t = e.changedTouches[0], dx = t.clientX - sx, dy = t.clientY - sy; sx = null;
      if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.3) { show(i + (dx < 0 ? 1 : -1)); downOn = null; }
    });
    return { open, isOpen };
  })();
  const viewItem = (kind, url, name, dl) => ({ "data-vw": kind, "data-vw-url": url, "data-vw-name": name || "", "data-vw-dl": dl || null });
  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0) return;
    const t = e.target instanceof Element ? e.target.closest("[data-vw]") : null; if (!t || t.closest("#viewer")) return;
    const scope = t.closest("#detail") || document, all = [...scope.querySelectorAll("[data-vw]")];
    const list = all.map((n) => ({ kind: n.dataset.vw, url: n.dataset.vwUrl, name: n.dataset.vwName, dl: n.dataset.vwDl || null }));
    e.preventDefault(); viewer.open(list, Math.max(0, all.indexOf(t)), t, t.dataset.vw === "video");
  });
  const safeHref = (u) => { try { const x = new URL(u, location.href); return ["http:", "https:"].includes(x.protocol) ? x.href : null; } catch { return null; } };
  const ext = (u, label) => el("a", { href: u, target: "_blank", rel: "noopener noreferrer" }, label || u);
  const norm = (s) => (s || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const titleCase = (s) => (s || "").replace(/-/g, " ").replace(/\b\w/g, (m) => m.toUpperCase()).replace(/\bAnd\b/, "&");
  const fmtDate = (iso) => { if (!iso) return ""; const [y, m, d] = iso.split("-").map(Number); return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }); };
  const scoreText = (c) => (c.score && c.score.total != null ? `${c.score.total}/${c.score.max}` : null);

  function inline(text, card) {
    const out = [], re = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\((https?:\/\/[^)\s]+)\)|https?:\/\/[^\s<>()\[\]"'`]+|(?:\.\.?\/|\/Users\/|[A-Za-z]:[\\/]|\\\\)[^\s`]*?\.md\b)/g;
    let i = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > i) out.push(text.slice(i, m.index));
      const t = m[0];
      if (t.startsWith("**")) out.push(el("strong", { text: t.slice(2, -2) }));
      else if (t.startsWith("`")) out.push(el("code", { text: t.slice(1, -1) }));
      else if (t.startsWith("[")) { const h = safeHref(m[2]); out.push(h ? ext(h, t.slice(1, t.indexOf("]("))) : t); }
      else if (t.startsWith("http")) { const u = t.replace(/[.,;:!?*_]+$/, ""), h = safeHref(u); out.push(h ? ext(h, prettyUrl(h)) : u); if (u.length < t.length) out.push(t.slice(u.length)); }
      else { const id = relTarget(card, t); out.push(id ? el("a", { href: "#card=" + id }, state.byId.get(id).title) : el("span", { class: "path", text: t })); }
      i = m.index + t.length;
    }
    if (i < text.length) out.push(text.slice(i));
    return out;
  }
  const prettyUrl = (u) => { try { const x = new URL(u); const p = x.pathname.length > 28 ? x.pathname.slice(0, 26) + "…" : x.pathname; return x.hostname.replace(/^www\./, "") + (p === "/" ? "" : p); } catch { return u; } };
  function relTarget(card, p) {
    for (const r of card.related || []) if (r.target_id && r.text.includes(p)) return r.target_id;
    for (const c of state.data.cards) if (c.abs === p) return c.id;
    return null;
  }
  function renderMd(body, card) {
    const root = el("div", { class: "md" }); let list = null, para = [], code = null;
    const flush = () => { if (para.length) { root.append(el("p", {}, inline(para.join(" "), card))); para = []; } };
    for (const line of (body || "").split(/\r?\n/)) {
      if (code) { if (/^\s*```/.test(line)) { root.append(el("pre", { text: code.join("\n") })); code = null; } else code.push(line); continue; }
      if (/^\s*```/.test(line)) { flush(); list = null; code = []; continue; }
      const h = line.match(/^#{3,6}\s+(.*)$/); if (h) { flush(); list = null; root.append(el("h4", {}, inline(h[1], card))); continue; }
      const li = line.match(/^\s*(?:[-*+]|\d+[.)])\s+(.*)$/);
      if (li) { flush(); if (!list) { list = el(/^\s*\d/.test(line) ? "ol" : "ul"); root.append(list); } list.append(el("li", {}, inline(li[1], card))); continue; }
      if (!line.trim()) { flush(); list = null; continue; }
      if (list && /^\s{2,}/.test(line)) { list.lastChild.append(" ", ...inline(line.trim(), card)); continue; }
      list = null; para.push(line.trim());
    }
    if (code) root.append(el("pre", { text: code.join("\n") }));
    flush(); return root;
  }

  async function load() {
    const r = await fetch("/api/index", { cache: "no-store" });
    if (!r.ok) { $("#count").textContent = "Could not read the idea files."; return; }
    state.data = await r.json();
    state.byId = new Map(state.data.cards.map((c) => [c.id, c]));
    $("#stamp").textContent = "Read " + new Date(state.data.generated_at).toLocaleTimeString();
    if (!state.loaded) { restoreListState(); version().then((v) => { if (lastVersion === null) lastVersion = v; }).catch(() => {}); setTimeout(schedulePoll, 0); }
    state.loaded = true;
    facets(); render(); renderRecon(); route();
  }
  const POLL_MS = 15000;
  let lastVersion = null, pollTimer = null, checking = false;
  const cardSig = (c) => JSON.stringify([c.raw, c.scope, c.cover && c.cover.url, c.no_cover, c.assets.map((a) => a.url + ":" + a.size), c.related.map((r) => r.target_id), c.legacy_links, c.duplicate_of, !!(c.arrival && c.arrival.new)]);
  async function version() { const r = await fetch("/api/version", { cache: "no-store" }); if (!r.ok) throw new Error("version " + r.status); return (await r.json()).version; }
  async function checkForChanges() {
    if (document.hidden || checking || !state.data) return;
    checking = true;
    try {
      const v = await version();
      if (lastVersion === null) lastVersion = v;
      else if (v !== lastVersion) { lastVersion = v; await refreshData(); }
    } catch {  } finally { checking = false; }
  }
  async function refreshData() {
    const r = await fetch("/api/index", { cache: "no-store" }); if (!r.ok) return;
    const next = await r.json(), prev = state.data;
    const before = new Map(prev.cards.map((c) => [c.id, cardSig(c)])), after = new Map(next.cards.map((c) => [c.id, cardSig(c)]));
    const changed = [...after].filter(([id, sg]) => before.get(id) !== sg).map(([id]) => id), removed = [...before.keys()].filter((id) => !after.has(id));
    state.data = next; state.byId = new Map(next.cards.map((c) => [c.id, c]));
    if (!changed.length && !removed.length) return;
    const added = changed.filter((id) => !before.has(id)).length;
    $("#stamp").textContent = `Updated ${new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}` + (added ? ` · ${added} new` : "") + (changed.length - added ? ` · ${changed.length - added} changed` : "");
    const y = window.scrollY;
    facets(); render(); renderRecon();
    if (inDetail()) {
      if (state.byId.has(state.sel) && changed.includes(state.sel)) { const dy = window.scrollY; renderDetail(); window.scrollTo(0, dy); }
    } else window.scrollTo(0, y);
  }
  function schedulePoll() {
    clearInterval(pollTimer); pollTimer = null;
    if (!document.hidden) { pollTimer = setInterval(checkForChanges, POLL_MS); checkForChanges(); }
  }
  document.addEventListener("visibilitychange", schedulePoll);
  const inScope = () => state.data.cards.filter((c) => state.scope === "all" || c.scope === state.scope);
  function facets() {
    const cards = inScope(), cats = {};
    for (const c of cards) if (c.category) cats[c.category] = (cats[c.category] || 0) + 1;
    const chips = $("#chips"); chips.replaceChildren();
    const chip = (v, label, n) => el("button", { type: "button", class: "chip" + (state.cat === v ? " on" : ""), "aria-pressed": state.cat === v ? "true" : "false", onclick: () => { state.cat = state.cat === v && v ? "" : v; facets(); render(); } }, label, el("span", { class: "n", text: n }));
    chips.append(chip("", "All", cards.length));
    for (const k of Object.keys(cats).sort()) chips.append(chip(k, titleCase(k), cats[k]));
    const opts = (id, vals, fmt) => { const s = $(id), keep = s.value; s.replaceChildren(el("option", { value: "" }, "Any")); [...vals].sort().forEach((v) => s.append(el("option", { value: v }, fmt ? fmt(v) : v))); s.value = [...vals].includes(keep) ? keep : ""; };
    const sts = new Set(cards.map((c) => c.status).filter(Boolean)); if (cards.some((c) => !c.status)) sts.add(NO_STATUS);
    opts("#f-status", sts, (v) => (v === NO_STATUS ? "No status" : statusLabel(v)));
    opts("#f-tag", new Set(cards.flatMap((c) => c.tags)));
    $("#total").textContent = state.data.counts.current_cards;
  }
  const NO_STATUS = "-none";
  const FILTERS = ["#q", "#f-status", "#f-tag", "#f-score", "#f-media", "#f-from", "#f-to"];
  function filtered() {
    const q = norm($("#q").value).split(/\s+/).filter(Boolean);
    const st = $("#f-status").value, tag = $("#f-tag").value, sc = $("#f-score").value, media = $("#f-media").value, from = $("#f-from").value, to = $("#f-to").value;
    const list = inScope().filter((c) => {
      if (state.cat && c.category !== state.cat) return false;
      if (st && (st === NO_STATUS ? !!c.status : c.status !== st)) return false;
      if (tag && !c.tags.includes(tag)) return false;
      const t = c.score && c.score.total != null ? c.score.total : null;
      if (sc === "none" ? t != null : sc && (t == null || t < +sc)) return false;
      if (media === "image" && c.image_is_placeholder) return false;
      if (media === "video" && !c.video_count) return false;
      if (media === "files" && !c.assets.length) return false;
      if (from && (!c.date || c.date < from)) return false;
      if (to && (!c.date || c.date > to)) return false;
      return q.every((w) => c.search_blob.includes(w));
    });
    const [key, dir] = $("#sort").value.split("-"), m = dir === "asc" ? 1 : -1;
    const val = (c) => (key === "date" ? c.date || "" : key === "score" ? (c.score && c.score.total != null ? c.score.total : -1) : norm(c.title));
    const cmp = (x, y) => (x < y ? -1 : x > y ? 1 : 0);
    const newest = key === "date" && dir === "desc";
    return list.sort((a, b) => (newest && (cmp(isNew(b), isNew(a)) || (isNew(a) && cmp(arrived(b), arrived(a))))) || cmp(val(a), val(b)) * m
      || (newest && cmp(arrived(b), arrived(a))) || norm(a.title).localeCompare(norm(b.title)));
  }
  const isNew = (c) => (c.status === "new" ? 1 : 0);
  const arrived = (c) => (c.arrival && c.arrival.first_seen) || "";
  function markSeen(c) {
    if (!c || !isNew(c)) return;
    Object.assign(c, { status: null, status_raw: null, status_file: null, status_raw_file: null, status_set: null });
    if (c.arrival) c.arrival.new = false;
    facets(); if (state.list.length) render();
    post("/api/seen", { card_id: c.id }).catch(() => {});
  }
  const active = () => !!(state.cat || FILTERS.some((s) => $(s).value) || state.scope !== "current" || $("#sort").value !== "date-desc");
  function render() {
    state.list = filtered();
    const g = $("#grid"); g.className = "grid" + (state.view === "list" ? " list" : ""); g.replaceChildren();
    if (!state.list.length) {
      const noneAtAll = !state.data.counts.current_cards && state.scope === "current";
      if (noneAtAll && !active()) {
        g.append(el("div", { class: "empty" },
          el("p", { text: "No ideas yet." }),
          el("p", { class: "muted", text: "Save a markdown file in your ideas folder, or run: python3 launch.py new-card --title \"My idea\"" })));
      } else {
        g.append(el("div", { class: "empty" }, el("p", { text: "No ideas match." }), el("button", { type: "button", onclick: clearAll }, "Clear all filters")));
      }
    }
    for (const c of state.list) g.append(cardEl(c));
    const n = inScope().length;
    $("#count").textContent = state.list.length === n ? `${n} ${state.scope === "legacy" ? "legacy copies" : "ideas"}` : `Showing ${state.list.length} of ${n}`;
    $("#clear").hidden = !active();
    const adv = ["#f-status", "#f-tag", "#f-score", "#f-media", "#f-from", "#f-to"].filter((s) => $(s).value).length + ($("#sort").value !== "date-desc" ? 1 : 0);
    $("#more").textContent = adv ? `Filters · ${adv}` : "Filters";
    $("#v-grid").classList.toggle("on", state.view === "grid"); $("#v-list").classList.toggle("on", state.view === "list");
    requestAnimationFrame(layoutCheck);
    $("#v-grid").setAttribute("aria-pressed", state.view === "grid"); $("#v-list").setAttribute("aria-pressed", state.view === "list");
  }
  function coverEl(c, cls) {
    if (c.cover) return el("img", { src: c.cover.url, alt: "", loading: "lazy", decoding: "async", class: [cls, c.cover.height > c.cover.width ? "tall" : null].filter(Boolean).join(" ") || null });
    return null;
  }
  function textLed(c, big) {
    const n = c.no_cover || { label: "No source image", detail: "" };
    return el("div", { class: "textled" + (big ? " big" : "") },
      el("span", { class: "tl-kind", text: n.label }),
      el("span", { class: "tl-title", text: c.title }),
      n.detail ? el("span", { class: "tl-detail", text: n.detail }) : null);
  }
  const srcHref = (c) => (c.source_link ? safeHref(c.source_link) : null);
  function cardEl(c) {
    const media = c.video_count ? `${c.video_count} video${c.video_count > 1 ? "s" : ""}` : null;
    const hv = heroVideo(c), href = "#card=" + c.id, src = srcHref(c);
    const img = coverEl(c) || (hv ? el("video", { src: hv.url, preload: "metadata", muted: true, playsinline: true, "aria-hidden": "true", tabindex: "-1" }) : null);
    const fresh = isNew(c);
    return el("article", { class: "card" + (fresh ? " is-new" : ""), "data-id": c.id },
      fresh ? el("span", { class: "new-badge", title: "New: you haven't opened it yet" }, el("span", { "aria-hidden": "true", text: "🎉" }), " New") : null,
      el("a", { class: "cover" + (img ? "" : " none") + (hv ? " has-video" : ""), href, tabindex: "-1", "aria-hidden": "true" }, img || textLed(c), hv ? el("span", { class: "play-mark" }) : null, media ? el("span", { class: "tag-media", text: "▶ " + media }) : null),
      el("div", { class: "card-body" },
        el("div", { class: "kicker" }, el("span", { text: titleCase(c.category || "") }), c.date ? el("span", { text: "· " + fmtDate(c.date) }) : null, c.scope === "legacy" ? el("span", { class: "legacy-badge", text: "legacy copy" }) : null),
        el("h3", {}, el("a", { href, class: "title-link", "data-act": "view" }, c.title)),
        c.excerpt ? el("p", { class: "excerpt", text: c.excerpt }) : null,
        el("div", { class: "card-foot" }, c.status ? el("span", { class: "status " + c.status, text: statusLabel(c.status) }) : null, scoreText(c) ? el("span", { class: "score", title: "Saved score", text: scoreText(c) }) : null),
        el("div", { class: "card-actions" },
          src ? el("a", { class: "act", href: src, target: "_blank", rel: "noopener noreferrer", "data-act": "source", "aria-label": "Open original source (" + prettyUrl(src) + ") in a new tab" }, "Open source ↗") : null,
          el("button", { type: "button", class: "act", "data-act": "brief", "aria-label": "Prepare brief for: " + c.title, onclick: (e) => { e.stopPropagation(); openHandoff(c); } }, "Prepare brief"),
          el("button", { type: "button", class: "act act-icon", "data-act": "share", "aria-label": "Share idea", title: "Share", onclick: (e) => { e.stopPropagation(); openShare(c); } }, shareIcon()))));
  }
  const INTERACTIVE = "a[href],button,input,select,textarea,summary,label,video,audio,[contenteditable],[role=button],[role=link],[tabindex]:not([tabindex='-1'])";
  function tileClick(e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const t = e.target instanceof Element ? e.target : e.target.parentElement; if (!t) return;
    const card = t.closest("article.card"); if (!card || !card.dataset.id) return;
    const hit = t.closest(INTERACTIVE);
    if (hit && card.contains(hit) && !hit.matches("a.cover")) return;
    const sel = window.getSelection && window.getSelection();
    if (sel && !sel.isCollapsed && String(sel).trim() && card.contains(sel.anchorNode)) return;
    if (!state.byId.has(card.dataset.id)) return;
    e.preventDefault(); go(card.dataset.id);
  }
  $("#grid").addEventListener("click", tileClick);

  const LIST_KEY = "ideas.listState";
  const inDetail = () => !$("#detail").hidden;
  function saveListState() {
    const s = { scroll: window.scrollY, cat: state.cat, scope: state.scope, more: !$("#more-row").hidden, sort: $("#sort").value };
    for (const f of FILTERS) s[f] = $(f).value;
    state.listScroll = s.scroll;
    try { sessionStorage.setItem(LIST_KEY, JSON.stringify(s)); } catch {}
  }
  function restoreListState() {
    let s; try { s = JSON.parse(sessionStorage.getItem(LIST_KEY) || "null"); } catch { s = null; }
    if (!s) return;
    for (const f of FILTERS) if (typeof s[f] === "string") $(f).value = s[f];
    if (typeof s.sort === "string" && [...$("#sort").options].some((o) => o.value === s.sort)) $("#sort").value = s.sort;
    if (["current", "legacy", "all"].includes(s.scope)) { state.scope = s.scope; document.querySelectorAll("#scope button").forEach((b) => b.classList.toggle("on", b.dataset.v === s.scope)); }
    state.cat = typeof s.cat === "string" ? s.cat : "";
    if (s.more) { $("#more-row").hidden = false; $("#more").setAttribute("aria-expanded", "true"); }
    state.listScroll = +s.scroll || 0;
  }
  function route() {
    const m = location.hash.match(/card=([0-9a-f]{12})/), first = !state.routed; state.routed = true;
    if (m && state.byId.has(m[1])) {
      if (!inDetail() && !first) saveListState();
      state.sel = m[1]; state.tab = "overview"; renderDetail();
      $("#list-view").hidden = true; $("#detail").hidden = false;
      document.title = state.byId.get(m[1]).title + " · Ideas";
      window.scrollTo(0, 0); $("#back")?.focus({ preventScroll: true }); requestAnimationFrame(layoutCheck);
    } else if (inDetail()) {
      $("#detail").hidden = true; $("#detail").replaceChildren(); $("#list-view").hidden = false; document.title = "Ideas";
      const y = state.listScroll || 0, sel = state.sel;
      window.scrollTo(0, y); requestAnimationFrame(() => { window.scrollTo(0, y); layoutCheck(); });
      const n = document.querySelector(`.card[data-id="${sel}"] .title-link`); if (n) n.focus({ preventScroll: true });
    } else if (first && state.listScroll) { const y = state.listScroll; requestAnimationFrame(() => window.scrollTo(0, y)); }
  }
  function go(id, how) {
    const depth = inDetail() ? (history.state && history.state.ideasDepth) || 0 : 0;
    if (how === "replace") history.replaceState({ ideasDepth: depth }, "", "#card=" + id);
    else history.pushState({ ideasDepth: depth + 1 }, "", "#card=" + id);
    route();
  }
  function backToIdeas() {
    const d = (history.state && history.state.ideasDepth) || 0;
    if (d > 0) history.go(-d);
    else { history.replaceState(null, "", location.pathname + location.search); route(); }
  }
  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target.closest('a[href^="#card="]'); if (!a) return;
    const id = a.getAttribute("href").slice(6); if (!state.byId.has(id)) return;
    e.preventDefault(); if (a.closest("dialog[open]")) a.closest("dialog[open]").close();
    go(id);
  });
  const navList = () => (state.list.some((c) => c.id === state.sel) ? state.list : inScope());
  function step(dir) {
    const L = navList(), i = L.findIndex((c) => c.id === state.sel); if (i < 0 || L.length < 2) return;
    go(L[(i + dir + L.length) % L.length].id, "replace");
  }
  function section(title, ...kids) { return el("section", {}, el("h3", { text: title }), ...kids); }
  const STATUS_CHOICES = [["active", "Active"], ["exploring", "Exploring"], ["parked", "Parked"], ["maybe-later", "Maybe later"], ["kill", "Dropped"]];
  const statusLabel = (v) => (v === "new" ? "New" : (STATUS_CHOICES.find((x) => x[0] === v) || [v, titleCase(v)])[1]);
  function statusPicker(c) {
    const sel = el("select", { id: "d-status", "aria-label": "Status of this idea" },
      STATUS_CHOICES.map(([v, l]) => el("option", { value: v, text: l })));
    if (c.status && !STATUS_CHOICES.some((x) => x[0] === c.status)) sel.prepend(el("option", { value: c.status, text: titleCase(c.status) }));
    if (!c.status) sel.prepend(el("option", { value: "", text: "No status" }));
    sel.value = c.status || "";
    const msg = el("span", { class: "st-msg", role: "status", "aria-live": "polite" });
    const note = c.status_set && c.status_raw_file ? `File says: ${c.status_raw_file}` : (c.status_raw && c.status_raw !== c.status ? c.status_raw : "");
    if (note) msg.textContent = note;
    sel.addEventListener("change", async () => {
      const want = sel.value, was = c.status; if (!want || want === was) return;
      sel.disabled = true; msg.textContent = "Saving…";
      let st, res; try { [st, res] = await post("/api/status", { card_id: c.id, status: want }); } catch { st = 0; res = {}; }
      sel.disabled = false;
      if (st !== 200 || !res.ok) { sel.value = was || ""; msg.textContent = "Not saved: " + ((res && res.error) || "the dashboard didn't answer") + ". Try again."; return; }
      Object.assign(c, { status: res.status, status_raw: res.status_raw, status_set: res.status !== res.status_file ? new Date().toISOString() : null });
      msg.textContent = "Saved: " + statusLabel(res.status) + ".";
      facets(); render();
    });
    return el("span", { class: "st-pick" }, el("span", { class: "status " + (c.status || ""), "aria-hidden": "true" }), sel, msg);
  }
  function renderDetail() {
    const c = state.byId.get(state.sel); if (!c) return;
    markSeen(c);
    const cv = c.cover, src = srcHref(c), L = navList(), pos = L.findIndex((x) => x.id === c.id);
    const kv = [];
    if (c.date_raw || c.date) kv.push(el("span", { text: fmtDate(c.date) || c.date_raw }));
    if (c.scope === "current") kv.push(statusPicker(c));
    else if (c.status) kv.push(el("span", { class: "status " + c.status, text: c.status_raw || c.status }));
    if (scoreText(c)) kv.push(el("span", { text: "Saved score " + scoreText(c) + (c.score.low_confidence ? " · some ratings low-confidence" : "") }));
    if (c.scope === "legacy") kv.push(el("span", { class: "legacy-badge", text: "legacy copy" }));
    let fig;
    const lead = heroVideo(c);
    if (lead) {
      fig = el("figure", { class: "d-cover d-hero-video" }, el("video", { src: lead.url, controls: true, preload: "metadata", playsinline: true, poster: cv ? cv.url : null, class: cv && cv.height > cv.width ? "tall" : null }), expandBtn(lead), el("figcaption", { text: lead.name }));
    } else if (cv) {
      const cap = [cv.caption || "Cover from this card's saved files"];
      const su = cv.source_url && safeHref(cv.source_url);
      if (su) cap.push(" · ", ext(su, prettyUrl(su)));
      if (cv.inherited_from) cap.push(" (cover of the current card)");
      fig = el("figure", { class: "d-cover" }, el("button", { type: "button", class: "vw-open", ...viewItem("image", cv.url, cv.caption || "Cover image"), "aria-label": "View larger: " + (cv.caption || "cover image") }, el("img", { src: cv.url, class: cv.height > cv.width ? "tall" : null, alt: cv.caption || "Cover image" })), el("figcaption", {}, cap));
    } else fig = el("figure", { class: "d-cover" }, textLed(c, true), el("figcaption", { text: (c.no_cover && c.no_cover.reason) || "No source image" }));
    const body = el("div", { class: "d-content" });
    if (state.tab === "raw") body.append(el("pre", { class: "raw", text: c.raw }), el("p", {}, el("a", { href: "/api/raw/" + c.id, target: "_blank", rel: "noopener" }, "Open exact file bytes")));
    else buildOverview(c, body);
    $("#detail").replaceChildren(
      el("nav", { class: "d-top", "aria-label": "Idea navigation" },
        el("button", { type: "button", id: "back", class: "ghost small", onclick: backToIdeas }, "← Back to ideas"),
        el("div", { class: "nav" },
          pos >= 0 ? el("span", { class: "muted small", text: `${pos + 1} of ${L.length}` }) : null,
          el("button", { type: "button", class: "ghost small", "aria-label": "Previous idea", onclick: () => step(-1) }, "← Prev"),
          el("button", { type: "button", class: "ghost small", "aria-label": "Next idea", onclick: () => step(1) }, "Next →"))),
      el("header", { class: "d-hero-row" + (lead ? " video-hero" : "") },
        el("div", { class: "d-head" }, el("div", { class: "kicker", text: titleCase(c.category || "") }), el("h2", { id: "d-title", text: c.title }), el("div", { class: "meta" }, kv),
          c.tags.length ? el("div", { class: "tags" }, c.tags.map((t) => el("span", { class: "tag", text: t }))) : null,
          el("div", { class: "d-actions" },
            src ? el("a", { class: "btn", href: src, target: "_blank", rel: "noopener noreferrer", "data-act": "source" }, "Open source ↗") : null,
            el("button", { type: "button", class: "btn", "data-act": "brief", onclick: () => openHandoff(c) }, "Prepare brief"),
            shareBtn(c, false))),
        fig),
      el("div", { class: "tabs", role: "tablist" },
        el("button", { type: "button", role: "tab", class: state.tab === "overview" ? "on" : "", "aria-selected": state.tab === "overview", onclick: () => { state.tab = "overview"; renderDetail(); } }, "Overview"),
        el("button", { type: "button", role: "tab", class: state.tab === "raw" ? "on" : "", "aria-selected": state.tab === "raw", onclick: () => { state.tab = "raw"; renderDetail(); } }, "Raw markdown")),
      body);
  }
  const SKIP = /^(related cards|supporting files|original card|original|source url)/i;
  const samePath = (a, b) => !!a && !!b && a.replace(/\/+$/, "") === b.replace(/\/+$/, "");
  const coverVideo = (c) => (c.cover && c.cover.kind === "video-frame" ? c.assets.find((a) => a.kind === "video" && samePath(a.abs, c.cover.source_path)) : null) || null;
  const heroVideo = (c) => coverVideo(c) || c.assets.filter((a) => a.kind === "video").sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))[0] || null;
  const expandBtn = (a) => el("button", { type: "button", class: "vw-expand", ...viewItem("video", a.url, a.name, a.url + "?download=1"), "aria-label": "Play larger: " + a.name, title: "Play larger" }, "⤢");
  function buildOverview(c, body) {
    const lead = heroVideo(c), cimg = c.cover && c.cover.kind === "saved-image" ? c.cover.source_path : null;
    const imgs = c.assets.filter((a) => a.kind === "image" && !samePath(a.abs, cimg)), vids = c.assets.filter((a) => a.kind === "video" && a !== lead), other = c.assets.filter((a) => !["image", "video"].includes(a.kind));
    if (imgs.length || vids.length) body.append(el("section", { class: "d-media", "aria-label": "Saved media" }, el("div", { class: "gallery" },
      vids.map((a) => el("figure", {}, el("video", { src: a.url, controls: true, preload: "metadata", playsinline: true }), expandBtn(a), el("figcaption", { text: a.name }))),
      imgs.map((a) => el("figure", {}, el("button", { type: "button", class: "vw-open", ...viewItem("image", a.url, a.name, a.url + "?download=1"), "aria-label": "View larger: " + a.name }, el("img", { src: a.url, alt: a.name, loading: "lazy" })), el("figcaption", { text: a.name }))))));
    if (c.translation_needed) body.append(el("p", { class: "muted small untranslated", text: `Translation needed: ${c.translation_needed} passage${c.translation_needed > 1 ? "s" : ""} not yet in English ${c.translation_needed > 1 ? "are" : "is"} marked [translation needed]. The original is in Raw markdown.` }));
    if (c.display_edits && c.display_edits.state === "stale") body.append(el("p", { class: "muted small untranslated", text: "This card changed after its wording was reviewed, so the reviewed wording is not applied." }));
    for (const s of c.sections) {
      const h = s.heading || "";
      if (c.score && h === c.score.heading) continue;
      if (SKIP.test(h)) continue;
      body.append(h ? section(h, renderMd(s.body, c)) : el("section", {}, renderMd(s.body, c)));
    }
    if (c.score) {
      const g = el("div", { class: "score-grid" });
      for (const x of c.score.components) g.append(el("div", { class: "k", text: `${x.name} ${x.value}${x.annotation ? " (" + x.annotation + ")" : ""}` }), el("div", { text: x.reason }));
      body.append(section(c.score.heading, g));
    }
    if (c.source_urls.length || c.urls.length) body.append(section("Sources", el("ul", { class: "md" }, (c.source_urls.length ? c.source_urls : c.urls.slice(0, 8)).map((u) => { const h = safeHref(u); return el("li", {}, h ? ext(h, prettyUrl(h)) : u); }))));
    if (other.length) body.append(section(`Files (${other.length})`, el("ul", { class: "files" }, other.map((a) => el("li", {},
      el("span", {}, el("a", { href: a.url, target: "_blank", rel: "noopener" }, a.name), a.linked ? el("span", { class: "muted small", text: " · linked folder" }) : null),
      el("span", { class: "muted small" }, `${Math.max(1, Math.round(a.size / 1024))} KB · `, el("a", { href: a.url + "?download=1" }, "Download")))))));
    const rel = c.related.filter((r) => r.target_id && state.byId.has(r.target_id));
    const relOther = c.related.filter((r) => !r.target_id);
    if (rel.length || relOther.length) body.append(section("Related ideas", rel.length ? el("div", { class: "related" }, rel.map((r) => { const t = state.byId.get(r.target_id); return el("a", { href: "#card=" + t.id }, coverEl(t), el("span", { text: t.title })); })) : null,
      relOther.length ? el("details", {}, el("summary", { text: `${relOther.length} other reference${relOther.length > 1 ? "s" : ""}` }), el("ul", { class: "md" }, relOther.map((r) => el("li", { class: "path", text: r.text })))) : null));
    const leg = [...(c.legacy_links || []).map((l) => el("li", {}, el("a", { href: "#card=" + l.id }, l.rel))), ...(c.duplicate_of || []).filter((t) => state.byId.has(t)).map((t) => el("li", {}, "Current card: ", el("a", { href: "#card=" + t }, state.byId.get(t).title)))];
    body.append(el("section", {}, el("details", {}, el("summary", { text: "File details" + (leg.length ? " and older versions" : "") }),
      el("p", { class: "path", text: c.abs }), c.scope === "legacy" ? el("p", { class: "muted small", text: c.legacy_reason || "" }) : null, leg.length ? el("ul", { class: "md" }, leg) : null,
      c.cover && c.cover.source_path ? el("p", { class: "muted small" }, "Cover source: ", el("span", { class: "path", text: c.cover.source_path })) : null)));
  }
  document.addEventListener("keydown", (e) => {
    if (!inDetail() || document.querySelector("dialog[open]") || (e.target.matches && e.target.matches("input,textarea,select,video"))) return;
    if (e.key === "ArrowRight") step(1); else if (e.key === "ArrowLeft") step(-1); else if (e.key === "Escape") backToIdeas();
  });

  const LAYOUT_CHECK = new URLSearchParams(location.search).has("layoutcheck");
  function layoutCheck() {
    if (!LAYOUT_CHECK) return;
    const vw = document.documentElement.clientWidth, sw = document.documentElement.scrollWidth, bad = [];
    for (const n of document.querySelectorAll("#list-view *, #detail *")) {
      const r = n.getBoundingClientRect(); if (!r.width || !r.height) continue;
      if (r.right > vw + 1 || r.left < -1) bad.push(n.tagName.toLowerCase() + (n.className && typeof n.className === "string" ? "." + n.className.split(" ")[0] : "") + ` (${Math.round(r.left)} to ${Math.round(r.right)})`);
    }
    let b = $("#layoutcheck"); if (!b) { b = el("div", { id: "layoutcheck", class: "layoutcheck", role: "status" }); document.body.prepend(b); }
    b.className = "layoutcheck " + (bad.length || sw > vw ? "bad" : "good");
    b.textContent = `Layout check: viewport ${vw}px · page ${sw}px · ${bad.length} element(s) past the edge` + (bad.length ? ": " + bad.slice(0, 4).join(", ") : " ✓");
  }
  window.addEventListener("resize", () => requestAnimationFrame(layoutCheck));

  function renderRecon() {
    const cnt = state.data.counts, t = el("table", {}, el("tr", {}, ["File", "Classification", "Linked card", "Why"].map((h) => el("th", { text: h }))));
    for (const x of state.data.reconciliation) {
      const tg = (x.targets || []).map((id) => state.byId.get(id)).filter(Boolean);
      t.append(el("tr", {}, el("td", {}, x.card_id && state.byId.has(x.card_id) ? el("a", { href: "#card=" + x.card_id }, x.rel) : x.rel), el("td", { text: x.class }),
        el("td", {}, tg.map((c) => el("div", {}, el("a", { href: "#card=" + c.id }, c.title)))), el("td", { text: x.reason || "" })));
    }
    $("#recon").replaceChildren(el("p", { class: "muted small", text: `${cnt.files_considered} files checked · ${cnt.current_cards} current cards · ${cnt.legacy_idea_records} legacy copies · ${cnt.current_with_cover} cards with covers. Helper notes and attachments are not counted as ideas.` }), t);
  }
  function setScope(v) { state.scope = v; state.cat = ""; document.querySelectorAll("#scope button").forEach((b) => b.classList.toggle("on", b.dataset.v === v)); facets(); render(); }
  $("#scope").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setScope(b.dataset.v); });
  $("#open-library").addEventListener("click", () => openModal($("#library"), "#open-library"));
  $("#library [data-close]").addEventListener("click", () => $("#library").close());
  $("#refresh").addEventListener("click", load);

  let hoCard = null;
  const ownerOf = () => (state.data && state.data.owner) || { display_name: "the owner", short_name: "Owner", possessive: "the owner's" };
  const defaultAvoid = () => {
    const o = ownerOf();
    return ["Treat the idea card and its attachments as read-only: do not edit, move, rename, or delete them.", "Do not rescore the idea or change its status.", `Ask ${o.short_name} before spending money, deleting anything, sending external messages, posting publicly, or going live.`, `Do not copy private card content to public repos, cloud pages, or third-party services without ${o.possessive} explicit yes.`];
  };
  const defaultDone = () => {
    const o = ownerOf();
    return `Report back to ${o.short_name} with what you did, evidence (file paths or links), and open questions. Stop when the requested task is complete.`;
  };
  const sendingOn = () => state.data.handoff.sending_enabled && state.data.handoff.connection.configured;
  function fillBots() {
    const q = norm($("#ho-bot-search").value), s = $("#ho-bot"), keep = s.value;
    s.replaceChildren(); for (const b of state.data.bots) if (!q || norm(b.name + " " + b.role).includes(q)) s.append(el("option", { value: b.id, title: b.role }, b.name));
    if ([...s.options].some((o) => o.value === keep)) s.value = keep; if (s.value !== keep && state.brief) resetBrief();
  }
  function openHandoff(c) {
    hoCard = c; $("#ho-idea").textContent = c.title; $("#ho-bot-search").value = ""; fillBots();
    $("#ho-task").value = ""; $("#ho-avoid").value = defaultAvoid().join("\n"); $("#ho-done").value = defaultDone(); $("#ho-err").textContent = "";
    $("#ho-conn").textContent = sendingOn() ? "Queuing is available. The brief is queued only after you confirm." : "Sending is turned off. You can preview the brief and copy or download it. Nothing is sent from here.";
    $("#ho-send").hidden = !sendingOn(); resetBrief(); openModal($("#handoff"), `#detail:not([hidden]) [data-act=brief], .card[data-id="${c.id}"] [data-act=brief]`);
  }
  function resetBrief() { state.brief = null; $("#ho-brief").hidden = true; $("#ho-confirm-wrap").hidden = true; $("#ho-confirm").checked = false; $("#ho-req").textContent = ""; ["#ho-copy", "#ho-download", "#ho-send"].forEach((s) => ($(s).disabled = true)); $("#ho-status").textContent = "Not sent"; }
  $("#ho-bot-search").addEventListener("input", fillBots);
  ["#ho-bot", "#ho-task", "#ho-avoid", "#ho-done"].forEach((s) => $(s).addEventListener("input", resetBrief));
  const payload = () => ({ card_id: hoCard.id, recipient_id: $("#ho-bot").value, task: $("#ho-task").value, avoid: $("#ho-avoid").value.split("\n").map((x) => x.trim()).filter(Boolean), done_when: $("#ho-done").value });
  async function post(url, body, again) {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", "X-Ideas-Token": state.data.handoff.token }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (r.status === 403 && j.error === "bad token" && !again) {
      try { const d = await (await fetch("/api/index", { cache: "no-store" })).json(); if (d && d.handoff && d.handoff.token) { state.data.handoff.token = d.handoff.token; return post(url, body, true); } } catch {}
    }
    return [r.status, j];
  }
  $("#ho-preview").addEventListener("click", async () => {
    const p = payload(), miss = []; if (!p.recipient_id) miss.push("recipient"); if (!p.task.trim()) miss.push("task");
    if (miss.length) { $("#ho-err").textContent = "Choose a " + miss.join(" and a "); return; }
    $("#ho-err").textContent = ""; const [st, res] = await post("/api/brief", p);
    if (st !== 200) { $("#ho-err").textContent = res.error || "Could not build the brief"; return; }
    state.brief = res; $("#ho-brief").textContent = res.brief; $("#ho-brief").hidden = false; $("#ho-copy").disabled = false; $("#ho-download").disabled = false;
    $("#ho-status").textContent = "Prepared · not sent";
    if (sendingOn()) { $("#ho-confirm-text").textContent = `I reviewed this exact brief and want it handed to ${state.data.bots.find((b) => b.id === p.recipient_id).name}.`; $("#ho-confirm-wrap").hidden = false; $("#ho-req").textContent = "Request " + res.request_id; }
  });
  $("#ho-confirm").addEventListener("change", () => { $("#ho-send").disabled = !($("#ho-confirm").checked && state.brief && sendingOn()); });
  $("#ho-copy").addEventListener("click", async () => { try { await navigator.clipboard.writeText(state.brief.brief); $("#ho-status").textContent = "Copied · not sent"; } catch { const r = document.createRange(); r.selectNodeContents($("#ho-brief")); getSelection().removeAllRanges(); getSelection().addRange(r); $("#ho-status").textContent = "Selected, press ⌘C · not sent"; } });
  $("#ho-download").addEventListener("click", () => { const a = el("a", { href: URL.createObjectURL(new Blob([state.brief.brief], { type: "text/markdown;charset=utf-8" })), download: `handoff-brief-NOT-SENT-${hoCard.slug || hoCard.id}.md` }); document.body.append(a); a.click(); a.remove(); $("#ho-status").textContent = "Downloaded · not sent"; });
  let inflight = false;
  $("#ho-send").addEventListener("click", async () => {
    if (inflight || !sendingOn() || !$("#ho-confirm").checked || !state.brief) return; inflight = true; $("#ho-send").disabled = true;
    try { const [st, res] = await post("/api/handoff", { ...payload(), confirm: true, brief_sha256: state.brief.sha256, request_id: state.brief.request_id }); $("#ho-status").textContent = st === 200 ? (res.state === "sent" ? "Sent" : "Queued · not sent yet") : "Not sent: " + (res.message || res.error || st); }
    finally { inflight = false; }
  });
  $("#ho-close").addEventListener("click", () => $("#handoff").close());

  const SHARE_TOGGLES = ["cover", "summary", "source", "category", "date", "status", "tags", "score"];
  const SHARE_DEFAULTS = { cover: true, summary: true, source: true, category: true, date: false, status: false, tags: false, score: false };
  let shCard = null, shSeq = 0, shTimer = null;
  state.share = null;
  function shareOptions() {
    const o = {}; for (const k of SHARE_TOGGLES) o[k] = $(`#share [data-opt="${k}"]`).checked;
    o.summary_text = $("#sh-summary").value;
    if (shCard && $("#sh-media").dataset.for === shCard.id) o.media = [...document.querySelectorAll("#sh-media input:checked")].map((x) => x.value);
    if (shCard && $("#sh-notes").dataset.for === shCard.id) o.notes = [...document.querySelectorAll("#sh-notes input:checked")].map((x) => Number(x.value)).sort((a, b) => a - b);
    return o;
  }
  const SH_BTNS = ["#sh-go"];
  function shareBusy(msg) { state.share = null; SH_BTNS.forEach((x) => ($(x).disabled = true)); $("#sh-status").textContent = msg; linkReady(); }
  const kb = (n) => `${Math.max(1, Math.round(n / 1024))} KB`;
  function openShare(c) {
    shCard = { id: c.id, title: c.title, excerpt: c.excerpt || "" };
    $("#sh-idea").textContent = c.title;
    for (const k of SHARE_TOGGLES) $(`#share [data-opt="${k}"]`).checked = SHARE_DEFAULTS[k];
    $("#sh-summary").value = shCard.excerpt; $("#sh-summary").disabled = false;
    $("#sh-notes").replaceChildren(el("p", { class: "muted small", text: "Loading…" })); $("#sh-notes").dataset.for = "";
    showFrame(null); $("#sh-cardsize").textContent = "";
    $("#sh-media").replaceChildren(el("p", { class: "muted small", text: "Loading…" })); $("#sh-media").dataset.for = "";
    openModal($("#share"), `#detail:not([hidden]) [data-act=share], .card[data-id="${c.id}"] [data-act=share]`); previewShare(true);
  }
  function showFrame(res) {
    const old = $("#sh-frame"), f = old.cloneNode(false);
    f.removeAttribute("src"); f.removeAttribute("srcdoc");
    if (res) { if (res.preview_url) f.src = res.preview_url; else f.srcdoc = res.html; }
    old.replaceWith(f);
  }
  function previewShare(now) {
    clearTimeout(shTimer); shareBusy("Updating card…");
    $("#sh-summary").disabled = !$('#share [data-opt="summary"]').checked;
    shTimer = setTimeout(runShare, now ? 0 : 250);
  }
  async function runShare() {
    if (!shCard) return; const seq = ++shSeq, opts = shareOptions();
    let st, res; try { [st, res] = await post("/api/share", { card_id: shCard.id, options: opts }); } catch { st = 0; res = {}; }
    if (seq !== shSeq || !$("#share").open) return;
    if (st !== 200 || typeof res.html !== "string") { shareBusy(res.error || "Could not build the card"); return; }
    if ($("#sh-notes").dataset.for !== shCard.id) {
      const n = res.offered_notes || [];
      $("#sh-notes").replaceChildren(...(n.length ? n.map((x) => el("label", { class: "chk" }, el("input", { type: "checkbox", value: String(x.index), checked: !!x.default }), el("span", { text: x.heading }))) : [el("p", { class: "muted small", text: "This idea has no extra note sections." })]));
      $("#sh-notes").dataset.for = shCard.id;
    }
    if ($("#sh-media").dataset.for !== shCard.id) {
      const m = res.offered_media || [];
      $("#sh-media").replaceChildren(...(m.length ? m.map((x) => el("label", { class: "chk" }, el("input", { type: "checkbox", value: x.id, checked: !!x.default }), el("span", { text: `${x.label} · ${kb(x.size)}` }))) : [el("p", { class: "muted small", text: "No videos or images saved with this idea." })]));
      $("#sh-media").dataset.for = shCard.id;
    }
    $('#share [data-opt="cover"]').closest("label").querySelector(".hint").textContent = res.has_cover ? "" : " (no image saved: a text header is used)";
    $('#share [data-opt="source"]').disabled = !res.has_source; $('#share [data-opt="source"]').closest("label").querySelector(".hint").textContent = res.has_source ? "" : " (no public link)";
    const blob = new Blob([res.html], { type: "text/html;charset=utf-8" });
    const full = shareOptions(); if (JSON.stringify(full) !== JSON.stringify(opts) && !("notes" in opts || "media" in opts)) Object.assign(opts, full);
    const prev = shLastLink && shLastLink.key === JSON.stringify(opts) ? shLastLink : null;
    const saved = (res.links || []).find((x) => x.current && linkOk(x.url) && /^[a-z2-7]{26}$/.test(x.id || ""));
    const again = prev ? { url: prev.url, id: prev.id, title: prev.title, reused: true } : saved ? { url: saved.url, id: saved.id, title: saved.title, reused: true } : null;
    state.share = { ...res, blob, opts, link: again, links: (res.links || []).filter((x) => linkOk(x.url)), link_status: res.link || null };
    showFrame(res);
    const mb = blob.size / 1048576;
    $("#sh-cardsize").textContent = `Card file ${res.filename} · ${mb >= 1 ? mb.toFixed(1) + " MB" : kb(blob.size)}`;
    $("#sh-go").disabled = false; linkReady();
    if ($("#sh-status").textContent === "Updating card…") $("#sh-status").textContent = "";
  }
  let shPublishing = false, shLastLink = null, shLinkDone = 0, shPubSeq = 0, shSharing = false;
  const linkOk = (u) => typeof u === "string" && /^https:\/\/[^\s"<>]+$/.test(u);
  const hasSheet = () => !!(window.isSecureContext && navigator.share);
  const SHARE_FILE_MAX = 50 * 1048576;
  const cardFile = (s) => new File([s.blob], s.filename, { type: "text/html" });
  async function shareNative(s) {
    shSharing = true; linkReady(); $("#sh-status").textContent = "Opening the share menu…";
    let st, res; try { [st, res] = await post("/api/share/native", { card_id: shCard.id, options: s.opts, confirm: true }); } catch { st = 0; res = {}; }
    $("#sh-status").textContent = st === 200 && res.opened
      ? `Share menu opened for ${res.filename} (${(res.bytes / 1048576).toFixed(1)} MB). Pick Messages, Mail or AirDrop, then press Send there. The file is kept on this Mac for 7 days so it can finish sending.`
      : ((res && res.error) || "Couldn't open the share menu.") + " Nothing was shared.";
    setTimeout(() => { shSharing = false; linkReady(); }, 1500);
  }
  function shareFile(e) {
    const s = state.share; if (!s || shSharing || shPublishing || (e && e.detail > 1)) return;
    if (s.native_share) { shareNative(s); return; }
    if (!(window.isSecureContext && navigator.share && navigator.canShare)) { $("#sh-status").textContent = "This browser has no share sheet for files, so nothing was shared. Save card file keeps it on this computer to attach yourself."; return; }
    const f = cardFile(s);
    if (f.size > SHARE_FILE_MAX) { $("#sh-status").textContent = `This card file is ${(f.size / 1048576).toFixed(1)} MB; the share sheet takes up to 50 MB. Untick a video, or use Save card file. Nothing was shared.`; return; }
    let ok = false; try { ok = navigator.canShare({ files: [f] }); } catch { ok = false; }
    if (!ok) { $("#sh-status").textContent = "This browser won't put this card file in its share sheet, so nothing was shared. Save card file keeps it on this computer to attach yourself."; return; }
    shSharing = true; linkReady(); $("#sh-status").textContent = "Share sheet open…";
    let p; try { p = navigator.share({ files: [f], title: shCard ? shCard.title : "" }); } catch (err) { p = Promise.reject(err); }
    Promise.resolve(p).then(() => { $("#sh-status").textContent = `Card file handed to the app you picked (${s.filename}). Check it there and press Send yourself.`; })
      .catch((err) => { const n = (err && err.name) || "Error"; $("#sh-status").textContent = n === "AbortError" ? "Cancelled. Nothing was shared." : n === "InvalidStateError" ? "A share sheet is already open." : `Not shared: the share sheet refused the card file (${n}). Save card file keeps it on this computer to attach yourself.`; })
      .finally(() => { shSharing = false; linkReady(); });
  }
  function linkReady() {
    const s = state.share, lk = s && s.link, st = s && s.link_status, can = !!(s && st && st.available);
    $("#sh-pub").textContent = shPublishing ? "Uploading…" : "Share";
    $("#sh-pub").disabled = shPublishing || !s || shSharing;
    $("#sh-link").disabled = shPublishing || !can;
    $("#sh-linkrow").hidden = !lk; $("#sh-url").value = lk ? lk.url : "";
    $("#sh-native").hidden = !hasSheet();
    for (const id of ["#sh-native", "#sh-x", "#sh-li", "#sh-del"]) $(id).disabled = !lk || shSharing || shPublishing;
    let note = "";
    if (!s) note = "";
    else if (!can) note = `Share sends this card as ONE file (${s.filename}) with everything ticked inside it, video first, through your device's share sheet. You pick the app and press Send there; the person opens the file in a browser, no login. Copy link needs a sharing service, and none is set up.`;
    else if (lk) note = (lk.reused ? "Same selection as before, so this is that same link. " : "") + "Anyone with this link can open what you ticked, with no login. How the preview looks is up to the app it's sent in.";
    else if (shLastLink && shLastLink.key !== JSON.stringify(s.opts)) note = "Your ticks changed: Share makes a NEW link with only what's ticked now. The earlier link still shows what it showed until you delete it.";
    else note = `Share uploads a copy of ONLY what's ticked to the sharing service (${st.service}) and makes a link. Anyone who has the link can open it; there's no login. Location, camera and time details are removed from photos and videos first.`;
    $("#sh-link-note").textContent = note;
    renderHistory();
  }
  function renderHistory() {
    const s = state.share, ls = (s && s.links) || [];
    $("#sh-hist").hidden = !ls.length;
    $("#sh-hist-sum").textContent = `Links you made for this idea (${ls.length})`;
    $("#sh-hist-list").replaceChildren(...ls.map((x) => {
      const when = x.created ? new Date(x.created).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
      const del = el("button", { type: "button", class: "ghost", text: "Delete", "data-link": x.id });
      del.disabled = shPublishing;
      del.addEventListener("click", () => deleteLink(x.id));
      const cp = el("button", { type: "button", class: "ghost", text: "Copy" });
      cp.addEventListener("click", async () => { try { await navigator.clipboard.writeText(x.url); $("#sh-status").textContent = "Link copied."; } catch { $("#sh-status").textContent = "Couldn't copy; select the link and press ⌘C / Ctrl+C."; } });
      const a = el("a", { href: x.url, target: "_blank", rel: "noopener noreferrer", text: x.url });
      return el("li", {}, el("span", { class: "when small", text: when + (x.current ? " · these ticks" : "") }), a, cp, del);
    }));
  }
  async function makeLink() {
    const s = state.share; if (!s || shPublishing || !s.link_status || !s.link_status.available) return null;
    if (s.link) return s.link;
    const seq = ++shPubSeq; shPublishing = true; linkReady(); $("#sh-status").textContent = "Uploading the ticked items… (videos can take a while)";
    let st, res; try { [st, res] = await post("/api/share/publish", { card_id: shCard.id, options: s.opts, confirm: true }); } catch { st = 0; res = {}; }
    shPublishing = false;
    if (seq !== shPubSeq) { linkReady(); return null; }
    if (st !== 200 || !res || !res.published || !linkOk(res.url)) { $("#sh-status").textContent = ((res && res.error) || "No link was made.") + " Nothing was shared. Press Share to try again."; linkReady(); return null; }
    shLastLink = { key: JSON.stringify(s.opts), url: res.url, id: res.id, title: res.title };
    if (state.share !== s) { $("#sh-status").textContent = "Your ticks changed while the link was being made, so it isn't offered. Press Share again for the current ticks."; linkReady(); return null; }
    s.link = { url: res.url, id: res.id, title: res.title, reused: !!res.reused };
    s.links = [{ id: res.id, url: res.url, title: res.title, created: new Date().toISOString(), current: true }].concat((s.links || []).filter((x) => x.id !== res.id).map((x) => ({ ...x, current: false })));
    $("#sh-status").textContent = (res.reused ? "Link ready (same as before)." : "Link ready.") + (res.has_image ? "" : " No cover was ticked, so previews show the title and text only.");
    linkReady();
    return s.link;
  }
  function sheetLink(e) {
    const s = state.share; if (!s || !s.link || shSharing || (e && e.detail > 1) || Date.now() - shLinkDone < 800) return;
    if (!hasSheet()) { $("#sh-status").textContent = "This browser has no share sheet. Use Copy link."; return; }
    shSharing = true; linkReady(); $("#sh-status").textContent = "Share sheet open…";
    let p; try { p = navigator.share({ url: s.link.url });  } catch (err) { p = Promise.reject(err); }
    Promise.resolve(p).then(() => { shLinkDone = Date.now(); $("#sh-status").textContent = "Link handed to the app you picked. Check it there before you send."; })
      .catch((err) => { const n = (err && err.name) || "Error"; $("#sh-status").textContent = n === "AbortError" ? "Cancelled. Nothing was shared." : n === "InvalidStateError" ? "A share sheet is already open." : `Not shared: the share sheet refused it (${n}). Copy link still works.`; })
      .finally(() => { shSharing = false; linkReady(); });
  }
  $("#sh-pub").addEventListener("click", (e) => {
    const s = state.share; if (!s || shPublishing) return;
    if (!(s.link_status && s.link_status.available)) { shareFile(e); return; }
    if (s.link) { if (hasSheet()) sheetLink(e); else { $("#sh-url").focus(); $("#sh-url").select(); $("#sh-status").textContent = "This browser has no share sheet: Copy link, or pick X or LinkedIn below."; } return; }
    makeLink().then((lk) => { if (lk) { $("#sh-status").textContent += hasSheet() ? " Press Share via… to pick where it goes." : " Copy it, or pick X or LinkedIn below."; ($(hasSheet() ? "#sh-native" : "#sh-url")).focus(); } });
  });
  $("#sh-native").addEventListener("click", (e) => sheetLink(e));
  $("#sh-link").addEventListener("click", async () => {
    const s = state.share; if (!s || shPublishing) return;
    const copied = (u) => { $("#sh-status").textContent = "Link copied."; };
    const manual = () => { const u = $("#sh-url"); if (!u.value) return; u.focus(); u.select(); $("#sh-status").textContent = "Selected: press ⌘C / Ctrl+C to copy."; };
    if (s.link) { try { await navigator.clipboard.writeText(s.link.url); copied(); } catch { manual(); } return; }
    let fill = null;
    const pending = new Promise((res) => { fill = res; });
    let item = null;
    try { if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) item = navigator.clipboard.write([new ClipboardItem({ "text/plain": pending.then((u) => (u ? new Blob([u], { type: "text/plain" }) : Promise.reject(new Error("no link")))) })]).then(() => true, () => false); } catch { item = null; }
    const lk = await makeLink();
    fill(lk ? lk.url : null);
    if (!lk) return;
    if (item) { if (await item) copied(); else if (state.share && state.share.link) $("#sh-status").textContent = "Link ready. Press Copy link to copy it."; return; }
    try { await navigator.clipboard.writeText(lk.url); copied(); } catch { manual(); }
  });
  function openIntent(u) { const w = window.open(u, "_blank", "noopener,noreferrer"); $("#sh-status").textContent = w === null ? "Your browser blocked the new tab." : "Draft opened in a new tab with this card's link. Nothing is posted until you post it there."; }
  $("#sh-x").addEventListener("click", () => { const s = state.share; if (s && s.link) openIntent("https://x.com/intent/post?" + new URLSearchParams({ text: s.link.title, url: s.link.url })); });
  $("#sh-li").addEventListener("click", () => { const s = state.share; if (s && s.link) openIntent("https://www.linkedin.com/sharing/share-offsite/?" + new URLSearchParams({ url: s.link.url })); });
  function saveBlob(blob, name) { const u = URL.createObjectURL(blob), a = el("a", { href: u, download: name }); document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(u), 10000); }
  $("#share").addEventListener("change", (e) => { if (e.target.matches("input[type=checkbox]")) previewShare(false); });
  $("#sh-summary").addEventListener("input", () => previewShare(false));
  $("#sh-summary-reset").addEventListener("click", () => { if (shCard) { $("#sh-summary").value = shCard.excerpt; previewShare(false); } });
  $("#sh-go").addEventListener("click", () => {
    const s = state.share; if (!s) return;
    saveBlob(s.blob, s.filename);
    $("#sh-status").textContent = `Downloaded ${s.filename}. Nothing was sent.`;
  });
  async function deleteLink(id) {
    const s = state.share; if (!s || shPublishing || !/^[a-z2-7]{26}$/.test(id || "")) return;
    if (!window.confirm("Delete this link? Anyone opening it will see that it was removed. This can't be undone.")) return;
    shPublishing = true; linkReady(); $("#sh-status").textContent = "Deleting the link…";
    let st, res; try { [st, res] = await post("/api/share/delete", { link_id: id, confirm: true }); } catch { st = 0; res = {}; }
    shPublishing = false;
    if (st === 200 && res.deleted) {
      if (shLastLink && shLastLink.id === id) shLastLink = null;
      if (state.share === s) { if (s.link && s.link.id === id) s.link = null; s.links = (s.links || []).filter((x) => x.id !== id); }
      $("#sh-status").textContent = "Link deleted. It now shows that it was removed.";
    } else $("#sh-status").textContent = (res && res.error) || "Couldn't delete the link. Try again.";
    linkReady();
  }
  $("#sh-del").addEventListener("click", () => { const s = state.share; if (s && s.link) deleteLink(s.link.id); });
  $("#sh-close").addEventListener("click", () => $("#share").close());
  $("#share").addEventListener("close", () => {
    shSeq++; clearTimeout(shTimer); shCard = null; state.share = null; showFrame(null);
  });


  function clearAll() { FILTERS.forEach((s) => ($(s).value = "")); $("#sort").value = "date-desc"; state.cat = ""; if (state.scope !== "current") setScope("current"); else { facets(); render(); } }
  FILTERS.concat("#sort").forEach((s) => $(s).addEventListener("input", render));
  $("#clear").addEventListener("click", clearAll);
  $("#more").addEventListener("click", () => { const r = $("#more-row"); r.hidden = !r.hidden; $("#more").setAttribute("aria-expanded", String(!r.hidden)); });
  $("#v-grid").addEventListener("click", () => { state.view = "grid"; localStorage.setItem("ideas.view", "grid"); render(); });
  $("#v-list").addEventListener("click", () => { state.view = "list"; localStorage.setItem("ideas.view", "list"); render(); });
  $("#home").addEventListener("click", (e) => { e.preventDefault(); clearAll(); window.scrollTo({ top: 0 }); });
  document.addEventListener("keydown", (e) => { if (e.key === "/" && !inDetail() && !(e.target.matches && e.target.matches("input,textarea,select")) && !document.querySelector("dialog[open]")) { e.preventDefault(); $("#q").focus(); } });
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";
  window.addEventListener("popstate", route);
  window.addEventListener("hashchange", route);
  window.addEventListener("pagehide", () => { if (!inDetail()) saveListState(); });
  load();
})();
