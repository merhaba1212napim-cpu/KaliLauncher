# -*- coding: utf-8 -*-
"""EKSTRALAR: LAN sohbeti, profiller, otomatik yedek, sunucu ayarları, mod ekleme, güncelleme bakma."""
import base64, io, secrets, socket, threading, webbrowser
from .base import *
from .lan import room_sig, server_alive, server_cmd, SERVER
from .doctor import do_backup
from . import api as _api

CHAT_PORT = 45680
CHAT, _seen = [], set()
REPO = "merhaba1212napim-cpu/KaliLauncher"
PROFILES = {"hafif": 1536, "normal": 2560, "modlu": 4096}


def _receive(data: bytes):
    """İmzası oda koduyla uyuşmayan ya da tekrar gelen mesajı atar."""
    key = SETTINGS.get("room", "")
    f = data.decode("utf-8", "ignore").split("|")
    if not key or len(f) != 5 or f[0] != "MCLC" or f[2] in _seen:
        return
    if not hmac.compare_digest(room_sig(key, "|".join(f[1:4])), f[4]):
        return
    _seen.add(f[2])
    CHAT.append({"name": f[1][:16], "text": f[3][:200], "t": int(time.time())})
    del CHAT[:-100]


def chat_loop():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("", CHAT_PORT))
    except OSError:
        return
    while True:
        try:
            _receive(s.recv(2048))
        except OSError:
            time.sleep(1)


def chat_send(self, text):
    key = SETTINGS.get("room", "")
    text = (text or "").replace("|", "/").replace("\n", " ").strip()[:200]
    if not key:
        return {"ok": False, "error": "Sohbet için Güvenlik sayfasında oda kodu ayarla."}
    if not text:
        return {"ok": False, "error": "Boş mesaj."}
    body = f"{SETTINGS.get('account') or 'PC'}|{secrets.token_hex(8)}|{text}"
    msg = f"MCLC|{body}|{room_sig(key, body)}".encode()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        s.sendto(msg, ("255.255.255.255", CHAT_PORT))
    except OSError:
        log("Mesaj ağa gönderilemedi.", "warn")
    finally:
        s.close()
    _receive(msg)
    return {"ok": True}


def extra_state(self):
    return {"chat": CHAT[-50:], "auto_backup": bool(SETTINGS.get("auto_backup")), "server": server_alive()}


def set_profile(self, name):
    if name not in PROFILES:
        return {"ok": False}
    SETTINGS["ram"] = max(1024, min(PROFILES[name], total_ram_mb() * 3 // 4))
    save_settings()
    tip = " Bu PC'de RAM az, oyunda görüş mesafesini düşür." if total_ram_mb() < 6000 else ""
    return {"ok": True, "msg": f"RAM {SETTINGS['ram']} MB.{tip}"}


def set_auto_backup(self, on):
    SETTINGS["auto_backup"] = bool(on)
    save_settings()
    return {"ok": True}


def server_props(self, ver, values):
    """server.properties içindeki birkaç güvenli ayarı değiştirir (sunucu yeniden başlayınca geçerli)."""
    if not safe_id(ver):
        return {"ok": False, "error": "Sunucu sürümünü yaz."}
    p = ROOT / "servers" / ver / "server.properties"
    if not p.exists():
        return {"ok": False, "error": "Önce bu sürümün sunucusunu bir kez başlat."}
    allowed = {"difficulty": ("peaceful", "easy", "normal", "hard"), "gamemode": ("survival", "creative", "adventure"),
               "max-players": tuple(str(i) for i in range(1, 41))}
    new = {k: str(v) for k, v in values.items() if k in allowed and str(v) in allowed[k]}
    lines = [l for l in p.read_text(errors="ignore").splitlines() if l.split("=")[0] not in new]
    p.write_text("\n".join(lines + [f"{k}={v}" for k, v in new.items()]) + "\n")
    return {"ok": True, "msg": "Kaydedildi. Sunucuyu yeniden başlat."}


def players(self):
    if not server_cmd("list"):
        return {"ok": False, "error": "Sunucu kapalı."}
    time.sleep(1)
    try:
        lines = (ROOT / "servers" / SERVER["ver"] / "logs" / "latest.log").read_text(errors="ignore").splitlines()
        return {"ok": True, "msg": next(l.split("]: ", 1)[-1] for l in reversed(lines) if "players online" in l)}
    except (OSError, StopIteration):
        return {"ok": False, "error": "Liste henüz gelmedi."}


def add_mod(self, name, data):
    name = Path(name or "").name
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+\-()\[\] ]{0,118}\.jar", name):
        return {"ok": False, "error": "Sadece .jar dosyası (Türkçe karakter olmadan)."}
    raw = base64.b64decode(data)
    if not zipfile.is_zipfile(io.BytesIO(raw)):
        return {"ok": False, "error": "Bu geçerli bir mod dosyası değil."}
    (MC / "mods").mkdir(parents=True, exist_ok=True)
    (MC / "mods" / name).write_bytes(raw)
    return {"ok": True, "msg": name + " eklendi. Güvenlik sayfasından denetle."}


def check_update(self):
    """Sadece düğmeye basınca GitHub'a bakar; hiçbir şey indirmez."""
    try:
        r = requests.get(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=10)
        r.raise_for_status()
        j = r.json()
        return {"ok": True, "msg": f"Son sürüm: {j.get('name')} ({j.get('published_at', '')[:10]})"}
    except (requests.RequestException, ValueError):
        return {"ok": False, "error": "GitHub'a ulaşılamadı ya da henüz release yok."}


def open_releases(self):
    webbrowser.open(f"https://github.com/{REPO}/releases/latest")
    return {"ok": True}


for _f in (chat_send, extra_state, set_profile, set_auto_backup, server_props, players, add_mod, check_update, open_releases):
    setattr(_api.Api, _f.__name__, _f)

_play = _api.do_play


def _play_with_backup(*a):
    if SETTINGS.get("auto_backup"):
        try:
            do_backup()
        except Exception as e:
            log(f"Otomatik yedek atlandı: {e}", "warn")
    _play(*a)


_api.do_play = _play_with_backup

_security = _api.Api.get_security


def _get_security(self):
    s = _security(self)
    s["ports"].append({"proto": "UDP", "port": CHAT_PORT, "open": True, "why": "LAN sohbeti (oda koduyla imzalı)"})
    return s


_api.Api.get_security = _get_security
