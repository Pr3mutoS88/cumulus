"""Is the panel (taskbar) dark or light? Picks the matching tray icon.

There is no common API for the panel colour, so this asks the desktop the way
it decides itself:

- Cinnamon (Linux Mint): the desktop theme (org.cinnamon.theme name). Mint's
  default "Mint-Y-Dark-…" has a dark panel, "Mint-Y-…" without Dark a light one.
- GNOME: the top bar is always dark.
- Others (KDE, XFCE, …): the system's dark/light setting (freedesktop portal),
  else the GTK theme name.

Only local settings are read; nothing leaves the PC. Changes are followed
live, so switching the theme swaps the icon.
"""

from __future__ import annotations

import os
from typing import Callable

from gi.repository import Gio, GLib

PORTAL_NAME = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
PORTAL_IFACE = "org.freedesktop.portal.Settings"


def _settings(schema_id: str) -> Gio.Settings | None:
    source = Gio.SettingsSchemaSource.get_default()
    schema = source.lookup(schema_id, True) if source else None
    return Gio.Settings.new(schema_id) if schema else None


def desktop_names(env: dict[str, str] | None = None) -> list[str]:
    env = os.environ if env is None else env
    return [d.strip().lower() for d in env.get("XDG_CURRENT_DESKTOP", "").split(":") if d.strip()]


def cinnamon_theme_is_dark(name: str) -> bool:
    lowered = name.lower()
    if "dark" in lowered:
        return True
    if "light" in lowered or lowered.startswith(("mint-y", "mint-x", "mint-l")):
        return False
    return True  # "cinnamon" (the built-in theme) and most others: dark panel


def decide(desktops: list[str], cinnamon_theme: str | None, color_scheme: int | None,
           gtk_theme: str | None) -> bool:
    """True for a dark panel. color_scheme: 0 no preference, 1 dark, 2 light."""
    if cinnamon_theme is not None and ("x-cinnamon" in desktops or "cinnamon" in desktops):
        return cinnamon_theme_is_dark(cinnamon_theme)
    if "gnome" in desktops or "ubuntu" in desktops:
        return True
    if color_scheme in (1, 2):
        return color_scheme == 1
    if gtk_theme:
        return "dark" in gtk_theme.lower()
    return True  # most panels are dark


class PanelTheme:
    """Tracks whether the panel is dark; calls ``on_change(dark)`` when it flips."""

    def __init__(self, on_change: Callable[[bool], None]) -> None:
        self._on_change = on_change
        self._cinnamon = _settings("org.cinnamon.theme")
        self._interface = _settings("org.gnome.desktop.interface")
        self._color_scheme: int | None = None
        self._subscription = 0
        self._bus: Gio.DBusConnection | None = None
        for settings in (self._cinnamon, self._interface):
            if settings is not None:
                settings.connect("changed", lambda *_a: self._recheck())
        self._watch_portal()
        self.dark = self._compute()

    def _compute(self) -> bool:
        cinnamon = self._cinnamon.get_string("name") if self._cinnamon else None
        gtk_theme = self._interface.get_string("gtk-theme") if self._interface else None
        return decide(desktop_names(), cinnamon, self._color_scheme, gtk_theme)

    def _recheck(self) -> None:
        dark = self._compute()
        if dark != self.dark:
            self.dark = dark
            self._on_change(dark)

    # -- freedesktop portal (works in Flatpak too) --------------------------------

    def _watch_portal(self) -> None:
        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            return
        self._subscription = self._bus.signal_subscribe(
            PORTAL_NAME, PORTAL_IFACE, "SettingChanged", PORTAL_PATH, None,
            Gio.DBusSignalFlags.NONE, self._portal_changed)
        self._bus.call(PORTAL_NAME, PORTAL_PATH, PORTAL_IFACE, "ReadOne",
                       GLib.Variant("(ss)", ("org.freedesktop.appearance", "color-scheme")),
                       None, Gio.DBusCallFlags.NONE, 2000, None, self._portal_read)

    def _portal_read(self, bus, result) -> None:
        try:
            (value,) = bus.call_finish(result).unpack()
        except GLib.Error:
            return  # no portal: the other sources decide
        self._set_scheme(value)

    def _portal_changed(self, _bus, _sender, _path, _iface, _signal, params) -> None:
        namespace, key, value = params.unpack()
        if namespace == "org.freedesktop.appearance" and key == "color-scheme":
            self._set_scheme(value)

    def _set_scheme(self, value) -> None:
        while isinstance(value, GLib.Variant):
            value = value.unpack()
        if isinstance(value, int):
            self._color_scheme = value
            self._recheck()

    def stop(self) -> None:
        if self._bus and self._subscription:
            self._bus.signal_unsubscribe(self._subscription)
            self._subscription = 0
