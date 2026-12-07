#!/usr/bin/python3 -I
# -I: ignore PYTHON* environment variables and the current folder, so nothing
# from outside the package can be loaded into the process that sees the session.
import runpy
import sys

sys.path.insert(0, "@LIBDIR@")
runpy.run_module("icloud_gnome", run_name="__main__", alter_sys=True)
