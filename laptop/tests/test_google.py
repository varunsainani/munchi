"""A key of one's own, or an invite code. The code goes only to the server, the key only to Google."""

import json

import httpx
import pytest

from munchi import config, google, invites
from munchi.brain import Brain
from munchi.config import Settings
from munchi.live import LiveEar
from munchi.online_ears import OnlineEars

RELAY, CODE = "wss://relay.example", "MUNCHI-7K2P-M9QX"
OWN = {"GEMINI_API_KEY": "own-key", "RELAY_URL": RELAY}
GUEST = {"INVITE_CODE": CODE, "RELAY_URL": RELAY}


@pytest.mark.parametrize("values,ready,invited", [
    (OWN, True, False), (GUEST, True, True), ({**OWN, **GUEST}, True, False), ({"INVITE_CODE": CODE}, False, False), ({"INVITE_CODE": "hello", "RELAY_URL": RELAY}, False, False), ({}, False, False),
])
def test_who_may_ask(values, ready, invited):
    settings = Settings(values, [])
    assert (google.ready(settings), google.invited(settings)) == (ready, invited)


@pytest.mark.parametrize("typed,code", [
    ("MUNCHI-7K2P-M9QX", CODE), (" munchi 7k2p m9qx ", CODE), ("7K2PM9QX", CODE), ("munchi-7k2pm9qx", CODE), ("AIzaSyExample-of-a-key", ""), ("MUNCHI-7K2P", ""), ("", ""),
])
def test_a_code_may_be_typed_loosely(typed, code):
    assert google.tidy_code(typed) == code


@pytest.mark.parametrize("values,host,header,secret", [(OWN, "generativelanguage.googleapis.com", "x-goog-api-key", "own-key"), (GUEST, "relay.example", "authorization", f"Bearer {CODE}")])
async def test_questions_go_the_right_way(values, host, header, secret):
    asked = []

    def answer(request):
        asked.append(request)
        return httpx.Response(200, json={"steps": [{"type": "function_call", "name": "answer", "arguments": {"words": "hello"}}]})

    brain = Brain(Settings({**values, "GEMINI_MODELS": "gemini-3.1-flash-lite"}, []))
    brain.client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    await brain.think("say hello", None, "")
    ears = OnlineEars(Settings(values, []), [])
    ears.client = brain.client
    import numpy as np

    await ears.hear(np.zeros(1600, np.float32))
    assert len(asked) == 2 and brain.ready and ears.wanted
    for request in asked:
        assert request.url.host == host and request.headers[header] == secret
        other = "authorization" if header == "x-goog-api-key" else "x-goog-api-key"
        assert other not in request.headers, "the other secret has no business there"


@pytest.mark.parametrize("values,address", [(OWN, google.LIVE), (GUEST, "wss://relay.example/ai/live")])
def test_live_voice_goes_the_right_way(values, address):
    settings = Settings(values, [])
    assert google.live_address(settings) == address and LiveEar(settings, [], None, print, print).wanted


@pytest.mark.parametrize("status,problem", [(200, ""), (401, "isn't valid"), (500, "code 500")])
def test_a_code_is_checked_with_the_server(monkeypatch, status, problem):
    monkeypatch.setattr(httpx, "get", lambda url, headers, timeout: httpx.Response(status, json={"name": "Zohaib"}) if (url, headers["Authorization"]) == ("https://relay.example/ai/check", f"Bearer {CODE}") else None)
    said, name = google.code_problem(Settings(GUEST, []), CODE)
    assert problem in said and bool(said) is bool(problem) and name == ("" if problem else "Zohaib")


@pytest.fixture
def office(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(invites, "to_server", lambda now: sent.append(dict(now)))
    monkeypatch.setattr(invites, "spread", lambda code, works: True)
    return sent


def test_making_and_taking_back_codes(office, capsys):
    invites.invite(["Zohaib", "Khan"])
    code = next(w for w in capsys.readouterr().out.split() if google.CODE.fullmatch(w))
    assert office[-1] == {invites.fingerprint(code): "Zohaib Khan"} == invites.known()
    assert code not in json.dumps(office) and code not in (config.CONFIG_DIR / "invites.json").read_text(), "only its fingerprint is kept"
    invites.invite(["Sara"])
    with pytest.raises(SystemExit, match="already has a code"):
        invites.invite(["sara"])
    invites.invite(["list"])
    assert "Zohaib Khan" in capsys.readouterr().out
    invites.invite(["remove", "zohaib", "khan"])
    assert list(office[-1].values()) == ["Sara"]


def test_a_code_the_server_did_not_take_is_not_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)

    def refuses(_):
        raise SystemExit("no")

    monkeypatch.setattr(invites, "to_server", refuses)
    with pytest.raises(SystemExit):
        invites.invite(["Zohaib"])
    assert invites.known() == {}


def test_codes_have_no_letters_that_look_alike():
    codes = {invites.new_code() for _ in range(300)}
    assert len(codes) == 300 and all(google.CODE.fullmatch(c) and not set(c.removeprefix("MUNCHI")) & set("01OIL") for c in codes)


def test_waits_until_the_code_works_everywhere(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config, "load", lambda: Settings(GUEST, []))
    monkeypatch.setattr(invites.time, "sleep", lambda _: None)
    answers = iter(["no", "", "no", *[""] * 20])
    asked = []
    monkeypatch.setattr(google, "code_problem", lambda settings, code: (asked.append(code) or next(answers), ""))
    assert invites.spread(CODE, works=True) and len(asked) == 3 + 8
