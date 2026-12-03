"""Build a signed, encrypted game package and, optionally, a standalone launcher."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from publisher.bootstrap_asset import bootstrap_bytes
from publisher.crypto import encrypt_payload
from publisher.generate_keys import signing_key
from publisher.key_store import KeyStore, passphrase_from_terminal
from shared.archives import MAX_PAYLOAD, process_game_zip, validate_entry, validate_python
from shared.constants import BOOTSTRAP_NAME, DEFAULT_GAME, ENCRYPTION, FORMAT_VERSION
from shared.protocol import UniversalManifest, encode, now, sha256
from shared.signatures import fingerprint, public_pem, sign

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "distribution" / "SecurePlay-Distribution"
PLAYER_FILES = (
    ("client/launcher.py", "launcher.py"),
    ("client/drm_client.py", "client/drm_client.py"),
    ("client/crypto_verifier.py", "client/crypto_verifier.py"),
    ("client/game_loader.py", "client/game_loader.py"),
    ("client/game_library.py", "client/game_library.py"),
    ("shared/archives.py", "shared/archives.py"),
    ("shared/constants.py", "shared/constants.py"),
    ("shared/protocol.py", "shared/protocol.py"),
    ("shared/signatures.py", "shared/signatures.py"),
    ("publisher/player_requirements.txt", "requirements.txt"),
    ("publisher/PLAYER_README.md", "README.md"),
)


def validate_source(source, kind, entry):
    validate_entry(kind, entry)
    if not 0 < len(source) <= MAX_PAYLOAD:
        raise ValueError("Upload a non-empty game of at most 32 MiB.")
    if kind == "zip":
        process_game_zip(source, entry)
    else:
        validate_python(source)


def seal(source, private, version, game_id, title, kind, entry):
    validate_source(source, kind, entry)
    publisher = signing_key(private, create=True)
    metadata = dict(game_id=game_id, version=version, format_version=FORMAT_VERSION,
                    package_type=kind, entry_point=entry)
    key, nonce, ciphertext = encrypt_payload(source, metadata)
    manifest = UniversalManifest(**metadata, title=title, encryption=ENCRYPTION, nonce=encode(nonce),
                                 payload_sha256=sha256(ciphertext), created_at=now(),
                                 publisher_id=fingerprint(publisher.public_key()))
    return key, manifest, {
        "game.enc": ciphertext,
        "manifest.json": (json.dumps(manifest.model_dump(), indent=2) + "\n").encode("utf-8"),
        "manifest.sig": sign(publisher, "manifest", manifest.model_dump()),
        "publisher_public_key.pem": public_pem(publisher.public_key()),
    }


def package_bytes(source, output, private, store, *, version, game_id, title, kind, entry,
                  standalone=False):
    output = output.resolve()
    if output.exists():
        raise ValueError("Choose a new package output directory.")
    output.parent.mkdir(parents=True, exist_ok=True)
    key, manifest, artifacts = seal(source, private, version, game_id, title, kind, entry)
    reference = f"{manifest.payload_sha256}.key"
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        staging = Path(temporary) / "package"
        staging.mkdir()
        if standalone:
            (staging / BOOTSTRAP_NAME).write_bytes(bootstrap_bytes())
            for original, destination in PLAYER_FILES:
                target = staging / destination
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / original, target)
        for name, data in artifacts.items():
            (staging / name).write_bytes(data)
        store.store(reference, key)
        try:
            staging.rename(output)
        except OSError:
            store.path(reference).unlink()
            raise
    return manifest


def build_package(source, output, private, version="1.0.0", game_id=DEFAULT_GAME, *,
                  store, title="SecurePlay Snake", entry=None):
    output, private = output.resolve(), private.resolve()
    if output.is_relative_to(private) or private.is_relative_to(output):
        raise ValueError("Choose an output directory separate from the private store.")
    kind = {".py": "python", ".zip": "zip"}.get(source.suffix.lower())
    if kind is None or (kind == "zip" and entry is None):
        raise ValueError("Use a .py file or a .zip archive with an explicit entry point.")
    with source.open("rb") as stream:
        payload = stream.read(MAX_PAYLOAD + 1)
    return package_bytes(payload, output, private, store, version=version, game_id=game_id,
                         title=title, kind=kind, entry=entry or source.name, standalone=True)


if __name__ == "__main__":
    from server.config import private_directory

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private", type=Path, default=private_directory())
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--version", default="1.0.0")
    parser.add_argument("--source", type=Path, default=ROOT / "publisher/game_source/snake.py")
    parser.add_argument("--title", default="SecurePlay Snake")
    parser.add_argument("--game-id", default=DEFAULT_GAME)
    parser.add_argument("--entry")
    args = parser.parse_args()
    try:
        store = KeyStore(args.private, passphrase_from_terminal())
        manifest = build_package(args.source, args.output, args.private, args.version, args.game_id,
                                 store=store, title=args.title, entry=args.entry)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Packaging failed: {exc}\n")
    print(f"Built {manifest.title} {manifest.version} at {args.output}")
