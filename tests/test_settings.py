"""Settings file, autostart entry and tray icon choice."""

import json
import os

import pytest

pytest.importorskip("gi")

from icloud_gnome import settings  # noqa: E402


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "config_dir", lambda: str(tmp_path / "cumulus"))
    monkeypatch.setattr(settings, "autostart_path", lambda: str(tmp_path / "autostart" / "x.desktop"))
    monkeypatch.setattr(settings, "system_download_dir", lambda: str(tmp_path / "Downloads"))
    return tmp_path


def test_defaults_without_file(cfg):
    assert settings.load() == {"download_dir": "", "window": {}, "tray_icon": "auto"}


def test_round_trip_and_private_file(cfg):
    settings.update(window={"width": 900, "height": 700, "x": 10, "y": -5, "maximized": False},
                    tray_icon="dark")
    data = settings.load()
    assert data["window"] == {"width": 900, "height": 700, "x": 10, "y": -5, "maximized": False}
    assert data["tray_icon"] == "dark"
    assert os.stat(settings.settings_path()).st_mode & 0o777 == 0o600
    assert not os.path.exists(settings.settings_path() + ".new")


def test_broken_or_odd_values_fall_back(cfg):
    os.makedirs(settings.config_dir())
    with open(settings.settings_path(), "w") as f:
        json.dump({"tray_icon": "rainbow", "download_dir": 5,
                   "window": {"width": "big", "height": True, "x": 3}, "cookie": "x"}, f)
    data = settings.load()
    assert data == {"download_dir": "", "window": {"x": 3}, "tray_icon": "auto"}
    with open(settings.settings_path(), "w") as f:
        f.write("{kaputt")
    assert settings.load()["tray_icon"] == "auto"


def test_download_dir(cfg):
    assert settings.download_dir() == str(cfg / "Downloads")
    assert (cfg / "Downloads").is_dir()
    chosen = cfg / "Bilder"
    chosen.mkdir()
    settings.update(download_dir=str(chosen))
    assert settings.download_dir() == str(chosen)
    chosen.rmdir()  # folder gone (e.g. USB stick): back to Downloads
    assert settings.download_dir() == str(cfg / "Downloads")
    settings.update(download_dir="relative/path")
    assert settings.download_dir() == str(cfg / "Downloads")


def test_autostart(cfg):
    assert not settings.autostart_enabled()
    settings.set_autostart(True)
    assert settings.autostart_enabled()
    text = open(settings.autostart_path()).read()
    assert "Exec=cumulus\n" in text and "[Desktop Entry]" in text
    # Switched off in the desktop's own startup settings.
    with open(settings.autostart_path(), "a") as f:
        f.write("Hidden=true\n")
    assert not settings.autostart_enabled()
    settings.set_autostart(False)
    assert not os.path.exists(settings.autostart_path())
    settings.set_autostart(False)  # twice is fine
