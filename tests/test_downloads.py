"""Downloads from the iCloud window in a real WebKitGTK. Skipped without WebKit or a display.

Run with:  xvfb-run python3 -m pytest tests/test_downloads.py

A local HTTP server stands in for Apple (127.0.0.1 over http instead of Apple
over https). It offers the three ways icloud.com hands out files: a link with
a download attribute, a response marked as attachment, and a blob: link
built in the page (how Photos downloads an image).
"""

import http.server
import json
import os
import threading

import pytest

gi = pytest.importorskip("gi")
try:
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Adw, GLib, Gtk
except (ImportError, ValueError):
    pytest.skip("WebKitGTK 6.0 nicht installiert", allow_module_level=True)
if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) or not Gtk.init_check():
    pytest.skip("kein Display", allow_module_level=True)

from icloud_gnome import icloud_window as iw  # noqa: E402
from icloud_gnome import netsec, webview  # noqa: E402

JPG = b"\xff\xd8\xff\xe0" + b"x" * 100
PAGE = b"""<html><body>
<a id=a1 href="/photo.jpg" download="Foto1.jpg">download attribute</a>
<a id=a2 href="/attach.jpg">attachment</a>
<script>
async function blobdl() {
  const b = await (await fetch('/photo.jpg')).blob();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(b); a.download = 'Foto3.jpg';
  document.body.appendChild(a); a.click();
}
</script></body></html>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            body, ctype, extra = PAGE, "text/html", {}
        else:
            body, ctype = JPG, "image/jpeg"
            extra = ({"Content-Disposition": 'attachment; filename="Foto2.jpg"'}
                     if self.path == "/attach.jpg" else {})
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def test_downloads_land_in_download_folder(tmp_path, monkeypatch):
    Adw.init()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    monkeypatch.setattr(webview, "host_allowed", lambda uri: uri.startswith(base))
    monkeypatch.setattr(iw, "host_allowed", lambda uri: uri.startswith(base))
    monkeypatch.setattr(iw, "is_apple_blob", lambda uri: uri.startswith("blob:" + base))
    rules = [netsec.content_filter_rules(())[0], netsec._host_rule("http", "127.0.0.1"),
             {"trigger": {"url-filter": "^blob:"}, "action": {"type": "ignore-previous-rules"}}]
    monkeypatch.setattr(netsec, "content_filter_json", lambda bases=None: json.dumps(rules))
    monkeypatch.setattr(iw, "HOME_URL", base)
    monkeypatch.setattr(iw, "download_folder", lambda: str(tmp_path))

    win = iw.ICloudWindow(None, [], lambda c: None)
    win.present()
    loop = GLib.MainLoop()
    steps = ["document.getElementById('a1').click()",
             "document.getElementById('a2').click()", "blobdl()"]

    def run(i=0):
        if i < len(steps):
            win._view.evaluate_javascript(steps[i], -1, None, None, None, None, None)
            GLib.timeout_add(1500, lambda: (run(i + 1), False)[1])
        else:
            GLib.timeout_add(1500, lambda: (loop.quit(), False)[1])

    GLib.timeout_add(2500, lambda: (run(), False)[1])
    GLib.timeout_add(20000, lambda: (loop.quit(), False)[1])
    loop.run()
    win.destroy()
    srv.shutdown()

    assert sorted(os.listdir(tmp_path)) == ["Foto1.jpg", "Foto2.jpg", "Foto3.jpg"]
    assert (tmp_path / "Foto3.jpg").read_bytes() == JPG
