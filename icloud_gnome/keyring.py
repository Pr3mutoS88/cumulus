"""Store the iCloud session in the GNOME keyring (libsecret).

Only session cookies and a client id are stored. The Apple ID password is
never seen by the app and therefore never stored.
"""

from __future__ import annotations

import json

import gi

gi.require_version("Secret", "1")
from gi.repository import Secret  # noqa: E402

from .config import APP_ID, APP_NAME  # noqa: E402
from .i18n import _  # noqa: E402

SCHEMA = Secret.Schema.new(
    f"{APP_ID}.Session",
    Secret.SchemaFlags.NONE,
    {"kind": Secret.SchemaAttributeType.STRING},
)
ATTRS = {"kind": "icloud-web-session"}
LABEL = f"iCloud-Sitzung ({APP_NAME})"


def save_session(data: dict) -> None:
    payload = json.dumps(data, separators=(",", ":"))
    ok = Secret.password_store_sync(
        SCHEMA, ATTRS, Secret.COLLECTION_DEFAULT, LABEL, payload, None
    )
    if not ok:
        raise RuntimeError(_("Sitzung konnte nicht im Schlüsselbund gespeichert werden"))


def load_session() -> dict | None:
    payload = Secret.password_lookup_sync(SCHEMA, ATTRS, None)
    if not payload:
        return None
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return None


def clear_session() -> None:
    Secret.password_clear_sync(SCHEMA, ATTRS, None)
