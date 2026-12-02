import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from shared.protocol import aad


def encrypt_payload(source, metadata):
    key = AESGCM.generate_key(bit_length=256)
    nonce = secrets.token_bytes(12)
    return key, nonce, AESGCM(key).encrypt(nonce, source, aad(metadata))
