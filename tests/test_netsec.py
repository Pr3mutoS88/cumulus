"""Login data (password, 2FA code, session cookies) may only travel to Apple over
verified HTTPS. These tests pin the pieces that enforce that."""

import email.message
import io
import json
import pathlib
import re
import ssl
import urllib.request
import urllib.response

import pytest

from icloud_gnome import cookies as ck
from icloud_gnome import netsec
from icloud_gnome.client import ICloudClient, ICloudError

PKG = pathlib.Path(__file__).resolve().parent.parent / "icloud_gnome"
SECRET = "v=2:t=SECRET-TOKEN-VALUE"
TOKEN = ck.StoredCookie("X-APPLE-WEBAUTH-TOKEN", SECRET, ".icloud.com")


# -- environment -------------------------------------------------------------

def test_sanitize_removes_proxy_keylog_and_truststore_vars():
    env = {"HTTPS_PROXY": "http://mitm:8080", "http_proxy": "x", "SSLKEYLOGFILE": "/tmp/k",
           "SSL_CERT_FILE": "/tmp/evil.pem", "WEBKIT_INSPECTOR_SERVER": "127.0.0.1:9",
           "HOME": "/home/benutzer"}
    removed = netsec.sanitize_environment(env)
    assert env == {"HOME": "/home/benutzer"}
    assert "SSLKEYLOGFILE" in removed


# -- TLS ---------------------------------------------------------------------

def test_ssl_context_verifies_and_never_logs_keys(monkeypatch, tmp_path):
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "keys.log"))
    ctx = netsec.make_ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname
    assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2
    assert ctx.keylog_filename is None


def test_ssl_context_ignores_ssl_cert_file(monkeypatch, tmp_path):
    bogus = tmp_path / "evil.pem"
    bogus.write_text("not a certificate")
    monkeypatch.setenv("SSL_CERT_FILE", str(bogus))
    # Would raise if the bogus file were loaded as CA store.
    netsec.make_ssl_context()


def test_opener_ignores_proxy_env_and_verifies_tls(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://mitm.example:8080")
    monkeypatch.setenv("https_proxy", "http://mitm.example:8080")
    client = ICloudClient([TOKEN])
    handlers = client._opener.handlers
    # An empty ProxyHandler registers nothing; the default env-reading one must
    # not be there either.
    assert not any(getattr(h, "proxies", None) for h in handlers)
    assert not any(hasattr(h, "https_open") and isinstance(h, urllib.request.ProxyHandler)
                   for h in handlers)
    https = [h for h in handlers if isinstance(h, urllib.request.HTTPSHandler)]
    assert len(https) == 1
    ctx = https[0]._context
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


# -- destinations ------------------------------------------------------------

class Recorder(urllib.request.BaseHandler):
    handler_order = 100

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def _answer(self, req):
        self.calls.append(req)
        status, body, headers = self.routes.get(req.full_url.split("?")[0], (404, {}, {}))
        msg = email.message.Message()
        for k, v in headers.items():
            msg[k] = v
        resp = urllib.response.addinfourl(io.BytesIO(json.dumps(body).encode()), msg,
                                          req.full_url, status)
        resp.msg = "OK"
        return resp

    https_open = http_open = _answer


def client_with(routes):
    client = ICloudClient([TOKEN], client_id="CID")
    rec = Recorder(routes)
    client._opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), netsec.AppleOnlyRedirectHandler(),
        urllib.request.HTTPCookieProcessor(client.jar), rec)
    return client, rec


@pytest.mark.parametrize("target", [
    "https://evil.example/steal",
    "http://setup.icloud.com/setup/ws/1/x",   # downgrade
    "https://icloud.com.evil.example/",
])
def test_redirect_away_from_apple_is_refused(target):
    client, rec = client_with({
        "https://setup.icloud.com/setup/ws/1/validate": (302, {}, {"Location": target}),
    })
    with pytest.raises(ICloudError, match="blockiert"):
        client.validate()
    assert len(rec.calls) == 1  # the foreign host was never contacted


def test_redirect_within_apple_is_followed():
    client, rec = client_with({
        "https://setup.icloud.com/setup/ws/1/validate": (
            302, {}, {"Location": "https://p2-setup.icloud.com/setup/ws/1/validate"}),
        "https://p2-setup.icloud.com/setup/ws/1/validate": (200, {"dsInfo": {"dsid": "1"}}, {}),
    })
    client.validate()
    assert len(rec.calls) == 2


@pytest.mark.parametrize("url", [
    "https://evil.example/co",
    "http://p1-contactsws.icloud.com/co",
    "https://p1-contactsws.icloud.com@evil.example/co",
])
def test_session_cookie_never_sent_outside_apple(url):
    client, rec = client_with({})
    with pytest.raises(ICloudError):
        client._request("GET", url)
    assert rec.calls == []


def test_foreign_service_url_from_validate_is_refused():
    client, rec = client_with({"https://setup.icloud.com/setup/ws/1/validate": (200, {
        "dsInfo": {"dsid": "1"},
        "webservices": {"contacts": {"url": "https://contacts.evil.example"}},
    }, {})})
    client.validate()
    with pytest.raises(ICloudError):
        client.contacts()
    assert len(rec.calls) == 1


def test_foreign_cookies_from_keyring_are_dropped():
    jar = ck.jar_from([TOKEN, ck.StoredCookie("x", "y", ".evil.example")])
    assert [c.domain for c in jar] == [".icloud.com"]


def test_errors_do_not_contain_the_token():
    client, _ = client_with({"https://setup.icloud.com/setup/ws/1/validate": (500, {}, {})})
    with pytest.raises(ICloudError) as exc:
        client.validate()
    assert SECRET not in str(exc.value)


# -- WebKit content filter (emulated) ----------------------------------------

def _blocked(url, rules):
    blocked = False
    for r in rules:
        if re.search(r["trigger"]["url-filter"], url, re.I):
            blocked = r["action"]["type"] == "block"
    return blocked


@pytest.mark.parametrize("url", [
    "https://www.icloud.com/",
    "https://idmsa.apple.com/appleauth/auth/signin?x=1",
    "https://appleid.cdn-apple.com/appleauth/static/jsj/x.js",
    "https://p1-ckdatabasews.icloud.com:443/database/1",
    "wss://webcourier.push.apple.com/",
    "data:image/png;base64,AAAA",
    "blob:https://www.icloud.com/1234",
    "about:blank",
])
def test_content_filter_allows_apple(url):
    assert not _blocked(url, netsec.content_filter_rules())


@pytest.mark.parametrize("url", [
    "https://www.google-analytics.com/collect",
    "http://www.icloud.com/",
    "ws://webcourier.push.apple.com/",
    "https://icloud.com.evil.example/x.js",
    "https://evilicloud.com/",
    "https://www.icloud.com@evil.example/",
    "https://icloud.com:443@evil.example/",
])
def test_content_filter_blocks_everything_else(url):
    assert _blocked(url, netsec.content_filter_rules())


def test_content_filter_uses_only_webkit_regex_subset():
    # WebKit content blockers support no alternation (|) and no backrefs.
    for r in netsec.content_filter_rules():
        assert "|" not in r["trigger"]["url-filter"]
        assert not re.search(r"\\\d", r["trigger"]["url-filter"])


# -- no logging, no temp files -----------------------------------------------

def test_package_has_no_logging_or_temp_files():
    src = "\n".join(p.read_text() for p in PKG.glob("*.py"))
    for needle in ("print(", "import logging", "tempfile", "/tmp", "set_debuglevel", "sys.stderr"):
        assert needle not in src, needle
