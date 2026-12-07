import pytest

from icloud_gnome.netsec import login_uri_allowed as host_allowed


@pytest.mark.parametrize("uri", [
    "https://www.icloud.com/",
    "https://idmsa.apple.com/appleauth/auth/signin",
    "https://appleid.cdn-apple.com/x.js",
    "about:blank",
])
def test_allowed(uri):
    assert host_allowed(uri)


@pytest.mark.parametrize("uri", [
    "http://www.icloud.com/",           # no plain HTTP
    "https://icloud.com.evil.example/",  # lookalike
    "https://evilapple.com/",
    "https://example.org/",
    "https://www.icloud.com@evil.example/",
    "https://www.icloud.com:443@evil.example/",
    "file:///etc/passwd",
    "data:text/html,<form>",
])
def test_blocked(uri):
    assert not host_allowed(uri)
