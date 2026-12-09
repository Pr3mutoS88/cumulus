"""Window position on X11 (Linux Mint's Cinnamon runs on X11).

GTK 4 has no API to read or set where a window sits on the screen, and on
Wayland no app may do that at all. On X11 this asks the X server directly
through libX11 (part of every X11 desktop), with ctypes, no extra package.
Everywhere else the functions do nothing and the desktop places the window.
"""

from __future__ import annotations

import ctypes
import ctypes.util

_lib = None


def _x11():
    global _lib
    if _lib is None:
        name = ctypes.util.find_library("X11")
        try:
            lib = ctypes.CDLL(name or "libX11.so.6")
        except OSError:
            lib = False
        if lib:
            lib.XOpenDisplay.restype = ctypes.c_void_p
            lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
            lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
            lib.XDefaultRootWindow.restype = ctypes.c_ulong
            lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            lib.XTranslateCoordinates.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_ulong)]
            lib.XMoveWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int]
            lib.XFlush.argtypes = [ctypes.c_void_p]
        _lib = lib
    return _lib or None


def _xid(window) -> int | None:
    """The X11 window id of a realized Gtk.Window, or None (not X11)."""
    surface = window.get_surface()
    if surface is None:
        return None
    try:
        import gi
        gi.require_version("GdkX11", "4.0")
        from gi.repository import GdkX11
    except (ImportError, ValueError):
        return None
    if not isinstance(surface, GdkX11.X11Surface):
        return None
    return surface.get_xid()


def _with_display(work):
    lib = _x11()
    if lib is None:
        return None
    dpy = lib.XOpenDisplay(None)
    if not dpy:
        return None
    try:
        return work(lib, dpy)
    finally:
        lib.XCloseDisplay(dpy)


def get_position(window) -> tuple[int, int] | None:
    xid = _xid(window)
    if xid is None:
        return None

    def work(lib, dpy):
        x, y, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
        if not lib.XTranslateCoordinates(dpy, xid, lib.XDefaultRootWindow(dpy), 0, 0,
                                         ctypes.byref(x), ctypes.byref(y), ctypes.byref(child)):
            return None
        return x.value, y.value

    return _with_display(work)


def move(window, x: int, y: int) -> bool:
    xid = _xid(window)
    if xid is None:
        return False

    def work(lib, dpy):
        lib.XMoveWindow(dpy, xid, x, y)
        lib.XFlush(dpy)
        return True

    return bool(_with_display(work))


def on_screen(display, x: int, y: int, width: int, height: int) -> bool:
    """At least a 100×60 corner of the title area lies on a connected monitor."""
    monitors = display.get_monitors() if display is not None else None
    if monitors is None:
        return False
    for i in range(monitors.get_n_items()):
        g = monitors.get_item(i).get_geometry()
        visible_w = min(x + min(width, 200), g.x + g.width) - max(x, g.x)
        visible_h = min(y + 60, g.y + g.height) - max(y, g.y)
        if visible_w >= 100 and visible_h >= 60:
            return True
    return False
