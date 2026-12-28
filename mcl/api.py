# -*- coding: utf-8 -*-
"""API: arayüzün (masaüstü penceresi ve tarayıcı modu) çağırdığı tüm işlevler.

Her public metot arayüzden çağrılabilir. Mantık yok denecek kadar az: asıl iş
base / java / lan / game / doctor modüllerinde yapılır; burası sadece köprü.
"""
from .base import *
from .java import *
from .lan import *
from .game import *
from .doctor import *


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
                "conn": CONN, "version": VERSION, "soft_gl": SETTINGS["soft_gl"], "mesa": mesa_available(),
                "room": SETTINGS.get("room", ""), "recovered": STATE.recovered, "platform": platform_summary()}

    def add_account(self, name):
        name = (name or "").strip()
        if not valid_name(name):
            return {"ok": False, "error": "Kullanıcı adı 3-16 karakter olmalı (harf, rakam, _)."}
        if name not in SETTINGS["accounts"]:
            SETTINGS["accounts"].append(name)
        SETTINGS["account"] = name
        net_rename(name)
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
        net_rename(name)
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
        return run_bg(install_fabric, vid)

    def delete_version(self, vid):
        if not safe_id(vid) or game_alive():
            return {"ok": False}
        shutil.rmtree(MC / "versions" / vid, ignore_errors=True)
        if vid in SETTINGS["pins"]:
            SETTINGS["pins"].remove(vid)
        save_settings()
        log(f"{vid} silindi.", "warn")
        return {"ok": True}

    # ----- güvenlik / şeffaflık / doktor
    def get_security(self):
        key = SETTINGS.get("room", "")
        ports = [
            {"proto": "UDP", "port": 45678, "open": True,
             "why": "Launcher'ları birbirine bulur (" + ("oda koduyla imzalı" if key else "İMZASIZ: oda kodu ayarla") + ")"},
            {"proto": "UDP", "port": 4445, "open": True, "why": "Oyunun 'LAN'a Aç' yayınını sadece dinler"},
            {"proto": "TCP", "port": 25565, "open": server_alive(), "why": "Ortak sunucu (sadece sunucu açıkken)"},
            {"proto": "TCP", "port": SYNC_PORT, "open": SYNC["httpd"] is not None, "why": "Dünya/mod eşitleme (sadece sunucu veya mod paylaşımı açıkken, oda kodu şart)"}]
        return {"room": bool(key), "rejected": STATE.net.rejected, "ports": ports, "netlog": NETLOG[-40:][::-1],
                "cmd": GAME.get("cmd", ""), "root": str(ROOT), "folders": [str(ROOT), str(MC)]}

    def set_room(self, code):
        code = (code or "").strip()[:32]
        SETTINGS["room"] = code
        if not code and SHARE["on"]:
            SHARE["on"] = False
            if not server_alive():
                stop_sync_server(True)
        STATE.net.key = code
        STATE.net.rejected = 0
        save_settings()
        return {"ok": True, "room": bool(code)}

    def audit_mods(self, online=True):
        d = MC / "mods"
        if not d.exists():
            return {"rows": [], "msg": "mods klasörü yok (henüz mod eklenmemiş)."}
        return {"rows": audit_mods(bool(online)), "msg": ""}

    def get_lan_worlds(self):
        now = time.time()
        return [w for w in LAN_WORLDS.values() if now - w["t"] < 8]

    def run_doctor(self):
        return {"checks": run_doctor(), "crash": {k: LAST_CRASH[k] for k in ("version", "ts", "code", "tail")}}

    def fix(self, fid, arg=""):
        if fid in ("soft_gl", "more_ram", "firewall", "sanitize", "clean"):
            try:
                do_fix(fid, arg)
            except Exception as e:
                return {"ok": False, "error": str(e)}
            return {"ok": True}
        if fid == "mods":
            self.open_folder("mods")
            return {"ok": True, "goto": "security"}
        if fid == "java":
            return {"ok": True, "goto": "java"}
        return run_bg(do_fix, fid, arg)

    def fix_all(self):
        return run_bg(fix_all)

    def mods_share(self, on):
        if on and not SETTINGS.get("room"):
            return {"ok": False, "error": "Önce Güvenlik sayfasından oda kodu ayarla (paylaşım için şart)."}
        SHARE["on"] = bool(on)
        if on:
            start_sync_server()
            log("Mod paketi bu ağda paylaşılıyor (oda koduyla korumalı). Kapatınca durur.", "warn")
        else:
            if not server_alive():
                stop_sync_server(True)
            log("Mod paylaşımı kapatıldı.", "info")
        return {"ok": True}

    def mods_plan(self, ip):
        try:
            return {"ok": True, **mods_plan(ip)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def mods_apply(self, ip, remove_extra=False):
        return run_bg(do_mods_apply, ip, bool(remove_extra))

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
            net_rename(account)
        save_settings()
        return run_bg(do_play, vid, (account or "").strip(), mode, ip or "")

    def kill_game(self):
        if game_alive():
            GAME["proc"].terminate()
        return {"ok": True}

    def get_net(self):
        hp = STATE.net.host_peer()
        return {"ip": STATE.net.ip, "score": STATE.net.score, "leader": STATE.net.leader(), "is_leader": STATE.net.leader() == STATE.net.ip,
                "peers": [{k: p[k] for k in ("ip", "name", "score", "mode", "addr", "ver")} for p in STATE.net.peers()],
                "host_addr": STATE.net.host_addr(), "conn": CONN,
                "server": {"running": server_alive(), "ver": SERVER["ver"], "addr": f"{STATE.net.ip}:25565"},
                "sync": {"last": SYNC["last"], "from": SYNC["from"], "serving": SYNC["httpd"] is not None}, "share": SHARE["on"]}

    def test_host(self):
        a = STATE.net.host_addr()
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
        return open_firewall()

    def open_folder(self, kind="root"):
        paths = {"root": ROOT, "mods": MC / "mods", "saves": MC / "saves", "screenshots": MC / "screenshots",
                 "resourcepacks": MC / "resourcepacks", "logs": LOGS, "backups": BACKUPS, "servers": ROOT / "servers"}
        p = paths.get(kind, ROOT)
        p.mkdir(parents=True, exist_ok=True)
        open_path(p)
        return {"ok": True}

    def backup(self):
        return run_bg(do_backup)

    def disk_usage(self):
        return disk_usage()

    def clean_cache(self):
        return {"ok": True, "n": clean_cache()}
