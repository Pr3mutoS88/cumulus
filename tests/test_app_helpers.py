"""Small decisions in app.py: tray icon, upload message, quick links."""

import pytest

gi = pytest.importorskip("gi")
try:
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("WebKit", "6.0")
    from icloud_gnome import app
except (ImportError, ValueError):
    pytest.skip("GTK4/libadwaita/WebKit nicht installiert", allow_module_level=True)

from icloud_gnome.config import ICLOUD_APPS  # noqa: E402
from icloud_gnome.icloud_window import app_url  # noqa: E402


def test_icon_variant():
    assert app.tray_icon_variant("auto", True) == "panel-dark"
    assert app.tray_icon_variant("auto", False) == "panel-light"
    assert app.tray_icon_variant("dark", False) == "panel-dark"
    assert app.tray_icon_variant("light", True) == "panel-light"
    assert app.tray_icon_variant("color", True) == ""


def test_upload_summary():
    assert app.upload_summary(["a.jpg"], []) == "„a.jpg“ liegt jetzt in iCloud Drive."
    assert app.upload_summary(["a", "b"], [("c", "x")]) == \
        "2 Dateien liegen jetzt in iCloud Drive. Bei 1 hat es nicht geklappt."
    assert app.upload_summary([], [("c", "HTTP 500")]) == \
        "„c“ konnte nicht hochgeladen werden: HTTP 500"
    assert app.upload_summary([], [("c", "e"), ("d", "f")]).startswith("2 Dateien konnten")


def test_quick_links_are_icloud_pages():
    keys = [k for k, _p in ICLOUD_APPS]
    assert keys == ["photos", "iclouddrive", "mail", "notes", "calendar"]
    for key, path in ICLOUD_APPS:
        assert app.app_label(key)
        assert app_url(path).startswith("https://www.icloud.com/")


class FakeStack:
    def __init__(self, page):
        self.page = page

    def get_visible_child_name(self):
        return self.page


@pytest.mark.parametrize("page, expected", [
    ("account", ["icloud"]), ("login", ["login"]), ("busy", [])])
def test_tray_click(page, expected):
    calls = []
    fake = type("W", (), {})()
    fake._stack = FakeStack(page)
    fake._open_icloud = lambda: calls.append("icloud")
    fake.start_login = lambda: calls.append("login")
    app.MainWindow.tray_click(fake)
    assert calls == expected


def test_tray_tooltip():
    lines = ["Katrin", "katrin@example.com", "10 Fotos", "5 Kontakte"]
    assert app.tray_tooltip("account", lines) == "Angemeldet als katrin@example.com"
    assert app.tray_tooltip("account", ["", "…", "", ""]) == "Bei iCloud angemeldet"
    assert app.tray_tooltip("login", []) == "Nicht angemeldet"
    assert app.tray_tooltip("account", lines, "Hochladen: 5 %") == "Hochladen: 5 %"
