"use strict";
/* Draws a sprite on its model. Everything is turned into four-cornered faces in one space (y up, 16 units to a block),
   then drawn with WebGL. A face is [4 points, 4 uv, way]; way says on which side of the points its outside is. Drag to turn, wheel to zoom. */
const Turn = {
  // Rotation about x, then y, then z, in degrees: the order Minecraft uses for creature parts and model elements.
  by([x, y, z]) {
    const [a, b, c] = [x, y, z].map(d => d * Math.PI / 180);
    const [sa, ca, sb, cb, sc, cc] = [Math.sin(a), Math.cos(a), Math.sin(b), Math.cos(b), Math.sin(c), Math.cos(c)];
    return [[cc * cb, cc * sb * sa - sc * ca, cc * sb * ca + sc * sa], [sc * cb, sc * sb * sa + cc * ca, sc * sb * ca - cc * sa], [-sb, cb * sa, cb * ca]];
  },
  point: (m, p) => m.map(r => r[0] * p[0] + r[1] * p[1] + r[2] * p[2]),
};

/* A box with its texture unfolded around it, as creature models have. Faces: [4 points, 4 uv, which way it faces], uv from 0 to 1. */
function boxFaces(part, size) {
  let [x0, y0, z0, w, hh, d] = part.box;
  const g = Array.isArray(part.grow) ? part.grow : [part.grow || 0, part.grow || 0, part.grow || 0], [u, v] = part.tex || [0, 0];
  let x1 = x0 + w + g[0], y1 = y0 + hh + g[1], z1 = z0 + d + g[2];
  x0 -= g[0]; y0 -= g[1]; z0 -= g[2];
  if (part.mirror) [x0, x1] = [x1, x0];
  const A = [x0, y0, z0], B = [x1, y0, z0], C = [x1, y1, z0], D = [x0, y1, z0], E = [x0, y0, z1], F = [x1, y0, z1], G = [x1, y1, z1], H = [x0, y1, z1];
  const faces = [
    [[F, E, A, B], u + d, v, u + d + w, v + d], [[C, D, H, G], u + d + w, v + d, u + d + w + w, v],
    [[A, E, H, D], u, v + d, u + d, v + d + hh], [[B, A, D, C], u + d, v + d, u + d + w, v + d + hh],
    [[F, B, C, G], u + d + w, v + d, u + d + w + d, v + d + hh], [[E, F, G, H], u + d + w + d, v + d, u + d + w + d + w, v + d + hh]];
  const m = part.turn && Turn.by(part.turn), at = part.at || [0, 0, 0];
  const place = p => { const q = m ? Turn.point(m, p) : p; return [-(q[0] + at[0]), 24 - (q[1] + at[1]), q[2] + at[2]]; };
  return faces.map(([ps, a, b, c, e]) => [ps.map(place), [[c, b], [a, b], [a, e], [c, e]].map(([s, t]) => [s / size[0], t / size[1]]), part.mirror ? -1 : 1]);
}

/* The elements of a model file. Returns [texture name, points, uv]. */
function elementFaces(elements) {
  const out = [];
  for (const el of elements) {
    if (!el || !el.from || !el.to) continue;
    const [x0, y0, z0] = el.from, [x1, y1, z1] = el.to;
    const sides = {
      north: [[[x1, y1, z0], [x0, y1, z0], [x0, y0, z0], [x1, y0, z0]], [16 - x1, 16 - y1, 16 - x0, 16 - y0]],
      south: [[[x0, y1, z1], [x1, y1, z1], [x1, y0, z1], [x0, y0, z1]], [x0, 16 - y1, x1, 16 - y0]],
      east: [[[x1, y1, z1], [x1, y1, z0], [x1, y0, z0], [x1, y0, z1]], [16 - z1, 16 - y1, 16 - z0, 16 - y0]],
      west: [[[x0, y1, z0], [x0, y1, z1], [x0, y0, z1], [x0, y0, z0]], [z0, 16 - y1, z1, 16 - y0]],
      up: [[[x0, y1, z0], [x1, y1, z0], [x1, y1, z1], [x0, y1, z1]], [x0, z0, x1, z1]],
      down: [[[x0, y0, z1], [x1, y0, z1], [x1, y0, z0], [x0, y0, z0]], [x0, 16 - z1, x1, 16 - z0]] };
    let place = p => p;
    const r = el.rotation;
    if (r) {
      const o = r.origin || [8, 8, 8], angles = r.axis ? ["x", "y", "z"].map(a => a === r.axis ? r.angle || 0 : 0) : [r.x || 0, r.y || 0, r.z || 0];
      const m = Turn.by(angles);
      const s = r.rescale ? [0, 1, 2].map(i => 1 / Math.max(...m.map(row => Math.abs(row[i])))) : [1, 1, 1];
      place = p => Turn.point(m, p.map((c, i) => (c - o[i]) * s[i])).map((c, i) => c + o[i]);
    }
    for (const [side, face] of Object.entries(el.faces || {})) {
      if (!sides[side] || !face) continue;
      const [ps, own] = sides[side], [a, b, c, d] = face.uv || own, k = ((face.rotation || 0) / 90 * 3) % 4;
      const uv = [[a, b], [c, b], [c, d], [a, d]].map(([s, t]) => [s / 16, t / 16]);
      out.push([String(face.texture || "").replace(/^#/, ""), ps.map(place), ps.map((_, i) => uv[(i + k) % 4])]);
    }
  }
  return out;
}

/* A flat sprite one pixel thick, as items are in the hand. */
function spriteFaces(img) {
  const w = img.width, hh = img.height, u = 16 / w, v = 16 / hh, solid = (x, y) => x >= 0 && y >= 0 && x < w && y < hh && img.alpha(x, y) > 0;
  const out = [[[[0, 16, 8.5], [16, 16, 8.5], [16, 0, 8.5], [0, 0, 8.5]], [[0, 0], [1, 0], [1, 1], [0, 1]]],
    [[[16, 16, 7.5], [0, 16, 7.5], [0, 0, 7.5], [16, 0, 7.5]], [[1, 0], [0, 0], [0, 1], [1, 1]]]];
  for (let y = 0; y < hh; y++) for (let x = 0; x < w; x++) {
    if (!solid(x, y)) continue;
    const X = x * u, Y = 16 - y * v, c = [(x + 0.5) / w, (y + 0.5) / hh], uv = [c, c, c, c];
    if (!solid(x, y - 1)) out.push([[[X, Y, 7.5], [X + u, Y, 7.5], [X + u, Y, 8.5], [X, Y, 8.5]], uv]);
    if (!solid(x, y + 1)) out.push([[[X, Y - v, 8.5], [X + u, Y - v, 8.5], [X + u, Y - v, 7.5], [X, Y - v, 7.5]], uv]);
    if (!solid(x - 1, y)) out.push([[[X, Y, 7.5], [X, Y, 8.5], [X, Y - v, 8.5], [X, Y - v, 7.5]], uv]);
    if (!solid(x + 1, y)) out.push([[[X + u, Y, 8.5], [X + u, Y, 7.5], [X + u, Y - v, 7.5], [X + u, Y - v, 8.5]], uv]);
  }
  return out.map(f => [...f, -1]);
}

class ModelView {
  constructor() {
    this.canvas = document.createElement("canvas");
    this.canvas.className = "model"; this.canvas.tabIndex = 0;
    this.canvas.setAttribute("role", "img");
    this.canvas.setAttribute("aria-label", "The sprite on its model. Drag or use the arrow keys to turn it, wheel or + and - to zoom.");
    this.images = new Map(); this.textures = new Map(); this.groups = []; this.home = [0, 0]; this.zoom = 1;
    this.start();
    const c = this.canvas;
    c.addEventListener("webglcontextlost", e => e.preventDefault());
    c.addEventListener("webglcontextrestored", () => { this.start(); this.textures.clear(); this.upload(); });
    c.addEventListener("pointerdown", e => { c.setPointerCapture(e.pointerId); this.drag = [e.clientX, e.clientY]; });
    c.addEventListener("pointermove", e => { if (!this.drag) return; this.turn((e.clientX - this.drag[0]) * 0.6, (e.clientY - this.drag[1]) * 0.6); this.drag = [e.clientX, e.clientY]; });
    for (const n of ["pointerup", "pointercancel"]) c.addEventListener(n, () => { this.drag = null; });
    c.addEventListener("wheel", e => { e.preventDefault(); this.scale(Math.exp(-e.deltaY * 0.0012)); }, { passive: false });
    c.addEventListener("dblclick", () => this.reset());
    c.addEventListener("keydown", e => {
      const k = { ArrowLeft: [-10, 0], ArrowRight: [10, 0], ArrowUp: [0, -10], ArrowDown: [0, 10] }[e.key];
      if (k) this.turn(...k); else if (e.key === "+" || e.key === "=") this.scale(1.15); else if (e.key === "-") this.scale(0.87); else return;
      e.preventDefault();
    });
    new ResizeObserver(() => this.draw()).observe(c);
  }
  turn(x, y) { this.yaw += x; this.pitch = Math.max(-89, Math.min(89, this.pitch + y)); this.draw(); }
  scale(by) { this.zoom = Math.max(0.4, Math.min(8, this.zoom * by)); this.draw(); }
  reset() { [this.yaw, this.pitch] = this.home; this.zoom = 1; this.draw(); }
  start() {
    const gl = this.gl = this.canvas.getContext("webgl", { antialias: true, alpha: true, premultipliedAlpha: true });
    if (!gl) return;
    const shader = (kind, text) => { const s = gl.createShader(kind); gl.shaderSource(s, text); gl.compileShader(s); return s; };
    const p = this.program = gl.createProgram();
    gl.attachShader(p, shader(gl.VERTEX_SHADER, `attribute vec3 at; attribute vec2 uv; attribute vec3 normal; attribute vec4 edge; uniform mat4 view; uniform mat3 spin;
      varying vec2 t; varying vec4 e; varying float light;
      void main() { gl_Position = view * vec4(at, 1.0); t = uv; e = edge; vec3 n = normalize(spin * normal);
        light = 0.7 + 0.3 * max(0.0, dot(n, normalize(vec3(-0.35, 0.75, 0.6)))); }`));
    gl.attachShader(p, shader(gl.FRAGMENT_SHADER, `precision highp float; varying vec2 t; varying vec4 e; varying float light; uniform sampler2D tex; uniform vec4 flat_; uniform float pass_;
      void main() { vec4 c = flat_.a > 0.0 ? flat_ : texture2D(tex, clamp(t, e.xy, e.zw));
        if (c.a < 0.01 || (pass_ < 0.5 && c.a < 0.99) || (pass_ > 0.5 && c.a >= 0.99)) discard;
        gl_FragColor = vec4(c.rgb * light * c.a, c.a); }`));
    gl.linkProgram(p);
    this.buffer = gl.createBuffer();
  }
  /* groups: [{url, faces | sprite: true, flat: [r, g, b, a]}]. Pictures that are tall strips count as animations: the first frame is used. */
  async show(groups, { key, home, strips, fit }) {
    const run = this.run = (this.run || 0) + 1;
    await Promise.all(groups.filter(g => g.url).map(g => this.picture(g.url, strips)));
    if (run !== this.run) return;
    for (const u of [...this.images.keys()]) if (!groups.some(g => g.url === u)) { this.images.delete(u); if (this.textures.has(u)) { this.gl && this.gl.deleteTexture(this.textures.get(u)); this.textures.delete(u); } }
    this.groups = groups.map(g => ({ ...g, faces: g.sprite ? (this.images.get(g.url) ? spriteFaces(this.images.get(g.url)) : []) : g.faces }));
    if (key !== this.key) { this.key = key; this.home = home; [this.yaw, this.pitch] = home; this.zoom = 1; }
    this.fit = fit; this.upload();
  }
  async picture(url, strips) {
    if (this.images.has(url)) return;
    const img = new Image();
    img.src = url;
    try { await img.decode(); } catch { this.images.set(url, null); return; }
    const c = document.createElement("canvas"), w = img.naturalWidth, all = img.naturalHeight, hh = strips && all > w && all % w === 0 ? w : all;
    c.width = w; c.height = hh;
    const x = c.getContext("2d", { willReadFrequently: true });
    x.drawImage(img, 0, 0);
    const data = x.getImageData(0, 0, w, hh);
    this.images.set(url, { width: w, height: hh, data, alpha: (a, b) => data.data[(b * w + a) * 4 + 3] });
  }
  upload() {
    const gl = this.gl;
    if (!gl) return;
    const data = [];
    let lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9];
    for (const g of this.groups) {
      g.first = data.length / 12;
      for (const [ps, uv, way] of g.faces) {
        const a = ps[1].map((c, i) => c - ps[0][i]), b = ps[2].map((c, i) => c - ps[0][i]);
        const n = [a[2] * b[1] - a[1] * b[2], a[0] * b[2] - a[2] * b[0], a[1] * b[0] - a[0] * b[1]].map(c => way === -1 ? c : -c);
        // Smoothed edges would otherwise pick up a hair of the neighbouring part of the picture.
        const [us, vs] = [0, 1].map(k => uv.map(p => p[k])), edge = [Math.min(...us) + 1e-4, Math.min(...vs) + 1e-4, Math.max(...us) - 1e-4, Math.max(...vs) - 1e-4];
        if (edge[0] > edge[2]) edge[0] = edge[2] = us[0];
        if (edge[1] > edge[3]) edge[1] = edge[3] = vs[0];
        for (const i of [0, 1, 2, 0, 2, 3]) data.push(...ps[i], ...uv[i], ...n, ...edge);
        if (g.url || !this.groups.some(o => o.url)) for (const p of ps) { lo = lo.map((c, i) => Math.min(c, p[i])); hi = hi.map((c, i) => Math.max(c, p[i])); }
      }
      g.count = data.length / 12 - g.first;
      const img = g.url && this.images.get(g.url);
      if (img && !this.textures.has(g.url)) {
        const t = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, t);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img.data);
        for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.NEAREST], [gl.TEXTURE_MAG_FILTER, gl.NEAREST], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
        this.textures.set(g.url, t);
      }
    }
    if (this.fit) [lo, hi] = this.fit;
    this.middle = lo[0] > hi[0] ? [0, 0, 0] : lo.map((c, i) => (c + hi[i]) / 2);
    this.reach = lo[0] > hi[0] ? 16 : Math.max(4, Math.hypot(...hi.map((c, i) => c - lo[i])) / 2);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW);
    this.draw();
  }
  draw() {
    if (this.waiting) return;
    this.waiting = requestAnimationFrame(() => { this.waiting = 0; this.paint(); });
  }
  paint() {
    const gl = this.gl, c = this.canvas, px = window.devicePixelRatio || 1;
    if (!gl || !this.middle || !c.clientWidth) return;
    const w = Math.round(c.clientWidth * px), hh = Math.round(c.clientHeight * px);
    if (c.width !== w || c.height !== hh) { c.width = w; c.height = hh; }
    gl.viewport(0, 0, w, hh);
    gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL); gl.frontFace(gl.CW); gl.cullFace(gl.BACK);
    gl.useProgram(this.program);
    const [a, b] = [this.yaw, this.pitch].map(d => d * Math.PI / 180), [sa, ca, sb, cb] = [Math.sin(a), Math.cos(a), Math.sin(b), Math.cos(b)];
    const spin = [[ca, 0, sa], [sb * sa, cb, -sb * ca], [-cb * sa, sb, cb * ca]], far = this.reach * 4.2, focal = 4.1 * this.zoom;
    const move = spin.map(r => -(r[0] * this.middle[0] + r[1] * this.middle[1] + r[2] * this.middle[2]));
    const sx = focal * Math.min(1, hh / w), sy = focal * Math.min(1, w / hh), near = this.reach * 0.5, end = this.reach * 9;
    const k = (end + near) / (near - end), l = 2 * end * near / (near - end);
    const view = [];
    for (let i = 0; i < 3; i++) view.push(sx * spin[0][i], sy * spin[1][i], k * spin[2][i], -spin[2][i]);
    view.push(sx * move[0], sy * move[1], k * (move[2] - far) + l, far - move[2]);
    gl.uniformMatrix4fv(gl.getUniformLocation(this.program, "view"), false, view);
    gl.uniformMatrix3fv(gl.getUniformLocation(this.program, "spin"), false, [0, 1, 2].flatMap(i => spin.map(r => r[i])));
    gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer);
    for (const [name, n, from] of [["at", 3, 0], ["uv", 2, 12], ["normal", 3, 20], ["edge", 4, 32]]) { const i = gl.getAttribLocation(this.program, name); gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, n, gl.FLOAT, false, 48, from); }
    for (const pass of [0, 1]) {
      gl.uniform1f(gl.getUniformLocation(this.program, "pass_"), pass);
      gl.depthMask(!pass);
      if (pass) { gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); } else gl.disable(gl.BLEND);
      for (const g of this.groups) {
        const t = this.textures.get(g.url), flat = g.flat || (t ? null : [0.75, 0.2, 0.65, 1]);
        if (!g.count) continue;
        // Armor shows its inside too, as in the game; models only their outside.
        if (g.outside || g.sprite) gl.enable(gl.CULL_FACE); else gl.disable(gl.CULL_FACE);
        if (t) gl.bindTexture(gl.TEXTURE_2D, t);
        gl.uniform4fv(gl.getUniformLocation(this.program, "flat_"), flat || [0, 0, 0, 0]);
        gl.drawArrays(gl.TRIANGLES, g.first, g.count);
      }
    }
    gl.depthMask(true);
  }
}
