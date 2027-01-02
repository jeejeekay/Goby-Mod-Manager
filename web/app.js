"use strict";
const $ = id => document.getElementById(id);
const S = { mods: [], key: null, tab: "sprites", mod: null, assets: [], filter: "", size: 96, only: false, job: null, lines: [], jobOpen: false, rel: {}, sig: "" };

function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "class") e.className = v;
    else if (k in e && k !== "list") e[k] = v;
    else e.setAttribute(k, v);
  }
  for (const kid of kids.flat(3)) if (kid !== null && kid !== undefined && kid !== false) e.append(kid);
  return e;
}
let toastTimer;
function toast(text) {
  $("toast").textContent = text; $("toast").className = "on";
  clearTimeout(toastTimer); toastTimer = setTimeout(() => $("toast").className = "", Math.min(9000, 2500 + text.length * 40));
}
async function api(path, args, body) {
  const url = "/api/" + path + "?" + new URLSearchParams(args || {});
  let r;
  try {
    r = await fetch(url, body === undefined ? {} : { method: "POST", headers: { "X-Mod-Manager": "1" }, body: JSON.stringify(body) });
  } catch { throw new Error("The manager isn't running. Start it again with start.bat."); }
  const out = await r.json();
  if (!r.ok) throw new Error(out.error);
  return out;
}
const get = (path, args) => api(path, { mod: S.key, ...args });
const post = (path, body) => api(path, {}, { mod: S.key, ...body });
const act = fn => async ev => {
  const b = ev && ev.currentTarget;
  if (b && b.tagName === "BUTTON") b.disabled = true;
  try { await fn(ev); } catch (e) { toast(e.message); } finally { if (b && b.tagName === "BUTTON") b.disabled = false; }
};
const count = (n, one, many) => n + " " + (n === 1 ? one : many || one + "s");

function picture(id, hash, cls) {
  const box = h("div", { class: "pic " + (cls || "") });
  if (!id.endsWith(".png")) { box.append(h("span", { class: "kind" }, id.split(".").pop())); return box; }
  const img = h("img", { alt: "", loading: "lazy" });
  img.onload = () => { if (img.naturalHeight > img.naturalWidth && img.naturalHeight % img.naturalWidth === 0) img.className = "strip"; };
  img.src = "/api/picture?" + new URLSearchParams({ mod: S.key, id, hash: hash || "" });
  box.append(img);
  return box;
}

// ---- side ------------------------------------------------------------------------------------------------------
async function loadMods() {
  const r = await api("mods");
  S.mods = r.mods; S.data = r.data; S.keys = r.keys; S.stale = r.stale;
  drawSide();
}
function drawSide() {
  $("side").replaceChildren(h("div", { class: "title" }, "Mod manager"),
    ...S.mods.map(m => h("button", { class: "mod", "aria-current": String(m.key === S.key), onclick: act(() => pick(m.key)) },
      h("span", {}, m.name, m.found ? null : h("span", { class: "bad" }, " (folder not found)")),
      m.changes ? h("span", { class: "count", title: count(m.changes, "change") + ", not exported" }, m.changes) : null)),
    h("button", { class: "add", onclick: act(() => leave(null)) }, "Add a mod folder"),
    S.mods.length ? h("button", { class: "add", "aria-current": String(!S.key && S.page === "licenses"), onclick: act(() => leave("licenses")) }, "Licenses") : "");
}
/* To a page that isn't about one mod. */
async function leave(page) { S.key = null; S.mod = null; S.page = page; $("drawer").hidden = true; drawSide(); await draw(); }
async function pick(key, tab) {
  S.key = key; S.tab = tab || S.tab; S.filter = ""; S.only = false;
  localStorage.setItem("mod", key);
  S.mod = await get("mod");
  const now = S.mod.imported ? await get("assets") : { assets: [], lang: null };
  S.assets = now.assets; S.lang = now.lang; S.github = now.github; S.hub = null;
  S.rel = { steps: { update: true, version: false, export: true, build: true, commit: true, upload: false }, versions: null, tests: false, rebuild: false, ci: false, include_new: false, install: S.mod.profile.install_ticked !== false, get_new: false, message: "", number: "" };
  $("drawer").hidden = true;
  drawSide(); await draw();
}

// ---- pages -----------------------------------------------------------------------------------------------------
const TABS = { sprites: "Sprites", lang: "Languages", moves: "Moves", changes: "Changes", release: "Release", uploads: "Uploads", settings: "Settings" };
let drawing = 0;
async function draw() {
  const m = $("main"), mine = ++drawing;
  await L.saving;
  if (mine !== drawing) return;          // another tab was clicked meanwhile
  if (!S.key) {
    if (S.page !== "licenses") return m.replaceChildren(...addPage());
    m.dataset.tab = "";
    m.replaceChildren(h("h1", {}, "Licenses"), h("p", { class: "dim" }, "Asking Modrinth\u2026"));
    const page = await licensesPage();
    return mine === drawing ? m.replaceChildren(...page) : undefined;
  }
  const has = S.mod.recordings && S.mod.recordings.length;                      // moves only show up for mods that recorded some
  if (S.tab === "moves" && !has) S.tab = "sprites";
  const head = h("div", { class: "top" }, h("h1", {}, S.mod.profile.name),
    h("div", { class: "tabs", role: "tablist" }, Object.entries(TABS).filter(([k]) => k !== "moves" || has).map(([k, t]) =>
      h("button", { role: "tab", id: "tab-" + k, "aria-selected": String(S.tab === k), onclick: () => { S.tab = k; draw().catch(e => toast(e.message)); } },
        t + (k === "changes" && waiting() ? " (" + waiting() + ")" : "")))));
  const stale = S.stale ? h("div", { class: "note" }, "The manager was updated while running. Close its window and run start.bat again.") : null;
  // Show the click at once, and say so if the page takes a moment.
  m.querySelectorAll(".tabs button").forEach(b => b.setAttribute("aria-selected", String(b.id === "tab-" + S.tab)));
  const wait = m.dataset.tab === S.key + S.tab ? 0 : setTimeout(() => { if (mine === drawing) m.replaceChildren(head, h("p", { class: "dim" }, "Loading\u2026")); }, 150);
  let body;
  try { body = !S.mod.imported && ["sprites", "lang", "changes"].includes(S.tab) ? importPage()
    : await { sprites: spritesPage, lang: langPage, moves: movesPage, changes: changesPage, release: releasePage, uploads: uploadsPage, settings: settingsPage }[S.tab](); } finally { clearTimeout(wait); }
  if (mine !== drawing) return;
  m.dataset.tab = S.key + S.tab;
  m.replaceChildren(...[head, stale, ...[body].flat(3)].filter(Boolean));
}
const changed = () => S.assets.filter(a => a.change);

function addPage() {
  const path = h("input", { type: "text", placeholder: "Folder path", size: 60, "aria-label": "Folder path" });
  const add = act(async () => { const r = await post("add", { path: path.value }); await loadMods(); await pick(r.key, "sprites"); });
  return [h("h1", {}, "Add a mod folder"),
    h("p", {}, "Pick the folder that holds the mod: either one folder per Minecraft version (1.20.1, 1.21.1, ...) with a project per loader inside, or a single Gradle project. Versions, loaders and the mod id are worked out from it."),
    h("div", { class: "bar" }, path, h("button", { onclick: act(async () => { const r = await post("browse", {}); if (r.path) path.value = r.path; }) }, "Browse"),
      h("button", { class: "main", onclick: add }, "Add")),
    S.data ? h("p", { class: "dim" }, "Settings, art and history are kept in ", h("code", {}, S.data)) : null];
}
function importPage() {
  return [h("p", {}, "The manager keeps its own copy of this mod's art and texts. You edit that copy, and Export puts it into every version. Nothing in the mod's folders changes until you export."),
    h("button", { class: "main", onclick: act(async () => { await post("import", {}); openJob(); }) }, "Make the copy")];
}

function spritesPage() {
  const list = h("div");
  const fill = () => {
    const words = S.filter.toLowerCase().split(/\s+/).filter(Boolean), groups = new Map();
    for (const a of S.assets) {
      if (S.only && !a.change) continue;
      if (!words.every(w => a.id.toLowerCase().includes(w))) continue;
      const g = a.id.slice(0, a.id.lastIndexOf("/"));
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(a);
    }
    list.replaceChildren(...[...groups].flatMap(([g, as]) => [h("div", { class: "group" }, g + "  " + as.length), h("div", { class: "grid" }, as.map(tile))]));
    if (!groups.size) list.append(h("p", { class: "dim" }, S.only ? "Nothing has changed since the last export." : "No file matches."));
    list.style.setProperty("--size", S.size + "px");
  };
  fill();
  const n = waiting();
  return [h("div", { class: "bar" },
    h("input", { type: "search", placeholder: "Find", value: S.filter, "aria-label": "Find", oninput: e => { S.filter = e.target.value; fill(); } }),
    h("label", { class: "tick" }, h("input", { type: "checkbox", checked: S.only, onchange: e => { S.only = e.target.checked; fill(); } }), "Changed only"),
    h("label", { class: "tick" }, "Size", h("input", { type: "range", min: 64, max: 220, value: S.size, oninput: e => { S.size = +e.target.value; localStorage.setItem("size", S.size); list.style.setProperty("--size", S.size + "px"); } })),
    h("span", { class: "grow" }),
    h("button", { onclick: act(async () => { await post("import", {}); openJob(); }), title: "Looks for art that was added to the mod's folders" }, "Look for new art"),
    h("button", { class: n ? "main" : "", onclick: act(exportNow) }, n ? "Export " + count(n, "change") : "Export")), hubPanel(), list];
}

// ---- pull, compare, push ---------------------------------------------------------------------------------------
const HUB = { newer: "newer on GitHub", both: "changed on this PC and on GitHub", send: "waiting to be pushed", arrived: "new files from the last pull" };
const HUB_ABOUT = {
  newer: "Someone changed these on GitHub. The version on this PC is an older one from GitHub.",
  both: "The version on this PC and the one on GitHub were each changed, so look before choosing.",
  send: "The version on this PC replaces the one on GitHub when you press Push.",
  arrived: "These weren't on this PC before the last pull." };
/* A picture with where it comes from and when it was changed. */
const dated = s => { const d = new Date(s * 1000); return d.toLocaleString([], { month: "short", day: "numeric", ...(d.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }), hour: "numeric", minute: "2-digit" }); };
const version = (pic, from, date) => h("figure", {}, pic, h("figcaption", {}, h("strong", {}, from), date ? h("span", {}, "Modified", h("br"), dated(date)) : null));
const hubRows = kind => S.github.rows.filter(r => r.kind === kind);
function hubPanel() {
  const g = S.github, n = { newer: hubRows("newer").length, both: hubRows("both").length, send: hubRows("send").length, arrived: g.arrived.length }, ask = n.newer + n.both;
  if (S.hub && !n[S.hub]) S.hub = null;
  const run = body => act(async () => { await post("github", body); S.pulled = true; openJob(false); });
  const redo = body => act(async () => { await post("github", body); await refresh(true); });
  const push = h("button", { class: n.send && !ask ? "main" : "", disabled: !n.send || !!ask, title: ask ? "First choose which version to keep of the sprites that GitHub has another version of" : "Puts these sprites into every version and sends them. Code and texts stay out of it.",
    onclick: ev => run({ do: "push", message: S.pushText })(ev) }, n.send ? "Push " + count(n.send, "sprite") : "Push");
  const now = new Date(), today = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map(x => String(x).padStart(2, "0")).join("-");
  const state = !g.when ? "Pull to see how your sprites compare with the ones on GitHub." : (ask + n.send ? "Compared " : "The same as on GitHub, compared ") + g.when.replace(today + " ", "today at ");
  const none = text => h("div", { class: "pic" }, h("span", { class: "kind" }, text));
  const open = !S.hub ? null : S.hub === "arrived" ? h("div", { class: "grid small" }, g.arrived.map(id => S.assets.find(a => a.id === id)).map(tile)) : [
    S.hub === "send" ? h("div", { class: "bar" }, h("input", { type: "text", size: 40, placeholder: "Update textures", "aria-label": "What changed", value: S.pushText || "", oninput: e => { S.pushText = e.target.value; } }), h("span", { class: "dim" }, "What changed (optional)"))
      : n[S.hub] > 1 ? h("div", { class: "bar" }, h("button", { onclick: redo({ do: "settle_all", kind: S.hub, take: true }) }, "Use the GitHub version for all " + n[S.hub]), h("button", { onclick: redo({ do: "settle_all", kind: S.hub, take: false }) }, "Keep the PC version for all " + n[S.hub])) : null,
    hubRows(S.hub).map(r => { const theirs = r.hash ? picture(r.id, r.hash) : none("not there yet"), mine = picture(r.id, r.mine);
      return h("div", { class: "change" }, version(mine, "On this PC", r.mine_date), h("span", { class: "arrow" }, r.kind === "send" ? "\u2192" : "or"), version(theirs, "On GitHub", r.date),
        h("div", { class: "id" }, h("code", {}, r.id), r.title ? h("div", {}, "Last change on GitHub: \u201c" + r.title + "\u201d") : null, h("div", { class: "dim" }, r.targets.length ? "Differs in Minecraft " + whereText(r.targets, [...new Set(S.github.rows.flatMap(x => x.targets).concat(Object.keys(S.mod.builds).flatMap(i => S.mod.builds[i].loaders.map(l => S.mod.builds[i].version + "/" + l))))].sort((a, b) => a.localeCompare(b, "en", { numeric: true }))) : "In no version yet")),
        h("div", { class: "bar" }, r.kind === "send" ? h("button", { onclick: act(() => post("open", { id: r.id })) }, "Open folder")
          : [h("button", { onclick: redo({ do: "settle", id: r.id, hash: r.hash, take: false }) }, "Keep the PC version"), h("button", { onclick: redo({ do: "settle", id: r.id, hash: r.hash, take: true }) }, "Use the GitHub version")])); })];
  return h("section", { class: "hub" + (ask ? " ask" : ""), "aria-label": "GitHub" }, h("div", { class: "bar" }, h("strong", {}, "GitHub"), h("span", { class: "dim" }, state),
    h("span", { class: "grow" }), h("button", { class: g.when ? "" : "main", title: "Gets the newest of every version from GitHub, code too, and compares the sprites", onclick: run({ do: "pull" }) }, "Pull"), push),
    Object.keys(HUB).some(k => n[k]) ? h("div", { class: "bar" }, Object.keys(HUB).filter(k => n[k]).map(k => h("button", { "aria-pressed": String(S.hub === k), onclick: act(async () => { S.hub = S.hub === k ? null : k; await draw(); }) }, h("strong", {}, n[k]), " " + HUB[k]))) : null,
    g.missing.length ? h("p", { class: "dim" }, "Not compared, because the branch isn't on GitHub: " + g.missing.join(", ")) : null, S.hub ? h("p", {}, HUB_ABOUT[S.hub]) : null, open);
}
async function exportNow() { await L.saving; await post("run", { steps: ["export"] }); openJob(); }
function tile(a) {
  const name = a.id.slice(a.id.lastIndexOf("/") + 1);
  const hub = S.github.rows.find(r => r.id === a.id);
  return h("div", { class: "tile" + (a.change ? " changed" : "") }, hub ? h("span", { class: "mark " + hub.kind, title: "This sprite is " + HUB[hub.kind] }, { newer: "newer on GitHub", both: "changed on both", send: "not pushed" }[hub.kind]) : null,
    h("button", { class: "open", title: a.id + "\nOpen its folder", onclick: act(() => post("open", { id: a.id })) },
      picture(a.id, a.hash), h("span", { class: "name" }, name.replace(/\.png$/, ""))),
    h("div", { class: "more" }, /\.(png|json)$/.test(name) ? h("button", { "aria-label": name + " on its model", onclick: act(() => showSprite(a.id, "model")) }, "Model") : null,
      h("button", { "aria-label": "History of " + name, onclick: act(() => showSprite(a.id, "flat")) }, "History")));
}

// ---- one sprite: its versions, and how it looks on its model ----------------------------------------------------
let view3d;
async function showSprite(id, mode) {
  const a = S.assets.find(x => x.id === id) || { hash: "" }, d = $("drawer");
  if (!S.sprite || S.sprite.id !== id) S.sprite = { id, choice: 0 };
  S.sprite.mode = mode;
  const swap = (m, text) => h("button", { "aria-pressed": String(mode === m), onclick: act(() => showSprite(id, m)) }, text);
  const area = h("div", { id: "stage" }, mode === "flat" ? picture(id, a.hash, "big") : null);
  d.replaceChildren(...[h("div", { class: "bar" }, h("strong", { class: "grow" }, id.split("/").pop()), h("button", { onclick: () => { d.hidden = true; } }, "Close")),
    id.endsWith(".png") || id.endsWith(".json") ? h("div", { class: "bar" }, swap("model", "On the model"), swap("flat", "Flat"), h("span", { class: "grow" }), h("button", { onclick: act(() => post("open", { id })) }, "Open its folder")) : null,
    area, h("div", { id: "about" })].filter(Boolean));
  d.hidden = false;
  await drawAbout();
  if (mode === "model") await drawModel();
}
async function drawAbout() {
  const id = S.sprite.id, r = await get("history", { id }), a = S.assets.find(x => x.id === id) || { hash: "" }, names = new Map();
  if (!$("about") || !S.sprite || S.sprite.id !== id) return;
  for (const [t, n] of Object.entries(r.places)) names.set(n, [...(names.get(n) || []), t]);
  $("about").replaceChildren(...[h("h2", {}, "Versions"),
    r.versions.map(v => h("div", { class: "old" }, picture(id, v.hash), h("span", {}, v.when, v.hash === a.hash ? h("span", { class: "good" }, " (now)") : null),
      v.hash === a.hash ? null : h("button", { onclick: act(async () => { await post("restore", { id, hash: v.hash }); await refresh(true); await showSprite(id, S.sprite.mode); toast("Restored. Export to put it into the mod."); }) }, "Restore"))),
    h("h2", {}, "Goes to"),
    names.size ? [...names].map(([n, ts]) => h("div", {}, h("code", {}, n), n === id ? null : h("button", { class: "link", title: "Make this its own sprite", onclick: act(async () => { await post("split", { id, name: n }); await refresh(true); await showSprite(id, S.sprite.mode); }) }, "Separate"),
      h("p", { class: "dim" }, ts.join(", ")))) : h("p", { class: "dim" }, "Nowhere yet. The first export finds the versions that have this folder.")].flat(3).filter(Boolean));
}

const url = (id, hash) => "/api/picture?" + new URLSearchParams({ mod: S.key, id, hash: hash || "" });
/* Fills the stage of the open sprite. Called again after every save, so the model follows the picture. */
async function drawModel() {
  const s = S.sprite, id = s.id, a = S.assets.find(x => x.id === id) || { names: [], hash: "" };
  const hash = i => (S.assets.find(x => x.id === i) || {}).hash;
  const worn = wornShape(id, a.names, S.assets, S.mod.profile.preview), bar = h("div", { class: "bar" });
  const note = text => h("p", { class: "dim" }, text);
  let groups = [], opt = { key: id, strips: true }, notes = [];
  if (worn) {
    const { shape, textures } = worn, source = p => p.use === "inner" ? textures.inner : textures.outer;
    const pieces = [...new Set(shape.parts.map(p => p.piece).filter(Boolean))], off = S.off = S.off || new Set();
    const toggle = (name, there) => h("button", { "aria-pressed": String(there && !off.has(name)), disabled: !there, title: there ? null : "There is no texture for this piece", onclick: act(async () => { off.has(name) ? off.delete(name) : off.add(name); await drawModel(); }) }, name);
    for (const p of pieces) bar.append(toggle(p, shape.parts.some(x => x.piece === p && source(x))));
    if (shape.body) bar.append(toggle("Body", true));
    // Neighbouring boxes with a side in the same plane (both boots, say) would show through each other: set them apart by a hair.
    const parts = shape.parts.map((p, i) => ({ ...p, grow: [0, 1, 2].map(c => (Array.isArray(p.grow) ? p.grow[c] : p.grow || 0) + i * 0.002) }));
    const shown = parts.filter(p => source(p) && !(p.piece && off.has(p.piece)));
    const all = [...shape.parts, ...(shape.body || [])].flatMap(p => boxFaces(p, shape.size)).flatMap(f => f[0]);
    opt = { key: id, strips: false, home: shape.back ? [25, 12] : [205, 12], fit: [0, 1].map(i => [0, 1, 2].map(c => (i ? Math.max : Math.min)(...all.map(p => p[c])))) };
    if (shape.body && !off.has("Body")) groups.push({ flat: [0.55, 0.57, 0.6, 1], faces: shape.body.flatMap(p => boxFaces(p, shape.size)) });
    for (const t of new Set(shown.map(source))) groups.push({ url: url(t, hash(t)), faces: shown.filter(p => source(p) === t).flatMap(p => boxFaces(p, shape.size)) });
  } else {
    const r = await get("models", { id });
    if (S.sprite !== s) return;
    const m = r.models[Math.min(s.choice, r.models.length - 1)];
    const where = t => t.id ? url(t.id, hash(t.id)) : "/api/texture?" + new URLSearchParams({ mod: S.key, version: t.version, ref: t.ref });
    if (r.models.length > 1) bar.append(h("label", { class: "tick" }, "Model", h("select", { onchange: act(async e => { s.choice = e.target.selectedIndex; await drawModel(); }) }, r.models.map((x, i) => h("option", { selected: x === m }, x.name.replace(/^[^:]*:/, ""))))));
    else if (m) bar.append(h("span", { class: "dim" }, "Model ", h("code", {}, m.name.replace(/^[^:]*:/, ""))));
    if (m && m.elements) {
      const by = new Map();
      for (const [t, ...f] of elementFaces(m.elements)) { const k = m.textures[t] ? where(m.textures[t]) : null; if (!by.has(k)) by.set(k, []); by.get(k).push([...f, -1]); }
      groups = [...by].map(([u, faces]) => ({ url: u, faces, outside: true })); opt.home = [-35, 25];
    } else if (m && m.layers && m.layers.length) { groups = m.layers.filter(l => m.textures[l]).map(l => ({ url: where(m.textures[l]), sprite: true })); opt.home = [-25, 12]; }
    else if (m) notes.push(m.missing ? "This model builds on " + m.missing + ", which isn't in the mod or in a copy of Minecraft on this PC." : "This model is made in a way that can't be shown here.");
    else if (/\/item\//.test(id) && id.endsWith(".png")) { groups = [{ url: url(id, a.hash), sprite: true }]; opt.home = [-25, 12]; notes.push("No model file uses this sprite. It is shown as a plain item."); }
    else if (/\/block\//.test(id) && id.endsWith(".png")) { groups = [{ url: url(id, a.hash), faces: elementFaces([{ from: [0, 0, 0], to: [16, 16, 16], faces: { north: {}, south: {}, east: {}, west: {}, up: {}, down: {} } }]).map(([, ...f]) => [...f, -1]), outside: true }]; opt.home = [-35, 25]; notes.push("No model file uses this sprite. It is shown on a plain block."); }
    else notes.push("No model file uses this one, so there is nothing to put it on.");
  }
  const stage = $("stage");
  if (!stage || S.sprite !== s || s.mode !== "model") return;
  if (!groups.length) return stage.replaceChildren(bar, ...notes.map(note));
  view3d = view3d || new ModelView();
  if (!view3d.gl) return stage.replaceChildren(note("This browser can't draw 3D here (WebGL is off)."));
  // The canvas stays where it is between saves, so turning it isn't interrupted.
  if (stage.contains(view3d.canvas)) { stage.replaceChild(bar, stage.firstChild); [...stage.querySelectorAll("p")].forEach(p => p.remove()); stage.append(...notes.map(note)); }
  else stage.replaceChildren(bar, h("div", { class: "pic big" }, view3d.canvas), ...notes.map(note));
  await view3d.show(groups, opt);
}

/* Where a version that the manager didn't make comes from, and the button that takes it. */
const FROM = { github: ["From GitHub", "Use the GitHub version"], versions: ["Version folder", "Use the version folder's copy"], textures: ["Textures folder", "Use the textures folder's copy"] };
async function changesPage() {
  const [r, texts] = await Promise.all([get("changes", { outside: 1 }), langChanges()]);
  const out = [];
  if (r.outside.length) out.push(h("h2", {}, "Changed outside the manager"),
    h("p", {}, "These were changed in the mod's own folders or came in with an update from GitHub. Choose one for each before exporting. Both stay in the history."),
    r.outside.length > 1 ? h("div", { class: "bar" }, [["Keep the manager's copy for all " + r.outside.length, false], ["Use the other version for all " + r.outside.length, true]].map(([t, take]) => h("button", { onclick: act(async () => {
      for (const o of r.outside) await post("settle", { id: o.id, hash: o.hash, take }); await refresh(true);
    }) }, t))) : null,
    r.outside.map(o => h("div", { class: "change" }, version(picture(o.id, (S.assets.find(a => a.id === o.id) || {}).hash), "Manager's copy", o.mine_date), h("span", { class: "arrow" }, "or"), version(picture(o.id, o.hash.slice(0, 12)), FROM[o.from][0], o.date),
      h("div", { class: "id" }, h("code", {}, o.id), o.from === "github" && o.title ? h("div", {}, "Last change on GitHub: \u201c" + o.title + "\u201d") : null, o.from === "textures" ? null : h("div", { class: "dim" }, "In " + o.targets.join(", "))),
      h("div", { class: "bar" }, h("button", { onclick: act(async () => { await post("settle", { id: o.id, hash: o.hash, take: false }); await refresh(true); }) }, "Keep the manager's copy"),
        h("button", { onclick: act(async () => { await post("settle", { id: o.id, hash: o.hash, take: true }); await refresh(true); }) }, FROM[o.from][1])))));
  if (texts.ask.length) out.push(h("h2", {}, "Texts changed in two places"), h("p", {}, "You changed these in the manager, and they were also changed in the mod's own files. Choose one for each before exporting."), ...texts.ask);
  out.push(h("div", { class: "bar" }, h("h2", { class: "grow" }, "Not exported yet"), h("button", { class: "main", disabled: !r.changes.length && !texts.mine.length, onclick: act(exportNow) }, "Export")));
  if (!r.changes.length && !texts.mine.length) out.push(h("p", { class: "dim" }, "Nothing. Save a sprite or change a text and it shows up here."));
  const what = { changed: c => "Goes to " + count(c.places, "place"), "new": () => "New: goes to every version that has this folder", missing: () => "The file is gone from the art folder. The mod still has it." };
  out.push(r.changes.map(c => h("div", { class: "change" }, version(c.before ? picture(c.id, c.before) : h("div", { class: "pic" }, h("span", { class: "kind" }, "not there yet")), "In the mod now"), h("span", { class: "arrow" }, "→"),
    version(c.hash ? picture(c.id, c.hash) : h("div", { class: "pic" }, h("span", { class: "kind" }, "gone")), "Manager's copy", c.hash && c.modified),
    h("div", { class: "id" }, h("code", {}, c.id), h("div", { class: "dim" }, what[c.kind](c))),
    h("div", { class: "bar" }, c.hash ? h("button", { onclick: act(() => showSprite(c.id, "model")) }, "Model") : null, c.hash ? h("button", { onclick: act(() => post("open", { id: c.id })) }, "Open folder") : null,
      c.before ? h("button", { onclick: act(async () => { await post("restore", { id: c.id, hash: c.before }); await refresh(true); }) }, "Put back") : null))));
  if (texts.mine.length) out.push(h("div", { class: "group" }, "Texts  " + texts.mine.length), ...texts.mine);
  return out;
}

async function releasePage() {
  const R = S.rel, all = S.mod.builds.map(b => b.version);
  const tick = (obj, k, text, title) => h("label", { class: "tick", title }, h("input", { type: "checkbox", checked: obj[k], onchange: e => { obj[k] = e.target.checked; } }), text);
  const step = (k, name, text, ...inside) => h("div", { class: "step" },
    h("input", { type: "checkbox", id: "s-" + k, checked: R.steps[k], onchange: e => { R.steps[k] = e.target.checked; } }),
    h("div", {}, h("label", { htmlFor: "s-" + k }, h("strong", {}, name), h("span", { class: "dim" }, text)), inside.length ? h("div", { class: "in" }, inside) : null));
  const log = h("textarea", { rows: 4, value: S.mod.changelog, "aria-label": "Changelog", onchange: act(async e => { await post("changelog", { text: e.target.value }); S.mod.changelog = e.target.value; toast("Changelog saved"); }) });
  const what = h("div"), vers = await get("version");
  const run = act(async () => {
    const steps = Object.keys(R.steps).filter(k => R.steps[k]);
    if (!steps.length) throw new Error("Tick at least one step");
    await post("run", { ...R, steps, versions: R.versions });
    openJob();
  });
  return [
    h("div", { class: "bar" }, h("button", { class: "main", onclick: run }, "Run the ticked steps"),
      h("details", {}, h("summary", {}, "Versions: ", h("span", { id: "vs" }, R.versions ? R.versions.join(", ") : "all")),
        h("div", { class: "bar" }, S.mod.builds.map(b => h("label", { class: "tick", title: b.loaders.join(", ") }, h("input", { type: "checkbox", checked: !R.versions || R.versions.includes(b.version), onchange: e => {
          const set = new Set(R.versions || all); e.target.checked ? set.add(b.version) : set.delete(b.version);
          R.versions = set.size === all.length || !set.size ? null : all.filter(v => set.has(v)); $("vs").textContent = R.versions ? R.versions.join(", ") : "all";
        } }), b.version))))),
    h("div", { class: "steps" },
    step("update", "1. Update", "Get the newest code from GitHub.", tick(R, "get_new", "Also get Minecraft versions that aren't on this PC yet")),
    vers.next ? step("version", "2. Version", "Give the mod a new version number.", versionPicker(vers)) : null,
    step("export", "3. Export", "Put your sprites and texts into every version."),
    step("build", "4. Build", "Make the jars on this PC, newest version first. It stops at the first failure and writes a report for the chat.",
      tick(R, "rebuild", "Build every version again, also those that didn't change"),
      h("label", { class: "tick", title: "For every mod. More is faster up to a point, and takes about 1 to 3 GB of memory each." }, "Builds at the same time", h("select", { onchange: act(async e => { S.mod.at_once = (await post("at_once", { n: e.target.value })).at_once; }) },
        [1, 2, 3, 4, 5, 6, 7, 8].map(n => h("option", { value: n, selected: n === S.mod.at_once }, n)))),
      S.mod.has_tests ? tick(R, "tests", "Run the mod's tests too (slower, one at a time)") : null, S.mod.profile.install ? tick(R, "install", "Put the jar in the game") : null),
    step("commit", "5. Commit and push", "Send sprites, texts and code changes to GitHub.",
      h("input", { type: "text", placeholder: R.steps.version && R.number ? "Version " + R.number : "What changed", id: "message", value: R.message, "aria-label": "What changed", oninput: e => { R.message = e.target.value; } }),
      tick(R, "ci", "Also build on GitHub", "Off: the push says [skip ci], so GitHub doesn't build it"), tick(R, "include_new", "Include new files that aren't art or texts"),
      h("button", { class: "link", onclick: act(async () => {
        const r = await get("commit");
        what.replaceChildren(h("table", {}, h("tr", {}, ["Version", "Art and texts", "Other changes", "New files", "Always left out"].map(t => h("th", {}, t))),
          r.rows.map(x => h("tr", {}, h("td", {}, x.label), h("td", {}, x.art.length), h("td", {}, x.code.map(f => h("div", { class: "mono" }, f))), h("td", {}, x.new.map(f => h("div", { class: "mono" }, f))), h("td", {}, x.refused.map(f => h("div", { class: "mono" }, f)))))));
      }) }, "See what would go")), what,
    step("upload", "6. Upload", "Make the upload plan for Modrinth and CurseForge. Nothing goes up until you've seen it and pressed Upload.",
      Object.keys(SITES).filter(x => (S.mod.profile.upload || {})[x]).map(keyBox), log, lastUpload(log),
      h("span", { class: "dim" }, "Keys are only kept until you close the manager. A Modrinth key needs Read projects, Read versions and Create versions.")))];
}

/* The mod's numbers as they are now, and buttons for the next one. Nothing is written until the steps run. */
function versionPicker(v) {
  const R = S.rel, all = v.places.map(p => p.target), by = new Map(), open = v.places.some(p => p.committed !== p.number);
  for (const p of v.places) by.set(p.number, [...(by.get(p.number) || []), p.target]);
  const other = h("input", { type: "text", size: 10, placeholder: "Other", "aria-label": "Another version number", oninput: e => choose(e.target.value.trim(), true) });
  const picks = [["Fix", v.next.fix], ["Addition", v.next.addition], ["Big change", v.next.big]];
  if (new Set(v.places.map(p => p.committed)).size > 1) picks.unshift(["Same everywhere", v.highest]);
  const buttons = picks.map(([t, n]) => h("button", { onclick: () => choose(R.number === n ? "" : n) }, t + " ", h("strong", {}, n)));
  const choose = (n, typed) => {
    R.number = n; R.steps.version = !!n;
    buttons.forEach((b, i) => b.setAttribute("aria-pressed", String(picks[i][1] === n)));
    if (!typed) other.value = n && !picks.some(p => p[1] === n) ? n : "";
    if ($("s-version")) $("s-version").checked = !!n;
    if ($("message")) $("message").placeholder = n ? "Version " + n : "What changed";
  };
  choose(R.number);
  return [h("div", { class: "now" }, [...by].map(([n, ts]) => h("div", {}, "Now ", h("strong", {}, n), by.size > 1 ? h("span", { class: "dim" }, " in " + whereText(ts, all)) : null)),
    open ? h("div", { class: "dim" }, "Not all of this is committed yet.") : null), h("div", { class: "picks" }, buttons, other)];
}

const SITES = { modrinth: "Modrinth", curseforge: "CurseForge" };
function keyBox(site, then) {
  const box = h("span", { class: "bar" });
  const fill = open => box.replaceChildren(...(S.keys[site] && !open
    ? [h("span", { class: "good" }, SITES[site] + " key is set"), h("button", { class: "link", onclick: () => fill(true) }, "Change")]
    : [h("input", { type: "password", placeholder: SITES[site] + " key", size: 30, "aria-label": SITES[site] + " key", autocomplete: "off",
      onchange: act(async e => { await post("key", { site, value: e.target.value }); await loadMods(); fill(); if (typeof then === "function") await then(); toast(S.keys[site] ? "Key set until you close the manager" : "Key removed"); }) })]));
  fill();
  return box;
}

function planView(next) {
  const plan = next.plan, up = plan.jobs.filter(j => j.modrinth || j.curseforge);
  const sites = { modrinth: up.some(j => j.modrinth), curseforge: up.some(j => j.curseforge) };
  const channel = h("select", { "aria-label": "Release type" }, ["release", "beta", "alpha"].map(c => h("option", {}, c)));
  return h("div", {}, h("h2", {}, "Upload plan"), plan.notes.map(n => h("div", { class: "note" }, n)),
    up.length ? [h("table", {}, h("tr", {}, ["Jar", "Minecraft", "Needs", "Goes to"].map(t => h("th", {}, t))),
      up.map(j => h("tr", {}, h("td", { class: "mono" }, j.file), h("td", {}, j.minecraft.join(", ")), h("td", {}, j.needs.map(n => n.modrinth || n.curseforge).join(", ")), h("td", {}, [j.modrinth && "Modrinth", j.curseforge && "CurseForge"].filter(Boolean).join(", "))))),
    h("h2", {}, "Changelog"), h("pre", {}, plan.changelog || "(empty)"),
    Object.keys(sites).filter(s => sites[s]).map(s => h("div", { class: "bar" }, h("label", { class: "tick" }, h("input", { type: "checkbox", checked: true, onchange: e => { sites[s] = e.target.checked; } }), SITES[s]), keyBox(s))),
    h("div", { class: "bar" }, channel, h("button", { class: "main", onclick: act(async () => {
      await api("upload", {}, { mod: next.mod, plan: plan.id, sites: Object.keys(sites).filter(s => sites[s]), channel: channel.value }); openJob();
    }) }, "Upload " + count(up.length, "jar")))] : h("p", {}, "Every jar is already up."));
}

function settingsPage() {
  const p = structuredClone(S.mod.profile), up = p.upload = p.upload || {};
  const f = (obj, k, label, hint) => [h("label", { htmlFor: "f-" + k }, label), h("input", { type: "text", id: "f-" + k, value: obj[k] || "", placeholder: hint || "", oninput: e => { obj[k] = e.target.value.trim(); raw.value = JSON.stringify(p, null, 2); } })];
  const raw = h("textarea", { rows: 18, class: "mono", spellcheck: false, value: JSON.stringify(p, null, 2), "aria-label": "All settings" });
  return [h("div", { class: "fields" }, f(p, "name", "Name"), f(p, "path", "Folder"), f(p, "mod_id", "Mod id"), f(up, "modrinth", "Modrinth project id"), f(up, "curseforge", "CurseForge project id")),
    h("h2", {}, "All settings"), h("p", { class: "dim" }, "The README explains each one. This file stays on your PC."), raw,
    h("div", { class: "bar" }, h("button", { class: "main", onclick: act(async () => {
      let v; try { v = JSON.parse(raw.value); } catch (e) { throw new Error("That isn't valid JSON: " + e.message); }
      await post("profile", { profile: v }); await loadMods(); await pick(S.key, "settings"); toast("Saved");
    }) }, "Save"))];
}

// ---- job -------------------------------------------------------------------------------------------------------
function openJob(log = true) { S.jobOpen = log; S.lines = []; S.job = null; pollJob(); }
async function pollJob() {
  const was = S.job && S.job.state;
  const j = await api("job", { since: S.lines.length });
  if (j.state === "none") return;
  if (S.job && j.count < S.lines.length) S.lines = [];
  S.lines.push(...j.lines); S.job = j;
  drawJob();
  if (j.state !== "running" && was === "running") { await loadMods(); if (S.key) { const t = S.tab; const rel = S.rel; if (j.state === "done" && rel.steps.version) { rel.steps.version = false; rel.number = ""; } await pick(S.key, t); S.rel = rel; if (S.pulled) { S.pulled = false; S.hub = ["newer", "both", "arrived"].find(k => k === "arrived" ? S.github.arrived.length : hubRows(k).length) || null; } await draw(); } else if (S.page) await draw(); if (j.next) showPlan(); }
}
function showPlan() { $("main").replaceChildren(h("div", { class: "top" }, h("h1", {}, S.mods.find(m => m.key === S.job.next.mod).name), h("button", { onclick: act(draw) }, "Back")), planView(S.job.next)); }
function drawJob() {
  const j = S.job, box = $("job");
  box.hidden = false;
  const old = box.querySelector("pre"), stick = !old || old.scrollTop + old.clientHeight > old.scrollHeight - 40, at = old ? old.scrollTop : 0;
  const words = { running: "Working: " + (j.step || ""), done: "Done", failed: "Failed", stopped: "Stopped" };
  box.replaceChildren(h("div", { class: "bar" }, h("span", { class: "dot " + j.state }), h("strong", {}, j.title), h("span", {}, words[j.state]), j.error ? h("span", { class: "bad" }, j.error.split("\n")[0]) : null, h("span", { class: "grow" }),
    j.report ? h("button", { class: "main", onclick: act(async () => { await copy(j.report); toast("Report copied. Paste it into the chat."); }) }, "Copy for chat") : null,
    j.next ? h("button", { class: "main", onclick: showPlan }, "See the upload plan") : null,
    j.state === "running" ? h("button", { onclick: act(() => post("cancel", {})) }, "Stop") : h("button", { onclick: () => { box.hidden = true; } }, "Close"),
    h("button", { onclick: () => { S.jobOpen = !S.jobOpen; drawJob(); } }, S.jobOpen ? "Hide log" : "Show log")));
  if (S.jobOpen) { const pre = h("pre", {}, S.lines.slice(-1500).join("\n")); box.append(pre); pre.scrollTop = stick ? pre.scrollHeight : at; }
}
async function copy(text) {
  try { await navigator.clipboard.writeText(text); }
  catch { const t = h("textarea", { value: text }); document.body.append(t); t.select(); document.execCommand("copy"); t.remove(); }
}

// ---- keeping up with saves -------------------------------------------------------------------------------------
async function refresh(force) {
  if (!S.key || !S.mod || !S.mod.imported) return;
  const r = await get("assets"), sig = JSON.stringify([r.assets, r.lang.stamp, r.github]);
  if (!force && sig === S.sig) return;
  const texts = !S.lang || S.lang.stamp !== r.lang.stamp;
  S.sig = sig; S.assets = r.assets; S.lang = r.lang; S.github = r.github;
  const m = S.mods.find(x => x.key === S.key); if (m) m.changes = waiting();
  drawSide();
  if (S.sprite && !$("drawer").hidden) {
    if (S.sprite.mode === "model") await drawModel(); else $("stage").replaceChildren(picture(S.sprite.id, (S.assets.find(x => x.id === S.sprite.id) || {}).hash, "big"));
    await drawAbout();
  }
  if (S.tab === "moves" && M.view && M.view.where) M.view.art();
  const typing = document.activeElement && document.activeElement.matches("input, textarea");
  if ((S.tab === "sprites" || S.tab === "changes" || S.tab === "lang" && texts) && !typing && !$("main").querySelector("table")) { const at = $("main").scrollTop; await draw(); $("main").scrollTop = at; }
}
async function tickTock() {
  try { if (!document.hidden) { if (S.job && S.job.state === "running") await pollJob(); else await refresh(false); } } catch (e) { toast(e.message); }
  setTimeout(tickTock, S.job && S.job.state === "running" ? 700 : 2000);
}
(async () => {
  S.size = +(localStorage.getItem("size") || 96);
  try {
    await loadMods();
    const last = localStorage.getItem("mod"), first = S.mods.find(m => m.key === last) || S.mods[0];
    if (first) await pick(first.key); else await draw();
    S.jobOpen = false; await pollJob();
  } catch (e) { toast(e.message); }
  tickTock();
})();
