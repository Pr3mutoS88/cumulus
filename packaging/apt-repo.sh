#!/bin/sh
# Builds and signs the APT package source.
# Usage: sh packaging/apt-repo.sh <folder-with-debs> <output-folder>
# The private signing key must already be in gpg (in GitHub Actions it comes
# from the secret APT_SIGNING_KEY). It has to match the public key in
# packaging/apt/cumulus-archive-keyring.gpg, which every .deb ships.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SRC=$1 OUT=$2
KEYRING="$ROOT/packaging/apt/cumulus-archive-keyring.gpg"
FPR=$(gpg --show-keys --with-colons "$KEYRING" | awk -F: '/^fpr/ {print $10; exit}')
if ! gpg --list-secret-keys "$FPR" >/dev/null 2>&1; then
    echo "Der private Schlüssel $FPR fehlt (Secret APT_SIGNING_KEY)." >&2
    exit 1
fi
python3 -I "$ROOT/packaging/apt_repo.py" "$SRC" "$OUT"
REL="$OUT/dists/stable"
gpg --batch --yes --local-user "$FPR" --digest-algo SHA512 --clearsign -o "$REL/InRelease" "$REL/Release"
gpg --batch --yes --local-user "$FPR" --digest-algo SHA512 -abs -o "$REL/Release.gpg" "$REL/Release"
cp "$KEYRING" "$OUT/cumulus-archive-keyring.gpg"
cp "$ROOT/packaging/apt/cumulus.list" "$OUT/cumulus.list"
echo "Signiert mit $FPR"
