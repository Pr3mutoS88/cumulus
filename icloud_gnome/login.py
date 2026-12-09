"""Login window: Apple's own sign-in page in an isolated WebKitGTK view.

The network hardening (ephemeral session, Apple-only navigation and content
filter, no proxy, no bad certificates) lives in ``webview.AppleWebWindow``.
This window only adds: the app reads the cookies Apple sets once the login
(incl. 2FA) is complete, hands them over and closes itself. The app never
reads form fields and injects no scripts.
"""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from . import cookies as ck  # noqa: E402
from .config import HOME_URL  # noqa: E402
from .i18n import _  # noqa: E402
from .webview import FILTER_ID, AppleWebWindow, host_allowed  # noqa: E402,F401 - re-exported

SESSION_COOKIE = "X-APPLE-WEBAUTH-TOKEN"


LoginCallback = Callable[[list[ck.StoredCookie], str], None]


class LoginWindow(AppleWebWindow):
    def __init__(self, parent: Gtk.Window | None, on_success: LoginCallback,
                 application: Gtk.Application | None = None) -> None:
        self._on_success = on_success
        self._done = False
        self._poll_id = 0
        super().__init__(
            _("Bei Apple anmelden"),
            transient_for=parent,
            modal=parent is not None,
            application=application,
            default_width=520,
            default_height=720,
        )

    def _on_filter_ready(self) -> None:
        self._view.load_uri(HOME_URL + "/")
        self._poll_id = GLib.timeout_add(1000, self._poll_cookies)

    # -- login detection -----------------------------------------------------

    def _poll_cookies(self) -> bool:
        if self._done:
            return GLib.SOURCE_REMOVE
        self._net.get_cookie_manager().get_all_cookies(None, self._on_cookies, False)
        return GLib.SOURCE_CONTINUE

    def _on_cookies(self, manager, result, final: bool) -> None:
        try:
            soup_cookies = manager.get_all_cookies_finish(result)
        except GLib.Error:
            return
        stored = ck.filter_apple(ck.from_soup_cookie(c) for c in soup_cookies)
        if self._done:
            return
        if not any(c.name == SESSION_COOKIE for c in stored):
            if final and not self._poll_id:
                # Cookie vanished during the grace period: keep watching.
                self._poll_id = GLib.timeout_add(1000, self._poll_cookies)
            return
        if not final:
            # Session cookie appeared. Give icloud.com a moment to finish
            # setting the remaining cookies (trust token etc.), then read all.
            self._stop_polling()
            GLib.timeout_add(2000, self._final_read)
            return
        self._done = True
        ua = self._view.get_settings().get_user_agent()
        self._on_success(stored, ua)
        self.close()

    def _final_read(self) -> bool:
        self._net.get_cookie_manager().get_all_cookies(None, self._on_cookies, True)
        return GLib.SOURCE_REMOVE

    def _stop_polling(self) -> None:
        if self._poll_id:
            GLib.source_remove(self._poll_id)
            self._poll_id = 0

    def _on_closing(self) -> None:
        self._stop_polling()
        self._done = True
