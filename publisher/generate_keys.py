"""Create an owner-only publisher directory and persistent signing key."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def protect_directory(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "nt":
        identity = subprocess.check_output(
            ["whoami.exe", "/user", "/fo", "csv", "/nh"], text=True
        )
        sid = re.search(r"S-1-(?:\d+-)*\d+", identity).group()
        subprocess.run(["icacls.exe", str(directory), "/grant:r", f"*{sid}:(OI)(CI)F",
                        "/inheritance:r"], check=True, capture_output=True)
    else:
        directory.chmod(0o700)


def write_secret(path, data):
    # Publish a complete file atomically. A concurrent writer cannot replace it.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            if os.name != "nt":
                temporary.chmod(0o600)
            stream.write(data)
            stream.close()
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def signing_key(directory, create=False):
    path = directory / "publisher-signing.key"
    if create and not path.exists():
        protect_directory(directory)
        key = ec.generate_private_key(ec.SECP256R1())
        data = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption())
        try:
            write_secret(path, data)
        except FileExistsError:
            pass
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("Expected a P-256 private signing key")
    return key


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private", type=Path, default=Path("private"))
    args = parser.parse_args()
    signing_key(args.private, create=True)
    print("Publisher signing key is ready.")
