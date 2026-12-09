"""German and English user interface texts.

The source texts in the code are German. ``_()`` returns the English text
when the system language is not German. The language is read once from the
usual locale variables (LANGUAGE, LC_ALL, LC_MESSAGES, LANG), in that order.
"""

from __future__ import annotations

import os

EN: dict[str, str] = {
    # app.py
    "Abmelden": "Sign out",
    "Bei iCloud anmelden": "Sign in to iCloud",
    "Die Anmeldung läuft auf Apples eigener Seite, inklusive Zwei-Faktor-Code. "
    "Dein Passwort wird von dieser App nicht gespeichert. Die Sitzung liegt nur "
    "im Schlüsselbund des Systems.":
        "You sign in on Apple's own page, including the two-factor code. This "
        "app does not store your password. The session is kept only in the "
        "system keyring.",
    "Verbinde mit iCloud …": "Connecting to iCloud …",
    "iCloud-Konto": "iCloud account",
    "Name": "Name",
    "Apple-ID": "Apple Account",
    "Fotos": "Photos",
    "Kontakte": "Contacts",
    "Neu laden": "Reload",
    "Gespeicherte Sitzung wird geprüft …": "Checking saved session …",
    "Sitzung abgelaufen, bitte neu anmelden": "Session expired, please sign in again",
    "Anmeldung wird übernommen …": "Completing sign-in …",
    "Anmeldung fehlgeschlagen: {error}": "Sign-in failed: {error}",
    "wird geladen …": "loading …",
    "Fehler: {error}": "Error: {error}",
    "{n} Fotos und Videos": "{n} photos and videos",
    "{n} Kontakte": "{n} contacts",
    "Abmelden …": "Sign out …",
    "Wird abgemeldet …": "Signing out …",
    "Sitzung konnte nicht vollständig gelöscht werden: {error}":
        "Session could not be fully removed: {error}",
    "Über Cumulus": "About Cumulus",
    "Du bist angemeldet. Mail, Fotos, iCloud Drive und die anderen Apps "
    "öffnest du mit „iCloud öffnen“.":
        "You are signed in. Open Mail, Photos, iCloud Drive and the other apps "
        "with “Open iCloud”.",
    "iCloud öffnen": "Open iCloud",
    "icloud.com mit deiner Anmeldung in einem eigenen Fenster öffnen":
        "Open icloud.com with your sign-in in its own window",
    "Anzahl der Fotos und Kontakte neu abfragen": "Count photos and contacts again",
    "Von iCloud abmelden und die gespeicherte Sitzung löschen":
        "Sign out of iCloud and delete the saved session",
    "Von iCloud abmelden?": "Sign out of iCloud?",
    "Die gespeicherte Sitzung wird gelöscht. Zum nächsten Anmelden brauchst du "
    "wieder Apple-ID, Passwort und den Bestätigungscode.":
        "The saved session will be deleted. To sign in next time you will need "
        "your Apple Account, password and verification code again.",
    "Abbrechen": "Cancel",
    "Beenden": "Quit",
    "Kontofenster anzeigen": "Show account window",
    "Angemeldet. Dein Konto findest du im Menü des Wolken-Symbols.":
        "Signed in. Your account is in the menu of the cloud icon.",
    "Bei iCloud anmelden …": "Sign in to iCloud …",
    "Cumulus läuft im Hintergrund weiter": "Cumulus keeps running in the background",
    "Alles Wichtige findest du im Menü des Wolken-Symbols im Systembereich. "
    "Ganz beenden: dort „Beenden“ wählen.":
        "Everything you need is in the menu of the cloud icon in the system tray. "
        "To quit completely, choose “Quit” there.",
    "Hauptmenü": "Main menu",
    "Inoffizielles Projekt. Steht in keiner Verbindung zu Apple Inc. "
    "iCloud und Apple sind Marken von Apple Inc.":
        "Unofficial project. Not affiliated with Apple Inc. "
        "iCloud and Apple are trademarks of Apple Inc.",
    "Copyright © {year} {author}. Alle Rechte vorbehalten.":
        "Copyright © {year} {author}. All rights reserved.",
    "Alle Rechte vorbehalten.": "All rights reserved.",
    # login.py, webview.py
    "Bei Apple anmelden": "Sign in with Apple",
    "Schutzfilter konnte nicht aktiviert werden": "Protection filter could not be enabled",
    "Die Anmeldeseite wird ohne ihn nicht geladen.":
        "The sign-in page is not loaded without it.",
    "Sichere Verbindung zu Apple": "Secure connection to Apple",
    "Verbindung nicht geprüft": "Connection not verified",
    "Apple-Seite nicht erreichbar": "Apple page unreachable",
    "Bitte Internetverbindung prüfen und das Fenster neu öffnen.":
        "Please check your internet connection and open the window again.",
    "Unsichere Verbindung blockiert": "Insecure connection blocked",
    "Das Zertifikat des Servers ist ungültig. Es werden keine Anmeldedaten gesendet.":
        "The server's certificate is invalid. No sign-in data is sent.",
    # icloud_window.py
    "iCloud": "iCloud",
    "Zur iCloud-Startseite": "Go to the iCloud start page",
    "Seite neu laden": "Reload page",
    "Gespeichert in Downloads: {name}": "Saved in Downloads: {name}",
    "Ordner öffnen": "Open folder",
    "Download fehlgeschlagen: {error}": "Download failed: {error}",
    # client.py, keyring.py, netsec.py
    "Netzwerkfehler: {reason}": "Network error: {reason}",
    "Unerwartete Antwort (kein JSON)": "Unexpected response (not JSON)",
    "Kein Sitzungs-Cookie vorhanden": "No session cookie present",
    "Sitzung wurde nicht akzeptiert": "Session was not accepted",
    "Dienst {name!r} ist für dieses Konto nicht verfügbar":
        "Service {name!r} is not available for this account",
    "Freigabe-Anfrage an das Apple-Gerät fehlgeschlagen":
        "Approval request to the Apple device failed",
    "Bitte den Zugriff auf deinem iPhone oder Mac bestätigen und erneut versuchen":
        "Please approve access on your iPhone or Mac and try again",
    "Kontakte-Dienst lieferte keine Sync-Tokens": "Contacts service returned no sync tokens",
    "Fotoanzahl konnte nicht gelesen werden": "Photo count could not be read",
    "Sitzung konnte nicht im Schlüsselbund gespeichert werden":
        "Session could not be saved in the keyring",
    "Ziel blockiert (kein HTTPS-Server von Apple): {host}":
        "Destination blocked (not an Apple HTTPS server): {host}",
}


def system_language(env: dict[str, str] | None = None) -> str:
    """Two-letter language code from the locale variables, e.g. 'de' or 'en'."""
    env = os.environ if env is None else env
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = env.get(var, "")
        # LANGUAGE may list several, e.g. "de_DE:en". C/POSIX mean "no choice".
        first = value.split(":")[0].strip()
        if first and first not in ("C", "POSIX") and not first.startswith("C."):
            return first[:2].lower()
    return "en"


_ENGLISH = system_language() != "de"


def use_english(enabled: bool) -> None:
    """Switch the language at runtime (used by tests)."""
    global _ENGLISH
    _ENGLISH = enabled


def _(text: str) -> str:
    return EN.get(text, text) if _ENGLISH else text
