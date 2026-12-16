// The avatar is a single mesh. The lamp, eyes and shadow share the body's draw.
const design = {
  navy: 0x173366,
  blue: 0x3469cd,
  white: 0xfffdf6,
  red: 0xef4842,
  brass: 0xffb631,
  ink: 0x172849,
  glass: 0xffcd52,
  faceY: 62,
  fps: 30,
  maxDpr: 2,
  idleSeconds: 5.6,
  blinkSeconds: 4.2,
  thinkSeconds: 2.4,
  replySeconds: 0.96,
  typingMs: 2000,
};
const tau = 2 * Math.PI;
const body = 0,
  lamp = 1,
  eye = 2,
  shadow = 3,
  glow = 4;
const stride = 7;

function model() {
  const { navy, blue, red, white, brass, ink, glass, faceY } = design;
  const data = [];
  function triangle(a, b, c, rgb, part = body) {
    const r = (rgb >> 16) / 255,
      g = ((rgb >> 8) & 255) / 255,
      b0 = (rgb & 255) / 255;
    for (const p of [a, b, c]) data.push(...p, r, g, b0, part);
  }
  function face(points, rgb, part) {
    for (let i = 2; i < points.length; i++) triangle(points[0], points[i - 1], points[i], rgb, part);
  }
  function join(lower, upper, rgb, part) {
    lower.forEach((p, i) => {
      const j = (i + 1) % lower.length;
      face([p, lower[j], upper[j], upper[i]], rgb, part);
    });
  }
  // Revolve an outline in horizontal rings. Adjacent bands share their edge.
  function lathe(profile, sides = 8) {
    let previous;
    for (const [y, r, color] of profile) {
      const ring = Array.from({ length: sides }, (_, i) => {
        const a = ((i - 0.5) * tau) / sides;
        return [r * Math.sin(a), y, r * Math.cos(a)];
      });
      if (previous) join(previous, ring, color);
      else face(ring, color);
      previous = ring;
    }
    face(previous, profile.at(-1)[2]);
  }
  function oval(x, y, z, w, h, color, part, sides = 10) {
    face(
      Array.from({ length: sides }, (_, i) => {
        const a = (i * tau) / sides;
        return [x + w * Math.cos(a), y + h * Math.sin(a), z];
      }),
      color,
      part,
    );
  }

  const plane = [
    [-1, -1, 0],
    [1, -1, 0],
    [1, 1, 0],
    [-1, 1, 0],
  ];
  face(plane, navy, shadow);
  face(plane, brass, glow);

  // Flared base, striped tower and a broad gallery lip.
  lathe([
    [0, 27, navy],
    [3, 30, navy],
    [7, 30, blue],
    [8, 27, navy],
    [18, 25, white],
    [32, 22, red],
    [39, 21, white],
    [43, 31, navy],
    [47, 31, blue],
    [48, 26, navy],
  ]);
  const door = [
    [-4, 7],
    [4, 7],
    [4, 12],
    [3, 15],
    [0, 16],
    [-3, 15],
    [-4, 12],
  ];
  face(
    door.map(([x, y]) => [x, y, 26 - (y - 7) * 0.2]),
    navy,
  );
  oval(2, 11, 25.5, 0.8, 0.8, brass, body, 6);

  // A wide front pane leaves room for the eyes to look around.
  const pane = (y) =>
    [
      [-18, 17],
      [18, 17],
      [25, 9],
      [25, -9],
      [18, -17],
      [-18, -17],
      [-25, -9],
      [-25, 9],
    ].map(([x, z]) => [x, y, z]);
  join(pane(47), pane(77), glass, lamp);
  for (const side of [-1, 1]) {
    const post = (y) =>
      [
        [17, 18],
        [20, 18],
        [20, 15],
        [17, 15],
      ].map(([x, z]) => [side * x, y, z]);
    join(post(47), post(76), navy);
    oval(side * 8, faceY, 17.6, 3.2, 5.5, ink, eye, 12);
    oval(side * 8 - 1, faceY + 2, 17.9, 1.12, 1.12, white, eye, 6);
  }
  // Dark brim, faceted blue roof, small brass finial.
  lathe([
    [76, 30, navy],
    [80, 30, navy],
    [90, 6, blue],
    [91, 3, navy],
  ]);
  lathe(
    [
      [90, 1.8, navy],
      [94, 1.8, navy],
      [95, 3.6, brass],
      [98, 2.4, brass],
    ],
    6,
  );
  return new Float32Array(data);
}

const vertexShader = `
  attribute vec3 point;
  attribute vec4 paint;
  uniform vec4 pose; // lean, forward tip, height scale, hop
  uniform vec4 face; // gaze x/y, eye opening, lamp brightness
  varying vec3 view;
  varying vec4 material;
  varying vec2 uv;

  vec2 rotate(vec2 p, float a) {
    float c = cos(a), s = sin(a);
    return vec2(c*p.x - s*p.y, s*p.x + c*p.y);
  }
  void main() {
    material = paint;
    uv = point.xy;
    vec3 p = point;
    if (paint.a == ${eye}.0) {
      p.x += face.x;
      p.y = ${design.faceY}. + (p.y - ${design.faceY}.) * face.z + face.y;
    }
    if (paint.a == ${glow}.0) p = vec3(0., ${design.faceY}., 0.);
    p.xz = rotate(p.xz, .22);
    p.xz *= 1.5 - .5 * pose.z;
    p.y *= pose.z;
    p.yz = rotate(p.yz, pose.y);
    p.xy = rotate(p.xy, pose.x);
    p.y += pose.w + 18. * length(pose.xy);
    // Fixed perspective camera, looking down slightly toward the base.
    p.yz = rotate(p.yz - vec2(47., 0.), .15);
    view = p - vec3(0., 0., 238.);
    if (paint.a == ${shadow}.0) {
      view = vec3(uv * vec2(40., 8.) - vec2(0., 49.), -238.);
    } else if (paint.a == ${glow}.0) {
      view.xy += uv * (34. + 8. * face.w);
    }
    gl_Position = vec4(view.xy * vec2(4.665, 3.732), -1.04*view.z - 20.4, -view.z);
    if (paint.a >= ${shadow}.0) gl_Position.z = gl_Position.w * .999;
  }`;

const fragmentShader = `
  #extension GL_OES_standard_derivatives : enable
  precision highp float;
  uniform vec4 pose;
  uniform vec4 face;
  varying vec3 view;
  varying vec4 material;
  varying vec2 uv;
  void main() {
    vec3 n = normalize(cross(dFdx(view), dFdy(view)));
    float kind = floor(material.a + .5);
    vec3 base = material.rgb;
    if (kind >= ${shadow}.0) {
      float weight = max(0., 1. - dot(uv,uv));
      float opacity = kind == ${shadow}.0 ? .31 - pose.w*.017 : .23 + face.w*.55;
      gl_FragColor = vec4(base, opacity * weight * weight);
    } else if (kind == ${lamp}.0) {
      float center = 1. - smoothstep(0., 24., abs(uv.y - ${design.faceY}.));
      vec3 amber = mix(vec3(1.,.58,.08),base,center) * (.8 + .2*n.z);
      gl_FragColor = vec4(mix(amber,vec3(1.,1.,.8),.23 + face.w*.65), 1.);
    } else if (kind == ${eye}.0) {
      gl_FragColor = vec4(base, 1.);
    } else {
      vec3 sky = mix(vec3(.12,.19,.38), vec3(.75,.84,1.), .5 + .5*n.y);
      float sun = max(0., dot(n, normalize(vec3(-.65,.68,.54))));
      gl_FragColor = vec4(base * sqrt(sky + vec3(1.,.88,.7) * sun), 1.);
    }
  }`;

function renderer(gl, values) {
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
  const vertices = model();
  const count = vertices.length / stride;
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.STATIC_DRAW);
  function attribute(name, count, offset) {
    const index = gl.getAttribLocation(program, name);
    gl.enableVertexAttribArray(index);
    gl.vertexAttribPointer(index, count, gl.FLOAT, false, stride * 4, offset * 4);
  }
  attribute("point", 3, 0);
  attribute("paint", 4, 3);
  const pose = gl.getUniformLocation(program, "pose");
  const face = gl.getUniformLocation(program, "face");
  gl.enable(gl.DEPTH_TEST);
  gl.depthFunc(gl.LEQUAL);
  gl.enable(gl.BLEND);
  gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

  const bodyValues = values.subarray(0, 4);
  const faceValues = values.subarray(4);
  return () => {
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.uniform4fv(pose, bodyValues);
    gl.uniform4fv(face, faceValues);
    gl.drawArrays(gl.TRIANGLES, 0, count);
  };
}

// Smooth one-shot gestures without a physics loop or animation library.
function bump(t, center, radius) {
  const u = (t - center) / radius;
  return Math.max(0, 1 - u * u) ** 2;
}

function mount(canvas) {
  const area = canvas.parentElement;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const birth = performance.now();
  const values = new Float32Array([0, 0, 1, 0, 0, 0, 1, 0]);
  const previous = values.slice();
  let gl, draw, frame, last, wake, typing;
  let visible = false;
  let state = "idle",
    started = birth - 1000,
    direction = -1;

  function paint(now) {
    if (last !== undefined && now - last < 1000 / design.fps - 0.7) {
      frame = requestAnimationFrame(paint);
      return;
    }
    last = now;
    const age = (now - birth) / 1000;
    const t = Math.max(0, (now - started) / 1000);
    const breath = (tau * age) / design.idleSeconds;
    const blinkIn = design.blinkSeconds - (age % design.blinkSeconds);
    let lean = 0,
      tip = 0,
      height = 1,
      lift = 0,
      x = 0,
      y = 0,
      light = 0;
    if (state === "listening") {
      lean = -0.13 * direction;
      tip = 0.13;
      x = 2.6 * direction;
      y = -2.2;
      light = 0.62;
    } else if (state === "thinking") {
      const beat = (tau * t) / design.thinkSeconds;
      const pulse = 0.5 + 0.5 * Math.sin(beat);
      lift = 2.8 * pulse;
      lean = -0.035 * Math.sin(beat);
      light = 0.16 + 0.58 * pulse;
      x = 3 * Math.sin(beat);
      y = 1.3;
    } else if (state === "telling") {
      if (t >= design.replySeconds) {
        setState("idle");
        return;
      }
      lift = 6.3 * bump(t, 0.39, 0.26);
      height += 0.025 * bump(t, 0.29, 0.15) - 0.064 * (bump(t, 0.11, 0.11) + bump(t, 0.69, 0.16));
      lean = -0.048 * bump(t, 0.4, 0.3);
      light = bump(t, 0.38, 0.24);
      y = 1.4 * bump(t, 0.4, 0.3);
    } else {
      lean = 0.034 * Math.sin(breath);
      height += 0.013 * Math.cos(breath);
      light = 0.1 + 0.07 * Math.cos(breath);
    }

    values[0] = lean;
    values[1] = tip;
    values[2] = height;
    values[3] = lift;
    values[4] = x;
    values[5] = y;
    values[6] = 1 - 0.94 * bump(blinkIn, 0.17, 0.17);
    values[7] = light;
    const mix = Math.min(1, t / (state === "telling" ? 0.1 : 0.32));
    if (mix < 1) {
      const ease = mix * mix * (3 - 2 * mix);
      for (let i = 0; i < values.length; i++) values[i] = previous[i] + (values[i] - previous[i]) * ease;
    }
    draw();
    if (canvas.hidden) canvas.hidden = false;

    if (state === "listening" && mix === 1 && blinkIn > 0.36) {
      wake = setTimeout(
        () => {
          frame = requestAnimationFrame(paint);
        },
        (blinkIn - 0.36) * 1000,
      );
    } else frame = requestAnimationFrame(paint);
  }

  function pause() {
    cancelAnimationFrame(frame);
    clearTimeout(wake);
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
    if (!draw) {
      gl = canvas.getContext("webgl", { antialias: true, powerPreference: "low-power" });
      draw = gl && renderer(gl, values);
      if (!draw) return;
    }
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
      gl.viewport(0, 0, width, height);
    }
    frame = requestAnimationFrame(paint);
  }

  function setState(name) {
    if (name === "speaking") name = "telling";
    if (!["idle", "listening", "thinking", "telling"].includes(name)) return;
    clearTimeout(typing);
    if (name === state) return;
    previous.set(values);
    state = name;
    started = performance.now();
    if (state === "listening") {
      const field = document.querySelector("#chat-input").getBoundingClientRect();
      const avatar = area.getBoundingClientRect();
      const dx = field.left + field.width / 2 - avatar.left - avatar.width / 2;
      direction = Math.max(-1, Math.min(1, dx / 140));
    }
    refresh();
  }

  // Input content stays with the form. Ignore the startup connection check.
  document.addEventListener("input", (event) => {
    if (!event.target.matches("input[type=search],input[type=text],input[type=number],textarea")) return;
    setState("listening");
    typing = setTimeout(() => setState("idle"), design.typingMs);
  });
  const busy = () => Boolean(document.querySelector('button[aria-busy="true"]:not(#btn-retry)'));
  let working = busy();
  if (working) setState("thinking");
  new MutationObserver(() => {
    const active = busy();
    if (working === active) return;
    working = active;
    setState(active ? "thinking" : "telling");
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
  return setState;
}

// Voice clients can hold "listening", then signal "speaking" for one greeting.
export const setState = mount(document.querySelector(".harbor canvas"));
// app.js is a classic script, so it sends voice and chat states as a page event.
document.addEventListener("harbor-state", (event) => setState(String(event.detail)));
