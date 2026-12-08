"""iCloud window: icloud.com (Mail, Photos, Drive, …) with the saved session.

It uses the same locked-down web view as the login window (see webview.py):
ephemeral, Apple HTTPS only, content filter active before the first load. The
saved session cookies are handed to that ephemeral view in memory, so the user
does not have to sign in again. When the window closes, the cookies Apple may
have renewed meanwhile are passed back to the app (they go to the keyring
only, never to disk).

Downloads go to the user's Downloads folder; the user is told where.
"""

from __future__ import annotations

import os
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Soup", "3.0")
from gi.repository import Adw, Gio, GLib, Gtk, Soup  # noqa: E402

from . import cookies as ck  # noqa: E402
from .config import HOME_URL  # noqa: E402
from .i18n import _  # noqa: E402
from .netsec import is_apple_blob  # noqa: E402
from .webview import AppleWebWindow, host_allowed  # noqa: E402

ClosedCallback = Callable[[list[ck.StoredCookie]], None]


def to_soup_cookie(c: ck.StoredCookie) -> Soup.Cookie:
    cookie = Soup.Cookie.new(c.name, c.value, c.domain, c.path or "/", -1)
    cookie.set_secure(c.secure)
    cookie.set_http_only(c.http_only)
    if c.expires is not None:
        cookie.set_expires(GLib.DateTime.new_from_unix_utc(int(c.expires)))
    return cookie


def download_folder() -> str:
    """The user's Downloads folder (created if missing)."""
    folder = (GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
              or os.path.join(GLib.get_home_dir(), "Downloads"))
    os.makedirs(folder, exist_ok=True)
    return folder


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
                 on_closed: ClosedCallback) -> None:
        self._cookies = ck.filter_apple(cookies)
        self._on_closed = on_closed
        self._handed_back = False
        self._failed: set[int] = set()
        super().__init__(_("iCloud"), application=app, default_width=1200, default_height=820)

        home = Gtk.Button(icon_name="go-home-symbolic", tooltip_text=_("Zur iCloud-Startseite"))
        home.connect("clicked", lambda *_: self._view.load_uri(HOME_URL + "/"))
        reload = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=_("Seite neu laden"))
        reload.connect("clicked", lambda *_: self._view.reload())
        self.header.pack_start(home)
        self.header.pack_start(reload)

        self._net.connect("download-started", self._on_download_started)

    # -- session -------------------------------------------------------------

    def _on_filter_ready(self) -> None:
        manager = self._net.get_cookie_manager()
        pending = len(self._cookies)
        if not pending:
            self._view.load_uri(HOME_URL + "/")
            return

        def added(mgr, result):
            nonlocal pending
            try:
                mgr.add_cookie_finish(result)
            except GLib.Error:
                pass  # icloud.com then simply asks to sign in
            pending -= 1
            if pending == 0 and not self._closed:
                self._view.load_uri(HOME_URL + "/")

        for c in self._cookies:
            manager.add_cookie(to_soup_cookie(c), None, added)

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
        if path and os.path.exists(path):
            toast = Adw.Toast(
                title=_("Gespeichert in Downloads: {name}").format(name=os.path.basename(path)),
                button_label=_("Ordner öffnen"), timeout=8)
            toast.connect("button-clicked", lambda *_: Gtk.FileLauncher.new(
                Gio.File.new_for_path(path)).open_containing_folder(self, None, None, None))
            self.toasts.add_toast(toast)

    def _on_download_failed(self, download, error) -> None:
        self._failed.add(id(download))
        self.toasts.add_toast(Adw.Toast(
            title=_("Download fehlgeschlagen: {error}").format(error=error.message), timeout=5))
