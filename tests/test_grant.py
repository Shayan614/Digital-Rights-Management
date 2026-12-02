import secrets

import pytest

from client.crypto_verifier import GrantError, read_package, verify_grant
from shared.protocol import encode
from shared.signatures import sign


def service_grant(scenario):
    request = scenario.activation(scenario.license()["code"])
    scenario.release()
    response = scenario.player.post("/api/activate", json=request)
    assert response.is_success
    return read_package(scenario.directory), request["challenge"], response.json()


def test_grant_valid(scenario):
    package, challenge, reply = service_grant(scenario)
    key = verify_grant(package, reply, challenge, clock=scenario.clock)
    assert len(key) == 32
    assert reply["grant"]["grant_id"]


@pytest.mark.parametrize("case", ["stale_challenge", "expired", "future", "modified", "wrong_game",
                                  "wrong_package", "wrong_key"])
def test_grant_rejects_faults(scenario, case):
    package, challenge, reply = service_grant(scenario)
    if case == "stale_challenge":
        challenge = secrets.token_hex(32)
    elif case == "expired":
        scenario.clock.time = reply["grant"]["expires_at"]
    elif case == "future":
        scenario.clock.time -= 10
    elif case == "modified":
        reply["grant"]["grant_id"] = secrets.token_hex(16)
    elif case in {"wrong_game", "wrong_package"}:
        field, value = ("game_id", "different-game") if case == "wrong_game" else ("package_digest", "1" * 64)
        reply["grant"][field] = value
        reply["signature"] = encode(sign(scenario.app.state.signer, "grant", reply["grant"]))
    else:
        reply["content_key"] = encode(secrets.token_bytes(32))
    with pytest.raises(GrantError):
        verify_grant(package, reply, challenge, clock=scenario.clock)
