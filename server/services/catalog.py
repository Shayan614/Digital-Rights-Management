from pathlib import Path

from client.crypto_verifier import read_package
from publisher.generate_keys import signing_key
from server.database import audit, initialize, transaction
from shared.protocol import now
from shared.signatures import fingerprint


def register(settings, directory: Path):
    directory = directory.resolve()
    package = read_package(directory)
    manifest = package.manifest
    if manifest.publisher_id != fingerprint(signing_key(settings.private).public_key()):
        raise ValueError("Package was signed by a different publisher.")
    reference = f"{package.digest}.key"
    if len((settings.private / "content-keys" / reference).read_bytes()) != 32:
        raise ValueError("Content key is missing or invalid.")
    initialize(settings.database)
    current = now()
    with transaction(settings.database) as db:
        db.execute(
            "INSERT INTO games(id,title,version,package_digest,package_location,content_key_ref,created_at) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "title=excluded.title,version=excluded.version,package_digest=excluded.package_digest,"
            "package_location=excluded.package_location,content_key_ref=excluded.content_key_ref,"
            "release_at=CASE WHEN games.package_digest=excluded.package_digest "
            "THEN games.release_at ELSE NULL END",
            (manifest.game_id, manifest.title, manifest.version, package.digest, str(directory),
             reference, current),
        )
        audit(db, current, "package_registered", "SUCCESS", "Signed package registered.", manifest.game_id)
    return manifest
