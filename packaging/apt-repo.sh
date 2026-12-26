#!/bin/sh
# Builds and signs the APT package source.
# Usage: sh packaging/apt-repo.sh <folder-with-debs> <output-folder>
# Signs with every key from packaging/apt/cumulus-archive-keyring.gpg (shipped
# in every .deb) whose private part is in gpg. In GitHub Actions it comes from
# the secret APT_SIGNING_KEY_2. To replace the key, ship and sign with the old
# and the new one for a while: apt accepts the source if it trusts one of the
# signatures, so PCs that only know the old key keep getting updates.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SRC=$1 OUT=$2
KEYRING="$ROOT/packaging/apt/cumulus-archive-keyring.gpg"
SIGNERS=""
for fpr in $(gpg --show-keys --with-colons "$KEYRING" | awk -F: '/^pub/ {p=1} /^fpr/ && p {print $10; p=0}'); do
    if gpg --list-secret-keys "$fpr" >/dev/null 2>&1; then
        SIGNERS="$SIGNERS --local-user $fpr"
    else
        echo "::warning::Privater Schlüssel $fpr fehlt, es wird ohne ihn signiert."
    fi
done
if [ -z "$SIGNERS" ]; then
    echo "Kein privater Signierschlüssel vorhanden (Secret APT_SIGNING_KEY_2)." >&2
    exit 1
fi
python3 -I "$ROOT/packaging/apt_repo.py" "$SRC" "$OUT"
REL="$OUT/dists/stable"
# $SIGNERS is split into words on purpose.
gpg --batch --yes $SIGNERS --digest-algo SHA512 --clearsign -o "$REL/InRelease" "$REL/Release"
gpg --batch --yes $SIGNERS --digest-algo SHA512 -abs -o "$REL/Release.gpg" "$REL/Release"
cp "$KEYRING" "$OUT/cumulus-archive-keyring.gpg"
cp "$ROOT/packaging/apt/cumulus.list" "$OUT/cumulus.list"
echo "Signiert mit:$SIGNERS"
