const design = {
  camera: { fov: 30, elevation: 11, target: 39, distance: 256, turn: 36, seconds: 20 },
  colors: {
    navy: 0x183564,
    blue: 0x295cbc,
    red: 0xf13e36,
    white: 0xfffcf1,
    glass: 0xffb730,
    lamp: 0xfff5ad,
    roof: 0x254c92,
    moss: 0x69a7a3,
    rock: 0x526faa,
    stone: 0x7997c8,
    water: 0x4195e3,
    foam: 0xc3f2ff,
  },
  towerX: -10,
  lampHeight: 79,
  beam: { length: 108, width: 20, startAngle: 3, idleSeconds: 12, thinkingSeconds: 4.5 },
  pulseSeconds: 0.85,
  listenMs: 2000,
  maxDpr: 2,
  maxFps: 60,
};
const { camera, colors, towerX, lampHeight, beam } = design;
const { navy, blue, red, white } = colors;
const tau = 2 * Math.PI;
const radians = (degrees) => (degrees * Math.PI) / 180;

// Each vertex carries its position, paint and material. Geometry is static.
// Turn the entire island under a fixed sun, independently of the beacon.
const solid = 0,
  sea = 1,
  shadow = 2,
  lit = 3,
  glass = 4,
  cone = 5,
  halo = 6,
  ground = 7;
const stride = 7;
const vertexShader = `
  attribute vec3 position;
  attribute vec4 paint;
  uniform vec3 animation; // elapsed seconds, lamp heading, reply pulse
  uniform vec4 camera;    // pitch, distance, target height, focal length
  uniform vec2 turn;      // sway amplitude, angular speed
  uniform vec3 lamp;
  varying vec3 view;
  varying vec3 local;
  varying vec4 material;
  varying vec3 radial;

  vec3 rotateY(vec3 p, float a) {
    float c = cos(a), s = sin(a);
    return vec3(c*p.x + s*p.z, p.y, -s*p.x + c*p.z);
  }
  vec3 tilt(vec3 p) {
    float c = cos(camera.x), s = sin(camera.x);
    return vec3(p.x, c*p.y - s*p.z, s*p.y + c*p.z);
  }
  void main() {
    local = position;
    material = paint;
    radial = vec3(0.);
    float yaw = turn.x * sin(animation.x * turn.y - .56);
    vec3 p = rotateY(position, yaw);
    if (paint.a == ${sea}.0 || paint.a == ${shadow}.0) {
      p = position;
      if (paint.a == ${sea}.0) {
        float wave = sin(p.x * .105 + p.z * .17 + animation.x * 1.4)
                   + sin(p.z * .22 - animation.x * 1.1);
        p.y += wave * .38;
      }
    } else if (paint.a == ${cone}.0) {
      // The beam mesh runs along +X with a slight dip toward the sea.
      vec3 ray = vec3(position.x, position.y - .12 * position.x, position.z);
      p = rotateY(lamp, yaw) + rotateY(ray, -animation.y);
      radial = tilt(rotateY(vec3(0., normalize(position.yz)), -animation.y));
    } else if (paint.a == ${halo}.0) {
      p = rotateY(lamp, yaw);
    }
    view = tilt(p - vec3(0., camera.z, 0.)) - vec3(0., 0., camera.y);
    if (paint.a == ${halo}.0) {
      float facing = pow(max(0., sin(animation.y)), 8.);
      view.xy += position.xy * (19. + 8. * facing + 7. * animation.z);
      view.z += 15.;
    }
    // Perspective projection, near and far planes at 10 and 510.
    gl_Position = vec4(view.xy * camera.w * vec2(132./280., 1.), -1.04*view.z - 20.4, -view.z);
  }`;

const fragmentShader = `
  #extension GL_OES_standard_derivatives : enable
  precision highp float;
  uniform vec3 animation;
  varying vec3 view;
  varying vec3 local;
  varying vec4 material;
  varying vec3 radial;
  void main() {
    vec3 n = normalize(cross(dFdx(view), dFdy(view)));
    float kind = floor(material.a + .5);
    vec3 base = material.rgb;
    if (kind == ${cone}.0) {
      float distance = local.x / float(${beam.length});
      float edge = abs(dot(normalize(radial), normalize(view)));
      float fade = (1. - smoothstep(.03, 1., distance)) * smoothstep(.0, .1, distance);
      gl_FragColor = vec4(base, pow(edge, 1.6) * fade * (.57 + .18 * animation.z));
    } else if (kind == ${halo}.0) {
      float glow = max(0., 1. - length(local.xy));
      gl_FragColor = vec4(base, glow * glow * (1. + .3 * pow(max(0., sin(animation.y)), 8.) + animation.z));
    } else if (kind == ${shadow}.0) {
      vec2 d = local.xz / vec2(105., 64.);
      gl_FragColor = vec4(base, .27 * (1. - smoothstep(.48, 1., dot(d,d))));
    } else if (kind == ${lit}.0) {
      gl_FragColor = vec4(base, 1.);
    } else if (kind == ${glass}.0) {
      gl_FragColor = vec4(mix(base, vec3(1.), .4 * abs(n.x)), .32);
    } else {
      vec3 sky = mix(vec3(.12,.18,.34), vec3(.72,.82,1.), n.y * .5 + .5);
      float sun = max(0., dot(n, normalize(vec3(-.62,.72,.48))));
      vec3 color = base * sqrt(sky + vec3(1.,.87,.68) * sun);
      if (kind == ${sea}.0) {
        float r = length(local.xz / vec2(65., 45.));
        color *= .54 + .46 * smoothstep(.55, 1.12, r);
      } else if (kind == ${solid}.0 && local.y < 65.) {
        // The gallery shades the masonry just below its overhang.
        color *= 1. - .44 * smoothstep(60., 65., local.y);
      } else if (kind == ${ground}.0) {
        float tower = length(local.xz - vec2(float(${towerX}),0.)) - 16.;
        float house = length(local.xz - vec2(24.,1.)) - 12.;
        color *= .48 + .52 * smoothstep(-1., 8., min(tower, house));
      }
      gl_FragColor = vec4(color, 1.);
    }
  }`;

// All solids are built in local coordinates, including rear faces and end caps.
function model() {
  const data = [];
  function tri(a, b, c, color, kind = solid) {
    const r = (color >> 16) / 255,
      g = ((color >> 8) & 255) / 255,
      blue = (color & 255) / 255;
    for (const p of [a, b, c]) data.push(...p, r, g, blue, kind);
  }
  function quad(a, b, c, d, color, kind) {
    tri(a, b, c, color, kind);
    tri(a, c, d, color, kind);
  }
  function join(lower, upper, color, kind) {
    lower.forEach((p, i) => {
      const j = (i + 1) % lower.length;
      quad(p, lower[j], upper[j], upper[i], color, kind);
    });
  }
  function cap(points, color, kind) {
    for (let i = 1; i < points.length - 1; i++) tri(points[0], points[i], points[i + 1], color, kind);
  }
  function prism(a, b, color, kind) {
    join(a, b, color, kind);
    cap(a, color, kind);
    cap(b, color, kind);
  }
  function ring(x, y, z, r, sides) {
    return Array.from({ length: sides }, (_, i) => {
      const a = (tau * (i - 0.5)) / sides;
      return [x + r * Math.sin(a), y, z + r * Math.cos(a)];
    });
  }
  function taper(x, z, y, h, r1, r2, color, sides = 10, kind) {
    prism(ring(x, y, z, r1, sides), ring(x, y + h, z, r2, sides), color, kind);
  }
  function placement(x, y, z, angle = 0) {
    const c = Math.cos(angle),
      s = Math.sin(angle);
    return (u, v, w) => [x + c * u + s * w, y + v, z - s * u + c * w];
  }
  function box(place, x, y, z, w, h, d, color, kind) {
    const face = (v) => [
      place(x - w / 2, v, z - d / 2),
      place(x + w / 2, v, z - d / 2),
      place(x + w / 2, v, z + d / 2),
      place(x - w / 2, v, z + d / 2),
    ];
    prism(face(y), face(y + h), color, kind);
  }

  // A low, beveled slice of water, with a shadow just under its rim.
  quad([-115, -5, -75], [115, -5, -75], [115, -5, 75], [-115, -5, 75], navy, shadow);
  const waterline = (r, y) => ring(0, y, 0, r, 24).map(([x, y, z]) => [x * 94, y, z * 55]);
  const rim = waterline(1, -1.4),
    edge = waterline(0.96, 0),
    deep = waterline(0.77, 0);
  const bottom = waterline(0.96, -3);
  cap(bottom, navy, sea);
  join(bottom, rim, blue, sea);
  join(rim, edge, 0x5cbbf4, sea);
  join(edge, deep, 0x4fa8ed, sea);
  for (let i = 0; i < deep.length; i++) tri([0, 0, 0], deep[i], deep[(i + 1) % deep.length], colors.water, sea);
  for (let i = 0; i < 28; i++) {
    const a = (tau * i) / 28,
      r = 0.69 + 0.21 * Math.sin(i * 45);
    const x = 92 * r * Math.cos(a),
      z = 54 * r * Math.sin(a),
      w = 3 + (i % 5);
    quad([x - w, 1, z], [x, 1, z - 1.6], [x + w, 1, z], [x, 1, z + 1.6], colors.foam, sea);
  }

  function rock(x, z, w, d, h, phase, island = false) {
    const sides = island ? 12 : 5;
    const layer = (y, r) =>
      Array.from({ length: sides }, (_, i) => {
        const a = (tau * i) / sides + phase;
        const size = r * (1 + 0.11 * Math.sin(i * 24.3 + phase));
        return [x + w * size * Math.sin(a), y, z + d * size * Math.cos(a)];
      });
    const foot = layer(-1, 1.04),
      top = layer(h, 0.77);
    const ledge = layer(h * 0.52, 0.94).map(([x, y, z], i) => [x, y * (1 + 0.34 * Math.sin(i * 4)), z]);
    cap(foot, navy);
    join(foot, ledge, colors.rock);
    join(ledge, top, colors.stone);
    if (island) {
      const grass = layer(h + 1, 0.75);
      join(top, grass, 0x438387);
      cap(grass, colors.moss, ground);
    } else cap(top, colors.stone);
  }
  rock(0, 0, 56, 36, 15, 0.21, true);
  for (const [x, z, w, h] of [
    [-43, 6, 17, 10],
    [42, -1, 14, 12],
    [25, 26, 13, 7],
    [-29, 28, 10, 6],
    [56, 12, 7, 5],
    [-56, -13, 7, 4],
  ]) {
    rock(x, z, w, w * 0.8, h, x);
  }

  for (const [x, z, y, h] of [
    [-32, -6, 15, 22],
    [-40, 1, 13, 15],
  ]) {
    taper(x, z, y, h * 0.77, h * 0.32, 0.4, 0x1d6175, 5);
    taper(x, z, y + h * 0.33, h * 0.7, h * 0.26, 0.3, 0x298c89, 5);
  }

  // The cottage is a pentagonal prism under two sloped, solid roof panels.
  const home = placement(24, 16, 1, -0.56);
  const end = (z) => [home(-10, 0, z), home(10, 0, z), home(10, 14, z), home(0, 24, z), home(-10, 14, z)];
  prism(end(-11), end(11), white);
  box(home, 0, -2, 0, 21, 3, 23, navy);
  function pane(place, x, y, z, w, h, color, kind) {
    quad(place(x, y, z), place(x + w, y, z), place(x + w, y + h, z), place(x, y + h, z), color, kind);
  }
  for (const sign of [-1, 1]) {
    const slope = (z) => [home(0, 24, z), home(12 * sign, 12, z), home(12 * sign, 14.5, z), home(0, 26.5, z)];
    prism(slope(-13), slope(13), colors.roof);
    const front = placement(...home(0, 0, sign * 11), sign < 0 ? Math.PI - 0.56 : -0.56);
    pane(front, -5, 2, 0.1, 10, 10, navy);
    pane(front, -4, 3, 0.2, 8, 8, colors.glass, lit);
    pane(front, -0.5, 3, 0.3, 1, 8, navy);
    pane(front, -4, 6.5, 0.3, 8, 1, navy);
    const side = placement(...home(10 * sign, 0, 0), (sign * Math.PI) / 2 - 0.56);
    for (const x of [-7, 2]) {
      pane(side, x, 3, 0.1, 5, 8, navy);
      pane(side, x + 1, 4, 0.2, 3, 6, colors.glass, lit);
    }
  }
  box(home, 5, 17, -5, 4, 12, 4, red);
  box(home, 5, 29, -5, 5, 1.6, 5, navy);

  const base = placement(towerX, 0, 0);
  // Join consecutive rings into one closed shell, sharing the boundaries
  // between paint bands instead of capping every interior cross section.
  function tower(profile) {
    let previous;
    for (const [y, r, color] of profile) {
      const next = ring(towerX, y, 0, r, 10);
      if (previous) join(previous, next, color);
      else cap(next, color);
      previous = next;
    }
    cap(previous, profile.at(-1)[2]);
  }
  tower([
    [15, 18, navy],
    [19, 17, navy],
    [21, 16, white],
    [32, 14.4, white],
    [43, 12.8, red],
    [54, 11.2, white],
    [65, 9.6, red],
    [68, 15, navy],
    [70, 15, blue],
    [70, 9, blue],
    [73, 9, navy],
  ]);
  box(base, 0, 20, 15.1, 6, 10, 1.6, navy);
  pane(base, 1, 24, 16, 1, 1, colors.glass, lit);
  box(base, 0, 46, 11.6, 3, 6, 1.4, navy);
  box(base, 0, 16, 20.5, 9, 4.5, 11, 0xb8cdf1);
  for (let i = 0; i < 6; i++) box(base, 0, -1, 27.75 + i * 3.5, 9, 18.5 - i * 3, 3.5, 0xb8cdf1);

  // Continuous handrail, posts and lantern cage.
  for (const [x, y, z] of ring(towerX, 70, 0, 14, 10)) {
    box(base, x - towerX, y, z, 0.85, 5, 0.85, navy);
  }
  const rail = (y, r) => ring(towerX, y, 0, r, 10);
  join(rail(74, 14.5), rail(75, 14.5), navy);
  join(rail(74, 13.5), rail(75, 13.5), navy);
  join(rail(75, 13.5), rail(75, 14.5), navy);
  join(rail(74, 13.5), rail(74, 14.5), navy);

  for (const [x, y, z] of ring(towerX, 73, 0, 8.3, 6)) box(base, x - towerX, y, z, 1.25, 12, 1.25, navy);
  taper(towerX, 0, 73, 12, 4.5, 4.5, colors.lamp, 8, lit);
  tower([
    [85, 11.5, navy],
    [87, 11.5, navy],
    [95, 1.3, colors.roof],
  ]);
  taper(towerX, 0, 95, 4, 1, 1, navy, 5);
  taper(towerX, 0, 99, 2, 1.6, 1, colors.glass, 5);
  taper(towerX, 0, 73, 12, 8, 8, colors.glass, 6, glass);

  // The last triangles use additive blending. The depth buffer still
  // occludes the cone when it swings around the far side of the tower.
  const opaqueCount = data.length / stride;
  const beamRing = (length, r) => ring(0, length, 0, r, 20).map(([y, x, z]) => [x, y, z]);
  join(beamRing(0, 1.8), beamRing(beam.length, beam.width), 0xffc235, cone);
  quad([-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0], 0xffbf2a, halo);
  return { vertices: new Float32Array(data), opaqueCount };
}

function renderer(gl) {
  if (!gl.getExtension("OES_standard_derivatives")) return null;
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
  const { vertices, opaqueCount } = model();
  const count = vertices.length / stride;
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.STATIC_DRAW);
  function attribute(name, count, offset) {
    const index = gl.getAttribLocation(program, name);
    gl.enableVertexAttribArray(index);
    gl.vertexAttribPointer(index, count, gl.FLOAT, false, stride * 4, offset * 4);
  }
  attribute("position", 3, 0);
  attribute("paint", 4, 3);
  gl.uniform4f(
    gl.getUniformLocation(program, "camera"),
    radians(camera.elevation),
    camera.distance,
    camera.target,
    1 / Math.tan(radians(camera.fov / 2)),
  );
  gl.uniform2f(gl.getUniformLocation(program, "turn"), radians(camera.turn), tau / camera.seconds);
  gl.uniform3f(gl.getUniformLocation(program, "lamp"), towerX, lampHeight, 0);
  const animation = gl.getUniformLocation(program, "animation");
  gl.enable(gl.DEPTH_TEST);
  gl.depthFunc(gl.LEQUAL);
  gl.enable(gl.BLEND);

  return (time, angle, pulse) => {
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.uniform3f(animation, time, angle, pulse);
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.drawArrays(gl.TRIANGLES, 0, opaqueCount);
    gl.depthMask(false);
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.drawArrays(gl.TRIANGLES, opaqueCount, count - opaqueCount);
    gl.depthMask(true);
  };
}

function mount(canvas) {
  const area = canvas.parentElement;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let gl, draw, frame, last, listening, reply;
  let visible = false;
  let elapsed = 0;
  let angle = beam.startAngle;

  // Observe the existing busy signal. The connection check on load isn't a reply.
  const busy = () => Boolean(document.querySelector('button[aria-busy="true"]:not(#btn-retry)'));
  let thinking = busy();

  function paint(now) {
    if (!listening) frame = requestAnimationFrame(paint);
    const dt = last === undefined ? 0 : (now - last) / 1000;
    if (last !== undefined && dt < 1 / design.maxFps - 0.001) return;
    last = now;
    elapsed += dt;
    angle -= (dt * tau) / (thinking ? beam.thinkingSeconds : beam.idleSeconds);
    const phase = reply === undefined ? 0 : (now - reply) / (1000 * design.pulseSeconds);
    const pulse = phase > 0 && phase < 1 ? Math.sin(Math.PI * phase) : 0;
    draw(elapsed, angle, pulse);
    if (canvas.hidden) canvas.hidden = false;
  }

  function pause() {
    cancelAnimationFrame(frame);
    last = undefined;
  }

  function refresh() {
    pause();
    if (reduced.matches) {
      canvas.hidden = true;
      return;
    }
    if (!visible || document.hidden || draw === null) return;
    const bounds = area.getBoundingClientRect();
    const ratio = Math.min(devicePixelRatio, design.maxDpr);
    const width = Math.round(bounds.width * ratio);
    const height = Math.round(bounds.height * ratio);
    if (!width || !height) return;
    // Create the context only when a frame is needed. Keep the SVG in flow.
    if (!draw) {
      gl = canvas.getContext("webgl", { antialias: true, powerPreference: "low-power" });
      draw = gl && renderer(gl);
      if (!draw) return;
    }
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
      gl.viewport(0, 0, width, height);
    }
    frame = requestAnimationFrame(paint);
  }

  function resume() {
    clearTimeout(listening);
    listening = undefined;
    refresh();
  }

  document.addEventListener("input", (event) => {
    if (!event.target.matches("input[type=search], input[type=number], textarea")) return;
    pause();
    clearTimeout(listening);
    listening = setTimeout(resume, design.listenMs);
  });
  new MutationObserver(() => {
    const active = busy();
    if (thinking === active) return;
    thinking = active;
    reply = thinking ? undefined : performance.now();
    resume();
  }).observe(document.querySelector("main"), { subtree: true, attributeFilter: ["aria-busy"] });

  canvas.addEventListener("webglcontextlost", (event) => {
    event.preventDefault();
    canvas.hidden = true;
    draw = null;
    pause();
  });
  canvas.addEventListener("webglcontextrestored", () => {
    draw = undefined;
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
