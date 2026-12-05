import pytest

from shelfspace.tokens import TTL_S, BadToken, Placement, sign, verify

SECRET = b"s" * 32
P = Placement("a1", "cmp-001", "cof-031", 0, 42, "u1", 1_000_000)


def test_round_trip():
    assert verify(sign(P, SECRET), SECRET, P.issued_at + 5) == P


@pytest.mark.parametrize("mutate", [lambda t: t[:-2] + ("A" if t[-2] != "A" else "B") + t[-1], lambda t: "x" + t])
def test_tampered_token_is_refused(mutate):
    with pytest.raises(BadToken):
        verify(mutate(sign(P, SECRET)), SECRET, P.issued_at)


def test_price_cannot_be_changed():
    t = sign(P, SECRET)
    other = sign(Placement("a1", "cmp-001", "cof-031", 0, 1, "u1", P.issued_at), SECRET)
    forged = other.split(".")[0] + "." + t.split(".")[1]
    with pytest.raises(BadToken, match="signature"):
        verify(forged, SECRET, P.issued_at)


def test_other_secret_and_expiry():
    t = sign(P, SECRET)
    with pytest.raises(BadToken):
        verify(t, b"x" * 32, P.issued_at)
    with pytest.raises(BadToken, match="expired"):
        verify(t, SECRET, P.issued_at + TTL_S + 1)
