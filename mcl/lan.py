# -*- coding: utf-8 -*-
"""LAN MODÜLÜ: launcher keşfi (oda kodu imzalı), oyunun LAN dünyaları, Paper sunucusu,
dünya + mod paketi eşitleme, sunucu düşerse devralma.

Tüm ağ kodu burada. Okulda bağlantı sorunu olursa bakılacak yer burası.
"""
import socket, struct, tempfile, ipaddress
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import unquote
from .base import *
from .java import ensure_java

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


def room_sig(key: str, payload: str) -> str:
    return hmac.new(key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:24]


LAN_WORLDS = {}


def lan_loop():
    """Minecraft'ın kendi 'LAN'a Aç' yayınını (224.0.2.60:4445) dinler."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("", 4445))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, struct.pack("4s4s", socket.inet_aton("224.0.2.60"), socket.inet_aton("0.0.0.0")))
    except Exception:
        pass
    s.settimeout(1)
    pat = re.compile(r"\[MOTD\](.{0,80}?)\[/MOTD\]\[AD\](\d{2,5})\[/AD\]", re.S)
    while True:
        try:
            data, (ip, _) = s.recvfrom(1024)
        except Exception:
            continue
        m = pat.search(data.decode("utf-8", "ignore"))
        if m:
            LAN_WORLDS[ip] = {"ip": ip, "motd": re.sub(r"§.", "", m.group(1))[:60], "port": int(m.group(2)), "t": time.time()}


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
        self.key = SETTINGS.get("room", "")
        self.rejected = 0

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
            body = f"{self.name}|{self.score}|{self.mode}|{self.addr}|{self.ver}"
            if self.key:
                msg = f"MCL2|{body}|{room_sig(self.key, body)}".encode()
            else:
                msg = f"MCL1|{body}".encode()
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
            if f and f[0] == "MCL2" and len(f) == 7 and self.key:
                body = "|".join(f[1:6])
                if not hmac.compare_digest(room_sig(self.key, body), f[6]):
                    self.rejected += 1                     # yanlış oda kodu / sahte paket
                    continue
                f = ["MCL1"] + f[1:6]
            elif f and f[0] == "MCL1" and len(f) == 6 and not self.key:
                pass
            else:
                if f and f[0] in ("MCL1", "MCL2"):
                    self.rejected += 1                     # oda kodu uyuşmuyor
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



def init_net(name: str):
    """Ağ keşfini başlatır (GUI/web/CLI başlarken bir kez çağrılır)."""
    if STATE.net is None:
        STATE.net = Net(name or "PC")
        STATE.net.start()
    return STATE.net


def net_rename(name: str):
    if STATE.net:
        STATE.net.rename(name)


# ---------------------------------------------------------------- sunucu + eşitleme durumu
SERVER = {"proc": None, "ver": ""}


SYNC = {"httpd": None, "last": 0, "from": "", "cache": (0, None)}


WORLD_DIRS = ("world", "world_nether", "world_the_end")


SHARE = {"on": False}


MOD_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+\-()\[\] ]{0,118}\.jar")


_modhash = {}


def mods_manifest():
    d = MC / "mods"
    files = []
    for f in sorted(d.glob("*.jar")) if d.exists() else []:
        if not MOD_NAME.fullmatch(f.name):
            continue
        st = f.stat()
        stamp = (st.st_mtime_ns, st.st_size)
        c = _modhash.get(str(f))
        if not c or c[0] != stamp:
            c = (stamp, sha512_file(f))
            _modhash[str(f)] = c
        files.append({"file": f.name, "size": st.st_size, "sha512": c[1]})
    return {"version": SETTINGS.get("last_version", ""), "host": STATE.net.name if STATE.net else "", "mods": files}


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

    def _send_json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        key = SETTINGS.get("room", "")
        tok = self.headers.get("X-MCL-Token", "")
        if not key or not hmac.compare_digest(tok, room_sig(key, "sync")):
            self.send_error(403)                         # oda kodu yoksa ya da yanlışsa hiçbir şey verilmez
            return
        try:
            if SHARE["on"] and self.path == "/mods.json":
                self._send_json(mods_manifest())
                return
            if SHARE["on"] and self.path.startswith("/mods/"):
                name = unquote(self.path[6:])
                f = MC / "mods" / name
                if MOD_NAME.fullmatch(name) and Path(name).name == name and f.is_file():
                    self._send_file(f)
                else:
                    self.send_error(404)
                return
            ver = SERVER["ver"]
            if not server_alive() or not safe_id(ver):
                self.send_error(404)
                return
            if self.path == "/info":
                self._send_json({"ver": ver})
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



# ---------------------------------------------------------------- mod paketi eşitleme (istemci tarafı)
def private_ip(ip: str) -> str:
    """Sadece yerel ağ adreslerine bağlanılır (internete istek atılmasın)."""
    a = ipaddress.ip_address((ip or "").strip())
    if not (a.is_private or a.is_loopback or a.is_link_local):
        raise RuntimeError("Sadece yerel ağ (LAN) adreslerine bağlanılır.")
    return str(a)


def fetch_mod_manifest(ip: str):
    key = SETTINGS.get("room", "")
    if not key:
        raise RuntimeError("Önce Güvenlik sayfasından aynı oda kodunu ayarla.")
    ip = private_ip(ip)
    try:
        r = requests.get(f"http://{ip}:{SYNC_PORT}/mods.json", headers={"X-MCL-Token": room_sig(key, "sync")}, timeout=8)
    except requests.RequestException:
        raise RuntimeError(f"{ip} cevap vermiyor. O PC'de 'Mod paketimi paylaş' açık mı? Güvenlik duvarı izni var mı?")
    if r.status_code == 403:
        raise RuntimeError("Oda kodu uyuşmuyor.")
    if r.status_code == 404:
        raise RuntimeError("O PC mod paylaşmıyor (paylaşımı açmalı).")
    r.raise_for_status()
    m = r.json()
    mods = []
    for e in (m.get("mods") or [])[:300]:
        if (isinstance(e, dict) and MOD_NAME.fullmatch(str(e.get("file", ""))) and re.fullmatch(r"[0-9a-f]{128}", str(e.get("sha512", "")))
                and isinstance(e.get("size"), int) and 0 < e["size"] <= 300 * 2**20):
            mods.append({"file": e["file"], "sha512": e["sha512"], "size": e["size"]})
    return {"version": str(m.get("version", ""))[:64], "host": str(m.get("host", ""))[:24], "mods": mods}


def mods_plan(ip: str):
    m = fetch_mod_manifest(ip)
    d = MC / "mods"
    local = {f.name: sha512_file(f) for f in sorted(d.glob("*.jar"))} if d.exists() else {}
    have = set(local.values())
    host_hashes = {e["sha512"] for e in m["mods"]}
    host_names = {e["file"] for e in m["mods"]}
    add, same = [], 0
    for e in m["mods"]:
        if e["sha512"] in have:
            same += 1
        else:
            add.append({"file": e["file"], "size": e["size"], "replace": e["file"] in local})
    extra = [n for n, h in local.items() if h not in host_hashes and n not in host_names]
    return {"version": m["version"], "host": m["host"], "add": add, "extra": extra, "same": same,
            "total_mb": round(sum(e["size"] for e in m["mods"] if e["sha512"] not in have) / 1048576, 1)}


def do_mods_apply(ip: str, remove_extra: bool):
    m = fetch_mod_manifest(ip)
    plan = mods_plan(ip)
    ip = private_ip(ip)
    hdr = {"X-MCL-Token": room_sig(SETTINGS["room"], "sync")}
    d = MC / "mods"
    d.mkdir(parents=True, exist_ok=True)
    want = {a["file"] for a in plan["add"]}
    for i, e in enumerate(m["mods"]):
        if e["file"] not in want:
            continue
        log(f"Mod alınıyor: {e['file']}")
        download(f"http://{ip}:{SYNC_PORT}/mods/{requests.utils.quote(e['file'])}", d / e["file"], e["file"],
                 retries=2, headers=hdr, sha512=e["sha512"])
        if not zipfile.is_zipfile(d / e["file"]):
            (d / e["file"]).unlink(missing_ok=True)
            raise RuntimeError(f"{e['file']} geçerli bir jar değil, silindi.")
    moved = 0
    if remove_extra and plan["extra"]:
        bak = ROOT / "mods-yedek" / datetime.now().strftime("%Y%m%d-%H%M%S")
        bak.mkdir(parents=True, exist_ok=True)
        for n in plan["extra"]:
            if (d / n).exists():
                shutil.move(str(d / n), str(bak / n))
                moved += 1
    log(f"Mod eşitleme bitti: {len(want)} eklendi/güncellendi" + (f", {moved} fazla mod mods-yedek klasörüne taşındı" if moved else "") +
        (f". Host sürümü: {m['version']}" if m["version"] else "."), "ok")
    toast("Mod paketi eşitlendi", "ok")



# ---------------------------------------------------------------- eşitleme sunucusu, dünya çekme, Paper sunucusu
def start_sync_server():
    if SYNC["httpd"]:
        return
    try:
        h = ThreadingHTTPServer(("0.0.0.0", SYNC_PORT), SyncHandler)
        SYNC["httpd"] = h
        threading.Thread(target=h.serve_forever, daemon=True).start()
    except Exception as e:
        log(f"Dünya eşitleme sunucusu açılamadı: {e}", "warn")


def stop_sync_server(force=False):
    if SHARE["on"] and not force:
        return                                        # mod paylaşımı açıkken sunucu kapanmasın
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
    key = SETTINGS.get("room", "")
    if not key:
        raise RuntimeError("Dünya eşitleme için Güvenlik sayfasında bir oda kodu ayarlamalısın.")
    hdr = {"X-MCL-Token": room_sig(key, "sync")}
    d = ROOT / "servers" / ver
    d.mkdir(parents=True, exist_ok=True)
    base = f"http://{ip}:{SYNC_PORT}"
    if not (d / "paper.jar").exists():
        download(base + "/paper.jar", d / "paper.jar", "Paper (ağdan)", retries=1, headers=hdr)
    tmp = d / "world-sync.zip"
    download(base + "/world.zip", tmp, "Dünya (ağdan)", retries=1, headers=hdr)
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
    STATE.net.set_host(f"{STATE.net.ip}:25565", ver)
    start_sync_server()
    log(f"Sunucu başlatıldı: {STATE.net.ip}:25565", "ok")


def stop_server():
    if server_alive():
        server_cmd("stop")
        try:
            SERVER["proc"].wait(timeout=8)
        except Exception:
            SERVER["proc"].terminate()
    SERVER["proc"] = None
    STATE.net.clear_host()
    stop_sync_server()


def failover_loop():
    missing, last_pull = 0, 0
    while True:
        time.sleep(3)
        if SERVER["proc"] is not None and not server_alive():
            SERVER["proc"] = None
            STATE.net.clear_host(); stop_sync_server()
            log("Sunucu kapandı.", "warn")
            emit("refresh")
        if not SETTINGS["auto_on"] or not SETTINGS["auto_ver"] or server_alive() or BUSY["on"]:
            missing = 0
            continue
        hp = STATE.net.host_peer()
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
        if missing >= 3 and STATE.net.leader() == STATE.net.ip:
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

