# -*- coding: utf-8 -*-
"""MC Launcher 2 - Python backend + HTML/CSS/JS arayüz (pywebview)."""
import os, sys, json, threading, time, socket, subprocess, zipfile, hashlib, uuid, shutil, re, ctypes, tempfile
from datetime import datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import requests
import minecraft_launcher_lib as mll

IS_WIN = os.name == "nt"
NOWIN = 0x08000000 if IS_WIN else 0
JAVA_EXE = "java.exe" if IS_WIN else "java"
VERSION = "2.0"
SYNC_PORT = 45679


def app_dir() -> Path:
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent


def res_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


ROOT = app_dir()
MC = ROOT / "minecraft"
SETTINGS_FILE = ROOT / "settings.json"
CACHE_FILE = ROOT / "versions_cache.json"
LOGS = ROOT / "logs"
BACKUPS = ROOT / "backups"
for d in (MC / "versions", MC / "libraries", MC / "assets", MC / "java", LOGS):
    d.mkdir(parents=True, exist_ok=True)

CONFIG = {
    "paper_api": "https://api.papermc.io/v2/projects/paper",
    "java": {str(m): f"https://api.adoptium.net/v3/binary/latest/{m}/ga/windows/x64/jdk/hotspot/normal/eclipse" for m in (8, 17, 21, 25)},
    "check_hosts": {"Mojang": "piston-meta.mojang.com", "Java": "api.adoptium.net", "Paper": "api.papermc.io", "GitHub": "github.com"},
}
try:
    CONFIG.update(json.loads((ROOT / "config.json").read_text(encoding="utf-8")))
except Exception:
    pass

SETTINGS = {"accounts": [], "account": "", "ram": 2048, "last_version": "", "manual_server": "",
            "auto_on": False, "auto_ver": "", "eula": False, "pins": [], "accent": "#6c7bff",
            "calm": False, "soft_gl": False, "stats": {"launches": 0, "seconds": 0, "last": {}, "per_version": {}}}
try:
    SETTINGS.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
except Exception:
    pass
_save_lock = threading.Lock()


def save_settings():
    with _save_lock:
        try:
            tmp = SETTINGS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(SETTINGS, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, SETTINGS_FILE)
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


_last_pct = [0.0]


def progress(pct, text=""):
    now = time.time()
    if pct not in (0, 1) and now - _last_pct[0] < 0.08:
        return
    _last_pct[0] = now
    emit("progress", pct=max(0.0, min(1.0, pct)), text=text)


# ---------------------------------------------------------------- yardımcılar
def valid_name(n: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_]{3,16}", n or ""))


def safe_id(v: str) -> bool:
    """Sürüm adı klasör adı olarak kullanılır: yol gezintisini engelle."""
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,63}", v or ""))


def offline_uuid(name: str) -> str:
    h = bytearray(hashlib.md5(("OfflinePlayer:" + name).encode("utf-8")).digest())
    h[6] = (h[6] & 0x0F) | 0x30
    h[8] = (h[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(h)))


def fmt_size(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u in ("B", "KB") else f"{n:.1f} {u}"
        n /= 1024


def total_ram_mb() -> int:
    if IS_WIN:
        try:
            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in
                            ("tp", "ap", "tpf", "apf", "tv", "av", "ae")]
            ms = MS(); ms.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            return int(ms.tp // 1048576)
        except Exception:
            pass
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 1048576
    except Exception:
        return 8192


def avail_ram_mb() -> int:
    if IS_WIN:
        try:
            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in
                            ("tp", "ap", "tpf", "apf", "tv", "av", "ae")]
            ms = MS(); ms.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            return int(ms.ap // 1048576)
        except Exception:
            pass
    return total_ram_mb() // 2


def vjson(vid: str):
    try:
        return json.loads((MC / "versions" / vid / f"{vid}.json").read_text(encoding="utf-8"))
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
    vd = MC / "versions"
    out = []
    if vd.exists():
        for d in vd.iterdir():
            if d.is_dir() and (d / f"{d.name}.json").exists():
                out.append(d.name)
    return sorted(out)


def is_installed(vid: str) -> bool:
    return (MC / "versions" / vid / ".ok").exists() or (MC / "versions" / vid / f"{vid}.jar").exists()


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


def safe_extract(z: zipfile.ZipFile, dest: Path):
    dest = dest.resolve()
    for m in z.namelist():
        target = (dest / m).resolve()
        if dest != target and dest not in target.parents:
            raise RuntimeError("Zip içinde güvensiz yol var, açılmadı.")
    z.extractall(dest)



# ---------------------------------------------------------------- yazılım OpenGL (Mesa)
MESA_DIR = ROOT / "mesa"
MESA_MARK = ".mesa-managed"


def mesa_available() -> bool:
    return (MESA_DIR / "opengl32.dll").exists()


def apply_mesa(java_exe: Path, on: bool):
    """Mesa DLL'lerini java.exe'nin yanına koyar (Windows önce uygulama klasörüne bakar) ya da kaldırır."""
    bindir = java_exe.parent
    mark = bindir / MESA_MARK
    try:
        if on and mesa_available():
            names = []
            for f in MESA_DIR.glob("*.dll"):
                dst = bindir / f.name
                if not dst.exists() or dst.stat().st_size != f.stat().st_size:
                    shutil.copy2(f, dst)
                names.append(f.name)
            mark.write_text("\n".join(names))
        elif mark.exists():
            for n in mark.read_text().split():
                (bindir / n).unlink(missing_ok=True)
            mark.unlink(missing_ok=True)
    except Exception as e:
        log(f"Yazılım OpenGL uygulanamadı ({e}). Java klasörü yazılamıyor olabilir.", "warn")


GL_ERR = re.compile(r"GLFW error|OpenGL|WGL|pixel format|opengl32|GL_INVALID|Failed to create window", re.I)

# ---------------------------------------------------------------- indirme / kurulum
def download(url, dest: Path, label="", sha256=None, retries=3):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    last = None
    for attempt in range(retries):
        try:
            with requests.get(url, stream=True, timeout=30, allow_redirects=True) as r:
                r.raise_for_status()
                total = int(r.headers.get("content-length", 0))
                got = 0
                t0 = time.time()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 16):
                        f.write(chunk)
                        got += len(chunk)
                        if total:
                            sp = got / max(0.1, time.time() - t0) / 1048576
                            progress(got / total, f"{label} {got // 1048576}/{total // 1048576} MB · {sp:.1f} MB/s")
            if sha256 and hashlib.sha256(tmp.read_bytes()).hexdigest() != sha256:
                tmp.unlink(missing_ok=True)
                raise RuntimeError("Hash uyuşmadı, dosya silindi.")
            os.replace(tmp, dest)
            return
        except Exception as e:
            last = e
            tmp.unlink(missing_ok=True)
            if attempt < retries - 1:
                log(f"İndirme tekrar deneniyor ({attempt + 2}/{retries})...", "warn")
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"İndirilemedi: {last}")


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


_java_cache = {"t": 0, "v": []}


def java_major(home: Path) -> int:
    try:
        s = (home / "release").read_text(errors="ignore")
        v = re.search(r'JAVA_VERSION="([^"]+)"', s).group(1)
        return int(v.split(".")[1]) if v.startswith("1.") else int(re.split(r"[.\-+_]", v)[0])
    except Exception:
        return 0


def list_javas(force=False):
    if not force and time.time() - _java_cache["t"] < 5:
        return _java_cache["v"]
    found = {}
    for base in (MC / "java", MC / "runtime"):
        if base.exists():
            for exe in base.rglob(f"bin/{JAVA_EXE}"):
                m = java_major(exe.parent.parent)
                if m:
                    found[str(exe)] = m
    jh = os.environ.get("JAVA_HOME")
    if jh and (Path(jh) / "bin" / JAVA_EXE).exists():
        m = java_major(Path(jh))
        if m:
            found[str(Path(jh) / "bin" / JAVA_EXE)] = m
    v = [{"major": m, "path": p} for p, m in sorted(found.items(), key=lambda x: x[1])]
    _java_cache.update(t=time.time(), v=v)
    return v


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
        safe_extract(z, MC / "java")
    zp.unlink(missing_ok=True)
    list_javas(True)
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
        self.score = total_ram_mb() // 64 + (os.cpu_count() or 1) * 40 + avail_ram_mb() // 32
        self.mode, self.addr, self.ver = "client", "", ""
        self.peers_d = {}
        self.lock = threading.Lock()
        self.run = True

    def start(self):
        threading.Thread(target=self._send, daemon=True).start()
        threading.Thread(target=self._recv, daemon=True).start()

    def rename(self, name):
        self.name = (name or "PC").replace("|", "_")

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
                self.peers_d[ip] = {"ip": ip, "name": f[1][:24], "score": sc, "mode": f[3], "addr": f[4][:64],
                                    "ver": f[5][:32], "t": time.time()}

    def peers(self):
        with self.lock:
            return [p for p in self.peers_d.values() if time.time() - p["t"] < 6]

    def leader(self):
        best_ip, best_sc = self.ip, self.score
        for p in self.peers():
            if p["score"] > best_sc or (p["score"] == best_sc and ipnum(p["ip"]) < ipnum(best_ip)):
                best_ip, best_sc = p["ip"], p["score"]
        return best_ip

    def host_peer(self):
        for p in self.peers():
            if p["mode"] == "host" and p["addr"]:
                return p
        return None

    def host_addr(self):
        if self.mode == "host":
            return self.addr
        p = self.host_peer()
        return p["addr"] if p else ""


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

# ---------------------------------------------------------------- bağlantı durumu (okul engeli tespiti)
CONN = {}


def conn_loop():
    while True:
        res = {}
        for name, host in CONFIG["check_hosts"].items():
            res[name] = tcp_check(host, 443, 3)
        if res != CONN:
            CONN.clear(); CONN.update(res)
            emit("conn", conn=res)
        time.sleep(45)


# ---------------------------------------------------------------- sunucu (Paper) + dünya eşitleme
SERVER = {"proc": None, "ver": ""}
SYNC = {"httpd": None, "last": 0, "from": "", "cache": (0, None)}
WORLD_DIRS = ("world", "world_nether", "world_the_end")


def server_alive():
    p = SERVER["proc"]
    return p is not None and p.poll() is None


def server_cmd(cmd: str):
    p = SERVER["proc"]
    if p is not None and p.poll() is None and p.stdin:
        try:
            p.stdin.write((cmd.replace("\n", " ").replace("\r", " ") + "\n").encode("utf-8"))
            p.stdin.flush()
            return True
        except Exception:
            pass
    return False


def zip_worlds(ver: str, dest: Path):
    d = ROOT / "servers" / ver
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for w in WORLD_DIRS:
            wd = d / w
            if wd.exists():
                for f in wd.rglob("*"):
                    if f.is_file() and f.name != "session.lock":
                        try:
                            z.write(f, f.relative_to(d))
                        except Exception:
                            pass


class SyncHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send_file(self, path: Path):
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(path.stat().st_size))
        self.end_headers()
        with open(path, "rb") as f:
            shutil.copyfileobj(f, self.wfile)

    def do_GET(self):
        ver = SERVER["ver"]
        if not server_alive() or not safe_id(ver):
            self.send_error(404)
            return
        try:
            if self.path == "/info":
                body = json.dumps({"ver": ver}).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body)
            elif self.path == "/paper.jar" and (ROOT / "servers" / ver / "paper.jar").exists():
                self._send_file(ROOT / "servers" / ver / "paper.jar")
            elif self.path == "/world.zip":
                ts, cached = SYNC["cache"]
                if not cached or time.time() - ts > 60 or not Path(cached).exists():
                    server_cmd("save-off"); server_cmd("save-all flush")
                    time.sleep(4)
                    out = Path(tempfile.gettempdir()) / f"mcl-world-{os.getpid()}.zip"
                    zip_worlds(ver, out)
                    server_cmd("save-on")
                    SYNC["cache"] = (time.time(), str(out))
                    cached = str(out)
                self._send_file(Path(cached))
            else:
                self.send_error(404)
        except Exception:
            pass


def start_sync_server():
    if SYNC["httpd"]:
        return
    try:
        h = ThreadingHTTPServer(("0.0.0.0", SYNC_PORT), SyncHandler)
        SYNC["httpd"] = h
        threading.Thread(target=h.serve_forever, daemon=True).start()
    except Exception as e:
        log(f"Dünya eşitleme sunucusu açılamadı: {e}", "warn")


def stop_sync_server():
    h = SYNC["httpd"]
    if h:
        try:
            h.shutdown(); h.server_close()
        except Exception:
            pass
        SYNC["httpd"] = None


def pull_world(peer):
    """Standby PC: sunucudan dünyayı ve paper.jar'ı çeker."""
    ver, ip = peer["ver"], peer["ip"]
    if not safe_id(ver):
        return
    d = ROOT / "servers" / ver
    d.mkdir(parents=True, exist_ok=True)
    base = f"http://{ip}:{SYNC_PORT}"
    if not (d / "paper.jar").exists():
        download(base + "/paper.jar", d / "paper.jar", "Paper (ağdan)", retries=1)
    tmp = d / "world-sync.zip"
    download(base + "/world.zip", tmp, "Dünya (ağdan)", retries=1)
    if (d / "world").exists():
        BACKUPS.mkdir(exist_ok=True)
        old = BACKUPS / f"world-oncesi-{ver}-{datetime.now():%Y%m%d-%H%M%S}"
        old.mkdir(parents=True, exist_ok=True)
        for w in WORLD_DIRS:
            if (d / w).exists():
                shutil.move(str(d / w), str(old / w))
        for stale in sorted(BACKUPS.glob("world-oncesi-*"))[:-3]:   # sadece son 3 kopya kalsın
            shutil.rmtree(stale, ignore_errors=True)
    with zipfile.ZipFile(tmp) as z:
        safe_extract(z, d)
    tmp.unlink(missing_ok=True)
    SYNC["last"] = int(time.time()); SYNC["from"] = ip
    log(f"Dünya {ip} üzerinden eşitlendi.", "ok")


def start_server(ver: str):
    if not safe_id(ver):
        raise RuntimeError("Geçersiz sürüm adı.")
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
    if SETTINGS["eula"] or (d / "eula.txt").exists():
        (d / "eula.txt").write_text("eula=true\n")
    major = required_java(ver) if (MC / "versions" / ver).exists() else guess_java_for(ver)
    java = ensure_java(major)
    SERVER["proc"] = subprocess.Popen([str(java), f"-Xmx{SETTINGS['ram']}M", "-jar", "paper.jar", "nogui"],
                                      cwd=str(d), creationflags=NOWIN, stdin=subprocess.PIPE,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    SERVER["ver"] = ver
    NET.set_host(f"{NET.ip}:25565", ver)
    start_sync_server()
    log(f"Sunucu başlatıldı: {NET.ip}:25565", "ok")


def stop_server():
    if server_alive():
        server_cmd("stop")
        try:
            SERVER["proc"].wait(timeout=8)
        except Exception:
            SERVER["proc"].terminate()
    SERVER["proc"] = None
    NET.clear_host()
    stop_sync_server()


def failover_loop():
    missing, last_pull = 0, 0
    while True:
        time.sleep(3)
        if SERVER["proc"] is not None and not server_alive():
            SERVER["proc"] = None
            NET.clear_host(); stop_sync_server()
            log("Sunucu kapandı.", "warn")
            emit("refresh")
        if not SETTINGS["auto_on"] or not SETTINGS["auto_ver"] or server_alive() or BUSY["on"]:
            missing = 0
            continue
        hp = NET.host_peer()
        if hp:
            missing = 0
            if time.time() - last_pull > 300:           # 5 dakikada bir dünyayı eşitle
                last_pull = time.time()
                try:
                    pull_world(hp)
                    emit("refresh")
                except Exception as e:
                    log(f"Dünya eşitlenemedi: {e}", "warn")
            continue
        missing += 1
        if missing >= 3 and NET.leader() == NET.ip:
            missing = 0
            if not SETTINGS["eula"]:
                continue
            log("[otomatik] Ağda sunucu yok, bu PC lider seçildi, sunucu açılıyor...", "warn")
            try:
                start_server(SETTINGS["auto_ver"])
                toast("Sunucu bu PC'de devralındı", "ok")
                emit("refresh")
            except Exception as e:
                log(f"Otomatik sunucu hatası: {e}", "err")


# ---------------------------------------------------------------- oyun
BUSY = {"on": False}
_busy_lock = threading.Lock()
GAME = {"proc": None, "ver": "", "t0": 0, "log": None}


def game_alive():
    p = GAME["proc"]
    return p is not None and p.poll() is None


def run_bg(fn, *args):
    with _busy_lock:
        if BUSY["on"]:
            toast("Başka bir işlem sürüyor, bekle.", "warn")
            return {"ok": False}
        BUSY["on"] = True

    def work():
        emit("busy", on=True)
        try:
            fn(*args)
        except Exception as e:
            log(f"Hata: {e}", "err")
            toast(str(e)[:160], "err")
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


def watch_game(proc, vid, account, logpath):
    t0 = time.time()
    code = proc.wait()
    secs = int(time.time() - t0)
    st = SETTINGS["stats"]
    st["seconds"] += secs
    st["per_version"][vid] = st["per_version"].get(vid, 0) + secs
    save_settings()
    tail = ""
    try:
        tail = "\n".join(Path(logpath).read_text(errors="ignore").splitlines()[-25:])
    except Exception:
        pass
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
        addr = NET.host_addr()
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
    LOGS.mkdir(exist_ok=True)
    logpath = LOGS / f"oyun-{datetime.now():%Y%m%d-%H%M%S}.log"
    for old in sorted(LOGS.glob("oyun-*.log"))[:-10]:
        old.unlink(missing_ok=True)
    lf = open(logpath, "wb")
    soft = bool(SETTINGS.get("soft_gl")) and mesa_available()
    apply_mesa(java, soft)
    env = os.environ.copy()
    if soft:
        env.update(GALLIUM_DRIVER="llvmpipe", MESA_GL_VERSION_OVERRIDE="4.5COMPAT", MESA_GLSL_VERSION_OVERRIDE="450",
                   LP_NUM_THREADS=str(max(2, (os.cpu_count() or 4) // 2)))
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


def dir_size(p: Path) -> int:
    n = 0
    try:
        for f in p.rglob("*"):
            if f.is_file():
                n += f.stat().st_size
    except Exception:
        pass
    return n


# ---------------------------------------------------------------- JS'e açılan API
class Api:
    def get_state(self):
        tr = total_ram_mb()
        rec = max(2048, min(8192, (tr // 2) // 256 * 256))
        return {"accounts": SETTINGS["accounts"], "account": SETTINGS["account"], "ram": SETTINGS["ram"],
                "last_version": SETTINGS["last_version"], "manual_server": SETTINGS["manual_server"],
                "auto_on": SETTINGS["auto_on"], "auto_ver": SETTINGS["auto_ver"], "eula": SETTINGS["eula"],
                "pins": SETTINGS["pins"], "accent": SETTINGS["accent"], "calm": SETTINGS["calm"],
                "stats": SETTINGS["stats"], "root": str(ROOT), "busy": BUSY["on"], "log": LOG_LINES[-80:],
                "total_ram": tr, "rec_ram": rec, "game": {"running": game_alive(), "version": GAME["ver"]},
                "conn": CONN, "version": VERSION, "soft_gl": SETTINGS["soft_gl"], "mesa": mesa_available()}

    def add_account(self, name):
        name = (name or "").strip()
        if not valid_name(name):
            return {"ok": False, "error": "Kullanıcı adı 3-16 karakter olmalı (harf, rakam, _)."}
        if name not in SETTINGS["accounts"]:
            SETTINGS["accounts"].append(name)
        SETTINGS["account"] = name
        NET.rename(name)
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
        NET.rename(name)
        save_settings()
        return {"ok": True}

    def set_ram(self, mb):
        SETTINGS["ram"] = max(512, int(mb))
        save_settings()
        return {"ok": True}

    def set_pref(self, key, value):
        if key == "accent" and re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
            SETTINGS["accent"] = value
        elif key == "calm":
            SETTINGS["calm"] = bool(value)
        elif key == "soft_gl":
            SETTINGS["soft_gl"] = bool(value) and mesa_available()
        save_settings()
        return {"ok": True}

    def toggle_pin(self, vid):
        if vid in SETTINGS["pins"]:
            SETTINGS["pins"].remove(vid)
        elif safe_id(vid):
            SETTINGS["pins"].append(vid)
        save_settings()
        return {"ok": True, "pins": SETTINGS["pins"]}

    def get_versions(self, refresh=False):
        remote, online = remote_releases(bool(refresh))
        loc = local_versions()
        per = SETTINGS["stats"]["per_version"]
        rows = [{"id": v, "type": "fabric" if v.startswith("fabric-loader") else "local",
                 "installed": is_installed(v), "secs": per.get(v, 0)} for v in loc]
        n = 0
        for r in remote:
            if r["type"] == "release" and r["id"] not in loc and n < 60:
                rows.append({"id": r["id"], "type": "release", "installed": False, "secs": 0})
                n += 1
        return {"versions": rows, "online": online, "pins": SETTINGS["pins"]}

    def version_info(self, vid):
        vid = (vid or "").strip()
        if not safe_id(vid):
            return {"valid": False}
        has = vjson(vid) is not None
        need = required_java(vid) if has else None
        return {"valid": True, "installed": is_installed(vid) and has, "java": need,
                "java_ok": bool(find_java(need)) if need else None,
                "fabric": vid.startswith("fabric-loader"), "running": game_alive() and GAME["ver"] == vid}

    def install(self, vid):
        vid = (vid or "").strip()
        if not safe_id(vid):
            return {"ok": False}
        SETTINGS["last_version"] = vid
        save_settings()
        return run_bg(lambda: (log(f"{vid} kuruluyor..."), install_version(vid), log(f"{vid} hazır.", "ok"),
                               toast(f"{vid} hazır", "ok")))

    def install_fabric(self, vid):
        vid = (vid or "").strip()
        if not safe_id(vid):
            return {"ok": False, "error": "Önce geçerli bir sürüm yaz."}

        def job():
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

        return run_bg(job)

    def delete_version(self, vid):
        if not safe_id(vid) or game_alive():
            return {"ok": False}
        shutil.rmtree(MC / "versions" / vid, ignore_errors=True)
        if vid in SETTINGS["pins"]:
            SETTINGS["pins"].remove(vid)
        save_settings()
        log(f"{vid} silindi.", "warn")
        return {"ok": True}

    def get_javas(self):
        return {"installed": list_javas(True), "available": [8, 17, 21, 25]}

    def install_java(self, major):
        m = int(major)
        return run_bg(lambda: (install_java(m), toast(f"Java {m} hazır", "ok")))

    def play(self, vid, account, mode, ip):
        vid = (vid or "").strip()
        SETTINGS["last_version"] = vid
        if valid_name(account):
            if account not in SETTINGS["accounts"]:
                SETTINGS["accounts"].append(account)
            SETTINGS["account"] = account
            NET.rename(account)
        save_settings()
        return run_bg(do_play, vid, (account or "").strip(), mode, ip or "")

    def kill_game(self):
        if game_alive():
            GAME["proc"].terminate()
        return {"ok": True}

    def get_net(self):
        hp = NET.host_peer()
        return {"ip": NET.ip, "score": NET.score, "leader": NET.leader(), "is_leader": NET.leader() == NET.ip,
                "peers": [{k: p[k] for k in ("ip", "name", "score", "mode", "addr", "ver")} for p in NET.peers()],
                "host_addr": NET.host_addr(), "conn": CONN,
                "server": {"running": server_alive(), "ver": SERVER["ver"], "addr": f"{NET.ip}:25565"},
                "sync": {"last": SYNC["last"], "from": SYNC["from"], "serving": SYNC["httpd"] is not None}}

    def test_host(self):
        a = NET.host_addr()
        if not a:
            return {"ok": False, "msg": "Ağda sunucu yok."}
        h, p = split_addr(a)
        t0 = time.time()
        ok = tcp_check(h, p, 3)
        return {"ok": ok, "msg": f"{a} " + (f"cevap verdi ({int((time.time() - t0) * 1000)} ms)" if ok else "cevap vermiyor")}

    def accept_eula(self):
        SETTINGS["eula"] = True
        save_settings()
        return {"ok": True}

    def server_start(self, ver):
        ver = (ver or "").strip()
        if not safe_id(ver):
            return {"ok": False, "error": "Sunucu sürümünü yaz (örn 1.21.1)."}
        if server_alive():
            return {"ok": False, "error": "Sunucu zaten çalışıyor."}
        if not SETTINGS["eula"] and not (ROOT / "servers" / ver / "eula.txt").exists():
            return {"ok": False, "need_eula": True}
        return run_bg(lambda: (start_server(ver), toast("Sunucu başlatıldı", "ok")))

    def server_stop(self):
        threading.Thread(target=stop_server, daemon=True).start()
        log("Sunucu durduruluyor...", "warn")
        return {"ok": True}

    def server_log(self):
        v = SERVER["ver"]
        if not v:
            return {"lines": []}
        p = ROOT / "servers" / v / "logs" / "latest.log"
        try:
            return {"lines": p.read_text(errors="ignore").splitlines()[-60:]}
        except Exception:
            return {"lines": []}

    def server_command(self, cmd):
        cmd = (cmd or "").strip()
        return {"ok": bool(cmd) and server_cmd(cmd)}

    def set_auto(self, on, ver):
        ver = (ver or "").strip()
        if on and not safe_id(ver):
            return {"ok": False, "error": "Önce sunucu sürümünü yaz."}
        if on and not SETTINGS["eula"]:
            return {"ok": False, "need_eula": True}
        SETTINGS["auto_on"] = bool(on)
        if on:
            SETTINGS["auto_ver"] = ver
        save_settings()
        return {"ok": True}

    def open_firewall(self):
        if not IS_WIN:
            return {"ok": False}
        cmd = ('/c netsh advfirewall firewall add rule name="MC Sunucu" dir=in action=allow protocol=TCP localport=25565 & '
               f'netsh advfirewall firewall add rule name="MC Eslesme" dir=in action=allow protocol=TCP localport={SYNC_PORT} & '
               'netsh advfirewall firewall add rule name="MC Launcher" dir=in action=allow protocol=UDP localport=45678 & pause')
        ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", cmd, None, 1)
        return {"ok": True}

    def open_folder(self, kind="root"):
        paths = {"root": ROOT, "mods": MC / "mods", "saves": MC / "saves", "screenshots": MC / "screenshots",
                 "resourcepacks": MC / "resourcepacks", "logs": LOGS, "backups": BACKUPS, "servers": ROOT / "servers"}
        p = paths.get(kind, ROOT)
        p.mkdir(parents=True, exist_ok=True)
        if IS_WIN:
            os.startfile(str(p))
        return {"ok": True}

    def backup(self):
        return run_bg(do_backup)

    def disk_usage(self):
        return {"total": fmt_size(dir_size(MC)), "servers": fmt_size(dir_size(ROOT / "servers")),
                "backups": fmt_size(dir_size(BACKUPS)), "logs": fmt_size(dir_size(LOGS))}

    def clean_cache(self):
        n = 0
        for f in list(MC.rglob("*.part")) + list(LOGS.glob("oyun-*.log"))[:-3]:
            try:
                f.unlink(); n += 1
            except Exception:
                pass
        CACHE_FILE.unlink(missing_ok=True)
        log(f"{n} geçici dosya temizlendi.", "ok")
        return {"ok": True, "n": n}


def main():
    global WINDOW, NET
    import webview
    NET = Net(SETTINGS["account"] or "PC")
    NET.start()
    threading.Thread(target=failover_loop, daemon=True).start()
    threading.Thread(target=conn_loop, daemon=True).start()
    WINDOW = webview.create_window("MC Launcher", url=str(res_dir() / "ui" / "index.html"), js_api=Api(),
                                   width=1160, height=740, min_size=(980, 640), background_color="#0a0c18")

    def on_closed():
        try:
            stop_server()
        except Exception:
            pass

    WINDOW.events.closed += on_closed
    webview.start()


if __name__ == "__main__":
    main()
