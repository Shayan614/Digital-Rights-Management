from dataclasses import dataclass
import hmac
from pathlib import Path

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from shared.constants import GRANT_SECONDS, MAX_CLOCK_SKEW
from shared.protocol import Authorization, Manifest, aad, decode, now, sha256
from shared.signatures import fingerprint, load_public, verify


class PackageError(Exception):
    pass


class GrantError(Exception):
    pass


def ignore_check(name, result):
    pass


@dataclass(frozen=True)
class Package:
    manifest: Manifest
    ciphertext: bytes
    public_key: object

    @property
    def digest(self):
        return self.manifest.payload_sha256


def read_package(directory: Path, report=ignore_check):
    try:
        manifest = Manifest.model_validate_json((directory / "manifest.json").read_bytes())
        public_key = load_public((directory / "publisher_public_key.pem").read_bytes())
        verify(public_key, "manifest", manifest.model_dump(), (directory / "manifest.sig").read_bytes())
        if not hmac.compare_digest(fingerprint(public_key), manifest.publisher_id):
            raise ValueError("Publisher identity mismatch")
        decode(manifest.nonce, 12)
    except (OSError, ValueError, InvalidSignature) as exc:
        report("Package signature", "Failed")
        raise PackageError("Manifest or publisher signature is invalid.") from exc
    report("Package signature", "Verified")
    try:
        ciphertext = (directory / "game.enc").read_bytes()
        if not hmac.compare_digest(sha256(ciphertext), manifest.payload_sha256):
            raise ValueError("Ciphertext mismatch")
    except (OSError, ValueError) as exc:
        report("Payload integrity", "Failed")
        raise PackageError("Encrypted payload is missing or differs from the signed digest.") from exc
    report("Payload integrity", "Verified")
    report("Encryption", manifest.encryption)
    report("Signature algorithm", "ECDSA P-256 / SHA-256")
    return Package(manifest, ciphertext, public_key)


def verify_grant(package, response, challenge, report=ignore_check, clock=now):
    try:
        auth = Authorization.model_validate(response)
        grant = auth.grant
        import base64
        verify(package.public_key, "grant", grant.model_dump(),
               base64.b64decode(auth.signature, validate=True))
    except (ValueError, InvalidSignature) as exc:
        report("Grant verification", "Signature or format failed")
        raise GrantError("Authorization signature or format is invalid.") from exc
    if not hmac.compare_digest(grant.challenge, challenge):
        report("Challenge validation", "Failed")
        report("Grant verification", "Challenge mismatch")
        raise GrantError("Authorization belongs to a different challenge.")
    report("Challenge validation", "Verified")
    try:
        checked_at = clock()
        if grant.game_id != package.manifest.game_id or grant.package_digest != package.digest:
            raise ValueError("Authorization belongs to a different package.")
        if not (
            grant.issued_at <= checked_at + MAX_CLOCK_SKEW
            and checked_at < grant.expires_at
            and 0 < grant.expires_at - grant.issued_at <= GRANT_SECONDS
        ):
            raise ValueError("Authorization has expired or has invalid timing.")
        try:
            key = decode(auth.content_key, 32)
        except ValueError:
            raise ValueError("Authorization key encoding is invalid.") from None
        if not hmac.compare_digest(sha256(key), grant.key_sha256):
            raise ValueError("Authorization key binding is invalid.")
    except ValueError as exc:
        report("Grant verification", "Failed")
        raise GrantError(str(exc)) from exc
    report("Grant verification", "Signature, package, expiry and key binding verified")
    report("Key size", f"{len(key) * 8} bits")
    return key


def decrypt_payload(package, key, report=ignore_check):
    try:
        if len(key) != 32:
            raise ValueError("Expected a 256-bit key")
        metadata = package.manifest.model_dump()
        plaintext = AESGCM(key).decrypt(decode(metadata["nonce"], 12), package.ciphertext, aad(metadata))
    except (InvalidTag, ValueError) as exc:
        report("GCM tag", "Failed")
        raise PackageError("Payload authentication failed.") from exc
    report("GCM tag", "Verified")
    report("Decrypted in memory", "Yes")
    return plaintext
