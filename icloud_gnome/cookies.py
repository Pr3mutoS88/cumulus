"""Convert cookies between WebKitGTK (libsoup) and Python's http.cookiejar.

Only cookies for Apple domains are kept. Everything else the login page may
have set is dropped and never stored.
"""

from __future__ import annotations

import http.cookiejar
from dataclasses import asdict, dataclass
from typing import Iterable

APPLE_DOMAINS = ("icloud.com", "apple.com")


def is_apple_domain(domain: str) -> bool:
    d = domain.lstrip(".").lower()
    return any(d == base or d.endswith("." + base) for base in APPLE_DOMAINS)


@dataclass
class StoredCookie:
    """A plain, JSON-serialisable cookie."""

    name: str
    value: str
    domain: str
    path: str = "/"
    secure: bool = True
    http_only: bool = True
    expires: int | None = None  # Unix timestamp, None = session cookie

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "StoredCookie":
        return cls(**{k: data[k] for k in cls.__dataclass_fields__ if k in data})

    def to_jar_cookie(self) -> http.cookiejar.Cookie:
        rest = {"HttpOnly": None} if self.http_only else {}
        return http.cookiejar.Cookie(
            version=0,
            name=self.name,
            value=self.value,
            port=None,
            port_specified=False,
            domain=self.domain,
            domain_specified=True,
            domain_initial_dot=self.domain.startswith("."),
            path=self.path or "/",
            path_specified=True,
            secure=self.secure,
            expires=self.expires,
            discard=self.expires is None,
            comment=None,
            comment_url=None,
            rest=rest,
        )

    @classmethod
    def from_jar_cookie(cls, c: http.cookiejar.Cookie) -> "StoredCookie":
        domain = c.domain
        # cookiejar strips nothing, but a Set-Cookie without leading dot that
        # had domain_specified should still match subdomains.
        if c.domain_specified and not domain.startswith("."):
            domain = "." + domain
        return cls(
            name=c.name,
            value=c.value or "",
            domain=domain,
            path=c.path or "/",
            secure=bool(c.secure),
            http_only=c.has_nonstandard_attr("HttpOnly"),
            expires=c.expires,
        )


def from_soup_cookie(cookie) -> StoredCookie:
    """Convert a Soup.Cookie (libsoup 3) as returned by WebKit's CookieManager."""
    expires_dt = cookie.get_expires()
    expires = int(expires_dt.to_unix()) if expires_dt is not None else None
    return StoredCookie(
        name=cookie.get_name(),
        value=cookie.get_value(),
        domain=cookie.get_domain(),
        path=cookie.get_path() or "/",
        secure=bool(cookie.get_secure()),
        http_only=bool(cookie.get_http_only()),
        expires=expires,
    )


def filter_apple(cookies: Iterable[StoredCookie]) -> list[StoredCookie]:
    return [c for c in cookies if is_apple_domain(c.domain)]


def jar_from(cookies: Iterable[StoredCookie]) -> http.cookiejar.CookieJar:
    jar = http.cookiejar.CookieJar()
    for c in filter_apple(cookies):
        jar.set_cookie(c.to_jar_cookie())
    return jar


def dump_jar(jar: http.cookiejar.CookieJar) -> list[StoredCookie]:
    return filter_apple(StoredCookie.from_jar_cookie(c) for c in jar)
