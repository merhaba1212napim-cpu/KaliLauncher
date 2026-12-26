# -*- coding: utf-8 -*-
"""JAVA MODÜLÜ: kurulu Java'ları bulur, doğrulamalı indirir, yazılım OpenGL (Mesa) ayarlar.

Windows/Linux/macOS ve x64/x86/ARM için Adoptium'dan doğru paketi seçer.
Sistemde kurulu Java (JAVA_HOME ya da PATH) de otomatik kullanılır.
"""
from .base import *

MESA_DIR = ROOT / "mesa"
MESA_MARK = ".mesa-managed"
_java_cache = {"t": 0, "v": []}


# ---------------------------------------------------------------- yazılım OpenGL
def mesa_available() -> bool:
    if IS_WIN:
        return (MESA_DIR / "opengl32.dll").exists()    # Windows: gömülü Mesa DLL'leri
    return IS_LINUX                                    # Linux: sistemin Mesa'sı (llvmpipe)


def apply_mesa(java_exe: Path, on: bool):
    """Windows: Mesa DLL'lerini java.exe'nin yanına koyar/kaldırır. Diğer sistemlerde bir şey yapmaz."""
    if not IS_WIN:
        return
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


def soft_gl_env() -> dict:
    env = {"GALLIUM_DRIVER": "llvmpipe", "MESA_GL_VERSION_OVERRIDE": "4.5COMPAT", "MESA_GLSL_VERSION_OVERRIDE": "450",
           "LP_NUM_THREADS": str(max(2, (os.cpu_count() or 4) // 2))}
    if not IS_WIN:
        env["LIBGL_ALWAYS_SOFTWARE"] = "1"
    return env


# ---------------------------------------------------------------- Java'ları bulma
def java_major(home: Path) -> int:
    """JAVA_HOME klasöründeki 'release' dosyasından ana sürümü okur."""
    try:
        s = (home / "release").read_text(errors="ignore")
        v = re.search(r'JAVA_VERSION="([^"]+)"', s).group(1)
        return int(v.split(".")[1]) if v.startswith("1.") else int(re.split(r"[.\-+_]", v)[0])
    except Exception:
        return 0


def java_major_exec(path: str) -> int:
    """'release' dosyası yoksa java -version çıktısından okur."""
    try:
        r = subprocess.run([path, "-version"], capture_output=True, text=True, timeout=10, creationflags=NOWIN)
        if r.returncode != 0:
            return 0
        m = re.search(r'version "(\d+)(?:\.(\d+))?', r.stderr + r.stdout)
        if not m:
            return 0
        return int(m.group(2)) if m.group(1) == "1" and m.group(2) else int(m.group(1))
    except Exception:
        return 0


def java_works(path: str) -> bool:
    try:
        return subprocess.run([path, "-version"], capture_output=True, timeout=10, creationflags=NOWIN).returncode == 0
    except Exception:
        return False


def list_javas(force=False):
    """Launcher'ın Java'ları + JAVA_HOME + PATH'teki java. [{'major': 21, 'path': '...'}]"""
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
        exe = Path(jh) / "bin" / JAVA_EXE
        m = java_major(Path(jh)) or java_major_exec(str(exe))
        if m:
            found[str(exe)] = m
    w = shutil.which("java")
    if w:
        exe = Path(w).resolve()
        if str(exe) not in found:
            m = java_major(exe.parent.parent) or java_major_exec(str(exe))
            if m:
                found[str(exe)] = m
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


# ---------------------------------------------------------------- Java indirme (SHA-256 doğrulamalı)
def java_hint() -> str:
    if IS_WIN:
        return "adoptium.net adresinden Java kurup launcher'ı yeniden aç."
    if IS_MAC:
        return "Terminalde: brew install openjdk@21  (sonra launcher'ı yeniden aç)."
    return "Sistem Java'sını kur: sudo apt install openjdk-21-jre  (dnf/pacman/apk için eşdeğeri), sonra yeniden aç."


def adoptium_package(major: int):
    arch = ADOPTIUM_ARCH.get(ARCH)
    if not arch:
        raise RuntimeError(f"Bu işlemci mimarisi ({ARCH}) için Adoptium paketi bilinmiyor.")
    r = requests.get(f"https://api.adoptium.net/v3/assets/latest/{major}/hotspot",
                     params={"architecture": arch, "image_type": "jre", "os": adoptium_os()}, timeout=25)
    r.raise_for_status()
    items = r.json()
    if not items:
        raise RuntimeError(f"Java {major} için {adoptium_os()} {ARCH} paketi yok.")
    pkg = items[0]["binary"]["package"]
    return pkg["link"], pkg["checksum"], pkg["name"]


def install_java(major: int):
    log(f"Java {major} indiriliyor ({OS_NAME} {ARCH})...")
    try:
        link, sha, name = adoptium_package(major)
        zp = MC / "java" / name
        download(link, zp, f"Java {major}", sha256=sha)
        log("Java dosyası SHA-256 ile doğrulandı.", "ok")
    except Exception as e:
        url = CONFIG["java"].get(str(major))
        if IS_WIN and ARCH == "x64" and url:
            log(f"Doğrulamalı indirme olmadı ({e}); yedek adresten indiriliyor (hash doğrulanamaz).", "warn")
            zp = MC / "java" / f"jre{major}.zip"
            download(url, zp, f"Java {major}")
        else:
            raise RuntimeError(f"Java {major} indirilemedi: {e}\n{java_hint()}")
    log("Java açılıyor...")
    progress(1, "Açılıyor...")
    extract_archive(zp, MC / "java")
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
        raise RuntimeError(f"Java {major} kurulamadı. {java_hint()}")
    return j
