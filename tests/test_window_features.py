"""iCloud window: quick links, drag and drop, remembered size. Skipped without WebKit or a display.

Run with:  xvfb-run python3 -m pytest tests/test_window_features.py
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
    from gi.repository import Adw, Gdk, Gio, GLib, Gtk
except (ImportError, ValueError):
    pytest.skip("WebKitGTK 6.0 nicht installiert", allow_module_level=True)
if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) or not Gtk.init_check():
    pytest.skip("kein Display", allow_module_level=True)

from icloud_gnome import icloud_window as iw  # noqa: E402
from icloud_gnome import netsec, settings, webview  # noqa: E402


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = f"<html><body>{self.path}</body></html>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def spin(cond, timeout=10.0):
    ctx = GLib.MainContext.default()
    end = GLib.get_monotonic_time() + int(timeout * 1e6)
    while not cond() and GLib.get_monotonic_time() < end:
        ctx.iteration(False)
    return cond()


@pytest.fixture
def local_apple(tmp_path, monkeypatch):
    Adw.init()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setattr(webview, "host_allowed", lambda uri: uri.startswith(base))
    monkeypatch.setattr(iw, "host_allowed", lambda uri: uri.startswith(base))
    rules = [netsec.content_filter_rules(())[0], netsec._host_rule("http", "127.0.0.1")]
    monkeypatch.setattr(netsec, "content_filter_json", lambda bases=None: json.dumps(rules))
    monkeypatch.setattr(iw, "HOME_URL", base)
    monkeypatch.setattr(settings, "config_dir", lambda: str(tmp_path / "cfg"))
    yield base
    srv.shutdown()


def test_quick_link_and_switching_apps(local_apple):
    win = iw.ICloudWindow(None, [], lambda c: None, start_path="/photos/")
    win.present()
    try:
        assert spin(lambda: (win._view.get_uri() or "").endswith("/photos/"))
        win.open_path("/notes/")
        assert spin(lambda: (win._view.get_uri() or "").endswith("/notes/"))
    finally:
        win.destroy()


class FakeDrop:
    def __init__(self, internal, formats):
        self._internal, self._formats = internal, formats

    def get_drag(self):
        return object() if self._internal else None

    def get_formats(self):
        return self._formats


def test_dropped_files_are_uploaded(local_apple, tmp_path):
    uploads = []
    win = iw.ICloudWindow(None, [], lambda c: None, on_upload=uploads.append)
    try:
        files_only = Gdk.ContentFormats.new_for_gtype(Gdk.FileList)
        assert win._drop_accept(None, FakeDrop(False, files_only))
        # Moving things around inside the page stays with the page.
        assert not win._drop_accept(None, FakeDrop(True, files_only))
        assert not win._drop_accept(None, FakeDrop(False, Gdk.ContentFormats.new(["text/plain"])))

        a, b = tmp_path / "a.jpg", tmp_path / "b.pdf"
        a.write_bytes(b"1")
        b.write_bytes(b"2")
        files = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(a)),
                                            Gio.File.new_for_path(str(b))])
        assert win._on_drop(None, files, 0, 0)
        assert uploads == [[str(a), str(b)]]
        assert not win._drop_banner.get_revealed()
    finally:
        win.destroy()


def test_drop_without_upload_handler_is_refused(local_apple):
    win = iw.ICloudWindow(None, [], lambda c: None)
    try:
        files_only = Gdk.ContentFormats.new_for_gtype(Gdk.FileList)
        assert not win._drop_accept(None, FakeDrop(False, files_only))
    finally:
        win.destroy()


def test_size_is_remembered(local_apple):
    closed = []
    win = iw.ICloudWindow(None, [], closed.append)
    win.set_default_size(900, 640)
    win.present()
    assert spin(lambda: win.get_width() > 0)
    win.close()
    assert spin(lambda: closed)
    saved = settings.load()["window"]
    assert (saved["width"], saved["height"], saved["maximized"]) == (900, 640, False)

    again = iw.ICloudWindow(None, [], lambda c: None)
    try:
        assert again.get_default_size() == (900, 640)
        again.present()
        assert spin(lambda: again.get_width() > 0)
        again.close()  # no drift: opened and closed unchanged
        assert spin(lambda: again._handed_back)
        spin(lambda: False, 0.5)
        assert (settings.load()["window"]["width"], settings.load()["window"]["height"]) == (900, 640)
    finally:
        again.destroy()


def test_position_on_x11():
    from icloud_gnome import winpos
    win = Gtk.Window(default_width=300, default_height=200)
    win.present()
    try:
        assert spin(lambda: win.get_width() > 0)
        if winpos.get_position(win) is None:
            pytest.skip("kein X11")
        assert winpos.move(win, 123, 77)
        assert spin(lambda: winpos.get_position(win) == (123, 77), 3)
        display = win.get_display()
        assert winpos.on_screen(display, 123, 77, 300, 200)
        assert not winpos.on_screen(display, -5000, -5000, 300, 200)
    finally:
        win.destroy()
