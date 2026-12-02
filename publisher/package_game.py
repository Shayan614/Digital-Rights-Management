"""Build a standalone signed, encrypted Snake distribution."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from publisher.crypto import encrypt_payload
from publisher.generate_keys import protect_directory, signing_key, write_secret
from shared.constants import DEFAULT_GAME, ENCRYPTION, FORMAT_VERSION
from shared.protocol import Manifest, encode, now, sha256
from shared.signatures import fingerprint, public_pem, sign

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "distribution" / "SecurePlay-Distribution"
PLAYER_FILES = (
    ("client/launcher.py", "launcher.py"),
    ("client/drm_client.py", "client/drm_client.py"),
    ("client/crypto_verifier.py", "client/crypto_verifier.py"),
    ("client/game_loader.py", "client/game_loader.py"),
    ("shared/constants.py", "shared/constants.py"),
    ("shared/protocol.py", "shared/protocol.py"),
    ("shared/signatures.py", "shared/signatures.py"),
    ("publisher/player_requirements.txt", "requirements.txt"),
    ("publisher/PLAYER_README.md", "README.md"),
)


def seal(source, private, version="1.0.0", game_id=DEFAULT_GAME, title="SecurePlay Snake"):
    publisher = signing_key(private, create=True)
    metadata = {"game_id": game_id, "version": version, "format_version": FORMAT_VERSION}
    key, nonce, ciphertext = encrypt_payload(source, metadata)
    manifest = Manifest(**metadata, title=title, encryption=ENCRYPTION, nonce=encode(nonce),
                        payload_sha256=sha256(ciphertext), created_at=now(),
                        publisher_id=fingerprint(publisher.public_key()))
    return key, manifest, {
        "game.enc": ciphertext,
        "manifest.json": (json.dumps(manifest.model_dump(), indent=2) + "\n").encode("utf-8"),
        "manifest.sig": sign(publisher, "manifest", manifest.model_dump()),
        "publisher_public_key.pem": public_pem(publisher.public_key()),
    }


def build_package(source, output, private, version="1.0.0", game_id=DEFAULT_GAME):
    output, private = output.resolve(), private.resolve()
    if output.exists() or output.is_relative_to(private) or private.is_relative_to(output):
        raise ValueError("Choose a new output directory separate from the private store.")
    output.parent.mkdir(parents=True, exist_ok=True)
    key, manifest, artifacts = seal(source.read_bytes(), private, version, game_id)
    store = private / "content-keys"
    protect_directory(store)
    reference = store / f"{manifest.payload_sha256}.key"
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        staging = Path(temporary) / "package"
        staging.mkdir()
        for original, destination in PLAYER_FILES:
            target = staging / destination
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / original, target)
        for name, data in artifacts.items():
            (staging / name).write_bytes(data)
        write_secret(reference, key)
        try:
            staging.rename(output)
        except OSError:
            reference.unlink()
            raise
    return manifest


if __name__ == "__main__":
    from server.config import private_directory

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private", type=Path, default=private_directory())
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--version", default="1.0.0")
    args = parser.parse_args()
    try:
        manifest = build_package(ROOT / "publisher/game_source/snake.py", args.output,
                                 args.private, args.version)
    except (ValueError, OSError):
        parser.exit(1, "Packaging failed. Check permissions and choose a new output directory.\n")
    print(f"Built {manifest.title} {manifest.version} at {args.output}")
