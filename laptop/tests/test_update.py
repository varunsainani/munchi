"""An update may only ever be the real one, newer than what is there, and only when the user says so."""

import base64
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from munchi import config, update
from munchi.update import NoUpdate

KEY = Ed25519PrivateKey.generate()
SETUP = b"MZ" + bytes(range(256)) * 3000


def facts(number="0.1.12", setup=SETUP, key=KEY, **changed):
    size, print_ = len(setup), hashlib.sha256(setup).hexdigest()
    made = {"version": number, "size": size, "sha256": print_, "signature": base64.b64encode(key.sign(update.signed_words(number, size, print_))).decode()}
    return {**made, **changed}


@pytest.fixture
def website(monkeypatch, tmp_path):
    monkeypatch.setattr(update, "SIGNED_BY", base64.b64encode(KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode())
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(update, "version", lambda: "0.1.10")
    files = {"/version.json": json.dumps(facts()).encode(), "/download/Munchi-Setup.exe": SETUP}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = files.get(self.path)
            self.send_response(200 if body is not None else 404)
            self.end_headers()
            self.wfile.write(body or b"")

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.files, server.at = files, f"http://127.0.0.1:{server.server_port}"
    yield server
    server.shutdown()


def test_finds_and_fetches_the_new_version(website):
    found, parts = update.look(website.at), []
    assert found.version == "0.1.12"
    setup = update.fetch(found, parts.append, website.at)
    assert setup.name == "Munchi-Setup-0.1.12.exe" and setup.read_bytes() == SETUP and parts[-1] == 1.0


@pytest.mark.parametrize("number", ["0.1.10", "0.1.9", "0.0.99", "latest", "1", ""])
def test_the_same_or_an_older_version_is_no_update(website, number):
    assert update.read(facts(number), "0.1.10") is None


@pytest.mark.parametrize("wrong", [
    {"version": "9.9.9"}, {"sha256": "0" * 64}, {"size": 5}, {"signature": "AAAA"}, {"signature": "not base64!"}, {"signature": None},
])
def test_changed_words_are_refused(website, wrong):
    with pytest.raises(NoUpdate, match="isn't signed"):
        update.read(facts(**wrong), "0.1.10")


@pytest.mark.parametrize("answer", [[], {}, "hello", None, {"version": "0.1.12"}, facts(key=Ed25519PrivateKey.generate())])
def test_words_from_somebody_else_are_refused(website, answer):
    with pytest.raises(NoUpdate, match="isn't signed"):
        update.read(answer, "0.1.10")


@pytest.mark.parametrize("file", [SETUP[:-1], SETUP + b"x", b"x" + SETUP[1:], b""])
def test_another_file_is_thrown_away(website, file):
    website.files["/download/Munchi-Setup.exe"] = file
    with pytest.raises(NoUpdate, match="isn't the real one"):
        update.fetch(update.look(website.at), site=website.at)
    assert list(update.folder().iterdir()) == []


def test_no_internet_leaves_nothing_behind(website):
    found = update.look(website.at)
    del website.files["/download/Munchi-Setup.exe"], website.files["/version.json"]
    with pytest.raises(NoUpdate, match="could not be fetched"):
        update.fetch(found, site=website.at)
    with pytest.raises(NoUpdate, match="couldn't reach"):
        update.look(website.at)
    assert list(update.folder().iterdir()) == []


def test_an_old_installer_is_cleared_away(website):
    (update.folder() / "Munchi-Setup-0.1.11.exe").write_bytes(b"old")
    update.tidy()
    assert list(update.folder().iterdir()) == []


def test_only_the_installed_program_updates_itself(monkeypatch):
    assert not update.possible()
    monkeypatch.setattr(update.sys, "platform", "win32")
    monkeypatch.setattr(update.sys, "frozen", True, raising=False)
    monkeypatch.setattr(update, "version", lambda: "0.1.0")  # built by hand, so nobody knows how old it is
    assert not update.possible()
    monkeypatch.setattr(update, "version", lambda: "0.1.11")
    assert update.possible()
