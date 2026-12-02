from pathlib import Path
import re
import secrets
import shutil

from client.crypto_verifier import read_package
from publisher.generate_keys import signing_key
from publisher.key_store import WRAPPED_SIZE
from publisher.package_game import package_bytes
from server.database import audit, initialize, transaction
from shared.protocol import now
from shared.signatures import fingerprint


def register(settings, directory: Path, store, *, release_at=None, clock=now):
    directory = directory.resolve()
    package = read_package(directory)
    manifest = package.manifest
    if manifest.publisher_id != fingerprint(signing_key(settings.private).public_key()):
        raise ValueError("Package was signed by a different publisher.")
    reference = f"{package.digest}.key"
    # File existence and length suffice here. The private operation occurs during activation.
    if store.path(reference).stat().st_size != WRAPPED_SIZE:
        raise ValueError("Expected a wrapped content key. Migrate the publisher key store.")
    initialize(settings.database)
    current = clock()
    with transaction(settings.database) as db:
        db.execute(
            "INSERT INTO games(id,title,version,package_digest,package_location,content_key_ref,created_at,release_at) "
            "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "title=excluded.title,version=excluded.version,package_digest=excluded.package_digest,"
            "package_location=excluded.package_location,content_key_ref=excluded.content_key_ref,"
            "release_at=CASE WHEN games.package_digest=excluded.package_digest "
            "THEN games.release_at ELSE excluded.release_at END",
            (manifest.game_id, manifest.title, manifest.version, package.digest, str(directory),
             reference, current, release_at),
        )
        audit(db, current, "package_registered", "SUCCESS", "Signed package registered.", manifest.game_id)
    return manifest


def publish(settings, store, source, title, version, kind, entry, release_at, clock):
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].rstrip("-") or "game"
    game_id = f"{slug}-{secrets.token_hex(8)}"
    directory = settings.private / "published" / game_id
    manifest = package_bytes(source, directory, settings.private, store, version=version,
                             game_id=game_id, title=title, kind=kind, entry=entry)
    try:
        return register(settings, directory, store, release_at=release_at, clock=clock)
    except Exception:
        shutil.rmtree(directory)
        store.path(f"{manifest.payload_sha256}.key").unlink()
        raise
