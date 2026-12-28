# -*- coding: utf-8 -*-
"""Derleme yardımcısı (GitHub Actions kullanır): python build.py build | python build.py pack ADI"""
import os, shutil, sys
from pathlib import Path

EXTRAS = ["config.json", "THIRD_PARTY.txt", "README.txt", "TAMIR.bat", "TAMIR.ps1", "TAMIR.sh", "mcl.cmd", "mcl.ps1", "mcl.sh"]
OUT = Path("dist") / "MCLauncher"


def build():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Windows CI konsolu cp1252
    import PyInstaller.__main__ as P
    args = ["app.py", "--noconfirm", "--name", "MCLauncher", "--console", "--add-data", f"ui{os.pathsep}ui",
            "--collect-submodules", "mcl", "--collect-all", "minecraft_launcher_lib"]
    try:
        import webview  # noqa
        args += ["--collect-all", "webview"]
    except ImportError:
        print("pywebview yok: bu derleme sadece tarayıcı/CLI modunda çalışır.")
    P.run(args)
    for f in EXTRAS:
        if Path(f).exists():
            shutil.copy2(f, OUT / f)
            if f.endswith((".sh",)):
                os.chmod(OUT / f, 0o755)


def pack(name):
    if sys.platform == "win32":
        shutil.make_archive(name, "zip", "dist", "MCLauncher")
        print(name + ".zip")
    else:
        shutil.make_archive(name, "gztar", "dist", "MCLauncher")      # exec izinleri korunur
        print(name + ".tar.gz")


if __name__ == "__main__":
    {"build": build, "pack": lambda: pack(sys.argv[2])}[sys.argv[1]]()
