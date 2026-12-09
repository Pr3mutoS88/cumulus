"""Prototype main window: login, show account, count photos and contacts."""

from __future__ import annotations

import os
import threading
from typing import Any, Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from . import keyring, settings  # noqa: E402
from . import cookies as ck  # noqa: E402
from .client import ICloudClient, ICloudError, SessionExpired  # noqa: E402
from .config import (APP_ID, APP_NAME, APP_VERSION, AUTHOR, COPYRIGHT_YEAR,  # noqa: E402
                     ICLOUD_APPS, ISSUE_URL, WEBSITE)
from .i18n import _  # noqa: E402
from .icloud_window import ICloudWindow  # noqa: E402
from .login import SESSION_COOKIE, LoginWindow  # noqa: E402
from .theme import PanelTheme  # noqa: E402
from .tray import MenuItem, Tray, icon_files  # noqa: E402

# How often a signed-in session is checked in the background, so an expired
# sign-in is noticed (and announced) even while nothing else happens.
SESSION_CHECK_SECONDS = 20 * 60


def app_label(key: str) -> str:
    return {"photos": _("Fotos"), "iclouddrive": _("iCloud Drive"), "mail": _("Mail"),
            "notes": _("Notizen"), "calendar": _("Kalender")}[key]


def tray_icon_variant(style: str, panel_dark: bool) -> str:
    """Which tray icon to show: "" (coloured), "panel-dark" or "panel-light"."""
    if style == "color":
        return ""
    if style == "light":
        return "panel-light"  # dark cloud, for light panels
    if style == "dark":
        return "panel-dark"   # white cloud, for dark panels
    return "panel-dark" if panel_dark else "panel-light"


def tray_tooltip(state: str, lines: list[str] | tuple[str, ...], upload_status: str = "") -> str:
    """What the tray icon says when the mouse rests on it: signed in or not."""
    if upload_status:
        return upload_status
    if state == "account":
        apple_id = lines[1] if len(lines) > 1 and lines[1] not in ("", "–", "…") else ""
        return (_("Angemeldet als {apple_id}").format(apple_id=apple_id) if apple_id
                else _("Bei iCloud angemeldet"))
    if state == "login":
        return _("Nicht angemeldet")
    return state  # busy text, e.g. "Gespeicherte Sitzung wird geprüft …"


def upload_summary(done: list[str], failed: list[tuple[str, str]]) -> str:
    """One line for the notification after an upload."""
    if failed and not done:
        name, error = failed[0]
        if len(failed) == 1:
            return _("„{name}“ konnte nicht hochgeladen werden: {error}").format(name=name, error=error)
        return _("{n} Dateien konnten nicht hochgeladen werden: {error}").format(n=len(failed), error=error)
    if len(done) == 1:
        text = _("„{name}“ liegt jetzt in iCloud Drive.").format(name=done[0])
    else:
        text = _("{n} Dateien liegen jetzt in iCloud Drive.").format(n=len(done))
    if failed:
        text += " " + _("Bei {n} hat es nicht geklappt.").format(n=len(failed))
    return text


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
        self._check_id = 0
        self.upload_status = ""  # shown in the tray menu while uploading
        self._uploading = False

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

    def tray_click(self) -> None:
        """Click on the cloud: signed in opens iCloud, signed out opens Apple's sign-in."""
        page = self._stack.get_visible_child_name()
        if page == "account":
            self._open_icloud()
        elif page == "login":
            self.start_login()
        # busy: the tray menu already says what is going on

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
            self._notify("message", APP_NAME, text)

    def _notify(self, key: str, title: str, body: str, button: tuple[str, str, Any] | None = None) -> None:
        app = self.get_application()
        if isinstance(app, Application):
            app.notify(key, title, body, button)

    def _session_expired(self) -> None:
        """Signed out by Apple: clean up and say so on the desktop, with a way back."""
        if self.client is None:
            return  # already handled (several checks may report it)
        self._forget_session()
        self._notify("session", _("iCloud-Anmeldung abgelaufen"),
                     _("Bitte melde dich neu an, damit Cumulus wieder auf iCloud zugreifen kann."),
                     (_("Neu anmelden"), "app.login", None))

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
                    self._notify("session", _("iCloud-Anmeldung abgelaufen"),
                                 _("Bitte melde dich neu an, damit Cumulus wieder auf "
                                   "iCloud zugreifen kann."),
                                 (_("Neu anmelden"), "app.login", None))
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
        self._start_session_checks()

    # -- background session check -----------------------------------------------

    def _start_session_checks(self) -> None:
        if self._check_id:
            GLib.source_remove(self._check_id)
        self._check_id = GLib.timeout_add_seconds(SESSION_CHECK_SECONDS, self._check_session)

    def _check_session(self) -> bool:
        client = self.client
        if client is None:
            self._check_id = 0
            return GLib.SOURCE_REMOVE

        def work():
            client.validate()
            return client.export_session()

        def done(session, error):
            if self.client is not client:
                return
            if isinstance(error, SessionExpired):
                self._session_expired()
            elif error is None:
                try:
                    keyring.save_session(session)
                except Exception:  # noqa: BLE001 - old copy still valid
                    pass
            # Other errors (offline, Apple busy): try again next time.

        run_in_thread(work, done)
        return GLib.SOURCE_CONTINUE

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
                    self._session_expired()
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

    def _open_icloud(self, path: str | None = None) -> None:
        if self._web is not None:
            if path:
                self._web.open_path(path)
            else:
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

        web = ICloudWindow(self.get_application(), cookies, closed, start_path=path or "/",
                           on_upload=self.upload, on_notify=self._download_done)
        self._web = web
        web.present()

    def _download_done(self, text: str, path: str) -> None:
        self._notify("download", _("Download fertig"), text,
                     (_("Ordner öffnen"), "app.show-file", GLib.Variant("s", path)))

    # -- upload to iCloud Drive -----------------------------------------------------

    def choose_upload(self) -> None:
        """From the tray: pick files and upload them to iCloud Drive."""
        dialog = Gtk.FileDialog(title=_("Dateien nach iCloud Drive hochladen"),
                                accept_label=_("Hochladen"), modal=False)

        def picked(d, result):
            try:
                files = d.open_multiple_finish(result)
            except GLib.Error:
                return  # cancelled
            paths = [f.get_path() for f in files if f.get_path()]
            self.upload(paths)

        dialog.open_multiple(self._web if self._web is not None else None, None, picked)

    def upload(self, paths: list[str]) -> None:
        """Upload local files to the top level of iCloud Drive, one after another."""
        client = self.client
        if client is None:
            self._toast_msg(_("Zum Hochladen bitte zuerst bei iCloud anmelden"))
            return
        if self._uploading:
            self._notify("upload", _("Hochladen läuft schon"),
                         _("Bitte warte, bis die laufenden Dateien fertig sind."))
            return
        files = [p for p in paths if os.path.isfile(p)]
        skipped = len(paths) - len(files)
        if not files:
            self._notify("upload", _("Nichts hochgeladen"),
                         _("Ordner lassen sich nicht hochladen, nur einzelne Dateien."))
            return
        self._uploading = True
        total = sum(os.path.getsize(p) for p in files) or 1
        state = {"base": 0, "percent": -1}

        def set_status(text: str) -> None:
            self.upload_status = text
            self._refresh_tray()

        def progress(sent: int, _size: int) -> None:  # worker thread
            percent = min(100, (state["base"] + sent) * 100 // total)
            if percent != state["percent"]:
                state["percent"] = percent
                GLib.idle_add(lambda: (set_status(_("Hochladen: {percent} %").format(percent=percent)),
                                       GLib.SOURCE_REMOVE)[1])

        def work():
            done, failed = [], []
            for path in files:
                try:
                    done.append(client.upload_file(path, progress))
                except SessionExpired:
                    raise
                except (ICloudError, OSError) as e:
                    failed.append((os.path.basename(path), str(e)))
                state["base"] += os.path.getsize(path) if os.path.exists(path) else 0
            return done, failed

        def finished(result, error):
            self._uploading = False
            set_status("")
            if isinstance(error, SessionExpired):
                self._session_expired()
                return
            if error:
                result = ([], [(os.path.basename(files[0]), str(error))])
            done, failed = result
            if skipped:
                failed += [("", _("Ordner übersprungen"))] * skipped
            title = _("Hochladen fertig") if done else _("Hochladen fehlgeschlagen")
            self._notify("upload", title, upload_summary(done, failed),
                         (_("iCloud Drive öffnen"), "app.open-app", GLib.Variant("s", "iclouddrive"))
                         if done else None)
            if done and self._web is not None:
                self._web.reload_if_drive()
            if done and self.client is client:
                try:
                    keyring.save_session(client.export_session())
                except Exception:  # noqa: BLE001 - old copy still valid
                    pass

        set_status(_("Hochladen: {percent} %").format(percent=0))
        self._notify("upload", _("Hochladen nach iCloud Drive"),
                     _("„{name}“ wird hochgeladen …").format(name=os.path.basename(files[0]))
                     if len(files) == 1 else
                     _("{n} Dateien werden hochgeladen …").format(n=len(files)))
        run_in_thread(work, finished)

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
        if self._check_id:
            GLib.source_remove(self._check_id)
            self._check_id = 0
        run_in_thread(work, done)

    def _forget_session(self) -> None:
        if self.client is None:
            return  # both counters may report the expiry
        self.client = None
        if self._check_id:
            GLib.source_remove(self._check_id)
            self._check_id = 0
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
        # Buttons in desktop notifications.
        login = Gio.SimpleAction.new("login", None)
        login.connect("activate", lambda *_a: self._main_window().start_login())
        self.add_action(login)
        show_file = Gio.SimpleAction.new("show-file", GLib.VariantType.new("s"))
        show_file.connect("activate", lambda _a, p: self._show_file(p.get_string()))
        self.add_action(show_file)
        open_app = Gio.SimpleAction.new("open-app", GLib.VariantType.new("s"))
        open_app.connect("activate", lambda _a, p: self._open_app(p.get_string()))
        self.add_action(open_app)

        self._hidden_notice_sent = False
        self._tray_state: tuple | None = None
        self._settings = settings.load()
        self._panel = PanelTheme(lambda _dark: self._update_tray_icon())
        variant = self._icon_variant()
        self._tray = Tray(APP_ID, APP_NAME, self._icon_name(variant), icon_files(APP_ID, variant),
                          on_activate=lambda: self._main_window().tray_click(),
                          items=[])
        self._tray.start(self._on_tray_available)

    # -- notifications ------------------------------------------------------------

    def notify(self, key: str, title: str, body: str,
               button: tuple[str, str, Any] | None = None) -> None:
        """A desktop notification; ``button`` is (label, action, target or None)."""
        note = Gio.Notification.new(title)
        note.set_body(body)
        if button is not None:
            label, action, target = button
            if target is None:
                note.add_button(label, action)
            else:
                note.add_button_with_target(label, action, target)
        self.send_notification(key, note)

    def _show_file(self, path: str) -> None:
        if not (os.path.isabs(path) and os.path.exists(path)):
            return
        Gtk.FileLauncher.new(Gio.File.new_for_path(path)).open_containing_folder(None, None, None, None)

    def _open_app(self, key: str) -> None:
        path = dict(ICLOUD_APPS).get(key)
        if path:
            self._main_window()._open_icloud(path)

    # -- tray icon ------------------------------------------------------------------

    def _icon_variant(self) -> str:
        return tray_icon_variant(self._settings["tray_icon"], self._panel.dark)

    @staticmethod
    def _icon_name(variant: str) -> str:
        return f"{APP_ID}-{variant}" if variant else APP_ID

    def _update_tray_icon(self) -> None:
        variant = self._icon_variant()
        self._tray.set_icon(self._icon_name(variant), icon_files(APP_ID, variant))

    # -- settings -------------------------------------------------------------------

    def _set_icon_style(self, style: str) -> None:
        self._settings = settings.update(tray_icon=style)
        self._update_tray_icon()
        self.refresh_tray(force=True)

    def _toggle_autostart(self) -> None:
        try:
            settings.set_autostart(not settings.autostart_enabled())
        except OSError as e:
            self.notify("settings", APP_NAME,
                        _("Autostart konnte nicht geändert werden: {error}").format(error=e))
        self.refresh_tray(force=True)

    def _choose_download_dir(self) -> None:
        dialog = Gtk.FileDialog(title=_("Download-Ordner wählen"), accept_label=_("Auswählen"),
                                modal=False, initial_folder=Gio.File.new_for_path(settings.download_dir()))

        def picked(d, result):
            try:
                folder = d.select_folder_finish(result)
            except GLib.Error:
                return  # cancelled
            path = folder.get_path() if folder else None
            if path:
                self._settings = settings.update(download_dir=path)
                self.refresh_tray(force=True)

        dialog.select_folder(None, None, picked)

    def _reset_download_dir(self) -> None:
        self._settings = settings.update(download_dir="")
        self.refresh_tray(force=True)

    def _settings_menu(self) -> MenuItem:
        style = self._settings["tray_icon"]
        folder = settings.download_dir()
        home = GLib.get_home_dir()
        shown = "~" + folder[len(home):] if folder.startswith(home + os.sep) else folder
        styles = [("auto", _("Automatisch (passend zur Leiste)")),
                  ("dark", _("Hell (für dunkle Leisten)")),
                  ("light", _("Dunkel (für helle Leisten)")),
                  ("color", _("Farbig"))]
        folder_items = [
            MenuItem(_("Download-Ordner: {folder}").format(folder=shown), enabled=False),
            MenuItem(_("Download-Ordner wählen …"), self._choose_download_dir),
        ]
        if self._settings["download_dir"]:
            folder_items.append(MenuItem(_("Zurück zum Ordner „Downloads“"), self._reset_download_dir))
        return MenuItem(_("Einstellungen"), children=[
            *folder_items,
            MenuItem(separator=True),
            MenuItem(_("Beim Anmelden am Computer starten"), self._toggle_autostart,
                     toggle="checkmark", checked=settings.autostart_enabled()),
            MenuItem(separator=True),
            MenuItem(_("Symbol im Systembereich"), enabled=False),
            *[MenuItem(label, lambda s=key: self._set_icon_style(s), toggle="radio",
                       checked=style == key) for key, label in styles],
        ])

    # -- tray ------------------------------------------------------------------

    @property
    def tray_available(self) -> bool:
        return self._tray.available

    def _tray_items(self, state: str, lines: list[str], upload_status: str = "") -> list[MenuItem]:
        """Everything the account window offers, right in the tray menu."""
        win = self._main_window
        if state == "account":
            name, apple_id, photos, contacts = lines
            items = [MenuItem(text, enabled=False) for text in (name, apple_id, photos, contacts)
                     if text and text != "–"]
            items += [
                MenuItem(separator=True),
                MenuItem(_("iCloud öffnen"), self._open_icloud),
                *[MenuItem(app_label(key), lambda k=key: self._open_app(k)) for key, _p in ICLOUD_APPS],
                MenuItem(separator=True),
            ]
            if upload_status:
                items.append(MenuItem(upload_status, enabled=False))
            items += [
                MenuItem(_("Dateien nach iCloud Drive hochladen …"), lambda: win().choose_upload(),
                         enabled=not upload_status),
                MenuItem(_("Neu laden"), lambda: win()._load_counts()),
                MenuItem(_("Kontofenster anzeigen"), self._show_main),
                self._settings_menu(),
                MenuItem(separator=True),
                MenuItem(_("Über Cumulus"), self._show_about),
                MenuItem(_("Abmelden …"), lambda: win().confirm_logout()),
            ]
        elif state == "login":
            items = [
                MenuItem(_("Bei iCloud anmelden …"), lambda: win().start_login()),
                MenuItem(separator=True),
                self._settings_menu(),
                MenuItem(_("Über Cumulus"), self._show_about),
            ]
        else:  # busy: checking the saved session, taking over a login, …
            items = [
                MenuItem(state, enabled=False),
                MenuItem(separator=True),
                MenuItem(_("Über Cumulus"), self._show_about),
            ]
        return items + [MenuItem(_("Beenden"), self._quit)]

    def refresh_tray(self, force: bool = False) -> None:
        win = next((w for w in self.get_windows() if isinstance(w, MainWindow)), None)
        state, lines = win.tray_info() if win else ("login", [])
        upload_status = win.upload_status if win else ""
        key = (state, tuple(lines), upload_status)
        if force or key != self._tray_state:
            self._tray_state = key
            self._tray.set_items(self._tray_items(state, lines, upload_status))
            self._tray.set_tooltip(tray_tooltip(state, lines, upload_status))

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
        self._panel.stop()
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
            # Started again from the menu: like a click on the cloud
            # (signed in: iCloud, signed out: Apple's sign-in).
            if self.tray_available:
                win.tray_click()
            else:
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
