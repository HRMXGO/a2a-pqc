// The fourth position component selects a motion or a distance down the beam.
const water = -1,
  boat = -2,
  sky = -3;
const stride = 11; // position + motion, tint, billboard UV + radius

// Orthographic diorama. World Y is up, +Z faces the viewer. Project into
// the same 280 x 132 frame as the fallback with a slight view from above.
const vertexShader = `
  attribute vec4 position;
  attribute vec4 color;
  attribute vec3 sprite;
  uniform float time;
  varying lowp vec4 tint;
  varying mediump vec2 uv;
  void main() {
    vec3 p = position.xyz;
    float motion = position.w;
    tint = color;
    uv = sprite.xy;
    if (motion == ${water}.0) {
      float wave = sin(p.x * .09 + p.z * .16 + time * 1.4)
                 + sin(p.z * .27 - time * 1.1);
      p.y += wave * .48;
      tint.rgb += .024 * wave;
    } else if (motion == ${boat}.0) {
      p.y += .7 * sin(time * 1.4);
    } else if (motion > 0.0) {
      float angle = 3.0 - time * .52;
      float facing = sin(angle);
      p += motion * vec3(cos(angle), -.16, facing);
      // Compensate for the overlap of the slices when the beam turns end-on.
      tint.a *= (1.0 - .62 * facing * facing) * smoothstep(-1.0, -.60, facing);
    }
    vec3 view = vec3(p.x, .966 * p.y - .259 * p.z, .259 * p.y + .966 * p.z);
    if (motion == ${sky}.0) {
      view = vec3(p.xy, p.z - 170.0);
      if (p.z == 0.0) tint.rgb = mix(vec3(.92, .98, 1.), color.rgb, p.y / 100.);
    }
    view.xy += sprite.xy * sprite.z;
    gl_Position = vec4(view.x / 140.0, (view.y - 37.0) / 66.0, -view.z / 200.0, 1.0);
  }`;

const fragmentShader = `
  precision mediump float;
  varying lowp vec4 tint;
  varying vec2 uv;
  void main() {
    float falloff = max(0.0, 1.0 - dot(uv, uv));
    gl_FragColor = vec4(tint.rgb, tint.a * falloff * falloff);
  }`;

const tau = 2 * Math.PI;
const { sin, cos } = Math;
const navy = 0x163368,
  blue = 0x2861d4,
  snow = 0xfffcf0,
  gold = 0xffbc42;
const lamp = [-6, 81, -6];

// Bake directional shading into flat triangle faces once at construction.
function model() {
  const data = [];
  let motion = 0;
  function vertex([x, y, z], rgb, light = 1, alpha = 1, u = 0, v = 0, radius = 0) {
    const r = (rgb >> 16) / 255,
      g = ((rgb >> 8) & 255) / 255,
      b = (rgb & 255) / 255;
    data.push(x, y, z, motion, r * light, g * light, b * light, alpha, u, v, radius);
  }

  function tri(a, b, c, color, light) {
    vertex(a, color, light);
    vertex(b, color, light);
    vertex(c, color, light);
  }

  function quad(a, b, c, d, color, light) {
    tri(a, b, c, color, light);
    tri(a, c, d, color, light);
  }

  function box(x, y, z, w, h, d, color) {
    const a = [x - w / 2, y, z + d / 2],
      b = [x + w / 2, y, z + d / 2];
    const c = [x + w / 2, y, z - d / 2],
      e = [x - w / 2, y, z - d / 2];
    const top = ([i, j, k]) => [i, j + h, k];
    quad(a, b, top(b), top(a), color);
    quad(top(a), top(b), top(c), top(e), color, 1.18);
  }

  function ring(x, y, z, r, sides) {
    return Array.from({ length: sides }, (_, i) => {
      const a = ((i - 0.5) * tau) / sides;
      return [x + r * sin(a), y, z + r * cos(a)];
    });
  }

  function taper(x, z, bottom, top, r1, r2, color, sides = 12) {
    const base = ring(x, bottom, z, r1, sides);
    const rim = ring(x, top, z, r2, sides);
    for (let i = 0; i < sides; i++) {
      const j = (i + 1) % sides;
      const shade = 0.63 + 0.39 * Math.max(0, cos((i * tau) / sides + 0.78));
      quad(base[i], base[j], rim[j], rim[i], color, shade);
      if (r2) tri(rim[i], rim[j], [x, top, z], color, 1.15);
    }
  }

  // A patch of dusk behind the lantern, stars and distant gulls.
  motion = sky;
  const arc = (a) => [-4 + 60 * cos(a), 41 + 60 * sin(a), 0];
  for (let i = 0; i < 64; i++) {
    tri([-4, 41, 0], arc((i * tau) / 64), arc(((i + 1) * tau) / 64), 0x6894e5);
  }
  for (const [x, y, r] of [
    [27, 75, 2.5],
    [36, 57, 1.1],
    [-34, 84, 1],
    [-45, 46, 1.8],
    [15, 63, 0.8],
  ]) {
    quad([x - r, y, 1], [x, y + r * 0.35, 1], [x + r, y, 1], [x, y - r * 0.35, 1], snow);
    quad([x, y - r * 1.4, 1], [x + r * 0.35, y, 1], [x, y + r * 1.4, 1], [x - r * 0.35, y, 1], snow);
  }
  for (const [x, y, s] of [
    [-87, 52, 1],
    [-69, 62, 0.72],
    [81, 42, 0.77],
  ]) {
    for (const sign of [-1, 1]) {
      const p = (dx, dy) => [x + sign * dx * s, y + dy * s, 1];
      quad(p(0, 0), p(0, 3), p(4, 5), p(5, 4), navy);
      tri(p(4, 5), p(5, 4), p(10, 4), navy);
    }
  }

  // A rippling fan of water with a shallow turquoise rim and deeper
  // blue in the island's shadow. All glints move with the same surface.
  motion = water;
  const sea = [0x1b449d, 0x1953b1, 0x2e87e2, 0x53b4f7, 0x83d8ff, 0xc9ebff];
  const radii = [0, 0.42, 0.59, 0.77, 0.92, 1];
  function seaPoint(i, j) {
    const a = (tau * j) / 56;
    const r = radii[i] * (1 + 0.025 * sin(a * 7) + 0.017 * cos(a * 13));
    vertex([128 * r * cos(a), 0, 91 * r * sin(a)], sea[i], 1 + 0.05 * sin(a * 19 + i));
  }
  for (let i = 1; i < radii.length; i++) {
    for (let j = 0; j < 56; j++) {
      seaPoint(i - 1, j);
      seaPoint(i, j);
      seaPoint(i, j + 1);
      seaPoint(i, j + 1);
      seaPoint(i - 1, j + 1);
      seaPoint(i - 1, j);
    }
  }
  function ripple(x, z, w, color) {
    quad([x - w, 1.1, z], [x, 1.1, z - 1.9], [x + w, 1.1, z], [x, 1.1, z + 2], color);
  }
  for (let i = 1; i <= 72; i++) {
    const x = 119 * sin(32 * i),
      z = 84 * cos(13 * i);
    if ((x / 124) ** 2 + (z / 88) ** 2 > 0.94) continue;
    ripple(x, z, 2.5 + (i % 7), 0xd5faff);
  }
  ripple(-76, 19, 19, 0x3371cf);
  ripple(-77, 24, 12, 0x96e1ff);
  ripple(-24, 44, 12, 0x92d6ff);
  ripple(21, 44, 15, 0x86d2ff);
  ripple(48, 30, 14, 0xa5e0ff);

  // Small sloop on the left, like the one in the original harbor.
  motion = boat;
  quad([-94, 6, 11], [-58, 6, 11], [-64, -1, 11], [-88, -1, 11], navy);
  box(-76, 6, 11, 34, 1.4, 2, snow);
  box(-76, 7, 10, 1.25, 29, 1, navy);
  tri([-77, 34, 11], [-84, 9, 14], [-93, 9, 11], snow);
  tri([-77, 34, 11], [-77, 9, 11], [-84, 9, 14], 0xd1e2ff);
  tri([-75, 30, 11], [-61, 9, 11], [-70, 9, 14], blue);
  tri([-75, 30, 11], [-70, 9, 14], [-75, 9, 11], 0x4284f0);
  tri([-76, 37, 11], [-76, 33, 11], [-85, 35, 11], gold);

  motion = 0;
  function rock(x, z, w, d, height, phase) {
    const base = [],
      mid = [],
      rim = [];
    for (let i = 0; i < 12; i++) {
      const a = (i * tau) / 12 + phase;
      const r = 1 + 0.13 * sin(i * 37 + phase);
      const p = (s, h) => [x + s * w * r * sin(a), h * height, z + s * d * r * cos(a)];
      base.push(p(1.08, -0.14));
      mid.push(p(0.9 + 0.08 * cos(i * 4), 0.44 + 0.2 * sin(i * 3.7)));
      rim.push(p(0.72, 1));
    }
    for (let i = 0; i < 12; i++) {
      const j = (i + 1) % 12;
      const shade = 0.75 + 0.26 * cos((i * tau) / 12 + phase + 1);
      tri(base[i], base[j], mid[i], 0x28467b, shade);
      tri(base[j], mid[i], mid[j], 0x385fa0, shade);
      tri(mid[i], mid[j], rim[i], 0x517ac1, shade);
      tri(mid[j], rim[i], rim[j], 0x7495cf, shade);
      tri(rim[i], rim[j], [x, height, z], 0x94b4df, 1 + 0.06 * sin(i));
    }
  }
  rock(3, -3, 56, 41, 18, 0.25);
  rock(-36, -4, 20, 26, 12, 1.1);
  rock(45, 0, 23, 25, 12, 0.6);
  rock(30, 29, 15, 15, 9, 0.9);
  rock(-27, 28, 14, 13, 7, 0.3);
  rock(76, 15, 9, 10, 5, 0.4);
  rock(-47, 39, 7, 8, 4, 0.5);

  // Cast shadows on the flat rock shelf.
  quad([-19, 18.1, 4], [-8, 18.1, 14], [35, 18.1, 3], [7, 18.1, -17], 0x6385bd);
  quad([15, 18.1, 5], [31, 18.1, 16], [41, 18.1, 7], [21, 18.1, -9], 0x698cc6);

  // Wind-shaped pines behind the keeper's cottage.
  for (const [x, z, y, size] of [
    [-35, -9, 11, 18],
    [-44, -4, 11, 12],
    [49, -7, 11, 23],
    [58, -4, 10, 15],
  ]) {
    taper(x, z, y, y + size * 0.8, size * 0.31, 0, 0x175081, 6);
    taper(x, z, y + size * 0.35, y + size, size * 0.24, 0, 0x28869d, 6);
  }

  // Turn the gable toward the tower. Local +Z is the window wall.
  const house = (x, y, z) => [28 + 0.83 * x - 0.56 * z, y + 17, 2 + 0.56 * x + 0.83 * z];
  function wall(x1, x2, y1, y2, z, color) {
    quad(house(x1, y1, z), house(x2, y1, z), house(x2, y2, z), house(x1, y2, z), color);
  }
  wall(-10, 10, -2, 16, 9, snow);
  tri(house(-10, 16, 9), house(0, 26, 9), house(10, 16, 9), snow);
  quad(house(10, -2, 9), house(10, -2, -9), house(10, 16, -9), house(10, 16, 9), 0xa2bdeb);
  for (const sign of [-1, 1]) {
    const eave = sign * 12;
    quad(house(0, 27, 11), house(0, 27, -11), house(eave, 15, -11), house(eave, 15, 11), blue);
    quad(house(0, 27, 11), house(0, 25, 11), house(eave, 13, 11), house(eave, 15, 11), navy);
    quad(house(eave, 13, 11), house(eave, 13, -11), house(eave, 15, -11), house(eave, 15, 11), navy);
  }
  box(35, 36, 0, 4, 10, 4, 0xd3e4fc);
  box(35, 46, 0, 5.5, 1.6, 5.5, navy);
  wall(-5.5, 5.5, 3, 14, 9.1, navy);
  wall(-4, 4, 4.5, 12.5, 9.2, 0xffd341);
  wall(-0.55, 0.55, 4, 13, 9.3, navy);
  wall(-4, 4, 8, 9, 9.3, navy);
  for (const z of [-4, 3]) {
    quad(house(10.1, 5, z), house(10.1, 5, z + 3.5), house(10.1, 12, z + 3.5), house(10.1, 12, z), navy);
    quad(
      house(10.2, 6, z + 0.7),
      house(10.2, 6, z + 2.8),
      house(10.2, 11, z + 2.8),
      house(10.2, 11, z + 0.7),
      gold,
    );
  }

  // A sloping blue band wraps around the tapered masonry.
  const [x, y, z] = lamp;
  const tower = (lo, hi, r1, r2, color) => taper(x, z, lo, hi, r1, r2, color);
  tower(17, 21, 18, 17, navy);
  tower(21, 23, 17, 16, 0x5886cf);
  const courses = [23, 37, 50, 65].map((height, level) =>
    ring(x, height, z, 1, 12).map(([px, py, pz]) => {
      const h = level === 1 || level === 2 ? py + (px - x) * 7 : py;
      const r = 15.5 - (h - 23) * 0.147;
      return [x + (px - x) * r, h, z + (pz - z) * r];
    }),
  );
  for (let i = 0; i < 12; i++) {
    const j = (i + 1) % 12;
    const light = 0.67 + 0.35 * Math.max(0, cos((i * tau) / 12 + 0.85));
    for (let n = 0; n < 3; n++) {
      const lo = courses[n],
        hi = courses[n + 1];
      const paint = n === 1 ? 0x316ff3 : i > 0 && i < 6 ? 0xd5e8ff : snow;
      quad(lo[i], lo[j], hi[j], hi[i], paint, light);
    }
  }
  box(x, 22, 9, 6, 9, 1, navy);
  for (let i = 0; i < 8; i++) {
    const arch = (a) => [x + 3 * cos(a), 31 + 3 * sin(a), 9.5];
    tri([x, 31, 9.5], arch((i * tau) / 16), arch(((i + 1) * tau) / 16), navy);
  }
  box(x + 1.5, 26, 9.7, 1, 1, 0.5, gold);
  box(x, 54, 5, 2.8, 5.5, 1, navy);
  box(x, 16, 17, 9, 6, 14, 0xa4bee7);
  for (let i = 0; i < 7; i++) box(x, 15.5 - 3 * i, 26 + 4 * i, 9, 4, 4, 0x9eb6d7);

  // Gallery, open rail, glazed lantern, metal cap and brass finial.
  tower(64, 69, 10, 15, navy);
  tower(69, 71, 15, 15, blue);
  for (const [px, , pz] of ring(x, 71, z, 14, 12)) {
    box(px, 71, pz, 0.85, 5, 0.85, navy);
  }
  const rail = ring(x, 76, z, 14, 12);
  rail.forEach((p, i) => {
    const q = rail[(i + 1) % 12];
    const up = ([a, b, c]) => [a, b + 1, c];
    quad(p, q, up(q), up(p), navy);
  });
  tower(71, 75, 9, 9, navy);
  tower(75, 87, 8, 8, 0xffc341);
  box(x, 76, 2, 6, 10, 1, 0xfff9ba);
  for (const [px, , pz] of ring(x, 75, z, 8.6, 6)) {
    box(px, 75, pz, 1.35, 12, 1.35, navy);
  }
  tower(87, 89, 11.5, 11.5, navy);
  tower(89, 96, 11.5, 1.8, 0x336add);
  tower(96, 100, 0.9, 0.9, navy);
  tower(99, 101, 1.5, 1, gold);

  // Small overlapping, soft cross-sections form a cone in world space.
  // Draw these last, depth-tested against the tower but not each other.
  const solidCount = data.length / stride;
  function glow(center, radius, rgb, opacity) {
    for (const [u, v] of [
      [-1, -1],
      [1, -1],
      [1, 1],
      [-1, -1],
      [1, 1],
      [-1, 1],
    ]) {
      vertex(center, rgb, 1, opacity, u, v, radius);
    }
  }
  for (let i = 0; i < 48; i++) {
    const t = i / 48;
    motion = 6 + 110 * t;
    glow(lamp, 4 + 20 * t, 0xffca45, 0.4 * (1 - t) ** 1.4);
  }
  motion = 0;
  glow([23, 27, 15], 12, 0xffab2a, 0.34);
  glow([x, y + 3, 6], 24, gold, 0.38);
  glow([x, y + 3, 6], 10, 0xffec70, 0.65);
  glow([x, y + 3, 6], 6.5, 0xfffee1, 1);
  return { vertices: new Float32Array(data), solidCount };
}

function renderer(gl) {
  const program = gl.createProgram();
  function attach(type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
    gl.deleteShader(shader);
  }
  attach(gl.VERTEX_SHADER, vertexShader);
  attach(gl.FRAGMENT_SHADER, fragmentShader);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    gl.deleteProgram(program);
    return null;
  }
  gl.useProgram(program);
  const { vertices, solidCount } = model();
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.STATIC_DRAW);
  function attribute(name, count, offset) {
    const index = gl.getAttribLocation(program, name);
    gl.enableVertexAttribArray(index);
    gl.vertexAttribPointer(index, count, gl.FLOAT, false, stride * 4, offset * 4);
  }
  attribute("position", 4, 0);
  attribute("color", 4, 4);
  attribute("sprite", 3, 8);
  const time = gl.getUniformLocation(program, "time");
  gl.enable(gl.DEPTH_TEST);
  gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

  return (seconds) => {
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.uniform1f(time, seconds);
    gl.drawArrays(gl.TRIANGLES, 0, solidCount);
    gl.depthMask(false);
    gl.enable(gl.BLEND);
    gl.drawArrays(gl.TRIANGLES, solidCount, vertices.length / stride - solidCount);
    gl.disable(gl.BLEND);
    gl.depthMask(true);
  };
}

function mount(canvas) {
  const gl = canvas.getContext("webgl", { antialias: true, powerPreference: "low-power" });
  if (!gl) return;
  const area = canvas.parentElement;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let draw = renderer(gl);
  let visible = false;
  let frame, last;
  let elapsed = 0;

  function paint(now) {
    if (last !== undefined) elapsed += (now - last) / 1000;
    last = now;
    draw(reduced.matches ? 0 : elapsed);
    if (canvas.hidden) canvas.hidden = false;
    if (!reduced.matches) frame = requestAnimationFrame(paint);
  }

  function refresh() {
    cancelAnimationFrame(frame);
    last = undefined;
    if (!draw || !visible || document.hidden) return;
    const bounds = area.getBoundingClientRect();
    const ratio = Math.min(devicePixelRatio, 3);
    const width = Math.round(bounds.width * ratio);
    const height = Math.round(bounds.height * ratio);
    if (!width || !height) return;
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
      gl.viewport(0, 0, width, height);
    }
    frame = requestAnimationFrame(paint);
  }

  canvas.addEventListener("webglcontextlost", (event) => {
    event.preventDefault();
    canvas.hidden = true;
    draw = null;
    refresh();
  });
  canvas.addEventListener("webglcontextrestored", () => {
    draw = renderer(gl);
    refresh();
  });
  document.addEventListener("visibilitychange", refresh);
  reduced.addEventListener("change", refresh);
  window.addEventListener("resize", refresh);
  new ResizeObserver(refresh).observe(area);
  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    refresh();
  }).observe(area);
}

mount(document.querySelector(".harbor canvas"));
