"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let api = null, S = {}, mode = "solo", busy = false, versions = [], netInfo = null, javaInfo = null;

// ---------- arka plan küpleri ----------
(function cubes() {
  const box = $("#cubes");
  for (let i = 0; i < 18; i++) {
    const c = document.createElement("div");
    const sz = 14 + Math.random() * 34;
    c.className = "cube";
    c.style.cssText = `left:${Math.random() * 100}%;width:${sz}px;height:${sz}px;animation-duration:${14 + Math.random() * 22}s;animation-delay:${-Math.random() * 30}s`;
    box.appendChild(c);
  }
})();

// ---------- python -> js olayları ----------
window.onEvent = e => {
  switch (e.ev) {
    case "log": addLog(e.text, e.kind); break;
    case "progress": setProgress(e.pct, e.text); break;
    case "busy": setBusy(e.on); break;
    case "toast": toast(e.text, e.kind); break;
    case "refresh": refreshAll(); break;
  }
};

// ---------- yardımcı arayüz ----------
function toast(text, kind = "info") {
  const t = document.createElement("div");
  t.className = "toast " + kind; t.textContent = text;
  $("#toasts").appendChild(t);
  setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 450); }, 3800);
}
function addLog(text, kind = "info") {
  const box = $("#logBox"), d = document.createElement("div");
  d.className = kind; d.textContent = text; box.appendChild(d);
  while (box.children.length > 300) box.firstChild.remove();
  box.scrollTop = box.scrollHeight;
}
function setProgress(p, text) {
  const bar = $("#pbar"), fill = $("#pfill");
  if (!text && p === 0) { bar.classList.remove("show"); fill.classList.remove("indet"); return; }
  bar.classList.add("show");
  fill.classList.toggle("indet", p === 0 && !!text);
  if (p > 0) fill.style.width = (p * 100).toFixed(1) + "%";
  $("#ptext").textContent = text ? `${text}${p > 0 ? "  " + Math.round(p * 100) + "%" : ""}` : "";
}
function setBusy(on) {
  busy = on;
  $$("#btnPlay,#btnSrvStart,#btnVerRefresh").forEach(b => b.disabled = on);
  $$("[data-install],[data-java]").forEach(b => b.disabled = on);
  $("#playSub").textContent = on ? "İşlem sürüyor…" : "Başlatmak için tıkla";
  if (on) setProgress(0, "Hazırlanıyor…");
}
function confirmBox(title, text, yes = "Kabul ediyorum") {
  return new Promise(res => {
    $("#mTitle").textContent = title; $("#mText").textContent = text; $("#mYes").textContent = yes;
    const m = $("#modal"); m.classList.add("open");
    const done = v => { m.classList.remove("open"); $("#mYes").onclick = $("#mNo").onclick = null; res(v); };
    $("#mYes").onclick = () => done(true); $("#mNo").onclick = () => done(false);
  });
}

// ---------- gezinme ----------
function go(name) {
  $$("nav button").forEach(b => b.classList.toggle("active", b.dataset.go === name));
  $$(".page").forEach(p => p.classList.toggle("active", p.id === "page-" + name));
  const b = $(`nav button[data-go="${name}"]`);
  $("#navInd").style.transform = `translateY(${b.offsetTop}px)`;
  if (name === "versions") loadVersions(false);
  if (name === "java") loadJava();
  if (name === "net") loadNet();
}
$("#nav").addEventListener("click", e => { const b = e.target.closest("button[data-go]"); if (b) go(b.dataset.go); });

// ---------- segment ----------
function setMode(m) {
  mode = m;
  const seg = $("#seg"), btns = $$("button", seg);
  btns.forEach(b => b.classList.toggle("on", b.dataset.mode === m));
  const on = btns.find(b => b.dataset.mode === m);
  const th = $("#segThumb"); th.style.left = on.offsetLeft + "px"; th.style.width = on.offsetWidth + "px";
  $("#ipRow").classList.toggle("open", m === "ip");
  $("#netRow").classList.toggle("open", m === "net");
}
$("#seg").addEventListener("click", e => { const b = e.target.closest("button[data-mode]"); if (b) setMode(b.dataset.mode); });

// ---------- veri yükleme ----------
async function refreshState() {
  S = await api.get_state();
  const sel = $("#selAccount");
  sel.innerHTML = S.accounts.length ? S.accounts.map(a => `<option ${a === S.account ? "selected" : ""}>${esc(a)}</option>`).join("") : `<option value="">(hesap yok)</option>`;
  $("#profName").textContent = S.account || "-";
  $("#avatar").textContent = (S.account || "?")[0].toUpperCase();
  if (!$("#inpVersion").value) $("#inpVersion").value = S.last_version || "";
  if (!$("#inpIp").value) $("#inpIp").value = S.manual_server || "";
  if (!$("#inpSrvVer").value) $("#inpSrvVer").value = S.auto_ver || S.last_version || "";
  $("#swAuto").checked = S.auto_on;
  $("#rngRam").value = S.ram; $("#ramVal").textContent = S.ram + " MB";
  $("#rootPath").textContent = S.root;
  renderAccounts();
}
function renderAccounts() {
  const box = $("#accList");
  box.innerHTML = S.accounts.length ? S.accounts.map((a, i) => `
    <div class="acc ${a === S.account ? "sel" : ""}" style="animation-delay:${i * 50}ms">
      <div class="avatar" style="width:30px;height:30px;font-size:13px">${esc(a[0].toUpperCase())}</div>
      <div class="grow">${esc(a)}</div>
      <button class="ghost" data-sel="${esc(a)}">Seç</button><button class="ghost" data-del="${esc(a)}">Sil</button>
    </div>`).join("") : `<div class="empty">Henüz hesap yok. Bir kullanıcı adı ekle.</div>`;
}
async function loadVersions(refresh) {
  const r = await api.get_versions(refresh);
  versions = r.versions;
  $("#verOnline").textContent = r.online ? "Liste güncellendi" : "Önbellek";
  $("#verOnline").classList.toggle("off", !r.online);
  $("#versionList").innerHTML = versions.map(v => `<option value="${esc(v.id)}">`).join("");
  renderVersions();
}
function renderVersions() {
  const q = $("#verSearch").value.trim().toLowerCase();
  const rows = versions.filter(v => v.id.toLowerCase().includes(q));
  $("#verList").innerHTML = rows.length ? rows.map((v, i) => `
    <div class="vrow" style="animation-delay:${Math.min(i, 20) * 25}ms">
      <b>${esc(v.id)}</b>
      <span class="badge ${v.installed ? "ok" : ""}">${v.installed ? "kurulu" : "indirilmedi"}</span>
      <button class="ghost small" data-install="${esc(v.id)}" ${busy ? "disabled" : ""}>${v.installed ? "Doğrula" : "İndir"}</button>
      <button class="primary small" data-use="${esc(v.id)}">Seç</button>
    </div>`).join("") : `<div class="empty">Sürüm yok. Listeyi güncelle ya da Oyna sayfasında sürüm adını yaz.</div>`;
}
async function loadJava() {
  javaInfo = await api.get_javas();
  const have = {}; javaInfo.installed.forEach(j => have[j.major] = j);
  $("#javaCards").innerHTML = javaInfo.available.map((m, i) => `
    <div class="jcard glass" style="animation-delay:${i * 80}ms">
      <div class="big">${m}</div>
      <small>${have[m] ? "kurulu" : "kurulu değil"}</small>
      <button class="${have[m] ? "ghost" : "primary"}" data-java="${m}" ${busy ? "disabled" : ""}>${have[m] ? "Yeniden indir" : "İndir"}</button>
    </div>`).join("");
}
async function loadNet() {
  netInfo = await api.get_net();
  const n = netInfo;
  $("#stIp").textContent = n.ip; $("#stScore").textContent = n.score;
  $("#stLeader").textContent = n.leader + (n.is_leader ? " (bu PC)" : "");
  $("#stServer").textContent = n.server.running ? `çalışıyor ${n.server.addr}` : (n.host_addr ? `ağda ${n.host_addr}` : "kapalı");
  $("#peers").innerHTML = n.peers.length ? n.peers.map((p, i) => `
    <div class="peer" style="animation-delay:${i * 60}ms">
      <div class="avatar" style="width:30px;height:30px;font-size:13px">${esc((p.name || "?")[0].toUpperCase())}</div>
      <div class="grow"><b>${esc(p.name)}</b><br><small>${esc(p.ip)} · puan ${p.score}</small></div>
      ${p.mode === "host" ? `<span class="badge ok">SUNUCU ${esc(p.addr)}</span>` : ""}
    </div>`).join("") : `<div class="empty">Başka launcher bulunamadı.<br><small>Okul ağı broadcast'i engelliyor olabilir.</small></div>`;
  const chip = $("#netChip");
  chip.textContent = n.host_addr ? `Sunucu bulundu: ${n.host_addr}` : "Ağda sunucu yok";
  chip.classList.toggle("off", !n.host_addr);
}
function refreshAll() {
  refreshState();
  const active = $(".page.active")?.id;
  if (active === "page-versions") loadVersions(false);
  if (active === "page-java") loadJava();
  if (active === "page-net") loadNet();
}

// ---------- olaylar ----------
document.addEventListener("click", async e => {
  const t = e.target.closest("button"); if (!t || !api) return;
  if (t.dataset.install) { api.install(t.dataset.install); }
  else if (t.dataset.use) { $("#inpVersion").value = t.dataset.use; go("play"); toast(t.dataset.use + " seçildi", "ok"); }
  else if (t.dataset.java) { api.install_java(t.dataset.java); }
  else if (t.dataset.sel) { await api.select_account(t.dataset.sel); refreshState(); }
  else if (t.dataset.del) { await api.remove_account(t.dataset.del); refreshState(); }
});
$("#selAccount").onchange = async e => { await api.select_account(e.target.value); refreshState(); };
$("#btnPlay").onclick = () => {
  const acc = $("#selAccount").value;
  if (!acc) { toast("Önce Ayarlar'dan bir hesap ekle.", "warn"); go("settings"); $("#inpNewAcc").focus(); return; }
  api.play($("#inpVersion").value.trim(), acc, mode, $("#inpIp").value);
};
$("#btnAddAcc").onclick = async () => {
  const r = await api.add_account($("#inpNewAcc").value);
  if (r.ok) { $("#inpNewAcc").value = ""; toast("Hesap eklendi", "ok"); refreshState(); } else toast(r.error, "warn");
};
$("#inpNewAcc").onkeydown = e => { if (e.key === "Enter") $("#btnAddAcc").click(); };
$("#btnVerRefresh").onclick = async () => { toast("Liste güncelleniyor…"); await loadVersions(true); };
$("#verSearch").oninput = renderVersions;
$("#rngRam").oninput = e => { $("#ramVal").textContent = e.target.value + " MB"; };
$("#rngRam").onchange = e => api.set_ram(e.target.value);
$("#btnSrvStart").onclick = async () => {
  const v = $("#inpSrvVer").value.trim();
  let r = await api.server_start(v, false);
  if (r.need_eula) {
    if (!(await confirmBox("Mojang EULA", "Sunucu açmak için Minecraft EULA'sını (aka.ms/MinecraftEULA) okuyup kabul etmen gerekir.", "Okudum, kabul ediyorum"))) return;
    r = await api.server_start(v, true);
  }
  if (r && r.error) toast(r.error, "warn");
};
$("#btnSrvStop").onclick = async () => { await api.server_stop(); loadNet(); toast("Sunucu durduruldu", "warn"); };
$("#swAuto").onchange = async e => {
  const r = await api.set_auto(e.target.checked, $("#inpSrvVer").value);
  if (!r.ok) { e.target.checked = false; toast(r.error, "warn"); }
  else if (e.target.checked) toast("Otomatik devralma açık. Dünya verisi her PC'de ayrı kalır.", "ok");
};
$("#btnFw").onclick = () => api.open_firewall();
$("#btnFolder").onclick = () => api.open_folder();
$("#logBtn").onclick = () => $("#logDrawer").classList.toggle("open");
$("#logClose").onclick = () => $("#logDrawer").classList.remove("open");
window.addEventListener("resize", () => { setMode(mode); go($(`nav button.active`).dataset.go); });

// ---------- başlangıç ----------
async function init() {
  api = window.pywebview.api;
  await refreshState();
  (S.log || []).forEach(l => addLog(l));
  addLog("Hazır.");
  setMode("solo"); go("play");
  setBusy(S.busy);
  loadVersions(false);
  setInterval(() => {
    const p = $(".page.active")?.id;
    if (p === "page-net") loadNet();
    else if (mode === "net") api.get_net().then(n => { $("#netChip").textContent = n.host_addr ? `Sunucu bulundu: ${n.host_addr}` : "Ağda sunucu yok"; $("#netChip").classList.toggle("off", !n.host_addr); });
  }, 2000);
}
window.addEventListener("pywebviewready", init);
setTimeout(() => { if (!window.pywebview) { $("#playSub").textContent = "Uygulama içinde aç (python app.py)"; setMode("solo"); go("play"); } }, 1500);
