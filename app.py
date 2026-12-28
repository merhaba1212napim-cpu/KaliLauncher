# -*- coding: utf-8 -*-
"""MC Launcher giriş noktası.

  python app.py            -> arayüz (pencere ya da tarayıcı)
  python app.py doctor --fix   -> tara ve onar
  python app.py --help     -> tüm komutlar
"""
import sys

if __name__ == "__main__":
    from mcl.cli import main
    sys.exit(main(sys.argv[1:]))
