from dataclasses import dataclass
from io import BytesIO
import hmac
from pathlib import Path
from zipfile import BadZipFile, ZIP_STORED, ZipFile

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from shared.archives import MAX_PAYLOAD
from shared.constants import BOOTSTRAP_NAME, BOOTSTRAP_SHA256, BOOTSTRAP_SIZE
from shared.constants import GRANT_SECONDS, MAX_CLOCK_SKEW, SIGNATURE
from shared.protocol import Authorization, Manifest, PACKAGE_MANIFEST, UniversalManifest, aad, decode, now, sha256
from shared.signatures import fingerprint, load_public, verify


class PackageError(Exception):
    pass


class GrantError(Exception):
    pass


def ignore_check(name, result):
    pass


@dataclass(frozen=True)
class Package:
    manifest: Manifest | UniversalManifest
    ciphertext: bytes
    public_key: object

    @property
    def digest(self):
        return self.manifest.payload_sha256


PUBLIC_FILES = {"game.enc": MAX_PAYLOAD + 16, "manifest.json": 4096,
                "manifest.sig": 128, "publisher_public_key.pem": 1024}
MAX_PACKAGE_DOWNLOAD = sum(PUBLIC_FILES.values()) + BOOTSTRAP_SIZE + 4096


def read_limited(stream, limit):
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The package exceeds its size limit.")
    return data


def read_portal_files(path):
    with path.open("rb") as stream:
        data = read_limited(stream, MAX_PACKAGE_DOWNLOAD)
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        names = {item.orig_filename for item in entries}
        required = set(PUBLIC_FILES)
        if len(entries) != len(names) or names not in (required, required | {BOOTSTRAP_NAME}):
            raise ValueError("Unexpected files in the downloaded package.")
        files = {}
        for item in entries:
            name = item.orig_filename
            limit = BOOTSTRAP_SIZE if name == BOOTSTRAP_NAME else PUBLIC_FILES[name]
            if item.compress_type != ZIP_STORED or item.file_size > limit:
                raise ValueError("Unexpected download ZIP format.")
            with archive.open(item) as stream:
                content = read_limited(stream, limit)
            if name == BOOTSTRAP_NAME and sha256(content) != BOOTSTRAP_SHA256:
                raise ValueError("Unrecognized Game Locked executable.")
            files[name] = content
        return files


def read_package(path: Path, report=ignore_check, trusted_publisher=None):
    try:
        files = read_portal_files(path) if path.is_file() else None
    except (OSError, ValueError, BadZipFile, RuntimeError, NotImplementedError) as exc:
        report("Package signature", "Failed")
        raise PackageError("The download ZIP is not a SecurePlay package.") from exc

    def read(name):
        if files is not None:
            return files[name]
        with (path / name).open("rb") as stream:
            return read_limited(stream, PUBLIC_FILES[name])

    return verify_package(read, report, trusted_publisher)


def verify_package(read, report=ignore_check, trusted_publisher=None):
    try:
        manifest = PACKAGE_MANIFEST.validate_json(read("manifest.json"))
        public_key = load_public(read("publisher_public_key.pem"))
        verify(public_key, "manifest", manifest.model_dump(), read("manifest.sig"))
        if not hmac.compare_digest(fingerprint(public_key), manifest.publisher_id):
            raise ValueError("Publisher identity mismatch")
        if trusted_publisher is not None:
            with trusted_publisher.open("rb") as stream:
                trusted_key = load_public(read_limited(stream, PUBLIC_FILES["publisher_public_key.pem"]))
            if not hmac.compare_digest(fingerprint(trusted_key), manifest.publisher_id):
                raise ValueError("Unexpected signing identity")
        decode(manifest.nonce, 12)
    except (OSError, ValueError, InvalidSignature) as exc:
        report("Package signature", "Failed")
        raise PackageError("Manifest or publisher signature is invalid.") from exc
    report("Package signature", "Verified")
    try:
        ciphertext = read("game.enc")
        if not hmac.compare_digest(sha256(ciphertext), manifest.payload_sha256):
            raise ValueError("Ciphertext mismatch")
    except (OSError, ValueError) as exc:
        report("Payload integrity", "Failed")
        raise PackageError("Encrypted payload is missing or differs from the signed digest.") from exc
    report("Payload integrity", "Verified")
    report("Encryption", manifest.encryption)
    report("Signature algorithm", SIGNATURE)
    report("Package type", "Portable ZIP" if getattr(manifest, "package_type", "python") == "zip"
           else "Standalone Python")
    report("Game identity", f"{manifest.game_id} / v{manifest.version}")
    report("Publisher key storage", "RSA-3072 OAEP / SHA-256 (server-side policy, unverified)")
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
