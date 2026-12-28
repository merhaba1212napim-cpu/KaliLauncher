# -*- coding: utf-8 -*-
"""OYUN MODÜLÜ: sürüm kurma (Fabric dahil), oyunu başlatma, çökme analizi, mod denetimi.

"Oyun açılmıyor" sorunu varsa bakılacak yer burası.
"""
import zipfile
import minecraft_launcher_lib as mll
from .base import *
from .java import ensure_java, find_java, mesa_available, apply_mesa, soft_gl_env
from .lan import tcp_check

def make_callback():
    st = {"max": 1, "status": ""}

    def set_status(t):
        st["status"] = t
        log(t)

    return {"setStatus": set_status,
            "setProgress": lambda v: progress(v / max(1, st["max"]), st["status"]),
            "setMax": lambda v: st.update(max=v)}


def install_version(vid: str):
    mll.install.install_minecraft_version(vid, str(MC), callback=make_callback())
    (MC / "versions" / vid / ".ok").touch()
    progress(1, "Tamam")



def install_fabric(vid: str):
    """Fabric mod yükleyicisini kurar (mods klasörünü de oluşturur)."""
    if not mll.fabric.is_minecraft_version_supported(vid):
        raise RuntimeError(f"Fabric {vid} sürümünü desteklemiyor.")
    java = find_java(17) or find_java(8) or ensure_java(21)
    log(f"Fabric {vid} için kuruluyor...")
    mll.fabric.install_fabric(vid, str(MC), callback=make_callback(), java=str(java))
    (MC / "mods").mkdir(exist_ok=True)
    new = [v for v in local_versions() if v.startswith("fabric-loader") and v.endswith(vid)]
    if new:
        (MC / "versions" / new[-1] / ".ok").touch()
        SETTINGS["last_version"] = new[-1]
        save_settings()
    log("Fabric hazır. Modları 'mods' klasörüne at.", "ok")
    toast("Fabric hazır!", "ok")


# ---------------------------------------------------------------- çökme analizi
LAST_CRASH = {"items": [], "version": "", "ts": 0, "code": 0, "tail": ""}


CRASH_RULES = [
    (r"UnsupportedClassVersionError|Unsupported class file major version",
     "Java sürümü uyumsuz", "Bu sürüm farklı bir Java istiyor. Java sayfasından doğru sürümü indir.", "java"),
    (r"OutOfMemoryError|Java heap space|GC overhead",
     "Bellek (RAM) yetmedi", "Ayarlar'dan RAM'i artır (önerilen değeri kullan).", "more_ram"),
    (r"GLFW error|WGL:|pixel format|OpenGL|GL_INVALID|Failed to create window",
     "Ekran kartı / OpenGL sorunu", "Ayarlar'dan 'Yazılım OpenGL'i aç ya da ekran kartı sürücüsünü güncelle.", "soft_gl"),
    (r"Could not find or load main class|NoClassDefFoundError: net/minecraft|ClassNotFoundException: net\.minecraft",
     "Oyun dosyaları eksik veya bozuk", "Sürümü onar: dosyalar yeniden doğrulanıp eksikler indirilir.", "repair_version"),
    (r"UnsatisfiedLinkError|Failed to locate library|lwjgl.*(failed|Failed)",
     "Yerel kütüphaneler (natives) bozuk", "Sürümü onar: natives klasörü yeniden oluşturulur.", "repair_version"),
    (r"Mixin apply failed|Incompatible mod set|requires .*fabric|Mod resolution failed|Duplicate mod",
     "Mod uyumsuzluğu", "Mod denetimine bak; sürümle uyumsuz ya da çift mod olabilir. mods klasörünü aç.", "mods"),
    (r"BindException|Address already in use",
     "Port zaten kullanılıyor", "Başka bir sunucu/uygulama 25565'i tutuyor. Onu kapat.", ""),
    (r"Failed to verify username|Invalid session",
     "Sunucu 'online-mode' açık", "Sunucuda server.properties içinde online-mode=false olmalı (launcher'ın sunucusunda zaten öyle).", ""),
]


def analyze_crash(text: str):
    out = []
    for pat, title, advice, action in CRASH_RULES:
        if re.search(pat, text or "", re.I):
            out.append({"title": title, "advice": advice, "action": action})
    return out


GL_ERR = re.compile(r"GLFW error|OpenGL|WGL|pixel format|opengl32|GL_INVALID|Failed to create window", re.I)



# ---------------------------------------------------------------- oyunu başlatma
GAME = {"proc": None, "ver": "", "t0": 0, "log": None}


def game_alive():
    p = GAME["proc"]
    return p is not None and p.poll() is None


def uses_quickplay(vid: str) -> bool:
    j = vjson(vid) or {}
    s = json.dumps(j)
    if j.get("inheritsFrom"):
        s += json.dumps(vjson(j["inheritsFrom"]) or {})
    return "is_quick_play_multiplayer" in s


def watch_game(proc, vid, account, logpath):
    t0 = time.time()
    code = proc.wait()
    secs = int(time.time() - t0)
    st = SETTINGS["stats"]
    st["seconds"] += secs
    st["per_version"][vid] = st["per_version"].get(vid, 0) + secs
    save_settings()
    tail, full = "", ""
    try:
        full = Path(logpath).read_text(errors="ignore")
        tail = "\n".join(full.splitlines()[-25:])
    except Exception:
        pass
    if code != 0 and secs < 300:
        LAST_CRASH.update(items=analyze_crash(full), version=vid, ts=int(time.time()), code=code, tail=tail)
        emit("crash")
    if code != 0 and secs < 120:
        log(f"Oyun hata koduyla kapandı ({code}). Son satırlar:\n{tail}", "err")
        if GL_ERR.search(tail) and not SETTINGS.get("soft_gl") and mesa_available():
            toast("Ekran kartı/OpenGL hatası gibi görünüyor: Ayarlar'dan 'Yazılım OpenGL'i aç.", "warn")
        else:
            toast(f"Oyun kapandı (kod {code}). Günlüğe bak.", "err")
    else:
        log(f"Oyun kapandı. Süre: {secs // 60} dk.", "info")
    emit("game", running=False, code=code)
    emit("refresh")


def do_play(vid, account, mode, ip):
    if not valid_name(account):
        raise RuntimeError("Hesap adı 3-16 karakter (harf, rakam, _) olmalı.")
    if not safe_id(vid):
        raise RuntimeError("Sürüm seç ya da geçerli bir sürüm adı yaz.")
    if game_alive():
        raise RuntimeError("Oyun zaten çalışıyor.")
    have_files = vjson(vid) is not None and (MC / "versions" / vid / f"{vid}.jar").exists()
    if not (MC / "versions" / vid / ".ok").exists():
        log(f"{vid} dosyaları kontrol ediliyor/indiriliyor...")
        try:
            install_version(vid)
        except Exception as e:
            if have_files:
                log(f"İndirme yapılamadı ({e}); eldeki dosyalarla devam ediliyor.", "warn")
            else:
                raise RuntimeError(f"Sürüm indirilemedi: {e}")
    java = ensure_java(required_java(vid))
    addr = ""
    if mode == "net":
        addr = STATE.net.host_addr() if STATE.net else ""
        if not addr:
            raise RuntimeError("Ağda sunucu bulunamadı. 'IP ile' seçeneğini dene.")
    elif mode == "ip":
        addr = ip.strip()
        if not addr:
            raise RuntimeError("IP:port yaz.")
        SETTINGS["manual_server"] = addr
        save_settings()
    if addr:
        h, p = split_addr(addr)
        if not tcp_check(h, p):
            log(f"{addr} cevap vermiyor.", "warn")
            alt = SETTINGS.get("manual_server", "")
            if alt and alt != addr and tcp_check(*split_addr(alt)):
                log(f"Yedek adres kullanılıyor: {alt}", "ok")
                addr = alt
    opts = {"username": account, "uuid": offline_uuid(account), "token": "0", "executablePath": str(java),
            "jvmArguments": [f"-Xmx{SETTINGS['ram']}M", "-Xms512M"], "launcherName": "MCLauncher",
            "launcherVersion": VERSION, "gameDirectory": str(MC)}
    cmd = mll.command.get_minecraft_command(vid, str(MC), opts)
    if addr:
        if uses_quickplay(vid):
            cmd += ["--quickPlayMultiplayer", addr]
        else:
            h, p = split_addr(addr)
            cmd += ["--server", h, "--port", str(p)]
    shown, hide = [], False
    for a in cmd:
        shown.append("***" if hide else a)
        hide = a == "--accessToken"
    GAME["cmd"] = " ".join(f'"{x}"' if " " in x else x for x in shown)
    LOGS.mkdir(exist_ok=True)
    logpath = LOGS / f"oyun-{datetime.now():%Y%m%d-%H%M%S}.log"
    for old in sorted(LOGS.glob("oyun-*.log"))[:-10]:
        old.unlink(missing_ok=True)
    lf = open(logpath, "wb")
    soft = bool(SETTINGS.get("soft_gl")) and mesa_available()
    apply_mesa(java, soft)
    env = os.environ.copy()
    if soft:
        env.update(soft_gl_env())
        log("Yazılım OpenGL (Mesa) ile başlatılıyor, FPS düşük olabilir.", "warn")
    proc = subprocess.Popen(cmd, cwd=str(MC), creationflags=NOWIN, stdout=lf, stderr=subprocess.STDOUT, env=env)
    GAME.update(proc=proc, ver=vid, t0=time.time())
    st = SETTINGS["stats"]
    st["launches"] += 1
    st["last"] = {"version": vid, "account": account, "ts": int(time.time())}
    save_settings()
    threading.Thread(target=watch_game, args=(proc, vid, account, logpath), daemon=True).start()
    log("Oyun başlatıldı, pencere birkaç saniye içinde açılır.", "ok")
    toast("Oyun başlatıldı!", "ok")
    emit("game", running=True, version=vid)



# ---------------------------------------------------------------- mod denetimi (Modrinth hash karşılaştırma)
def mod_info(path: Path) -> dict:
    info = {"file": path.name, "name": path.stem, "version": "", "size": path.stat().st_size, "broken": False}
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if "fabric.mod.json" in names:
                j = json.loads(z.read("fabric.mod.json").decode("utf-8", "ignore"))
                info["name"] = j.get("name") or j.get("id") or info["name"]
                info["version"] = str(j.get("version", ""))
            elif "META-INF/mods.toml" in names:
                t = z.read("META-INF/mods.toml").decode("utf-8", "ignore")
                m = re.search(r'displayName\s*=\s*"([^"]+)"', t)
                v = re.search(r'^version\s*=\s*"([^"]+)"', t, re.M)
                info["name"] = m.group(1) if m else info["name"]
                info["version"] = v.group(1) if v else ""
    except Exception:
        info["broken"] = True
    return info


def audit_mods(online: bool):
    d = MC / "mods"
    rows = []
    for f in sorted(d.glob("*.jar")) if d.exists() else []:
        r = mod_info(f)
        r["sha"] = sha512_file(f)
        r["status"] = "offline" if not online else "unknown"
        r["project"] = ""
        rows.append(r)
    if online and rows:
        hd = {"User-Agent": "MCLauncher/2.0 (okul-guvenli-launcher)"}
        try:
            r = requests.post("https://api.modrinth.com/v2/version_files", json={"hashes": [x["sha"] for x in rows], "algorithm": "sha512"}, headers=hd, timeout=25)
            r.raise_for_status()
            data = r.json()
            pids = list({v["project_id"] for v in data.values()})
            titles = {}
            if pids:
                pr = requests.get("https://api.modrinth.com/v2/projects", params={"ids": json.dumps(pids)}, headers=hd, timeout=25)
                titles = {p["id"]: p["title"] for p in pr.json()}
            for x in rows:
                v = data.get(x["sha"])
                if v:
                    x["status"] = "known"
                    x["project"] = titles.get(v["project_id"], "Modrinth")
        except Exception as e:
            for x in rows:
                x["status"] = "offline"
            log(f"Mod doğrulama yapılamadı ({e}). Sadece yerel bilgi gösteriliyor.", "warn")
    for x in rows:
        x["sha"] = x["sha"][:16]
    return rows

