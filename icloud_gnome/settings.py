"""Small user settings: download folder, window size and place, tray icon, autostart.

Stored as JSON in ~/.config/cumulus/settings.json (readable only by the
user). Nothing secret goes in here: no cookies, no account data. Autostart is
the usual XDG way, a .desktop file in ~/.config/autostart.
"""

from __future__ import annotations

import json
import os
from typing import Any

from gi.repository import GLib

from .config import APP_ID, APP_NAME, APP_SLUG

ICON_STYLES = ("auto", "light", "dark", "color")

DEFAULTS: dict[str, Any] = {
    "download_dir": "",      # empty: the system's Downloads folder
    "window": {},            # {"width", "height", "maximized", "x", "y"}
    "tray_icon": "auto",     # one of ICON_STYLES
}


def config_dir() -> str:
    return os.path.join(GLib.get_user_config_dir(), APP_SLUG)


def settings_path() -> str:
    return os.path.join(config_dir(), "settings.json")


def _clean(data: Any) -> dict[str, Any]:
    """Only known keys with sane types; anything else falls back to the default."""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    if not isinstance(data, dict):
        return out
    if isinstance(data.get("download_dir"), str):
        out["download_dir"] = data["download_dir"]
    if data.get("tray_icon") in ICON_STYLES:
        out["tray_icon"] = data["tray_icon"]
    win = data.get("window")
    if isinstance(win, dict):
        clean = {}
        for key in ("width", "height", "x", "y"):
            value = win.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and abs(value) < 100000:
                clean[key] = value
        if isinstance(win.get("maximized"), bool):
            clean["maximized"] = win["maximized"]
        out["window"] = clean
    return out


def load() -> dict[str, Any]:
    try:
        with open(settings_path(), encoding="utf-8") as f:
            return _clean(json.load(f))
    except (OSError, ValueError):
        return _clean(None)


def save(data: dict[str, Any]) -> None:
    """Write atomically (new file, then rename), readable only by the user."""
    folder = config_dir()
    os.makedirs(folder, mode=0o700, exist_ok=True)
    new = settings_path() + ".new"
    fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(_clean(data), f, indent=2, ensure_ascii=False)
        os.replace(new, settings_path())
    except BaseException:
        try:
            os.unlink(new)
        except OSError:
            pass
        raise


def update(**changes: Any) -> dict[str, Any]:
    data = load()
    data.update(changes)
    try:
        save(data)
    except OSError:
        pass  # a setting that cannot be saved is not worth an error dialog
    return _clean(data)


# -- download folder ------------------------------------------------------------

def system_download_dir() -> str:
    return (GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
            or os.path.join(GLib.get_home_dir(), "Downloads"))


def download_dir() -> str:
    """The chosen folder if it still exists, else the system's Downloads folder."""
    chosen = load()["download_dir"]
    if chosen and os.path.isabs(chosen) and os.path.isdir(chosen):
        return chosen
    folder = system_download_dir()
    os.makedirs(folder, exist_ok=True)
    return folder


# -- autostart ------------------------------------------------------------------

def in_flatpak() -> bool:
    return os.path.exists("/.flatpak-info")


def autostart_path() -> str:
    base = GLib.get_user_config_dir()
    if in_flatpak():
        # The sandbox has its own config folder; autostart is read from the real one.
        base = os.environ.get("HOST_XDG_CONFIG_HOME") or os.path.join(GLib.get_home_dir(), ".config")
    return os.path.join(base, "autostart", f"{APP_ID}.desktop")


def autostart_entry() -> str:
    # Inside Flatpak the command lives in the sandbox: start it through flatpak.
    command = f"flatpak run {APP_ID}" if in_flatpak() else APP_SLUG
    return f"""[Desktop Entry]
Type=Application
Name={APP_NAME}
Exec={command}
Icon={APP_ID}
Terminal=false
X-GNOME-Autostart-enabled=true
NoDisplay=true
"""


def autostart_enabled() -> bool:
    path = autostart_path()
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return False
    # Desktops let the user switch an entry off without deleting it.
    lowered = text.replace(" ", "").lower()
    return "hidden=true" not in lowered and "x-gnome-autostart-enabled=false" not in lowered


def set_autostart(enabled: bool) -> None:
    path = autostart_path()
    if enabled:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(autostart_entry())
    else:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
