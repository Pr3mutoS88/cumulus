"""Prototype main window: login, show account, count photos and contacts."""

from __future__ import annotations

import threading
from typing import Any, Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from . import keyring  # noqa: E402
from .client import ICloudClient, SessionExpired  # noqa: E402
from .config import APP_ID, APP_NAME, APP_VERSION, AUTHOR, COPYRIGHT_YEAR, ISSUE_URL, WEBSITE  # noqa: E402
from .i18n import _  # noqa: E402
from .login import LoginWindow  # noqa: E402


def run_in_thread(work: Callable[[], Any], done: Callable[[Any, Exception | None], None]) -> None:
    """Run blocking network work off the UI thread, report back on it."""

    def target():
        try:
            result, error = work(), None
        except Exception as e:  # noqa: BLE001 - shown to the user
            result, error = None, e
        GLib.idle_add(lambda: (done(result, error), GLib.SOURCE_REMOVE)[1])

    threading.Thread(target=target, daemon=True).start()


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=APP_NAME, default_width=480, default_height=560)
        self.client: ICloudClient | None = None

        self._toast = Adw.ToastOverlay()
        self._stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self._toast.set_child(self._stack)

        header = Adw.HeaderBar()
        self._logout_btn = Gtk.Button(icon_name="system-log-out-symbolic",
                                      tooltip_text=_("Abmelden"), visible=False)
        self._logout_btn.connect("clicked", self._on_logout)
        menu = Gio.Menu()
        menu.append(_("Über Cumulus"), "app.about")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                       tooltip_text=_("Hauptmenü"), primary=True))
        header.pack_end(self._logout_btn)
        toolbar = Adw.ToolbarView(content=self._toast)
        toolbar.add_top_bar(header)
        self.set_content(toolbar)

        self._build_login_page()
        self._build_busy_page()
        self._build_account_page()
        self._restore_session()

    # -- pages ---------------------------------------------------------------

    def _build_login_page(self) -> None:
        btn = Gtk.Button(label=_("Bei iCloud anmelden"), halign=Gtk.Align.CENTER)
        btn.add_css_class("pill")
        btn.add_css_class("suggested-action")
        btn.connect("clicked", self._on_login_clicked)
        page = Adw.StatusPage(
            icon_name="weather-overcast-symbolic",
            title=_("Bei iCloud anmelden"),
            description=_(
                "Die Anmeldung läuft auf Apples eigener Seite, inklusive "
                "Zwei-Faktor-Code. Dein Passwort wird von dieser App nicht "
                "gespeichert. Die Sitzung liegt nur im Schlüsselbund des Systems."
            ),
            child=btn,
        )
        self._stack.add_named(page, "login")

    def _build_busy_page(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        spinner = Gtk.Spinner(spinning=True, width_request=32, height_request=32)
        self._busy_label = Gtk.Label(label=_("Verbinde mit iCloud …"))
        box.append(spinner)
        box.append(self._busy_label)
        self._stack.add_named(box, "busy")

    def _build_account_page(self) -> None:
        group = Adw.PreferencesGroup(title=_("iCloud-Konto"))
        self._row_name = Adw.ActionRow(title=_("Name"))
        self._row_id = Adw.ActionRow(title=_("Apple-ID"))
        self._row_photos = Adw.ActionRow(title=_("Fotos"), subtitle="…")
        self._row_contacts = Adw.ActionRow(title=_("Kontakte"), subtitle="…")
        for r in (self._row_name, self._row_id, self._row_photos, self._row_contacts):
            r.add_css_class("property")
            group.add(r)
        refresh = Gtk.Button(label=_("Neu laden"), halign=Gtk.Align.CENTER, margin_top=12)
        refresh.add_css_class("pill")
        refresh.connect("clicked", lambda *_: self._load_counts())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.append(group)
        box.append(refresh)
        clamp = Adw.Clamp(child=box, maximum_size=520, margin_top=24, margin_bottom=24,
                          margin_start=12, margin_end=12)
        self._stack.add_named(Gtk.ScrolledWindow(child=clamp), "account")

    def _show(self, name: str, busy_text: str | None = None) -> None:
        if busy_text:
            self._busy_label.set_label(busy_text)
        self._stack.set_visible_child_name(name)
        self._logout_btn.set_visible(name == "account")

    def _toast_msg(self, text: str) -> None:
        self._toast.add_toast(Adw.Toast(title=text, timeout=5))

    # -- flow ----------------------------------------------------------------

    def _restore_session(self) -> None:
        self._show("busy", _("Gespeicherte Sitzung wird geprüft …"))

        def work():
            data = keyring.load_session()
            if not data:
                return None
            client = ICloudClient.from_session(data)
            client.validate()
            keyring.save_session(client.export_session())
            return client

        def done(client, error):
            if isinstance(error, SessionExpired) or (client is None and error is None):
                if error:
                    self._toast_msg(_("Sitzung abgelaufen, bitte neu anmelden"))
                self._show("login")
            elif error:
                self._toast_msg(str(error))
                self._show("login")
            else:
                self._set_client(client)

        run_in_thread(work, done)

    def _on_login_clicked(self, *_args) -> None:
        LoginWindow(self, self._on_login_success).present()

    def _on_login_success(self, cookies, user_agent: str) -> None:
        self._show("busy", _("Anmeldung wird übernommen …"))

        def work():
            client = ICloudClient(cookies, user_agent=user_agent)
            client.validate()
            keyring.save_session(client.export_session())
            return client

        def done(client, error):
            if error:
                self._toast_msg(_("Anmeldung fehlgeschlagen: {error}").format(error=error))
                self._show("login")
            else:
                self._set_client(client)

        run_in_thread(work, done)

    def _set_client(self, client: ICloudClient) -> None:
        self.client = client
        acc = client.account
        self._row_name.set_subtitle(acc.full_name or "–")
        self._row_id.set_subtitle(acc.apple_id or "–")
        self._show("account")
        self._load_counts()

    def _load_counts(self) -> None:
        client = self.client
        if not client:
            return
        for row in (self._row_photos, self._row_contacts):
            row.set_subtitle(_("wird geladen …"))

        def report(row, fmt):
            def done(value, error):
                if self.client is not client:
                    return  # logged out or re-logged in meanwhile: stale result
                if isinstance(error, SessionExpired):
                    self._toast_msg(_("Sitzung abgelaufen, bitte neu anmelden"))
                    self._forget_session()
                elif error:
                    row.set_subtitle(_("Fehler: {error}").format(error=error))
                else:
                    row.set_subtitle(fmt(value))
                    # Apple may rotate session cookies on any call. Saved here on
                    # the UI thread, so it can never undo a logout that follows.
                    try:
                        keyring.save_session(client.export_session())
                    except Exception:  # noqa: BLE001 - old copy still valid
                        pass
            return done

        run_in_thread(client.photo_count,
                      report(self._row_photos, lambda n: _("{n} Fotos und Videos").format(n=f"{n:n}")))
        run_in_thread(client.contact_count,
                      report(self._row_contacts, lambda n: _("{n} Kontakte").format(n=f"{n:n}")))

    def _on_logout(self, *_args) -> None:
        client = self.client
        self._show("busy", _("Abmelden …"))

        def work():
            if client:
                client.logout()
            keyring.clear_session()

        def done(_result, error):
            self._show("login")
            if error:
                self._toast_msg(_("Sitzung konnte nicht vollständig gelöscht werden: {error}").format(error=error))

        self.client = None
        run_in_thread(work, done)

    def _forget_session(self) -> None:
        if self.client is None:
            return  # both counters may report the expiry
        self.client = None
        run_in_thread(keyring.clear_session, lambda *_: None)
        self._show("login")


def license_notice() -> str:
    """The copyright and license line, the same as in README and on the website."""
    return _("Copyright © {year} {author}. Veröffentlicht unter der MIT-Lizenz.").format(
        year=COPYRIGHT_YEAR, author=AUTHOR)


class Application(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        Gtk.Window.set_default_icon_name(APP_ID)
        about = Gio.SimpleAction.new("about", None)
        about.connect("activate", lambda *_: self._show_about())
        self.add_action(about)

    def _show_about(self) -> None:
        props = dict(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=APP_VERSION,
            developer_name=AUTHOR,
            developers=[AUTHOR],
            copyright=license_notice(),
            license_type=Gtk.License.MIT_X11,
            website=WEBSITE,
            issue_url=ISSUE_URL,
            comments=_("Inoffizielles Projekt. Steht in keiner Verbindung zu Apple Inc. "
                       "iCloud und Apple sind Marken von Apple Inc."),
        )
        parent = self.props.active_window
        if hasattr(Adw, "AboutDialog"):  # libadwaita >= 1.5
            Adw.AboutDialog(**props).present(parent)
        else:
            Adw.AboutWindow(transient_for=parent, modal=True, **props).present()

    def do_activate(self) -> None:
        win = self.props.active_window or MainWindow(self)
        win.present()


def main(argv: list[str] | None = None) -> int:
    import locale
    import sys

    from .netsec import sanitize_environment

    sanitize_environment()

    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass
    return Application().run(argv if argv is not None else sys.argv)
