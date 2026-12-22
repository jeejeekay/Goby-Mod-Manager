"use strict";
/* The shapes that worn textures go on. Minecraft keeps these in its code, not in model files, so they are listed here.
   A part is one box: at (pivot), turn (degrees), box [x, y, z, width, height, depth], tex (corner in the texture), grow
   (how far it stands off the body), mirror, piece (which armor piece it belongs to), use ("inner": the leggings texture).
   Coordinates are Minecraft's own for creatures: y goes down, the front is towards -z, the ground is at y 24.
   A mod's settings can add shapes in the same form ("preview"). */
const SHAPES = (() => {
  const at = (at, parts, turn) => parts.map(p => ({ at, turn, ...p }));
  const limb = (piece, tex, grow, use) => [[-1, false], [1, true]].flatMap(([side, mirror]) =>
    at([side * 1.9, 12, 0], [{ box: [-2, 0, -2, 4, 12, 4], tex, grow, mirror, piece, use }]));
  const person = [
    ...at([0, 0, 0], [{ box: [-4, -8, -4, 8, 8, 8] }, { box: [-4, 0, -2, 8, 12, 4] }]),
    ...at([-5, 2, 0], [{ box: [-3, -2, -2, 4, 12, 4] }]), ...at([5, 2, 0], [{ box: [-1, -2, -2, 4, 12, 4] }]),
    ...at([-1.9, 12, 0], [{ box: [-2, 0, -2, 4, 12, 4] }]), ...at([1.9, 12, 0], [{ box: [-2, 0, -2, 4, 12, 4] }])];
  const humanoid = { size: [64, 32], body: person, parts: [
    ...at([0, 0, 0], [{ box: [-4, -8, -4, 8, 8, 8], tex: [0, 0], grow: 1, piece: "Helmet" },
      { box: [-4, -8, -4, 8, 8, 8], tex: [32, 0], grow: 1.5, piece: "Helmet" },
      { box: [-4, 0, -2, 8, 12, 4], tex: [16, 16], grow: 1, piece: "Chestplate" },
      { box: [-4, 0, -2, 8, 12, 4], tex: [16, 16], grow: 0.5, piece: "Leggings", use: "inner" }]),
    ...at([-5, 2, 0], [{ box: [-3, -2, -2, 4, 12, 4], tex: [40, 16], grow: 1, piece: "Chestplate" }]),
    ...at([5, 2, 0], [{ box: [-1, -2, -2, 4, 12, 4], tex: [40, 16], grow: 1, mirror: true, piece: "Chestplate" }]),
    ...limb("Leggings", [0, 16], 0.4, "inner"), ...limb("Boots", [0, 16], 0.9)] };

  const out = [-0.1, 0.5, 0.3], inn = [-0.1, 0.3, 0.3], less = g => g.map(n => n - 0.1);
  const baby = { size: [64, 64], body: [
    ...at([0, 15.25, 0], [{ box: [-3, -6.25, -3, 6, 6, 6] }]), ...at([0, 17.5, 0], [{ box: [-2, -2.5, -1, 4, 5, 2] }]),
    ...at([-3, 15.5, 0], [{ box: [-1, -0.5, -1, 2, 5, 2] }]), ...at([3, 15.5, 0], [{ box: [-1, -0.5, -1, 2, 5, 2] }]),
    ...at([-1, 20, 0], [{ box: [-1, 0, -1, 2, 4, 2] }]), ...at([1, 20, 0], [{ box: [-1, 0, -1, 2, 4, 2] }])], parts: [
    ...at([0, 15, 0], [{ box: [-4.5, -7, -4.5, 9, 8, 8], tex: [0, 0], grow: out, piece: "Helmet" }]),
    ...at([0, 18, 0], [{ box: [-3, -3, -1.5, 6, 5, 3], tex: [0, 17], grow: out, piece: "Chestplate" }]),
    ...at([-3.5, 15.5, 0], [{ box: [-1, 0, -1.53, 2, 5, 3], tex: [30, 25], grow: out, piece: "Chestplate" }]),
    ...at([3.5, 15.5, 0], [{ box: [-1, 0, -1.53, 2, 5, 3], tex: [30, 17], grow: out, piece: "Chestplate" }]),
    ...at([0, 19, 0], [{ box: [-3, -1.2, -1.49, 5.9, 2, 2.9], tex: [0, 36], grow: less(inn), piece: "Leggings" }]),
    ...at([1.5, 20, 0.5], [{ box: [-2, -0.2, -2, 3, 4, 3], tex: [18, 24], grow: less(inn), piece: "Leggings" },
      { box: [-2, 2.9, -2, 3, 1, 3], tex: [0, 25], grow: out, piece: "Boots" }]),
    ...at([-1.5, 20, 0.5], [{ box: [-1, -0.2, -2, 3, 4, 3], tex: [18, 17], grow: less(inn), piece: "Leggings" },
      { box: [-1, 2.9, -2, 3, 1, 3], tex: [0, 29], grow: out, mirror: true, piece: "Boots" }])] };

  const plain = parts => parts.map(p => ({ at: p.at, turn: p.turn, box: p.box }));
  const horseParts = [
    ...at([0, 11, 5], [{ box: [-5, -8, -17, 10, 10, 22], tex: [0, 32], grow: 0.05 }]),
    ...at([0, 4, -12], [{ box: [-2.05, -6, -2, 4, 12, 7], tex: [0, 35] }, { box: [-3, -11, -2, 6, 5, 7], tex: [0, 13], grow: 0.1 },
      { box: [-1, -11, 5.01, 2, 16, 2], tex: [56, 36], grow: 0.1 }, { box: [-2, -11, -7, 4, 5, 5], tex: [0, 25], grow: 0.1 },
      { box: [0.55, -13, 4, 2, 3, 1], tex: [19, 16] }, { box: [-2.55, -13, 4, 2, 3, 1], tex: [19, 16] }], [30, 0, 0]),
    ...at([4, 14, 7], [{ box: [-3, -1.01, -1, 4, 11, 4], tex: [48, 21], grow: 0.1, mirror: true }]),
    ...at([-4, 14, 7], [{ box: [-1, -1.01, -1, 4, 11, 4], tex: [48, 21], grow: 0.1 }]),
    ...at([4, 14, -10], [{ box: [-3, -1.01, -1.9, 4, 11, 4], tex: [48, 21], grow: 0.1, mirror: true }]),
    ...at([-4, 14, -10], [{ box: [-1, -1.01, -1.9, 4, 11, 4], tex: [48, 21], grow: 0.1 }]),
    ...at([0, 6, 7], [{ box: [-1.5, 0, 0, 3, 14, 4], tex: [42, 36], grow: 0.1 }], [30, 0, 0])];

  const shell = [{ box: [-7, -10, -7, 14, 10, 16], tex: [0, 0], grow: 0.01 }, { box: [-7, 0, -7, 14, 8, 20], tex: [0, 26], grow: 0.01 },
    { box: [-7, 0, 6, 14, 8, 0], tex: [48, 26] }];
  const nautilus = { size: [128, 128], parts: [...at([0, 16, -1], shell),
    ...at([0, 20.5, 6.3], [{ box: [-5, -4.51, -3, 10, 8, 14], tex: [0, 54] }, { box: [-5, -4.51, 7, 10, 8, 0], tex: [0, 76] }]),
    ...at([0, 17.99, 13.3], [{ box: [-5, -2, 0, 10, 4, 4], tex: [54, 54], grow: -0.001 }]),
    ...at([0, 19.99, 13.8], [{ box: [-3, -2, -0.5, 6, 4, 4], tex: [54, 70] }]),
    ...at([0, 21.99, 13.3], [{ box: [-5, -1.98, 0, 10, 4, 4], tex: [54, 62], grow: -0.001 }])] };

  const wolfLeg = mirror => ({ box: [0, 0, -1, 2, 8, 2], tex: [0, 18], grow: 0.2, mirror });
  const wolfParts = [
    ...at([-1, 13.5, -7], [{ box: [-2, -3, -2, 6, 6, 4], tex: [0, 0], grow: 0.2 }, { box: [-2, -5, 0, 2, 2, 1], tex: [16, 14], grow: 0.2 },
      { box: [2, -5, 0, 2, 2, 1], tex: [16, 14], grow: 0.2 }, { box: [-0.5, -0.001, -5, 3, 3, 4], tex: [0, 10], grow: 0.2 }]),
    ...at([0, 14, 2], [{ box: [-3, -2, -3, 6, 9, 6], tex: [18, 14], grow: 0.2 }], [90, 0, 0]),
    ...at([-1, 14, -3], [{ box: [-3, -3, -3, 8, 6, 7], tex: [21, 0], grow: 0.2 }], [90, 0, 0]),
    ...at([-2.5, 16, 7], [wolfLeg(true)]), ...at([0.5, 16, 7], [wolfLeg(false)]), ...at([-2.5, 16, -4], [wolfLeg(true)]), ...at([0.5, 16, -4], [wolfLeg(false)]),
    ...at([-1, 12, 8], [{ box: [0, 0, -1, 2, 8, 2], tex: [9, 18], grow: 0.2 }], [36, 0, 0])];

  const wings = { size: [64, 32], back: true, body: person, parts: [
    ...at([5, 0, 0], [{ box: [-10, 0, 0, 10, 20, 2], tex: [22, 0], grow: 1 }], [15, 0, -15]),
    ...at([-5, 0, 0], [{ box: [0, 0, 0, 10, 20, 2], tex: [22, 0], grow: 1, mirror: true }], [15, 0, 15])] };

  return { humanoid, humanoid_baby: baby, wings, nautilus_body: { ...nautilus, body: plain(nautilus.parts) },
    horse_body: { size: [64, 64], parts: horseParts, body: plain(horseParts) }, wolf_body: { size: [64, 32], parts: wolfParts, body: plain(wolfParts) } };
})();

/* Which shape a texture goes on, from its name. Returns {shape, textures: {outer, inner}} of asset ids, or null. */
function wornShape(id, names, assets, preview) {
  const glob = g => new RegExp("^" + g.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".") + "$");
  for (const p of preview || []) {
    if (!(p.match || []).some(m => glob(m).test(id))) continue;
    const shape = typeof p.shape === "string" ? SHAPES[p.shape] : p.shape;
    if (shape) return { shape: typeof p.shape === "string" || p.shape.body ? shape : { body: SHAPES.humanoid.body, ...shape }, textures: { outer: id, inner: p.inner || id } };
  }
  const pre = (id.match(/^only-[^/]+\//) || [""])[0];
  const have = new Map(assets.flatMap(a => [a.id, ...(a.id.startsWith("only-") ? [] : a.names || [])].map(n => [n, a.id])));
  const find = n => have.get(pre + n) || have.get(n) || null;
  for (const full of [id.slice(pre.length), ...names]) {
    let m = full.match(/^(.*\/)?entity\/equipment\/(\w+)\/(.+)\.png$/);
    if (m) {
      const [, base, layer, name] = m, other = l => find(base + "entity/equipment/" + l + "/" + name + ".png");
      if (layer === "humanoid") return { shape: SHAPES.humanoid, textures: { outer: id, inner: other("humanoid_leggings") } };
      if (layer === "humanoid_leggings") return { shape: SHAPES.humanoid, textures: { outer: other("humanoid"), inner: id } };
      if (SHAPES[layer]) return { shape: SHAPES[layer], textures: { outer: id } };
    }
    m = full.match(/^(.*\/)?models\/armor\/(.+)_layer_([12])(_overlay)?\.png$/);
    if (m) {
      const mate = find(m[1] + "models/armor/" + m[2] + "_layer_" + (m[3] === "1" ? 2 : 1) + (m[4] || "") + ".png");
      return { shape: SHAPES.humanoid, textures: m[3] === "1" ? { outer: id, inner: mate } : { outer: mate, inner: id } };
    }
    if (/(^|\/)entity\/horse\/armor\/.+\.png$/.test(full)) return { shape: SHAPES.horse_body, textures: { outer: id } };
    if (/(^|\/)entity\/wolf\/wolf_armor.*\.png$/.test(full)) return { shape: SHAPES.wolf_body, textures: { outer: id } };
  }
  return null;
}
