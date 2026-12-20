#!/usr/bin/env node
// MC Launcher (Node.js) - npm bağımlılığı yok. Node 18+ gerekir.
// Çalıştır: node launcher.js  ->  http://127.0.0.1:8765
const http = require('http');
const fs = require('fs');
const path = require('path');
const os = require('os');
const crypto = require('crypto');
const dgram = require('dgram');
const net = require('net');
const { spawn, spawnSync } = require('child_process');
const { StringDecoder } = require('string_decoder');
const zlib = require('zlib');

// exe olarak paketlenince (pkg) yollar exe'nin yanını göstersin
const ROOT = process.pkg ? path.dirname(process.execPath) : __dirname;
const MC = path.join(ROOT, 'minecraft');
const UI = path.join(ROOT, 'ui', 'index.html');
const SETTINGS_FILE = path.join(ROOT, 'settings.json');
const WEB_PORT = 8765;
const LAN_PORT = 45678;
const IS_ANDROID = !!process.env.ANDROID_ROOT; // Termux
const OS = process.platform === 'win32' ? 'windows' : 'linux';
const ADOPT = 'https://api.adoptium.net/v3/binary/latest/{v}/ga/{os}/x64/jdk/hotspot/normal/eclipse';

// config.json varsa orijinal launcher'ın adreslerini kullan
let CFG = {
  manifest: 'https://piston-meta.mojang.com/mc/game/version_manifest_v2.json',
  assets: 'https://resources.download.minecraft.net',
  paper: 'https://api.papermc.io/v2/projects/paper',
  java: {},
};
try {
  const c = JSON.parse(fs.readFileSync(path.join(ROOT, 'config.json'), 'utf8'));
  CFG.manifest = c.version_manifest || CFG.manifest;
  CFG.assets = c.assets_url || CFG.assets;
  CFG.paper = c.paper_api || CFG.paper;
  for (const [k, v] of Object.entries(c.java || {})) CFG.java[Number(k)] = v;
} catch (_) {}

// settings.json: orijinal launcher ile aynı anahtarlar
const SET = { accounts: [], selected: 0, ram: 2048, last_version: '', manual_server: '', auto_ver: '', auto_on: false };
const S = { busy: false, pct: 0, msg: 'Hazır', log: [], server: null, manifest: [] };
const LOGMAX = 400;

// ---------- yardımcılar ----------
function say(m) {
  S.log.push(m);
  if (S.log.length > LOGMAX) S.log.splice(0, S.log.length - LOGMAX);
}
function progress(pct, msg) {
  if (pct !== undefined && pct !== null) S.pct = pct;
  if (msg !== undefined && msg !== null) S.msg = msg;
}
function validName(n) { return /^[A-Za-z0-9_]{3,16}$/.test(n || ''); }
function loadSettings() {
  try {
    const j = JSON.parse(fs.readFileSync(SETTINGS_FILE, 'utf8'));
    for (const k of Object.keys(SET)) if (k in j) SET[k] = j[k];
  } catch (_) {}
}
function saveSettings() { fs.writeFileSync(SETTINGS_FILE, JSON.stringify(SET, null, 2)); }
function pipeLines(stream, prefix) {
  const dec = new StringDecoder('utf8');
  let buf = '';
  stream.on('data', (d) => {
    buf += dec.write(d);
    let i;
    while ((i = buf.indexOf('\n')) >= 0) {
      say(prefix + buf.slice(0, i).replace(/\r$/, ''));
      buf = buf.slice(i + 1);
    }
  });
}
function attachErrors(proc, label) {
  proc.on('error', (e) => say(`Hata (${label}): ${e.message}`));
}

// ---------- ağ ve indirme ----------
async function httpBytes(url) {
  const r = await fetch(url, { headers: { 'User-Agent': 'MCLauncher/2.0' } });
  if (!r.ok) throw new Error(`HTTP ${r.status}: ${url}`);
  return Buffer.from(await r.arrayBuffer());
}
async function httpJson(url) { return JSON.parse((await httpBytes(url)).toString('utf8')); }
function sha1Buf(b) { return crypto.createHash('sha1').update(b).digest('hex'); }
function sha1File(p) { return sha1Buf(fs.readFileSync(p)); }

async function download(url, dest, sha1) {
  if (fs.existsSync(dest) && (!sha1 || sha1File(dest) === sha1)) return;
  const data = await httpBytes(url);
  if (sha1 && sha1Buf(data) !== sha1) throw new Error('SHA1 uyuşmadı: ' + url);
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.writeFileSync(dest, data);
}

async function runParallel(tasks, base, span) {
  let done = 0, i = 0;
  const total = tasks.length;
  async function worker() {
    while (i < total) {
      const t = tasks[i++];
      await download(t.url, t.dest, t.sha1);
      done++;
      if (done % 25 === 0 || done === total) {
        progress(base + (span * done) / Math.max(total, 1), `İndiriliyor ${done}/${total}`);
      }
    }
  }
  await Promise.all(Array.from({ length: 8 }, worker));
}

// Zip açma: saf JS (zlib). Wine/Winlator'da tar.exe olmasa da çalışır.
function unzipPure(archive, dest) {
  const buf = fs.readFileSync(archive);
  let eocd = -1;
  for (let i = buf.length - 22; i >= Math.max(0, buf.length - 65557); i--) {
    if (buf.readUInt32LE(i) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error('Geçersiz zip: ' + path.basename(archive));
  const count = buf.readUInt16LE(eocd + 10);
  let p = buf.readUInt32LE(eocd + 16);
  const root = path.resolve(dest);
  for (let n = 0; n < count; n++) {
    if (buf.readUInt32LE(p) !== 0x02014b50) throw new Error('Zip merkez dizini bozuk');
    const method = buf.readUInt16LE(p + 10);
    const csize = buf.readUInt32LE(p + 20);
    const nameLen = buf.readUInt16LE(p + 28);
    const extraLen = buf.readUInt16LE(p + 30);
    const commLen = buf.readUInt16LE(p + 32);
    const localOff = buf.readUInt32LE(p + 42);
    const name = buf.toString('utf8', p + 46, p + 46 + nameLen);
    p += 46 + nameLen + extraLen + commLen;

    const target = path.resolve(root, name);
    if (target !== root && !target.startsWith(root + path.sep)) continue; // dışarı yazmayı engelle
    if (name.endsWith('/')) { fs.mkdirSync(target, { recursive: true }); continue; }

    const lnLen = buf.readUInt16LE(localOff + 26);
    const lxLen = buf.readUInt16LE(localOff + 28);
    const dataStart = localOff + 30 + lnLen + lxLen;
    const raw = buf.subarray(dataStart, dataStart + csize);
    let data;
    if (method === 0) data = raw;
    else if (method === 8) data = zlib.inflateRawSync(raw);
    else throw new Error('Desteklenmeyen zip yöntemi: ' + method);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, data);
  }
}

// Arşiv açma: zip -> saf JS; tar.gz -> tar (Linux/Termux)
function extract(archive, dest, isZip) {
  if (isZip) return unzipPure(archive, dest);
  const r = spawnSync('tar', ['-xzf', archive, '-C', dest]);
  if (r.error || r.status !== 0) throw new Error('Arşiv açılamadı: ' + path.basename(archive));
}

// ---------- Mojang kuralları ----------
function rulesOk(rules, feats = {}) {
  if (!rules || !rules.length) return true;
  let allowed = false;
  for (const r of rules) {
    if (r.os && r.os.name !== OS) continue;
    if (r.features && Object.entries(r.features).some(([k, v]) => !!feats[k] !== v)) continue;
    allowed = r.action === 'allow';
  }
  return allowed;
}
function expand(items, feats) {
  const out = [];
  for (const it of items) {
    if (typeof it === 'string') out.push(it);
    else if (rulesOk(it.rules, feats)) out.push(...[].concat(it.value));
  }
  return out;
}

// ---------- sürümler ----------
async function loadManifest(force = false) {
  const cache = path.join(MC, 'manifest.json');
  if (S.manifest.length && !force) return true;
  try {
    const txt = (await httpBytes(CFG.manifest)).toString('utf8');
    fs.mkdirSync(MC, { recursive: true });
    fs.writeFileSync(cache, txt);
    S.manifest = JSON.parse(txt).versions;
    return true;
  } catch (_) {
    if (!fs.existsSync(cache)) return false;
    S.manifest = JSON.parse(fs.readFileSync(cache, 'utf8')).versions;
    return true;
  }
}
function vdir(v) { return path.join(MC, 'versions', v); }
function isInstalled(v) {
  return fs.existsSync(path.join(vdir(v), `${v}.json`)) && fs.existsSync(path.join(vdir(v), `${v}.jar`));
}
function installedVersions() {
  const d = path.join(MC, 'versions');
  if (!fs.existsSync(d)) return [];
  return fs.readdirSync(d).filter((n) => fs.existsSync(path.join(d, n, `${n}.json`))).sort();
}
function requiredJava(v) {
  const j = JSON.parse(fs.readFileSync(path.join(vdir(v), `${v}.json`), 'utf8'));
  return j.javaVersion && j.javaVersion.majorVersion ? j.javaVersion.majorVersion : 8;
}

async function install(vid) {
  await loadManifest();
  const entry = S.manifest.find((v) => v.id === vid);
  if (!entry) throw new Error('Sürüm bulunamadı: ' + vid);
  progress(0, `${vid} hazırlanıyor`);
  say(`[indir] ${vid}`);
  const vj = JSON.parse((await httpBytes(entry.url)).toString('utf8'));

  const dir = vdir(vid);
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, `${vid}.json`), JSON.stringify(vj));
  await ensureJava(vj.javaVersion ? vj.javaVersion.majorVersion : 8);

  const client = vj.downloads.client;
  progress(3, "Oyun jar'ı indiriliyor");
  await download(client.url, path.join(dir, `${vid}.jar`), client.sha1);

  const tasks = [], natives = [];
  for (const lib of vj.libraries) {
    if (!rulesOk(lib.rules)) continue;
    const d = lib.downloads || {};
    if (d.artifact) {
      tasks.push({ url: d.artifact.url, dest: path.join(MC, 'libraries', d.artifact.path), sha1: d.artifact.sha1 });
    }
    const key = lib.natives && lib.natives[OS];
    if (key) {
      const c = d.classifiers && d.classifiers[key.replace('${arch}', '64')];
      if (c) {
        const dest = path.join(MC, 'libraries', c.path);
        tasks.push({ url: c.url, dest, sha1: c.sha1 });
        natives.push(dest);
      }
    }
  }
  progress(5, 'Kütüphaneler indiriliyor');
  await runParallel(tasks, 5, 35);

  const nd = path.join(dir, 'natives');
  fs.mkdirSync(nd, { recursive: true });
  for (const jar of natives) extract(jar, nd, true);
  fs.rmSync(path.join(nd, 'META-INF'), { recursive: true, force: true });

  const ai = vj.assetIndex;
  const idx = path.join(MC, 'assets', 'indexes', `${ai.id}.json`);
  await download(ai.url, idx, ai.sha1);
  const objs = Object.values(JSON.parse(fs.readFileSync(idx, 'utf8')).objects);
  const atasks = objs.map((o) => ({
    url: `${CFG.assets}/${o.hash.slice(0, 2)}/${o.hash}`,
    dest: path.join(MC, 'assets', 'objects', o.hash.slice(0, 2), o.hash),
    sha1: o.hash,
  }));
  progress(40, 'Assetler indiriliyor');
  await runParallel(atasks, 40, 60);

  progress(100, 'Kurulum tamam');
  say(`[indir] ${vid} tamam`);
}

async function refreshTask() {
  const ok = await loadManifest(true);
  say(ok ? 'Sürüm listesi güncellendi.' : 'Liste alınamadı (internet yok), önbellek kullanılıyor.');
}

// ---------- Java ----------
function listJavas() {
  const b = path.join(MC, 'java');
  if (!fs.existsSync(b)) return [];
  return fs.readdirSync(b).filter((n) => /^jdk\d+$/.test(n)).map((n) => Number(n.slice(3))).sort((a, b) => a - b);
}
function findJavaIn(dir) {
  if (!fs.existsSync(dir)) return '';
  const exe = OS === 'windows' ? 'java.exe' : 'java';
  const stack = [dir];
  while (stack.length) {
    const d = stack.pop();
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) stack.push(p);
      else if (e.name === exe && path.basename(d) === 'bin') {
        try { fs.chmodSync(p, 0o755); } catch (_) {}
        return p;
      }
    }
  }
  return '';
}
function findJava(major) {
  const f = findJavaIn(path.join(MC, 'java', `jdk${major}`));
  if (f) return f;
  if (IS_ANDROID) {
    const r = spawnSync('which', ['java']);
    return r.status === 0 ? r.stdout.toString().trim() : '';
  }
  return '';
}
async function ensureJava(major) {
  const found = findJava(major);
  if (found) return found;
  if (IS_ANDROID) throw new Error('Java yok. Termux: pkg install openjdk-17');
  progress(null, `Java ${major} indiriliyor`);
  say(`[java] Java ${major} indiriliyor`);
  const isZip = OS === 'windows';
  const url = (isZip && CFG.java[major]) || ADOPT.replace('{v}', major).replace('{os}', OS);
  const base = path.join(MC, 'java', `jdk${major}`);
  fs.mkdirSync(base, { recursive: true });
  const arc = path.join(MC, 'java', `jdk${major}.${isZip ? 'zip' : 'tar.gz'}`);
  fs.mkdirSync(path.dirname(arc), { recursive: true });
  fs.writeFileSync(arc, await httpBytes(url));
  extract(arc, base, isZip);
  fs.unlinkSync(arc);
  const f = findJava(major);
  if (!f) throw new Error('Java kurulamadı');
  say(`[java] Java ${major} hazır`);
  return f;
}
async function javaTask(major) { await ensureJava(major); }

// ---------- oyunu başlatma ----------
function offlineUuid(nick) {
  const b = crypto.createHash('md5').update(`OfflinePlayer:${nick}`).digest();
  b[6] = (b[6] & 0x0f) | 0x30;
  b[8] = (b[8] & 0x3f) | 0x80;
  return b.toString('hex');
}

function launch(javaPath, vid, nick, ram, addr) {
  const dir = vdir(vid);
  const vj = JSON.parse(fs.readFileSync(path.join(dir, `${vid}.json`), 'utf8'));
  const feats = { has_quick_plays_support: !!addr, is_quick_play_multiplayer: !!addr };
  const cpList = vj.libraries
    .filter((l) => rulesOk(l.rules, feats) && l.downloads && l.downloads.artifact)
    .map((l) => path.join(MC, 'libraries', l.downloads.artifact.path));
  cpList.push(path.join(dir, `${vid}.jar`));
  const cp = cpList.join(path.delimiter);

  const V = {
    auth_player_name: nick, version_name: vid, game_directory: MC,
    assets_root: path.join(MC, 'assets'), assets_index_name: vj.assetIndex.id,
    auth_uuid: offlineUuid(nick), auth_access_token: '0', auth_session: '0', auth_xuid: '0',
    clientid: '0', user_type: 'legacy', version_type: vj.type || 'release',
    natives_directory: path.join(dir, 'natives'), launcher_name: 'MCLauncher', launcher_version: '2.0',
    classpath: cp, user_properties: '{}', resolution_width: '854', resolution_height: '480',
    quickPlayMultiplayer: addr,
  };
  const sub = (s) => s.replace(/\$\{(\w+)\}/g, (m, k) => (k in V ? V[k] : m));

  let jvm, game;
  if (vj.arguments) {
    jvm = expand(vj.arguments.jvm || [], feats).map(sub);
    game = expand(vj.arguments.game || [], feats).map(sub);
  } else {
    jvm = [`-Djava.library.path=${V.natives_directory}`, '-cp', cp];
    game = (vj.minecraftArguments || '').split(/\s+/).filter(Boolean).map(sub);
  }
  if (addr && !game.some((x) => x.includes('quickPlay'))) {
    const [h, p = '25565'] = addr.split(':');
    game.push('--server', h, '--port', p);
  }

  const args = [`-Xmx${Math.floor(ram)}M`, ...jvm, vj.mainClass, ...game];
  say(`Oyun başlatılıyor: ${vid} | ${nick}${addr ? ' | ' + addr : ''}`);
  const p = spawn(javaPath, args, { cwd: MC });
  attachErrors(p, 'oyun');
  pipeLines(p.stdout, '[oyun] ');
  pipeLines(p.stderr, '[oyun] ');
  p.on('exit', (code) => say(`[oyun] çıkış kodu ${code}`));
  say('Oyun başlatıldı, pencere birkaç saniye içinde açılır.');
}

async function doPlay(acc, v, mode, ip) {
  if (!validName(acc)) return say("Hesap adı 3-16 karakter (harf, rakam, _) olmalı. Yaz ve Ekle'ye bas.");
  if (!v) return say('Sürüm yaz ya da seç.');
  if (!isInstalled(v)) {
    say(`${v} dosyaları eksik, indiriliyor...`);
    await install(v);
  }
  const java = await ensureJava(requiredJava(v));

  let addr = '';
  if (mode === 'net') {
    addr = lan.hostAddr();
    if (!addr) return say("Ağda sunucu bulunamadı. 'IP' seçeneğiyle elle gir.");
  } else if (mode === 'ip') {
    if (!ip) return say('IP:port yaz.');
    addr = ip;
    SET.manual_server = ip;
    saveSettings();
  }
  if (addr && !(await tcpCheck(addr))) {
    say(`${addr} şu an cevap vermiyor.`);
    const alt = SET.manual_server;
    if (alt && alt !== addr && (await tcpCheck(alt))) {
      say('Yedek adres kullanılıyor: ' + alt);
      addr = alt;
    }
  }
  launch(java, v, acc, SET.ram, addr);
}

function tcpCheck(addr, timeout = 2500) {
  return new Promise((resolve) => {
    const [host, port = '25565'] = addr.split(':');
    const s = net.connect({ host, port: Number(port) });
    const done = (ok) => { s.destroy(); resolve(ok); };
    s.setTimeout(timeout, () => done(false));
    s.once('connect', () => done(true));
    s.once('error', () => done(false));
  });
}

// ---------- sunucu (Paper) ----------
function eulaNeeded(v) { return !fs.existsSync(path.join(ROOT, 'servers', v, 'eula.txt')); }
function guessJava(ver) {
  const p = ver.split('.');
  if (p[0] !== '1') return 25;
  const m = Number(p[1] || 0), pt = Number(p[2] || 0);
  if (m > 20 || (m === 20 && pt >= 5)) return 21;
  if (m >= 17) return 17;
  return 8;
}

async function startPaper(ver, ram) {
  const d = path.join(ROOT, 'servers', ver);
  fs.mkdirSync(d, { recursive: true });
  const jar = path.join(d, 'paper.jar');
  if (!fs.existsSync(jar)) {
    const builds = (await httpJson(`${CFG.paper}/versions/${ver}/builds`)).builds || [];
    if (!builds.length) throw new Error('Bu sürüm için Paper yok.');
    const last = builds[builds.length - 1];
    const app = last.downloads.application;
    const url = `${CFG.paper}/versions/${ver}/builds/${last.build}/downloads/${app.name}`;
    say('Paper indiriliyor...');
    const data = await httpBytes(url);
    if (app.sha256 && crypto.createHash('sha256').update(data).digest('hex') !== app.sha256) {
      throw new Error('Paper hash uyuşmadı, indirme iptal edildi.');
    }
    fs.writeFileSync(jar, data);
  }
  const props = path.join(d, 'server.properties');
  if (!fs.existsSync(props)) {
    fs.writeFileSync(props, 'online-mode=false\nenforce-secure-profile=false\nserver-port=25565\nmotd=MC Launcher\n');
  }
  fs.writeFileSync(path.join(d, 'eula.txt'), 'eula=true\n');

  const major = fs.existsSync(path.join(vdir(ver), `${ver}.json`)) ? requiredJava(ver) : guessJava(ver);
  const java = await ensureJava(major);
  const p = spawn(java, [`-Xmx${Math.floor(ram)}M`, '-jar', 'paper.jar', 'nogui'], { cwd: d });
  attachErrors(p, 'sunucu');
  pipeLines(p.stdout, '[sunucu] ');
  pipeLines(p.stderr, '[sunucu] ');
  return p;
}

async function beginServer(ver) {
  if (S.server) return say('Sunucu zaten çalışıyor.');
  const p = await startPaper(ver, SET.ram);
  S.server = p;
  S.server_ver = ver;
  p.on('exit', () => {
    if (S.server === p) {
      S.server = null;
      lan.clearHost();
      say('Sunucu kapandı.');
    }
  });
  lan.setHost(`${lan.ip}:25565`, ver);
  say(`Sunucu başlatıldı: ${lan.ip}:25565`);
}

function stopServer() {
  const p = S.server;
  if (!p) return say('Sunucu zaten kapalı.');
  try { p.stdin.write('stop\n'); } catch (_) {}
  const t = setTimeout(() => { try { p.kill(); } catch (_) {} }, 20000);
  p.once('exit', () => clearTimeout(t));
}

// ---------- LAN (UDP 45678) ----------
function ipNum(ip) { return ip.split('.').reduce((a, x) => a * 256 + Number(x), 0); }
function localIp() {
  for (const list of Object.values(os.networkInterfaces())) {
    for (const i of list || []) {
      if ((i.family === 'IPv4' || i.family === 4) && !i.internal) return i.address;
    }
  }
  return '127.0.0.1';
}
function computeScore() {
  return Math.floor(os.freemem() / (1024 * 1024 * 16)) + os.cpus().length * 40;
}

const lan = {
  name: 'PC', ip: '127.0.0.1', score: 0, peers: new Map(), mode: 'client', addr: '', ver: '',
  start(name) {
    this.name = name.replace(/\|/g, '_');
    this.ip = localIp();
    this.score = computeScore();

    const tx = dgram.createSocket('udp4');
    tx.on('error', () => {});
    tx.bind(() => {
      tx.setBroadcast(true);
      setInterval(() => {
        const msg = Buffer.from(`MCL1|${this.name}|${this.score}|${this.mode}|${this.addr}|${this.ver}`);
        tx.send(msg, 0, msg.length, LAN_PORT, '255.255.255.255', () => {});
      }, 2000);
    });

    const rx = dgram.createSocket({ type: 'udp4', reuseAddr: true });
    rx.on('error', () => {});
    rx.on('message', (buf, rinfo) => {
      if (rinfo.address === this.ip) return;
      const f = buf.toString('utf8').split('|');
      if (f.length < 6 || f[0] !== 'MCL1') return;
      this.peers.set(rinfo.address, {
        ip: rinfo.address, name: f[1], score: Number(f[2]) || 0,
        mode: f[3], addr: f[4], ver: f[5], last: Date.now(),
      });
    });
    rx.bind(LAN_PORT);
  },
  setHost(addr, ver) { this.mode = 'host'; this.addr = addr; this.ver = ver; },
  clearHost() { this.mode = 'client'; this.addr = ''; this.ver = ''; },
  peerList() {
    const now = Date.now();
    for (const [k, p] of this.peers) if (now - p.last > 6000) this.peers.delete(k);
    return [...this.peers.values()];
  },
  leader() {
    let best = this.ip, bs = this.score;
    for (const p of this.peerList()) {
      if (p.score > bs || (p.score === bs && ipNum(p.ip) < ipNum(best))) { best = p.ip; bs = p.score; }
    }
    return best;
  },
  hostAddr() {
    if (this.mode === 'host') return this.addr;
    const h = this.peerList().find((p) => p.mode === 'host' && p.addr);
    return h ? h.addr : '';
  },
};

// Sunucu düşerse ve bu PC lider ise devral
let missing = 0;
setInterval(() => {
  if (!SET.auto_on || !SET.auto_ver || S.server || S.busy) { missing = 0; return; }
  if (lan.hostAddr()) { missing = 0; return; }
  missing++;
  if (missing >= 3 && lan.leader() === lan.ip) {
    missing = 0;
    if (eulaNeeded(SET.auto_ver)) {
      say('[otomatik] EULA kabul edilmemiş. Sunucuyu bir kez elle başlat.');
      return;
    }
    say('[otomatik] Ağda sunucu yok, bu PC lider seçildi, sunucu açılıyor...');
    beginServer(SET.auto_ver).catch((e) => say('Hata: ' + e.message));
  }
}, 3000);

// ---------- görev yöneticisi ----------
function task(fn, ...args) {
  if (S.busy) return { ok: false, msg: 'Başka bir işlem sürüyor, bekle.' };
  S.busy = true;
  S.pct = 0;
  (async () => {
    try {
      await fn(...args);
    } catch (e) {
      say('Hata: ' + e.message);
      progress(undefined, 'Hata: ' + e.message);
    } finally {
      S.busy = false;
    }
  })();
  return { ok: true, msg: 'Başladı' };
}

function addAccount(n) {
  if (!SET.accounts.includes(n)) SET.accounts.push(n);
  SET.selected = SET.accounts.indexOf(n);
}

function handle(b) {
  const a = b.do;
  if (a === 'acc_add') {
    const n = (b.name || '').trim();
    if (!validName(n)) return { ok: false, msg: 'Kullanıcı adı 3-16 karakter olmalı (harf, rakam, _).' };
    addAccount(n);
    saveSettings();
    say('Hesap eklendi: ' + n);
    return { ok: true };
  }
  if (a === 'acc_del') {
    const n = (b.name || '').trim();
    SET.accounts = SET.accounts.filter((x) => x !== n);
    SET.selected = 0;
    saveSettings();
    return { ok: true };
  }
  if (a === 'install') {
    const v = (b.ver || '').trim();
    if (!v) return { ok: false, msg: 'Sürüm yaz ya da seç.' };
    SET.last_version = v;
    saveSettings();
    return task(install, v);
  }
  if (a === 'refresh') return task(refreshTask);
  if (a === 'java_install') return task(javaTask, Number(b.major || 21));
  if (a === 'play') {
    const acc = (b.acc || '').trim();
    const v = (b.ver || '').trim();
    const ram = Number(b.ram) || SET.ram;
    if (ram >= 512) SET.ram = ram;
    SET.last_version = v;
    if (validName(acc)) addAccount(acc);
    saveSettings();
    return task(doPlay, acc, v, b.mode || 'solo', (b.ip || '').trim());
  }
  if (a === 'srv_start') {
    const v = (b.ver || '').trim();
    if (!v) return { ok: false, msg: 'Sunucu sürümünü yaz (örn 1.21.1).' };
    if (eulaNeeded(v) && !b.eula) return { ok: false, need_eula: true, msg: 'EULA onayı gerekli.' };
    return task(beginServer, v);
  }
  if (a === 'srv_stop') {
    stopServer();
    return { ok: true };
  }
  if (a === 'auto') {
    const on = !!b.on;
    const v = (b.ver || '').trim();
    if (on && !v) return { ok: false, msg: 'Önce sunucu sürümünü yaz.' };
    SET.auto_on = on;
    if (on) {
      SET.auto_ver = v;
      say('Otomatik devralma açık. Dünya verisi her PC\'de ayrı kalır (servers klasörü).');
    }
    saveSettings();
    return { ok: true };
  }
  return { ok: false, msg: 'Bilinmeyen işlem' };
}

function stateJson() {
  const alive = !!S.server;
  const man = S.manifest.filter((v) => v.type === 'release').map((v) => v.id);
  const installed = installedVersions();
  return {
    settings: { ...SET },
    installed,
    available: man.filter((v) => !installed.includes(v)).slice(0, 40),
    javas: listJavas(),
    busy: S.busy, pct: S.pct, msg: S.msg, log: [...S.log],
    net: {
      ip: lan.ip, score: lan.score, leader: lan.leader(),
      server_on: alive, server_addr: alive ? `${lan.ip}:25565` : '',
    },
    peers: lan.peerList().map((p) => ({ ip: p.ip, name: p.name, score: p.score, mode: p.mode, addr: p.addr })),
  };
}

// ---------- web sunucusu ----------
function send(res, code, body, type = 'application/json; charset=utf-8') {
  const data = typeof body === 'string' || Buffer.isBuffer(body) ? body : JSON.stringify(body);
  res.writeHead(code, { 'Content-Type': type, 'Content-Length': Buffer.byteLength(data) });
  res.end(data);
}

const httpServer = http.createServer((req, res) => {
  if (req.method === 'GET' && (req.url === '/' || req.url === '/index.html')) {
    return send(res, 200, fs.readFileSync(UI), 'text/html; charset=utf-8');
  }
  if (req.method === 'GET' && req.url === '/api/state') return send(res, 200, stateJson());
  if (req.method === 'POST' && req.url === '/api/do') {
    let raw = '';
    req.on('data', (d) => { raw += d; });
    req.on('end', () => {
      let b = {};
      try { b = JSON.parse(raw || '{}'); } catch (_) {}
      send(res, 200, handle(b));
    });
    return;
  }
  send(res, 404, 'Not found', 'text/plain; charset=utf-8');
});

process.on('unhandledRejection', (e) => say('Hata: ' + (e && e.message ? e.message : e)));

// ---------- başlat ----------
loadSettings();
fs.mkdirSync(MC, { recursive: true });
const first = SET.accounts.length ? SET.accounts[Math.min(SET.selected, SET.accounts.length - 1)] : 'PC';
lan.start(first);
loadManifest().catch(() => {});
say("Hazır. Hesap adını yaz, Ekle'ye bas, sürümü seç ve OYNA'ya tıkla.");

const url = `http://127.0.0.1:${WEB_PORT}`;

function openBrowser() {
  if (process.platform === 'win32') {
    spawn('cmd', ['/c', 'start', '', url], { detached: true, stdio: 'ignore' }).unref();
  }
}
// Hata durumunda pencere hemen kapanmasın, kullanıcı mesajı okuyabilsin
function pauseAndExit(code) {
  console.log('\nKapatmak için Enter tuşuna bas...');
  process.stdin.resume();
  process.stdin.once('data', () => process.exit(code));
}

process.on('uncaughtException', (e) => {
  console.log('BEKLENMEYEN HATA: ' + (e.stack || e.message));
  pauseAndExit(1);
});

httpServer.on('error', (e) => {
  if (e.code === 'EADDRINUSE') {
    console.log(`Launcher zaten açık: ${url}`);
    openBrowser();
    return pauseAndExit(0);
  }
  console.log('HATA: ' + e.message);
  pauseAndExit(1);
});

console.log(`Klasör: ${ROOT}`);
httpServer.listen(WEB_PORT, '127.0.0.1', () => {
  console.log(`MC Launcher çalışıyor: ${url}`);
  console.log('Bu pencere açık kalmalı, launcher bu pencerede çalışır.');
  openBrowser();
});
