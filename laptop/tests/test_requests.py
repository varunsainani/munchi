"""People who asked for a code on the website: reading the list, making the code, forgetting them."""

import asyncio
import json

import httpx
import pytest

from munchi import config, invites
from munchi.config import Settings

OWNER = {"RELAY_URL": "wss://relay.example", "OWNER_KEY": "only-mine"}
SARA = {"id": 1, "at": 1767225600000, "name": "Sara", "contact": "sara@example.com", "plan": "Basic"}
ALI = {"id": 2, "at": 1767229200000, "name": "Ali Khan", "contact": "+92 300 0000000", "plan": "Plus"}


@pytest.fixture
def desk(monkeypatch, tmp_path):
    """A server that keeps the list, and only opens it with the right key."""
    people, calls = [dict(SARA), dict(ALI)], []

    def answer(method, url, headers, timeout):
        calls.append((method, url))
        request = httpx.Request(method, url)
        if headers["Authorization"] != "Bearer only-mine":
            return httpx.Response(401, request=request)
        if method == "DELETE":
            people[:] = [p for p in people if p["id"] != int(url.rsplit("/", 1)[1])]
            return httpx.Response(200, json={}, request=request)
        return httpx.Response(200, json=people, request=request)

    monkeypatch.setattr(httpx, "get", lambda url, **k: answer("GET", url, **k))
    monkeypatch.setattr(httpx, "delete", lambda url, **k: answer("DELETE", url, **k))
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config, "load", lambda: Settings(OWNER, []))
    monkeypatch.setattr(invites, "to_server", lambda now: None)
    monkeypatch.setattr(invites, "spread", lambda code, works: True)
    return people, calls


def test_the_list_shows_who_what_and_where_to_answer(desk, capsys):
    invites.invite(["asked"])
    said = capsys.readouterr().out
    assert all(word in said for word in ("Sara", "Basic", "sara@example.com", "Ali Khan", "Plus", "+92 300 0000000"))
    assert desk[1] == [("GET", "https://relay.example/codes/asked")]


def test_making_the_code_says_where_to_send_it_and_keeps_them_until_done(desk, capsys):
    invites.invite(["ali", "khan"])
    said = capsys.readouterr().out
    assert "MUNCHI-" in said and "+92 300 0000000" in said and "sara@" not in said and len(desk[0]) == 2
    invites.invite(["done", "Ali", "Khan"])
    assert [p["name"] for p in desk[0]] == ["Sara"]
    with pytest.raises(SystemExit, match="is waiting"):
        invites.invite(["done", "Ali", "Khan"])


def test_a_code_is_still_made_when_the_list_cannot_be_read(desk, capsys, monkeypatch):
    def broken(*_, **__):
        raise httpx.ConnectError("no network")

    monkeypatch.setattr(httpx, "get", broken)
    invites.invite(["Nadia"])
    assert "MUNCHI-" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="couldn't read"):
        invites.invite(["asked"])


def test_friends_computers_never_ask_for_the_list(desk, monkeypatch):
    monkeypatch.setattr(config, "load", lambda: Settings({"RELAY_URL": "wss://relay.example", "INVITE_CODE": "MUNCHI-7K2P-M9QX"}, []))
    with pytest.raises(SystemExit, match="Only the computer"):
        invites.invite(["asked"])
    asyncio.run(asyncio.wait_for(invites.watch(config.load()), 1))
    invites.invite(["Nadia"])
    assert desk[1] == []


def test_the_owner_hears_of_each_new_person_once(desk, monkeypatch):
    shown = []
    monkeypatch.setattr(invites.shutil, "which", lambda _: "/usr/bin/notify-send")
    monkeypatch.setattr(invites.subprocess, "run", lambda words, **_: shown.append(words))

    async def work():
        task = asyncio.create_task(invites.watch(Settings(OWNER, []), every=0.02))
        await asyncio.sleep(0.15)
        desk[0].append({**SARA, "id": 3, "name": "--help"})
        await asyncio.sleep(0.15)
        task.cancel()

    asyncio.run(work())
    assert [w[3] for w in shown] == ["Sara, Ali Khan asked for a Munchi code", "--help asked for a Munchi code"]
    assert all(w[2] == "--" for w in shown) and "sara@example.com" not in json.dumps(shown), "a name is never read as an option, and the address stays off the screen"
