"""Download file names from the iCloud window. Skipped without WebKitGTK."""

import pytest

gi = pytest.importorskip("gi")
try:
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("WebKit", "6.0")
    gi.require_version("Soup", "3.0")
    from icloud_gnome import icloud_window as iw
except (ImportError, ValueError):
    pytest.skip("WebKitGTK 6.0 nicht installiert", allow_module_level=True)

from icloud_gnome import cookies as ck


@pytest.mark.parametrize("given, expected", [
    ("Foto.jpg", "Foto.jpg"),
    ("../../.bashrc", "bashrc"),
    ("/etc/passwd", "passwd"),
    ("a\\..\\b.txt", "b.txt"),
    ("", "download"),
    ("...", "download"),
])
def test_safe_filename(given, expected):
    assert iw.safe_filename(given) == expected


def test_unique_path(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    (tmp_path / "a (2).txt").write_text("x")
    assert iw.unique_path(str(tmp_path), "a.txt") == str(tmp_path / "a (3).txt")
    assert iw.unique_path(str(tmp_path), "b.txt") == str(tmp_path / "b.txt")


def test_cookie_round_trip():
    c = ck.StoredCookie("X-APPLE-WEBAUTH-TOKEN", "v", ".icloud.com", "/", True, True, 2000000000)
    assert ck.from_soup_cookie(iw.to_soup_cookie(c)) == c
