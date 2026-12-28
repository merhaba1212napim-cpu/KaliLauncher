"use strict";
(function () {
  const nav = document.querySelector('nav button[data-go="settings"]');
  nav.insertAdjacentHTML("beforebegin", '<button data-go="extra"><span>Sohbet &amp; Ekstra</span></button>');
  const sel = (id, list) => `<select id="${id}">${list.map(o => `<option value="${o[0]}">${o[1]}</option>`).join("")}</select>`;
  document.querySelector("main").insertAdjacentHTML("beforeend", `<section class="page" id="page-extra">
    <header class="hero small"><h1>Sohbet &amp; Ekstra</h1></header>
    <div class="two">
      <div class="card"><h3>LAN sohbeti</h3><pre class="console" id="chatBox"></pre>
        <div class="row"><input id="chatIn" class="grow" placeholder="Mesaj (oda kodu şart)"><button class="primary" id="chatGo">Gönder</button></div></div>
      <div class="card"><h3>Hazır profil</h3><div class="btns"><button class="ghost" data-prof="hafif">Hafif</button><button class="ghost" data-prof="normal">Normal</button><button class="ghost" data-prof="modlu">Modlu</button></div>
        <label class="switch-row"><span>Oyundan önce dünyaları yedekle</span><input type="checkbox" id="autoBk"></label>
        <h3>Mod ekle</h3><input type="file" id="modFile" accept=".jar" multiple><p class="hint">Dosyayı bu kutuya sürükleyip bırakabilirsin.</p>
        <div class="btns"><button class="ghost" id="upCheck">Güncelleme var mı?</button><button class="ghost" id="upOpen">İndirme sayfası</button></div></div>
    </div>
    <div class="card" style="margin-top:14px"><h3>Sunucu ayarları</h3><div class="row">
      ${sel("pDiff", [["easy", "Kolay"], ["peaceful", "Barışçıl"], ["normal", "Normal"], ["hard", "Zor"]])}
      ${sel("pMode", [["survival", "Hayatta kalma"], ["creative", "Yaratıcı"], ["adventure", "Macera"]])}
      <input id="pMax" type="number" min="1" max="40" value="10" style="width:90px">
      <button class="primary" id="pSave">Kaydet</button><button class="ghost" id="pList">Kimler oyunda?</button></div>
      <p class="hint">Sürüm, Ağ &amp; Sunucu sayfasındaki kutudan alınır.</p></div></section>`);
  const q = s => document.querySelector(s), A = () => window.pywebview.api;
  const show = r => toast(r.error || r.msg || "Tamam", r.ok ? "ok" : "warn");
  const send = async () => { const r = await A().chat_send(q("#chatIn").value); if (r.ok) q("#chatIn").value = ""; else show(r); refresh(); };
  async function refresh() {
    if (!window.pywebview || !q("#page-extra").classList.contains("active")) return;
    const s = await A().extra_state();
    q("#chatBox").textContent = s.chat.map(m => `${m.name}: ${m.text}`).join("\n") || "Henüz mesaj yok.";
    q("#autoBk").checked = s.auto_backup;
  }
  async function addMods(files) {
    for (const f of files) {
      if (f.size > 100 * 1048576) { toast(f.name + " çok büyük", "warn"); continue; }
      const url = await new Promise(res => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(f); });
      show(await A().add_mod(f.name, url.split(",")[1]));
    }
  }
  setInterval(refresh, 1500);
  q("#chatGo").onclick = send;
  q("#chatIn").onkeydown = e => { if (e.key === "Enter") send(); };
  document.querySelectorAll("[data-prof]").forEach(b => b.onclick = async () => show(await A().set_profile(b.dataset.prof)));
  q("#autoBk").onchange = e => A().set_auto_backup(e.target.checked);
  q("#modFile").onchange = e => addMods(e.target.files);
  document.addEventListener("dragover", e => e.preventDefault());
  document.addEventListener("drop", e => { e.preventDefault(); addMods(e.dataTransfer.files); });
  q("#upCheck").onclick = async () => show(await A().check_update());
  q("#upOpen").onclick = () => A().open_releases();
  q("#pSave").onclick = async () => show(await A().server_props(q("#inpSrvVer").value.trim(), { difficulty: q("#pDiff").value, gamemode: q("#pMode").value, "max-players": q("#pMax").value }));
  q("#pList").onclick = async () => show(await A().players());
})();

// easter egg: GTA San Andreas (PC) ve GTA IV telefon hileleri (tireli ya da tiresiz)
(function () {
  const CODES = "hesoyam uzumymw lxgiwyl kjkszpj aezakmi baguvix osrblhh asnaeb aiwprton jqntdmh rocketman yecgaa fullclip wanrltw professionalskit professionalkiller naturaltalent anoseonglass bringiton turndowntheheat btcdbcb jcnruad kangaroo cjphonehome ninjatown ouiqdmw speeditup slowitdown ylteicz ajlojyqy bagowpg szcmawo alnsfmzo auifrvqs cfvfgmj cwjxuoc afzllqll icikpyh scottishsummer helloladies buffmeup worshipme stateofemergency iojufzn speedfreak speedfreaks bubblecars sticklikeglue ripazha chittychittybangbang jumpjet monstermash truegrime vrockpokey celebritystatus flyingfish cvwkxam ysohnul ppgwjht liyoaay sjmahpe ghosttown cpktnwt ljspqk 4825550100 3625550100 4865550100 4865550150 2675550150 2675550100 4685550100 3595550100 9385550100 6255550100 6255550150 2275550100 2275550142 2275550175 2275550147 2275550168 9485550100".split(" ");
  let typed = "";
  document.addEventListener("keydown", e => {
    if (e.key.length !== 1 || e.key === "-" || e.key === " ") return;
    typed = (typed + e.key.toLowerCase().replace("\u0131", "i")).slice(-24);
    if (CODES.some(c => typed.endsWith(c))) { typed = ""; toast("Hileci seni! 😏", "warn"); }
  });
})();
