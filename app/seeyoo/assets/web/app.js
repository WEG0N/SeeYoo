// Página do SeeYoo: entrar, escolher a câmera e assistir
"use strict";

const $ = id => document.getElementById(id);
const Media = window.ManagedMediaSource || window.MediaSource;
const TITLES = {
  connecting: "Conectando à câmera", offline: "Reconectando à câmera", noimage: "Conectada, mas sem imagem",
  error: "Não foi possível conectar à câmera", private: "Modo privacidade: o SeeYoo não está recebendo imagem",
};
const HAPPENING = { motion: "Movimento", sound: "Som alto", tamper: "Tapada ou virada", person: "Pessoa", animal: "Animal", vehicle: "Veículo" };

let cameras = [], open = null, live = null, sound = false, timer = 0, reached = true;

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
    if (now) { open = now; paintBar(); }
    else if (reached) { close(); }
  }
  if (!open) {
    if (cameras.length === 1 && reached) watch(cameras[0]);
    else { paintTiles(); show("list"); }
  }
  if (!document.hidden) timer = setTimeout(refresh, 2500);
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
  show("watch");
  paintBar();
  play();
}
function close() {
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
  $("video").style.visibility = $("still").style.visibility = text ? "hidden" : "";
  $("notice").querySelector(".wheel").hidden = !!open && (open.status === "private" || open.status === "error");
  $("notice").querySelector("p").textContent = text || "";
}

// a câmera pode estar de lado ou de cabeça para baixo
function turn() {
  if (!open) return;
  const side = open.rotation % 180 !== 0, stage = $("stage"), video = $("video");
  video.style.width = (side ? stage.clientHeight : stage.clientWidth) + "px";
  video.style.height = (side ? stage.clientWidth : stage.clientHeight) + "px";
  video.style.transform = `translate(-50%, -50%) rotate(${open.rotation}deg)`;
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
    let quiet = 0;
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
        if (video.currentTime < start || late > 2.5) video.currentTime = Math.max(start, end - 0.7);
        video.playbackRate = late > 1.2 ? 1.1 : 1;
        if (video.paused) this.begin(video);
        if (video.readyState > 2) say("");
        if (video.currentTime - ranges.start(0) > 30) { buffer.remove(0, video.currentTime - 10); await settle(); }
      }
    } finally {
      clearInterval(guard);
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
function full() {
  const box = $("watch"), video = $("video");
  if (document.fullscreenElement) document.exitFullscreen();
  else if (box.requestFullscreen) box.requestFullscreen().catch(() => {});
  else if (video.webkitEnterFullscreen) video.webkitEnterFullscreen();
}

document.addEventListener("click", event => {
  const act = event.target.closest("[data-act]")?.dataset.act;
  if (act === "leave") leave();
  else if (act === "back") { close(); paintTiles(); show("list"); }
  else if (act === "sound") toggleSound();
  else if (act === "full") full();
});
$("stage").addEventListener("dblclick", full);
document.addEventListener("visibilitychange", () => {
  if ($("watch").hidden && $("list").hidden) return;
  if (document.hidden) { clearTimeout(timer); if (live) live.stop(); live = null; }
  else { refresh(); if (open) play(); }
});

refresh();
