"""The code on a panel's glass, checked without either side sending it: CPace-X25519-SHA512 (SEC-36).

A draft-irtf-cfrg-cpace-21 exchange, so a listener learns nothing it could test codes against, and whoever answers in
the panel's or the server's place has one guess for each code a person types. X25519, SHA-512 and AES-GCM are the
`cryptography` library's; only the map from the code to a curve point is written here, because no library Home
Assistant ships has it. The shared vectors (tests/fixtures/lan-join-cpace.json) hold it to the panel's own code.
"""  # @req SEC-36

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import json
import secrets
from typing import Any

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

FIELD = 2**255 - 19
CURVE_A = 486662
HASH_BLOCK = 128  # SHA-512's input block, which the draft pads the code to


def _framed(*parts: bytes) -> bytes:
    """Each part after its length as a LEB128 number, so no two lists of parts read the same."""
    out = bytearray()
    for part in parts:
        size = len(part)
        while size > 0x7F:
            out.append(size & 0x7F | 0x80)
            size >>= 7
        out.append(size)
        out += part
    return bytes(out)


def generator(code: bytes, context: bytes, session: bytes) -> bytes:
    """The draft's calculate_generator: the code hashed to a point (Elligator 2), fresh for each exchange.

    Python's integers do not take constant time. The timing is that of one exchange for one typed code, on the
    server's own machine; a guess still needs an exchange of its own.
    """
    pad = bytes(max(0, HASH_BLOCK - len(_framed(b"CPace255")) - len(_framed(code)) - 1))
    digest = hashlib.sha512(_framed(b"CPace255", code, pad, context, session)).digest()[:32]
    number = int.from_bytes(digest, "little") & (2**255 - 1)
    first = -CURVE_A * pow(1 + 2 * number * number, FIELD - 2, FIELD) % FIELD
    on_curve = pow(first * (first * first + CURVE_A * first + 1) % FIELD, (FIELD - 1) // 2, FIELD) in (0, 1)
    return (first if on_curve else (-CURVE_A - first) % FIELD).to_bytes(32, "little")


def multiply(scalar: bytes, point: bytes) -> bytes:
    """X25519; ValueError for a point of low order, which would make the shared value known to anyone."""
    return X25519PrivateKey.from_private_bytes(scalar).exchange(X25519PublicKey.from_public_bytes(point))


def _key(secret: bytes, label: bytes) -> bytes:
    return hmac.digest(secret, label, "sha256")


def shared_secret(session: bytes, shared: bytes, first: tuple[bytes, bytes], second: tuple[bytes, bytes]) -> bytes:
    """The draft's intermediate session key; `first` and `second` are each side's share and its associated data."""
    return hashlib.sha512(_framed(b"CPace255_ISK", session, shared) + _framed(*first) + _framed(*second)).digest()


@dataclass
class Exchange:
    """One typed code's exchange with one panel, this server's side of it."""

    code: str = field(repr=False)
    panel_id: str
    server_id: str
    panel_nonce: str
    nonce: bytes = field(default_factory=lambda: secrets.token_bytes(16))
    scalar: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)
    secret: bytes = field(default=b"", repr=False)
    share: bytes = b""
    session: bytes = b""

    def begin(self) -> str:
        """What opens the exchange on dn/adopt."""
        self.session = bytes.fromhex(self.panel_nonce) + self.nonce
        context = _framed(b"lumilang-pair-2", self.panel_id.encode(), self.server_id.encode())
        self.share = multiply(self.scalar, generator(self.code.encode(), context, self.session))
        return f"2.{self.nonce.hex()}.{self.share.hex()}.{self.server_id}"

    def take(self, panel_share: Any) -> bool:
        """The panel's share: False when it is none, or of low order, and nothing may be sealed for it."""
        try:
            theirs = bytes.fromhex(panel_share) if isinstance(panel_share, str) and len(panel_share) == 64 else b""
            shared = multiply(self.scalar, theirs)
        except ValueError:
            return False
        ours = (self.share, self.server_id.encode())
        self.secret = shared_secret(self.session, shared, ours, (theirs, self.panel_id.encode()))
        return True

    def seal(self, body: dict[str, Any]) -> str:
        """The login only a panel showing this code can open; the zero nonce is right, for the key is used once."""
        text = json.dumps(body, separators=(",", ":")).encode()
        sealed = AESGCM(_key(self.secret, b"login")).encrypt(bytes(12), text, None)
        return f"{hmac.new(_key(self.secret, b'server-tag'), sealed, 'sha256').hexdigest()}.{sealed.hex()}"

    def confirmed(self, tag: Any) -> bool:
        """Whether the panel's last answer proves it opened the login."""
        wanted = hmac.new(_key(self.secret, b"panel"), b"ok", "sha256").hexdigest()
        return isinstance(tag, str) and tag.isascii() and hmac.compare_digest(tag, wanted)

    def pairing_key(self) -> str:
        """What this server proves when the panel finds it again; both sides derive it, neither sends it."""
        return _key(self.secret, b"pairing").hex()
