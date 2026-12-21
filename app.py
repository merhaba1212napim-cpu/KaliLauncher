# -*- coding: utf-8 -*-
"""MC Launcher - Python backend + HTML/CSS/JS arayüz (pywebview)."""
import os, sys, json, threading, time, socket, subprocess, zipfile, hashlib, uuid, shutil, re, ctypes
from pathlib import Path
import requests
import minecraft_launcher_lib as mll

IS_WIN = os.name == "nt"
NOWIN = 0x08000000 if IS_WIN else 0
JAVA_EXE = "java.exe" if IS_WIN else "java"


def app_dir() -> Path:
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent


def res_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


ROOT = app_dir()
MC = ROOT / "minecraft"          # .minecraft ile aynı yapı (flash bellekle taşınabilir)
SETTINGS_FILE = ROOT / "settings.json"
CACHE_FILE = ROOT / "versions_cache.json"
for d in ("versions", "libraries", "assets", "java"):
    (MC / d).mkdir(parents=True, exist_ok=True)

CONFIG = {
    "paper_api": "https://api.papermc.io/v2/projects/paper",
    "java": {str(m): f"https://api.adoptium.net/v3/binary/latest/{m}/ga/windows/x64/jdk/hotspot/normal/eclipse" for m in (8, 17, 21, 25)},
}
try:
    CONFIG.update(json.loads((ROOT / "config.json").read_text(encoding="utf-8")))
except Exception:
    pass

SETTINGS = {"accounts": [], "account": "", "ram": 2048, "last_version": "", "manual_server": "",
            "auto_on": False, "auto_ver": ""}
try:
    SETTINGS.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
except Exception:
    pass


def save_settings():
    try:
        SETTINGS_FILE.write_text(json.dumps(SETTINGS, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------- arayüze olay gönderme
WINDOW = None
LOG_LINES = []


def emit(ev, **data):
    if WINDOW is None:
        return
    try:
        WINDOW.evaluate_js("window.onEvent(%s)" % json.dumps({"ev": ev, **data}, ensure_ascii=False))
    except Exception:
        pass


def log(text, kind="info"):
    LOG_LINES.append(text)
    del LOG_LINES[:-300]
    emit("log", text=text, kind=kind)


def toast(text, kind="info"):
    emit("toast", text=text, kind=kind)


_last_pct = [0.0, 0]


def progress(pct, text=""):
    now = time.time()
    if pct not in (0, 1) and now - _last_pct[0] < 0.08:
        return
    _last_pct[0] = now
    emit("progress", pct=max(0.0, min(1.0, pct)), text=text)


# ---------------------------------------------------------------- yardımcılar
def valid_name(n: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_]{3,16}", n or ""))


def offline_uuid(name: str) -> str:
    h = bytearray(hashlib.md5(("OfflinePlayer:" + name).encode("utf-8")).digest())
    h[6] = (h[6] & 0x0F) | 0x30
    h[8] = (h[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(h)))


def vjson(vid: str):
    p = MC / "versions" / vid / f"{vid}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def required_java(vid: str) -> int:
    j = vjson(vid)
    for _ in range(4):
        if not j:
            break
        if "javaVersion" in j:
            return int(j["javaVersion"].get("majorVersion", 8))
        j = vjson(j["inheritsFrom"]) if j.get("inheritsFrom") else None
    return 8


def guess_java_for(ver: str) -> int:
    p = ver.split(".")
    try:
        a = int(p[0])
        if a != 1:
            return 25
        m = int(p[1]) if len(p) > 1 else 0
        pt = int(p[2]) if len(p) > 2 and p[2].isdigit() else 0
    except ValueError:
        return 21
    if m > 20 or (m == 20 and pt >= 5):
        return 21
    return 17 if m >= 17 else 8


def local_versions():
    out = []
    vd = MC / "versions"
    if vd.exists():
        for d in vd.iterdir():
            if d.is_dir() and (d / f"{d.name}.json").exists():
                out.append(d.name)
    return sorted(out)


def remote_releases(refresh=False):
    if refresh or not CACHE_FILE.exists():
        try:
            data = [{"id": v["id"], "type": v["type"]} for v in mll.utils.get_version_list()]
            CACHE_FILE.write_text(json.dumps(data), encoding="utf-8")
            return data, True
        except Exception:
            pass
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8")), False
    except Exception:
        return [], False


# ---------------------------------------------------------------- indirme / kurulum
def download(url, dest: Path, label="", sha256=None):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with requests.get(url, stream=True, timeout=30, allow_redirects=True) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        got = 0
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
                got += len(chunk)
                if total:
                    progress(got / total, f"{label} {got // 1048576}/{total // 1048576} MB")
    if sha256:
        h = hashlib.sha256(tmp.read_bytes()).hexdigest()
        if h != sha256:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("Hash uyuşmadı, dosya silindi.")
    os.replace(tmp, dest)


def install_version(vid: str):
    state = {"max": 1, "status": ""}

    def set_status(t):
        state["status"] = t
        log(t)

    cb = {"setStatus": set_status,
          "setProgress": lambda v: progress(v / max(1, state["max"]), state["status"]),
          "setMax": lambda v: state.update(max=v)}
    mll.install.install_minecraft_version(vid, str(MC), callback=cb)
    (MC / "versions" / vid / ".ok").touch()
    progress(1, "Tamam")


def java_major(home: Path) -> int:
    try:
        s = (home / "release").read_text(errors="ignore")
        m = re.search(r'JAVA_VERSION="([^"]+)"', s)
        v = m.group(1)
        return int(v.split(".")[1]) if v.startswith("1.") else int(re.split(r"[.\-+_]", v)[0])
    except Exception:
        return 0


def list_javas():
    found = {}
    for base in (MC / "java", MC / "runtime"):
        if base.exists():
            for exe in base.rglob(f"bin/{JAVA_EXE}"):
                home = exe.parent.parent
                m = java_major(home)
                if m:
                    found[str(exe)] = m
    jh = os.environ.get("JAVA_HOME")
    if jh and (Path(jh) / "bin" / JAVA_EXE).exists():
        m = java_major(Path(jh))
        if m:
            found[str(Path(jh) / "bin" / JAVA_EXE)] = m
    return [{"major": m, "path": p} for p, m in sorted(found.items(), key=lambda x: x[1])]


def find_java(major: int):
    js = list_javas()
    for j in js:
        if j["major"] == major:
            return Path(j["path"])
    bigger = sorted([j for j in js if j["major"] > major], key=lambda j: j["major"])
    return Path(bigger[0]["path"]) if bigger else None


def install_java(major: int):
    url = CONFIG["java"].get(str(major))
    if not url:
        raise RuntimeError(f"config.json'da Java {major} adresi yok.")
    zp = MC / "java" / f"jdk{major}.zip"
    log(f"Java {major} indiriliyor...")
    download(url, zp, f"Java {major}")
    log("Java açılıyor...")
    progress(1, "Açılıyor...")
    with zipfile.ZipFile(zp) as z:
        z.extractall(MC / "java")
    zp.unlink(missing_ok=True)
    log(f"Java {major} hazır.", "ok")


def ensure_java(major: int) -> Path:
    j = find_java(major)
    if j:
        return j
    install_java(major)
    j = find_java(major)
    if not j:
        raise RuntimeError(f"Java {major} kurulamadı.")
    return j


# ---------------------------------------------------------------- ağ keşfi
def local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 53))
        ip = s.getsockname()[0]
        s.close()
        if ip and ip != "0.0.0.0":
            return ip
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if not info[4][0].startswith("127."):
                return info[4][0]
    except Exception:
        pass
    return "127.0.0.1"


def machine_score() -> int:
    ram_mb, cores = 0, os.cpu_count() or 1
    if IS_WIN:
        try:
            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in
                            ("tp", "ap", "tpf", "apf", "tv", "av", "ae")]
            ms = MS(); ms.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            ram_mb = ms.ap // 1048576
        except Exception:
            pass
    return ram_mb // 16 + cores * 40


def ipnum(ip):
    try:
        return int.from_bytes(socket.inet_aton(ip), "big")
    except Exception:
        return 0


class Net:
    PORT = 45678

    def __init__(self, name):
        self.name = name.replace("|", "_")
        self.ip = local_ip()
        self.score = machine_score()
        self.mode, self.addr, self.ver = "client", "", ""
        self.peers_d = {}
        self.lock = threading.Lock()
        self.run = True

    def start(self):
        threading.Thread(target=self._send, daemon=True).start()
        threading.Thread(target=self._recv, daemon=True).start()

    def set_host(self, addr, ver):
        self.mode, self.addr, self.ver = "host", addr, ver

    def clear_host(self):
        self.mode, self.addr, self.ver = "client", "", ""

    def _send(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        while self.run:
            msg = f"MCL1|{self.name}|{self.score}|{self.mode}|{self.addr}|{self.ver}".encode()
            try:
                s.sendto(msg, ("255.255.255.255", self.PORT))
            except Exception:
                pass
            time.sleep(2)

    def _recv(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("", self.PORT))
        except Exception:
            return
        s.settimeout(1)
        while self.run:
            try:
                data, (ip, _) = s.recvfrom(1024)
            except Exception:
                continue
            if ip == self.ip:
                continue
            f = data.decode("utf-8", "ignore").split("|")
            if len(f) < 6 or f[0] != "MCL1":
                continue
            try:
                sc = int(f[2])
            except ValueError:
                continue
            with self.lock:
                self.peers_d[ip] = {"ip": ip, "name": f[1], "score": sc, "mode": f[3], "addr": f[4], "ver": f[5], "t": time.time()}

    def peers(self):
        with self.lock:
            return [p for p in self.peers_d.values() if time.time() - p["t"] < 6]

    def leader(self):
        best_ip, best_sc = self.ip, self.score
        for p in self.peers():
            if p["score"] > best_sc or (p["score"] == best_sc and ipnum(p["ip"]) < ipnum(best_ip)):
                best_ip, best_sc = p["ip"], p["score"]
        return best_ip

    def host_addr(self):
        if self.mode == "host":
            return self.addr
        for p in self.peers():
            if p["mode"] == "host" and p["addr"]:
                return p["addr"]
        return ""


def tcp_check(ip, port, timeout=2.5):
    try:
        with socket.create_connection((ip, int(port)), timeout=timeout):
            return True
    except Exception:
        return False


def split_addr(a):
    h, _, p = a.partition(":")
    return h, int(p) if p.isdigit() else 25565


NET = None
SERVER = {"proc": None, "ver": ""}


def server_alive():
    p = SERVER["proc"]
    return p is not None and p.poll() is None


# ---------------------------------------------------------------- sunucu (Paper)
def start_server(ver: str, eula_ok: bool):
    d = ROOT / "servers" / ver
    d.mkdir(parents=True, exist_ok=True)
    jar = d / "paper.jar"
    if not jar.exists():
        api = CONFIG["paper_api"]
        r = requests.get(f"{api}/versions/{ver}/builds", timeout=20)
        r.raise_for_status()
        b = r.json()["builds"][-1]
        app = b["downloads"]["application"]
        log("Paper indiriliyor...")
        download(f"{api}/versions/{ver}/builds/{b['build']}/downloads/{app['name']}", jar, "Paper", app.get("sha256"))
    props = d / "server.properties"
    if not props.exists():
        props.write_text("online-mode=false\nenforce-secure-profile=false\nserver-port=25565\nmotd=MC Launcher\n")
    if eula_ok:
        (d / "eula.txt").write_text("eula=true\n")
    major = required_java(ver) if (MC / "versions" / ver).exists() else guess_java_for(ver)
    java = ensure_java(major)
    SERVER["proc"] = subprocess.Popen([str(java), f"-Xmx{SETTINGS['ram']}M", "-jar", "paper.jar", "nogui"],
                                      cwd=str(d), creationflags=NOWIN)
    SERVER["ver"] = ver
    NET.set_host(f"{NET.ip}:25565", ver)
    log(f"Sunucu başlatıldı: {NET.ip}:25565", "ok")


def failover_loop():
    missing = 0
    while True:
        time.sleep(3)
        if SERVER["proc"] is not None and not server_alive():
            SERVER["proc"] = None
            NET.clear_host()
            log("Sunucu kapandı.", "warn")
            emit("refresh")
        if not SETTINGS["auto_on"] or not SETTINGS["auto_ver"] or server_alive() or BUSY["on"]:
            missing = 0
            continue
        if NET.host_addr():
            missing = 0
            continue
        missing += 1
        if missing >= 3 and NET.leader() == NET.ip:
            missing = 0
            if not (ROOT / "servers" / SETTINGS["auto_ver"] / "eula.txt").exists():
                continue
            log("[otomatik] Ağda sunucu yok, bu PC lider seçildi, sunucu açılıyor...", "warn")
            try:
                start_server(SETTINGS["auto_ver"], False)
                emit("refresh")
            except Exception as e:
                log(f"Otomatik sunucu hatası: {e}", "err")


# ---------------------------------------------------------------- oyun
BUSY = {"on": False}


def run_bg(fn, *args):
    if BUSY["on"]:
        toast("Başka bir işlem sürüyor, bekle.", "warn")
        return {"ok": False}

    def work():
        BUSY["on"] = True
        emit("busy", on=True)
        try:
            fn(*args)
        except Exception as e:
            log(f"Hata: {e}", "err")
            toast(str(e)[:140], "err")
        finally:
            BUSY["on"] = False
            progress(0, "")
            emit("busy", on=False)
            emit("refresh")

    threading.Thread(target=work, daemon=True).start()
    return {"ok": True}


def uses_quickplay(vid: str) -> bool:
    j = vjson(vid) or {}
    s = json.dumps(j)
    if j.get("inheritsFrom"):
        s += json.dumps(vjson(j["inheritsFrom"]) or {})
    return "is_quick_play_multiplayer" in s


def do_play(vid, account, mode, ip):
    if not valid_name(account):
        raise RuntimeError("Hesap adı 3-16 karakter (harf, rakam, _) olmalı.")
    if not vid:
        raise RuntimeError("Sürüm seç ya da yaz.")
    jar_ok = (MC / "versions" / vid / f"{vid}.jar").exists() or vjson(vid) is not None
    if not (MC / "versions" / vid / ".ok").exists():
        log(f"{vid} dosyaları kontrol ediliyor/indiriliyor...")
        try:
            install_version(vid)
        except Exception as e:
            if jar_ok and vjson(vid) is not None:
                log(f"İndirme yapılamadı ({e}); eldeki dosyalarla devam ediliyor.", "warn")
            else:
                raise RuntimeError(f"Sürüm indirilemedi: {e}")
    java = ensure_java(required_java(vid))
    addr = ""
    if mode == "net":
        addr = NET.host_addr()
        if not addr:
            raise RuntimeError("Ağda sunucu bulunamadı. 'IP' seçeneğiyle elle gir.")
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
            "launcherVersion": "2.0", "gameDirectory": str(MC)}
    cmd = mll.command.get_minecraft_command(vid, str(MC), opts)
    if addr:
        if uses_quickplay(vid):
            cmd += ["--quickPlayMultiplayer", addr]
        else:
            h, p = split_addr(addr)
            cmd += ["--server", h, "--port", str(p)]
    subprocess.Popen(cmd, cwd=str(MC), creationflags=NOWIN)
    log("Oyun başlatıldı, pencere birkaç saniye içinde açılır.", "ok")
    toast("Oyun başlatıldı!", "ok")


# ---------------------------------------------------------------- JS'e açılan API
class Api:
    def get_state(self):
        return {"accounts": SETTINGS["accounts"], "account": SETTINGS["account"], "ram": SETTINGS["ram"],
                "last_version": SETTINGS["last_version"], "manual_server": SETTINGS["manual_server"],
                "auto_on": SETTINGS["auto_on"], "auto_ver": SETTINGS["auto_ver"], "root": str(ROOT),
                "busy": BUSY["on"], "log": LOG_LINES[-80:]}

    def add_account(self, name):
        name = (name or "").strip()
        if not valid_name(name):
            return {"ok": False, "error": "Kullanıcı adı 3-16 karakter olmalı (harf, rakam, _)."}
        if name not in SETTINGS["accounts"]:
            SETTINGS["accounts"].append(name)
        SETTINGS["account"] = name
        save_settings()
        return {"ok": True}

    def remove_account(self, name):
        if name in SETTINGS["accounts"]:
            SETTINGS["accounts"].remove(name)
        if SETTINGS["account"] == name:
            SETTINGS["account"] = SETTINGS["accounts"][0] if SETTINGS["accounts"] else ""
        save_settings()
        return {"ok": True}

    def select_account(self, name):
        SETTINGS["account"] = name
        save_settings()
        return {"ok": True}

    def set_ram(self, mb):
        SETTINGS["ram"] = max(512, int(mb))
        save_settings()
        return {"ok": True}

    def get_versions(self, refresh=False):
        remote, online = remote_releases(bool(refresh))
        loc = local_versions()
        rows = [{"id": v, "type": "local", "installed": (MC / "versions" / v / ".ok").exists() or (MC / "versions" / v / f"{v}.jar").exists()} for v in loc]
        n = 0
        for r in remote:
            if r["type"] == "release" and r["id"] not in loc and n < 60:
                rows.append({"id": r["id"], "type": "release", "installed": False})
                n += 1
        return {"versions": rows, "online": online}

    def install(self, vid):
        vid = (vid or "").strip()
        if not vid:
            return {"ok": False}
        SETTINGS["last_version"] = vid
        save_settings()
        return run_bg(lambda: (log(f"{vid} kuruluyor..."), install_version(vid), log(f"{vid} hazır.", "ok"), toast(f"{vid} hazır", "ok")))

    def get_javas(self):
        return {"installed": list_javas(), "available": [8, 17, 21, 25]}

    def install_java(self, major):
        m = int(major)
        return run_bg(lambda: (install_java(m), toast(f"Java {m} hazır", "ok")))

    def play(self, vid, account, mode, ip):
        SETTINGS["last_version"] = vid
        if valid_name(account):
            if account not in SETTINGS["accounts"]:
                SETTINGS["accounts"].append(account)
            SETTINGS["account"] = account
        save_settings()
        return run_bg(do_play, (vid or "").strip(), (account or "").strip(), mode, ip or "")

    def get_net(self):
        peers = NET.peers()
        return {"ip": NET.ip, "score": NET.score, "leader": NET.leader(), "is_leader": NET.leader() == NET.ip,
                "peers": [{k: p[k] for k in ("ip", "name", "score", "mode", "addr", "ver")} for p in peers],
                "host_addr": NET.host_addr(),
                "server": {"running": server_alive(), "ver": SERVER["ver"], "addr": f"{NET.ip}:25565"}}

    def server_start(self, ver, eula_ok=False):
        ver = (ver or "").strip()
        if not ver:
            return {"ok": False, "error": "Sunucu sürümünü yaz (örn 1.21.1)."}
        if server_alive():
            return {"ok": False, "error": "Sunucu zaten çalışıyor."}
        if not (ROOT / "servers" / ver / "eula.txt").exists() and not eula_ok:
            return {"ok": False, "need_eula": True}
        return run_bg(lambda: (start_server(ver, bool(eula_ok)), toast("Sunucu başlatıldı", "ok")))

    def server_stop(self):
        if server_alive():
            SERVER["proc"].terminate()
            SERVER["proc"] = None
            NET.clear_host()
            log("Sunucu durduruldu.", "warn")
        return {"ok": True}

    def set_auto(self, on, ver):
        ver = (ver or "").strip()
        if on and not ver:
            return {"ok": False, "error": "Önce sunucu sürümünü yaz."}
        SETTINGS["auto_on"] = bool(on)
        if on:
            SETTINGS["auto_ver"] = ver
        save_settings()
        return {"ok": True}

    def open_firewall(self):
        if not IS_WIN:
            return {"ok": False}
        cmd = ('/c netsh advfirewall firewall add rule name="MC Sunucu" dir=in action=allow protocol=TCP localport=25565 & '
               'netsh advfirewall firewall add rule name="MC Launcher" dir=in action=allow protocol=UDP localport=45678 & pause')
        ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", cmd, None, 1)
        return {"ok": True}

    def open_folder(self):
        if IS_WIN:
            os.startfile(str(ROOT))
        return {"ok": True}


def main():
    global WINDOW, NET
    import webview
    NET = Net(SETTINGS["account"] or "PC")
    NET.start()
    threading.Thread(target=failover_loop, daemon=True).start()
    WINDOW = webview.create_window("MC Launcher", url=str(res_dir() / "ui" / "index.html"), js_api=Api(),
                                   width=1120, height=720, min_size=(940, 620), background_color="#0a0c18")

    def on_closed():
        if server_alive():
            SERVER["proc"].terminate()

    WINDOW.events.closed += on_closed
    webview.start()


if __name__ == "__main__":
    main()
