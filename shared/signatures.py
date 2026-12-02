from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from shared.protocol import canonical, sha256


def public_pem(key):
    return key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def load_public(pem):
    key = serialization.load_pem_public_key(pem)
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("Expected a P-256 publisher key")
    return key


def fingerprint(key):
    return sha256(key.public_bytes(serialization.Encoding.DER,
                                   serialization.PublicFormat.SubjectPublicKeyInfo))


def sign(key, purpose, document):
    return key.sign(canonical({"purpose": purpose, "document": document}), ec.ECDSA(hashes.SHA256()))


def verify(key, purpose, document, signature):
    key.verify(signature, canonical({"purpose": purpose, "document": document}), ec.ECDSA(hashes.SHA256()))
