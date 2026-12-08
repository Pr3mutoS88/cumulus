"""Every text shown to the user has an English translation."""

import ast
import pathlib

from icloud_gnome import i18n

PKG = pathlib.Path(__file__).resolve().parent.parent / "icloud_gnome"


def ui_texts():
    for path in PKG.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "_"):
                arg = node.args[0]
                assert isinstance(arg, ast.Constant), f"{path.name}: _() needs a plain string"
                yield path.name, arg.value


def test_every_text_is_translated():
    texts = list(ui_texts())
    assert len(texts) > 30
    missing = [(f, t) for f, t in texts if t not in i18n.EN]
    assert not missing


def test_placeholders_match():
    import string
    fields = lambda s: sorted(f for _, f, _, _ in string.Formatter().parse(s) if f)  # noqa: E731
    for de, en in i18n.EN.items():
        assert fields(de) == fields(en), de


def test_system_language():
    lang = i18n.system_language
    assert lang({"LANG": "de_DE.UTF-8"}) == "de"
    assert lang({"LANG": "en_US.UTF-8"}) == "en"
    assert lang({"LANGUAGE": "de_AT:en", "LANG": "en_US.UTF-8"}) == "de"
    assert lang({"LC_ALL": "C.UTF-8", "LANG": "de_DE.UTF-8"}) == "de"
    assert lang({}) == "en"


def test_switch():
    try:
        i18n.use_english(True)
        assert i18n._("Abmelden") == "Sign out"
        assert i18n._("Fehler: {error}").format(error="x") == "Error: x"
        i18n.use_english(False)
        assert i18n._("Abmelden") == "Abmelden"
    finally:
        i18n.use_english(False)
