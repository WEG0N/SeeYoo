// Desenha o vídeo: zoom, giro, realce e o deslize que esconde os saltos da câmera.
// Sem WebGL, o <video> aparece como veio e o resto da página continua funcionando.
"use strict";

const VERTEX = `
attribute vec2 at;
uniform vec4 box;
uniform vec3 mapX, mapY;
varying vec2 uv;
void main() {
  gl_Position = vec4(box.xy + at * box.zw, 0.0, 1.0);
  vec3 p = vec3(at.x, at.y, 1.0);
  uv = vec2(dot(mapX, p), dot(mapY, p));
}`;
// o mesmo realce do aplicativo (assets/clarear.frag)
const FRAGMENT = `
precision highp float;
varying vec2 uv;
uniform sampler2D source;
uniform vec2 pixel;
uniform float power, enhance;
const vec3 LIGHT = vec3(0.299, 0.587, 0.114);
float at(float x, float y) { return dot(texture2D(source, uv + pixel * vec2(x, y)).rgb, LIGHT); }
void main() {
  vec3 rgb = 0.25 * (texture2D(source, uv + pixel * vec2(0.25, 0.25)).rgb + texture2D(source, uv + pixel * vec2(-0.25, 0.25)).rgb
                   + texture2D(source, uv + pixel * vec2(0.25, -0.25)).rgb + texture2D(source, uv + pixel * vec2(-0.25, -0.25)).rgb);
  float light = max(dot(rgb, LIGHT), 0.004);
  if (enhance > 0.0) {
    float n = at(0.0, -1.0), s = at(0.0, 1.0), w = at(-1.0, 0.0), e = at(1.0, 0.0);
    float low = min(light, min(min(n, s), min(w, e))), high = max(light, max(max(n, s), max(w, e)));
    float around = (at(7.0, 3.0) + at(-7.0, -3.0) + at(3.0, -7.0) + at(-3.0, 7.0)
                  + at(15.0, -6.0) + at(-15.0, 6.0) + at(6.0, 15.0) + at(-6.0, -15.0)) / 8.0;
    float fine = light - (n + s + w + e) / 4.0;
    float real = smoothstep(0.004, 0.03, high - low) * smoothstep(0.03, 0.2, light);
    float room = sqrt(clamp(min(low, 1.0 - high) / max(high, 0.01), 0.0, 1.0));
    float sharp = light + fine * 1.3 * real * room;
    sharp += clamp(light - around, -0.12, 0.12) * 0.22 * smoothstep(0.02, 0.12, around);
    sharp = clamp(sharp, low - 0.04, high + 0.04);
    sharp += (1.0 - smoothstep(0.0, 0.45, around)) * 0.8 * sharp * (1.0 - sharp);
    rgb *= clamp(sharp, 0.0, 1.0) / light;
    float mid = dot(rgb, LIGHT);
    rgb = clamp(mix(vec3(mid), rgb, 1.06), 0.0, 1.0);
    light = max(mid, 0.004);
  }
  gl_FragColor = vec4(min(rgb * min(pow(light, power) / light, 6.0), vec3(1.0)), 1.0);
}`;
const POWER = [1, 0.75, 0.58, 0.45];
// ponto da tela -> ponto da imagem da câmera, para cada giro
const MAPS = {
  0: [[1, 0, 0], [0, 1, 0]], 90: [[0, 1, 0], [-1, 0, 1]],
  180: [[-1, 0, 1], [0, -1, 1]], 270: [[0, -1, 1], [1, 0, 0]],
};

// Quanto a câmera andou entre dois quadros pequenos em cinza, em frações da imagem; null = não andou
const SW = 192, SH = 108, CLOCK = 11;
function slip(a, b) {
  let meanA = 0, meanB = 0;
  for (let i = 0; i < a.length; i++) { meanA += a[i]; meanB += b[i]; }
  const shift = (meanA - meanB) / a.length;
  const cost = (dx, dy, step) => {
    let total = 0, count = 0;
    const x0 = Math.max(0, -dx), x1 = SW - Math.max(0, dx), y0 = CLOCK + Math.max(0, -dy), y1 = SH - Math.max(0, dy);
    for (let y = y0; y < y1; y += step) {
      let one = (y + dy) * SW + x0 + dx, two = y * SW + x0;
      for (let x = x0; x < x1; x += step, one += step, two += step) { total += Math.abs(a[one] - b[two] - shift); count++; }
    }
    return total / count;
  };
  const still = cost(0, 0, 2);
  if (still < 1.2) return null;
  let best = [still, 0, 0];
  for (let dy = -14; dy <= 14; dy += 2) for (let dx = -28; dx <= 28; dx += 2) {
    const c = cost(dx, dy, 3);
    if (c < best[0]) best = [c, dx, dy];
  }
  const near = new Map(), fine = (x, y) => {
    const key = x * 1000 + y;
    if (!near.has(key)) near.set(key, cost(x, y, 1));
    return near.get(key);
  };
  let [, x, y] = best, low = fine(x, y);
  for (let moved = true, turns = 0; moved && turns < 8; turns++) {
    moved = false;
    for (const [i, j] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) if (fine(x + i, y + j) < low) { x += i; y += j; low = fine(x, y); moved = true; }
  }
  if (low > still * 0.6 || (Math.abs(x) < 1 && Math.abs(y) < 1)) return null;
  // o custo cai em V, não em parábola
  const between = (l, m, h) => { const steep = Math.max(l, h) - m; return steep > 0 ? (l - h) / (2 * steep) : 0; };
  return [(x + between(fine(x - 1, y), low, fine(x + 1, y))) / SW, (y + between(fine(x, y - 1), low, fine(x, y + 1))) / SH];
}

class Screen {
  constructor(stage, video, canvas) {
    this.stage = stage;
    this.video = video;
    this.canvas = canvas;
    this.zoom = 1;
    this.pan = { x: 0, y: 0 };
    this.off = { x: 0, y: 0 };   // deslize, em frações da imagem como aparece na tela
    this.jump = { x: 0, y: 0 };
    this.rotation = this.level = 0;
    this.enhance = this.aiming = this.steady = false;
    this.until = 0;
    this.last = null;
    this.canAim = () => false;
    this.onAim = this.onTap = this.onZoom = () => {};
    this.calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    this.start();
    this.gestures();
    new ResizeObserver(() => { this.settle(); this.draw(); }).observe(stage);
    this.follow();
  }

  get works() { return !!this.gl; }

  start() {
    const gl = this.canvas.getContext("webgl", { alpha: false, antialias: false, depth: false });
    this.gl = null;
    this.canvas.hidden = true;
    if (!gl) return;
    const program = gl.createProgram();
    for (const [kind, text] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
      const shader = gl.createShader(kind);
      gl.shaderSource(shader, text);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return;
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), gl.STATIC_DRAW);
    const at = gl.getAttribLocation(program, "at");
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, 2, gl.FLOAT, false, 0, 0);
    this.places = Object.fromEntries(["box", "mapX", "mapY", "pixel", "power", "enhance"].map(n => [n, gl.getUniformLocation(program, n)]));
    const texture = () => {
      const made = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, made);
      for (const [name, value] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]])
        gl.texParameteri(gl.TEXTURE_2D, name, value);
      return made;
    };
    this.now = texture();
    this.before = texture();
    this.covered = false;
    this.gl = gl;
    this.canvas.addEventListener("webglcontextlost", event => { event.preventDefault(); this.gl = null; this.canvas.hidden = true; this.layout(); }, { once: true });
    this.canvas.addEventListener("webglcontextrestored", () => this.start(), { once: true });
    this.small = [[768, 432], [384, 216], [SW, SH]].map(([w, h], i) => {
      const canvas = document.createElement("canvas");
      canvas.width = w;
      canvas.height = h;
      return canvas.getContext("2d", { alpha: false, willReadFrequently: i === 2 });
    });
  }

  // ------------------------------------------------------------ quadros

  follow() {
    const video = this.video;
    if (video.requestVideoFrameCallback) {
      const next = () => { this.frame(); video.requestVideoFrameCallback(next); };
      video.requestVideoFrameCallback(next);
      return;
    }
    let seen = -1;
    const look = () => {
      if (video.currentTime !== seen && video.readyState > 1) { seen = video.currentTime; this.frame(); }
      requestAnimationFrame(look);
    };
    look();
  }

  // recomeçou: o que estava na tela não vale mais
  reset() {
    this.last = null;
    this.covered = false;
    this.canvas.hidden = true;
    this.hold(0, 0);
    this.aiming = false;
  }

  turning() { this.until = performance.now() + 3500; }

  frame() {
    const { gl, video } = this;
    if (!gl || !video.videoWidth) return;
    let moved = null;
    if (performance.now() < this.until && !this.calm) {
      const seen = this.shrink();
      if (this.last) moved = slip(this.last, seen);
      this.last = seen;
    } else this.last = null;
    if (moved) [this.now, this.before] = [this.before, this.now];
    gl.bindTexture(gl.TEXTURE_2D, this.now);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, video);
    this.canvas.hidden = false;
    if (moved) this.slide(...this.turned(...moved));
    this.draw();
  }

  shrink() {
    let from = this.video;
    for (const context of this.small) {
      context.drawImage(from, 0, 0, context.canvas.width, context.canvas.height);
      from = context.canvas;
    }
    const data = this.small[2].getImageData(0, 0, SW, SH).data, gray = new Uint8Array(SW * SH);
    for (let i = 0; i < gray.length; i++) gray[i] = (data[4 * i] * 77 + data[4 * i + 1] * 150 + data[4 * i + 2] * 29) >> 8;
    return gray;
  }

  turned(dx, dy) {
    for (let i = 0; i < this.rotation / 90; i++) [dx, dy] = [-dy, dx];
    return [dx, dy];
  }

  slide(dx, dy) {
    this.jump = { x: dx, y: dy };
    this.covered = true;
    this.hold(this.off.x + dx, this.off.y + dy);
    if (!this.aiming) this.rest(760, this.steady);
  }

  hold(x, y) {
    cancelAnimationFrame(this.ride);
    this.off = { x, y };
  }

  // leva o deslize até zero; reto = passo igual, porque ainda vem outro salto
  rest(time, straight = false) {
    cancelAnimationFrame(this.ride);
    const from = this.off, begin = performance.now();
    const step = now => {
      const part = Math.min(1, Math.max(0, (now - begin) / time)), left = straight ? 1 - part : (1 - part) ** 2;
      this.off = { x: from.x * left, y: from.y * left };
      this.draw();
      if (part < 1) this.ride = requestAnimationFrame(step);
    };
    this.ride = requestAnimationFrame(step);
  }

  // a câmera chegou onde a pessoa arrastou, ou desistiu
  arrive() {
    if (this.aiming && !this.dragging) { this.aiming = false; this.rest(300); }
  }

  // ------------------------------------------------------------ desenho

  // tamanho da imagem na tela, sem zoom
  fit() {
    const w = this.stage.clientWidth, h = this.stage.clientHeight, side = this.rotation % 180 !== 0;
    const ratio = (this.video.videoWidth || 16) / (this.video.videoHeight || 9), shape = side ? 1 / ratio : ratio;
    return w / h > shape ? { w: h * shape, h } : { w, h: w / shape };
  }

  look({ rotation, brighten = 0, enhance = false }) {
    Object.assign(this, { rotation, level: brighten, enhance });
    this.layout();
    this.draw();
  }

  // o <video> por baixo: aparece se não houver WebGL
  layout() {
    const { stage, video } = this, side = this.rotation % 180 !== 0;
    video.style.width = (side ? stage.clientHeight : stage.clientWidth) + "px";
    video.style.height = (side ? stage.clientWidth : stage.clientHeight) + "px";
    video.style.transform = `translate(-50%, -50%) translate(${this.pan.x}px, ${this.pan.y}px) scale(${this.zoom}) rotate(${this.rotation}deg)`;
    video.style.filter = !this.works && this.level ? `brightness(${[1, 1.25, 1.5, 1.8][this.level]})` : "";
  }

  draw() {
    const { gl, canvas, stage } = this;
    if (!gl || canvas.hidden || !stage.clientWidth) return;
    const scale = Math.min(devicePixelRatio || 1, 2), w = Math.round(stage.clientWidth * scale), h = Math.round(stage.clientHeight * scale);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    const fit = this.fit(), wide = fit.w * this.zoom, high = fit.h * this.zoom, side = this.rotation % 180 !== 0;
    const [mapX, mapY] = MAPS[this.rotation] || MAPS[0], at = this.places;
    gl.uniform3fv(at.mapX, mapX);
    gl.uniform3fv(at.mapY, mapY);
    // um ponto da tela ou um da câmera, o que for maior
    gl.uniform2f(at.pixel, Math.max(1 / this.video.videoWidth, 1 / ((side ? high : wide) * scale)), Math.max(1 / this.video.videoHeight, 1 / ((side ? wide : high) * scale)));
    gl.uniform1f(at.power, POWER[this.level] || 1);
    gl.uniform1f(at.enhance, this.enhance ? 1 : 0);
    const paint = (texture, x, y) => {
      const left = (stage.clientWidth - wide) / 2 + this.pan.x + x * wide, top = (stage.clientHeight - high) / 2 + this.pan.y + y * high;
      gl.uniform4f(at.box, left / stage.clientWidth * 2 - 1, 1 - top / stage.clientHeight * 2, wide / stage.clientWidth * 2, -high / stage.clientHeight * 2);
      gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    };
    // o quadro de antes do salto cobre a beirada que o deslize deixa vazia
    if (this.covered && !this.aiming && (this.off.x || this.off.y)) paint(this.before, this.off.x - this.jump.x, this.off.y - this.jump.y);
    paint(this.now, this.off.x, this.off.y);
  }

  // ------------------------------------------------------------ zoom e dedos

  settle() {
    const fit = this.fit(), room = (size, space) => Math.max(0, (size * this.zoom - space) / 2);
    const x = room(fit.w, this.stage.clientWidth), y = room(fit.h, this.stage.clientHeight);
    this.pan = { x: Math.max(-x, Math.min(x, this.pan.x)), y: Math.max(-y, Math.min(y, this.pan.y)) };
    this.layout();
  }

  setZoom(value, at) {
    const next = Math.max(1, Math.min(6, value)), k = next / this.zoom;
    const dx = at ? at.x - this.stage.clientWidth / 2 : 0, dy = at ? at.y - this.stage.clientHeight / 2 : 0;
    this.pan = { x: dx - (dx - this.pan.x) * k, y: dy - (dy - this.pan.y) * k };
    this.zoom = next;
    this.settle();
    this.draw();
    this.onZoom();
  }

  gestures() {
    const { stage } = this, fingers = new Map();
    let from = null, moved = false, tapped = 0, spread = 0, many = false;
    const place = event => { const box = stage.getBoundingClientRect(); return { x: event.clientX - box.left, y: event.clientY - box.top }; };
    const middle = () => { const [a, b] = [...fingers.values()]; return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, far: Math.hypot(a.x - b.x, a.y - b.y) || 1 }; };
    const drop = () => {
      if (!this.dragging) return;
      this.dragging = false;
      const { x, y } = this.off;
      if (!many && Math.max(Math.abs(x), Math.abs(y)) > 0.02) this.onAim(-x, -y);
      else this.arrive();
    };
    stage.addEventListener("pointerdown", event => {
      if (event.button) return;
      stage.setPointerCapture(event.pointerId);
      fingers.set(event.pointerId, place(event));
      if (fingers.size === 1) { moved = many = false; from = { ...place(event), pan: this.pan, off: this.off }; }
      if (fingers.size === 2) { many = true; drop(); spread = middle(); }
    });
    stage.addEventListener("pointermove", event => {
      if (!fingers.has(event.pointerId)) return;
      fingers.set(event.pointerId, place(event));
      if (fingers.size === 2) {
        const now = middle();
        this.pan = { x: this.pan.x + now.x - spread.x, y: this.pan.y + now.y - spread.y };
        this.setZoom(this.zoom * now.far / spread.far, now);
        spread = now;
        return;
      }
      if (many || !from) return;
      const p = fingers.get(event.pointerId), dx = p.x - from.x, dy = p.y - from.y;
      if (!moved && Math.hypot(dx, dy) < 9) return;
      if (!moved) {
        moved = true;
        if (this.zoom === 1 && this.canAim()) { this.dragging = this.aiming = true; }
      }
      if (this.zoom > 1) { this.pan = { x: from.pan.x + dx, y: from.pan.y + dy }; this.settle(); this.draw(); }
      else if (this.dragging) {
        const fit = this.fit(), limit = v => Math.max(-0.6, Math.min(0.6, v));
        this.hold(limit(from.off.x + dx / fit.w), limit(from.off.y + dy / fit.h));
        this.draw();
      }
    });
    const up = event => {
      if (!fingers.delete(event.pointerId)) return;
      if (event.type === "pointercancel") many = true;
      drop();
      if (fingers.size || moved || many || event.type !== "pointerup") return;
      const now = performance.now();
      if (now - tapped < 320) {
        tapped = 0;
        this.setZoom(this.zoom > 1 ? 1 : 2.5, place(event));
      } else { tapped = now; this.onTap(); }
    };
    stage.addEventListener("pointerup", up);
    stage.addEventListener("pointercancel", up);
    stage.addEventListener("wheel", event => {
      event.preventDefault();
      this.setZoom(this.zoom * (event.deltaY < 0 ? 1.2 : 1 / 1.2), place(event));
    }, { passive: false });
  }
}
