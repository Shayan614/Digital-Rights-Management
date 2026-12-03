from io import BytesIO
from pathlib import Path
import os
import secrets
import stat
from zipfile import ZipFile, ZipInfo

from cryptography.hazmat.primitives.asymmetric import rsa
import pytest

from client.crypto_verifier import PUBLIC_FILES, PackageError, decrypt_payload, read_package, verify_grant
from client.game_loader import start_archive, start_game
from publisher.generate_keys import write_secret
from publisher.key_store import KeyStore, RSA_FILENAME, unwrap_key, wrap_key
from server.database import transaction
from shared.archives import ArchiveError, process_game_zip
from shared.constants import BOOTSTRAP_NAME
from shared.protocol import iso

PYTHON_GAME = b"if __name__ == '__main__':\n    assert 2 + 2 == 4\n"


def zip_game(entries):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, content in entries:
            archive.writestr(name, content)
    return output.getvalue()


def upload(scenario, source, **fields):
    return scenario.admin.post(
        "/admin/api/publish", content=source,
        params={"title": "Demo title", "entry": "game.py", "kind": "python", **fields},
        headers={**scenario.csrf, "Content-Type": "application/octet-stream"},
    )


def test_rsa_round_trip_and_wrong_key():
    owner = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    aes = secrets.token_bytes(32)
    wrapped = wrap_key(owner.public_key(), aes, b"payload reference")
    assert len(wrapped) == 384 and aes not in wrapped
    assert unwrap_key(owner, wrapped, b"payload reference") == aes
    with pytest.raises(ValueError):
        unwrap_key(wrong_key, wrapped, b"payload reference")
    with pytest.raises(ValueError):
        unwrap_key(owner, wrapped, b"different payload reference")


def test_key_migration_and_encrypted_pkcs8(scenario):
    store = scenario.store
    reference = "5" * 64 + ".key"
    raw = secrets.token_bytes(32)
    write_secret(store.path(reference), raw)
    with pytest.raises(ValueError):
        store.load(reference)
    assert store.migrate() == 1
    assert store.load(reference) == raw
    assert store.migrate() == 0
    assert store.path(reference).stat().st_size == 384
    pem = (scenario.settings.private / RSA_FILENAME).read_bytes()
    assert pem.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----")
    with pytest.raises(ValueError, match="Could not unlock"):
        KeyStore(scenario.settings.private, secrets.token_bytes(32))


@pytest.mark.parametrize("path", ["../escape.py", "a/../escape.py", "C:/escape.py", "/escape.py",
                                  "a\\escape.py", "a/NUL.txt", "file.txt:stream", "game.py."])
def test_rejects_unsafe_paths(path):
    portable_name = path.replace("\\", "/")
    source = zip_game([("game.py", PYTHON_GAME), (portable_name, b"unexpected")])
    # ZIP writers on Windows normalize backslashes, so update both native ZIP headers.
    source = source.replace(portable_name.encode("ascii"), path.encode("ascii"))
    with pytest.raises(ArchiveError):
        process_game_zip(source, "game.py")


def test_zip_rejects_link_conflict_size_and_bad_entry(monkeypatch):
    import shared.archives as rules

    symlink = ZipInfo("link")
    symlink.create_system = 3
    symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
    for entries in [
        [("game.py", PYTHON_GAME), (symlink, b"outside")],
        [("game.py", PYTHON_GAME), ("Game.py", PYTHON_GAME)],
        [("game.py", PYTHON_GAME), ("game.py/child", b"x")],
    ]:
        with pytest.raises(ArchiveError):
            process_game_zip(zip_game(entries), "game.py")
    with pytest.raises(ArchiveError, match="exactly match"):
        process_game_zip(zip_game([("other.py", PYTHON_GAME)]), "game.py")
    with pytest.raises(ArchiveError, match="Windows PE"):
        process_game_zip(zip_game([("game.exe", b"bogus")]), "game.exe")
    with pytest.raises(ArchiveError):
        process_game_zip(b"broken", "game.py")
    monkeypatch.setattr(rules, "MAX_EXTRACTED", 1)
    with pytest.raises(ArchiveError, match="extraction limit"):
        process_game_zip(zip_game([("game.py", PYTHON_GAME)]), "game.py")


def test_publisher_rejects_invalid_inputs_and_enforces_admin(scenario):
    assert upload(scenario, b"not valid Python ???").status_code == 422
    assert upload(scenario, zip_game([("../outside", b"test")]), kind="zip").status_code == 422
    assert upload(scenario, PYTHON_GAME, entry="../outside.py").status_code == 422
    assert upload(scenario, PYTHON_GAME, release_at="bad").status_code == 422
    params = {"title": "Test", "entry": "game.py", "kind": "python"}
    headers = {"Content-Type": "application/octet-stream"}
    endpoint = "/admin/api/publish"
    no_csrf = scenario.admin.post(endpoint, content=PYTHON_GAME, params=params, headers=headers)
    assert no_csrf.status_code == 403
    assert scenario.player.post(endpoint, content=PYTHON_GAME, params=params,
                                headers={**headers, **scenario.csrf}).status_code == 403
    assert len(scenario.player.get("/games/catalog").json()["games"]) == 1


def test_upload_limits_body_before_publishing(scenario, monkeypatch):
    monkeypatch.setattr("server.routes.admin.MAX_PAYLOAD", 10)
    assert upload(scenario, PYTHON_GAME).status_code == 413


def test_multiple_games_publish_download_activate_and_revoke(scenario, tmp_path):
    release = scenario.clock() + 120
    archive_source = zip_game([("play/game.py", PYTHON_GAME), ("play/data.txt", b"demo asset")])
    response = upload(scenario, archive_source, kind="zip", entry="play/game.py",
                      release_at=iso(release), version="2.0")
    assert response.status_code == 201
    game_id = response.json()["game_id"]
    assert game_id != scenario.manifest.game_id
    with transaction(scenario.settings.database, write=False) as db:
        rows = db.execute("SELECT id,content_key_ref FROM games").fetchall()
    keys = {row["id"]: scenario.store.load(row["content_key_ref"]) for row in rows}
    assert keys[game_id] != keys[scenario.manifest.game_id]
    assert scenario.player.get("/games").is_success
    games = {item["id"]: item for item in scenario.player.get("/games/catalog").json()["games"]}
    assert games[game_id]["status"] == "Scheduled"
    assert games[game_id]["release_at"] == iso(release)
    assert games[game_id]["version"] == "2.0"
    assert games[game_id]["size"] > len(archive_source)
    assert games[scenario.manifest.game_id]["status"] == "Locked"

    download = scenario.player.get(f"/games/{game_id}/download")
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(download.content)) as outer:
        assert set(outer.namelist()) == {*PUBLIC_FILES, BOOTSTRAP_NAME}
        assert archive_source not in outer.read("game.enc")
    assert scenario.player.get(f"/games/{game_id}/publisher-wrapping.key").status_code == 404
    package_path = tmp_path / "download.secureplay.zip"
    package_path.write_bytes(download.content)
    package = read_package(package_path, trusted_publisher=scenario.directory / "publisher_public_key.pem")
    endpoint = f"/admin/api/games/{game_id}"
    license = scenario.admin.post(endpoint + "/licenses", headers=scenario.csrf,
                                  json={"owner_label": "Game B"}).json()
    snake_license = scenario.license()["code"]
    arguments = {"game_id": game_id, "package_digest": package.digest}
    denied = scenario.activate(snake_license, **arguments)
    assert denied.json()["code"] == "invalid_license"
    denied = scenario.activate(license["code"], **arguments)
    assert denied.json()["code"] == "awaiting_release" and "content_key" not in denied.json()

    scenario.clock.time = release
    request = scenario.activation(license["code"], **arguments)
    activated = scenario.player.post("/api/activate", json=request)
    assert activated.status_code == 200
    key = verify_grant(package, activated.json(), request["challenge"], clock=scenario.clock)
    assert key == keys[game_id]
    decrypted = decrypt_payload(package, key)
    assert decrypted == archive_source
    game = start_archive(decrypted, package.manifest.entry_point)
    directory = Path(game.temporary.name)
    assert game.wait(timeout=10) == 0
    assert not directory.exists()
    assert scenario.activate(snake_license).json()["code"] == "awaiting_release"

    assert scenario.admin.post(f"/admin/api/licenses/{license['license_id']}/revoke",
                               headers=scenario.csrf).is_success
    assert scenario.activate(license["code"], **arguments).json()["code"] == "invalid_license"
    with ZipFile(BytesIO(download.content)) as original:
        files = {name: original.read(name) for name in original.namelist()}
    data = files["game.enc"]
    files["game.enc"] = bytes([data[0] ^ 1]) + data[1:]
    package_path.write_bytes(zip_game(files.items()))
    with pytest.raises(PackageError, match="signed digest"):
        read_package(package_path)


def test_single_python_upload_runs_in_memory(scenario):
    response = upload(scenario, PYTHON_GAME)
    assert response.status_code == 201
    game_id = response.json()["game_id"]
    with transaction(scenario.settings.database, write=False) as db:
        row = db.execute("SELECT * FROM games WHERE id=?", (game_id,)).fetchone()
    package = read_package(Path(row["package_location"]))
    buffers = decrypt_payload(package, scenario.store.load(row["content_key_ref"]))
    assert package.manifest.package_type == "python"
    assert start_game(buffers, legacy=False).wait(timeout=10) == 0


def test_portal_refuses_package_tampering(scenario):
    payload = scenario.directory / "game.enc"
    data = payload.read_bytes()
    payload.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    reply = scenario.player.get(f"/games/{scenario.manifest.game_id}/download")
    assert reply.status_code == 404


@pytest.mark.skipif(os.name != "nt", reason="Windows executable smoke test")
def test_verified_native_archive_lifecycle(scenario):
    executable = Path(os.environ["SystemRoot"]) / "System32" / "hostname.exe"
    if not executable.is_file():
        pytest.skip("Windows hostname executable unavailable")
    source = zip_game([("demo.exe", executable.read_bytes())])
    published = upload(scenario, source, kind="zip", entry="demo.exe")
    assert published.status_code == 201
    game_id = published.json()["game_id"]
    with transaction(scenario.settings.database, write=False) as db:
        row = db.execute("SELECT * FROM games WHERE id=?", (game_id,)).fetchone()
    package = read_package(Path(row["package_location"]))
    key = scenario.store.load(row["content_key_ref"])
    game = start_archive(decrypt_payload(package, key), "demo.exe")
    directory = Path(game.temporary.name)
    assert game.wait(timeout=10) == 0
    assert not directory.exists()


def test_import_pins_publisher_identity(scenario, tmp_path):
    from cryptography.hazmat.primitives.asymmetric import ec
    from shared.signatures import public_pem

    key = tmp_path / "other-publisher.pem"
    key.write_bytes(public_pem(ec.generate_private_key(ec.SECP256R1()).public_key()))
    with pytest.raises(PackageError):
        read_package(scenario.directory, trusted_publisher=key)
