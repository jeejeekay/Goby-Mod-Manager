"use strict";
/* Plays recorded moves of a creature: its pieces as the game drew them, the boxes that can be hit, warnings, and which spots of the floor a
   blow meets. One unit is a block, y is up, 20 ticks are a second. What a recording holds is described in README.md. */
const STAGES = ["Winding up", "Striking", "Recovering", "Over"];
const STAGE_COLOURS = ["var(--wind)", "var(--strike)", "var(--rest)", "var(--line)"];
const BOX = [[0.12, 0.66, 0.56], [0.93, 0.56, 0.10], [0.55, 0.42, 0.88]], RED = [0.88, 0.22, 0.18], HIGH = [0.86, 0.24, 0.72], WARN = [0.96, 0.45, 0.40], GOLD = [0.98, 0.76, 0.22];
const rgb = c => [(c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255];

/** A row of 13 numbers for each tick. In the file each is what it differs by from the one before, and ticks a piece goes straight on in are left out. */
function unpack([mesh, first, length, text, ticks]) {
  const bytes = s => Uint8Array.from(atob(s), c => c.charCodeAt(0)), steps = new DataView(bytes(text).buffer), all = new Int16Array(length * 13);
  let at = 0;
  const keys = ticks ? Array.from(bytes(ticks), d => at += d) : null, n = keys ? keys.length : length;
  for (let c = 0, o = 0; c < 13; c++) for (let i = 0, last = 0, was = 0; i < n; i++, o += 2) {
    const t = keys ? keys[i] : i, v = last + steps.getInt16(o, true) << 16 >> 16;
    for (let k = was + 1; k < t; k++) all[k * 13 + c] = last + (v - last) * (k - was) / (t - was);
    all[t * 13 + c] = last = v; was = t;
  }
  return { mesh, first, length, all };
}

class MovesView {
  constructor() {
    const c = this.canvas = document.createElement("canvas");
    c.className = "model"; c.tabIndex = 0; c.setAttribute("role", "img");
    this.show = { creature: true, boxes: true, floor: true, warnings: true, all: false, follow: false };
    this.time = 0; this.textures = new Map(); this.reset();
    const hands = new Map();
    c.addEventListener("contextmenu", e => e.preventDefault());
    c.addEventListener("pointerdown", e => { c.setPointerCapture(e.pointerId); hands.set(e.pointerId, [e.clientX, e.clientY]); });
    c.addEventListener("pointermove", e => {
      const was = hands.get(e.pointerId);
      if (!was) return;
      const dx = e.clientX - was[0], dy = e.clientY - was[1], other = [...hands].find(([k]) => k !== e.pointerId);
      if (other) {      // two fingers: closer, and along
        const [ox, oy] = other[1], d = (x, y) => Math.hypot(x - ox, y - oy) || 1;
        this.far *= d(...was) / d(e.clientX, e.clientY); this.slide(dx / 2, dy / 2);
      } else if (e.buttons & 6 || e.shiftKey) this.slide(dx, dy);
      else this.turn(dx * 0.5, dy * 0.5);
      hands.set(e.pointerId, [e.clientX, e.clientY]); this.draw();
    });
    for (const n of ["pointerup", "pointercancel"]) c.addEventListener(n, e => hands.delete(e.pointerId));
    c.addEventListener("wheel", e => { e.preventDefault(); this.far = Math.max(3, Math.min(150, this.far * Math.exp(e.deltaY * 0.0012))); this.draw(); }, { passive: false });
    c.setAttribute("aria-label", "The creature, moving. Drag or use the arrow keys to turn, + and - to zoom.");
    c.addEventListener("keydown", e => {
      const k = { ArrowLeft: [-10, 0], ArrowRight: [10, 0], ArrowUp: [0, 10], ArrowDown: [0, -10] }[e.key];
      if (k) this.turn(...k); else if (e.key === "+" || e.key === "=") this.far *= 0.87; else if (e.key === "-") this.far *= 1.15; else return;
      e.preventDefault(); this.draw();
    });
    c.addEventListener("webglcontextlost", e => e.preventDefault());
    c.addEventListener("webglcontextrestored", () => { this.start(); this.textures.clear(); this.load(this.record, this.where); });
    this.start();
    new ResizeObserver(() => this.draw()).observe(c);
  }
  reset(yaw = -35, pitch = 28) { this.yaw = yaw; this.pitch = pitch; this.far = this.record ? (this.record.reach || 12) * 1.75 : 30; this.aim = [0, 1.5, 0]; }
  turn(x, y) { this.yaw += x; this.pitch = Math.max(-20, Math.min(89, this.pitch + y)); this.draw(); }
  slide(x, y) {
    const k = this.far / (this.canvas.clientHeight || 400) * 0.9, [r, u] = this.axes();
    this.aim = this.aim.map((a, i) => a - r[i] * x * k + u[i] * y * k);
  }
  axes() {
    const a = this.yaw * Math.PI / 180, b = this.pitch * Math.PI / 180, [sa, ca, sb, cb] = [Math.sin(a), Math.cos(a), Math.sin(b), Math.cos(b)];
    return [[ca, 0, sa], [sa * sb, cb, -ca * sb], [-sa * cb, sb, ca * cb]];      // right, up, towards the viewer
  }

  start() {
    const gl = this.gl = this.canvas.getContext("webgl2", { antialias: true, alpha: true, premultipliedAlpha: true });
    if (!gl) return;
    const make = (v, f) => {
      const p = gl.createProgram();
      for (const [kind, text] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) { const s = gl.createShader(kind); gl.shaderSource(s, "#version 300 es\nprecision highp float;\n" + text); gl.compileShader(s); gl.attachShader(p, s); }
      gl.linkProgram(p);
      return p;
    };
    this.solid = make(`layout(location=0) in vec3 at; layout(location=1) in vec2 uv; layout(location=2) in vec3 colour; uniform mat4 view, node; out vec3 w; out vec2 t; out vec3 c;
      void main() { vec4 p = node * vec4(at, 1.0); w = p.xyz; t = uv; c = colour; gl_Position = view * p; }`,
      `in vec3 w; in vec2 t; in vec3 c; uniform sampler2D tex; uniform float textured; uniform vec3 tint; out vec4 o;
      void main() { vec4 a = textured > 0.5 ? texture(tex, t) : vec4(1.0); if (a.a < 0.1) discard; vec3 n = normalize(cross(dFdx(w), dFdy(w)));
        float light = 0.66 + 0.34 * max(0.0, dot(n, normalize(vec3(-0.35, 0.85, 0.4)))); o = vec4(a.rgb * c * tint * light * a.a, a.a); }`);
    this.flat = make(`layout(location=0) in vec3 at; layout(location=1) in vec4 colour; uniform mat4 view; out vec4 c; void main() { c = colour; gl_Position = view * vec4(at, 1.0); }`,
      `in vec4 c; out vec4 o; void main() { o = vec4(c.rgb * c.a, c.a); }`);
    this.line = make(`layout(location=0) in vec3 at; layout(location=1) in vec3 to; layout(location=2) in float side; layout(location=3) in vec4 colour; uniform mat4 view; uniform vec3 screen; out vec4 c;
      void main() { c = colour; vec4 a = view * vec4(at, 1.0), b = view * vec4(to, 1.0); vec2 d = (b.xy / max(b.w, 0.01) - a.xy / max(a.w, 0.01)) * screen.xy; d = normalize(d + vec2(1e-5, 0.0));
        a.xy += vec2(-d.y, d.x) * side * screen.z / screen.xy * a.w; a.z -= 0.0004 * a.w; gl_Position = a; }`,
      `in vec4 c; out vec4 o; void main() { o = vec4(c.rgb * c.a, c.a); }`);
    this.loose = gl.createBuffer();
  }

  /* record: as in the file. where(texture) gives the address of a picture. */
  load(record, where) {
    const gl = this.gl;
    this.record = record; this.where = where; this.move = null; this.reset();
    if (!gl || !record) return;
    for (const m of this.meshes || []) { gl.deleteBuffer(m.buffer); gl.deleteVertexArray(m.array); }
    this.meshes = record.meshes.map(m => {
      const f = m.faces, n = f.length / 20, out = new Float32Array(n * 48), plain = m.texture ? [1, 1, 1] : rgb(Math.max(0, m.colour || 0));
      for (let q = 0, at = 0; q < n; q++) for (const i of [0, 1, 2, 0, 2, 3]) {
        const v = (q * 4 + i) * 5, c = m.colour === -2 ? rgb(f[v + 3]) : plain;
        out.set([f[v], f[v + 1], f[v + 2], f[v + 3], f[v + 4], ...c], at); at += 8;
      }
      const array = gl.createVertexArray(), buffer = gl.createBuffer();
      gl.bindVertexArray(array); gl.bindBuffer(gl.ARRAY_BUFFER, buffer); gl.bufferData(gl.ARRAY_BUFFER, out, gl.STATIC_DRAW);
      for (const [i, size, from] of [[0, 3, 0], [1, 2, 12], [2, 3, 20]]) { gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, size, gl.FLOAT, false, 32, from); }
      return { array, buffer, count: n * 6, texture: m.texture };
    });
    gl.bindVertexArray(null);
    this.art();
  }
  /** Fetches the pictures, again when one was saved. */
  art() {
    const gl = this.gl;
    for (const name of new Set((this.meshes || []).map(m => m.texture).filter(Boolean))) {
      const url = this.where(name), old = this.textures.get(name);
      if (old && old.url === url) continue;
      const one = { url, id: old ? old.id : null }, img = new Image();
      this.textures.set(name, one);
      img.onload = () => {
        if (this.textures.get(name) !== one) return;
        one.id = one.id || gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, one.id);
        const c = document.createElement("canvas"), w = c.width = img.naturalWidth, all = img.naturalHeight;
        c.height = all > w && all % w === 0 && all / w > 2 ? w : all;                           // a strip of frames: the first one
        const x = c.getContext("2d"); x.drawImage(img, 0, 0);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, x.getImageData(0, 0, c.width, c.height));
        for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
        this.draw();
      };
      img.src = url;
    }
  }
  pick(move) {
    this.move = move; this.time = 0;
    move.pieces = move.pieces || move.nodes.map(unpack);
    for (const k of ["boxes", "shapes"]) if (!move[k].done) { for (let i = 1; i < move[k].length; i++) if (move[k][i] === 0) move[k][i] = move[k][i - 1]; move[k].done = true; }
    this.draw();
  }

  draw() { if (!this.waiting) this.waiting = requestAnimationFrame(() => { this.waiting = 0; this.paint(); }); }

  // ---- simple shapes, collected for each picture ----
  tri(a, b, c, colour) { for (const p of [a, b, c]) this.tris.push(...p, ...colour); }
  quad(a, b, c, d, colour) { this.tri(a, b, c, colour); this.tri(a, c, d, colour); }
  seg(a, b, colour) { for (const [p, q, s] of [[a, b, 1], [a, b, -1], [b, a, -1], [b, a, -1], [a, b, -1], [b, a, 1]]) this.lines.push(...p, ...q, s, ...colour); }
  box([, x, y, z, X, Y, Z], colour, fill) {
    const p = [[x, y, z], [X, y, z], [X, y, Z], [x, y, Z], [x, Y, z], [X, Y, z], [X, Y, Z], [x, Y, Z]];
    for (const [a, b] of [[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7]]) this.seg(p[a], p[b], [...colour, 0.95]);
    if (fill) for (const q of [[0, 1, 2, 3], [4, 5, 6, 7], [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]]) this.quad(...q.map(i => p[i]), [...colour, fill]);
  }
  round([x, y, z], r, colour, fill, axis = 1, from = 0, to = Math.PI * 2, part = 1) {
    const n = Math.max(8, Math.ceil((to - from) * 8)), at = (i, s) => { const a = from + (to - from) * i / n, p = [Math.cos(a) * r * s, Math.sin(a) * r * s]; return axis === 1 ? [x + p[0], y, z + p[1]] : axis === 0 ? [x, y + p[1], z + p[0]] : [x + p[0], y + p[1], z]; };
    for (let i = 0; i < n; i++) { this.seg(at(i, 1), at(i + 1, 1), [...colour, 0.95]); if (fill) this.tri([x, y, z], at(i, part), at(i + 1, part), [...colour, fill]); }
    if (to - from < 6.28) for (const i of [0, n]) this.seg([x, y, z], at(i, 1), [...colour, 0.95]);
  }
  shape(s) {
    const [kind, x, y, z] = s, Y = y + 0.05, at = [x, Y, z];
    if (kind === 0) { const c = s[7] ? GOLD : WARN, axis = [1, 2, 0][s[6] >> 1]; this.round(axis === 1 ? at : [x, y, z], s[4], c, 0.35, axis, 0, Math.PI * 2, s[5]); }
    else if (kind === 1) { for (const up of [0, s[5]]) this.round([x, Y + up, z], s[4], WARN); }
    else if (kind === 2) {
      const l = Math.hypot(s[4], s[5]) || 1, c = s[9] ? GOLD : WARN, side = [-s[5] / l * s[6], s[4] / l * s[6]], p = (f, w) => [x + s[4] * f + side[0] * w, Y, z + s[5] * f + side[1] * w], a = p(s[8], 1), b = p(s[8], -1), d = p(1, 1), e = p(1, -1);
      for (const [q, r] of [[a, d], [b, e], [a, b], [d, e]]) this.seg(q, r, [...c, 0.95]);
      if (s[7] > s[8]) this.quad(a, p(s[7], 1), p(s[7], -1), b, [...c, 0.35]);
    } else if (kind === 3) this.round(at, s[4], s[9] ? GOLD : WARN, 0.12 + 0.3 * s[7], 1, s[5] - s[6], s[5] + s[6]);
    else if (kind === 4) { const l = [s[5] * s[6], -s[4] * s[6]], p = (k, up) => [x + l[0] * k, y + up, z + l[1] * k]; this.quad(p(-1, 0), p(1, 0), p(1, s[7]), p(-1, s[7]), [0.2, 0.55, 0.9, 0.35]); for (const up of [0, s[7]]) this.seg(p(-1, up), p(1, up), [0.2, 0.55, 0.9, 0.95]); }
    else if (kind === 5) this.round(at, s[4], RED, 0.25);
    else if (kind === 6) {
      const a = [x, y, z], b = [s[4], s[5], s[6]], c = rgb(s[9]), w = s[8] ? Math.max(0.06, s[7] / 2) : 0.03, d = b.map((v, i) => v - a[i]), l = Math.hypot(...d) || 1, up = Math.abs(d[1]) > l * 0.9 ? [1, 0, 0] : [0, 1, 0];
      const u = [d[1] * up[2] - d[2] * up[1], d[2] * up[0] - d[0] * up[2], d[0] * up[1] - d[1] * up[0]], ul = Math.hypot(...u) || 1, v = [d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2], d[0] * u[1] - d[1] * u[0]], vl = Math.hypot(...v) || 1;
      for (const [q, k] of [[u, ul], [v, vl]]) { const m = (p, e) => p.map((o, i) => o + q[i] / k * w * e); this.quad(m(a, 1), m(b, 1), m(b, -1), m(a, -1), [...c, s[8] ? 0.75 : 0.4]); }
      this.seg(a, b, [...c, 1]);
    } else if (kind === 7) for (const axis of [0, 1, 2]) this.round([x, y, z], s[4], rgb(s[5]), 0.25, axis);
  }
  floor(t) {
    const R = this.record, n = 2 * R.reach + 1, css = getComputedStyle(this.canvas), shade = k => { const v = css.getPropertyValue(k).trim(); return [...rgb(parseInt(v.slice(1), 16)), 1]; }, two = [shade("--check1"), shade("--check2")], bare = shade("--bare");
    const spot = i => [Math.floor(i / n) - R.reach, i % n - R.reach, R.floor[i]];
    for (let i = 0; i < R.floor.length; i++) {
      const [x, z, h] = spot(i), gap = h < -900, y = gap ? 0 : h;                     // where nobody can stand it is plain, so that nothing under the ground shows through
      if (Math.hypot(x, z) <= R.reach + 0.4) this.quad([x - 0.5, y, z - 0.5], [x + 0.5, y, z - 0.5], [x + 0.5, y, z + 0.5], [x - 0.5, y, z + 0.5], gap ? bare : two[(x + z) & 1]);
    }
    if (!this.show.floor) return;
    const met = new Map();
    for (const [when, place, air] of this.move.hits) { const age = t - when; if (this.show.all || age >= 0 && age < 7) { const m = met.get(place) || [0, 0]; m[air] = Math.max(m[air], this.show.all ? age >= 0 && age < 7 ? 1 : 0.55 : 1 - age / 9); met.set(place, m); } }
    for (const [i, [low, high]] of met) {
      const [x, z, y] = spot(i), Y = y + 0.03, e = 0.44, p = [[x - e, Y, z - e], [x + e, Y, z - e], [x + e, Y, z + e], [x - e, Y, z + e]], a = Math.max(low, high), c = low ? RED : HIGH;
      this.quad(...p, [...c, a * (low && high ? 0.85 : 0.22)]);
      for (let k = 0; k < 4; k++) this.seg(p[k], p[(k + 1) % 4], [...c, a]);
    }
  }

  paint() {
    const gl = this.gl, c = this.canvas, px = window.devicePixelRatio || 1, m = this.move;
    if (!gl || !c.clientWidth || !m) return;
    const w = Math.round(c.clientWidth * px), hh = Math.round(c.clientHeight * px);
    if (c.width !== w || c.height !== hh) { c.width = w; c.height = hh; }
    const t = Math.max(0, Math.min(m.ticks - 1, this.time)), tick = Math.floor(t), part = t - tick;
    const boxes = m.boxes[tick] || [];
    if (this.show.follow) {
      const own = boxes.filter(b => b[0] === 0);
      if (own.length) { const mid = [1, 2, 3].map(i => (Math.min(...own.map(b => b[i])) + Math.max(...own.map(b => b[i + 3]))) / 2); this.aim = this.aim.map((a, i) => a + (mid[i] - a) * 0.15); }
    }
    this.tris = []; this.lines = [];
    this.floor(t);
    const opaque = this.tris.length;
    if (this.show.warnings) for (const s of m.shapes[tick] || []) this.shape(s);
    if (this.show.boxes) for (const b of boxes) this.box(b, BOX[b[0]] || BOX[0], b[0] === 1 ? 0.18 : 0.08);
    const you = m.prey[tick];
    if (you) this.box([0, you[0] - 0.3, you[1], you[2] - 0.3, you[0] + 0.3, you[1] + 1.8, you[2] + 0.3], [0.25, 0.5, 0.95], 0.4);

    const [r, u, f] = this.axes(), focal = 1.9, sx = focal * Math.min(1, hh / w), sy = sx * w / hh, near = 0.3, end = 400, k = (end + near) / (near - end), l = 2 * end * near / (near - end);
    const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], eye = this.aim.map((a, i) => a + f[i] * this.far), view = [];
    for (let i = 0; i < 3; i++) view.push(sx * r[i], sy * u[i], k * f[i], -f[i]);
    view.push(-sx * dot(r, eye), -sy * dot(u, eye), -k * dot(f, eye) + l, dot(f, eye));
    gl.viewport(0, 0, w, hh); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL); gl.disable(gl.CULL_FACE); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    const set = (p, n) => gl.getUniformLocation(p, n), use = p => { gl.useProgram(p); gl.uniformMatrix4fv(set(p, "view"), false, view); };
    const strip = (data, parts, stride) => {
      gl.bindVertexArray(null); gl.bindBuffer(gl.ARRAY_BUFFER, this.loose); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.DYNAMIC_DRAW);
      for (let i = 0; i < 4; i++) gl.disableVertexAttribArray(i);
      parts.forEach(([size, from], i) => { gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, size, gl.FLOAT, false, stride * 4, from * 4); });
    };
    use(this.flat); strip(this.tris, [[3, 0], [4, 3]], 7);
    // the floor first, a little farther away than it is, so that nothing flat on it flickers
    gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(1, 1); gl.drawArrays(gl.TRIANGLES, 0, opaque / 7); gl.disable(gl.POLYGON_OFFSET_FILL);
    if (this.show.creature) {
      use(this.solid);
      const node = set(this.solid, "node"), tint = set(this.solid, "tint"), textured = set(this.solid, "textured");
      for (const p of m.pieces) {
        const i = tick - p.first, a = p.all, o = i * 13;
        if (i < 0 || i >= p.length || a[o] === -32768) continue;
        const mesh = this.meshes[p.mesh], pic = mesh.texture && this.textures.get(mesh.texture);
        if (mesh.texture && !(pic && pic.id)) continue;
        const next = i + 1 < p.length && a[o + 13] !== -32768 ? o + 13 : o, v = j => a[o + j] + (a[next + j] - a[o + j]) * part, q = a[o + 12];
        gl.uniformMatrix4fv(node, false, [v(0) / 4096, v(1) / 4096, v(2) / 4096, 0, v(3) / 4096, v(4) / 4096, v(5) / 4096, 0, v(6) / 4096, v(7) / 4096, v(8) / 4096, 0, v(9) / 256, v(10) / 256, v(11) / 256, 1]);
        gl.uniform3f(tint, (q >> 10 & 31) / 31, (q >> 5 & 31) / 31, (q & 31) / 31);
        gl.uniform1f(textured, pic ? 1 : 0);
        if (pic) gl.bindTexture(gl.TEXTURE_2D, pic.id);
        gl.bindVertexArray(mesh.array); gl.drawArrays(gl.TRIANGLES, 0, mesh.count);
      }
    }
    gl.depthMask(false);
    use(this.flat); strip(this.tris, [[3, 0], [4, 3]], 7); gl.drawArrays(gl.TRIANGLES, opaque / 7, (this.tris.length - opaque) / 7);
    use(this.line); gl.uniform3f(set(this.line, "screen"), w / 2, hh / 2, 0.9 * px); strip(this.lines, [[3, 0], [3, 3], [1, 6], [4, 7]], 11); gl.drawArrays(gl.TRIANGLES, 0, this.lines.length / 11);
    gl.depthMask(true);
  }
}

// ---- the page ----------------------------------------------------------------------------------------------------
const M = { view: null, name: null, record: null, key: "", move: 0, speed: 1, playing: false, loop: true };
const plain = s => { const t = s.replace(/_/g, " "); return t[0].toUpperCase() + t.slice(1); };

async function openRecording(r) {
  const key = S.key + "/" + r.name + "/" + r.stamp;
  if (M.key === key) return;
  const answer = await fetch("/api/recording?" + new URLSearchParams({ mod: S.key, version: r.version, name: r.name, stamp: r.stamp }));
  const data = await answer.json();
  if (!answer.ok) throw new Error(data.error);
  M.record = data; M.key = key; M.move = 0;
  M.view = M.view || new MovesView();
  M.view.load(data, ref => {
    const [space, path] = ref.split(":"), a = S.assets.find(x => x.id === path || (x.names || []).includes(path));
    return a && a.hash ? url(a.id, a.hash) : "/api/texture?" + new URLSearchParams({ mod: S.key, version: r.version, ref: space + ":" + path.replace(/^textures\//, "").replace(/\.png$/, "") });
  });
}
function drawMoves() {
  const m = M.record.moves[M.move], v = M.view, last = Math.max(1, m.ticks - 1);
  if (v.move !== m) v.pick(m);
  const pct = t => (100 * t / last) + "%", damage = m.hits.map(x => x[3] / 10);
  const bar = h("div", { class: "track" }, m.stages.map(([s, from], i) => { const to = i + 1 < m.stages.length ? m.stages[i + 1][1] : last; return h("span", { style: `left:${pct(from)};width:${pct(to - from)};background:${STAGE_COLOURS[s]}`, title: STAGES[s] }); }),
    [...new Set(m.hits.map(x => x[0]))].map(t => h("i", { style: "left:" + pct(t) })));
  const at = h("input", { type: "range", min: 0, max: last, step: "any", value: v.time, "aria-label": "Time", oninput: () => { v.time = +at.value; M.playing = false; tell(); v.draw(); } });
  const play = h("button", { class: "main", onclick: () => { M.playing = !M.playing; if (M.playing && v.time >= last) v.time = 0; tell(); run(); } }), now = h("span", { class: "mono" });
  const step = by => () => { M.playing = false; v.time = Math.max(0, Math.min(last, Math.round(v.time) + by)); tell(); v.draw(); };
  const tell = M.tell = () => {
    const s = [...m.stages].reverse().find(x => x[1] <= v.time) || m.stages[0];
    play.textContent = M.playing ? "Pause" : "Play"; at.value = v.time;
    now.textContent = (v.time / 20).toFixed(2) + " s of " + (last / 20).toFixed(2) + "  " + (s ? STAGES[s[0]] : "");
  };
  const tick = (key, text, title) => h("label", { class: "tick", title }, h("input", { type: "checkbox", checked: v.show[key], onchange: e => { v.show[key] = e.target.checked; v.draw(); } }), text);
  const look = (text, yaw, pitch) => h("button", { onclick: () => { v.reset(yaw, pitch); v.draw(); } }, text);
  const key = (cls, text) => h("span", { class: "key" }, h("b", { class: cls }), text);
  $("play").replaceChildren(
    h("div", { class: "pic wide" }, v.canvas, h("div", { class: "looks" }, look("Angled"), look("Front", 0, 8), look("Side", 90, 8), look("Top", 0, 89))), h("div", { class: "time" }, bar, at),
    h("div", { class: "bar" }, play, h("button", { "aria-label": "One tick back", onclick: step(-1) }, "−1"), h("button", { "aria-label": "One tick on", onclick: step(1) }, "+1"),
      h("label", { class: "tick" }, "Speed", h("select", { onchange: e => { M.speed = +e.target.value; } }, [[1, "Full"], [0.5, "Half"], [0.25, "Quarter"], [0.1, "Tenth"]].map(([n, t]) => h("option", { value: n, selected: n === M.speed }, t)))),
      h("label", { class: "tick" }, h("input", { type: "checkbox", checked: M.loop, onchange: e => { M.loop = e.target.checked; } }), "Repeat"), now),
    h("div", { class: "bar" }, tick("creature", "Creature"), tick("boxes", "Hitboxes"), tick("warnings", "Warnings and beams"), tick("floor", "Where it hits"), tick("all", "Whole move at once", "Every spot hit during the move, not only right now"), tick("follow", "Follow it")),
    h("div", { class: "keys" }, key("teal", "Can be hit"), key("orange", "Thrown"), key("violet", "Helpers"), key("blue", "You"), key("full", "Hits you there"), key("frame", "Hits you unless you jump"), key("high", "Only if you jump")),
    h("p", { class: "dim" }, m.hits.length ? "Damage before armor: " + (Math.min(...damage) === Math.max(...damage) ? damage[0] : Math.min(...damage) + " to " + Math.max(...damage)) + ". " : "Nothing of this move lands on the floor by itself. ",
      "Thrown things are only shown by their boxes. Drag to turn, right-drag to move, wheel to zoom."));
  tell(); v.draw();
}
let ran = 0;
function run() {
  cancelAnimationFrame(M.frame); ran = performance.now();
  const go = now => {
    if (!M.playing || !M.view.canvas.isConnected) { M.playing = false; return; }
    const m = M.view.move, last = Math.max(1, m.ticks - 1);
    M.view.time += Math.min(0.1, (now - ran) / 1000) * 20 * M.speed; ran = now;
    if (M.view.time >= last) { if (M.loop) M.view.time = 0; else { M.view.time = last; M.playing = false; } }
    M.tell(); M.view.draw();
    M.frame = requestAnimationFrame(go);
  };
  M.frame = requestAnimationFrame(go);
}
async function movesPage() {
  const all = S.mod.recordings, r = all.find(x => x.name === M.name) || all[0];
  M.name = r.name;
  await openRecording(r);
  if (!M.view.gl) return [h("p", { class: "dim" }, "This browser can't draw 3D here (WebGL is off).")];
  const list = h("div", { class: "moves" }, M.record.moves.map((m, i) => h("button", { "aria-current": String(i === M.move), onclick: e => { M.move = i; for (const b of list.children) b.setAttribute("aria-current", String(b === e.currentTarget)); drawMoves(); M.playing = true; M.tell(); run(); } },
    h("span", {}, plain(m.take || m.move)), m.phase ? h("span", { class: "dim" }, "phase " + (m.phase + 1)) : null)));
  setTimeout(() => { if ($("play")) drawMoves(); });
  return [h("div", { class: "bar" }, all.length > 1 ? h("label", { class: "tick" }, "Creature", h("select", { onchange: act(async e => { M.name = e.target.value; M.playing = false; await draw(); }) }, all.map(x => h("option", { value: x.name, selected: x === r }, plain(x.name))))) : h("strong", {}, plain(r.name)),
    h("span", { class: "dim" }, count(M.record.moves.length, "move") + ", recorded in " + r.version)),
    h("div", { class: "player" }, list, h("div", { id: "play" }))];
}
