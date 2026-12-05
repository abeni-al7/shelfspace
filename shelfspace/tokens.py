"""Signed click tokens.

The auction decides the price. The token carries that price to the click, signed with HMAC-SHA256, so a
client cannot change the price, the campaign or the auction, and an old token stops working.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass

TTL_S = 30 * 60


class BadToken(Exception):
    pass


@dataclass(frozen=True)
class Placement:
    auction_id: str
    campaign_id: str
    product_id: str
    slot: int
    price_cents: int
    user_key: str
    issued_at: int  # unix seconds


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign(p: Placement, secret: bytes) -> str:
    body = json.dumps(
        [p.auction_id, p.campaign_id, p.product_id, p.slot, p.price_cents, p.user_key, p.issued_at],
        separators=(",", ":"),
    ).encode()
    mac = hmac.new(secret, body, hashlib.sha256).digest()
    return f"{_b64(body)}.{_b64(mac)}"


def verify(token: str, secret: bytes, now: int) -> Placement:
    try:
        body_s, mac_s = token.split(".", 1)
        body, mac = _unb64(body_s), _unb64(mac_s)
    except (ValueError, TypeError) as e:
        raise BadToken("malformed") from e
    if not hmac.compare_digest(mac, hmac.new(secret, body, hashlib.sha256).digest()):
        raise BadToken("bad signature")
    try:
        a, c, prod, slot, price, user, at = json.loads(body)
        p = Placement(str(a), str(c), str(prod), int(slot), int(price), str(user), int(at))
    except (ValueError, TypeError) as e:
        raise BadToken("malformed") from e
    if now - p.issued_at > TTL_S:
        raise BadToken("expired")
    if p.issued_at - now > 60:
        raise BadToken("issued in the future")
    return p
