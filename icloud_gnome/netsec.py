"""Network hardening shared by the login window and the Python client.

Everything that carries login data (Apple ID, password, 2FA code in the web
view; session cookies in the client) must go
- over HTTPS with full certificate and hostname checking,
- directly to Apple (no proxy, no redirect to a foreign host),
- without TLS key logging that would let a local capture be decrypted.

This module has no GTK dependency so it can be unit tested.
"""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request

from .config import ALLOWED_API_HOSTS, ALLOWED_LOGIN_HOSTS
from .i18n import _

# Environment variables that could redirect traffic, swap the trust store, or
# write TLS session keys to disk (Wireshark-style key logs). They are removed
# before any network code runs, so the WebKit network process inherits a clean
# environment too.
UNSAFE_ENV = (
    # proxies (Python, libsoup/GIO, curl conventions)
    "http_proxy", "https_proxy", "all_proxy", "ftp_proxy", "no_proxy",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "FTP_PROXY", "NO_PROXY",
    "GIO_USE_PROXY_RESOLVER",
    # TLS key logging (OpenSSL via Python, GnuTLS via WebKit)
    "SSLKEYLOGFILE", "GNUTLS_KEYLOGFILE",
    # alternative trust stores / TLS backends
    "SSL_CERT_FILE", "SSL_CERT_DIR", "GIO_USE_TLS", "GIO_EXTRA_MODULES",
    # WebKit remote inspector would expose the login page to other processes
    "WEBKIT_INSPECTOR_SERVER", "WEBKIT_INSPECTOR_HTTP_SERVER",
)


def sanitize_environment(env: "os._Environ | dict" = os.environ) -> list[str]:
    """Drop UNSAFE_ENV from the environment. Returns the names removed."""
    removed = [k for k in UNSAFE_ENV if k in env]
    for k in removed:
        env.pop(k, None)
    return removed


def host_matches(host: str, bases) -> bool:
    host = (host or "").lower()
    return any(host == b or host.endswith("." + b) for b in bases)


def is_apple_https(url: str, bases=ALLOWED_API_HOSTS) -> bool:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.username is not None or parts.password is not None:
        return False
    return host_matches(parts.hostname or "", bases)


def login_uri_allowed(uri: str) -> bool:
    """Navigation guard for the login window."""
    if urllib.parse.urlsplit(uri).scheme == "about":
        return True
    return is_apple_https(uri, ALLOWED_LOGIN_HOSTS)


def is_apple_blob(uri: str, bases=ALLOWED_LOGIN_HOSTS) -> bool:
    """A blob: URL created by an Apple HTTPS page, e.g. blob:https://www.icloud.com/<id>.

    icloud.com builds downloads (photos, files) in the page and hands them
    over as such a link. The data already sits in the page's own memory; the
    origin in the URL says which page made it.
    """
    if not uri.startswith("blob:"):
        return False
    return is_apple_https(uri[len("blob:"):], bases)


class ForbiddenDestination(urllib.error.URLError):
    """A request or redirect would have left Apple's HTTPS servers."""


def require_apple_https(url: str) -> None:
    if not is_apple_https(url):
        host = urllib.parse.urlsplit(url).hostname or url
        raise ForbiddenDestination(_("Ziel blockiert (kein HTTPS-Server von Apple): {host}").format(host=host))


def make_ssl_context() -> ssl.SSLContext:
    """TLS 1.2+, certificate and hostname checks on, system CAs only."""
    paths = ssl.get_default_verify_paths()
    # Compiled-in default first, then the usual distro bundles (Debian/Ubuntu/
    # Mint, Fedora, openSUSE, Flatpak runtimes). Environment variables are
    # deliberately not consulted.
    candidates = (paths.openssl_cafile, "/etc/ssl/certs/ca-certificates.crt",
                  "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem")
    cafile = next((f for f in candidates if f and os.path.isfile(f)), None)
    capath = None if cafile else (
        paths.openssl_capath if os.path.isdir(paths.openssl_capath or "") else None)
    if cafile or capath:
        # Compiled-in system store, ignoring SSL_CERT_FILE/SSL_CERT_DIR.
        ctx = ssl.create_default_context(cafile=cafile, capath=capath)
    else:
        ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.keylog_filename = None  # create_default_context honours SSLKEYLOGFILE
    return ctx


class AppleOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to Apple over HTTPS; never downgrade or leave."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        newurl = urllib.parse.urljoin(req.full_url, newurl)
        require_apple_https(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def build_opener(jar) -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),  # ignore system/env proxies
        urllib.request.HTTPSHandler(context=make_ssl_context()),
        AppleOnlyRedirectHandler(),
        urllib.request.HTTPCookieProcessor(jar),
    )


# -- WebKit content filter ----------------------------------------------------
# decide-policy only sees page/frame navigations. Scripts, images, XHR/fetch and
# WebSockets are covered by this content blocker (Safari rule format), which
# WebKit applies to every load of the login view: block everything, then allow
# Apple hosts over https/wss plus local data:/blob:/about: URLs.

def _host_rule(scheme: str, base: str) -> dict:
    pattern = f"^{scheme}://([a-z0-9-]+\\.)*{base.replace('.', chr(92) + '.')}(:[0-9]+)?/"
    return {"trigger": {"url-filter": pattern}, "action": {"type": "ignore-previous-rules"}}


def content_filter_rules(bases=ALLOWED_LOGIN_HOSTS) -> list[dict]:
    rules = [{"trigger": {"url-filter": ".*"}, "action": {"type": "block"}}]
    for base in bases:
        for scheme in ("https", "wss"):
            rules.append(_host_rule(scheme, base))
    for local in ("data:", "blob:", "about:"):
        rules.append({"trigger": {"url-filter": "^" + local},
                      "action": {"type": "ignore-previous-rules"}})
    return rules


def content_filter_json(bases=ALLOWED_LOGIN_HOSTS) -> str:
    return json.dumps(content_filter_rules(bases))
