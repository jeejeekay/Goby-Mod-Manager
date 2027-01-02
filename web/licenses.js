"use strict";
/* The Licenses page: what every mod shows on Modrinth, and changing it there. */
const LICENSES = ["MIT Code, All Rights Reserved Assets", "All Rights Reserved", "MIT"];
const licenseId = n => /^[A-Za-z0-9.+-]+$/.test(n) ? n : "LicenseRef-" + n.replace(/[^A-Za-z0-9.]+/g, "-").replace(/^[-.]+|[-.]+$/g, "");

async function licensesPage() {
  const d = await api("licenses"), ticked = new Set(), rows = h("tbody");
  const name = h("input", { type: "text", size: 44, "aria-label": "License", value: d.last || LICENSES[0], oninput: () => { start(); fill(); } });
  const go = h("button", { class: "main", onclick: act(async () => { await api("license", {}, { name: name.value, mods: [...ticked] }); openJob(); }) });
  const is = m => m.now && m.now.id === licenseId(name.value.trim()) && (!licenseId(name.value.trim()).startsWith("LicenseRef-") || m.now.link === m.link);
  const start = () => { ticked.clear(); d.mods.filter(m => m.now && !is(m)).forEach(m => ticked.add(m.key)); };
  const button = () => { go.textContent = "Change " + count(ticked.size, "mod") + " on Modrinth"; go.disabled = !ticked.size; };
  const url = (to, t) => h("a", { href: to, target: "_blank", rel: "noreferrer" }, t);
  const fill = () => {
    rows.replaceChildren(...d.mods.map(m => h("tr", {},
      h("td", {}, h("label", { class: "tick" }, h("input", { type: "checkbox", checked: ticked.has(m.key), disabled: !m.now, onchange: e => { ticked[e.target.checked ? "add" : "delete"](m.key); button(); } }), m.name)),
      h("td", {}, m.now ? [m.now.link ? url(m.now.link, m.now.name) : m.now.name, is(m) ? h("span", { class: "good" }, " \u2713") : null] : h("span", { class: "dim" }, m.problem || "No Modrinth project id")),
      h("td", {}, m.link ? url(m.link, "LICENSE") : h("span", { class: "dim" }, "Not on GitHub")),
      h("td", {}, !m.curseforge ? h("span", { class: "dim" }, "No project id") : !m.text ? h("span", { class: "dim" }, "No LICENSE file on this PC yet") : h("button", { onclick: act(async () => { await copy(m.text); toast("License text of " + m.name + " copied"); }) }, "Copy the text")))));
    button();
  };
  start(); fill();
  return [h("h1", {}, "Licenses"),
    h("p", {}, "The license people see on each mod's page. A name that isn't a standard license is shown as you write it, with a link to the mod's LICENSE file on GitHub."),
    h("div", { class: "bar" }, h("label", { class: "tick" }, "License", name), LICENSES.map(l => h("button", { class: "link", onclick: () => { name.value = l; start(); fill(); } }, l))),
    h("table", {}, h("thead", {}, h("tr", {}, ["Mod", "On Modrinth now", "Text it links to", "CurseForge"].map(t => h("th", {}, t)))), rows),
    h("div", { class: "bar after" }, keyBox("modrinth", draw), go),
    h("p", { class: "dim" }, "The Modrinth key needs Write projects, next to what uploading needs. Keys are only kept until you close the manager."),
    h("p", { class: "dim" }, "CurseForge has no way to do this from here. There, open the project in the ", url("https://authors.curseforge.com/", "author console"), ", choose Custom in its License tab and paste the text. Files that are already up keep the license that is inside them; the next upload carries the new one.")];
}
