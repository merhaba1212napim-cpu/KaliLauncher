# -*- coding: utf-8 -*-
"""DOKTOR MODÜLÜ: tarama, tek tıkla onarım, yedek, taşınabilir paket, temizlik.

`python app.py doctor --fix` ya da Doktor sayfası bu modülü kullanır.
Her kontrol {id, başlık, durum(ok/warn/err), açıklama, düzeltme} döndürür; düzeltmeler do_fix'te.
"""
import socket, hashlib
from .base import *
from .java import list_javas, java_works, mesa_available, install_java
from .lan import server_alive
from .lan import CONN, tcp_check
from .game import LAST_CRASH, install_version

def do_backup():
    BACKUPS.mkdir(exist_ok=True)
    out = BACKUPS / f"dunyalar-{datetime.now():%Y%m%d-%H%M}.zip"
    files = []
    for base in (MC / "saves", ROOT / "servers"):
        if base.exists():
            files += [f for f in base.rglob("*") if f.is_file() and f.name != "session.lock"
                      and ("saves" in base.name or any(w in f.parts for w in WORLD_DIRS))]
    if not files:
        raise RuntimeError("Yedeklenecek dünya bulunamadı.")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for i, f in enumerate(files):
            try:
                z.write(f, f.relative_to(ROOT if ROOT in f.parents else MC))
            except Exception:
                pass
            if i % 50 == 0:
                progress(i / len(files), "Yedekleniyor")
    log(f"Yedek hazır: {out.name} ({fmt_size(out.stat().st_size)})", "ok")
    toast("Yedek alındı", "ok")


def sanitize_settings():
    defaults = {"accounts": [], "account": "", "ram": 2048, "last_version": "", "manual_server": "", "auto_on": False,
                "auto_ver": "", "eula": False, "pins": [], "accent": "#6c7bff", "calm": False, "soft_gl": False, "room": ""}
    fixed = []
    for k, dv in defaults.items():
        if not isinstance(SETTINGS.get(k), type(dv)):
            SETTINGS[k] = dv
            fixed.append(k)
    if not isinstance(SETTINGS.get("stats"), dict):
        SETTINGS["stats"] = {"launches": 0, "seconds": 0, "last": {}, "per_version": {}}
        fixed.append("stats")
    SETTINGS["accounts"] = [a for a in SETTINGS["accounts"] if valid_name(a)]
    if SETTINGS["ram"] < 512:
        SETTINGS["ram"] = 2048
        fixed.append("ram")
    save_settings()
    return fixed



# ---------------------------------------------------------------- tarama
def firewall_commands() -> list:
    if IS_WIN:
        return ['netsh advfirewall firewall add rule name="MC Sunucu" dir=in action=allow protocol=TCP localport=25565',
                f'netsh advfirewall firewall add rule name="MC Eslesme" dir=in action=allow protocol=TCP localport={SYNC_PORT}',
                'netsh advfirewall firewall add rule name="MC Launcher" dir=in action=allow protocol=UDP localport=45678',
                'netsh advfirewall firewall add rule name="MC Sohbet" dir=in action=allow protocol=UDP localport=45680']
    return ["sudo ufw allow 25565/tcp", f"sudo ufw allow {SYNC_PORT}/tcp", "sudo ufw allow 45678/udp",
            "# firewalld: sudo firewall-cmd --add-port=25565/tcp --add-port=45678/udp --permanent && sudo firewall-cmd --reload"]


def open_firewall():
    """Windows: yönetici izniyle kural ekler. Diğer sistemlerde komutları günlüğe yazar."""
    if IS_WIN:
        import ctypes
        cmd = "/c " + " & ".join(firewall_commands()) + " & pause"
        ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", cmd, None, 1)
        return {"ok": True}
    for c in firewall_commands():
        log(c, "warn")
    toast("Güvenlik duvarı komutları günlüğe yazıldı (kendin çalıştır).", "warn")
    return {"ok": True}


def _firewall_check(add):
    if IS_WIN:
        try:
            r = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", "name=MC Launcher"],
                               capture_output=True, creationflags=NOWIN, timeout=10)
            ok = r.returncode == 0
        except Exception:
            ok = False
        add("fw", "Güvenlik duvarı izni (LAN)", "ok" if ok else "warn",
            "Kural var." if ok else "LAN keşfi/sunucu için izin kuralı yok.",
            None if ok else {"id": "firewall", "arg": "", "label": "İzin ver (yönetici)"})
    else:
        add("fw", "Güvenlik duvarı (LAN)", "ok", "Gerekirse şunları çalıştır: " + " ; ".join(firewall_commands()[:3]))


def _platform_check(add):
    note = ""
    status = "ok"
    if ARCH in ("x86", "arm"):
        status = "warn"
        note = " Bu mimaride Minecraft'ın resmi yerel kütüphaneleri sınırlı; oyun istemcisi açılmayabilir, sunucu ve CLI çalışır."
    elif ARCH == "bilinmiyor":
        status = "warn"
    add("platform", "Sistem", status, platform_summary() + f" · RAM {total_ram_mb() // 1024} GB · veri: {ROOT}" + note)


def run_doctor():
    out = []

    def add(i, title, status, detail, fix=None):
        out.append({"id": i, "title": title, "status": status, "detail": detail, "fix": fix})

    _platform_check(add)
    if STATE.recovered:
        add("settings", "Ayar dosyası", "warn", STATE.recovered)
    else:
        bad = [k for k, t in (("accounts", list), ("ram", int), ("pins", list), ("stats", dict)) if not isinstance(SETTINGS.get(k), t)]
        add("settings", "Ayar dosyası", "err" if bad else "ok", "Bozuk alanlar: " + ", ".join(bad) if bad else "Sağlam.",
            {"id": "sanitize", "arg": "", "label": "Onar"} if bad else None)
    try:
        t = ROOT / ".yazma-testi"
        t.write_text("x"); t.unlink()
        add("write", "Klasör yazma izni", "ok", str(ROOT))
    except Exception as e:
        add("write", "Klasör yazma izni", "err", f"Bu klasöre yazılamıyor ({e}). MCL_HOME ile başka klasör ver ya da launcher'ı taşı.")
    free = shutil.disk_usage(ROOT).free
    add("disk", "Boş disk alanı", "err" if free < 300 * 2**20 else "warn" if free < 2**30 else "ok",
        f"{fmt_size(free)} boş." + (" Oyun için en az 1 GB gerekir." if free < 2**30 else ""),
        {"id": "clean", "arg": "", "label": "Geçici dosyaları temizle"} if free < 2**30 else None)
    js = list_javas(True)
    if not js:
        add("java", "Java", "warn", "Kurulu Java yok. İlk oyunda otomatik indirilir ya da Java sayfasından indir.")
    for j in js:
        ok = java_works(j["path"])
        add(f"java{j['major']}", f"Java {j['major']}", "ok" if ok else "err",
            "Çalışıyor." if ok else "Çalıştırılamadı (dosya bozuk olabilir).",
            None if ok else {"id": "reinstall_java", "arg": str(j["major"]), "label": "Yeniden indir"})
    v = SETTINGS.get("last_version", "")
    if v and safe_id(v):
        vj = vjson(v)
        jar = MC / "versions" / v / f"{v}.jar"
        if vj is None and (MC / "versions" / v).exists():
            add("ver", f"Sürüm {v}", "err", "Sürüm bilgi dosyası okunamıyor.", {"id": "repair_version", "arg": v, "label": "Onar"})
        elif vj is None:
            add("ver", f"Sürüm {v}", "warn", "Henüz indirilmemiş (ilk oyunda iner).")
        elif not vj.get("inheritsFrom") and (not jar.exists() or jar.stat().st_size == 0):
            add("ver", f"Sürüm {v}", "err", "Oyun .jar dosyası eksik.", {"id": "repair_version", "arg": v, "label": "Onar"})
        else:
            nat = MC / "versions" / v / "natives"
            add("ver", f"Sürüm {v}", "ok", "Temel dosyalar yerinde. (Derin doğrulama için 'Onar'.)" + (" Natives yok, ilk oyunda oluşur." if not nat.exists() else ""),
                {"id": "repair_version", "arg": v, "label": "Derin doğrula / onar"})
    for name, ok in CONN.items():
        add("conn" + name, f"Erişim: {name}", "ok" if ok else "warn",
            "Erişilebilir." if ok else "Erişilemiyor (internet yok ya da okul engeli). Kurulu dosyalar yine çalışır.")
    _firewall_check(add)
    if not server_alive():
        try:
            sk = socket.socket(); sk.bind(("", 25565)); sk.close()
            add("port", "Port 25565", "ok", "Boş.")
        except Exception:
            add("port", "Port 25565", "warn", "Başka bir uygulama kullanıyor; sunucu açılamaz.")
    ip = STATE.net.ip if STATE.net else "?"
    add("net", "Ağ", "ok" if ip not in ("127.0.0.1", "?") else "warn", f"IP {ip}, {len(STATE.net.peers()) if STATE.net else 0} başka launcher görünüyor.")
    for it in LAST_CRASH["items"]:
        fx = {"id": it["action"], "arg": LAST_CRASH["version"], "label": "Düzelt"} if it["action"] in ("repair_version", "soft_gl", "more_ram", "java", "mods") else None
        add("crash", f"Son çökme: {it['title']}", "err", it["advice"], fx)
    return out


# ---------------------------------------------------------------- onarım
def clean_cache() -> int:
    n = 0
    for f in list(MC.rglob("*.part")) + sorted(LOGS.glob("oyun-*.log"))[:-3]:
        try:
            f.unlink(); n += 1
        except Exception:
            pass
    CACHE_FILE.unlink(missing_ok=True)
    log(f"{n} geçici dosya temizlendi.", "ok")
    return n


def disk_usage() -> dict:
    return {"total": fmt_size(dir_size(MC)), "servers": fmt_size(dir_size(ROOT / "servers")),
            "backups": fmt_size(dir_size(BACKUPS)), "logs": fmt_size(dir_size(LOGS))}


def do_fix(fid: str, arg: str):
    if fid == "sanitize":
        log("Ayarlar onarıldı: " + (", ".join(sanitize_settings()) or "değişiklik yok"), "ok")
    elif fid == "clean":
        clean_cache()
    elif fid == "repair_version":
        if not safe_id(arg):
            raise RuntimeError("Geçersiz sürüm.")
        shutil.rmtree(MC / "versions" / arg / "natives", ignore_errors=True)
        (MC / "versions" / arg / ".ok").unlink(missing_ok=True)
        log(f"{arg} dosyaları hash ile doğrulanıyor, bozuk/eksik olanlar yeniden indirilecek...")
        install_version(arg)
        log(f"{arg} onarıldı.", "ok")
    elif fid == "reinstall_java":
        m = int(arg)
        for j in list_javas(True):
            if j["major"] == m:
                home = Path(j["path"]).parent.parent
                if MC / "java" in home.parents:
                    shutil.rmtree(home, ignore_errors=True)
        list_javas(True)
        install_java(m)
    elif fid == "soft_gl":
        SETTINGS["soft_gl"] = mesa_available(); save_settings()
        log("Yazılım OpenGL açıldı." if mesa_available() else "Bu sistemde yazılım OpenGL yok.", "ok" if mesa_available() else "warn")
    elif fid == "more_ram":
        SETTINGS["ram"] = max(SETTINGS["ram"], min(8192, (total_ram_mb() // 2) // 256 * 256)); save_settings()
        log(f"RAM {SETTINGS['ram']} MB yapıldı.", "ok")
    elif fid == "firewall":
        open_firewall()


SAFE_AUTO_FIXES = ("sanitize", "clean", "repair_version", "reinstall_java")


def fix_all():
    todo = [r["fix"] for r in run_doctor() if r["fix"] and r["status"] in ("err", "warn") and r["fix"]["id"] in SAFE_AUTO_FIXES]
    if not todo:
        log("Onarılacak bir şey bulunamadı.", "ok")
        return 0
    for fx in todo:
        log(f"Onarım: {fx['id']} {fx['arg']}")
        do_fix(fx["id"], fx["arg"])
    toast("Onarım bitti. Taramayı tekrar çalıştır.", "ok")
    return len(todo)


# ---------------------------------------------------------------- taşınabilir paket (flash bellek için)
def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


PACK_SKIP = {"saves", "screenshots", "crash-reports", "logs"}


def make_pack(out=None) -> Path:
    """minecraft klasörünü (dünyalar hariç) tek zip + SHA-256 dosyası yapar."""
    out = Path(out) if out else ROOT / f"mcl-paket-{datetime.now():%Y%m%d-%H%M}.zip"
    files = [f for f in MC.rglob("*") if f.is_file() and not (PACK_SKIP & set(f.relative_to(MC).parts))]
    if not files:
        raise RuntimeError("Paketlenecek dosya yok (önce bir sürüm indir).")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:       # jar'lar zaten sıkışık; hızlı olsun
        for i, f in enumerate(files):
            z.write(f, Path("minecraft") / f.relative_to(MC))
            if i % 100 == 0:
                progress(i / len(files), "Paketleniyor")
    sha = _sha256(out)
    out.with_name(out.name + ".sha256").write_text(f"{sha}  {out.name}\n")
    progress(1, "Tamam")
    log(f"Paket hazır: {out} ({fmt_size(out.stat().st_size)}). SHA-256: {sha[:16]}…", "ok")
    return out


def unpack_pack(path) -> int:
    """Paketi doğrular ve bu launcher'ın klasörüne açar."""
    path = Path(path)
    if not path.exists():
        raise RuntimeError("Paket dosyası yok.")
    side = path.with_name(path.name + ".sha256")
    if side.exists():
        want = side.read_text().split()[0]
        if _sha256(path) != want:
            raise RuntimeError("SHA-256 uyuşmuyor: paket bozuk ya da değiştirilmiş. Açılmadı.")
        log("Paket SHA-256 ile doğrulandı.", "ok")
    else:
        log("Uyarı: .sha256 dosyası yok, paket doğrulanamadı.", "warn")
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if not names or any(not n.startswith("minecraft/") for n in names):
            raise RuntimeError("Bu bir launcher paketi değil (beklenmeyen dosya yolları).")
        safe_extract(z, ROOT)
    log(f"{len(names)} dosya açıldı.", "ok")
    return len(names)
