"""Minimal iCloud web client using only the Python standard library.

It talks to the same endpoints icloud.com uses. Requests are informed by
pyicloud (MIT), but no code needs a password: authentication is done once in
the embedded login view and only the resulting session cookies are used here.
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Iterator

from . import cookies as ck
from . import netsec
from .config import CLIENT_PARAMS, HOME_URL, SETUP_URL
from .i18n import _


class SessionExpired(Exception):
    """The stored session is no longer accepted; the user must log in again."""


class ICloudError(Exception):
    pass


class PcsConsentPending(ICloudError):
    """ADP: the user still has to approve web access on a trusted device."""


@dataclass
class AccountInfo:
    full_name: str
    apple_id: str
    dsid: str
    webservices: dict[str, str] = field(default_factory=dict)


class ICloudClient:
    def __init__(
        self,
        stored_cookies: list[ck.StoredCookie],
        client_id: str | None = None,
        user_agent: str | None = None,
        opener: urllib.request.OpenerDirector | None = None,
    ) -> None:
        self.jar = ck.jar_from(stored_cookies)
        self.client_id = client_id or str(uuid.uuid1()).upper()
        self.user_agent = user_agent or (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/605.1.15 "
            "(KHTML, like Gecko) Version/18.0 Safari/605.1.15"
        )
        # No proxy, TLS 1.2+ with certificate checks, redirects only to Apple.
        self._opener = opener or netsec.build_opener(self.jar)
        self.params: dict[str, str] = dict(CLIENT_PARAMS, clientId=self.client_id)
        self.account: AccountInfo | None = None

    # -- persistence ---------------------------------------------------------

    def export_session(self) -> dict:
        return {
            "version": 1,
            "client_id": self.client_id,
            "cookies": [c.to_dict() for c in ck.dump_jar(self.jar)],
        }

    @classmethod
    def from_session(cls, data: dict, **kw) -> "ICloudClient":
        cookies = [ck.StoredCookie.from_dict(c) for c in data.get("cookies", [])]
        return cls(cookies, client_id=data.get("client_id"), **kw)

    # -- HTTP ----------------------------------------------------------------

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict | None = None,
        body: Any = None,
        content_type: str = "application/json",
        timeout: float = 30,
        length: int | None = None,
    ) -> Any:
        if params:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}{urllib.parse.urlencode(params)}"
        # Session cookies must never go anywhere but Apple over HTTPS, even if
        # a service URL from Apple's answer looked different.
        try:
            netsec.require_apple_https(url)
        except netsec.ForbiddenDestination as e:
            raise ICloudError(e.reason) from None
        data = None
        if length is not None:
            data = body  # streamed in chunks (uploads); length known up front
        elif body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Origin", HOME_URL)
        req.add_header("Referer", HOME_URL + "/")
        req.add_header("User-Agent", self.user_agent)
        req.add_header("Accept", "application/json, text/plain, */*")
        if data is not None:
            req.add_header("Content-Type", content_type)
        if length is not None:
            req.add_header("Content-Length", str(length))
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                raw = resp.read()
        except netsec.ForbiddenDestination as e:
            raise ICloudError(e.reason) from None
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 421, 450):
                raise SessionExpired(f"HTTP {e.code} von {urllib.parse.urlsplit(url).netloc}") from e
            raise ICloudError(f"HTTP {e.code}: {e.reason}") from e
        except urllib.error.URLError as e:
            # e.reason may be an SSLError (bad certificate): shown, never ignored.
            raise ICloudError(_("Netzwerkfehler: {reason}").format(reason=e.reason)) from None
        if not raw:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            raise ICloudError(_("Unerwartete Antwort (kein JSON)")) from e

    # -- account -------------------------------------------------------------

    def validate(self) -> AccountInfo:
        """Check the session and load the account and service map.

        Apple refreshes some cookies here, so call export_session() afterwards
        and store the result again.
        """
        if not any(c.name == "X-APPLE-WEBAUTH-TOKEN" for c in self.jar):
            raise SessionExpired(_("Kein Sitzungs-Cookie vorhanden"))
        data = self._request("POST", f"{SETUP_URL}/validate", body=b"null",
                             params=self.params)
        if not isinstance(data, dict) or "dsInfo" not in data:
            raise SessionExpired(_("Sitzung wurde nicht akzeptiert"))
        self.account = parse_account(data)
        self.params["dsid"] = self.account.dsid
        return self.account

    def service_url(self, name: str) -> str:
        if not self.account or name not in self.account.webservices:
            raise ICloudError(_("Dienst {name!r} ist für dieses Konto nicht verfügbar").format(name=name))
        return self.account.webservices[name]

    def logout(self) -> None:
        """Invalidate this session on Apple's side (best effort)."""
        try:
            self._request(
                "POST",
                f"{SETUP_URL}/logout",
                params=self.params,
                body={"trustBrowser": False, "allBrowsers": False},
                timeout=10,
            )
        except (ICloudError, SessionExpired):
            pass

    # -- Advanced Data Protection (prepared, not needed without ADP) ---------

    def ensure_web_access(self, app_name: str, wait_seconds: int = 60) -> None:
        """With ADP, ask for temporary keys for a service (photos, iclouddrive).

        Without ADP Apple reports isICDRSDisabled == False and nothing happens.
        With ADP this triggers an approval prompt on the user's iPhone/Mac and
        waits for it. Mirrors pyicloud's _request_pcs_for_service.
        """
        state = self._request("POST", f"{SETUP_URL}/requestWebAccessState",
                              params=self.params) or {}
        if not state.get("isICDRSDisabled", False):
            return
        if not state.get("isDeviceConsentedForPCS", True):
            sent = self._request("POST", f"{SETUP_URL}/enableDeviceConsentForPCS",
                                 params=self.params) or {}
            if not sent.get("isDeviceConsentNotificationSent"):
                raise ICloudError(_("Freigabe-Anfrage an das Apple-Gerät fehlgeschlagen"))
        deadline = time.monotonic() + wait_seconds
        attempt = 0
        while time.monotonic() < deadline:
            resp = self._request(
                "POST", f"{SETUP_URL}/requestPCS", params=self.params,
                body={"appName": app_name, "derivedFromUserAction": attempt == 0},
            ) or {}
            if resp.get("status") == "success":
                return
            attempt += 1
            time.sleep(5)
        raise PcsConsentPending(
            _("Bitte den Zugriff auf deinem iPhone oder Mac bestätigen und erneut versuchen")
        )

    # -- Photos --------------------------------------------------------------

    def photo_count(self) -> int:
        # No-op without ADP (one cheap request); asks the iPhone with ADP.
        self.ensure_web_access("photos")
        base = self.service_url("ckdatabasews")
        url = f"{base}/database/1/com.apple.photos.cloud/production/private/internal/records/query/batch"
        params = dict(self.params, remapEnums="true", getCurrentSyncToken="true")
        body = {
            "batch": [{
                "resultsLimit": 1,
                "query": {
                    "recordType": "HyperionIndexCountLookup",
                    "filterBy": {
                        "fieldName": "indexCountID",
                        "comparator": "IN",
                        "fieldValue": {
                            "type": "STRING_LIST",
                            "value": ["CPLAssetByAssetDateWithoutHiddenOrDeleted"],
                        },
                    },
                },
                "zoneWide": True,
                "zoneID": {"zoneName": "PrimarySync"},
            }]
        }
        data = self._request("POST", url, params=params, body=json.dumps(body).encode(),
                             content_type="text/plain")
        return parse_photo_count(data)

    # -- Contacts ------------------------------------------------------------

    def contacts(self, include_phone_numbers: bool = True) -> list[dict]:
        base = self.service_url("contacts") + "/co"
        params = dict(self.params, locale="de_DE", order="last,first",
                      includePhoneNumbers=str(include_phone_numbers).lower(),
                      includePhotos="false")
        start = self._request("GET", f"{base}/startup", params=params) or {}
        try:
            params.update(prefToken=start["prefToken"], syncToken=start["syncToken"],
                          limit="0", offset="0")
        except KeyError as e:
            raise ICloudError(_("Kontakte-Dienst lieferte keine Sync-Tokens")) from e
        data = self._request("GET", f"{base}/contacts", params=params) or {}
        return list(data.get("contacts") or [])

    def contact_count(self) -> int:
        # Only needs the entries, not phone numbers: less data over the wire.
        return len(self.contacts(include_phone_numbers=False))


    # -- iCloud Drive upload ---------------------------------------------------

    def drive_root(self) -> tuple[str, str]:
        """(docwsid, zone) of the top level of iCloud Drive."""
        data = self._request(
            "POST", self.service_url("drivews") + "/retrieveItemDetailsInFolders",
            params=self.params, body=[{"drivewsid": DRIVE_ROOT, "partialData": False}])
        try:
            node = data[0]
            return str(node["docwsid"]), str(node.get("zone") or DRIVE_ZONE)
        except (KeyError, IndexError, TypeError) as e:
            raise ICloudError(_("iCloud Drive antwortet unerwartet")) from e

    def upload_file(self, path: str,
                    progress: Callable[[int, int], None] | None = None) -> str:
        """Upload one local file to the top level of iCloud Drive. Returns its name.

        Same three steps as icloud.com (and pyicloud): ask for an upload slot,
        send the bytes there, then add the file to the folder. ``progress`` is
        called with (bytes sent, total) from this (worker) thread.
        """
        name = os.path.basename(path)
        size = os.path.getsize(path)
        content_type = mimetypes.guess_type(name)[0] or ""
        self.ensure_web_access("iclouddrive")  # no-op without ADP
        docws = self.service_url("docws")
        folder_id, zone = self.drive_root()
        params = dict(self.params, token=self._validate_token())

        slot = self._request(
            "POST", f"{docws}/ws/{zone}/upload/web", params=params, content_type="text/plain",
            body={"filename": name, "type": "FILE", "content_type": content_type, "size": size})
        try:
            document_id, upload_url = slot[0]["document_id"], slot[0]["url"]
        except (KeyError, IndexError, TypeError) as e:
            raise ICloudError(_("iCloud Drive antwortet unerwartet")) from e

        boundary, head, tail = multipart_frame(name, content_type)
        with open(path, "rb") as f:
            answer = self._request(
                "POST", upload_url, body=stream_file(f, head, tail, size, progress),
                length=len(head) + size + len(tail), timeout=120,
                content_type=f"multipart/form-data; boundary={boundary}")
        try:
            info = answer["singleFile"]
            data = {"signature": info["fileChecksum"], "wrapping_key": info["wrappingKey"],
                    "reference_signature": info["referenceChecksum"], "size": info["size"]}
        except (KeyError, TypeError) as e:
            raise ICloudError(_("iCloud Drive antwortet unerwartet")) from e
        if info.get("receipt"):  # missing for empty files
            data["receipt"] = info["receipt"]

        now = int(time.time() * 1000)
        mtime = int(os.path.getmtime(path) * 1000)
        self._request("POST", f"{docws}/ws/{zone}/update/documents", params=params,
                      content_type="text/plain", body={
                          "data": data,
                          "command": "add_file",
                          "create_short_guid": True,
                          "document_id": document_id,
                          "path": {"starting_document_id": folder_id, "path": name},
                          "allow_conflict": True,
                          "file_flags": {"is_writable": True, "is_executable": False,
                                         "is_hidden": False},
                          "mtime": mtime,
                          "btime": now,
                      })
        return name

    def _validate_token(self) -> str:
        for c in self.jar:
            if c.name == "X-APPLE-WEBAUTH-VALIDATE" and c.value:
                match = re.search(r"\bt=([^:]+)", c.value)
                if match:
                    return match.group(1)
        raise SessionExpired(_("Kein Sitzungs-Cookie vorhanden"))


DRIVE_ZONE = "com.apple.CloudDocs"
DRIVE_ROOT = f"FOLDER::{DRIVE_ZONE}::root"
CHUNK = 256 * 1024


def multipart_frame(name: str, content_type: str) -> tuple[str, bytes, bytes]:
    """Boundary, the bytes before the file and the bytes after it (one file field)."""
    boundary = uuid.uuid4().hex
    # Like browsers: only quote, CR and LF are escaped in the file name.
    quoted = name.replace("\r", "%0D").replace("\n", "%0A").replace('"', "%22")
    head = (f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{quoted}"; filename="{quoted}"\r\n'
            f"Content-Type: {content_type or 'application/octet-stream'}\r\n\r\n").encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    return boundary, head, tail


def stream_file(f, head: bytes, tail: bytes, size: int,
                progress: Callable[[int, int], None] | None = None) -> Iterable[bytes]:
    """The multipart body in chunks, so big videos never sit in memory at once."""

    def chunks() -> Iterator[bytes]:
        yield head
        sent = 0
        while True:
            block = f.read(CHUNK)
            if not block:
                break
            sent += len(block)
            if sent > size:
                raise ICloudError(_("Datei hat sich beim Hochladen verändert"))
            yield block
            if progress:
                progress(sent, size)
        if sent != size:
            raise ICloudError(_("Datei hat sich beim Hochladen verändert"))
        yield tail

    return chunks()


def parse_account(data: dict) -> AccountInfo:
    ds = data.get("dsInfo") or {}
    services = {
        name: info["url"]
        for name, info in (data.get("webservices") or {}).items()
        if isinstance(info, dict) and info.get("url")
    }
    name = ds.get("fullName") or " ".join(
        p for p in (ds.get("firstName"), ds.get("lastName")) if p
    )
    return AccountInfo(
        full_name=name or "",
        apple_id=ds.get("appleId") or ds.get("primaryEmail") or "",
        dsid=str(ds.get("dsid", "")),
        webservices=services,
    )


def parse_photo_count(data: Any) -> int:
    try:
        return int(data["batch"][0]["records"][0]["fields"]["itemCount"]["value"])
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise ICloudError(_("Fotoanzahl konnte nicht gelesen werden")) from e
