// Prova que a senha é conhecida sem mandá-la pela rede.
// O navegador só oferece criptografia pronta em HTTPS, então o SHA-256 vem aqui.
// O mesmo cálculo está em web.py (proof), e os testes comparam os dois.
"use strict";

const ROUND = new Int32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);
const START = new Int32Array([
  0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);

const words = new Int32Array(64);

// Mistura 16 palavras de 32 bits no estado
function mix(state, block) {
  for (let i = 0; i < 16; i++) words[i] = block[i];
  for (let i = 16; i < 64; i++) {
    const x = words[i - 15], y = words[i - 2];
    const s0 = (x >>> 7 | x << 25) ^ (x >>> 18 | x << 14) ^ x >>> 3;
    const s1 = (y >>> 17 | y << 15) ^ (y >>> 19 | y << 13) ^ y >>> 10;
    words[i] = words[i - 16] + s0 + words[i - 7] + s1 | 0;
  }
  let a = state[0], b = state[1], c = state[2], d = state[3];
  let e = state[4], f = state[5], g = state[6], h = state[7];
  for (let i = 0; i < 64; i++) {
    const s1 = (e >>> 6 | e << 26) ^ (e >>> 11 | e << 21) ^ (e >>> 25 | e << 7);
    const t1 = h + s1 + (e & f ^ ~e & g) + ROUND[i] + words[i] | 0;
    const s0 = (a >>> 2 | a << 30) ^ (a >>> 13 | a << 19) ^ (a >>> 22 | a << 10);
    const t2 = s0 + (a & b ^ a & c ^ b & c) | 0;
    h = g; g = f; f = e; e = d + t1 | 0;
    d = c; c = b; b = a; a = t1 + t2 | 0;
  }
  state[0] += a; state[1] += b; state[2] += c; state[3] += d;
  state[4] += e; state[5] += f; state[6] += g; state[7] += h;
}

// Termina a conta: bytes que faltam, depois de `before` bytes já misturados
function finish(start, before, bytes) {
  const state = new Int32Array(start), block = new Int32Array(16);
  const total = (bytes.length + 9 + 63 >> 6) << 6;
  for (let i = 0; i < total; i++) {
    const byte = i < bytes.length ? bytes[i] : i === bytes.length ? 0x80 : 0;
    const at = i % 64;
    block[at >> 2] = block[at >> 2] << 8 | byte;
    if (i === total - 1) block[15] = (before + bytes.length) * 8;
    if (at === 63) mix(state, block);
  }
  return state;
}

function toBytes(state) {
  const out = [];
  for (let i = 0; i < 8; i++)
    out.push(state[i] >>> 24, state[i] >>> 16 & 255, state[i] >>> 8 & 255, state[i] & 255);
  return out;
}

function sha256(bytes) { return toBytes(finish(START, 0, bytes)); }

function keyed(key) {
  if (key.length > 64) key = sha256(key);
  const pad = value => {
    const state = new Int32Array(START), block = new Int32Array(16);
    for (let i = 0; i < 64; i++) block[i >> 2] = block[i >> 2] << 8 | ((key[i] || 0) ^ value);
    mix(state, block);
    return state;
  };
  return { inner: pad(0x36), outer: pad(0x5c) };
}

function hmac(key, bytes) {
  return toBytes(finish(key.outer, 64, toBytes(finish(key.inner, 64, bytes))));
}

function utf8(text) {
  return Array.from(unescape(encodeURIComponent(text)), c => c.charCodeAt(0));
}
function fromHex(text) { return (text.match(/../g) || []).map(h => parseInt(h, 16)); }
function toHex(bytes) { return bytes.map(b => (b + 256).toString(16).slice(1)).join(""); }

// PBKDF2-HMAC-SHA-256 com 32 bytes de saída, em partes para a tela não travar
function stretch(password, salt, rounds) {
  const key = keyed(utf8(password.normalize("NFKC")));
  const block = new Int32Array(16), state = new Int32Array(8), sum = new Int32Array(8);
  const first = hmac(key, salt.concat([0, 0, 0, 1]));
  for (let i = 0; i < 32; i++) block[i >> 2] = block[i >> 2] << 8 | first[i];
  block[8] = 0x80000000 | 0;
  block[15] = 96 * 8;
  for (let i = 0; i < 8; i++) sum[i] = block[i];
  let done = 1;
  return {
    get part() { return done / rounds; },
    // devolve o resultado, ou null se ainda falta
    run(many) {
      const end = Math.min(rounds, done + many);
      for (; done < end; done++) {
        state.set(key.inner); mix(state, block);
        for (let i = 0; i < 8; i++) block[i] = state[i];
        state.set(key.outer); mix(state, block);
        for (let i = 0; i < 8; i++) { block[i] = state[i]; sum[i] ^= state[i]; }
      }
      return done < rounds ? null : toBytes(sum);
    },
  };
}

function prove(stretched, nonce) {
  const key = hmac(keyed(stretched), utf8("Client Key"));
  const sign = hmac(keyed(sha256(key)), utf8(nonce));
  return toHex(key.map((b, i) => b ^ sign[i]));
}
