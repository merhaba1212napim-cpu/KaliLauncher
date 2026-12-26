# -*- coding: utf-8 -*-
"""TEMEL MODÜL: yollar, ayarlar, olay/günlük sistemi, platform bilgisi, ortak yardımcılar.

Başka hiçbir mcl modülüne bağımlı değildir. Diğer modüller buradan içe aktarır.
Bozulursa önce buraya bak: ayar dosyası, klasör yolları ve indirme işlevi burada.
"""
import os, sys, json, re, time, shutil, hashlib, hmac, uuid, zipfile, tarfile, threading, subprocess, platform, socket, types
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
import requests

VERSION = "3.0"
SYNC_PORT = 45679

# ---------------------------------------------------------------- platform (Windows / Linux / macOS, x64 / x86 / ARM)
IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
OS_NAME = "windows" if IS_WIN else "mac" if IS_MAC else "linux"
NOWIN = 0x08000000 if IS_WIN else 0          # Windows'ta alt süreçler konsol penceresi açmasın
JAVA_EXE = "java.exe" if IS_WIN else "java"


def _detect_arch() -> str:
    m = (os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE") or platform.machine() or "").lower()
    if m in ("amd64", "x86_64", "x64"):
        return "x64"
    if m in ("arm64", "aarch64"):
        return "arm64"
    if m == "arm" or m.startswith("armv"):
        return "arm"
    if m in ("x86", "i386", "i686"):
        return "x86"
    return m or "bilinmiyor"


ARCH = _detect_arch()
ADOPTIUM_ARCH = {"x64": "x64", "x86": "x86", "arm64": "aarch64", "arm": "arm"}


def adoptium_os() -> str:
    if IS_LINUX and Path("/etc/alpine-release").exists():
        return "alpine-linux"
    return OS_NAME


def platform_summary() -> str:
    return f"{OS_NAME.capitalize()} {ARCH} · Python {platform.python_version()}"


# ---------------------------------------------------------------- yollar
def app_dir() -> Path:
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent


def res_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))



def user_data_dir() -> Path:
    if IS_WIN:
        return Path(os.environ.get("APPDATA", str(Path.home()))) / "MCLauncher"
    if IS_MAC:
        return Path.home() / "Library" / "Application Support" / "MCLauncher"
    return Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "mc-launcher"


def _pick_root() -> Path:
    """Veri klasörü: MCL_HOME > programın klasörü (taşınabilir) > kullanıcı veri klasörü."""
    cands = []
    if os.environ.get("MCL_HOME"):
        cands.append(Path(os.environ["MCL_HOME"]))
    cands += [app_dir(), user_data_dir()]
    for c in cands:
        try:
            c.mkdir(parents=True, exist_ok=True)
            t = c / ".yazma-testi"
            t.write_text("x")
            t.unlink()
            return c
        except Exception:
            continue
    return app_dir()


ROOT = _pick_root()
MC = ROOT / "minecraft"                 # resmi .minecraft ile aynı yapı
SETTINGS_FILE = ROOT / "settings.json"
CACHE_FILE = ROOT / "versions_cache.json"
LOGS = ROOT / "logs"
BACKUPS = ROOT / "backups"
for _d in (MC / "versions", MC / "libraries", MC / "assets", MC / "java", LOGS):
    _d.mkdir(parents=True, exist_ok=True)

CONFIG = {
    "paper_api": "https://api.papermc.io/v2/projects/paper",
    "java": {str(m): f"https://api.adoptium.net/v3/binary/latest/{m}/ga/windows/x64/jdk/hotspot/normal/eclipse" for m in (8, 17, 21, 25)},
    "check_hosts": {"Mojang": "piston-meta.mojang.com", "Java": "api.adoptium.net", "Paper": "api.papermc.io",
                    "GitHub": "github.com", "Modrinth": "api.modrinth.com"},
}
try:
    CONFIG.update(json.loads((ROOT / "config.json").read_text(encoding="utf-8")))
except Exception:
    pass

# ---------------------------------------------------------------- paylaşılan durum (modüller arası)
STATE = types.SimpleNamespace(net=None, recovered="")
BUSY = {"on": False}
_busy_lock = threading.Lock()

# ---------------------------------------------------------------- ayarlar
SETTINGS = {"accounts": [], "account": "", "ram": 2048, "last_version": "", "manual_server": "",
            "auto_on": False, "auto_ver": "", "eula": False, "pins": [], "accent": "#6c7bff",
            "calm": False, "soft_gl": False, "room": "", "stats": {"launches": 0, "seconds": 0, "last": {}, "per_version": {}}}


def _load_settings():
    """Bozuk settings.json'u silmez: .bad.json olarak saklar, yedekten (.bak) geri yükler."""
    bak = SETTINGS_FILE.with_suffix(".bak")
    for p in (SETTINGS_FILE, bak):
        if not p.exists():
            continue
        try:
            SETTINGS.update(json.loads(p.read_text(encoding="utf-8")))
            if p == bak:
                STATE.recovered = "Ayar dosyası bozuktu, son yedekten geri yüklendi."
            return
        except Exception:
            if p == SETTINGS_FILE:
                try:
                    os.replace(SETTINGS_FILE, SETTINGS_FILE.with_suffix(".bad.json"))
                except Exception:
                    pass
                STATE.recovered = "Ayar dosyası bozuktu (settings.bad.json olarak saklandı), varsayılanlar kullanıldı."



_load_settings()
_save_lock = threading.Lock()


def save_settings():
    with _save_lock:
        try:
            tmp = SETTINGS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(SETTINGS, indent=2, ensure_ascii=False), encoding="utf-8")
            if SETTINGS_FILE.exists():
                shutil.copy2(SETTINGS_FILE, SETTINGS_FILE.with_suffix(".bak"))
            os.replace(tmp, SETTINGS_FILE)
        except Exception:
            pass



# ---------------------------------------------------------------- şeffaflık: tüm HTTP istekleri kaydedilir
NETLOG = []


HOST_PURPOSE = {"piston-meta.mojang.com": "Minecraft sürüm bilgisi", "piston-data.mojang.com": "Minecraft oyun dosyası",
                "launchermeta.mojang.com": "Minecraft sürüm bilgisi", "libraries.minecraft.net": "Oyun kütüphaneleri",
                "resources.download.minecraft.net": "Oyun sesleri/dokuları", "api.adoptium.net": "Java (Adoptium)",
                "github.com": "Java/Mesa indirme (GitHub)", "api.papermc.io": "Sunucu (Paper)",
                "meta.fabricmc.net": "Fabric", "maven.fabricmc.net": "Fabric", "api.modrinth.com": "Mod doğrulama (Modrinth)"}


_orig_request = requests.sessions.Session.request


def _logged_request(self, method, url, *a, **k):
    status = "hata"
    try:
        r = _orig_request(self, method, url, *a, **k)
        status = r.status_code
        return r
    finally:
        u = urlparse(str(url))
        NETLOG.append({"t": int(time.time()), "m": method, "host": u.netloc, "path": u.path[:70], "status": status,
                       "why": HOST_PURPOSE.get(u.netloc, "")})
        del NETLOG[:-120]


requests.sessions.Session.request = _logged_request


# ---------------------------------------------------------------- olaylar: arayüz / web / terminal aynı kanalı dinler
SINKS = []          # her biri sink(ev, data) çağrılabilir; GUI, web ve CLI kendi sink'ini ekler
LOG_LINES = []
_last_pct = [0.0]


def emit(ev, **data):
    for s in list(SINKS):
        try:
            s(ev, data)
        except Exception:
            pass


def log(text, kind="info"):
    LOG_LINES.append(text)
    del LOG_LINES[:-300]
    emit("log", text=text, kind=kind)


def toast(text, kind="info"):
    emit("toast", text=text, kind=kind)


def progress(pct, text=""):
    now = time.time()
    if pct not in (0, 1) and now - _last_pct[0] < 0.08:
        return
    _last_pct[0] = now
    emit("progress", pct=max(0.0, min(1.0, pct)), text=text)


# ---------------------------------------------------------------- küçük yardımcılar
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


def split_addr(a):
    h, _, p = a.partition(":")
    return h, int(p) if p.isdigit() else 25565


def dir_size(p: Path) -> int:
    n = 0
    try:
        for f in p.rglob("*"):
            if f.is_file():
                n += f.stat().st_size
    except Exception:
        pass
    return n



def open_path(p):
    """Klasörü işletim sisteminin dosya yöneticisinde açar."""
    p = str(p)
    try:
        if IS_WIN:
            os.startfile(p)
        elif IS_MAC:
            subprocess.Popen(["open", p])
        elif shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            log(f"Klasör: {p}")
    except Exception as e:
        log(f"Klasör açılamadı: {e}", "warn")


def _win_mem():
    import ctypes

    class MS(ctypes.Structure):
        _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in ("tp", "ap", "tpf", "apf", "tv", "av", "ae")]
    ms = MS()
    ms.l = ctypes.sizeof(MS)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
    return int(ms.tp // 1048576), int(ms.ap // 1048576)


def _linux_mem():
    d = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        k, _, v = line.partition(":")
        d[k] = int(v.split()[0]) // 1024
    return d.get("MemTotal", 0), d.get("MemAvailable", d.get("MemFree", 0))


def total_ram_mb() -> int:
    try:
        if IS_WIN:
            return _win_mem()[0]
        if IS_LINUX:
            return _linux_mem()[0]
        if IS_MAC:
            return int(subprocess.check_output(["sysctl", "-n", "hw.memsize"]).strip()) // 1048576
    except Exception:
        pass
    return 4096


def avail_ram_mb() -> int:
    try:
        if IS_WIN:
            return _win_mem()[1]
        if IS_LINUX:
            return _linux_mem()[1]
    except Exception:
        pass
    return total_ram_mb() // 2


# ---------------------------------------------------------------- sürüm bilgisi yardımcıları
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



# ---------------------------------------------------------------- güvenli arşiv açma (zip + tar.gz)
def _inside(dest: Path, target: Path) -> bool:
    return target == dest or dest in target.parents


def safe_extract(z: zipfile.ZipFile, dest: Path):
    dest = dest.resolve()
    for m in z.namelist():
        if not _inside(dest, (dest / m).resolve()):
            raise RuntimeError("Zip içinde güvensiz yol var, açılmadı.")
    z.extractall(dest)


def safe_extract_tar(path, dest: Path):
    dest = dest.resolve()
    with tarfile.open(path) as t:
        for m in t.getmembers():
            target = (dest / m.name).resolve()
            if not _inside(dest, target) or m.isdev():
                raise RuntimeError("Arşiv içinde güvensiz yol var, açılmadı.")
            if m.issym() or m.islnk():
                link = (target.parent / m.linkname) if m.issym() else (dest / m.linkname)
                if not _inside(dest, link.resolve()):
                    raise RuntimeError("Arşiv içinde güvensiz bağlantı var, açılmadı.")
        try:
            t.extractall(dest, filter="data")
        except TypeError:
            t.extractall(dest)


def extract_archive(path: Path, dest: Path):
    if str(path).endswith((".tar.gz", ".tgz")):
        safe_extract_tar(path, dest)
    else:
        with zipfile.ZipFile(path) as z:
            safe_extract(z, dest)


# ---------------------------------------------------------------- indirme (yeniden deneme + hash doğrulama)
def sha512_file(p: Path) -> str:
    h = hashlib.sha512()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url, dest: Path, label="", sha256=None, retries=3, headers=None, sha512=None):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    last = None
    for attempt in range(retries):
        try:
            with requests.get(url, stream=True, timeout=30, allow_redirects=True, headers=headers) as r:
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
            if sha512 and sha512_file(tmp) != sha512:
                tmp.unlink(missing_ok=True)
                raise RuntimeError("SHA-512 uyuşmadı, dosya silindi.")
            os.replace(tmp, dest)
            return
        except Exception as e:
            last = e
            tmp.unlink(missing_ok=True)
            if attempt < retries - 1:
                log(f"İndirme tekrar deneniyor ({attempt + 2}/{retries})...", "warn")
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"İndirilemedi: {last}")



# ---------------------------------------------------------------- arka plan işleri (tek seferde bir tane)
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

