import os

from bot.main import Character, build_link_view, link_message, web_url


def test_command_registered():
    g = Character()
    assert g.name == "character"
    assert [c.name for c in g.commands] == ["new"]


def test_link_points_at_landing_page(monkeypatch):
    monkeypatch.setenv("WEB_BASE_URL", "https://chargen.example.com/")
    assert web_url() == "https://chargen.example.com"
    url = web_url() + "/"
    assert url in link_message(url)
    btn = build_link_view(url).children[0]
    assert btn.url == url and btn.style.name == "link"
