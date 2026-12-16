"""Tray icon over a private D-Bus session with a fake tray host.

Run with:  dbus-run-session python3 -m pytest tests/test_tray.py
Skipped without a session bus.
"""

import os

import pytest

gi = pytest.importorskip("gi")
from gi.repository import Gio, GLib  # noqa: E402

from icloud_gnome import tray  # noqa: E402

if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
    pytest.skip("kein Session-Bus", allow_module_level=True)

WATCHER_XML = """
<node><interface name="org.kde.StatusNotifierWatcher">
  <method name="RegisterStatusNotifierItem"><arg name="service" type="s" direction="in"/></method>
</interface></node>"""


def spin(cond, timeout=3.0):
    ctx = GLib.MainContext.default()
    end = GLib.get_monotonic_time() + int(timeout * 1e6)
    while not cond() and GLib.get_monotonic_time() < end:
        ctx.iteration(False)
    return cond()


@pytest.fixture
def host():
    conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    registered = []

    def call(_c, sender, _p, _i, method, params, inv):
        registered.append(params.unpack()[0])
        inv.return_value(None)

    info = Gio.DBusNodeInfo.new_for_xml(WATCHER_XML).interfaces[0]
    reg = conn.register_object(tray.WATCHER_PATH, info, call, None, None)
    own = Gio.bus_own_name_on_connection(conn, tray.WATCHER_NAME, Gio.BusNameOwnerFlags.NONE,
                                         None, None)
    yield conn, registered
    Gio.bus_unown_name(own)
    conn.unregister_object(reg)


def test_register_menu_and_click(host):
    conn, registered = host
    clicks, activated, states = [], [], []
    t = tray.Tray("io.example.App", "App", "io.example.App", [],
                  on_activate=lambda: activated.append(1),
                  items=[tray.MenuItem("Zeigen", lambda: clicks.append("show")),
                         tray.MenuItem("Aus", lambda: clicks.append("off"), enabled=False),
                         tray.MenuItem(separator=True),
                         tray.MenuItem("Beenden", lambda: clicks.append("quit"))])
    t.start(states.append)
    try:
        assert spin(lambda: t.available)
        assert registered == [t._bus_name]

        def call(path, iface, method, args, reply):
            # Asynchronous, so this process can answer its own call meanwhile.
            box = []
            conn.call(t._bus_name, path, iface, method, args, GLib.VariantType(reply),
                      Gio.DBusCallFlags.NONE, 2000, None,
                      lambda c, r: box.append(c.call_finish(r)))
            assert spin(lambda: box)
            return box[0].unpack()

        rev, (root, props, children) = call(tray.MENU_PATH, "com.canonical.dbusmenu", "GetLayout",
                                            GLib.Variant("(iias)", (0, -1, [])), "(u(ia{sv}av))")
        assert root == 0 and props["children-display"] == "submenu"
        assert [c[1].get("label") for c in children] == ["Zeigen", "Aus", None, "Beenden"]
        assert children[2][1]["type"] == "separator"

        for item_id in (1, 2, 4):
            call(tray.MENU_PATH, "com.canonical.dbusmenu", "Event",
                 GLib.Variant("(isvu)", (item_id, "clicked", GLib.Variant("s", ""), 0)), "()")
        call(tray.ITEM_PATH, "org.kde.StatusNotifierItem", "Activate",
             GLib.Variant("(ii)", (0, 0)), "()")
        assert spin(lambda: len(clicks) == 2 and activated)
        assert clicks == ["show", "quit"]  # disabled item ignored

        (menu,) = call(tray.ITEM_PATH, "org.freedesktop.DBus.Properties", "Get",
                       GLib.Variant("(ss)", ("org.kde.StatusNotifierItem", "Menu")), "(v)")
        assert menu == tray.MENU_PATH

        t.set_items([tray.MenuItem("Neu", None)])
        rev2, (_r, _p, children) = call(tray.MENU_PATH, "com.canonical.dbusmenu", "GetLayout",
                                        GLib.Variant("(iias)", (0, -1, [])), "(u(ia{sv}av))")
        assert rev2 > rev and children[0][1]["label"] == "Neu"
    finally:
        t.stop()
    assert states == [True, False]


def test_no_tray_host():
    t = tray.Tray("io.example.App", "App", "x", [], lambda: None, [])
    t.start()
    spin(lambda: False, 0.5)
    assert not t.available
    t.stop()


def test_pixmap_is_argb():
    import pathlib
    png = pathlib.Path(__file__).resolve().parent.parent / "packaging/icons/hicolor/32x32/apps/app.png"
    pix = tray.argb_pixmaps([str(png)])
    if not pix:
        pytest.skip("GdkPixbuf fehlt")
    w, h, data = pix[0]
    assert (w, h) == (32, 32) and len(data) == 32 * 32 * 4


def test_submenu_toggles_and_icon(host):
    conn, _registered = host
    clicks = []
    t = tray.Tray("io.example.App", "App", "io.example.App", [], lambda: None, items=[
        tray.MenuItem("Öffnen", lambda: clicks.append("open")),
        tray.MenuItem("Einstellungen", children=[
            tray.MenuItem("Ordner: ~/my_files", enabled=False),
            tray.MenuItem("Autostart", lambda: clicks.append("auto"), toggle="checkmark", checked=True),
            tray.MenuItem("Hell", lambda: clicks.append("hell"), toggle="radio"),
        ]),
        tray.MenuItem("Beenden", lambda: clicks.append("quit")),
    ])
    t.start()
    try:
        assert spin(lambda: t.available)

        def call(path, iface, method, args, reply):
            box = []
            conn.call(t._bus_name, path, iface, method, args, GLib.VariantType(reply),
                      Gio.DBusCallFlags.NONE, 2000, None,
                      lambda c, r: box.append(c.call_finish(r)))
            assert spin(lambda: box)
            return box[0].unpack()

        _rev, (_root, _props, children) = call(
            tray.MENU_PATH, "com.canonical.dbusmenu", "GetLayout",
            GLib.Variant("(iias)", (0, -1, [])), "(u(ia{sv}av))")
        assert [c[0] for c in children] == [1, 2, 6]
        sub_id, sub_props, sub = children[1]
        assert sub_props["children-display"] == "submenu"
        assert [c[0] for c in sub] == [3, 4, 5]
        assert sub[0][1]["label"] == "Ordner: ~/my__files"  # "_" is no shortcut marker
        assert sub[1][1]["toggle-type"] == "checkmark" and sub[1][1]["toggle-state"] == 1
        assert sub[2][1]["toggle-type"] == "radio" and sub[2][1]["toggle-state"] == 0

        # Asking for the submenu alone.
        _rev, (root_id, _p, kids) = call(
            tray.MENU_PATH, "com.canonical.dbusmenu", "GetLayout",
            GLib.Variant("(iias)", (2, -1, [])), "(u(ia{sv}av))")
        assert root_id == 2 and len(kids) == 3

        (props,) = call(tray.MENU_PATH, "com.canonical.dbusmenu", "GetGroupProperties",
                        GLib.Variant("(aias)", ([4], [])), "(a(ia{sv}))")
        assert props[0][1]["label"] == "Autostart"

        for item_id in (4, 3, 6):
            call(tray.MENU_PATH, "com.canonical.dbusmenu", "Event",
                 GLib.Variant("(isvu)", (item_id, "clicked", GLib.Variant("s", ""), 0)), "()")
        assert spin(lambda: len(clicks) == 2)
        assert clicks == ["auto", "quit"]

        signals = []
        sub_id = conn.signal_subscribe(None, "org.kde.StatusNotifierItem", "NewIcon", tray.ITEM_PATH,
                                       None, Gio.DBusSignalFlags.NONE,
                                       lambda *a: signals.append(a[4]))
        t.set_icon("io.example.App-panel-light", [])
        assert spin(lambda: signals)
        conn.signal_unsubscribe(sub_id)
        (name,) = call(tray.ITEM_PATH, "org.freedesktop.DBus.Properties", "Get",
                       GLib.Variant("(ss)", ("org.kde.StatusNotifierItem", "IconName")), "(v)")
        assert name == "io.example.App-panel-light"
    finally:
        t.stop()


def test_tray_icon_files_exist():
    for variant in ("", "panel-dark", "panel-light"):
        files = tray.icon_files("io.github.cumulus.Cumulus", variant)
        assert len(files) == (3 if variant == "" else 4), variant  # no 22×22 app icon


def test_icon_theme_path(tmp_path, monkeypatch):
    monkeypatch.setattr(tray.os.path, "exists",
                        lambda p, _e=tray.os.path.exists: False if p == "/.flatpak-info" else _e(p))
    installed = "/usr/share/icons/hicolor/22x22/apps/io.example.App-panel-dark.png"
    assert tray.icon_theme_path([installed], "io.example.App-panel-dark") == "/usr/share/icons"
    # Source tree: not laid out as an icon theme, the pixmaps carry the icon.
    assert tray.icon_theme_path(["/src/packaging/icons/tray/22x22/panel-dark.png"],
                                "io.example.App-panel-dark") == ""
    assert tray.icon_theme_path([], "x") == ""


def test_theme_path_and_tooltip_on_bus(host):
    conn, _registered = host
    t = tray.Tray("io.example.App", "App", "io.example.App-panel-dark",
                  ["/usr/share/icons/hicolor/22x22/apps/io.example.App-panel-dark.png"],
                  lambda: None, [])
    t.start()
    try:
        assert spin(lambda: t.available)
        t.set_tooltip("Nicht angemeldet")

        def get(name):
            box = []
            conn.call(t._bus_name, tray.ITEM_PATH, "org.freedesktop.DBus.Properties", "Get",
                      GLib.Variant("(ss)", ("org.kde.StatusNotifierItem", name)),
                      GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 2000, None,
                      lambda c, r: box.append(c.call_finish(r)))
            assert spin(lambda: box)
            return box[0].unpack()[0]

        if not tray.os.path.exists("/.flatpak-info"):
            assert get("IconThemePath") == "/usr/share/icons"
        assert get("ToolTip")[2:] == ("App", "Nicht angemeldet")
    finally:
        t.stop()


def test_announces_again_after_registering(host, monkeypatch):
    """A tray host that missed the first answer (busy start-up) reads again."""
    conn, _registered = host
    monkeypatch.setattr(tray, "ANNOUNCE_DELAYS", (1,))
    t = tray.Tray("io.example.App", "App", "io.example.App", [], lambda: None, [])
    signals = []
    sub = conn.signal_subscribe(None, "org.kde.StatusNotifierItem", None, tray.ITEM_PATH, None,
                                Gio.DBusSignalFlags.NONE, lambda *a: signals.append(a[4]))
    t.start()
    try:
        assert spin(lambda: t.available)
        assert spin(lambda: "NewStatus" in signals, timeout=3.0)
        assert {"NewIcon", "NewToolTip", "NewStatus", "NewMenu"} <= set(signals)
        assert t._announce_ids == []
    finally:
        conn.signal_unsubscribe(sub)
        t.stop()


def test_pixmap_variant_fast_and_equal():
    import time
    pix = [(s, s, bytes(range(256)) * (s * s * 4 // 256) + bytes(s * s * 4 % 256))
           for s in (22, 32, 48, 64)]
    start = time.monotonic()
    for _ in range(20):
        v = tray.pixmap_variant(pix)
    assert time.monotonic() - start < 0.5  # the old way took ~0.1 s for one
    assert v.get_type_string() == "a(iiay)"
    assert v.equal(GLib.Variant("a(iiay)", pix))
    assert tray.pixmap_variant([]).get_type_string() == "a(iiay)"


def test_get_all_answers_quickly(host):
    """Cinnamon's tray gives GetAll 5 s; the answer must come well within that."""
    import time
    conn, _registered = host
    pix_file = tray.icon_files("io.github.cumulus.Cumulus", "panel-dark")
    t = tray.Tray("io.example.App", "App", "io.example.App", pix_file, lambda: None, [])
    t._pixmaps = t._pixmaps or [(64, 64, bytes(64 * 64 * 4))] * 4
    t._pixmap_variant = tray.pixmap_variant(t._pixmaps)
    t.start()
    try:
        assert spin(lambda: t.available)
        box = []
        start = time.monotonic()
        conn.call(t._bus_name, tray.ITEM_PATH, "org.freedesktop.DBus.Properties", "GetAll",
                  GLib.Variant("(s)", ("org.kde.StatusNotifierItem",)), GLib.VariantType("(a{sv})"),
                  Gio.DBusCallFlags.NONE, 5000, None, lambda c, r: box.append(c.call_finish(r)))
        assert spin(lambda: box)
        assert time.monotonic() - start < 0.5
        (props,) = box[0].unpack()
        assert props["Menu"] == tray.MENU_PATH and len(props["IconPixmap"]) == len(t._pixmaps)
    finally:
        t.stop()
