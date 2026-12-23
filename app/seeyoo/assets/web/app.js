// Página do SeeYoo: entrar, escolher a câmera, assistir e controlar
"use strict";

const $ = id => document.getElementById(id);
const Media = window.ManagedMediaSource || window.MediaSource;
const TITLES = {
  connecting: "Conectando à câmera", offline: "Reconectando à câmera", noimage: "Conectada, mas sem imagem",
  error: "Não foi possível conectar à câmera", private: "Modo privacidade: o SeeYoo não está recebendo imagem",
};
const HAPPENING = { motion: "Movimento", sound: "Som alto", tamper: "Tapada ou virada", person: "Pessoa", animal: "Animal", vehicle: "Veículo" };

let cameras = [], open = null, live = null, sound = false, timer = 0, reached = true, heard = null;
const screen_ = new Screen($("stage"), $("video"), $("canvas"));

const sleep = ms => new Promise(done => setTimeout(done, ms));

function show(name) {
  for (const id of ["login", "list", "watch"]) $(id).hidden = id !== name;
}

// ---------------------------------------------------------------- entrar

$("peek").onclick = () => {
  const seen = $("password").type === "password";
  $("password").type = seen ? "text" : "password";
  $("peek").setAttribute("aria-pressed", seen);
};

$("form").onsubmit = async event => {
  event.preventDefault();
  const button = $("enter");
  button.disabled = true;
  $("error").textContent = "";
  try {
    const ask = await (await fetch("/api/pergunta")).json();
    const work = stretch($("password").value, fromHex(ask.salt), ask.rounds);
    let key;
    while (!(key = work.run(5000))) {
      button.textContent = `Conferindo… ${Math.round(work.part * 100)}%`;
      await sleep(0);
    }
    const answer = await fetch("/api/entrar", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nonce: ask.nonce, proof: prove(key, ask.nonce), keep: $("keep").checked }),
    });
    if (answer.ok) {
      $("password").value = "";
      await refresh();
    } else {
      const { error, wait } = await answer.json();
      $("error").textContent = wait ? `${error}. Espere ${wait < 90 ? wait + " s" : Math.round(wait / 60) + " min"}.` : error;
      $("password").select();
    }
  } catch {
    $("error").textContent = "O SeeYoo não respondeu. Ele está aberto no computador?";
  }
  button.disabled = false;
  button.textContent = "Entrar";
};

async function leave() {
  close();
  await fetch("/api/sair", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {});
  toLogin();
}
function toLogin() {
  close();
  clearTimeout(timer);
  cameras = [];
  $("tiles").textContent = "";
  show("login");
  $("password").focus();
}

// ---------------------------------------------------------------- câmeras

async function refresh() {
  clearTimeout(timer);
  try {
    const answer = await fetch("/api/cameras");
    if (answer.status === 401) return toLogin();
    cameras = (await answer.json()).cameras;
    reached = true;
  } catch { reached = false; }
  if (open) {
    const now = cameras.find(c => c.id === open.id);
    if (now) update(now);
    else if (reached) { close(); }
  }
  if (!open) {
    if (cameras.length === 1 && reached) watch(cameras[0]);
    else { paintTiles(); show("list"); }
  }
  if (!document.hidden) timer = setTimeout(refresh, open && (open.pilot || performance.now() < screen_.until) ? 600 : 2500);
}

const look = status => status === "live" ? "live" : status === "error" ? "bad" : status === "private" ? "none" : "";

function paintTiles() {
  const box = $("tiles");
  if (!cameras.length || !reached) {
    box.innerHTML = "";
    const text = document.createElement("p");
    text.className = "empty";
    text.textContent = reached ? "Nenhuma câmera cadastrada no SeeYoo." : "O SeeYoo não respondeu. Tentando de novo…";
    box.append(text);
    return;
  }
  for (const old of [...box.children]) if (!cameras.some(c => c.id === old.dataset.id)) old.remove();
  cameras.forEach((c, i) => {
    let tile = [...box.children].find(t => t.dataset.id === c.id);
    if (!tile) {
      tile = document.createElement("button");
      tile.className = "tile";
      tile.dataset.id = c.id;
      const image = document.createElement("img"), tag = document.createElement("span");
      image.alt = "";
      tag.className = "tag";
      tag.append(document.createElement("i"), document.createElement("b"));
      tile.append(image, tag);
      tile.onclick = () => watch(cameras.find(x => x.id === c.id));
    }
    if (box.children[i] !== tile) box.insertBefore(tile, box.children[i] || null);
    const image = tile.querySelector("img");
    if (c.status === "live") image.src = `/imagem/${c.id}?${Date.now()}`;
    else image.removeAttribute("src");
    tile.querySelector("i").className = "dot " + look(c.status);
    tile.querySelector("b").textContent = c.name + (c.happening ? " · " + (HAPPENING[c.happening] || "") : "");
  });
}

// ---------------------------------------------------------------- assistir

function watch(camera) {
  open = camera;
  sound = false;
  heard = camera.note ? camera.note[0] : null;
  screen_.setZoom(1);
  show("watch");
  paintBar();
  paintControls();
  if (camera.control) showTab("events");
  play();
}
// estado novo da câmera aberta, da consulta ou da resposta de um comando
function update(camera) {
  const was = open;
  open = camera;
  cameras = cameras.map(c => c.id === camera.id ? camera : c);
  if (camera.pilot) screen_.turning();
  screen_.steady = !!held || !!camera.pilot;
  if (was.pilot === "aiming" && camera.pilot !== "aiming") screen_.arrive();
  if (camera.note && heard !== null && camera.note[0] > heard) tell(camera.note[1].replace("em Vídeos", "no computador, em Vídeos"));
  heard = camera.note ? camera.note[0] : heard;
  paintBar();
  paintControls();
  if (camera.control && was.happening !== camera.happening && tab === "events" && !$("player").open) showTab("events");
  if (live && camera.status !== "live" && TITLES[camera.status]) say(TITLES[camera.status]);
}
function close() {
  release();
  setFull(false);
  if (live) live.stop();
  live = null;
  open = null;
}
function paintBar() {
  $("back").hidden = cameras.length < 2;
  $("dot").className = reached ? look(open.status) : "bad";
  $("name").textContent = open.name + (open.happening ? " · " + (HAPPENING[open.happening] || "") : "");
  $("sound").hidden = !open.sound || !Media;
  $("sound").setAttribute("aria-pressed", sound);
  $("sound").setAttribute("aria-label", sound ? "Desligar o som" : "Ligar o som");
  turn();
}
// com aviso na tela, a última imagem some: parada, ela pareceria ao vivo
function say(text) {
  $("notice").hidden = !text;
  $("video").style.visibility = $("canvas").style.visibility = $("still").style.visibility = text ? "hidden" : "";
  $("notice").querySelector(".wheel").hidden = !!open && (open.status === "private" || open.status === "error");
  $("notice").querySelector("p").textContent = text || "";
}

function turn() {
  if (open) screen_.look(open);
}
addEventListener("resize", turn);

function play() {
  if (live) live.stop();
  live = null;
  if (!open || document.hidden) return;
  live = new Live(open.id, sound);
  live.run();
}

class Live {
  constructor(id, withSound) {
    this.id = id;
    this.withSound = withSound;
    this.cancel = new AbortController();
    this.on = true;
  }

  stop() {
    this.on = false;
    this.cancel.abort();
    const video = $("video");
    if (video.src) URL.revokeObjectURL(video.src);
    video.removeAttribute("src");
    video.load();
    screen_.reset();
  }

  async run() {
    say("Abrindo a imagem");
    $("still").hidden = true;
    $("video").hidden = false;
    while (this.on) {
      let known = true;
      try { known = await this.watch(); } catch { /* caiu: tenta de novo */ }
      if (!this.on) return;
      if (!known) return this.pictures();
      say(!reached ? "O SeeYoo não respondeu. Tentando de novo" : TITLES[open.status] || "Abrindo a imagem");
      await sleep(1500);
    }
  }

  // false = este navegador não toca este vídeo
  async watch() {
    if (!Media) return false;
    const answer = await fetch(`/${this.withSound ? "aovivo-som" : "aovivo"}/${this.id}`, { signal: this.cancel.signal });
    if (answer.status === 401) { toLogin(); return true; }
    if (!answer.ok) return true;
    const type = answer.headers.get("Content-Type");
    if (!Media.isTypeSupported(type)) { answer.body.cancel(); return false; }
    const video = $("video"), source = new Media();
    video.disableRemotePlayback = true;
    if (video.src) URL.revokeObjectURL(video.src);
    video.src = URL.createObjectURL(source);
    await new Promise(done => source.addEventListener("sourceopen", done, { once: true }));
    const buffer = source.addSourceBuffer(type), reader = answer.body.getReader();
    const settle = () => buffer.updating ? new Promise(done => buffer.addEventListener("updateend", done, { once: true })) : null;
    video.muted = !this.withSound;
    // folga entre a imagem e o agora: começa curta e só cresce se o Wi-Fi engasgar
    let quiet = 0, slack = 0.35, played = false;
    const stuck = () => { if (played) slack = Math.min(1.2, slack + 0.15); };
    video.addEventListener("waiting", stuck);
    const guard = setInterval(() => { if (++quiet > 10) reader.cancel().catch(() => {}); }, 1000);
    try {
      while (this.on) {
        const { done, value } = await reader.read();
        if (done) break;
        quiet = 0;
        buffer.appendBuffer(value);
        await settle();
        const ranges = buffer.buffered;
        if (!ranges.length) continue;
        const end = ranges.end(ranges.length - 1), start = ranges.start(ranges.length - 1);
        // sempre perto do agora: o que atrasou é pulado
        const late = end - video.currentTime;
        if (video.currentTime < start || late > slack + 1.6) video.currentTime = Math.max(start, end - slack);
        video.playbackRate = late > slack + 0.35 ? 1.1 : 1;
        played = played || video.currentTime > start + 1;
        if (video.paused) this.begin(video);
        if (video.readyState > 2) say("");
        if (video.currentTime - ranges.start(0) > 30) { buffer.remove(0, video.currentTime - 10); await settle(); }
      }
    } finally {
      clearInterval(guard);
      video.removeEventListener("waiting", stuck);
      reader.cancel().catch(() => {});
    }
    return true;
  }

  // sem um toque da pessoa, o navegador recusa som: segue mudo
  begin(video) {
    if (this.starting) return;
    this.starting = true;
    video.play().catch(error => {
      if (error.name !== "NotAllowedError" || video.muted || !this.on) return;
      video.muted = true;
      sound = false;
      paintBar();
    }).finally(() => { this.starting = false; });
  }

  // sem vídeo neste navegador: fotos em sequência
  async pictures() {
    const still = $("still");
    $("video").hidden = true;
    $("sound").hidden = true;
    while (this.on) {
      const next = new Image();
      next.src = `/imagem/${this.id}?${Date.now()}`;
      try {
        await next.decode();
        if (!this.on) return;
        still.src = next.src;
        still.hidden = false;
        say("");
      } catch { say(TITLES[open && open.status] || "Abrindo a imagem"); await sleep(1500); }
      await sleep(400);
    }
  }
}

function toggleSound() {
  sound = !sound;
  paintBar();
  play();
}
function setFull(on) {
  const box = $("watch");
  box.classList.toggle("full", on);
  box.classList.remove("bare");
  $("full").setAttribute("aria-label", on ? "Sair da tela cheia" : "Tela cheia");
  if (on && box.requestFullscreen) box.requestFullscreen().catch(() => {});
  else if (!on && document.fullscreenElement) document.exitFullscreen().catch(() => {});
  turn();
}
const full = () => setFull(!$("watch").classList.contains("full"));
document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement) setFull(false); });
screen_.onTap = () => { if ($("watch").classList.contains("full")) $("watch").classList.toggle("bare"); };

// ---------------------------------------------------------------- controles

let line = Promise.resolve(), waiting = 0, held = "", beat = 0, telling = 0, tab = "events";

function tell(text) {
  clearTimeout(telling);
  $("toast").textContent = text;
  $("toast").hidden = false;
  telling = setTimeout(() => { $("toast").hidden = true; }, 4500);
}

// um pedido por vez, na ordem dos toques: "soltar" nunca chega antes de "mover"
function send(what, more = {}) {
  const camera = open && open.id;
  waiting++;
  const answer = line.then(async () => {
    try {
      const reply = await fetch("/api/comando", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ camera, what, ...more }),
      });
      if (reply.status === 401) { toLogin(); return false; }
      const data = await reply.json();
      if (!reply.ok) { tell(data.error); return false; }
      if (open && open.id === data.camera.id) update(data.camera);
      return true;
    } catch { tell("O SeeYoo não respondeu"); return false; } finally { waiting--; }
  });
  line = answer;
  return answer;
}

function press(way) {
  if (held === way || !open || !open.control || !open.canMove) return;
  release();
  held = way;
  document.querySelector(`[data-way=${way}]`)?.classList.add("held");
  screen_.steady = true;
  screen_.turning();
  send("mover", { way });
  beat = setInterval(() => { screen_.turning(); if (waiting < 2) send("mover", { way, again: true }); }, 600);
}
function release() {
  if (!held) return;
  document.querySelector(`[data-way=${held}]`)?.classList.remove("held");
  held = "";
  clearInterval(beat);
  screen_.steady = false;
  screen_.turning();
  if (open) send("soltar");
}
for (const button of document.querySelectorAll("[data-way]")) {
  button.addEventListener("pointerdown", event => { if (!event.button) { event.preventDefault(); button.setPointerCapture(event.pointerId); press(button.dataset.way); } });
  for (const end of ["pointerup", "pointercancel", "lostpointercapture"]) button.addEventListener(end, release);
  button.addEventListener("contextmenu", event => event.preventDefault());
  // teclado e leitor de tela: um toque, um passo
  button.addEventListener("click", event => { if (!event.detail) { press(button.dataset.way); setTimeout(release, 120); } });
}
const KEYS = { ArrowLeft: "LEFT", ArrowRight: "RIGHT", ArrowUp: "UP", ArrowDown: "DOWN" };
const typing = event => event.target.closest("input, select, textarea, video, dialog");
addEventListener("keydown", event => {
  if (!KEYS[event.key] || !open || !open.control || typing(event)) return;
  event.preventDefault();
  if (!event.repeat) press(KEYS[event.key]);
});
addEventListener("keyup", event => { if (KEYS[event.key]) release(); });
addEventListener("blur", release);

screen_.onZoom = () => { $("scale").textContent = screen_.zoom.toFixed(1).replace(".0", "").replace(".", ",") + "×"; };
screen_.canAim = () => !!open && open.control && open.canAim && open.status === "live";
screen_.onAim = async (x, y) => {
  screen_.turning();
  if (!await send("apontar", { x, y })) return screen_.arrive();
  clearTimeout(timer);
  timer = setTimeout(refresh, 500);
  // o piloto nem começou: a imagem volta ao lugar
  setTimeout(() => { if (!open || open.pilot !== "aiming") screen_.arrive(); }, 2500);
};

const GOING = { going: "Indo para ", searching: "Procurando ", aiming: "Virando a câmera", following: "Seguindo quem apareceu", returning: "Voltando para onde estava" };

function paintControls() {
  const c = open, on = !!(c && c.control);
  $("watch").classList.toggle("control", on);
  $("panel").hidden = !on;
  if (!on) return;
  const alive = c.status === "live";
  $("pad").hidden = !c.canMove;
  $("places").hidden = !c.canAim;
  $("going").hidden = !c.pilot;
  $("going").querySelector("span").textContent = (GOING[c.pilot] || "") + (c.pilot === "going" || c.pilot === "searching" ? c.goal : "");
  for (const arrow of document.querySelectorAll("[data-way]")) arrow.disabled = !alive;
  $("photo").disabled = !alive;
  $("record").disabled = !alive && !c.recording;
  $("record").classList.toggle("rec", c.recording);
  $("record").querySelector("span").textContent = c.recording ? "Parar" : "Gravar";
  $("bright").setAttribute("aria-pressed", c.brighten > 0);
  $("bright").querySelector("span").textContent = c.brighten ? `Clarear ${c.brighten}` : "Clarear";
  $("enhance").setAttribute("aria-pressed", c.enhance);
  $("private").setAttribute("aria-pressed", c.privacy);
  $("private").querySelector("span").textContent = c.privacy ? "Voltar" : "Privacidade";
  if (document.activeElement !== $("mode")) $("mode").value = c.recordMode;
  paintChips();
}

function paintChips() {
  const drawn = JSON.stringify([open.positions, open.position]), box = $("chips");
  if (box.dataset.drawn === drawn) return;
  box.dataset.drawn = drawn;
  box.textContent = "";
  const chip = (text, act, kind = "") => {
    const made = document.createElement("div"), button = document.createElement("button");
    made.className = "chip " + kind;
    button.textContent = text;
    button.onclick = act;
    made.append(button);
    box.append(made);
    return made;
  };
  for (const place of open.positions) {
    const more = document.createElement("button");
    more.textContent = "⋯";
    more.setAttribute("aria-label", `Mudar ${place.name}`);
    more.onclick = () => askPlace(place);
    chip(place.name, () => { screen_.turning(); send("ir", { position: place.id }).then(refresh); }, place.id === open.position ? "here" : "").append(more);
  }
  if (open.positions.length < 8) chip("Guardar esta", () => askPlace(null), "add");
}

function askPlace(place) {
  const box = $("ask");
  $("ask-title").textContent = place ? "Posição" : "Guardar para onde a câmera aponta";
  $("ask-name").value = place ? place.name : "";
  $("ask-name").placeholder = "Nome, como Porta ou Sofá";
  $("ask-save").textContent = place ? "Guardar nome" : "Guardar";
  for (const button of box.querySelectorAll("[value=again], [value=drop]")) button.hidden = !place;
  box.returnValue = "";
  box.onclose = () => {
    const name = $("ask-name").value.trim(), position = place && place.id;
    if (box.returnValue === "save") place ? send("nomear", { position, name }) : send("guardar", { name });
    else if (box.returnValue === "again") send("guardar", { position });
    else if (box.returnValue === "drop") send("apagar", { position });
  };
  box.showModal();
}

$("quiet").onclose = () => { if ($("quiet").returnValue) send("privacidade", { minutes: Number($("quiet").returnValue) }); };
$("mode").onchange = () => send("gravacao", { mode: $("mode").value });
$("day").onchange = () => showTab("parts", $("day").value);

function photo() {
  const link = document.createElement("a");
  link.href = `/foto/${open.id}`;
  link.download = "";
  link.click();
}

// ---------------------------------------------------------------- eventos e gravações

async function showTab(name, day = "") {
  tab = name;
  for (const button of document.querySelectorAll("[data-tab]")) button.setAttribute("aria-selected", button.dataset.tab === name);
  $("days").hidden = true;
  const rows = $("rows"), camera = open.id;
  let data = null;
  try {
    const answer = await fetch(name === "events" ? `/api/eventos/${camera}` : `/api/gravacoes/${camera}?dia=${day}`);
    if (answer.ok) data = await answer.json();
  } catch { /* o recado abaixo explica */ }
  if (!open || open.id !== camera || tab !== name) return;
  rows.textContent = "";
  const say = text => { const p = document.createElement("p"); p.textContent = text; rows.append(p); };
  if (!data) return say("O SeeYoo não respondeu. Toque de novo para tentar.");
  const row = (title, detail, act) => {
    const made = document.createElement("button"), text = document.createElement("span"), top = document.createElement("b"), small = document.createElement("small");
    made.className = "row";
    top.textContent = title;
    small.textContent = detail;
    text.append(top, small);
    made.append(text);
    made.onclick = act;
    made.disabled = !act;
    rows.append(made);
    return made;
  };
  if (name === "events") {
    if (!data.events.length) say("Nenhum evento. Ligue os avisos no computador, no sino da câmera.");
    for (const e of data.events) {
      const title = `${e.title}, ${e.day} às ${e.time}`;
      const act = e.part ? () => play_(`/gravacao/${e.part}#t=${e.at}`, title) : e.photo ? () => play_(`/evento/${e.id}`, title, true) : null;
      const made = row(e.title, `${e.day}, ${e.time}${e.length ? " · " + e.length : ""}${e.part ? " · com gravação" : ""}`, act);
      const image = document.createElement(e.photo ? "img" : "i");
      if (e.photo) { image.loading = "lazy"; image.alt = ""; image.src = `/evento/${e.id}`; } else image.className = "none-photo";
      made.prepend(image);
    }
    return;
  }
  if (!data.day) return say("Nenhuma gravação ainda. Escolha acima quando gravar.");
  const pick = $("day");
  pick.textContent = "";
  for (const d of [...data.days].reverse()) pick.add(new Option(d.split("-").reverse().join("/"), d, false, d === data.day));
  $("days").hidden = false;
  for (const p of [...data.parts].reverse())
    row(`${p.start} às ${p.end}`, p.seconds < 60 ? `${p.seconds} s` : `${Math.round(p.seconds / 60)} min`, () => play_(`/gravacao/${p.id}`, `${data.day.split("-").reverse().join("/")}, ${p.start}`)).classList.add("time");
}

async function play_(url, title, still = false) {
  const tape = $("tape"), shot = $("shot");
  tape.hidden = still;
  shot.hidden = !still;
  $("what").textContent = title;
  $("player").showModal();
  if (still) shot.src = url;
  else {
    // a gravação em andamento cresce: combina o tamanho de agora
    const [file, moment] = url.split("#");
    const size = await fetch(file, { headers: { Range: "bytes=0-0" } }).then(r => (r.headers.get("Content-Range") || "").split("/")[1]).catch(() => "");
    if (!$("player").open) return;
    tape.src = `${file}?ate=${size || ""}${moment ? "#" + moment : ""}`;
    tape.onerror = () => { if (tape.getAttribute("src")) $("what").textContent = "Este navegador não toca esta gravação. Abra no computador."; };
    tape.play().catch(() => {});
  }
}
$("player").onclose = () => { $("tape").pause(); $("tape").removeAttribute("src"); $("tape").load(); $("shot").removeAttribute("src"); };

const ACTS = {
  leave, sound: toggleSound, full, photo,
  back() { close(); paintTiles(); show("list"); },
  halt: () => send("parar"),
  record: () => send("gravar", { on: !open.recording }),
  bright: () => send("clarear", { level: (open.brighten + 1) % 4 }),
  enhance: () => send("realce", { on: !open.enhance }),
  rotate: () => send("girar", { rotation: (open.rotation + 270) % 360 }),
  private: () => open.privacy ? send("privacidade", { minutes: 0 }) : ($("quiet").returnValue = "", $("quiet").showModal()),
  shut: () => $("player").close(),
};
document.addEventListener("click", event => {
  const button = event.target.closest("button");
  if (!button) return;
  if (button.dataset.act) ACTS[button.dataset.act]();
  else if (button.dataset.tab) showTab(button.dataset.tab);
  else if (button.dataset.zoom) screen_.setZoom(screen_.zoom * button.dataset.zoom);
});
document.addEventListener("visibilitychange", () => {
  if ($("watch").hidden && $("list").hidden) return;
  if (document.hidden) { release(); clearTimeout(timer); if (live) live.stop(); live = null; }
  else { refresh(); if (open) play(); }
});

refresh();
