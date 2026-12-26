# -*- coding: utf-8 -*-
"""KOMUT SATIRI: CMD, PowerShell, Linux/macOS terminali. Arayüz gerekmez.

Örnekler:
  python app.py doctor --fix          tara + onar (2 dakikalık tamir)
  python app.py play 1.21.1 -a Ali    oyunu başlat
  python app.py install 1.21.1        sürüm indir
  python app.py info                  sistem bilgisi
"""
import argparse, sys, time, threading
from .base import *
from .java import list_javas, install_java, mesa_available
from .lan import init_net, tcp_check, LAN_WORLDS, lan_loop, server_alive, start_server, stop_server, \
    mods_plan, do_mods_apply, start_sync_server, stop_sync_server, SHARE, CONN
from .game import do_play, install_version, install_fabric, GAME, audit_mods
from .doctor import run_doctor, do_fix, SAFE_AUTO_FIXES, make_pack, unpack_pack, do_backup, clean_cache


class CliError(Exception):
    pass


# ---------------------------------------------------------------- terminal çıktısı
_ICON = {"ok": "✓", "warn": "!", "err": "✕", "info": " "}
_progress_open = [False]


def cli_sink(ev, data):
    if ev == "log":
        _end_progress()
        print(f" {_ICON.get(data.get('kind', 'info'), ' ')} {data['text']}", flush=True)
    elif ev == "progress":
        pct, text = data["pct"], data.get("text", "")
        if text and sys.stdout.isatty():
            sys.stdout.write(f"\r   {text[:60]:<60} {int(pct * 100):3d}%")
            sys.stdout.flush()
            _progress_open[0] = True
            if pct >= 1:
                _end_progress()


def _end_progress():
    if _progress_open[0]:
        sys.stdout.write("\n")
        _progress_open[0] = False


def say(msg, kind="info"):
    print(f" {_ICON[kind]} {msg}", flush=True)


def ask_yes(q) -> bool:
    try:
        return input(f"{q} (e/h): ").strip().lower().startswith("e")
    except EOFError:
        return False


def conn_once():
    ths = []
    for name, host in CONFIG["check_hosts"].items():
        t = threading.Thread(target=lambda n=name, h=host: CONN.__setitem__(n, tcp_check(h, 443, 3)))
        t.start(); ths.append(t)
    for t in ths:
        t.join()


# ---------------------------------------------------------------- komutlar
def cmd_info(a):
    print(f" Sistem      : {platform_summary()}")
    print(f" Veri klasörü: {ROOT}")
    print(f" Sürümler    : {', '.join(local_versions()) or '(yok)'}")
    js = list_javas(True)
    print(f" Java        : {', '.join(str(j['major']) for j in js) or '(yok)'}")
    print(f" Hesaplar    : {', '.join(SETTINGS['accounts']) or '(yok)'}  seçili: {SETTINGS['account'] or '-'}")
    print(f" RAM ayarı   : {SETTINGS['ram']} MB (sistemde {total_ram_mb()} MB)")
    print(f" Oda kodu    : {'ayarlı' if SETTINGS.get('room') else 'kapalı'}")
    print(f" Yazılım GL  : {'açık' if SETTINGS.get('soft_gl') else 'kapalı'} (kullanılabilir: {'evet' if mesa_available() else 'hayır'})")
    return 0


def cmd_versions(a):
    loc = local_versions()
    if a.installed:
        print("\n".join(loc) or "(kurulu sürüm yok)")
        return 0
    remote, online = remote_releases(a.refresh)
    if not online and a.refresh:
        say("Liste güncellenemedi (internet yok?), önbellek gösteriliyor.", "warn")
    shown = 0
    for v in remote:
        if (a.all or v["type"] == "release") and shown < (500 if a.all else 40):
            print(f" {v['id']:<14}{'  [kurulu]' if v['id'] in loc else ''}")
            shown += 1
    for v in loc:
        if not any(r["id"] == v for r in remote):
            print(f" {v:<14}  [kurulu]")
    return 0


def cmd_install(a):
    if not safe_id(a.version):
        raise CliError("Geçersiz sürüm adı.")
    install_version(a.version)
    if a.fabric:
        install_fabric(a.version)
    say(f"{a.version} hazır.", "ok")
    return 0


def cmd_play(a):
    acc = a.account or SETTINGS["account"]
    if not acc:
        raise CliError("Hesap yok. Önce: mcl account add ISIM")
    if a.ram:
        SETTINGS["ram"] = a.ram
    mode, ip = "solo", ""
    if a.join:
        mode, ip = "ip", a.join
    elif a.lan:
        init_net(acc)
        threading.Thread(target=lan_loop, daemon=True).start()
        say("Ağdaki sunucu aranıyor (4 sn)...")
        time.sleep(4)
        mode = "net"
    do_play(a.version, acc, mode, ip)
    p = GAME["proc"]
    if p and not a.no_wait:
        say("Oyun açık. Terminali kapatsan da oyun kapanmaz; beklemeyi bırakmak için Ctrl+C.")
        try:
            p.wait()
            time.sleep(1)
        except KeyboardInterrupt:
            print()
    return 0


def cmd_account(a):
    if a.action == "list":
        for n in SETTINGS["accounts"]:
            print(f" {'*' if n == SETTINGS['account'] else ' '} {n}")
        return 0
    if not a.name:
        raise CliError("İsim gerekli.")
    if a.action in ("add", "use"):
        if not valid_name(a.name):
            raise CliError("Kullanıcı adı 3-16 karakter olmalı (harf, rakam, _).")
        if a.name not in SETTINGS["accounts"]:
            if a.action == "use":
                raise CliError("Böyle bir hesap yok. Önce: account add")
            SETTINGS["accounts"].append(a.name)
        SETTINGS["account"] = a.name
    elif a.action == "remove":
        if a.name in SETTINGS["accounts"]:
            SETTINGS["accounts"].remove(a.name)
        if SETTINGS["account"] == a.name:
            SETTINGS["account"] = SETTINGS["accounts"][0] if SETTINGS["accounts"] else ""
    save_settings()
    say("Tamam.", "ok")
    return 0


def cmd_java(a):
    if a.action == "install":
        if not a.major:
            raise CliError("Sürüm ver: java install 21")
        install_java(a.major)
        return 0
    for j in list_javas(True):
        print(f" Java {j['major']:<3} {j['path']}")
    return 0


def cmd_doctor(a):
    init_net(SETTINGS["account"] or "PC")
    conn_once()
    icons = {"ok": "✓", "warn": "!", "err": "✕"}

    def show(res):
        for c in res:
            print(f" {icons[c['status']]} {c['title']}: {c['detail']}")

    res = run_doctor()
    show(res)
    if a.fix:
        todo = [c["fix"] for c in res if c["fix"] and c["status"] in ("err", "warn") and c["fix"]["id"] in SAFE_AUTO_FIXES]
        if todo:
            print("\n Onarım başlıyor...")
            for fx in todo:
                try:
                    do_fix(fx["id"], fx["arg"])
                except Exception as e:
                    say(f"{fx['id']} başarısız: {e}", "err")
            print("\n Tekrar taranıyor...")
            res = run_doctor()
            show(res)
        else:
            say("Otomatik onarılacak bir şey yok.", "ok")
    bad = sum(1 for c in res if c["status"] == "err")
    warn = sum(1 for c in res if c["status"] == "warn")
    print(f"\n Sonuç: {bad} sorun, {warn} uyarı." + ("" if a.fix or not (bad or warn) else "  Onarmak için: doctor --fix"))
    return 1 if bad else 0


def cmd_repair(a):
    v = a.version or SETTINGS.get("last_version")
    if not v:
        raise CliError("Sürüm ver: repair 1.21.1")
    do_fix("repair_version", v)
    return 0


def cmd_server(a):
    init_net(SETTINGS["account"] or "PC")
    if a.ram:
        SETTINGS["ram"] = a.ram
    if not SETTINGS["eula"] and not (ROOT / "servers" / a.version / "eula.txt").exists():
        if not a.eula:
            raise CliError("Sunucu için Mojang EULA'sı (aka.ms/MinecraftEULA) kabul edilmeli. Kabul ediyorsan --eula ekle.")
        SETTINGS["eula"] = True
        save_settings()
    start_server(a.version)
    say("Sunucu çalışıyor. Durdurmak için Ctrl+C.", "ok")
    try:
        while server_alive():
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    stop_server()
    return 0


def cmd_net(a):
    n = init_net(SETTINGS["account"] or "PC")
    threading.Thread(target=lan_loop, daemon=True).start()
    say(f"{a.seconds} sn dinleniyor...")
    time.sleep(a.seconds)
    print(f" Bu PC: {n.ip}  puan {n.score}  önerilen sunucu: {n.leader()}")
    ps = n.peers()
    for p in ps:
        print(f"   {p['ip']:<15} {p['name']:<14} puan {p['score']:<5} {'SUNUCU ' + p['addr'] if p['mode'] == 'host' else ''}")
    if not ps:
        print("   (başka launcher yok; okul ağı broadcast'i engelliyor olabilir)")
    now = time.time()
    for w in LAN_WORLDS.values():
        if now - w["t"] < 8:
            print(f"   LAN dünyası: {w['motd']} -> {w['ip']}:{w['port']}")
    if n.rejected:
        say(f"{n.rejected} yabancı/imzasız paket reddedildi.", "warn")
    return 0


def cmd_room(a):
    SETTINGS["room"] = "" if a.off else (a.code or "")[:32]
    save_settings()
    say("Oda kodu " + ("ayarlandı." if SETTINGS["room"] else "kapatıldı."), "ok")
    return 0


def cmd_mods(a):
    if a.action == "audit":
        rows = audit_mods(not a.offline)
        for r in rows:
            st = "bozuk jar" if r["broken"] else ("✓ " + r["project"]) if r["status"] == "known" else "doğrulanmadı" if r["status"] == "offline" else "⚠ bilinmiyor"
            print(f" {r['name']:<28} {r['version']:<12} {r['sha']}  {st}")
        if not rows:
            print(" mods klasöründe .jar yok.")
        return 0
    if a.action == "sync":
        if not a.ip:
            raise CliError("IP ver: mods sync 10.0.0.5")
        p = mods_plan(a.ip)
        print(f" Kaynak: {p['host'] or a.ip}  sürüm: {p['version'] or '-'}  zaten aynı: {p['same']}")
        for x in p["add"]:
            print(f"   + {x['file']}{' (güncelleme)' if x['replace'] else ''}")
        for x in p["extra"]:
            print(f"   - {x}  (sende var, onda yok)")
        if not p["add"] and not (p["extra"] and a.remove_extra):
            say("Yapılacak bir şey yok.", "ok")
            return 0
        if not a.yes and not ask_yes("Uygulansın mı"):
            return 0
        do_mods_apply(a.ip, a.remove_extra)
        return 0
    if a.action == "share":
        if not SETTINGS.get("room"):
            raise CliError("Önce oda kodu ayarla: mcl room KOD")
        init_net(SETTINGS["account"] or "PC")
        SHARE["on"] = True
        start_sync_server()
        say("Mod paketi paylaşılıyor (oda koduyla korumalı). Durdurmak için Ctrl+C.", "warn")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            SHARE["on"] = False
            stop_sync_server(True)
        return 0
    raise CliError("mods audit | sync | share")


def cmd_backup(a):
    do_backup()
    return 0


def cmd_pack(a):
    make_pack(a.out)
    return 0


def cmd_unpack(a):
    unpack_pack(a.file)
    return 0


def cmd_clean(a):
    clean_cache()
    return 0


def cmd_ui(a, mode):
    from .web import start_ui
    start_ui(mode, **({"open_browser": not a.no_browser, "port": a.port} if mode != "gui" else {}))
    return 0


def cmd_menu(a):
    items = [("Oyna", lambda: cmd_play(argparse.Namespace(version=input("  Sürüm: ").strip(), account=None, join=None, lan=False, ram=None, no_wait=False))),
             ("Sürüm indir", lambda: cmd_install(argparse.Namespace(version=input("  Sürüm: ").strip(), fabric=False))),
             ("Doktor (tara + onar)", lambda: cmd_doctor(argparse.Namespace(fix=True))),
             ("Java kur", lambda: cmd_java(argparse.Namespace(action="install", major=int(input("  8/17/21/25: ") or 21)))),
             ("Hesap ekle", lambda: cmd_account(argparse.Namespace(action="add", name=input("  Kullanıcı adı: ").strip()))),
             ("Ağ (launcher'ları ara)", lambda: cmd_net(argparse.Namespace(seconds=5))),
             ("Sistem bilgisi", lambda: cmd_info(argparse))]
    while True:
        print("\n=== MC Launcher ===")
        for i, (t, _) in enumerate(items, 1):
            print(f" {i}) {t}")
        print(" 0) Çıkış")
        try:
            c = input(" > ").strip()
        except (EOFError, KeyboardInterrupt):
            return 0
        if c in ("0", "q", ""):
            return 0
        if c.isdigit() and 1 <= int(c) <= len(items):
            try:
                items[int(c) - 1][1]()
            except (CliError, RuntimeError, ValueError) as e:
                say(str(e), "err")


# ---------------------------------------------------------------- ayrıştırıcı
def build_parser():
    p = argparse.ArgumentParser(prog="mcl", description="MC Launcher: güvenli, LAN odaklı, kolay onarılan Minecraft launcher'ı. "
                                                         "Argümansız çalıştırırsan arayüz açılır.")
    sub = p.add_subparsers(dest="cmd")
    for name, h in (("gui", "masaüstü penceresi"), ("web", "tarayıcıda arayüz (her sistemde)")):
        s = sub.add_parser(name, help=h)
        s.add_argument("--no-browser", action="store_true", help="tarayıcıyı kendiliğinden açma")
        s.add_argument("--port", type=int, default=0)
    sub.add_parser("menu", help="metin menüsü")
    sub.add_parser("info", help="sistem ve kurulum bilgisi")
    s = sub.add_parser("versions", help="sürüm listesi")
    s.add_argument("--all", action="store_true"); s.add_argument("--installed", action="store_true"); s.add_argument("--refresh", action="store_true")
    s = sub.add_parser("install", help="sürüm indir/doğrula")
    s.add_argument("version"); s.add_argument("--fabric", action="store_true")
    s = sub.add_parser("play", help="oyunu başlat")
    s.add_argument("version"); s.add_argument("-a", "--account"); s.add_argument("--join", metavar="IP:PORT")
    s.add_argument("--lan", action="store_true", help="ağdaki sunucuya otomatik katıl"); s.add_argument("--ram", type=int)
    s.add_argument("--no-wait", action="store_true")
    s = sub.add_parser("account", help="hesaplar")
    s.add_argument("action", choices=["list", "add", "use", "remove"]); s.add_argument("name", nargs="?")
    s = sub.add_parser("java", help="Java'lar")
    s.add_argument("action", choices=["list", "install"], nargs="?", default="list"); s.add_argument("major", type=int, nargs="?")
    s = sub.add_parser("doctor", help="tara (ve --fix ile onar)")
    s.add_argument("--fix", action="store_true")
    s = sub.add_parser("repair", help="sürümü hash ile doğrula/onar")
    s.add_argument("version", nargs="?")
    s = sub.add_parser("server", help="Paper sunucusu (ön planda)")
    s.add_argument("version"); s.add_argument("--ram", type=int); s.add_argument("--eula", action="store_true")
    s = sub.add_parser("net", help="ağdaki launcher'ları ve LAN dünyalarını göster")
    s.add_argument("--seconds", type=int, default=5)
    s = sub.add_parser("room", help="oda kodu (LAN güvenliği)")
    s.add_argument("code", nargs="?"); s.add_argument("--off", action="store_true")
    s = sub.add_parser("mods", help="mod denetimi / LAN mod eşitleme")
    s.add_argument("action", choices=["audit", "sync", "share"]); s.add_argument("ip", nargs="?")
    s.add_argument("--offline", action="store_true"); s.add_argument("--yes", action="store_true"); s.add_argument("--remove-extra", action="store_true")
    sub.add_parser("backup", help="dünyaları yedekle")
    s = sub.add_parser("pack", help="flash bellek için taşınabilir paket (zip + sha256)")
    s.add_argument("--out")
    s = sub.add_parser("unpack", help="paketi doğrulayıp aç")
    s.add_argument("file")
    sub.add_parser("clean", help="geçici dosyaları temizle")
    return p


def _free_console_if_sole_owner():
    """Windows'ta çift tıklamayla açılan exe, siyah konsol penceresini kapatır (cmd'den açılırsa dokunmaz)."""
    if IS_WIN and getattr(sys, "frozen", False):
        try:
            import ctypes
            k = ctypes.windll.kernel32
            if k.GetConsoleProcessList((ctypes.c_uint * 4)(), 4) == 1:
                k.FreeConsole()
        except Exception:
            pass


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if not argv:
        _free_console_if_sole_owner()
        from .web import start_ui
        start_ui("auto")
        return 0
    a = build_parser().parse_args(argv)
    if a.cmd in ("gui", "web"):
        return cmd_ui(a, a.cmd)
    SINKS.append(cli_sink)
    table = {"info": cmd_info, "versions": cmd_versions, "install": cmd_install, "play": cmd_play, "account": cmd_account,
             "java": cmd_java, "doctor": cmd_doctor, "repair": cmd_repair, "server": cmd_server, "net": cmd_net,
             "room": cmd_room, "mods": cmd_mods, "backup": cmd_backup, "pack": cmd_pack, "unpack": cmd_unpack,
             "clean": cmd_clean, "menu": cmd_menu}
    if a.cmd not in table:
        build_parser().print_help()
        return 0
    try:
        return table[a.cmd](a) or 0
    except CliError as e:
        say(str(e), "err")
        return 2
    except RuntimeError as e:
        say(str(e), "err")
        return 1
    except KeyboardInterrupt:
        print()
        return 130
