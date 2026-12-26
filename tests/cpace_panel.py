"""The panel's side of the code exchange (SEC-36), written out from the draft and not taken from pairing.py: the tests
hold the wire format, and the two sides meet only in the shared vectors and here."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

Q, A = 2**255 - 19, 486662


def lv(*parts: bytes) -> bytes:
    out = b""
    for part in parts:
        size, head = len(part), b""
        while True:
            head += bytes([size & 0x7F | (0x80 if size > 0x7F else 0)])
            size >>= 7
            if not size:
                break
        out += head + part
    return out


def mac(key: bytes | str, message: bytes | str) -> str:
    key, message = (part.encode() if isinstance(part, str) else part for part in (key, message))
    return hmac.new(key, message, "sha256").hexdigest()


def label(secret: bytes, name: bytes) -> bytes:
    return hmac.digest(secret, name, "sha256")


def generator(code: str, panel_id: str, server_id: str, session: bytes) -> bytes:
    prs, context = code.encode(), lv(b"lumilang-pair-2", panel_id.encode(), server_id.encode())
    pad = bytes(max(0, 128 - len(lv(prs)) - 9 - 1))
    digest = hashlib.sha512(lv(b"CPace255", prs, pad, context, session)).digest()[:32]
    r = int.from_bytes(digest, "little") & (2**255 - 1)
    v = -A * pow(1 + 2 * r * r, Q - 2, Q) % Q
    square = pow(v * (v * v + A * v + 1) % Q, (Q - 1) // 2, Q) in (0, 1)
    return (v if square else (-A - v) % Q).to_bytes(32, "little")


def times(scalar: bytes, point: bytes) -> bytes:
    return X25519PrivateKey.from_private_bytes(scalar).exchange(X25519PublicKey.from_public_bytes(point))


class PanelExchange:
    """One begin answered with the code on the glass."""

    def __init__(self, code: str, panel_id: str, nonce: str, begin: str) -> None:
        version, theirs, share, self.server = begin.split(".", 3)
        assert version == "2" and len(theirs) == 32 and len(share) == 64
        session = bytes.fromhex(nonce) + bytes.fromhex(theirs)
        scalar = secrets.token_bytes(32)
        self.share = times(scalar, generator(code, panel_id, self.server, session))
        shared = times(scalar, bytes.fromhex(share))
        first = lv(bytes.fromhex(share), self.server.encode())
        second = lv(self.share, panel_id.encode())
        self.secret = hashlib.sha512(lv(b"CPace255_ISK", session, shared) + first + second).digest()

    def open(self, sent: str) -> dict[str, Any] | None:
        """The login, or None when the code typed was not this one."""
        tag, sealed = sent.split(".")
        if not hmac.compare_digest(tag, mac(label(self.secret, b"server-tag"), bytes.fromhex(sealed))):
            return None
        try:
            return json.loads(AESGCM(label(self.secret, b"login")).decrypt(bytes(12), bytes.fromhex(sealed), None))
        except InvalidTag:
            return None

    def confirm(self) -> str:
        return mac(label(self.secret, b"panel"), b"ok")

    def pairing_key(self) -> str:
        return label(self.secret, b"pairing").hex()
