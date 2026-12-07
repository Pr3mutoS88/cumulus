"""Runs the content filter in a real WebKitGTK. Skipped without WebKit or a display.

Run with:  xvfb-run python3 -m pytest tests/test_webkit_filter.py
"""

import http.server
import json
import os
import threading

import pytest

gi = pytest.importorskip("gi")
try:
    gi.require_version("Gtk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import GLib, Gtk, WebKit
except (ImportError, ValueError):
    pytest.skip("WebKitGTK 6.0 nicht installiert", allow_module_level=True)
if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) or not Gtk.init_check():
    pytest.skip("kein Display", allow_module_level=True)

from icloud_gnome import netsec  # noqa: E402


def _run(timeout_ms, start):
    loop = GLib.MainLoop()
    out = {}
    start(loop, out)
    GLib.timeout_add(timeout_ms, loop.quit)
    loop.run()
    return out


def _compile(tmp_path, rules_json):
    def start(loop, out):
        store = WebKit.UserContentFilterStore.new(str(tmp_path))

        def done(st, res):
            try:
                out["filter"] = st.save_finish(res)
            except GLib.Error as e:
                out["error"] = e.message
            loop.quit()
        store.save("t", GLib.Bytes.new(rules_json.encode()), None, done)
    return _run(10000, start)


def test_real_rules_compile_in_webkit(tmp_path):
    out = _compile(tmp_path, netsec.content_filter_json())
    assert "error" not in out, out.get("error")
    assert out.get("filter") is not None


def test_webkit_blocks_foreign_subresources(tmp_path):
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    # Same generator as production, with 127.0.0.1 standing in for Apple and
    # http standing in for https (no real Apple servers in a test).
    rules = [netsec.content_filter_rules(())[0], netsec._host_rule("http", "127.0.0.1")]
    flt = _compile(tmp_path, json.dumps(rules))["filter"]
    ucm = WebKit.UserContentManager()
    ucm.add_filter(flt)
    view = WebKit.WebView(user_content_manager=ucm)
    win = Gtk.Window(child=view)
    win.present()
    base = f"http://127.0.0.1:{port}/"
    html = f"""<img src="{base}allowed-img">
      <img src="http://localhost:{port}/foreign-img">
      <script>fetch("http://localhost:{port}/foreign-fetch");
              fetch("{base}allowed-fetch");
              new Image().src = "http://localhost:{port}/foreign-beacon";</script>"""

    def start(loop, out):
        view.load_html(html, base)
    _run(4000, start)
    srv.shutdown()
    win.destroy()
    assert "/allowed-img" in seen and "/allowed-fetch" in seen
    assert not [p for p in seen if p.startswith("/foreign")], seen
