#!/bin/sh
# Startet den Prototyp mit dem System-Python (braucht PyGObject aus der Distribution).
cd "$(dirname "$0")" && exec python3 -m icloud_gnome "$@"
