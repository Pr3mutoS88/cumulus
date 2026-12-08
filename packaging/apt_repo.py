"""Builds the APT package source (without signature) from a folder of .deb files.

Usage: python3 -I packaging/apt_repo.py <folder-with-debs> <output-folder>

Layout of the output (served at https://pr3mutos88.github.io/cumulus/apt):
    pool/main/<file>.deb
    dists/stable/Release                      (signed afterwards by apt-repo.sh)
    dists/stable/main/binary-all/Packages(.gz)
    dists/stable/main/binary-<arch>/Packages(.gz)   empty, so that apt on
        amd64/i386/arm64/armhf finds a list and shows no notice
"""
import gzip
import hashlib
import os
import shutil
import subprocess
import sys
from email.utils import formatdate

SUITE = "stable"
COMPONENT = "main"
ARCHES = ("amd64", "arm64", "armhf", "i386")


def control(deb):
    out = subprocess.run(["dpkg-deb", "-f", deb], check=True, capture_output=True, text=True).stdout
    return out.rstrip("\n")


def hashes(data):
    return {name: hashlib.new(name, data).hexdigest() for name in ("md5", "sha256")}


def write_packages(path, text):
    os.makedirs(path, exist_ok=True)
    data = text.encode()
    with open(os.path.join(path, "Packages"), "wb") as f:
        f.write(data)
    with gzip.GzipFile(os.path.join(path, "Packages.gz"), "wb", mtime=0) as f:
        f.write(data)


def build(src, out):
    debs = sorted(f for f in os.listdir(src) if f.endswith(".deb"))
    if not debs:
        sys.exit(f"Keine .deb-Dateien in {src}")
    pool = os.path.join(out, "pool", COMPONENT)
    os.makedirs(pool, exist_ok=True)
    stanzas = []
    for name in debs:
        target = os.path.join(pool, name)
        shutil.copyfile(os.path.join(src, name), target)
        with open(target, "rb") as f:
            data = f.read()
        h = hashes(data)
        stanzas.append(
            f"{control(target)}\n"
            f"Filename: pool/{COMPONENT}/{name}\n"
            f"Size: {len(data)}\n"
            f"MD5sum: {h['md5']}\n"
            f"SHA256: {h['sha256']}\n"
        )
    dist = os.path.join(out, "dists", SUITE)
    write_packages(os.path.join(dist, COMPONENT, "binary-all"), "\n".join(stanzas))
    for arch in ARCHES:
        write_packages(os.path.join(dist, COMPONENT, f"binary-{arch}"), "")

    files = []
    for root, _, names in os.walk(dist):
        for n in names:
            p = os.path.join(root, n)
            with open(p, "rb") as f:
                data = f.read()
            files.append((os.path.relpath(p, dist), len(data), hashes(data)))
    files.sort()
    release = [
        "Origin: Cumulus",
        "Label: Cumulus",
        f"Suite: {SUITE}",
        f"Codename: {SUITE}",
        f"Date: {formatdate(usegmt=True)}",
        "Architectures: all " + " ".join(ARCHES),
        f"Components: {COMPONENT}",
        "Description: Cumulus - iCloud for Linux",
        "Acquire-By-Hash: no",
    ]
    for key, algo in (("MD5Sum", "md5"), ("SHA256", "sha256")):
        release.append(f"{key}:")
        release += [f" {h[algo]} {size:>8} {rel}" for rel, size, h in files]
    with open(os.path.join(dist, "Release"), "w") as f:
        f.write("\n".join(release) + "\n")
    print(f"Paketquelle mit {len(debs)} Paket(en) in {out}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build(sys.argv[1], sys.argv[2])
