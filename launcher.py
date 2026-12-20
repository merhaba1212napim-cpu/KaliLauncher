#!/usr/bin/env python3
"""MC Launcher (Python). Orijinal C++ launcher'ın özellikleri:
hesaplar, sürüm ve Java indirme, LAN keşfi (UDP 45678), lider seçimi,
Paper sunucusu ve otomatik devralma.
Çalıştır: python3 launcher.py  ->  tarayıcıda http://127.0.0.1:8765
"""
import ctypes
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import struct
import subprocess
import tarfile
import threading
import time
import uuid
import webbrowser
import zipfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
MC = ROOT / "minecraft"          # .minecraft ile aynı yapı (versions, libraries, assets, java)
UI = ROOT / "ui" / "index.html"
SETTINGS_FILE = ROOT / "settings.json"
WEB_PORT = 8765
LAN_PORT = 45678
IS_ANDROID = "ANDROID_ROOT" in os.environ   # Termux
OS = "windows" if platform.system() == "Windows" else "linux"
ADOPT = "https://api.adoptium.net/v3/binary/latest/{v}/ga/{os}/x64/jdk/hotspot/normal/eclipse"

# config.json varsa orijinal launcher'ın adreslerini kullan
CFG = {
    "manifest": "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json",
    "assets": "https://resources.download.minecraft.net",
    "paper": "https://api.papermc.io/v2/projects/paper",
    "java": {},
}
try:
    _c = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    CFG["manifest"] = _c.get("version_manifest", CFG["manifest"])
    CFG["assets"] = _c.get("assets_url", CFG["assets"])
    CFG["paper"] = _c.get("paper_api", CFG["paper"])
    CFG["java"] = {int(k): v for k, v in _c.get("java", {}).items()}
except Exception:
    pass

# settings.json: orijinal launcher ile aynı anahtarlar
SET = {"accounts": [], "selected": 0, "ram": 2048, "last_version": "",
       "manual_server": "", "auto_ver": "", "auto_on": False}
S = {"busy": False, "pct": 0.0, "msg": "Hazır", "log": deque(maxlen=400),
     "server": None, "server_ver": "", "manifest": []}
lock = threading.RLock()


# ---------- yardımcılar ----------
def say(msg):
    with lock:
        S["log"].append(msg)


def progress(pct=None, msg=None):
    with lock:
        if pct is not None:
            S["pct"] = pct
        if msg is not None:
            S["msg"] = msg


def valid_name(n):
    return bool(re.fullmatch(r"[A-Za-z0-9_]{3,16}", n or ""))


def load_settings():
    try:
        j = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        for k in SET:
            SET[k] = j.get(k, SET[k])
    except Exception:
        pass


def save_settings():
    SETTINGS_FILE.write_text(json.dumps(SET, ensure_ascii=False, indent=2), encoding="utf-8")


def http_bytes(url):
    req = Request(url, headers={"User-Agent": "MCLauncher/2.0"})
    with urlopen(req, timeout=60) as r:
        return r.read()


def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url, dest, sha1=None):
    dest = Path(dest)
    if dest.exists() and (not sha1 or sha1_of(dest) == sha1):
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = http_bytes(url)
    if sha1 and hashlib.sha1(data).hexdigest() != sha1:
        raise IOError(f"SHA1 uyuşmadı: {url}")
    dest.write_bytes(data)


def run_parallel(tasks, base, span):
    total = len(tasks)
    done = 0

    def work(t):
        url, dest, sha = t
        download(url, dest, sha)

    with ThreadPoolExecutor(max_workers=8) as ex:
        for _ in ex.map(work, tasks):
            done += 1
            if done % 25 == 0 or done == total:
                progress(base + span * done / max(total, 1), f"İndiriliyor {done}/{total}")


def pipe_log(proc, prefix):
    for line in proc.stdout:
        say(prefix + line.rstrip())


def offline_uuid(nick):
    return uuid.UUID(bytes=hashlib.md5(f"OfflinePlayer:{nick}".encode()).digest(), version=3).hex


def tcp_check(addr, timeout=2.5):
    host, _, port = addr.partition(":")
    try:
        with socket.create_connection((host, int(port or 25565)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


# ---------- kurallar (Mojang rules) ----------
def rules_ok(rules, feats):
    if not rules:
        return True
    allowed = False
    for r in rules:
        if "os" in r and r["os"].get("name") != OS:
            continue
        if "features" in r and any(bool(feats.get(k, False)) != v for k, v in r["features"].items()):
            continue
        allowed = r["action"] == "allow"
    return allowed


def expand(items, feats):
    out = []
    for it in items:
        if isinstance(it, str):
            out.append(it)
        elif rules_ok(it.get("rules"), feats):
            v = it["value"]
            out.extend(v if isinstance(v, list) else [v])
    return out


# ---------- sürümler ----------
def load_manifest(force=False):
    cache = MC / "manifest.json"
    if S["manifest"] and not force:
        return True
    try:
        data = http_bytes(CFG["manifest"]).decode("utf-8")
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(data, encoding="utf-8")
    except Exception:
        if not cache.exists():
            return False
        data = cache.read_text(encoding="utf-8")
    with lock:
        S["manifest"] = json.loads(data)["versions"]
    return True


def installed_versions():
    d = MC / "versions"
    if not d.exists():
        return []
    return sorted(p.name for p in d.iterdir() if (p / f"{p.name}.json").exists())


def is_installed(vid):
    return (MC / "versions" / vid / f"{vid}.json").exists() and (MC / "versions" / vid / f"{vid}.jar").exists()


def required_java(vid):
    j = json.loads((MC / "versions" / vid / f"{vid}.json").read_text(encoding="utf-8"))
    return j.get("javaVersion", {}).get("majorVersion", 8)


def install(vid):
    load_manifest()
    entry = next((v for v in S["manifest"] if v["id"] == vid), None)
    if not entry:
        raise RuntimeError(f"Sürüm bulunamadı: {vid}")
    progress(0, f"{vid} hazırlanıyor")
    say(f"[indir] {vid}")
    vj = json.loads(http_bytes(entry["url"]).decode("utf-8"))

    vdir = MC / "versions" / vid
    vdir.mkdir(parents=True, exist_ok=True)
    (vdir / f"{vid}.json").write_text(json.dumps(vj, ensure_ascii=False), encoding="utf-8")
    ensure_java(vj.get("javaVersion", {}).get("majorVersion", 8))

    client = vj["downloads"]["client"]
    progress(3, "Oyun jar'ı indiriliyor")
    download(client["url"], vdir / f"{vid}.jar", client["sha1"])

    tasks, natives = [], []
    for lib in vj["libraries"]:
        if not rules_ok(lib.get("rules"), {}):
            continue
        d = lib.get("downloads", {})
        if "artifact" in d:
            a = d["artifact"]
            tasks.append((a["url"], MC / "libraries" / a["path"], a["sha1"]))
        key = lib.get("natives", {}).get(OS)
        if key:
            c = d.get("classifiers", {}).get(key.replace("${arch}", "64"))
            if c:
                dest = MC / "libraries" / c["path"]
                tasks.append((c["url"], dest, c["sha1"]))
                natives.append(dest)

    progress(5, "Kütüphaneler indiriliyor")
    run_parallel(tasks, 5, 35)

    nd = vdir / "natives"
    nd.mkdir(exist_ok=True)
    for jar in natives:
        with zipfile.ZipFile(jar) as z:
            for n in z.namelist():
                if not n.startswith("META-INF") and not n.endswith("/"):
                    z.extract(n, nd)

    ai = vj["assetIndex"]
    idx = MC / "assets" / "indexes" / f"{ai['id']}.json"
    download(ai["url"], idx, ai["sha1"])
    objs = json.loads(idx.read_text(encoding="utf-8"))["objects"].values()
    atasks = []
    for o in objs:
        h = o["hash"]
        atasks.append((f"{CFG['assets']}/{h[:2]}/{h}", MC / "assets" / "objects" / h[:2] / h, h))
    progress(40, "Assetler indiriliyor")
    run_parallel(atasks, 40, 60)

    progress(100, "Kurulum tamam")
    say(f"[indir] {vid} tamam")


def refresh_task():
    ok = load_manifest(force=True)
    say("Sürüm listesi güncellendi." if ok else "Liste alınamadı (internet yok), önbellek kullanılıyor.")


# ---------- Java ----------
def list_javas():
    base = MC / "java"
    out = []
    if base.exists():
        for p in base.glob("jdk*"):
            try:
                out.append(int(p.name[3:]))
            except ValueError:
                pass
    return sorted(out)


def find_java(major):
    base = MC / "java" / f"jdk{major}"
    if base.exists():
        for p in base.rglob("java*"):
            if p.name in ("java", "java.exe") and p.parent.name == "bin":
                try:
                    os.chmod(p, 0o755)
                except OSError:
                    pass
                return str(p)
    if IS_ANDROID:
        return shutil.which("java") or ""
    return ""


def ensure_java(major):
    found = find_java(major)
    if found:
        return found
    if IS_ANDROID:
        raise RuntimeError("Java yok. Termux'ta: pkg install openjdk-17")
    is_zip = OS == "windows"
    progress(None, f"Java {major} indiriliyor")
    say(f"[java] Java {major} indiriliyor")
    url = CFG["java"].get(major) if is_zip and major in CFG["java"] else None
    url = url or ADOPT.format(v=major, os=OS)
    base = MC / "java" / f"jdk{major}"
    base.mkdir(parents=True, exist_ok=True)
    arc = MC / "java" / f"jdk{major}.{'zip' if is_zip else 'tar.gz'}"
    arc.write_bytes(http_bytes(url))
    if is_zip:
        zipfile.ZipFile(arc).extractall(base)
    else:
        tarfile.open(arc).extractall(base)
    arc.unlink()
    found = find_java(major)
    if not found:
        raise RuntimeError("Java kurulamadı")
    say(f"[java] Java {major} hazır")
    return found


def java_task(major):
    ensure_java(major)


# ---------- oyunu başlatma ----------
def launch(vid, nick, ram, addr):
    vdir = MC / "versions" / vid
    vj = json.loads((vdir / f"{vid}.json").read_text(encoding="utf-8"))
    java = ensure_java(vj.get("javaVersion", {}).get("majorVersion", 8))
    feats = {"has_quick_plays_support": bool(addr), "is_quick_play_multiplayer": bool(addr)}

    cp = [str(MC / "libraries" / l["downloads"]["artifact"]["path"])
          for l in vj["libraries"]
          if rules_ok(l.get("rules"), feats) and "artifact" in l.get("downloads", {})]
    cp.append(str(vdir / f"{vid}.jar"))
    cp_str = os.pathsep.join(cp)

    V = {
        "auth_player_name": nick, "version_name": vid, "game_directory": str(MC),
        "assets_root": str(MC / "assets"), "assets_index_name": vj["assetIndex"]["id"],
        "auth_uuid": offline_uuid(nick), "auth_access_token": "0", "auth_session": "0",
        "auth_xuid": "0", "clientid": "0", "user_type": "legacy",
        "version_type": vj.get("type", "release"),
        "natives_directory": str(vdir / "natives"), "launcher_name": "MCLauncher",
        "launcher_version": "2.0", "classpath": cp_str, "user_properties": "{}",
        "resolution_width": "854", "resolution_height": "480", "quickPlayMultiplayer": addr,
    }

    def sub(s):
        return re.sub(r"\$\{(\w+)\}", lambda m: V.get(m.group(1), m.group(0)), s)

    if "arguments" in vj:
        jvm = [sub(a) for a in expand(vj["arguments"].get("jvm", []), feats)]
        game = [sub(a) for a in expand(vj["arguments"].get("game", []), feats)]
    else:
        jvm = [f"-Djava.library.path={V['natives_directory']}", "-cp", cp_str]
        game = [sub(a) for a in vj.get("minecraftArguments", "").split()]

    if addr and not any("quickPlay" in x for x in game):
        hp = addr.split(":")
        game += ["--server", hp[0], "--port", hp[1] if len(hp) > 1 else "25565"]

    cmd = [java, f"-Xmx{int(ram)}M"] + jvm + [vj["mainClass"]] + game
    say(f"Oyun başlatılıyor: {vid} | {nick}" + (f" | {addr}" if addr else ""))
    p = subprocess.Popen(cmd, cwd=str(MC), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace")
    threading.Thread(target=pipe_log, args=(p, "[oyun] "), daemon=True).start()
    say("Oyun başlatıldı, pencere birkaç saniye içinde açılır.")


def do_play(acc, v, mode, ip):
    if not valid_name(acc):
        say("Hesap adı 3-16 karakter (harf, rakam, _) olmalı. Yaz ve 'Ekle'ye bas.")
        return
    if not v:
        say("Sürüm yaz ya da seç.")
        return
    if not is_installed(v):
        say(f"{v} dosyaları eksik, indiriliyor...")
        install(v)
    ensure_java(required_java(v))

    addr = ""
    if mode == "net":
        addr = net.host_addr()
        if not addr:
            say("Ağda sunucu bulunamadı. 'IP' seçeneğiyle elle gir.")
            return
    elif mode == "ip":
        if not ip:
            say("IP:port yaz.")
            return
        addr = ip
        SET["manual_server"] = ip
        save_settings()
    if addr and not tcp_check(addr):
        say(f"{addr} şu an cevap vermiyor.")
        alt = SET["manual_server"]
        if alt and alt != addr and tcp_check(alt):
            say("Yedek adres kullanılıyor: " + alt)
            addr = alt
    launch(v, acc, SET["ram"], addr)


# ---------- sunucu (Paper) ----------
def guess_java(ver):
    p = ver.split(".")
    if p[0] != "1":
        return 25
    m = int(p[1]) if len(p) > 1 and p[1].isdigit() else 0
    pt = int(p[2]) if len(p) > 2 and p[2].isdigit() else 0
    if m > 20 or (m == 20 and pt >= 5):
        return 21
    if m >= 17:
        return 17
    return 8


def eula_needed(ver):
    return not (ROOT / "servers" / ver / "eula.txt").exists()


def start_paper(ver, ram):
    d = ROOT / "servers" / ver
    d.mkdir(parents=True, exist_ok=True)
    jar = d / "paper.jar"
    if not jar.exists():
        builds = json.loads(http_bytes(f"{CFG['paper']}/versions/{ver}/builds").decode("utf-8")).get("builds") or []
        if not builds:
            raise RuntimeError("Bu sürüm için Paper yok.")
        last = builds[-1]
        app = last["downloads"]["application"]
        url = f"{CFG['paper']}/versions/{ver}/builds/{last['build']}/downloads/{app['name']}"
        say("Paper indiriliyor...")
        data = http_bytes(url)
        if app.get("sha256") and hashlib.sha256(data).hexdigest() != app["sha256"]:
            raise RuntimeError("Paper hash uyuşmadı, indirme iptal edildi.")
        jar.write_bytes(data)
    props = d / "server.properties"
    if not props.exists():
        props.write_text("online-mode=false\nenforce-secure-profile=false\n"
                         "server-port=25565\nmotd=MC Launcher\n", encoding="utf-8")
    (d / "eula.txt").write_text("eula=true\n", encoding="utf-8")

    if (MC / "versions" / ver / f"{ver}.json").exists():
        major = required_java(ver)
    else:
        major = guess_java(ver)
    java = ensure_java(major)
    p = subprocess.Popen([java, f"-Xmx{int(ram)}M", "-jar", "paper.jar", "nogui"], cwd=str(d),
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace")
    threading.Thread(target=pipe_log, args=(p, "[sunucu] "), daemon=True).start()
    return p


def server_alive():
    p = S["server"]
    return p is not None and p.poll() is None


def begin_server(ver):
    if server_alive():
        say("Sunucu zaten çalışıyor.")
        return
    p = start_paper(ver, SET["ram"])
    with lock:
        S["server"] = p
        S["server_ver"] = ver
    net.set_host(f"{net.ip}:25565", ver)
    say(f"Sunucu başlatıldı: {net.ip}:25565")


def stop_server():
    p = S["server"]
    if not server_alive():
        say("Sunucu zaten kapalı.")
        return
    try:
        p.stdin.write("stop\n")
        p.stdin.flush()
        p.wait(timeout=20)
    except Exception:
        p.kill()
    with lock:
        S["server"] = None
    net.clear_host()
    say("Sunucu durduruldu.")


def failover_loop():
    """Ağda sunucu yoksa ve bu PC lider seçildiyse sunucuyu devral."""
    missing = 0
    while True:
        time.sleep(3)
        if S["server"] is not None and not server_alive():
            with lock:
                S["server"] = None
            net.clear_host()
            say("Sunucu kapandı.")
        if not SET["auto_on"] or not SET["auto_ver"] or server_alive() or S["busy"]:
            missing = 0
            continue
        if net.host_addr():
            missing = 0
            continue
        missing += 1
        if missing >= 3 and net.leader() == net.ip:
            missing = 0
            if eula_needed(SET["auto_ver"]):
                say("[otomatik] EULA kabul edilmemiş. Sunucuyu bir kez elle başlat.")
                continue
            say("[otomatik] Ağda sunucu yok, bu PC lider seçildi, sunucu açılıyor...")
            try:
                begin_server(SET["auto_ver"])
            except Exception as e:
                say(f"Hata: {e}")


# ---------- LAN (UDP) ----------
def ip_num(ip):
    try:
        return struct.unpack("!I", socket.inet_aton(ip))[0]
    except OSError:
        return 0


def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 53))
        ip = s.getsockname()[0]
        s.close()
        if ip and ip != "0.0.0.0":
            return ip
    except OSError:
        pass
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


def compute_score():
    mem_mb = 4096
    try:
        if OS == "windows":
            class MEMSTAT(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = MEMSTAT()
            ms.dwLength = ctypes.sizeof(MEMSTAT)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            mem_mb = ms.ullAvailPhys // (1024 * 1024)
        else:
            for line in open("/proc/meminfo"):
                if line.startswith("MemAvailable:"):
                    mem_mb = int(line.split()[1]) // 1024
                    break
    except Exception:
        pass
    return int(mem_mb // 16) + (os.cpu_count() or 1) * 40


class Net:
    def __init__(self):
        self.name = "PC"
        self.ip = "127.0.0.1"
        self.score = 0
        self.peers = {}
        self.mode = "client"
        self.addr = ""
        self.ver = ""
        self.m = threading.Lock()

    def start(self, name):
        self.name = name.replace("|", "_")
        self.ip = local_ip()
        self.score = compute_score()
        threading.Thread(target=self._send, daemon=True).start()
        threading.Thread(target=self._recv, daemon=True).start()

    def set_host(self, addr, ver):
        with self.m:
            self.mode, self.addr, self.ver = "host", addr, ver

    def clear_host(self):
        with self.m:
            self.mode, self.addr, self.ver = "client", "", ""

    def _send(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        while True:
            with self.m:
                msg = f"MCL1|{self.name}|{self.score}|{self.mode}|{self.addr}|{self.ver}"
            try:
                s.sendto(msg.encode("utf-8"), ("255.255.255.255", LAN_PORT))
            except OSError:
                pass
            time.sleep(2)

    def _recv(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.settimeout(1.0)
        try:
            s.bind(("", LAN_PORT))
        except OSError:
            return
        while True:
            try:
                data, (ip, _) = s.recvfrom(1024)
            except OSError:
                continue
            if ip == self.ip:
                continue
            f = data.decode("utf-8", "replace").split("|")
            if len(f) < 6 or f[0] != "MCL1":
                continue
            with self.m:
                self.peers[ip] = {"ip": ip, "name": f[1],
                                  "score": int(f[2]) if f[2].isdigit() else 0,
                                  "mode": f[3], "addr": f[4], "ver": f[5], "last": time.time()}

    def peer_list(self):
        now = time.time()
        with self.m:
            return [dict(p) for p in self.peers.values() if now - p["last"] < 6]

    def leader(self):
        best_ip, best_s = self.ip, self.score
        for p in self.peer_list():
            if p["score"] > best_s or (p["score"] == best_s and ip_num(p["ip"]) < ip_num(best_ip)):
                best_ip, best_s = p["ip"], p["score"]
        return best_ip

    def host_addr(self):
        with self.m:
            if self.mode == "host":
                return self.addr
        for p in self.peer_list():
            if p["mode"] == "host" and p["addr"]:
                return p["addr"]
        return ""


net = Net()


# ---------- görev yöneticisi ----------
def task(fn, *args):
    with lock:
        if S["busy"]:
            return {"ok": False, "msg": "Başka bir işlem sürüyor, bekle."}
        S["busy"] = True
        S["pct"] = 0.0

    def run():
        try:
            fn(*args)
            progress(100 if fn is install else None)
        except Exception as e:
            say(f"Hata: {e}")
            progress(msg=f"Hata: {e}")
        finally:
            with lock:
                S["busy"] = False

    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "msg": "Başladı"}


def handle(b):
    a = b.get("do")
    if a == "acc_add":
        n = (b.get("name") or "").strip()
        if not valid_name(n):
            return {"ok": False, "msg": "Kullanıcı adı 3-16 karakter olmalı (harf, rakam, _)."}
        if n not in SET["accounts"]:
            SET["accounts"].append(n)
        SET["selected"] = SET["accounts"].index(n)
        save_settings()
        say("Hesap eklendi: " + n)
        return {"ok": True}
    if a == "acc_del":
        n = (b.get("name") or "").strip()
        if n in SET["accounts"]:
            SET["accounts"].remove(n)
        SET["selected"] = 0
        save_settings()
        return {"ok": True}
    if a == "install":
        v = (b.get("ver") or "").strip()
        if not v:
            return {"ok": False, "msg": "Sürüm yaz ya da seç."}
        SET["last_version"] = v
        save_settings()
        return task(install, v)
    if a == "refresh":
        return task(refresh_task)
    if a == "java_install":
        return task(java_task, int(b.get("major", 21)))
    if a == "play":
        acc = (b.get("acc") or "").strip()
        v = (b.get("ver") or "").strip()
        ram = int(b.get("ram") or SET["ram"])
        mode = b.get("mode", "solo")
        ip = (b.get("ip") or "").strip()
        if ram >= 512:
            SET["ram"] = ram
        SET["last_version"] = v
        if valid_name(acc):
            if acc not in SET["accounts"]:
                SET["accounts"].append(acc)
            SET["selected"] = SET["accounts"].index(acc)
        save_settings()
        return task(do_play, acc, v, mode, ip)
    if a == "srv_start":
        v = (b.get("ver") or "").strip()
        if not v:
            return {"ok": False, "msg": "Sunucu sürümünü yaz (örn 1.21.1)."}
        if eula_needed(v) and not b.get("eula"):
            return {"ok": False, "need_eula": True, "msg": "EULA onayı gerekli."}
        return task(begin_server, v)
    if a == "srv_stop":
        threading.Thread(target=stop_server, daemon=True).start()
        return {"ok": True}
    if a == "auto":
        on = bool(b.get("on"))
        v = (b.get("ver") or "").strip()
        if on and not v:
            return {"ok": False, "msg": "Önce sunucu sürümünü yaz."}
        SET["auto_on"] = on
        if on:
            SET["auto_ver"] = v
            say("Otomatik devralma açık. Dünya verisi her PC'de ayrı kalır (servers klasörü).")
        save_settings()
        return {"ok": True}
    return {"ok": False, "msg": "Bilinmeyen işlem"}


def state_json():
    with lock:
        log = list(S["log"])
        busy, pct, msg = S["busy"], S["pct"], S["msg"]
        alive = server_alive()
        man = [v["id"] for v in S["manifest"] if v["type"] == "release"]
    installed = installed_versions()
    available = [v for v in man if v not in installed][:40]
    return {
        "settings": dict(SET),
        "installed": installed,
        "available": available,
        "javas": list_javas(),
        "busy": busy, "pct": pct, "msg": msg, "log": log,
        "net": {"ip": net.ip, "score": net.score, "leader": net.leader(),
                "server_on": alive, "server_addr": f"{net.ip}:25565" if alive else ""},
        "peers": [{"ip": p["ip"], "name": p["name"], "score": p["score"],
                   "mode": p["mode"], "addr": p["addr"]} for p in net.peer_list()],
    }


# ---------- web sunucusu ----------
class Handler(BaseHTTPRequestHandler):
    def reply(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            b = UI.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        elif self.path == "/api/state":
            self.reply(state_json())
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/api/do":
            return self.send_error(404)
        n = int(self.headers.get("Content-Length", 0) or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            body = {}
        self.reply(handle(body))

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    MC.mkdir(parents=True, exist_ok=True)
    load_settings()
    first = SET["accounts"][min(SET["selected"], len(SET["accounts"]) - 1)] if SET["accounts"] else "PC"
    net.start(first)
    threading.Thread(target=failover_loop, daemon=True).start()
    threading.Thread(target=load_manifest, daemon=True).start()
    url = f"http://127.0.0.1:{WEB_PORT}"
    say("Hazır. Hesap adını yaz, Ekle'ye bas, sürümü seç ve OYNA'ya tıkla.")
    print(f"MC Launcher: {url}   (kapatmak için Ctrl+C)")
    if not IS_ANDROID:
        webbrowser.open(url)
    ThreadingHTTPServer(("127.0.0.1", WEB_PORT), Handler).serve_forever()
