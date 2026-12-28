# -*- coding: utf-8 -*-
"""ARAYÜZ BAŞLATICILAR: masaüstü penceresi (pywebview) ve tarayıcı modu (her işletim sisteminde çalışır).

Tarayıcı modu güvenliği: sadece 127.0.0.1'e bağlanır, her istekte rastgele oturum anahtarı ister,
Host/Origin başlıklarını denetler (DNS rebinding ve başka site çağrılarına karşı).
"""
import secrets, threading, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from .base import *
from .lan import init_net, failover_loop, conn_loop, lan_loop, stop_server
from .api import Api
from .extras import chat_loop

UI = res_dir() / "ui"
STATIC = {"/": "index.html", "/index.html": "index.html", "/style.css": "style.css", "/app.js": "app.js", "/extra.js": "extra.js"}
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "application/javascript; charset=utf-8"}


def start_background():
    """Ağ keşfi, bağlantı denetimi, LAN dinleyicisi ve sunucu devralma iş parçacıkları."""
    init_net(SETTINGS["account"] or "PC")
    for fn in (failover_loop, conn_loop, lan_loop, chat_loop):
        threading.Thread(target=fn, daemon=True).start()


# ---------------------------------------------------------------- masaüstü penceresi
def start_gui():
    import webview                      # Windows/macOS'ta; yoksa ImportError -> tarayıcı moduna düşülür
    start_background()
    win = {}

    def sink(ev, data):
        if win.get("w"):
            win["w"].evaluate_js("window.onEvent(%s)" % json.dumps({"ev": ev, **data}, ensure_ascii=False))

    SINKS.append(sink)
    win["w"] = webview.create_window("MC Launcher", url=str(UI / "index.html"), js_api=Api(), width=1160, height=740,
                                     min_size=(980, 640), background_color="#15171e")
    win["w"].events.closed += lambda: stop_server()
    webview.start()


# ---------------------------------------------------------------- tarayıcı modu
EVENTS, _ev_lock, _seq = [], threading.Lock(), [0]
CTX = {"token": "", "port": 0, "api": None}


def _web_sink(ev, data):
    with _ev_lock:
        _seq[0] += 1
        EVENTS.append((_seq[0], {"ev": ev, **data}))
        del EVENTS[:-500]


class WebHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _host_ok(self) -> bool:
        ok = (f"127.0.0.1:{CTX['port']}", f"localhost:{CTX['port']}")
        origin = self.headers.get("Origin")
        return self.headers.get("Host", "") in ok and (not origin or origin in ("http://" + h for h in ok))

    def _auth(self) -> bool:
        return hmac.compare_digest(self.headers.get("X-MCL-Token", ""), CTX["token"])

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._host_ok():
            self.send_error(403)
            return
        path = self.path.split("?")[0]
        if path in STATIC:
            f = UI / STATIC[path]
            data = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", TYPES.get(f.suffix, "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        elif path == "/events":
            if not self._auth():
                self.send_error(403)
                return
            try:
                after = int(self.path.split("after=")[1].split("&")[0])
            except Exception:
                after = 0
            with _ev_lock:
                evs = [e for s, e in EVENTS if s > after]
                nxt = _seq[0]
            self._json({"events": evs, "next": nxt})
        else:
            self.send_error(404)

    def do_POST(self):
        if not self._host_ok() or not self._auth():
            self.send_error(403)
            return
        if not self.path.startswith("/api/"):
            self.send_error(404)
            return
        name = self.path[5:]
        api = CTX["api"]
        fn = getattr(api, name, None) if name and not name.startswith("_") else None
        if not callable(fn):
            self._json({"error": "bilinmeyen işlem"}, 404)
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            args = json.loads(self.rfile.read(n) or b"{}").get("args", [])
            self._json({"result": fn(*args)})
        except Exception as e:
            self._json({"error": str(e)}, 500)


def start_web(open_browser=True, port=0):
    start_background()
    SINKS.append(_web_sink)
    CTX["api"] = Api()
    CTX["token"] = secrets.token_urlsafe(24)
    srv = ThreadingHTTPServer(("127.0.0.1", port), WebHandler)
    CTX["port"] = srv.server_address[1]
    url = f"http://127.0.0.1:{CTX['port']}/?t={CTX['token']}"
    print(f"MC Launcher tarayıcı modu: {url}\nKapatmak için bu pencerede Ctrl+C.", flush=True)
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_server()
        srv.server_close()


def start_ui(mode="auto", **kw):
    """auto: Windows/macOS'ta pencere, olmazsa ya da Linux'ta tarayıcı modu."""
    if mode in ("auto", "gui") and (mode == "gui" or IS_WIN or IS_MAC):
        try:
            return start_gui()
        except ImportError:
            if mode == "gui":
                raise
            print("Pencere bileşeni (pywebview) yok, tarayıcı moduna geçiliyor.", flush=True)
        except Exception as e:
            if mode == "gui":
                raise
            print(f"Pencere açılamadı ({e}), tarayıcı moduna geçiliyor.", flush=True)
    return start_web(**kw)
