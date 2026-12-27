"""End to end encryption between the phone and the laptop.

The relay only ever sees the room name and sealed bytes. Both sides hold the same
32 byte pairing key, taken from the QR code.

Frames on the wire:
    hello   0x01 | role (P or L) | 16 byte nonce | 16 byte proof
    sealed  0x02 | 8 byte counter | AES-256-GCM ciphertext

A fresh pair of keys is made for every connection, and counters must always go up,
so a recorded command can never be played back later.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

HELLO, SEALED = 0x01, 0x02
PHONE, LAPTOP = b"P", b"L"
KIND_JSON, KIND_AUDIO = b"J", b"A"


class BadFrame(Exception):
    """The frame is damaged, replayed, or from someone without the pairing key."""


def room_for(key: bytes) -> str:
    return hashlib.sha256(b"munchi-room-v1" + key).hexdigest()[:32]


def make_hello(key: bytes, role: bytes, nonce: bytes | None = None) -> tuple[bytes, bytes]:
    nonce = nonce or secrets.token_bytes(16)
    proof = hmac.new(key, b"munchi-hello-v1" + role + nonce, hashlib.sha256).digest()[:16]
    return bytes([HELLO]) + role + nonce + proof, nonce


def read_hello(key: bytes, frame: bytes, role: bytes) -> bytes:
    if len(frame) != 34 or frame[0] != HELLO or frame[1:2] != role:
        raise BadFrame("not a hello")
    nonce, proof = frame[2:18], frame[18:]
    wanted = hmac.new(key, b"munchi-hello-v1" + role + nonce, hashlib.sha256).digest()[:16]
    if not hmac.compare_digest(proof, wanted):
        raise BadFrame("wrong pairing key")
    return nonce


class Session:
    """Seals and opens frames for one connection."""

    def __init__(self, key: bytes, phone_nonce: bytes, laptop_nonce: bytes, role: bytes):
        keys = HKDF(SHA256(), 64, salt=phone_nonce + laptop_nonce, info=b"munchi-v1").derive(key)
        to_laptop, to_phone = AESGCM(keys[:32]), AESGCM(keys[32:])
        self._out, self._in = (to_laptop, to_phone) if role == PHONE else (to_phone, to_laptop)
        self._sent = 0
        self._seen = 0

    def seal(self, kind: bytes, body: bytes) -> bytes:
        self._sent += 1
        head = struct.pack(">BQ", SEALED, self._sent)
        return head + self._out.encrypt(b"\0\0\0\0" + head[1:], kind + body, head)

    def seal_json(self, message: dict) -> bytes:
        return self.seal(KIND_JSON, json.dumps(message, ensure_ascii=False).encode())

    def open(self, frame: bytes) -> tuple[bytes, bytes]:
        if len(frame) < 26 or frame[0] != SEALED:
            raise BadFrame("not a sealed frame")
        head = frame[:9]
        counter = struct.unpack(">Q", head[1:])[0]
        if counter <= self._seen:
            raise BadFrame("replayed frame")
        try:
            plain = self._in.decrypt(b"\0\0\0\0" + head[1:], frame[9:], head)
        except InvalidTag as error:
            raise BadFrame("cannot open frame") from error
        self._seen = counter
        return plain[:1], plain[1:]
