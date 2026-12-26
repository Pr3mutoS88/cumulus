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


def gpg(home, *args, **kw):
    return subprocess.run(["gpg", "--homedir", str(home), "--batch", *args],
                          check=True, capture_output=True, **kw).stdout


@pytest.mark.skipif(not all(map(shutil.which, ("gpg", "gpgv", "apt-get"))), reason="gpg oder apt fehlt")
@pytest.mark.parametrize("secrets,trusted,ok", [
    (("old", "new"), "old", True),   # PC without the update that brings the new key
    (("old", "new"), "new", True),
    (("old",), "both", True),        # APT_SIGNING_KEY_2 not stored yet
    (("new",), "both", True),        # old key retired
    (("new",), "old", False),
])
def test_key_change_keeps_apt_working(tmp_path, secrets, trusted, ok):
    root = tmp_path / "root"
    shutil.copytree(os.path.join(ROOT, "packaging"), root / "packaging",
                    ignore=shutil.ignore_patterns("icons"))
    public = {}
    ci = tmp_path / "ci"
    ci.mkdir(mode=0o700)
    for name in ("old", "new"):
        home = tmp_path / name
        home.mkdir(mode=0o700)
        gpg(home, "--passphrase", "", "--quick-gen-key", f"Test {name}", "ed25519", "sign", "never")
        public[name] = gpg(home, "--export")
        if name in secrets:
            gpg(ci, "--import", input=gpg(home, "--export-secret-keys"))
    public["both"] = public["old"] + public["new"]
    (root / "packaging/apt/cumulus-archive-keyring.gpg").write_bytes(public["both"])
    (tmp_path / "debs").mkdir()
    make_deb(str(tmp_path), "9.9.9")
    repo = tmp_path / "repo"
    subprocess.run(["sh", str(root / "packaging/apt-repo.sh"), str(tmp_path / "debs"), str(repo)],
                   check=True, env={**os.environ, "GNUPGHOME": str(ci)})

    pc = tmp_path / "pc"
    for d in ("lists/partial", "cache/archives/partial"):
        os.makedirs(pc / d)
    (pc / "trusted.gpg").write_bytes(public[trusted])
    (pc / "sources.list").write_text(f"deb [signed-by={pc}/trusted.gpg] file:{repo} stable main\n")
    (pc / "status").write_text("")
    res = subprocess.run(
        ["apt-get", "update", "-o", f"Dir::State::Lists={pc}/lists", "-o", f"Dir::Cache={pc}/cache",
         "-o", f"Dir::State::status={pc}/status", "-o", f"Dir::Etc::SourceList={pc}/sources.list",
         "-o", "Dir::Etc::SourceParts=-", "-o", "APT::Sandbox::User=root",
         "-o", "APT::Update::Error-Mode=any"],
        capture_output=True, text=True)
    assert (res.returncode == 0) == ok, res.stdout + res.stderr


def test_keyring_has_old_and_new_key():
    if shutil.which("gpg") is None:
        pytest.skip("gpg fehlt")
    out = subprocess.run(["gpg", "--show-keys", "--with-colons",
                          os.path.join(ROOT, "packaging", "apt", "cumulus-archive-keyring.gpg")],
                         check=True, capture_output=True, text=True).stdout
    fprs = [l.split(":")[9] for l in out.splitlines() if l.startswith("fpr")]
    assert fprs == ["F5F569FE0E8CFAE54533D4271E8F599E9BC393CB", "B5FF81114347BEC79B5A9BA4FF6184C2DF3AD63C"]
