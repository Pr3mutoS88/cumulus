"""iCloud window: icloud.com (Mail, Photos, Drive, …) with the saved session.

It uses the same locked-down web view as the login window (see webview.py):
ephemeral, Apple HTTPS only, content filter active before the first load. The
saved session cookies are handed to that ephemeral view in memory, so the user
does not have to sign in again. When the window closes, the cookies Apple may
have renewed meanwhile are passed back to the app (they go to the keyring
only, never to disk).

Downloads go to the chosen download folder (default: Downloads); a desktop
notification says when one is done. Files dragged onto the window go to
iCloud Drive (the app uploads them itself, see client.upload_file). Size,
maximized state and (on X11) position of the window are remembered.
"""

from __future__ import annotations

import os
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Soup", "3.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Soup  # noqa: E402

from . import cookies as ck  # noqa: E402
from . import settings, winpos  # noqa: E402
from .config import HOME_URL  # noqa: E402
from .i18n import _  # noqa: E402
from .netsec import is_apple_blob  # noqa: E402
from .webview import AppleWebWindow, host_allowed  # noqa: E402

ClosedCallback = Callable[[list[ck.StoredCookie]], None]
UploadCallback = Callable[[list[str]], None]
NotifyCallback = Callable[[str, str], None]  # (text, file path to show)


def to_soup_cookie(c: ck.StoredCookie) -> Soup.Cookie:
    cookie = Soup.Cookie.new(c.name, c.value, c.domain, c.path or "/", -1)
    cookie.set_secure(c.secure)
    cookie.set_http_only(c.http_only)
    if c.expires is not None:
        cookie.set_expires(GLib.DateTime.new_from_unix_utc(int(c.expires)))
    return cookie


def download_folder() -> str:
    """The chosen download folder, else the user's Downloads folder."""
    return settings.download_dir()


def app_url(path: str) -> str:
    """The icloud.com address of an iCloud app, e.g. "/photos/"."""
    return HOME_URL + (path if path.startswith("/") else "/" + path)


def local_paths(files) -> list[str]:
    """Local paths of dropped files (Gio.File list); others are left out."""
    return [p for p in (f.get_path() for f in files) if p]


def safe_filename(name: str) -> str:
    """Only a plain file name, never a path; no hidden files."""
    name = os.path.basename((name or "").replace("\\", "/")).strip().lstrip(".")
    return name or "download"


def unique_path(folder: str, name: str) -> str:
    base, ext = os.path.splitext(name)
    path, n = os.path.join(folder, name), 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, f"{base} ({n}){ext}")
    return path


class ICloudWindow(AppleWebWindow):
    def __init__(self, app: Adw.Application, cookies: list[ck.StoredCookie],
                 on_closed: ClosedCallback, start_path: str = "/",
                 on_upload: UploadCallback | None = None,
                 on_notify: NotifyCallback | None = None) -> None:
        self._cookies = ck.filter_apple(cookies)
        self._on_closed = on_closed
        self._on_upload = on_upload
        self._on_notify = on_notify
        self._start_url = app_url(start_path)
        self._loaded = False
        self._handed_back = False
        self._failed: set[int] = set()
        geometry = settings.load()["window"]
        super().__init__(_("iCloud"), application=app,
                         default_width=max(480, geometry.get("width", 1200)),
                         default_height=max(400, geometry.get("height", 820)))
        if geometry.get("maximized"):
            self.maximize()
        self._saved_position = (geometry["x"], geometry["y"]) if "x" in geometry and "y" in geometry else None
        self.connect("map", self._restore_position)

        home = Gtk.Button(icon_name="go-home-symbolic", tooltip_text=_("Zur iCloud-Startseite"))
        home.connect("clicked", lambda *_: self._view.load_uri(HOME_URL + "/"))
        reload = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=_("Seite neu laden"))
        reload.connect("clicked", lambda *_: self._view.reload())
        self.header.pack_start(home)
        self.header.pack_start(reload)

        self._net.connect("download-started", self._on_download_started)
        self._setup_drop()

    def open_path(self, path: str) -> None:
        """Show an iCloud app (Photos, Drive, …) in this window."""
        self._start_url = app_url(path)
        if self._loaded:
            self._view.load_uri(self._start_url)
        self.present()

    def reload_if_drive(self) -> None:
        """After an upload: show the new file if iCloud Drive is open."""
        if "/iclouddrive" in (self._view.get_uri() or ""):
            self._view.reload()

    # -- drag and drop upload ------------------------------------------------

    def _setup_drop(self) -> None:
        self._drop_banner = Adw.Banner(title=_("Loslassen, um nach iCloud Drive hochzuladen"))
        self.toolbar.add_top_bar(self._drop_banner)
        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        # Before the web view: dropped files go through Cumulus to iCloud Drive.
        target.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        target.connect("accept", self._drop_accept)
        target.connect("enter", lambda *_a: (self._drop_banner.set_revealed(True), Gdk.DragAction.COPY)[1])
        target.connect("leave", lambda *_a: self._drop_banner.set_revealed(False))
        target.connect("drop", self._on_drop)
        self.add_controller(target)

    def _drop_accept(self, _target, drop) -> bool:
        # Drags inside the page (moving photos or files on icloud.com) stay
        # with the page; only files from outside are uploaded.
        if drop.get_drag() is not None or self._on_upload is None:
            return False
        return drop.get_formats().contain_gtype(Gdk.FileList)

    def _on_drop(self, _target, value, _x, _y) -> bool:
        self._drop_banner.set_revealed(False)
        paths = local_paths(value.get_files()) if value is not None else []
        if not paths or self._on_upload is None:
            return False
        self._on_upload(paths)
        return True

    # -- size and place --------------------------------------------------------

    def _restore_position(self, *_args) -> None:
        pos = self._saved_position
        if pos is None or self.is_maximized():
            return
        width, height = self.get_default_size()
        if winpos.on_screen(self.get_display(), pos[0], pos[1], width, height):
            winpos.move(self, *pos)

    def _remember_geometry(self) -> None:
        geometry = dict(settings.load()["window"])
        maximized = self.is_maximized()
        geometry["maximized"] = maximized
        if not maximized:
            # GTK 4 keeps the default size in step with the user's resizing,
            # in the same units it is restored with (get_width() differs by
            # the frame, which would shrink the window a little each time).
            width, height = self.get_default_size()
            if width > 0 and height > 0:
                geometry["width"], geometry["height"] = width, height
            pos = winpos.get_position(self)
            if pos is not None:
                geometry["x"], geometry["y"] = pos
        settings.update(window=geometry)

    # -- session -------------------------------------------------------------

    def _on_filter_ready(self) -> None:
        manager = self._net.get_cookie_manager()
        pending = len(self._cookies)
        if not pending:
            self._load_start()
            return

        def added(mgr, result):
            nonlocal pending
            try:
                mgr.add_cookie_finish(result)
            except GLib.Error:
                pass  # icloud.com then simply asks to sign in
            pending -= 1
            if pending == 0 and not self._closed:
                self._load_start()

        for c in self._cookies:
            manager.add_cookie(to_soup_cookie(c), None, added)

    def _load_start(self) -> None:
        self._loaded = True
        self._view.load_uri(self._start_url)

    def _extra_navigation_allowed(self, uri: str) -> bool:
        # Downloads that icloud.com prepares in the page (photos, files).
        return is_apple_blob(uri)

    def _open_new_window(self, uri: str) -> None:
        # iCloud apps and downloads open in this window, where the session is.
        if host_allowed(uri) or is_apple_blob(uri):
            self._view.load_uri(uri)

    def _on_close_request(self, *args) -> bool:
        if self._handed_back:
            return super()._on_close_request(*args)
        # Read the (possibly renewed) cookies once, then really close.
        self._handed_back = True
        try:
            self._remember_geometry()
        except Exception:  # noqa: BLE001 - never keep the window from closing
            pass

        def got(manager, result):
            try:
                stored = ck.filter_apple(ck.from_soup_cookie(c)
                                         for c in manager.get_all_cookies_finish(result))
            except GLib.Error:
                stored = []
            try:
                self._on_closed(stored)
            finally:
                self.close()

        self._net.get_cookie_manager().get_all_cookies(None, got)
        return True

    # -- downloads -----------------------------------------------------------

    def _on_response(self, decision) -> bool:
        headers = decision.get_response().get_http_headers()
        disposition = (headers.get_one("Content-Disposition") or "") if headers else ""
        if not decision.is_mime_type_supported() or disposition.lower().startswith("attachment"):
            decision.download()
            return True
        return False

    def _on_download_started(self, _session, download) -> None:
        download.connect("decide-destination", self._on_decide_destination)
        download.connect("finished", self._on_download_finished)
        download.connect("failed", self._on_download_failed)

    def _on_decide_destination(self, download, suggested: str) -> bool:
        download.set_allow_overwrite(False)
        download.set_destination(unique_path(download_folder(), safe_filename(suggested)))
        return True

    def _on_download_finished(self, download) -> None:
        if id(download) in self._failed:
            self._failed.discard(id(download))
            return
        path = download.get_destination()
        if path and path.startswith("file://"):
            path = Gio.File.new_for_uri(path).get_path()
        if path and os.path.exists(path):
            text = _("Gespeichert in {folder}: {name}").format(
                folder=os.path.basename(os.path.dirname(path)) or "/",
                name=os.path.basename(path))
            toast = Adw.Toast(title=text, button_label=_("Ordner öffnen"), timeout=8)
            toast.connect("button-clicked", lambda *_: Gtk.FileLauncher.new(
                Gio.File.new_for_path(path)).open_containing_folder(self, None, None, None))
            self.toasts.add_toast(toast)
            if self._on_notify is not None:
                self._on_notify(text, path)

    def _on_download_failed(self, download, error) -> None:
        self._failed.add(id(download))
        self.toasts.add_toast(Adw.Toast(
            title=_("Download fehlgeschlagen: {error}").format(error=error.message), timeout=5))
