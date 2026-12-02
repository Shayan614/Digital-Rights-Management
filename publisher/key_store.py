"""Wrap publisher content keys with RSA-3072 OAEP and bind them to their payload."""
import argparse
import getpass
import os
from pathlib import Path
import re
import sys
import tempfile

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from publisher.generate_keys import protect_directory, write_secret

RSA_FILENAME = "publisher-wrapping.key"
WRAPPED_SIZE = 384
REFERENCE = re.compile(r"[0-9a-f]{64}\.key")


def oaep(label=None):
    return padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(),
                        label=label)


def wrap_key(public_key, content_key, label=None):
    if public_key.key_size != 3072 or len(content_key) != 32:
        raise ValueError("Expected RSA-3072 and a 32-byte content key.")
    return public_key.encrypt(content_key, oaep(label))


def unwrap_key(private_key, wrapped, label=None):
    if private_key.key_size != 3072 or len(wrapped) != WRAPPED_SIZE:
        raise ValueError("Expected an RSA-3072 wrapped content key.")
    result = private_key.decrypt(wrapped, oaep(label))
    if len(result) != 32:
        raise ValueError("Invalid content key size.")
    return result


def passphrase_from_terminal():
    supplied = os.environ.get("SECUREPLAY_RSA_PASSPHRASE")
    if supplied is None:
        if not sys.stdin.isatty():
            raise ValueError("Supply SECUREPLAY_RSA_PASSPHRASE from a secret manager or use an interactive terminal.")
        supplied = getpass.getpass("Publisher RSA passphrase: ")
    return supplied.encode("utf-8")


class KeyStore:
    def __init__(self, private: Path, passphrase: bytes):
        if len(passphrase) < 16:
            raise ValueError("Use an RSA passphrase of at least 16 bytes.")
        path = private / RSA_FILENAME
        if not path.exists():
            protect_directory(private)
            if any(item.stat().st_size == WRAPPED_SIZE for item in
                   (private / "content-keys").glob("*.key")):
                raise ValueError("The RSA key is missing. Restore it from backup before continuing.")
            key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
            pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.BestAvailableEncryption(passphrase))
            try:
                write_secret(path, pem)
            except FileExistsError:
                pass
        try:
            pem = path.read_bytes()
            if not pem.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"):
                raise ValueError("Expected encrypted PKCS#8.")
            key = serialization.load_pem_private_key(pem, password=passphrase)
            if not isinstance(key, rsa.RSAPrivateKey) or key.key_size != 3072:
                raise ValueError("Expected RSA-3072.")
        except (ValueError, TypeError) as exc:
            raise ValueError("Could not unlock the publisher RSA key. Check the passphrase and key file.") from exc
        self._private = key
        self.directory = private / "content-keys"

    def path(self, reference):
        if not REFERENCE.fullmatch(reference):
            raise ValueError("Invalid content key reference.")
        return self.directory / reference

    def _wrap(self, reference, content_key):
        return wrap_key(self._private.public_key(), content_key, reference.encode("ascii"))

    def store(self, reference, content_key):
        path = self.path(reference)
        protect_directory(self.directory)
        write_secret(path, self._wrap(reference, content_key))

    def load(self, reference):
        with self.path(reference).open("rb") as stream:
            wrapped = stream.read(WRAPPED_SIZE + 1)
        return unwrap_key(self._private, wrapped, reference.encode("ascii"))

    def migrate(self):
        """Run offline after taking a protected backup. Existing DB references stay valid."""
        migrated = 0
        if self.directory.exists():
            protect_directory(self.directory)
        for path in sorted(self.directory.glob("*.key")):
            if not REFERENCE.fullmatch(path.name):
                continue
            if path.stat().st_size != 32:
                self.load(path.name)
                continue
            key = path.read_bytes()
            wrapped = self._wrap(path.name, key)
            if unwrap_key(self._private, wrapped, path.name.encode("ascii")) != key:
                raise ValueError("Migration verification failed.")
            with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as stream:
                staging = Path(stream.name)
                try:
                    stream.write(wrapped)
                    stream.close()
                    staging.replace(path)
                finally:
                    staging.unlink(missing_ok=True)
            migrated += 1
        return migrated


def main():
    from server.config import private_directory

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "migrate"))
    args = parser.parse_args()
    try:
        store = KeyStore(private_directory(), passphrase_from_terminal())
        if args.action == "migrate":
            print(f"Migrated {store.migrate()} legacy content key file(s).")
        else:
            print("Publisher RSA key is ready.")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Key store operation failed: {exc}\n")


if __name__ == "__main__":
    main()
