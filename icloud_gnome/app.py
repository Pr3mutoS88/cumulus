"""Prototype main window: login, show account, count photos and contacts."""

from __future__ import annotations

import threading
from typing import Any, Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from . import keyring  # noqa: E402
from . import cookies as ck  # noqa: E402
from .client import ICloudClient, SessionExpired  # noqa: E402
from .config import APP_ID, APP_NAME, APP_VERSION, AUTHOR, COPYRIGHT_YEAR, ISSUE_URL, WEBSITE  # noqa: E402
from .i18n import _  # noqa: E402
from .icloud_window import ICloudWindow  # noqa: E402
from .login import SESSION_COOKIE, LoginWindow  # noqa: E402
from .tray import MenuItem, Tray, icon_files  # noqa: E402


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
    def __init__(self, app: Adw.Application, start_hidden: bool = False) -> None:
        super().__init__(application=app, title=APP_NAME, default_width=480, default_height=600)
        self.client: ICloudClient | None = None
        # Started hidden: the window only shows up if it is needed (sign-in,
        # error, no tray). Otherwise Cumulus lives in the tray.
        self._start_hidden = start_hidden
        self._web: ICloudWindow | None = None
        self._login: LoginWindow | None = None

        self._toast = Adw.ToastOverlay()
        self._stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self._toast.set_child(self._stack)

        # Signing out is never a bare icon next to the window buttons: it has
        # a written label (in the menu and on the account page) and asks first.
        self._logout_action = Gio.SimpleAction.new("logout", None)
        self._logout_action.connect("activate", lambda *_: self._confirm_logout())
        self._logout_action.set_enabled(False)
        self.add_action(self._logout_action)

        header = Adw.HeaderBar()
        menu = Gio.Menu()
        account = Gio.Menu()
        account.append(_("Abmelden …"), "win.logout")
        menu.append_section(None, account)
        info = Gio.Menu()
        info.append(_("Über Cumulus"), "app.about")
        info.append(_("Beenden"), "app.quit")
        menu.append_section(None, info)
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                       tooltip_text=_("Hauptmenü"), primary=True))
        toolbar = Adw.ToolbarView(content=self._toast)
        toolbar.add_top_bar(header)
        self.set_content(toolbar)

        self.connect("close-request", self._on_close_request)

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
        group = Adw.PreferencesGroup(
            title=_("iCloud-Konto"),
            description=_("Du bist angemeldet. Mail, Fotos, iCloud Drive und die "
                          "anderen Apps öffnest du mit „iCloud öffnen“."))
        self._row_name = Adw.ActionRow(title=_("Name"))
        self._row_id = Adw.ActionRow(title=_("Apple-ID"))
        self._row_photos = Adw.ActionRow(title=_("Fotos"), subtitle="…")
        self._row_contacts = Adw.ActionRow(title=_("Kontakte"), subtitle="…")
        for r in (self._row_name, self._row_id, self._row_photos, self._row_contacts):
            r.connect("notify::subtitle", self._refresh_tray)
            r.add_css_class("property")
            group.add(r)
        open_btn = Gtk.Button(label=_("iCloud öffnen"), halign=Gtk.Align.CENTER, margin_top=12,
                              tooltip_text=_("icloud.com mit deiner Anmeldung in einem "
                                             "eigenen Fenster öffnen"))
        open_btn.add_css_class("pill")
        open_btn.add_css_class("suggested-action")
        open_btn.connect("clicked", lambda *_: self._open_icloud())
        refresh = Gtk.Button(label=_("Neu laden"), halign=Gtk.Align.CENTER,
                             tooltip_text=_("Anzahl der Fotos und Kontakte neu abfragen"))
        refresh.add_css_class("pill")
        refresh.connect("clicked", lambda *_: self._load_counts())
        logout = Gtk.Button(label=_("Abmelden …"), halign=Gtk.Align.CENTER, margin_top=6,
                            action_name="win.logout",
                            tooltip_text=_("Von iCloud abmelden und die gespeicherte "
                                           "Sitzung löschen"))
        logout.add_css_class("flat")
        logout.add_css_class("error")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.append(group)
        box.append(open_btn)
        box.append(refresh)
        box.append(logout)
        clamp = Adw.Clamp(child=box, maximum_size=520, margin_top=24, margin_bottom=24,
                          margin_start=12, margin_end=12)
        self._stack.add_named(Gtk.ScrolledWindow(child=clamp), "account")

    def _show(self, name: str, busy_text: str | None = None) -> None:
        if busy_text:
            self._busy_label.set_label(busy_text)
        self._stack.set_visible_child_name(name)
        self._logout_action.set_enabled(name == "account")
        if name == "login" and self.get_visible() and self._in_tray():
            # Signed out: nothing left to show, sign-in is in the tray menu.
            self.set_visible(False)
        self._refresh_tray()

    def _refresh_tray(self, *_args) -> None:
        app = self.get_application()
        if isinstance(app, Application):
            app.refresh_tray()

    def tray_info(self) -> tuple[str, list[str]]:
        """State ("account", "login" or the busy text), and the account lines."""
        page = self._stack.get_visible_child_name()
        state = self._busy_label.get_label() if page == "busy" else page
        rows = (self._row_name, self._row_id, self._row_photos, self._row_contacts)
        return state, [r.get_subtitle() or "" for r in rows]

    @property
    def signed_in(self) -> bool:
        return self._stack.get_visible_child_name() == "account"

    def _in_tray(self) -> bool:
        """Cumulus lives in the tray: no window unless the user asks for one."""
        app = self.get_application()
        return isinstance(app, Application) and app.tray_available

    def _first_result(self) -> None:
        """After the start-up check: stay in the tray, signed in or not.

        Signing in starts from the tray menu and opens only Apple's login
        window. The small window is shown only if there is no tray at all.
        """
        if not self._start_hidden:
            return
        self._start_hidden = False
        if not self._in_tray():
            # The tray host may still be answering: give it a moment, then
            # show the window if there is still no tray to live in.
            GLib.timeout_add(2000, lambda: (None if self._in_tray() else self.present(), False)[1])

    # -- tray ------------------------------------------------------------------

    def _on_close_request(self, *_args) -> bool:
        """With a tray icon, closing only hides the window; the app keeps running."""
        app = self.get_application()
        if not (isinstance(app, Application) and app.tray_available):
            return False
        self.set_visible(False)
        app.notify_hidden_once()
        return True

    def toggle(self) -> None:
        page = self._stack.get_visible_child_name()
        if page != "account" and not self.get_visible() and self._in_tray():
            if page == "login":
                self.start_login()  # nothing to show yet: straight to Apple's sign-in
            # busy: the tray menu already says what is going on
        elif self.get_visible():
            self.close()
        else:
            self.present()

    def _toast_msg(self, text: str) -> None:
        if self.get_visible() or not self._in_tray():
            self._toast.add_toast(Adw.Toast(title=text, timeout=5))
        else:
            # Window hidden in the tray: a toast would never be seen.
            app = self.get_application()
            note = Gio.Notification.new(APP_NAME)
            note.set_body(text)
            app.send_notification("message", note)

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
            self._first_result()

        run_in_thread(work, done)

    def start_login(self) -> None:
        """From the tray: open only Apple's login window, no account window."""
        if not self._in_tray():
            self.present()
        self._on_login_clicked()

    def confirm_logout(self) -> None:
        if not self._in_tray():
            self.present()
        self._confirm_logout()

    def _on_login_clicked(self, *_args) -> None:
        if self._login is not None:
            self._login.present()
            return
        parent = self if self.get_visible() else None
        login = LoginWindow(parent, self._on_login_success, application=self.get_application())

        def closed(*_a):
            if self._login is login:
                self._login = None
            return False

        login.connect("close-request", closed)
        login.connect("destroy", closed)
        self._login = login
        login.present()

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
                if not self.get_visible():
                    self._toast_msg(_("Angemeldet. Dein Konto findest du im Menü des "
                                      "Wolken-Symbols."))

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

    # -- iCloud window ---------------------------------------------------------

    def _open_icloud(self) -> None:
        if self._web is not None:
            self._web.present()
            return
        client = self.client
        if client is None:
            return
        cookies = ck.dump_jar(client.jar)

        def closed(new_cookies):
            if self._web is web:
                self._web = None
            if self.client is not client:
                return  # signed out or signed in again meanwhile
            if any(c.name == SESSION_COOKIE for c in new_cookies):
                # Apple may have renewed the session in the web view: keep it.
                for c in new_cookies:
                    client.jar.set_cookie(c.to_jar_cookie())
                try:
                    keyring.save_session(client.export_session())
                except Exception:  # noqa: BLE001 - old copy still valid
                    pass
            # Signed out on icloud.com? Then this check notices it.
            self._load_counts()

        web = ICloudWindow(self.get_application(), cookies, closed)
        self._web = web
        web.present()

    def _close_icloud(self) -> None:
        web, self._web = self._web, None
        if web is not None:
            web.close()

    # -- sign out ----------------------------------------------------------------

    def _confirm_logout(self) -> None:
        heading = _("Von iCloud abmelden?")
        body = _("Die gespeicherte Sitzung wird gelöscht. Zum nächsten Anmelden "
                 "brauchst du wieder Apple-ID, Passwort und den Bestätigungscode.")

        def answered(response: str) -> None:
            if response == "logout":
                self._on_logout()

        if hasattr(Adw, "AlertDialog"):  # libadwaita >= 1.5
            dialog = Adw.AlertDialog(heading=heading, body=body)
        else:
            parent = self if self.get_visible() else None
            dialog = Adw.MessageDialog(transient_for=parent, modal=parent is not None,
                                       heading=heading, body=body)
        dialog.add_response("cancel", _("Abbrechen"))
        dialog.add_response("logout", _("Abmelden"))
        dialog.set_response_appearance("logout", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, r: answered(r))
        if hasattr(Adw, "AlertDialog"):
            # Hidden in the tray: the question gets its own small window.
            dialog.present(self if self.get_visible() else None)
        else:
            dialog.present()

    def _on_logout(self, *_args) -> None:
        self._close_icloud()
        client = self.client
        self._show("busy", _("Wird abgemeldet …"))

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
        self._close_icloud()
        run_in_thread(keyring.clear_session, lambda *_: None)
        self._show("login")


def license_notice() -> str:
    """The copyright line, the same as in README and on the website."""
    return _("Copyright © {year} {author}. Alle Rechte vorbehalten.").format(
        year=COPYRIGHT_YEAR, author=AUTHOR)


class Application(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        Gtk.Window.set_default_icon_name(APP_ID)
        for name, callback in (("about", self._show_about), ("quit", self._quit),
                               ("show", self._show_main), ("open-icloud", self._open_icloud)):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda *_a, cb=callback: cb())
            self.add_action(action)
        self.set_accels_for_action("app.quit", ["<Control>q"])

        self._hidden_notice_sent = False
        self._tray_state: tuple | None = None
        self._tray = Tray(APP_ID, APP_NAME, APP_ID, icon_files(APP_ID),
                          on_activate=lambda: self._main_window().toggle(),
                          items=[])
        self._tray.start(self._on_tray_available)

    # -- tray ------------------------------------------------------------------

    @property
    def tray_available(self) -> bool:
        return self._tray.available

    def _tray_items(self, state: str, lines: list[str]) -> list[MenuItem]:
        """Everything the account window offers, right in the tray menu."""
        win = self._main_window
        if state == "account":
            name, apple_id, photos, contacts = lines
            items = [MenuItem(text, enabled=False) for text in (name, apple_id, photos, contacts)
                     if text and text != "–"]
            items += [
                MenuItem(separator=True),
                MenuItem(_("iCloud öffnen"), self._open_icloud),
                MenuItem(_("Neu laden"), lambda: win()._load_counts()),
                MenuItem(_("Kontofenster anzeigen"), self._show_main),
                MenuItem(separator=True),
                MenuItem(_("Über Cumulus"), self._show_about),
                MenuItem(_("Abmelden …"), lambda: win().confirm_logout()),
            ]
        elif state == "login":
            items = [
                MenuItem(_("Bei iCloud anmelden …"), lambda: win().start_login()),
                MenuItem(separator=True),
                MenuItem(_("Über Cumulus"), self._show_about),
            ]
        else:  # busy: checking the saved session, taking over a login, …
            items = [
                MenuItem(state, enabled=False),
                MenuItem(separator=True),
                MenuItem(_("Über Cumulus"), self._show_about),
            ]
        return items + [MenuItem(_("Beenden"), self._quit)]

    def refresh_tray(self) -> None:
        win = next((w for w in self.get_windows() if isinstance(w, MainWindow)), None)
        state, lines = win.tray_info() if win else ("login", [])
        key = (state, tuple(lines))
        if key != self._tray_state:
            self._tray_state = key
            self._tray.set_items(self._tray_items(state, lines))

    def _on_tray_available(self, available: bool) -> None:
        # Tray host gone (e.g. panel restarted without tray): never leave the
        # app running with no way back to it.
        if not available:
            win = self._main_window()
            if not win.get_visible() and win._login is None:
                win.present()

    def notify_hidden_once(self) -> None:
        if self._hidden_notice_sent:
            return
        self._hidden_notice_sent = True
        note = Gio.Notification.new(_("Cumulus läuft im Hintergrund weiter"))
        note.set_body(_("Alles Wichtige findest du im Menü des Wolken-Symbols im "
                        "Systembereich. Ganz beenden: dort „Beenden“ wählen."))
        self.send_notification("hidden", note)

    def _main_window(self) -> "MainWindow":
        win = next((w for w in self.get_windows() if isinstance(w, MainWindow)), None)
        return win or MainWindow(self)

    def _show_main(self) -> None:
        self._main_window().present()

    def _open_icloud(self) -> None:
        self._main_window()._open_icloud()

    def _quit(self) -> None:
        self._tray.stop()
        for w in list(self.get_windows()):
            w.destroy()
        self.quit()

    def _show_about(self) -> None:
        props = dict(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=APP_VERSION,
            developer_name=AUTHOR,
            developers=[AUTHOR],
            copyright=license_notice(),
            license=_("Alle Rechte vorbehalten."),
            website=WEBSITE,
            issue_url=ISSUE_URL,
            comments=_("Inoffizielles Projekt. Steht in keiner Verbindung zu Apple Inc. "
                       "iCloud und Apple sind Marken von Apple Inc."),
        )
        parent = self.props.active_window
        if parent is not None and not parent.get_visible():
            parent = None  # opened from the tray: its own window
        if hasattr(Adw, "AboutDialog"):  # libadwaita >= 1.5
            Adw.AboutDialog(**props).present(parent)
        else:
            Adw.AboutWindow(transient_for=parent, modal=True, **props).present()

    def do_activate(self) -> None:
        win = next((w for w in self.get_windows() if isinstance(w, MainWindow)), None)
        if win is None:
            # First start: always into the tray; sign-in is in its menu.
            MainWindow(self, start_hidden=True)
        elif win.get_visible():
            win.present()
        else:
            # Started again from the menu: signed in shows the account,
            # signed out opens only Apple's sign-in.
            win.toggle()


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
