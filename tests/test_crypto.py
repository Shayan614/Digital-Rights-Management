import json
import secrets

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import pytest

from client.crypto_verifier import PackageError, read_package
from publisher.crypto import encrypt_payload
from shared.protocol import aad
from shared.signatures import sign, verify

METADATA = {"game_id": "test", "version": "1.0", "format_version": 1}
SOURCE = b"def main(): pass"


def test_aes_round_trip_and_fresh_key_nonce():
    key, nonce, ciphertext = encrypt_payload(SOURCE, METADATA)
    new_key, new_nonce, _ = encrypt_payload(SOURCE, METADATA)
    assert len(key) == 32 and key != new_key
    assert len(nonce) == 12 and nonce != new_nonce
    assert AESGCM(key).decrypt(nonce, ciphertext, aad(METADATA)) == SOURCE


@pytest.mark.parametrize("fault", ["wrong_key", "ciphertext", "tag", "aad"])
def test_aes_authentication_rejects_changes(fault):
    key, nonce, data = encrypt_payload(SOURCE, METADATA)
    metadata = METADATA
    if fault == "wrong_key":
        key = secrets.token_bytes(32)
    elif fault == "ciphertext":
        data = bytes([data[0] ^ 1]) + data[1:]
    elif fault == "tag":
        data = data[:-1] + bytes([data[-1] ^ 1])
    else:
        metadata = {**metadata, "version": "2.0"}
    with pytest.raises(InvalidTag):
        AESGCM(key).decrypt(nonce, data, aad(metadata))


def test_ecdsa_and_domain_separation():
    key = ec.generate_private_key(ec.SECP256R1())
    signature = sign(key, "manifest", METADATA)
    verify(key.public_key(), "manifest", dict(reversed(list(METADATA.items()))), signature)
    with pytest.raises(InvalidSignature):
        verify(key.public_key(), "grant", METADATA, signature)
    with pytest.raises(InvalidSignature):
        other = ec.generate_private_key(ec.SECP256R1())
        verify(other.public_key(), "manifest", METADATA, signature)


@pytest.mark.parametrize("file", ["manifest.json", "manifest.sig", "game.enc"])
def test_modified_package_is_rejected(scenario, file):
    path = scenario.directory / file
    if file == "manifest.json":
        manifest = json.loads(path.read_bytes())
        manifest["version"] = "999.0"
        path.write_text(json.dumps(manifest))
    else:
        data = path.read_bytes()
        path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    with pytest.raises(PackageError):
        read_package(scenario.directory)
