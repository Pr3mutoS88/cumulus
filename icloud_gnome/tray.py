"""Tray icon (StatusNotifierItem) with a small menu, using only Gio D-Bus.

GTK 4 has no tray API of its own. Cinnamon (Linux Mint), KDE, XFCE and GNOME
with the AppIndicator extension all show icons that follow the
StatusNotifierItem spec and its com.canonical.dbusmenu menu. This module
speaks both over the session bus; no extra library is needed.

The tray only talks to the local desktop: no network, no data leaves the PC.
If no tray host is running, ``Tray.available`` stays False and the app keeps
its normal window behaviour.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable

from gi.repository import Gio, GLib

WATCHER_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"
ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"

# Seconds after registering at which the item tells the tray host once more
# that icon, tooltip and menu are there. Cinnamon's tray (xapp-sn-watcher)
# asks for them exactly once, with a 5 s timeout, and never again: if Cumulus
# is busy at that moment (start-up right after booting), the host shows a red
# "image missing" square without a menu until the next change. Asking it to
# read again costs nothing when it already has everything.
ANNOUNCE_DELAYS = (2, 5, 15, 30, 60)

ITEM_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <method name="Activate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="ContextMenu"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="Scroll"><arg name="delta" type="i" direction="in"/><arg name="orientation" type="s" direction="in"/></method>
    <signal name="NewIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus"><arg name="status" type="s"/></signal>
    <signal name="NewMenu"/>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg name="parentId" type="i" direction="in"/>
      <arg name="recursionDepth" type="i" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="revision" type="u" direction="out"/>
      <arg name="layout" type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="properties" type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg name="id" type="i" direction="in"/>
      <arg name="name" type="s" direction="in"/>
      <arg name="value" type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg name="id" type="i" direction="in"/>
      <arg name="eventId" type="s" direction="in"/>
      <arg name="data" type="v" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg name="events" type="a(isvu)" direction="in"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg name="id" type="i" direction="in"/>
      <arg name="needUpdate" type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="updatesNeeded" type="ai" direction="out"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated">
      <arg name="updatedProps" type="a(ia{sv})"/>
      <arg name="removedProps" type="a(ias)"/>
    </signal>
    <signal name="LayoutUpdated">
      <arg name="revision" type="u"/>
      <arg name="parent" type="i"/>
    </signal>
  </interface>
</node>
"""


@dataclass
class MenuItem:
    label: str = ""
    callback: Callable[[], None] | None = None
    enabled: bool = True
    separator: bool = False
    children: list["MenuItem"] = field(default_factory=list)
    toggle: str = ""        # "", "checkmark" or "radio"
    checked: bool = False

    def props(self) -> dict[str, GLib.Variant]:
        if self.separator:
            return {"type": GLib.Variant("s", "separator")}
        # "_" would mark a keyboard shortcut letter: show it as it is.
        props = {"label": GLib.Variant("s", self.label.replace("_", "__")),
                 "enabled": GLib.Variant("b", self.enabled),
                 "visible": GLib.Variant("b", True)}
        if self.children:
            props["children-display"] = GLib.Variant("s", "submenu")
        if self.toggle:
            props["toggle-type"] = GLib.Variant("s", self.toggle)
            props["toggle-state"] = GLib.Variant("i", 1 if self.checked else 0)
        return props


def number_items(items: list[MenuItem]) -> dict[int, MenuItem]:
    """Ids for every item, submenus included: 1..n in menu order (0 is the root)."""
    flat: dict[int, MenuItem] = {}

    def walk(level: list[MenuItem]) -> None:
        for item in level:
            flat[len(flat) + 1] = item
            walk(item.children)

    walk(items)
    return flat


def layout_variant(items: list[MenuItem], parent_id: int = 0) -> GLib.Variant:
    """The menu (or the submenu ``parent_id``) as dbusmenu layout.

    Root id 0; items numbered as number_items.
    """
    counter = [0]
    found: list[GLib.Variant] = []

    def node(item: MenuItem) -> GLib.Variant:
        counter[0] += 1
        item_id = counter[0]
        kids = [node(child) for child in item.children]
        v = GLib.Variant("(ia{sv}av)", (item_id, item.props(), kids))
        if item_id == parent_id:
            found.append(v)
        return v

    children = [node(item) for item in items]
    if found:
        return found[0]
    root = {"children-display": GLib.Variant("s", "submenu")}
    return GLib.Variant("(ia{sv}av)", (0, root, children))


def icon_files(app_id: str, variant: str = "") -> list[str]:
    """The tray icon as PNG files, installed (.deb, Flatpak) or in the source tree.

    variant "": the coloured app icon; "panel-dark" / "panel-light": the
    one-colour cloud for dark or light panels.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    name = f"{app_id}-{variant}" if variant else app_id
    found = []
    for size in ("22x22", "32x32", "48x48", "64x64"):
        candidates = [os.path.join(d, "icons", "hicolor", size, "apps", f"{name}.png")
                      for d in GLib.get_system_data_dirs()]
        if variant:
            candidates.append(os.path.join(here, "..", "packaging", "icons", "tray", size,
                                           f"{variant}.png"))
        else:
            candidates.append(os.path.join(here, "..", "packaging", "icons", "hicolor", size,
                                           "apps", "app.png"))
        found += [p for p in candidates if os.path.isfile(p)][:1]
    return found


def icon_theme_path(paths: list[str], icon_name: str) -> str:
    """The icon folder that holds ``icon_name`` as a themed icon, for IconThemePath.

    With it the tray host finds the icon itself even when its own copy of the
    icon theme does not know it yet (e.g. right after an update, before the
    desktop rereads its icon cache): Cinnamon's tray then shows the red
    "image missing" square instead of the cloud. Empty in a Flatpak, where the
    host cannot read the app's own folders (it uses the exported icons there).
    """
    if os.path.exists("/.flatpak-info"):
        return ""
    for path in paths:
        apps = os.path.dirname(path)
        hicolor = os.path.dirname(os.path.dirname(apps))
        if (os.path.basename(path) == f"{icon_name}.png" and os.path.basename(apps) == "apps"
                and os.path.basename(hicolor) == "hicolor"):
            return os.path.dirname(hicolor)
    return ""


def _argb_from_texture(path: str) -> tuple[int, int, bytes] | None:
    """Fallback without GdkPixbuf: decode the PNG with GTK 4's own loader."""
    try:
        import gi
        gi.require_version("Gdk", "4.0")
        from gi.repository import Gdk
        texture = Gdk.Texture.new_from_filename(path)
        downloader = Gdk.TextureDownloader.new(texture)
        downloader.set_format(Gdk.MemoryFormat.A8R8G8B8)
        data, stride = downloader.download_bytes()
    except (ImportError, ValueError, AttributeError, GLib.Error):
        return None
    w, h = texture.get_width(), texture.get_height()
    raw = data.get_data()
    return w, h, b"".join(raw[y * stride:y * stride + w * 4] for y in range(h))


def argb_pixmaps(paths: list[str]) -> list[tuple[int, int, bytes]]:
    """PNG files as (width, height, ARGB32 big-endian) for IconPixmap."""
    try:
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
    except (ImportError, ValueError):
        return [p for p in map(_argb_from_texture, paths) if p]
    out = []
    for path in paths:
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file(path)
        except GLib.Error:
            fallback = _argb_from_texture(path)
            if fallback:
                out.append(fallback)
            continue
        if not pb.get_has_alpha():
            pb = pb.add_alpha(False, 0, 0, 0)
        w, h, stride = pb.get_width(), pb.get_height(), pb.get_rowstride()
        src = pb.get_pixels()
        data = bytearray()
        for y in range(h):
            row = src[y * stride:y * stride + w * 4]
            for x in range(0, w * 4, 4):
                r, g, b, a = row[x:x + 4]
                data += bytes((a, r, g, b))
        out.append((w, h, bytes(data)))
    return out


def pixmap_variant(pixmaps: list[tuple[int, int, bytes]]) -> GLib.Variant:
    """IconPixmap as a(iiay), built directly from the bytes.

    GLib.Variant("a(iiay)", ...) wraps every single byte in its own Python
    object: for the four icon sizes (about 30 000 bytes) that took around a
    second on an older laptop. Cinnamon's tray asks with a 5 s timeout, so a
    slow answer meant a red "image missing" square and no menu.
    """
    items = [GLib.Variant.new_tuple(GLib.Variant("i", w), GLib.Variant("i", h),
                                    GLib.Variant.new_from_bytes(GLib.VariantType("ay"),
                                                                GLib.Bytes.new(data), True))
             for w, h, data in pixmaps]
    return GLib.Variant.new_array(GLib.VariantType("(iiay)"), items)


class Tray:
    """One tray icon. ``on_activate`` runs on a left click."""

    def __init__(self, app_id: str, title: str, icon_name: str, icon_files: list[str],
                 on_activate: Callable[[], None], items: list[MenuItem]) -> None:
        self.available = False
        self._app_id, self._title, self._icon_name = app_id, title, icon_name
        self._theme_path = icon_theme_path(icon_files, icon_name)
        self._pixmaps = argb_pixmaps(icon_files)
        self._pixmap_variant = pixmap_variant(self._pixmaps)
        self._tooltip = ""
        self._on_activate = on_activate
        self._items = items
        self._flat = number_items(items)
        self._revision = 1
        self._conn: Gio.DBusConnection | None = None
        self._ids: list[int] = []
        self._owner_id = 0
        self._watch_id = 0
        self._bus_name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self._on_available_changed: Callable[[bool], None] = lambda _a: None
        self._announce_ids: list[int] = []

    # -- public --------------------------------------------------------------

    def start(self, on_available_changed: Callable[[bool], None] | None = None) -> None:
        if on_available_changed:
            self._on_available_changed = on_available_changed
        try:
            self._conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            return
        item_info = Gio.DBusNodeInfo.new_for_xml(ITEM_XML).interfaces[0]
        menu_info = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
        self._ids = [
            self._conn.register_object(ITEM_PATH, item_info, self._item_call, self._item_prop, None),
            self._conn.register_object(MENU_PATH, menu_info, self._menu_call, self._menu_prop, None),
        ]
        self._owner_id = Gio.bus_own_name_on_connection(
            self._conn, self._bus_name, Gio.BusNameOwnerFlags.NONE, None, None)
        # The tray host may start after the app, or restart: register each time
        # the watcher appears.
        self._watch_id = Gio.bus_watch_name_on_connection(
            self._conn, WATCHER_NAME, Gio.BusNameWatcherFlags.NONE,
            self._watcher_appeared, self._watcher_vanished)

    def stop(self) -> None:
        if not self._conn:
            return
        self._cancel_announce()
        if self._watch_id:
            Gio.bus_unwatch_name(self._watch_id)
        if self._owner_id:
            Gio.bus_unown_name(self._owner_id)
        for i in self._ids:
            self._conn.unregister_object(i)
        self._ids, self._watch_id, self._owner_id = [], 0, 0
        self._set_available(False)

    def set_items(self, items: list[MenuItem]) -> None:
        self._items = items
        self._flat = number_items(items)
        self._revision += 1
        if self._conn:
            self._conn.emit_signal(None, MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated",
                                   GLib.Variant("(ui)", (self._revision, 0)))

    def set_icon(self, icon_name: str, icon_files: list[str]) -> None:
        """Swap the icon (e.g. light/dark panel) and tell the tray host."""
        self._icon_name = icon_name
        self._theme_path = icon_theme_path(icon_files, icon_name)
        self._pixmaps = argb_pixmaps(icon_files)
        self._pixmap_variant = pixmap_variant(self._pixmaps)
        if self._conn:
            self._conn.emit_signal(None, ITEM_PATH, "org.kde.StatusNotifierItem", "NewIcon", None)

    def set_tooltip(self, text: str) -> None:
        """The line under the title when the mouse rests on the icon."""
        if text == self._tooltip:
            return
        self._tooltip = text
        if self._conn:
            self._conn.emit_signal(None, ITEM_PATH, "org.kde.StatusNotifierItem", "NewToolTip", None)

    # -- watcher -------------------------------------------------------------

    def _watcher_appeared(self, conn, _name, _owner) -> None:
        conn.call(WATCHER_NAME, WATCHER_PATH, WATCHER_NAME, "RegisterStatusNotifierItem",
                  GLib.Variant("(s)", (self._bus_name,)), None, Gio.DBusCallFlags.NONE, 3000,
                  None, self._registered)

    def _registered(self, conn, result) -> None:
        try:
            conn.call_finish(result)
        except GLib.Error:
            self._set_available(False)
            return
        self._set_available(True)
        self._schedule_announce()

    def _schedule_announce(self) -> None:
        self._cancel_announce()
        for delay in ANNOUNCE_DELAYS:
            self._announce_ids.append(GLib.timeout_add_seconds(delay, self._announce_once))

    def _cancel_announce(self) -> None:
        for source_id in self._announce_ids:
            GLib.source_remove(source_id)
        self._announce_ids = []

    def _announce_once(self) -> bool:
        self._announce_ids = self._announce_ids[1:]
        self.announce()
        return GLib.SOURCE_REMOVE

    def announce(self) -> None:
        """Ask the tray host to read icon, tooltip, status and menu again."""
        if not self._conn:
            return
        for signal in ("NewIcon", "NewToolTip", "NewMenu"):
            self._conn.emit_signal(None, ITEM_PATH, "org.kde.StatusNotifierItem", signal, None)
        self._conn.emit_signal(None, ITEM_PATH, "org.kde.StatusNotifierItem", "NewStatus",
                               GLib.Variant("(s)", ("Active",)))
        self._revision += 1
        self._conn.emit_signal(None, MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated",
                               GLib.Variant("(ui)", (self._revision, 0)))

    def _watcher_vanished(self, _conn, _name) -> None:
        self._cancel_announce()
        self._set_available(False)

    def _set_available(self, value: bool) -> None:
        if value != self.available:
            self.available = value
            self._on_available_changed(value)

    # -- org.kde.StatusNotifierItem ------------------------------------------

    def _item_prop(self, _conn, _sender, _path, _iface, name):
        # Only the property asked for is built: GetAll asks for each in turn.
        values = {
            "Category": lambda: GLib.Variant("s", "ApplicationStatus"),
            "Id": lambda: GLib.Variant("s", self._app_id),
            "Title": lambda: GLib.Variant("s", self._title),
            "Status": lambda: GLib.Variant("s", "Active"),
            "WindowId": lambda: GLib.Variant("i", 0),
            "IconName": lambda: GLib.Variant("s", self._icon_name),
            "IconThemePath": lambda: GLib.Variant("s", self._theme_path),
            "IconPixmap": lambda: self._pixmap_variant,
            "ToolTip": lambda: GLib.Variant("(sa(iiay)ss)", (self._icon_name, [],
                                                            self._title, self._tooltip)),
            "ItemIsMenu": lambda: GLib.Variant("b", False),
            "Menu": lambda: GLib.Variant("o", MENU_PATH),
        }
        make = values.get(name)
        return make() if make else None

    def _item_call(self, _conn, _sender, _path, _iface, method, _params, invocation):
        if method in ("Activate", "SecondaryActivate"):
            GLib.idle_add(lambda: (self._on_activate(), GLib.SOURCE_REMOVE)[1])
        invocation.return_value(None)

    # -- com.canonical.dbusmenu ----------------------------------------------

    def _menu_prop(self, _conn, _sender, _path, _iface, name):
        return {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", []),
        }.get(name)

    def _item_props(self, item_id: int) -> dict:
        if item_id == 0:
            return {"children-display": GLib.Variant("s", "submenu")}
        item = self._flat.get(item_id)
        return item.props() if item else {}

    def _clicked(self, item_id: int, event: str) -> None:
        item = self._flat.get(item_id)
        if event != "clicked" or item is None:
            return
        if item.enabled and item.callback:
            GLib.idle_add(lambda: (item.callback(), GLib.SOURCE_REMOVE)[1])

    def _menu_call(self, _conn, _sender, _path, _iface, method, params, invocation):
        if method == "GetLayout":
            parent_id, _depth, _names = params.unpack()
            layout = layout_variant(self._items, parent_id)
            invocation.return_value(GLib.Variant.new_tuple(GLib.Variant("u", self._revision), layout))
        elif method == "GetGroupProperties":
            ids, _names = params.unpack()
            ids = ids or [0, *self._flat]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", ([(i, self._item_props(i)) for i in ids],)))
        elif method == "GetProperty":
            item_id, name = params.unpack()
            value = self._item_props(item_id).get(name, GLib.Variant("s", ""))
            invocation.return_value(GLib.Variant("(v)", (value,)))
        elif method == "Event":
            item_id, event, _data, _ts = params.unpack()
            self._clicked(item_id, event)
            invocation.return_value(None)
        elif method == "EventGroup":
            (events,) = params.unpack()
            for item_id, event, _data, _ts in events:
                self._clicked(item_id, event)
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
