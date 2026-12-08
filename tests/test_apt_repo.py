import gzip
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

pytestmark = pytest.mark.skipif(shutil.which("dpkg-deb") is None, reason="dpkg-deb fehlt")


def make_deb(folder, version):
    work = os.path.join(folder, f"pkg-{version}")
    os.makedirs(os.path.join(work, "DEBIAN"))
    with open(os.path.join(work, "DEBIAN", "control"), "w") as f:
        f.write(f"Package: cumulus\nVersion: {version}\nArchitecture: all\n"
                "Maintainer: Test <t@localhost>\nDescription: test\n")
    subprocess.run(["dpkg-deb", "--root-owner-group", "--build", work,
                    os.path.join(folder, "debs", f"cumulus_{version}_all.deb")],
                   check=True, capture_output=True)


def test_repo_lists_every_version(tmp_path):
    os.makedirs(tmp_path / "debs")
    for v in ("0.5.1", "0.6.0"):
        make_deb(str(tmp_path), v)
    out = tmp_path / "apt"
    subprocess.run([sys.executable, "-I", os.path.join(ROOT, "packaging", "apt_repo.py"),
                    str(tmp_path / "debs"), str(out)], check=True)
    packages = (out / "dists/stable/main/binary-all/Packages").read_text()
    assert "Version: 0.5.1" in packages and "Version: 0.6.0" in packages
    assert "Filename: pool/main/cumulus_0.6.0_all.deb" in packages
    assert (out / "pool/main/cumulus_0.6.0_all.deb").exists()
    with gzip.open(out / "dists/stable/main/binary-all/Packages.gz", "rt") as f:
        assert f.read() == packages
    release = (out / "dists/stable/Release").read_text()
    assert "Architectures: all amd64" in release
    assert " main/binary-all/Packages\n" in release


def test_deb_ships_package_source():
    with open(os.path.join(ROOT, "packaging", "apt", "cumulus.list")) as f:
        line = [l for l in f if l.startswith("deb ")][0]
    assert "signed-by=/usr/share/keyrings/cumulus-archive-keyring.gpg" in line
    assert "https://pr3mutos88.github.io/cumulus/apt stable main" in line
