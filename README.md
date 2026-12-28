# Cumulus 1.0

Stabile Version 1.0.6. **Projektseite:** https://pr3mutos88.github.io/cumulus/

> **Hinweis:** Cumulus ist ein inoffizielles Projekt und steht in keiner
> Verbindung zu Apple Inc. iCloud und Apple sind Marken von Apple Inc.

Cumulus bringt iCloud auf den Linux-Desktop: Anmeldung auf Apples eigener
Seite, die Sitzung im Schlüsselbund, und icloud.com in einem abgeschotteten
Fenster. Dazu kommt, was ein Browser-Tab nicht kann:

- **Schnellzugriff im Systembereich:** Fotos, iCloud Drive, Mail, Notizen und
  Kalender als Einträge im Menü des Wolken-Symbols, sie öffnen gleich die
  richtige Ansicht.
- **Desktop-Meldungen:** wenn ein Download fertig ist (mit „Ordner öffnen“) und
  wenn die Anmeldung abgelaufen ist (mit „Neu anmelden“). Die Sitzung wird dafür
  alle 20 Minuten im Hintergrund geprüft.
- **Hochladen per Drag & Drop:** Dateien aufs iCloud-Fenster ziehen, sie landen
  in der obersten Ebene von iCloud Drive. Ohne Fenster geht es über „Dateien
  nach iCloud Drive hochladen …“ im Menü. Der Fortschritt steht im Menü.
- **Einstellungen im Menü:** Download-Ordner wählen und „Beim Anmelden am
  Computer starten“ per Häkchen (Eintrag in `~/.config/autostart`).
- **Fenster merken:** Größe, Vollbild und (unter X11, also z. B. Linux Mint
  Cinnamon) Position des iCloud-Fensters bleiben erhalten. Wayland lässt Apps
  ihre Position nicht setzen, dort merkt sich Cumulus nur die Größe.
- **Hell/Dunkel-Symbol:** Das Wolken-Symbol ist weiß auf dunklen und dunkel auf
  hellen Leisten und wechselt mit, wenn du das Design änderst. Unter
  Einstellungen → Symbol im Systembereich lässt es sich auch fest einstellen
  (auch farbig wie bisher).

Einstellungen liegen in `~/.config/cumulus/settings.json` (nur für dich
lesbar, keine Zugangsdaten).

## Sprache

Die Oberfläche gibt es auf Deutsch und Englisch. Cumulus folgt der
Systemsprache: Deutsch, wenn sie Deutsch ist, sonst Englisch. Zum Ausprobieren:
`LANGUAGE=en cumulus` bzw. `LANGUAGE=de cumulus`.

## Was die App tut und was nicht

- Sie öffnet `www.icloud.com` in einem eigenen, flüchtigen Webfenster.
  Dort meldest du dich ganz normal an, inklusive Zwei-Faktor-Code.
- Sie liest **kein Passwort** und schleust keine Skripte in die Seite ein.
  Sie wartet nur, bis Apple das Sitzungs-Cookie setzt.
- Die Sitzungs-Cookies (nur von `icloud.com` und `apple.com`) landen im
  **GNOME-Schlüsselbund** (Eintrag „iCloud-Sitzung (Cumulus)“),
  nirgends sonst. Das Webfenster selbst speichert nichts auf der Festplatte.
- Im Webfenster sind nur HTTPS-Seiten von Apple erlaubt. Ein Inhaltsfilter
  blockiert außerdem jedes Skript, Bild oder jede Datenverbindung, die nicht
  von einer Apple-Domain kommt. Die Seite wird erst geladen, wenn dieser Filter
  aktiv ist. In der Titelleiste siehst du den aktuellen Server und ein Schloss.
- Netzwerkverkehr geht ausschließlich an Apple-Server: immer HTTPS mit
  Zertifikatsprüfung, ohne Proxy, Weiterleitungen nur zu Apple. Ein ungültiges
  Zertifikat bricht ab, es gibt kein „Trotzdem fortfahren“.
- Beim Start entfernt die App Umgebungsvariablen, die Verkehr umleiten oder
  TLS-Schlüssel mitschreiben könnten (`HTTPS_PROXY`, `SSLKEYLOGFILE`,
  `SSL_CERT_FILE` u. a., siehe `icloud_gnome/netsec.py`).
- Die App schreibt keine Logs und keine temporären Dateien. Auf der Festplatte
  liegt nur die kompilierte Filterliste in `~/.cache/cumulus/` (keine
  persönlichen Daten).
- **iCloud öffnen** (Knopf im Kontofenster) zeigt `www.icloud.com` mit Mail,
  Fotos, iCloud Drive usw. in einem eigenen Fenster, ohne neue Anmeldung. Es
  gelten dieselben Schutzregeln wie beim Anmeldefenster (flüchtig, nur Apple,
  Inhaltsfilter). Die gespeicherte Sitzung wird dem Fenster nur im Arbeitsspeicher
  übergeben. Downloads landen im Ordner „Downloads“ (oder dem gewählten Ordner).
- **Hochladen:** Gezogene Dateien schickt Cumulus selbst an iCloud Drive, über
  dieselben drei Schritte wie icloud.com (Platz anfragen, Datei senden, Datei
  eintragen). Auch das geht nur an Apple-Server über HTTPS; ein Ziel außerhalb
  von Apple wird abgelehnt, bevor ein Byte gesendet wird.
- **Symbol im Systembereich (Tray):** Cumulus lebt im Systembereich. Die App
  startet immer ganz ohne Fenster, auch wenn du noch nicht angemeldet bist.
  Angemeldet wird über „Bei iCloud anmelden …“ im Menü des Wolken-Symbols
  (oder einen Klick auf das Symbol): Dann öffnet sich nur Apples Anmeldefenster. Das Menü des
  Wolken-Symbols zeigt Name, Apple-ID, Fotos und Kontakte und bietet „iCloud
  öffnen“, „Neu laden“, „Kontofenster anzeigen“, „Über Cumulus“, „Abmelden …“
  und „Beenden“. Ein Klick auf das Symbol öffnet direkt iCloud, wenn du
  angemeldet bist, sonst Apples Anmeldefenster. Das Kontofenster ist optional
  (Menü „Kontofenster anzeigen“), Schließen versteckt es nur. Ganz beenden geht auch mit Strg+Q oder über das Hauptmenü. Gibt es
  keinen Systembereich, schließt das Fenster wie gewohnt.
- **Abmelden …** (im Hauptmenü ☰ und unten im Kontofenster) fragt vorher nach,
  beendet dann die Sitzung bei Apple und löscht den Schlüsselbund-Eintrag.

## Installation als Paket (Linux Mint 22, Ubuntu 24.04, Debian 13)

Am einfachsten über die Cumulus-Paketquelle, dann kommen Updates automatisch
über die Aktualisierungsverwaltung:

```sh
wget -qO- https://pr3mutos88.github.io/cumulus/apt/cumulus-archive-keyring.gpg | sudo tee /usr/share/keyrings/cumulus-archive-keyring.gpg >/dev/null
wget -qO- https://pr3mutos88.github.io/cumulus/apt/cumulus.list | sudo tee /etc/apt/sources.list.d/cumulus.list >/dev/null
sudo apt update && sudo apt install cumulus
```

Oder die fertige `.deb` unter **Releases** auf GitHub herunterladen und mit
Doppelklick installieren (`sudo apt install ./cumulus_1.0.6_all.deb`). Ab
Version 0.6.0 bringt das Paket die Paketquelle selbst mit, Updates kommen
also auch so automatisch.

Die Paketquelle liegt unter `https://pr3mutos88.github.io/cumulus/apt` und ist
mit dem Schlüssel `B5FF 8111 4347 BEC7 9B5A  9BA4 FF61 84C2 DF3A D63C`
signiert (`packaging/apt/cumulus-archive-keyring.gpg`). Cumulus 1.0.4 und älter
kennt diesen Schlüssel noch nicht: Dort die drei Befehle oben einmal ausführen.

Danach steht **Cumulus** im Startmenü. Entfernen: `sudo apt remove cumulus`.
Paket neu bauen: `sh packaging/build.sh` (Name, App-ID und Version kommen nur
aus `icloud_gnome/config.py`).

**Flatpak (optional, für andere Distributionen):** Das Manifest liegt unter
`packaging/flatpak/`. Die Sandbox erlaubt nur Netz, Fenster und den
Ordner „Downloads“, sonst keinen Dateizugriff und keinen Zugriff auf den übrigen
Schlüsselbund. Bauen:

```sh
flatpak install --user flathub org.gnome.Platform//50 org.gnome.Sdk//50
flatpak-builder --user --install --force-clean build-dir packaging/flatpak/io.github.cumulus.Cumulus.yml
```

## Installation der Abhängigkeiten (zum Starten aus dem Quellordner)

Es werden nur Pakete der Distribution gebraucht, keine Python-Pakete aus dem Netz.

**Fedora**

```sh
sudo dnf install python3-gobject gtk4 libadwaita webkitgtk6.0 libsecret
```

**Ubuntu / Debian (ab Ubuntu 24.04, Debian 13)**

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-webkit-6.0 gir1.2-secret-1
```

**Arch**

```sh
sudo pacman -S python-gobject gtk4 libadwaita webkitgtk-6.0 libsecret
```

## Starten

```sh
./run.sh
```

(oder `python3 -m icloud_gnome` im Projektordner)

## Erste Schritte

1. Cumulus aus dem Startmenü starten. Es öffnet sich kein Fenster, nur die
   Wolke erscheint im Systembereich.
2. Auf die Wolke klicken (oder im Menü **Bei iCloud anmelden …** wählen),
   anmelden und den Zwei-Faktor-Code eingeben. Wenn Apple fragt, ob du diesem
   Browser vertrauen willst: **Vertrauen** wählen, dann hält die Sitzung länger.
3. Das Anmeldefenster schließt sich von selbst. Ab jetzt öffnet ein Klick auf
   die Wolke direkt iCloud, und Fotos, iCloud Drive, Mail, Notizen und
   Kalender stehen im Menü.
4. Optional: Unter **Einstellungen** im Menü den Download-Ordner wählen und
   „Beim Anmelden am Computer starten“ anhaken.

Etwas klappt nicht? Bitte ein
[Issue auf GitHub](https://github.com/Pr3mutoS88/cumulus/issues) anlegen,
mit dem Schritt, an dem es hakt, und wenn möglich der Ausgabe von `cumulus` im
Terminal.

## Erweiterter Datenschutz (ADP)

Ist bei dir aktuell aus. Der Code ist trotzdem vorbereitet: Mit ADP fragt die
App beim Laden der Fotos über Apples Schnittstelle die Freigabe auf deinem
iPhone oder Mac an (`ICloudClient.ensure_web_access`). Ohne ADP ist das ein
einzelner, folgenloser Aufruf.

## Aufbau

| Datei | Aufgabe |
|---|---|
| `icloud_gnome/app.py` | Hauptfenster (GTK4/libadwaita) |
| `icloud_gnome/webview.py` | Gemeinsame, abgeschottete Web-Ansicht (flüchtig, Domain-Sperre, Inhaltsfilter) |
| `icloud_gnome/login.py` | Anmeldefenster |
| `icloud_gnome/tray.py` | Symbol im Systembereich (StatusNotifierItem über D-Bus) |
| `icloud_gnome/icloud_window.py` | Fenster „iCloud öffnen“ (icloud.com mit gespeicherter Sitzung) |
| `icloud_gnome/keyring.py` | Sitzung im GNOME-Schlüsselbund (libsecret) |
| `icloud_gnome/client.py` | iCloud-Webdienste (validate, Fotos, Kontakte, Hochladen, ADP) |
| `icloud_gnome/cookies.py` | Cookie-Umwandlung WebKit ↔ Python |
| `packaging/` | .deb-Bau, Flatpak-Manifest, Startmenü-Eintrag, Logo |
| `icloud_gnome/settings.py` | Einstellungen (Download-Ordner, Fenster, Symbol) und Autostart |
| `icloud_gnome/theme.py` | Erkennt, ob die Leiste hell oder dunkel ist |
| `icloud_gnome/winpos.py` | Fensterposition unter X11 |
| `icloud_gnome/i18n.py` | Deutsche und englische Texte der Oberfläche |
| `icloud_gnome/netsec.py` | Netzwerk-Absicherung (TLS, Proxy, Weiterleitungen, Inhaltsfilter) |
| `tests/` | Tests mit nachgebildeten Apple-Antworten |

Tests ausführen: `python3 -m pytest` (braucht `python3-pytest`).

Die Aufrufe an Apples Webdienste orientieren sich an
[pyicloud](https://pypi.org/project/pyicloud) (MIT-Lizenz).

## Neue Version veröffentlichen

Das geht automatisch über GitHub Actions (`.github/workflows/release.yml`):

1. Im Pull Request die Version in `icloud_gnome/config.py` erhöhen und die
   Release-Notes als `release-notes/<Version>.md` anlegen.
2. Pull Request mergen. GitHub testet, baut die `.deb` und legt das Release
   `v<Version>` mit Datei und Notes an.
3. Danach baut `.github/workflows/pages.yml` die Projektseite (`docs/`)
   zusammen mit der signierten Paketquelle (`/apt`, alle `.deb` aus den
   Releases) und veröffentlicht beides auf GitHub Pages. Dafür braucht es das
   Secret `APT_SIGNING_KEY_2` (privater Signierschlüssel) und unter
   *Settings → Pages* die Quelle **GitHub Actions**.

---

© 2026 Maximilian Baumbach · Alle Rechte vorbehalten.

Eigentümer und Ersteller von Programm, Skripten und Produktseite ist Maximilian Baumbach. Das veröffentlichte Programm darf zum privaten Gebrauch genutzt werden. Der Quellcode ist zur Ansicht veröffentlicht; eine weitergehende Lizenz wird nicht erteilt. Vervielfältigung, Weitergabe oder Veränderung – auch auszugsweise – nur mit schriftlicher Zustimmung des Eigentümers.
