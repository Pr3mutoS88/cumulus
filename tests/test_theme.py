"""Light or dark tray icon."""

import pytest

pytest.importorskip("gi")

from icloud_gnome import theme  # noqa: E402

CINNAMON = ["x-cinnamon"]


@pytest.mark.parametrize("name, dark", [
    ("Mint-Y-Dark-Aqua", True),   # Linux Mint default: dark panel
    ("Mint-Y-Aqua", False),
    ("Mint-Y", False),
    ("Mint-L-Dark", True),
    ("cinnamon", True),
    ("Adwaita-light", False),
])
def test_cinnamon(name, dark):
    assert theme.decide(CINNAMON, name, None, None) is dark


def test_cinnamon_theme_wins_over_color_scheme():
    assert theme.decide(CINNAMON, "Mint-Y-Dark-Aqua", 2, "Mint-Y") is True


def test_gnome_top_bar_is_dark():
    assert theme.decide(["ubuntu", "gnome"], None, 2, "Yaru") is True


def test_others_follow_color_scheme_then_gtk_theme():
    assert theme.decide(["kde"], None, 2, None) is False
    assert theme.decide(["kde"], None, 1, None) is True
    assert theme.decide(["xfce"], None, 0, "Greybird") is False
    assert theme.decide(["xfce"], None, None, "Greybird-dark") is True
    assert theme.decide([], None, None, None) is True


def test_desktop_names():
    assert theme.desktop_names({"XDG_CURRENT_DESKTOP": "X-Cinnamon"}) == ["x-cinnamon"]
    assert theme.desktop_names({"XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}) == ["ubuntu", "gnome"]
    assert theme.desktop_names({}) == []
