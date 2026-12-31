"use strict";
/* The Languages tab: every text of a mod in one table, English next to one other language. */
const L = { mod: null, data: null, group: null, code: null, find: "", show: "all", saving: Promise.resolve() };
const langGroup = () => L.data.groups.find(g => g.id === L.group) || L.data.groups[0];
const RAW = "\0";

async function loadLang() {
  await L.saving;
  if (L.mod !== S.key) Object.assign(L, { mod: S.key, group: null, code: null, find: "", show: "all" });
  takeLang(await get("lang"));
}
function takeLang(data) { L.data = data; S.lang = { stamp: data.stamp, changes: data.changes }; countChanges(); }
/* Sends one change after the other, so nothing typed gets lost or overtaken by an export. */
function langDo(body) {
  const mod = S.key, one = L.saving.then(() => api("lang", {}, { mod, ...body })).then(d => { if (S.key === mod) takeLang(d); });
  L.saving = one.catch(() => {});
  return one;
}

/* "1.20.1 to 1.21.4, 26.1 (fabric)" for a list of targets, given all of them. */
function whereText(targets, all) {
  const per = list => { const m = new Map(); for (const t of list) { const [v, ...m2] = t.split("/"), k = v === "extra" ? "branch " + m2[0] : v; m.set(k, [...(m.get(k) || []), v === "extra" ? "" : m2.join("/")]); } return m; };
  const whole = per(all), some = per(targets), order = [...whole.keys()], out = [];
  let run = [];
  const flush = () => { if (run.length) out.push(run.length > 2 ? run[0] + " to " + run[run.length - 1] : run.join(", ")); run = []; };
  for (const v of order) {
    if (some.has(v) && some.get(v).length === whole.get(v).length) { run.push(v); continue; }
    flush();
    if (some.has(v)) out.push(v + " (" + some.get(v).join(", ") + ")");
  }
  flush();
  return out.join(", ");
}

async function langPage() {
  await loadLang();
  if (!L.data.groups.length) return h("p", { class: "dim" }, "This mod has no lang files (assets/<mod id>/lang/en_us.json).");
  const g = langGroup(), codes = g.langs.map(l => l.code), first = codes.includes("en_us") ? "en_us" : codes[0];
  if (!codes.includes(L.code)) L.code = codes.find(c => c !== first) || first;
  const shown = L.code === first ? [first] : [first, L.code], file = c => g.langs.find(l => l.code === c).file;
  const lacks = c => g.rows.filter(r => r.text[first] != null && r.text[c] == null).length;
  const table = h("div", { class: "texts" + (shown.length > 1 ? " two" : "") });
  const fill = () => {
    const words = L.find.toLowerCase().split(/\s+/).filter(Boolean);
    const rows = langGroup().rows.filter(r => (L.show !== "changed" || Object.keys(r.changed).length) && (L.show !== "missing" || r.text[first] != null && r.text[L.code] == null)
      && words.every(w => (r.key + "\n" + shown.map(c => (r.text[c] || "") + Object.values(r.over[c] || {}).join("\n")).join("\n")).toLowerCase().includes(w)));
    table.replaceChildren(h("div", { class: "row head" }, h("span", {}, count(rows.length, "entry", "entries")), shown.map(c => h("span", {}, c))), ...rows.map(r => langRow(r, g, shown, file)));
    if (!rows.length) table.append(h("p", { class: "dim" }, L.show === "changed" ? "Nothing has changed since the last export." : L.show === "missing" ? "Nothing is missing in " + L.code + "." : "No entry matches."));
    tallAll(table);
  };
  const show = (k, text) => h("button", { "aria-pressed": String(L.show === k), onclick: act(async () => { L.show = L.show === k ? "all" : k; await draw(); }) }, text);
  const errors = g.langs.filter(l => l.error).map(l => h("div", { class: "note" }, l.error, " ", h("button", { class: "link", onclick: act(() => post("open", { lang: true, id: l.file })) }, "Open its folder")));
  const langs = h("div", { class: "bar" },
    L.data.groups.length > 1 ? h("label", { class: "tick" }, "Texts of", h("select", { onchange: act(async e => { L.group = e.target.value; L.code = null; await draw(); }) }, L.data.groups.map(x => h("option", { value: x.id, selected: x === g }, x.id)))) : null,
    codes.filter(c => c !== first).map(c => h("button", { "aria-pressed": String(c === L.code), title: lacks(c) ? count(lacks(c), "entry", "entries") + " not translated: the game shows English" : "Every entry is translated", onclick: act(async () => { L.code = L.code === c ? first : c; await draw(); }) }, c, lacks(c) ? h("span", { class: "less" }, " " + lacks(c) + " missing") : null)),
    first === "en_us" ? h("button", { class: "link", onclick: () => langDrawer("Add a language", langNew(g)) }, "Add a language") : null);
  const out = [h("div", { class: "bar" }, h("input", { type: "search", placeholder: "Find", value: L.find, "aria-label": "Find", oninput: e => { L.find = e.target.value; fill(); } }),
    show("changed", "Changed only"), shown.length > 1 ? show("missing", "Missing only") : null, h("button", { onclick: () => langDrawer("Add an entry", langEntry(g, shown, file)) }, "Add an entry"),
    h("span", { class: "grow" }), h("button", { onclick: act(() => post("open", { lang: true, id: file(L.code) })) }, "Open folder"), h("button", { onclick: act(() => langHistory(file(L.code))) }, "History"),
    h("button", { id: "lang-export", class: S.lang.changes ? "main" : "", onclick: act(exportNow) }, exportText())), langs, ...errors, table];
  requestAnimationFrame(() => tallAll(table));
  fill();
  return out;
}
const waiting = () => changed().length + (S.lang ? S.lang.changes : 0);
const exportText = () => waiting() ? "Export " + count(waiting(), "change") : "Export";
/* Keeps the numbers on the page right without drawing it again, so the text being typed stays put. */
function countChanges() {
  const m = S.mods.find(x => x.key === S.key), tab = $("tab-changes"), b = $("lang-export");
  if (m && m.changes !== waiting()) { m.changes = waiting(); drawSide(); }
  if (tab) tab.textContent = TABS.changes + (waiting() ? " (" + waiting() + ")" : "");
  if (b) { b.textContent = exportText(); b.className = waiting() ? "main" : ""; }
}
/* All at once: reading a height right after setting one makes the browser lay out the whole page again. */
function tallAll(el) {
  if (!el.isConnected) return;
  const boxes = [...el.querySelectorAll("textarea")];
  boxes.forEach(t => { t.style.height = "auto"; });
  const heights = boxes.map(t => t.scrollHeight);
  boxes.forEach((t, i) => { t.style.height = heights[i] + 2 + "px"; });
}
function tall(t) { t.style.height = "auto"; t.style.height = t.scrollHeight + 2 + "px"; }

function langRow(row, g, shown, file) {
  const el = h("div", { class: "row" }), now = () => langGroup().rows.find(r => r.key === row.key) || { key: row.key, text: {}, over: {}, changed: {}, where: null };
  const again = act(async () => { const n = langRow(now(), g, shown, file); el.replaceWith(n); tallAll(n); });
  const info = h("div", { class: "key" });
  const about = () => {
    const r = now(), was = Object.keys(r.changed), gone = shown[0] in r.text && r.text[shown[0]] == null && shown.every(c => r.text[c] == null);
    el.className = "row" + (was.length ? " changed" : "");
    const own = shown.filter(c => r.over[c]);
    info.replaceChildren(...[h("code", {}, r.key),
      r.where ? h("div", { class: "dim" }, "Only in " + whereText(r.where, g.targets)) : null,
      gone ? h("div", { class: "bad" }, "Removed at the next export") : null,
      h("div", { class: "do" },
        was.length ? h("button", { class: "link", title: "As it was at the last export", onclick: act(async () => { for (const c of was) await langDo({ do: "back", file: file(c), key: r.key }); await again(); }) }, "Put back") : null,
        own.length ? h("button", { class: "link", title: "The first text in every version that has this entry", onclick: act(async () => { for (const c of own) await langDo({ do: "everywhere", file: file(c), key: r.key }); await again(); }) }, "Same in every version") : null,
        r.where && !gone ? h("button", { class: "link", title: "Adds the entry to the versions that don't have it", onclick: act(async () => { for (const l of g.langs) if (r.text[l.code] != null) await langDo({ do: "everywhere", file: l.file, key: r.key, fill: true }); await again(); }) }, "Add to every version") : null,
        gone ? null : h("button", { class: "link", title: "Takes the entry out of every language", onclick: act(async () => { await langDo({ do: "remove", id: g.id, key: r.key }); await again(); }) }, "Remove"))].filter(Boolean));
  };
  const box = (c, scope) => {
    const value = scope ? row.over[c][scope] : row.text[c], raw = (value || "").startsWith(RAW);
    const t = h("textarea", { rows: 1, spellcheck: c === "en_us", lang: c.replace("_", "-"), value: raw ? value.slice(1) : value || "", disabled: raw, title: raw ? "This isn't plain text. Change it in the file." : null,
      "aria-label": row.key + " in " + c + (scope ? ", " + scope : ""), placeholder: c !== shown[0] && row.text[shown[0]] != null ? "Not translated" : "", oninput: e => tall(e.target) });
    let last = t.value;
    t.addEventListener("change", act(async () => {
      if (t.value === last) return;
      if (!t.value && (scope || c === shown[0])) { t.value = last; tall(t); throw new Error("A text can't be empty here. To take the entry out, press Remove."); }
      const old = last; last = t.value;
      try { await langDo({ do: "set", file: file(c), key: row.key, text: t.value, scope }); } catch (e) { last = old; throw e; }
      about();
    }));
    return t;
  };
  el.append(info, ...shown.map(c => h("div", {}, box(c), Object.keys(row.over[c] || {}).map(s => h("label", { class: "own" }, h("span", {}, s), box(c, s))))));
  about();
  return el;
}

// ---- the panel on the right --------------------------------------------------------------------------------------
function langDrawer(title, ...body) {
  const d = $("drawer");
  S.sprite = null;
  d.replaceChildren(h("div", { class: "bar" }, h("strong", { class: "grow" }, title), h("button", { onclick: () => { d.hidden = true; } }, "Close")), ...body.flat(3).filter(Boolean));
  d.hidden = false;
  const i = d.querySelector("input"); if (i) i.focus();
}
function langNew(g) {
  const code = h("input", { type: "text", placeholder: "pt_br", "aria-label": "Language code" });
  return [h("p", {}, "Minecraft's code for the language, such as pt_br, de_de or ja_jp. Entries you leave empty show in English."),
    h("div", { class: "bar" }, code, h("button", { class: "main", onclick: act(async () => { await langDo({ do: "add", id: g.id, code: code.value }); L.code = code.value.trim().toLowerCase().replace("-", "_"); $("drawer").hidden = true; await draw(); }) }, "Add"))];
}
function langEntry(g, shown, file) {
  const key = h("input", { type: "text", class: "mono", placeholder: "item." + g.id + ".name", "aria-label": "Name of the entry" }), boxes = shown.map(c => h("textarea", { rows: 2, "aria-label": c }));
  const after = h("select", { "aria-label": "Goes after" }, h("option", { value: "" }, "The end"), g.rows.map(r => h("option", { value: r.key }, r.key)));
  key.addEventListener("input", () => {      // next to the entries that start the same
    let best = "", most = 0;
    for (const r of g.rows) { let n = 0; while (n < key.value.length && r.key[n] === key.value[n]) n++; if (n >= most && n > 4) { most = n; best = r.key; } }
    after.value = best;
  });
  return [h("p", {}, "It goes into every version."), h("label", { class: "field" }, "Name", key), shown.map((c, i) => h("label", { class: "field" }, c, boxes[i])), h("label", { class: "field" }, "Goes after", after),
    h("div", { class: "bar" }, h("button", { class: "main", onclick: act(async () => {
      const name = key.value.trim();
      if (!name || !boxes[0].value) throw new Error("It needs a name and a text");
      if (g.rows.some(r => r.key === name && r.text[shown[0]] != null)) throw new Error("There is already an entry with that name");
      for (let i = 0; i < shown.length; i++) if (boxes[i].value) await langDo({ do: "set", file: file(shown[i]), key: name, text: boxes[i].value, after: after.value || null });
      $("drawer").hidden = true; await draw();
      const row = [...document.querySelectorAll(".texts code")].find(x => x.textContent === name); if (row) row.scrollIntoView({ block: "center" });
    }) }, "Add"))];
}
async function langHistory(file) {
  const r = await get("history", { id: "lang/" + file });
  langDrawer("History of " + file.split("/").pop(), h("p", { class: "dim" }, "Kept at every export. Restoring brings back the whole file here; the mod changes when you export."),
    r.versions.map(v => h("div", { class: "old text" }, h("span", {}, v.when), h("button", { onclick: act(async () => { await langDo({ do: "restore", file, hash: v.hash }); $("drawer").hidden = true; await draw(); toast("Restored. Export to put it into the mod."); }) }, "Restore"))));
}

// ---- its part of the Changes tab ---------------------------------------------------------------------------------
async function langChanges() {
  await loadLang();
  const settle = (c, take) => act(async () => { await langDo({ do: "settle", file: c.file, key: c.key, text: c.text, take }); await draw(); });
  const text = t => t == null ? h("em", { class: "dim" }, "not there") : t.startsWith(RAW) ? t.slice(1) : t;
  const ask = L.data.conflicts.map(c => h("div", { class: "wording" }, h("div", {}, h("code", {}, c.key), h("div", { class: "dim" }, c.file + ", in " + c.targets.join(", "))),
    h("div", {}, h("div", { class: "dim" }, "Manager's copy"), text(c.mine)), h("div", {}, h("div", { class: "dim" }, "In the mod's files"), text(c.text)), h("div", { class: "bar" }, h("button", { onclick: settle(c, false) }, "Keep the manager's copy"), h("button", { onclick: settle(c, true) }, "Use the mod's files"))));
  const mine = L.data.groups.flatMap(g => g.rows.flatMap(r => Object.entries(r.changed).map(([c, was]) => {
    const own = Object.entries(r.over[c] || {});
    return h("div", { class: "wording" }, h("div", {}, h("code", {}, r.key), h("div", { class: "dim" }, g.id + " " + c)), h("div", {}, text(was)), h("div", {}, text(r.text[c]), own.map(([s, t]) => h("div", { class: "dim" }, s + ": ", text(t)))),
      h("div", { class: "bar" }, h("button", { onclick: act(async () => { await langDo({ do: "back", file: g.langs.find(l => l.code === c).file, key: r.key }); await draw(); }) }, "Put back")));
  })));
  return { ask, mine };
}
