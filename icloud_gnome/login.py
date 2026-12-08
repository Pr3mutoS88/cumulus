"""Login window: Apple's own sign-in page in an isolated WebKitGTK view.

Security notes
- The web view uses an *ephemeral* network session: no cookies, cache or
  history are written to disk; everything is gone when the window closes.
- The app injects no scripts and never reads form fields. It only reads the
  cookies Apple sets once the login (incl. 2FA) is complete.
- Top-level and frame navigations are restricted to Apple domains over
  HTTPS. A content filter additionally blocks every subresource (scripts,
  images, XHR/fetch, WebSockets) that is not on an Apple domain over
  HTTPS/WSS, so no third party can load code into the sign-in page. The page
  is only loaded once that filter is active (fail closed).
- No proxy is used and certificate errors are never accepted.
- WebRTC and media capture are off (they could open connections the content
  filter does not cover).
- The current host and TLS state are shown in the header bar.
"""

from __future__ import annotations

import os
import urllib.parse
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")
gi.require_version("Soup", "3.0")
from gi.repository import Adw, GLib, Gtk, WebKit  # noqa: E402

from . import cookies as ck  # noqa: E402
from . import netsec  # noqa: E402
from .config import APP_SLUG, HOME_URL  # noqa: E402
from .i18n import _  # noqa: E402

SESSION_COOKIE = "X-APPLE-WEBAUTH-TOKEN"


FILTER_ID = "apple-only"
host_allowed = netsec.login_uri_allowed


LoginCallback = Callable[[list[ck.StoredCookie], str], None]


class LoginWindow(Adw.Window):
    def __init__(self, parent: Gtk.Window, on_success: LoginCallback) -> None:
        super().__init__(
            title=_("Bei Apple anmelden"),
            transient_for=parent,
            modal=True,
            default_width=520,
            default_height=720,
        )
        self._on_success = on_success
        self._done = False
        self._poll_id = 0

        self._title = Adw.WindowTitle(title=_("Bei Apple anmelden"), subtitle="")
        self._lock = Gtk.Image(icon_name="channel-insecure-symbolic")
        header = Adw.HeaderBar(title_widget=self._title)
        header.pack_start(self._lock)

        self._net = WebKit.NetworkSession.new_ephemeral()
        # Direct connection to Apple, never via a system or environment proxy.
        self._net.set_proxy_settings(WebKit.NetworkProxyMode.NO_PROXY, None)
        # Bad certificates make the load fail (this is WebKit's default; set it
        # explicitly so it can't silently change).
        self._net.set_tls_errors_policy(WebKit.TLSErrorsPolicy.FAIL)
        self._ucm = WebKit.UserContentManager()
        self._view = WebKit.WebView(network_session=self._net, user_content_manager=self._ucm,
                                    vexpand=True)
        settings = self._view.get_settings()
        settings.set_enable_developer_extras(False)
        settings.set_javascript_can_open_windows_automatically(False)
        settings.set_enable_webrtc(False)
        settings.set_enable_media_stream(False)
        self._view.connect("decide-policy", self._on_decide_policy)
        self._view.connect("notify::uri", self._on_uri_changed)
        self._view.connect("load-changed", self._on_load_changed)
        self._view.connect("load-failed-with-tls-errors", self._on_tls_error)
        self._view.connect("load-failed", self._on_load_failed)

        toolbar = Adw.ToolbarView(content=self._view)
        toolbar.add_top_bar(header)
        self.set_content(toolbar)
        self.connect("close-request", self._on_close)

        self._install_content_filter()

    # -- content filter (fail closed) ----------------------------------------

    def _install_content_filter(self) -> None:
        # The store only holds the compiled allow-list rules, no user data.
        path = os.path.join(GLib.get_user_cache_dir(), APP_SLUG, "content-filters")
        os.makedirs(path, mode=0o700, exist_ok=True)
        store = WebKit.UserContentFilterStore.new(path)
        rules = GLib.Bytes.new(netsec.content_filter_json().encode())
        store.save(FILTER_ID, rules, None, self._on_filter_saved)

    def _on_filter_saved(self, store, result) -> None:
        if self._done:
            return
        try:
            content_filter = store.save_finish(result)
        except GLib.Error as e:
            self._show_error(_("Schutzfilter konnte nicht aktiviert werden"),
                             _("Die Anmeldeseite wird ohne ihn nicht geladen."), e.message)
            return
        self._ucm.add_filter(content_filter)
        self._view.load_uri(HOME_URL + "/")
        self._poll_id = GLib.timeout_add(1000, self._poll_cookies)

    def _show_error(self, title: str, text: str, detail: str, base_uri: str = "about:blank") -> None:
        esc = GLib.markup_escape_text
        self._view.load_alternate_html(
            "<body style='font-family:sans-serif;padding:2em'>"
            f"<h2>{esc(title)}</h2><p>{esc(text)}</p>"
            f"<p style='color:#888'>{esc(detail)}</p></body>",
            base_uri, None,
        )

    # -- navigation guard ----------------------------------------------------

    def _on_decide_policy(self, view, decision, decision_type):
        if decision_type in (
            WebKit.PolicyDecisionType.NAVIGATION_ACTION,
            WebKit.PolicyDecisionType.NEW_WINDOW_ACTION,
        ):
            uri = decision.get_navigation_action().get_request().get_uri()
            if decision_type == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION or not host_allowed(uri):
                # Links like "Apple ID vergessen?" open in the real browser
                # instead of inside the login window.
                if decision_type == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION and host_allowed(uri):
                    Gtk.UriLauncher.new(uri).launch(self, None, None, None)
                decision.ignore()
                return True
        return False

    def _on_uri_changed(self, view, _pspec):
        uri = view.get_uri() or ""
        self._title.set_subtitle(urllib.parse.urlsplit(uri).hostname or "")

    def _on_load_changed(self, view, event):
        if event == WebKit.LoadEvent.COMMITTED:
            ok, _cert, errors = view.get_tls_info()
            secure = ok and not errors
            self._lock.set_from_icon_name(
                "channel-secure-symbolic" if secure else "channel-insecure-symbolic"
            )
            self._lock.set_tooltip_text(
                _("Sichere Verbindung zu Apple") if secure else _("Verbindung nicht geprüft")
            )

    def _on_load_failed(self, view, event, uri, error):
        if error.matches(WebKit.NetworkError.quark(), WebKit.NetworkError.CANCELLED) or \
                error.matches(WebKit.PolicyError.quark(), WebKit.PolicyError.FRAME_LOAD_INTERRUPTED_BY_POLICY_CHANGE):
            return False
        self._show_error(_("Apple-Anmeldeseite nicht erreichbar"),
                         _("Bitte Internetverbindung prüfen und das Fenster neu öffnen."),
                         error.message)
        return True

    def _on_tls_error(self, view, uri, cert, errors):
        # Never accept bad certificates for the login page: no exception, no
        # "continue anyway". Show why and stop.
        self._show_error(_("Unsichere Verbindung blockiert"),
                         _("Das Zertifikat des Servers ist ungültig. Es werden keine "
                           "Anmeldedaten gesendet."), urllib.parse.urlsplit(uri).hostname or "")
        return True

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

    def _on_close(self, *_args) -> bool:
        self._stop_polling()
        self._done = True
        self._view.try_close()
        return False
