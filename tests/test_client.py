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


# -- iCloud Drive upload ------------------------------------------------------

DOCWS = "https://p1-docws.icloud.com:443"
DRIVEWS = "https://p1-drivews.icloud.com:443"
CONTENT = "https://p1-contentws.icloud.com:443/upload/abc"


class RecordingApple(FakeApple):
    """Like FakeApple, but also reads streamed bodies (uploads) completely."""

    def https_open(self, req):
        data = req.data
        if data is not None and not isinstance(data, bytes):
            req.sent = b"".join(data)
        else:
            req.sent = data
        return super().https_open(req)


def upload_client():
    validate = json.loads(json.dumps(VALIDATE))
    validate["webservices"].update(docws={"url": DOCWS}, drivews={"url": DRIVEWS})
    routes = {
        "https://setup.icloud.com/setup/ws/1/validate": (200, validate, {}),
        "https://setup.icloud.com/setup/ws/1/requestWebAccessState": (200, {"isICDRSDisabled": False}, {}),
        f"{DRIVEWS}/retrieveItemDetailsInFolders": (200, [{"docwsid": "root", "zone": "com.apple.CloudDocs"}], {}),
        f"{DOCWS}/ws/com.apple.CloudDocs/upload/web": (200, [{"document_id": "DOC1", "url": CONTENT}], {}),
        CONTENT: (200, {"singleFile": {"fileChecksum": "FC", "wrappingKey": "WK",
                                       "referenceChecksum": "RC", "size": 11, "receipt": "R"}}, {}),
        f"{DOCWS}/ws/com.apple.CloudDocs/update/documents": (200, {"status": "OK"}, {}),
    }
    validate_cookie = ck.StoredCookie("X-APPLE-WEBAUTH-VALIDATE", "v=1:t=TOK123:x", ".icloud.com")
    client = ICloudClient([TOKEN, validate_cookie], client_id="CID")
    fake = RecordingApple(routes)
    client._opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(client.jar), fake)
    client.validate()
    fake.calls.clear()
    return client, fake


def test_upload_file_three_steps(tmp_path):
    f = tmp_path / 'Ur"laub.txt'
    f.write_bytes(b"hallo welt!")
    client, fake = upload_client()
    seen = []
    assert client.upload_file(str(f), lambda sent, total: seen.append((sent, total))) == 'Ur"laub.txt'
    urls = [c.full_url.split("?")[0] for c in fake.calls]
    assert urls[-4:] == [f"{DRIVEWS}/retrieveItemDetailsInFolders",
                         f"{DOCWS}/ws/com.apple.CloudDocs/upload/web", CONTENT,
                         f"{DOCWS}/ws/com.apple.CloudDocs/update/documents"]
    slot, content, update = fake.calls[-3:]
    assert "token=TOK123" in slot.full_url and "dsid=123" in slot.full_url
    assert json.loads(slot.sent) == {"filename": 'Ur"laub.txt', "type": "FILE",
                                     "content_type": "text/plain", "size": 11}
    # The file goes as multipart, streamed, with the right length.
    assert content.get_header("Content-type").startswith("multipart/form-data; boundary=")
    assert int(content.get_header("Content-length")) == len(content.sent)
    assert b"\r\n\r\nhallo welt!\r\n--" in content.sent
    assert b'filename="Ur%22laub.txt"' in content.sent
    assert seen[-1] == (11, 11)
    body = json.loads(update.sent)
    assert body["document_id"] == "DOC1" and body["command"] == "add_file"
    assert body["path"] == {"starting_document_id": "root", "path": 'Ur"laub.txt'}
    assert body["data"] == {"signature": "FC", "wrapping_key": "WK",
                            "reference_signature": "RC", "size": 11, "receipt": "R"}
    assert "token=TOK123" in update.full_url


def test_upload_never_leaves_apple(tmp_path):
    f = tmp_path / "a.txt"
    f.write_bytes(b"x")
    client, fake = upload_client()
    fake.routes[f"{DOCWS}/ws/com.apple.CloudDocs/upload/web"] = (
        200, [{"document_id": "D", "url": "https://evil.example.com/upload"}], {})
    with pytest.raises(ICloudError):
        client.upload_file(str(f))
    assert not any("evil" in c.full_url for c in fake.calls)


def test_upload_without_validate_cookie_is_expired(tmp_path):
    f = tmp_path / "a.txt"
    f.write_bytes(b"x")
    client, fake = upload_client()
    for c in list(client.jar):
        if c.name == "X-APPLE-WEBAUTH-VALIDATE":
            client.jar.clear(c.domain, c.path, c.name)
    with pytest.raises(SessionExpired):
        client.upload_file(str(f))


def test_upload_session_expired(tmp_path):
    f = tmp_path / "a.txt"
    f.write_bytes(b"x")
    client, fake = upload_client()
    fake.routes[f"{DRIVEWS}/retrieveItemDetailsInFolders"] = (421, {}, {})
    with pytest.raises(SessionExpired):
        client.upload_file(str(f))
