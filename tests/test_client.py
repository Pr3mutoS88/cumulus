import email.message
import io
import json
import urllib.request
import urllib.response

import pytest

from icloud_gnome import cookies as ck
from icloud_gnome.client import ICloudClient, ICloudError, SessionExpired

TOKEN = ck.StoredCookie("X-APPLE-WEBAUTH-TOKEN", "v=2:t=abc", ".icloud.com")
OTHER = ck.StoredCookie("tracker", "x", ".example.com")

VALIDATE = {
    "dsInfo": {"dsid": "123", "fullName": "Erika Muster", "appleId": "erika@example.org"},
    "webservices": {
        "ckdatabasews": {"url": "https://p1-ckdatabasews.icloud.com:443", "status": "active"},
        "contacts": {"url": "https://p1-contactsws.icloud.com:443", "status": "active"},
    },
}


class FakeApple(urllib.request.BaseHandler):
    """Answers requests like Apple's servers would, records what was sent."""

    handler_order = 100  # before the real HTTPSHandler

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def https_open(self, req):
        path = req.full_url.split("?")[0]
        self.calls.append(req)
        status, body, headers = self.routes.get(path, (404, {}, {}))
        msg = email.message.Message()
        for k, v in headers.items():
            msg[k] = v
        resp = urllib.response.addinfourl(
            io.BytesIO(json.dumps(body).encode()), msg, req.full_url, status
        )
        resp.msg = "OK" if status == 200 else "ERR"
        return resp


def make_client(routes, cookies=(TOKEN,)):
    client = ICloudClient(list(cookies), client_id="CID")
    fake = FakeApple(routes)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(client.jar), fake
    )
    client._opener = opener
    return client, fake


def test_validate_reads_account_and_sends_origin():
    client, fake = make_client({"https://setup.icloud.com/setup/ws/1/validate": (200, VALIDATE, {})})
    acc = client.validate()
    assert acc.full_name == "Erika Muster"
    assert acc.dsid == "123"
    req = fake.calls[0]
    assert req.get_header("Origin") == "https://www.icloud.com"
    assert "X-APPLE-WEBAUTH-TOKEN=" in req.get_header("Cookie")
    assert "clientId=CID" in req.full_url
    assert client.params["dsid"] == "123"


def test_validate_without_cookie_is_expired():
    client, _ = make_client({}, cookies=())
    with pytest.raises(SessionExpired):
        client.validate()


def test_validate_401_is_expired():
    client, _ = make_client({"https://setup.icloud.com/setup/ws/1/validate": (421, {}, {})})
    with pytest.raises(SessionExpired):
        client.validate()


def test_rotated_cookie_is_stored():
    client, _ = make_client({
        "https://setup.icloud.com/setup/ws/1/validate": (
            200, VALIDATE,
            {"Set-Cookie": "X-APPLE-WEBAUTH-TOKEN=new; Domain=.icloud.com; Path=/; Secure; HttpOnly"},
        )
    })
    client.validate()
    exported = client.export_session()
    values = {c["name"]: c["value"] for c in exported["cookies"]}
    assert values["X-APPLE-WEBAUTH-TOKEN"] == "new"


def test_export_drops_foreign_cookies_and_roundtrips():
    client = ICloudClient([TOKEN, OTHER], client_id="CID")
    data = client.export_session()
    assert [c["name"] for c in data["cookies"]] == ["X-APPLE-WEBAUTH-TOKEN"]
    again = ICloudClient.from_session(data)
    assert again.client_id == "CID"
    assert any(c.name == "X-APPLE-WEBAUTH-TOKEN" for c in again.jar)


def test_photo_count_without_adp():
    base = "https://p1-ckdatabasews.icloud.com:443/database/1/com.apple.photos.cloud/production/private"
    client, fake = make_client({
        "https://setup.icloud.com/setup/ws/1/validate": (200, VALIDATE, {}),
        "https://setup.icloud.com/setup/ws/1/requestWebAccessState": (200, {"isICDRSDisabled": False}, {}),
        f"{base}/internal/records/query/batch": (
            200, {"batch": [{"records": [{"fields": {"itemCount": {"value": 4711}}}]}]}, {}
        ),
    })
    client.validate()
    assert client.photo_count() == 4711
    paths = [c.full_url.split("?")[0] for c in fake.calls]
    assert not any("requestPCS" in p for p in paths)


def test_contacts():
    co = "https://p1-contactsws.icloud.com:443/co"
    client, fake = make_client({
        "https://setup.icloud.com/setup/ws/1/validate": (200, VALIDATE, {}),
        f"{co}/startup": (200, {"prefToken": "p", "syncToken": "s"}, {}),
        f"{co}/contacts": (200, {"contacts": [{"firstName": "A"}, {"firstName": "B"}]}, {}),
    })
    client.validate()
    assert len(client.contacts()) == 2
    assert "syncToken=s" in fake.calls[-1].full_url


def test_missing_service():
    client, _ = make_client({"https://setup.icloud.com/setup/ws/1/validate": (
        200, {"dsInfo": {"dsid": "1"}, "webservices": {}}, {})})
    client.validate()
    with pytest.raises(ICloudError):
        client.contacts()


def test_contact_count_skips_phone_numbers():
    co = "https://p1-contactsws.icloud.com:443/co"
    client, fake = make_client({
        "https://setup.icloud.com/setup/ws/1/validate": (200, VALIDATE, {}),
        f"{co}/startup": (200, {"prefToken": "p", "syncToken": "s"}, {}),
        f"{co}/contacts": (200, {"contacts": [{"firstName": "A"}]}, {}),
    })
    client.validate()
    assert client.contact_count() == 1
    assert "includePhoneNumbers=false" in fake.calls[-1].full_url
