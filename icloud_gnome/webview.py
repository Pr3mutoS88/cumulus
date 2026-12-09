"""Shared base for every window that shows Apple's web pages.

Security notes (apply to the login window and the iCloud window alike)
- The web view uses an *ephemeral* network session: no cookies, cache or
  history are written to disk; everything is gone when the window closes.
- The app injects no scripts and never reads form fields.
- Top-level and frame navigations are restricted to Apple domains over
  HTTPS. A content filter additionally blocks every subresource (scripts,
  images, XHR/fetch, WebSockets) that is not on an Apple domain over
  HTTPS/WSS, so no third party can load code into the page. A page is only
  loaded once that filter is active (fail closed).
- No proxy is used and certificate errors are never accepted.
- WebRTC and media capture are off (they could open connections the content
  filter does not cover).
- The current host and TLS state are shown in the header bar.
"""

from __future__ import annotations

import os
import urllib.parse

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")
gi.require_version("Soup", "3.0")
from gi.repository import Adw, GLib, Gtk, WebKit  # noqa: E402

from . import netsec  # noqa: E402
from .config import APP_SLUG  # noqa: E402
from .i18n import _  # noqa: E402

FILTER_ID = "apple-only"
host_allowed = netsec.login_uri_allowed


class AppleWebWindow(Adw.Window):
    """A window with one locked-down WebKit view for Apple's HTTPS pages."""

    def __init__(self, title: str, user_agent: str | None = None, **kwargs) -> None:
        super().__init__(title=title, **kwargs)
        self._closed = False

        self._title = Adw.WindowTitle(title=title, subtitle="")
        self._lock = Gtk.Image(icon_name="channel-insecure-symbolic")
        self.header = Adw.HeaderBar(title_widget=self._title)
        self.header.pack_start(self._lock)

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
        if user_agent:
            settings.set_user_agent(user_agent)
        self._view.connect("decide-policy", self._on_decide_policy)
        self._view.connect("notify::uri", self._on_uri_changed)
        self._view.connect("load-changed", self._on_load_changed)
        self._view.connect("load-failed-with-tls-errors", self._on_tls_error)
        self._view.connect("load-failed", self._on_load_failed)

        self.toasts = Adw.ToastOverlay(child=self._view)
        self.toolbar = Adw.ToolbarView(content=self.toasts)
        self.toolbar.add_top_bar(self.header)
        self.set_content(self.toolbar)
        self.connect("close-request", self._on_close_request)

        self._install_content_filter()

    # -- hooks for subclasses ------------------------------------------------

    def _on_filter_ready(self) -> None:
        """The content filter is active: the page may be loaded now."""
        raise NotImplementedError

    def _open_new_window(self, uri: str) -> None:
        """A link asked for a new window on an Apple host. Default: real browser."""
        Gtk.UriLauncher.new(uri).launch(self, None, None, None)

    def _extra_navigation_allowed(self, uri: str) -> bool:
        """Further navigations a subclass permits (besides Apple HTTPS)."""
        return False

    def _on_response(self, decision) -> bool:
        """A response arrived (e.g. a file). Return True if handled."""
        return False

    def _on_closing(self) -> None:
        """The window is being closed."""

    # -- content filter (fail closed) ----------------------------------------

    def _install_content_filter(self) -> None:
        # The store only holds the compiled allow-list rules, no user data.
        path = os.path.join(GLib.get_user_cache_dir(), APP_SLUG, "content-filters")
        os.makedirs(path, mode=0o700, exist_ok=True)
        store = WebKit.UserContentFilterStore.new(path)
        rules = GLib.Bytes.new(netsec.content_filter_json().encode())
        store.save(FILTER_ID, rules, None, self._on_filter_saved)

    def _on_filter_saved(self, store, result) -> None:
        if self._closed:
            return
        try:
            content_filter = store.save_finish(result)
        except GLib.Error as e:
            self._show_error(_("Schutzfilter konnte nicht aktiviert werden"),
                             _("Die Anmeldeseite wird ohne ihn nicht geladen."), e.message)
            return
        self._ucm.add_filter(content_filter)
        self._on_filter_ready()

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
            allowed = host_allowed(uri) or self._extra_navigation_allowed(uri)
            if decision_type == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION or not allowed:
                if decision_type == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION and allowed:
                    self._open_new_window(uri)
                decision.ignore()
                return True
        elif decision_type == WebKit.PolicyDecisionType.RESPONSE:
            return self._on_response(decision)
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
        self._show_error(_("Apple-Seite nicht erreichbar"),
                         _("Bitte Internetverbindung prüfen und das Fenster neu öffnen."),
                         error.message)
        return True

    def _on_tls_error(self, view, uri, cert, errors):
        # Never accept bad certificates: no exception, no "continue anyway".
        self._show_error(_("Unsichere Verbindung blockiert"),
                         _("Das Zertifikat des Servers ist ungültig. Es werden keine "
                           "Anmeldedaten gesendet."), urllib.parse.urlsplit(uri).hostname or "")
        return True

    def _on_close_request(self, *_args) -> bool:
        if not self._closed:
            self._closed = True
            self._on_closing()
            self._view.try_close()
        return False
