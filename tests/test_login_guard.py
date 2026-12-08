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


@pytest.mark.parametrize("uri, ok", [
    ("blob:https://www.icloud.com/3f2a-11", True),
    ("blob:https://photos.icloud-content.com/x", True),
    ("blob:http://www.icloud.com/x", False),       # no plain HTTP
    ("blob:https://evil.example/x", False),
    ("blob:https://icloud.com.evil.example/x", False),
    ("blob:null/x", False),
    ("https://www.icloud.com/", False),             # not a blob at all
])
def test_apple_blob(uri, ok):
    from icloud_gnome.netsec import is_apple_blob
    assert is_apple_blob(uri) is ok
