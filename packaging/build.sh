#!/bin/sh
# Builds dist/<slug>_<version>_all.deb and renders the Flatpak manifest.
# Name, ID and version come only from icloud_gnome/config.py.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PKG="$ROOT/packaging"
cfg() { python3 -I -c "import sys; sys.path.insert(0, sys.argv[1]); import icloud_gnome.config as c; print(getattr(c, sys.argv[2]))" "$ROOT" "$1"; }
NAME=$(cfg APP_NAME); ID=$(cfg APP_ID); SLUG=$(cfg APP_SLUG); VERSION=$(cfg APP_VERSION)
DATE=$(date -u +%Y-%m-%d)
render() { sed -e "s|@NAME@|$NAME|g" -e "s|@ID@|$ID|g" -e "s|@SLUG@|$SLUG|g" \
               -e "s|@VERSION@|$VERSION|g" -e "s|@DATE@|$DATE|g" -e "s|@LIBDIR@|${2:-}|g" "$1"; }

# Installs the app below $1 (a staging root) with library dir $2 and prefix $3.
stage() {
    dest=$1 lib=$2 prefix=$3
    mkdir -p "$dest$lib" "$dest$prefix/bin" "$dest$prefix/share/applications" "$dest$prefix/share/metainfo"
    cp -r "$ROOT/icloud_gnome" "$dest$lib/"
    find "$dest$lib" -name __pycache__ -prune -exec rm -rf {} +
    render "$PKG/launcher.py" "$lib" > "$dest$prefix/bin/$SLUG"
    chmod 755 "$dest$prefix/bin/$SLUG"
    render "$PKG/app.desktop.in" > "$dest$prefix/share/applications/$ID.desktop"
    render "$PKG/app.metainfo.xml.in" > "$dest$prefix/share/metainfo/$ID.metainfo.xml"
    for d in "$PKG"/icons/hicolor/*/apps; do
        size=$(basename "$(dirname "$d")")
        mkdir -p "$dest$prefix/share/icons/hicolor/$size/apps"
        cp "$d/app.png" "$dest$prefix/share/icons/hicolor/$size/apps/$ID.png"
    done
    # One-colour tray icons for dark and light panels.
    for d in "$PKG"/icons/tray/*; do
        size=$(basename "$d")
        mkdir -p "$dest$prefix/share/icons/hicolor/$size/apps"
        for variant in panel-dark panel-light; do
            cp "$d/$variant.png" "$dest$prefix/share/icons/hicolor/$size/apps/$ID-$variant.png"
        done
    done
}

build_deb() {
    work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
    stage "$work" "/usr/lib/$SLUG" /usr
    sed -i "1s|.*|#!/usr/bin/python3 -I|" "$work/usr/bin/$SLUG"
    # Package source for updates via the update manager (Aktualisierungsverwaltung).
    install -D -m 644 "$PKG/apt/cumulus-archive-keyring.gpg" "$work/usr/share/keyrings/$SLUG-archive-keyring.gpg"
    install -D -m 644 "$PKG/apt/cumulus.list" "$work/etc/apt/sources.list.d/$SLUG.list"
    mkdir -p "$work/DEBIAN"
    echo "/etc/apt/sources.list.d/$SLUG.list" > "$work/DEBIAN/conffiles"
    size=$(du -sk "$work/usr" "$work/etc" | awk '{s+=$1} END {print s}')
    cat > "$work/DEBIAN/control" <<CTRL
Package: $SLUG
Version: $VERSION
Architecture: all
Maintainer: Maximilian Baumbach <noreply@localhost>
Installed-Size: $size
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.4), gir1.2-webkit-6.0, gir1.2-secret-1
Recommends: gnome-keyring
Section: net
Priority: optional
Homepage: https://pr3mutos88.github.io/cumulus/
Description: $NAME - secure iCloud access for Linux
 Sign in on Apple's own page (including the two-factor code) in an
 isolated web view. The session is kept only in the keyring, and every
 connection goes encrypted and directly to Apple. German and English
 user interface.
CTRL
    find "$work" -type d -exec chmod 755 {} +
    find "$work/usr" "$work/etc" -type f ! -path "*/bin/*" -exec chmod 644 {} +
    mkdir -p "$ROOT/dist"
    dpkg-deb --root-owner-group --build "$work" "$ROOT/dist/${SLUG}_${VERSION}_all.deb"
}

render_flatpak() {
    out="$ROOT/packaging/flatpak/$ID.yml"
    render "$PKG/flatpak/manifest.yml.in" > "$out"
    echo "Flatpak-Manifest: $out"
}

case "${1:-all}" in
    deb) build_deb ;;
    flatpak) render_flatpak ;;
    stage) stage "$2" "$3" "$4" ;;  # used by the Flatpak build
    all) build_deb; render_flatpak ;;
esac
