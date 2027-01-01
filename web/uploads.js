"use strict";
/* The Uploads tab: every version that went up before, with its notes. */
const onDay = s => s ? new Date(s * 1000).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" }) : "date not known";

async function uploadsPage() {
  const box = h("div"), key = S.key;
  const fill = (d, busy) => box.replaceChildren(...[
    h("div", { class: "bar" }, h("span", { class: "dim" }, busy ? "Asking Modrinth\u2026" : d.asked ? "Read from Modrinth " + dated(d.asked) : ""), h("span", { class: "grow" }), h("button", { disabled: busy, onclick: act(() => load(d)) }, "Refresh")),
    d.problem ? h("div", { class: "note" }, d.problem) : null,
    !d.sites.modrinth && !d.sites.curseforge ? h("p", { class: "dim" }, "This mod has no Modrinth or CurseForge project id yet. Add them under Settings.") : null,
    !d.updates.length && !busy ? h("p", { class: "dim" }, "Nothing was uploaded yet, as far as the manager knows.") : null,
    ...d.updates.map(u => updateBox(u, d.sites))].filter(Boolean));
  const load = async old => { fill(old, true); const d = await get("uploads"); if (S.key === key) fill(d, false); };
  const known = await get("uploads", { quick: 1 });
  if (known.sites.modrinth) load(known).catch(e => { known.problem = e.message; fill(known, false); }); else fill(known, false);
  return box;
}

function updateBox(u, sites) {
  const n = s => u.files.filter(f => s in f.sites).length, all = u.files.length;
  const kind = u.channels.filter(c => c !== "release"), last = onDay(u.until);
  const went = Object.keys(SITES).filter(s => sites[s] || n(s)).map(s => h("span", { class: n(s) ? "" : "dim" }, SITES[s] + ": " + (n(s) === all ? count(all, "file") : n(s) ? n(s) + " of " + count(all, "file") : "no record")));
  const mark = (f, s) => !(s in f.sites) ? h("span", { class: "dim" }, "no record") : onDay(f.sites[s]);
  return h("section", { class: "update" },
    h("div", { class: "bar" }, h("h2", {}, u.version), h("span", { class: "dim" }, onDay(u.when) + (u.when && last !== onDay(u.when) ? " to " + last : "")), kind.length ? h("span", { class: "kind" }, kind.join(", ")) : null),
    u.notes.length ? u.notes.map(x => h("div", { class: "notes" }, u.notes.length > 1 ? h("div", { class: "dim" }, x.files.length > 4 ? count(x.files.length, "file") : x.files.join(", ")) : null, x.text))
      : h("p", { class: "dim" }, "No notes are known for this one."),
    h("details", {}, h("summary", {}, went.flatMap((x, i) => i ? [", ", x] : [x]), u.downloads == null ? null : h("span", { class: "dim" }, ", " + count(u.downloads, "download") + " on Modrinth")),
      h("table", {}, h("tr", {}, ["Minecraft", "Loader", "Modrinth", "CurseForge", "Downloads"].map(t => h("th", {}, t))),
        u.files.map(f => h("tr", { title: f.file }, h("td", {}, f.minecraft), h("td", {}, f.loader), h("td", {}, mark(f, "modrinth")), h("td", {}, mark(f, "curseforge")), h("td", {}, f.downloads == null ? "" : f.downloads))))));
}

/* In the Upload step: what went up last, next to the new notes. */
function lastUpload(log) {
  const box = h("div", { class: "last" }), key = S.key;
  const fill = d => {
    const u = d.updates.find(x => x.when) || d.updates[0];
    if (!u) return box.replaceChildren();
    const text = u.notes.length ? u.notes[u.notes.length - 1].text : "", same = text && log.value.trim() === text.trim();
    box.replaceChildren(...[h("div", {}, "Last upload: ", h("b", {}, u.version), ", " + onDay(u.until) + " ", h("button", { class: "link", onclick: () => { S.tab = "uploads"; draw().catch(e => toast(e.message)); } }, "All uploads")),
      text ? h("div", { class: "notes" }, text) : null, same ? h("div", { class: "bad" }, "The notes above are still the ones from " + u.version + ".") : null].filter(Boolean));
  };
  (async () => {
    let d = await get("uploads", { quick: 1 });
    log.addEventListener("input", () => fill(d));
    fill(d);
    if (d.sites.modrinth) { d = await get("uploads"); if (S.key === key) fill(d); }
  })().catch(() => {});
  return box;
}
