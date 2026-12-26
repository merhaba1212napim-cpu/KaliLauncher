"use strict";
// ---------- Tarayıcı modu köprüsü: pywebview yoksa aynı API'yi yerel sunucuya HTTP ile çağırır ----------
(function () {
  if (window.pywebview) return;
  const q = new URLSearchParams(location.search);
  const tok = q.get("t") || sessionStorage.getItem("mclt") || "";
  sessionStorage.setItem("mclt", tok);
  if (q.get("t")) history.replaceState(null, "", location.pathname);       // anahtarı adres çubuğundan sil
  const H = { "Content-Type": "application/json", "X-MCL-Token": tok };
  const call = (name, args) => fetch("/api/" + name, { method: "POST", headers: H, body: JSON.stringify({ args }) })
    .then(r => r.json()).then(j => { if (j.error) throw new Error(j.error); return j.result; });
  window.pywebview = { api: new Proxy({}, { get: (_, k) => (...a) => call(k, a) }) };
  let next = 0;
  setInterval(async () => {
    try {
      const r = await fetch("/events?after=" + next, { headers: H }); const j = await r.json();
      next = j.next; (j.events || []).forEach(e => window.onEvent && window.onEvent(e));
    } catch (e) { /* sunucu kapanmış olabilir */ }
  }, 600);
  window.__webMode = true;
  window.addEventListener("DOMContentLoaded", () => setTimeout(() => window.dispatchEvent(new Event("pywebviewready")), 0));
})();

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const sleep = ms => new Promise(r => setTimeout(r, ms));

let api = null, S = {}, mode = "solo", busy = false, versions = [], pins = [], filter = "all", gameRunning = false;


// ---------- python -> js ----------
window.onEvent = e => {
  switch (e.ev) {
    case "log": addLog(e.text, e.kind); break;
    case "progress": setProgress(e.pct, e.text); break;
    case "busy": setBusy(e.on); break;
    case "toast": toast(e.text, e.kind); break;
    case "refresh": refreshAll(); break;
    case "conn": renderConn(e.conn); break;
    case "game": setGame(e.running, e.version); break;
    case "crash": $("#docBadge").textContent = "!"; $("#docBadge").classList.add("show"); toast("Oyun çöktü. Doktor sayfası nedenini söyleyebilir.", "warn"); break;
  }
};

// ---------- küçük araçlar ----------
function toast(text, kind = "info") {
  const t = document.createElement("div");
  t.className = "toast " + kind; t.textContent = text;
  $("#toasts").appendChild(t);
  setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 450); }, 4200);
}
function addLog(text, kind = "info") {
  const box = $("#logBox"), d = document.createElement("div");
  d.className = kind; d.textContent = text; box.appendChild(d);
  while (box.children.length > 300) box.firstChild.remove();
  box.scrollTop = box.scrollHeight;
}
function setProgress(p, text) {
  const bar = $("#pbar"), fill = $("#pfill");
  if (!text && p === 0) { bar.classList.remove("show"); fill.classList.remove("indet"); fill.style.width = "0"; return; }
  bar.classList.add("show");
  fill.classList.toggle("indet", p === 0 && !!text);
  if (p > 0) fill.style.width = (p * 100).toFixed(1) + "%";
  $("#ptext").textContent = text ? `${text}${p > 0 && p < 1 ? "  " + Math.round(p * 100) + "%" : ""}` : "";
}
function setBusy(on) {
  busy = on;
  $$("#btnPlay,#btnSrvStart,#btnVerRefresh,#btnBackup").forEach(b => b.disabled = on);
  $$("[data-install],[data-java],[data-fabric]").forEach(b => b.disabled = on);
  $("#playSub").textContent = on ? "İşlem sürüyor…" : (gameRunning ? "Oyun açık" : "Başlatmak için tıkla");
  if (on) setProgress(0, "Hazırlanıyor…");
}
function confirmBox(title, text, yes = "Kabul ediyorum", no = "Vazgeç") {
  return new Promise(res => {
    $("#mTitle").textContent = title; $("#mText").textContent = text;
    $("#mYes").textContent = yes; $("#mNo").textContent = no;
    const m = $("#modal"); m.classList.add("open");
    const done = v => { m.classList.remove("open"); $("#mYes").onclick = $("#mNo").onclick = null; res(v); };
    $("#mYes").onclick = () => done(true); $("#mNo").onclick = () => done(false);
  });
}
async function askEula() {
  if (S.eula) return true;
  const ok = await confirmBox("Mojang EULA", "Sunucu için Minecraft EULA'sını (aka.ms/MinecraftEULA) okuyup kabul etmen gerekir.", "Okudum, kabul ediyorum");
  if (ok) { await api.accept_eula(); S.eula = true; }
  return ok;
}
const fmtDur = s => s >= 3600 ? (s / 3600).toFixed(1) + " sa" : Math.round(s / 60) + " dk";
const ago = ts => { const d = Date.now() / 1000 - ts; return d < 90 ? "az önce" : d < 3600 ? Math.round(d / 60) + " dk önce" : d < 86400 ? Math.round(d / 3600) + " sa önce" : Math.round(d / 86400) + " gün önce"; };

// ---------- gezinme ----------
function go(name) {
  $$("nav button").forEach(b => b.classList.toggle("active", b.dataset.go === name));
  $$(".page").forEach(p => p.classList.toggle("active", p.id === "page-" + name));
  if (name === "versions") loadVersions(false);
  if (name === "java") loadJava();
  if (name === "net") loadNet();
  if (name === "settings") loadDisk();
  if (name === "security") loadSecurity();
  if (name === "doctor") { $("#docBadge").classList.remove("show"); runScan(); }
}
$("#nav").addEventListener("click", e => { const b = e.target.closest("button[data-go]"); if (b) go(b.dataset.go); });
const curPage = () => ($(".page.active")?.id || "").replace("page-", "");

// ---------- segment ----------
function setMode(m) {
  mode = m;
  const btns = $$("#seg button");
  btns.forEach(b => b.classList.toggle("on", b.dataset.mode === m));
  $("#ipRow").classList.toggle("open", m === "ip");
  $("#netRow").classList.toggle("open", m === "net");
}
$("#seg").addEventListener("click", e => { const b = e.target.closest("button[data-mode]"); if (b) setMode(b.dataset.mode); });


// ---------- veri yükleme ----------
async function refreshState() {
  S = await api.get_state();
  pins = S.pins || [];
  const sel = $("#selAccount");
  sel.innerHTML = S.accounts.length ? S.accounts.map(a => `<option ${a === S.account ? "selected" : ""}>${esc(a)}</option>`).join("") : `<option value="">(hesap yok)</option>`;
  $("#profName").textContent = S.account || "-";
  $("#avatar").textContent = (S.account || "?")[0].toUpperCase();
  if (!$("#inpVersion").value) { $("#inpVersion").value = S.last_version || ""; checkVersion(); }
  if (!$("#inpIp").value) $("#inpIp").value = S.manual_server || "";
  if (!$("#inpSrvVer").value) $("#inpSrvVer").value = S.auto_ver || S.last_version || "";
  $("#swAuto").checked = S.auto_on;
  const r = $("#rngRam"); r.max = Math.max(1024, Math.floor(S.total_ram * 0.75 / 256) * 256); r.value = S.ram;
  $("#ramVal").textContent = S.ram + " MB";
  $("#ramHint").textContent = `Bu PC'de ${Math.round(S.total_ram / 1024)} GB RAM var. Önerilen: ${S.rec_ram} MB.` + (S.ram > S.total_ram * 0.6 ? " ⚠ Çok yüksek, sistem yavaşlayabilir." : "");
  $("#rootPath").textContent = S.root; $("#platInfo").textContent = "Sistem: " + (S.platform || "?") + (window.__webMode ? " · tarayıcı modu" : "");
  $("#swSoft").checked = S.soft_gl; $("#swSoft").disabled = !S.mesa;
  $("#softHint").textContent = S.mesa ? "Oyun açılmıyor ya da 'OpenGL' hatası veriyorsa aç. FPS düşer." : "Bu sürümde Mesa gömülü değil (mesa klasörü yok).";
  renderAccounts(); renderStats(); renderConn(S.conn);
  setGame(S.game.running, S.game.version);
}
function renderStats() {
  const st = S.stats || { launches: 0, seconds: 0, last: {} };
  const l = st.last || {};
  $("#stats3").innerHTML = `
    <div class="mini glass"><small>Oynama sayısı</small><b data-k="l">0</b></div>
    <div class="mini glass"><small>Toplam süre</small><b data-k="s">0</b></div>
    <div class="mini glass"><small>Son oynanan</small><b style="font-size:16px">${l.version ? esc(l.version) : "—"}</b>
      ${l.version ? `<small>${ago(l.ts)}</small><button class="ghost small" id="btnResume">Devam et</button>` : ""}</div>`;
  $('[data-k="l"]').textContent = st.launches;
  $('[data-k="s"]').textContent = fmtDur(st.seconds);
  const rb = $("#btnResume");
  if (rb) rb.onclick = () => { $("#inpVersion").value = l.version; if (l.account && S.accounts.includes(l.account)) $("#selAccount").value = l.account; checkVersion(); toast(l.version + " seçildi", "ok"); };
}
function renderConn(c) {
  c = c || {};
  $("#conn").innerHTML = Object.entries(c).map(([k, v], i) => `<span class="pill ${v ? "up" : ""}" title="${v ? "erişilebilir" : "erişilemiyor (engel veya internet yok)"}"><i></i>${esc(k)}</span>`).join("");
}
function setGame (running, ver) {
  gameRunning = !!running;
  $("#gameBar").classList.toggle("show", gameRunning);
  $("#gameTxt").textContent = `Oyun çalışıyor${ver ? " · " + ver : ""}`;
  if (!busy) $("#playSub").textContent = gameRunning ? "Oyun açık" : "Başlatmak için tıkla";
};
function renderAccounts() {
  $("#accList").innerHTML = S.accounts.length ? S.accounts.map((a, i) => `
    <div class="acc ${a === S.account ? "sel" : ""}">
      <div class="avatar" style="width:30px;height:30px;font-size:13px">${esc(a[0].toUpperCase())}</div>
      <div class="grow">${esc(a)}</div>
      <button class="ghost" data-sel="${esc(a)}">Seç</button><button class="ghost" data-del="${esc(a)}">Sil</button>
    </div>`).join("") : `<div class="empty">Henüz hesap yok. Bir kullanıcı adı ekle.</div>`;
}

let chkTimer = null;
function checkVersion() { clearTimeout(chkTimer); chkTimer = setTimeout(async () => {
  const v = $("#inpVersion").value.trim(), box = $("#verChip");
  if (!v) { box.innerHTML = ""; return; }
  const i = await api.version_info(v);
  if (!i.valid) { box.innerHTML = `<span class="chip bad">Geçersiz sürüm adı</span>`; return; }
  let h = i.installed ? `<span class="chip">Kurulu</span>` : `<span class="chip off">İlk açılışta indirilecek</span>`;
  if (i.java) h += i.java_ok ? `<span class="chip blue">Java ${i.java} hazır</span>` : `<span class="chip off">Java ${i.java} indirilecek</span>`;
  if (i.fabric) h += `<span class="chip blue">Fabric</span>`;
  box.innerHTML = h;
}, 250); }
$("#inpVersion").addEventListener("input", checkVersion);
$("#inpVersion").addEventListener("keydown", e => { if (e.key === "Enter") $("#btnPlay").click(); });

async function loadVersions(refresh) {
  const r = await api.get_versions(refresh);
  versions = r.versions; pins = r.pins;
  $("#verOnline").textContent = r.online ? "Liste güncellendi" : "Önbellek";
  $("#verOnline").classList.toggle("off", !r.online);
  $("#versionList").innerHTML = versions.map(v => `<option value="${esc(v.id)}">`).join("");
  renderVersions();
}
function renderVersions() {
  const q = $("#verSearch").value.trim().toLowerCase();
  let rows = versions.filter(v => v.id.toLowerCase().includes(q));
  if (filter === "installed") rows = rows.filter(v => v.installed);
  if (filter === "pinned") rows = rows.filter(v => pins.includes(v.id));
  rows.sort((a, b) => (pins.includes(b.id) - pins.includes(a.id)));
  $("#verList").innerHTML = rows.length ? rows.map((v, i) => `
    <div class="vrow">
      <button class="star ${pins.includes(v.id) ? "on" : ""}" data-pin="${esc(v.id)}" title="Sabitle">★</button>
      <b>${esc(v.id)}</b>
      ${v.secs ? `<small>${fmtDur(v.secs)}</small>` : ""}
      ${v.type === "fabric" ? `<span class="badge">fabric</span>` : ""}
      <span class="badge ${v.installed ? "ok" : ""}">${v.installed ? "kurulu" : "indirilmedi"}</span>
      <button class="ghost small" data-install="${esc(v.id)}" ${busy ? "disabled" : ""}>${v.installed ? "Doğrula/Onar" : "İndir"}</button>
      ${v.type !== "fabric" ? `<button class="ghost small" data-fabric="${esc(v.id)}" ${busy ? "disabled" : ""} title="Fabric mod yükleyicisini kur">Fabric</button>` : ""}
      ${v.installed ? `<button class="ghost small" data-rm="${esc(v.id)}" title="Sürümü sil">🗑</button>` : ""}
      <button class="primary small" data-use="${esc(v.id)}">Seç</button>
    </div>`).join("") : `<div class="empty">Sürüm yok. Listeyi güncelle ya da Oyna sayfasında sürüm adını yaz.</div>`;
}
$("#verTabs").onclick = e => { const b = e.target.closest("button[data-f]"); if (!b) return; filter = b.dataset.f; $$("#verTabs button").forEach(x => x.classList.toggle("on", x === b)); renderVersions(); };

async function loadJava() {
  const j = await api.get_javas(), have = {};
  j.installed.forEach(x => have[x.major] = x);
  $("#javaCards").innerHTML = j.available.map((m, i) => `
    <div class="jcard glass">
      <div class="big">${m}</div>
      <small>${have[m] ? "kurulu" : "kurulu değil"}</small>
      <button class="${have[m] ? "ghost" : "primary"}" data-java="${m}" ${busy ? "disabled" : ""}>${have[m] ? "Yeniden indir" : "İndir"}</button>
    </div>`).join("");
}
async function loadNet() {
  const n = await api.get_net();
  $("#stIp").textContent = n.ip; $("#stScore").textContent = n.score;
  $("#stLeader").textContent = n.leader + (n.is_leader ? " (bu PC)" : "");
  $("#stServer").textContent = n.server.running ? `çalışıyor ${n.server.addr}` : (n.host_addr ? `ağda ${n.host_addr}` : "kapalı");
  $("#peers").innerHTML = n.peers.length ? n.peers.map((p, i) => `
    <div class="peer">
      <div class="avatar" style="width:30px;height:30px;font-size:13px">${esc((p.name || "?")[0].toUpperCase())}</div>
      <div class="grow"><b>${esc(p.name)}</b><br><small>${esc(p.ip)} · puan ${p.score}</small></div>
      ${p.mode === "host" ? `<span class="badge ok">SUNUCU ${esc(p.addr)}</span>` : ""}
      <button class="ghost small" data-modsync="${esc(p.ip)}">Mod paketini al</button>
    </div>`).join("") : `<div class="empty">Başka launcher bulunamadı.<br><small>Okul ağı broadcast'i engelliyor olabilir.</small></div>`;
  const chip = $("#netChip");
  chip.textContent = n.host_addr ? `Sunucu bulundu: ${n.host_addr}` : "Ağda sunucu yok";
  chip.classList.toggle("off", !n.host_addr);
  if (document.activeElement !== $("#swShare")) $("#swShare").checked = !!n.share;
  const lw = await api.get_lan_worlds();
  $("#lanWorlds").innerHTML = lw.length ? lw.map((w, i) => `
    <div class="peer"><div class="grow"><b>${esc(w.motd || "LAN dünyası")}</b><br><small>${esc(w.ip)}:${w.port}</small></div>
    <button class="primary small" data-lanjoin="${esc(w.ip)}:${w.port}">Katıl</button></div>`).join("") :
    `<div class="empty">Açık LAN dünyası yok.<br><small>Bir oyuncu oyunda Esc → “LAN'a Aç” yapınca burada görünür.</small></div>`;
  const sy = n.sync;
  $("#syncInfo").textContent = sy.serving ? "Dünya eşitleme: bu PC dünyayı ağa sunuyor." :
    (sy.last ? `Dünya son eşitleme: ${ago(sy.last)} (${sy.from})` : (S.auto_on ? "Dünya eşitleme: sunucu bekleniyor." : "Otomatik devralmayı açarsan dünya diğer PC'ye kendiliğinden kopyalanır."));
  if (n.server.running) { const l = await api.server_log(); const el = $("#srvLog"), atEnd = el.scrollTop + el.clientHeight >= el.scrollHeight - 20;
    el.textContent = l.lines.join("\n") || "(henüz çıktı yok)"; if (atEnd) el.scrollTop = el.scrollHeight; }
  else $("#srvLog").textContent = "Sunucu kapalı.";
}
async function loadDisk() {
  const d = await api.disk_usage();
  $("#diskInfo").textContent = `Oyun dosyaları ${d.total} · Sunucular ${d.servers} · Yedekler ${d.backups} · Günlükler ${d.logs}`;
}
async function modSync(ip) {
  toast("Mod listesi alınıyor…");
  const p = await api.mods_plan(ip);
  if (!p.ok) { toast(p.error, "warn"); return; }
  if (!p.add.length && !p.extra.length) { toast(`Modlar zaten aynı (${p.same} mod).`, "ok"); return; }
  const list = a => a.slice(0, 12).join(", ") + (a.length > 12 ? ` … (+${a.length - 12})` : "");
  let msg = `Kaynak: ${p.host || ip}` + (p.version ? ` · sürüm: ${p.version}` : "") + `\n\nZaten aynı: ${p.same} mod\n`;
  if (p.add.length) msg += `\nEklenecek/güncellenecek (${p.add.length}, ~${p.total_mb} MB):\n${list(p.add.map(a => a.file + (a.replace ? " (güncelleme)" : "")))}\n`;
  if (p.extra.length) msg += `\nSende olup onda olmayan (${p.extra.length}):\n${list(p.extra)}\n`;
  if (p.add.length && !(await confirmBox("Mod paketini al", msg + "\nEklenenler indirilsin mi?", "İndir", "Vazgeç"))) return;
  let rm = false;
  if (p.extra.length) rm = await confirmBox("Fazla modlar", `Sende olup onda olmayan ${p.extra.length} mod var:\n${list(p.extra)}\n\nBunlar silinmez, “mods-yedek” klasörüne taşınır. Taşınsın mı?\n(Hayır = yerinde kalsın)`, "Yedeğe taşı", "Kalsın");
  if (!p.add.length && !rm) return;
  const r = await api.mods_apply(ip, rm);
  if (r.ok) toast("Eşitleme başladı…");
}
async function loadSecurity() {
  const s = await api.get_security();
  $("#secRoom").textContent = s.room ? "ayarlı ✓" : "kapalı"; $("#secRej").textContent = s.rejected;
  $("#secPorts").textContent = s.ports.filter(p => p.open).length + " / " + s.ports.length;
  if (document.activeElement !== $("#inpRoom") && !$("#inpRoom").dataset.set) { $("#inpRoom").value = S.room || ""; $("#inpRoom").dataset.set = 1; }
  $("#secPortList").innerHTML = s.ports.map(p => `<div class="peer"><span class="badge ${p.open ? "ok" : ""}">${p.proto} ${p.port}</span><div class="grow"><small>${esc(p.why)}</small></div><span class="badge ${p.open ? "ok" : ""}">${p.open ? "açık" : "kapalı"}</span></div>`).join("");
  const T = t => new Date(t * 1000).toLocaleTimeString("tr-TR");
  $("#netlog").innerHTML = s.netlog.length ? s.netlog.map(r => `<div class="trow ${String(r.status).startsWith("2") ? "ok" : "bad"}"><small>${T(r.t)}</small><span class="mono">${esc(r.host)}</span><small>${esc(r.why || r.path)}</small><span>${esc(r.status)}</span></div>`).join("") : `<div class="empty">Henüz internet isteği yapılmadı.</div>`;
  $("#secCmd").textContent = s.cmd || "Henüz oyun başlatılmadı.";
  $("#secFolders").textContent = "Veriler yalnızca şu klasörlerde: " + s.folders.join("  ·  ");
}
async function audit(online) {
  $("#modList").innerHTML = `<div class="empty">Denetleniyor…</div>`;
  const r = await api.audit_mods(online);
  if (r.msg) { $("#modList").innerHTML = `<div class="empty">${esc(r.msg)}</div>`; return; }
  $("#modList").innerHTML = r.rows.length ? r.rows.map((m, i) => {
    const cls = m.broken ? "bad" : m.status === "known" ? "ok" : "warn";
    const st = m.broken ? "bozuk jar" : m.status === "known" ? "✓ " + esc(m.project) : m.status === "offline" ? "doğrulanmadı" : "⚠ bilinmiyor";
    return `<div class="trow mod ${cls}"><span>${esc(m.name)}</span><small>${esc(m.version)}</small><small>${(m.size / 1048576).toFixed(1)} MB</small><small class="mono">${esc(m.sha)}</small><span>${st}</span></div>`;
  }).join("") : `<div class="empty">mods klasöründe .jar yok.</div>`;
}
async function runScan() {
  $("#docList").innerHTML = `<div class="empty">Taranıyor…</div>`;
  const r = await api.run_doctor(), icons = { ok: "✓", warn: "!", err: "✕" };
  $("#docList").innerHTML = r.checks.map((c, i) => `
    <div class="chk ${c.status}"><div class="ico">${icons[c.status]}</div>
      <div class="txt"><b>${esc(c.title)}</b><small>${esc(c.detail)}</small></div>
      ${c.fix ? `<button class="${c.status === "ok" ? "ghost" : "primary"} small" data-fix="${esc(c.fix.id)}" data-arg="${esc(c.fix.arg)}">${esc(c.fix.label)}</button>` : ""}
    </div>`).join("");
  const bad = r.checks.filter(c => c.status === "err").length, warn = r.checks.filter(c => c.status === "warn").length;
  const sum = $("#docSum"); sum.textContent = bad ? `${bad} sorun` : warn ? `${warn} uyarı` : "Her şey yolunda"; sum.classList.toggle("bad", !!bad); sum.classList.toggle("off", !bad && !!warn);
  $("#crashCard").style.display = r.crash.tail ? "block" : "none"; $("#crashTail").textContent = r.crash.tail || "";
}
function refreshAll() {
  refreshState();
  const p = curPage();
  if (p === "versions") loadVersions(false);
  if (p === "java") loadJava();
  if (p === "net") loadNet();
  if (p === "play") checkVersion();
  if (p === "doctor" && !busy) runScan();
  if (S.recovered && !window._recShown) { window._recShown = 1; toast(S.recovered, "warn"); }
}

// ---------- tıklamalar ----------
document.addEventListener("click", async e => {
  const t = e.target.closest("button"); if (!t || !api) return;
  const d = t.dataset;
  if (d.install) api.install(d.install);
  else if (d.fabric) { const r = await api.install_fabric(d.fabric); if (r && r.error) toast(r.error, "warn"); }
  else if (d.use) { $("#inpVersion").value = d.use; go("play"); checkVersion(); toast(d.use + " seçildi", "ok"); }
  else if (d.java) api.install_java(d.java);
  else if (d.sel) { await api.select_account(d.sel); refreshState(); }
  else if (d.del) { await api.remove_account(d.del); refreshState(); }
  else if (d.pin) { const r = await api.toggle_pin(d.pin); pins = r.pins; renderVersions(); }
  else if (d.rm) { if (await confirmBox("Sürümü sil", `${d.rm} silinsin mi? (Dünyalar silinmez.)`, "Sil", "Vazgeç")) { await api.delete_version(d.rm); loadVersions(false); toast("Silindi", "warn"); } }
  else if (d.open) api.open_folder(d.open);
  else if (d.lanjoin) { $("#inpIp").value = d.lanjoin; setMode("ip"); go("play"); toast("IP dolduruldu: " + d.lanjoin, "ok"); }
  else if (d.modsync) await modSync(d.modsync);
  else if (d.fix) { const r = await api.fix(d.fix, d.arg || ""); if (r.error) toast(r.error, "err"); else if (r.goto) go(r.goto); else { toast("Uygulandı", "ok"); if (!busy) setTimeout(runScan, 600); } }
});
$("#selAccount").onchange = async e => { await api.select_account(e.target.value); refreshState(); };
$("#btnPlay").onclick = () => {
  if (gameRunning) { toast("Oyun zaten açık.", "warn"); return; }
  const acc = $("#selAccount").value;
  if (!acc) { toast("Önce Ayarlar'dan bir hesap ekle.", "warn"); go("settings"); $("#inpNewAcc").focus(); return; }
  api.play($("#inpVersion").value.trim(), acc, mode, $("#inpIp").value);
};
$("#btnKill").onclick = () => api.kill_game();
$("#btnAddAcc").onclick = async () => {
  const r = await api.add_account($("#inpNewAcc").value);
  if (r.ok) { $("#inpNewAcc").value = ""; toast("Hesap eklendi", "ok"); refreshState(); } else toast(r.error, "warn");
};
$("#inpNewAcc").onkeydown = e => { if (e.key === "Enter") $("#btnAddAcc").click(); };
$("#btnVerRefresh").onclick = async () => { toast("Liste güncelleniyor…"); await loadVersions(true); };
$("#verSearch").oninput = renderVersions;
$("#rngRam").oninput = e => { $("#ramVal").textContent = e.target.value + " MB"; };
$("#rngRam").onchange = async e => { await api.set_ram(e.target.value); refreshState(); };
$("#btnSrvStart").onclick = async () => {
  const v = $("#inpSrvVer").value.trim();
  let r = await api.server_start(v);
  if (r.need_eula) { if (!(await askEula())) return; r = await api.server_start(v); }
  if (r && r.error) toast(r.error, "warn");
};
$("#btnSrvStop").onclick = async () => { await api.server_stop(); toast("Sunucu durduruluyor…", "warn"); setTimeout(loadNet, 1500); };
$("#swAuto").onchange = async e => {
  const on = e.target.checked, v = $("#inpSrvVer").value;
  let r = await api.set_auto(on, v);
  if (r.need_eula) { if (!(await askEula())) { e.target.checked = false; return; } r = await api.set_auto(on, v); }
  if (!r.ok) { e.target.checked = false; toast(r.error, "warn"); }
  else if (on) toast("Otomatik devralma açık.", "ok");
};
$("#btnFw").onclick = () => api.open_firewall();
$("#btnTest").onclick = async () => { $("#testMsg").textContent = "Deneniyor…"; const r = await api.test_host(); $("#testMsg").textContent = (r.ok ? "✓ " : "✗ ") + r.msg; };
$("#btnCmd").onclick = async () => { const c = $("#inpCmd").value; if (!c.trim()) return; const r = await api.server_command(c); if (!r.ok) toast("Sunucu kapalı.", "warn"); $("#inpCmd").value = ""; setTimeout(loadNet, 700); };
$("#inpCmd").onkeydown = e => { if (e.key === "Enter") $("#btnCmd").click(); };
$("#btnRoom").onclick = async () => { const r = await api.set_room($("#inpRoom").value); S.room = $("#inpRoom").value.trim(); toast(r.room ? "Oda kodu kaydedildi. Aynı kodu diğer PC'lere de gir." : "Oda kodu kapatıldı.", r.room ? "ok" : "warn"); loadSecurity(); };
$("#btnAudit").onclick = () => audit(true);
$("#btnAuditLocal").onclick = () => audit(false);
$("#btnScan").onclick = runScan;
$("#swShare").onchange = async e => { const r = await api.mods_share(e.target.checked); if (!r.ok) { e.target.checked = false; toast(r.error, "warn"); } else toast(e.target.checked ? "Mod paketin paylaşılıyor." : "Paylaşım kapatıldı.", e.target.checked ? "warn" : "ok"); };
$("#btnFixAll").onclick = async () => { const r = await api.fix_all(); if (r.ok) toast("Onarım başladı…"); };
$("#btnBackup").onclick = () => api.backup();
$("#btnClean").onclick = async () => { const r = await api.clean_cache(); toast(`${r.n} dosya temizlendi`, "ok"); loadDisk(); };
$("#logBtn").onclick = () => $("#logDrawer").classList.toggle("open");
$("#logClose").onclick = () => $("#logDrawer").classList.remove("open");
window.addEventListener("resize", () => { setMode(mode); go(curPage() || "play"); });
document.addEventListener("keydown", e => {
  if (e.ctrlKey && /^[1-7]$/.test(e.key)) { e.preventDefault(); go(["play", "versions", "java", "net", "security", "doctor", "settings"][+e.key - 1]); }
  if (e.key === "Escape") { $("#logDrawer").classList.remove("open"); }
});

// ---------- başlangıç ----------
async function init() {
  api = window.pywebview.api;
  await refreshState();
  (S.log || []).forEach(l => addLog(l));
  addLog("Hazır.");
  setMode("solo"); go("play"); setBusy(S.busy);
  loadVersions(false);
  let prevGame = S.game.running;
  setInterval(async () => {
    const p = curPage();
    if (p === "net") loadNet();
    else if (p === "security") loadSecurity();
    else if (mode === "net" && p === "play") { const n = await api.get_net(); $("#netChip").textContent = n.host_addr ? `Sunucu bulundu: ${n.host_addr}` : "Ağda sunucu yok"; $("#netChip").classList.toggle("off", !n.host_addr); }
  }, 2000);
  window.addEventListener("pywebviewready", () => {});
}
window.addEventListener("pywebviewready", init);
