from io import BytesIO
from zipfile import ZipFile

import httpx
import pytest

from client.crypto_verifier import PUBLIC_FILES, PackageError, read_package
from client.drm_client import ConnectionFailed
from client.game_library import CatalogError, CatalogGame, GameLibrary, fetch_catalog
from shared.constants import BOOTSTRAP_NAME, BOOTSTRAP_SHA256
from shared.protocol import sha256
from test_tls_integration import https_service, make_tls_files


def test_preload_over_verified_https(scenario, tmp_path):
    ca, cert, key = make_tls_files(tmp_path)
    publisher = scenario.directory / "publisher_public_key.pem"
    library = GameLibrary(tmp_path / "library", publisher)
    code = scenario.license()["code"]
    with https_service(scenario.app, cert, key) as port:
        server = f"https://localhost:{port}"
        with pytest.raises(ConnectionFailed):
            fetch_catalog(server)
        with pytest.raises(ConnectionFailed):
            fetch_catalog(f"https://127.0.0.1:{port}", ca)
        catalog = fetch_catalog(server, ca)
        game = catalog[scenario.manifest.game_id]
        assert game.status == "Locked"
        assert not library.scan()
        progress, checks = [], {}
        local = library.download(game, server, ca, report=checks.__setitem__,
                                 progress=lambda current, total: progress.append((current, total)))
        assert progress[0] == (0, local.size)
        assert progress[-1] == (local.size, local.size)
        assert [current for current, _ in progress] == sorted(current for current, _ in progress)
        assert local.matches(game)
        assert checks["TLS"] == "Certificate and hostname verified"
        assert checks["Package signature"] == checks["Payload integrity"] == "Verified"
        assert "GCM tag" not in checks and "Decrypted in memory" not in checks
        assert set(library.directory().iterdir()) == {local.path}
        assert GameLibrary(library.root, publisher).scan() == {game.id: local}
        denied = scenario.activate(code)
        assert denied.status_code == 403 and denied.json()["code"] == "awaiting_release"
        scenario.release()
        assert fetch_catalog(server, ca)[game.id].status == "Released"
        from client.drm_client import unlock_game

        manifest, source = unlock_game(local.path, server, code, ca, trusted_publisher=publisher)
        assert manifest == local.manifest
        assert b"def main()" in source


class DownloadStream(httpx.SyncByteStream):
    def __init__(self, data, interrupted=False):
        self.data, self.interrupted = data, interrupted

    def __iter__(self):
        middle = len(self.data) // 2
        yield self.data[:middle]
        if self.interrupted:
            raise httpx.ReadError("connection closed")
        yield self.data[middle:]


def mock_download(monkeypatch, data, *, length=True, interrupted=False):
    def serve(request):
        assert request.url.path.startswith("/games/")
        headers = {"Content-Type": "application/zip"}
        if length:
            headers["Content-Length"] = str(len(data))
        return httpx.Response(200, stream=DownloadStream(data, interrupted), headers=headers)

    monkeypatch.setattr("client.game_library.connect", lambda *args: httpx.Client(
        base_url="https://publisher.test", transport=httpx.MockTransport(serve)))


def test_partial_or_wrong_package_never_replaces_verified_download(scenario, tmp_path, monkeypatch):
    game = CatalogGame.model_validate(scenario.player.get("/games/catalog").json()["games"][0])
    library = GameLibrary(tmp_path / "library", scenario.directory / "publisher_public_key.pem")
    valid = scenario.player.get(f"/games/{game.id}/download").content
    mock_download(monkeypatch, valid, length=False)
    progress = []
    local = library.download(game, "https://publisher.test", progress=lambda *args: progress.append(args))
    assert progress == [(0, None), (len(valid) // 2, None), (len(valid), None)]

    mock_download(monkeypatch, valid, interrupted=True)
    with pytest.raises(ConnectionFailed):
        library.download(game, "https://publisher.test")
    mock_download(monkeypatch, valid)
    wrong = game.model_copy(update={"package_digest": "a" * 64})
    assert not local.matches(wrong)
    with pytest.raises(PackageError, match="differs from this catalog entry"):
        library.download(wrong, "https://publisher.test")
    mock_download(monkeypatch, b"corrupt encrypted ZIP")
    with pytest.raises(PackageError):
        library.download(game, "https://publisher.test")

    assert list(library.directory().iterdir()) == [local.path]
    assert local.path.read_bytes() == valid
    local.path.write_bytes(b"tampered library file")
    assert not library.scan()


def test_unsigned_publisher_or_fake_bootstrap_is_rejected(scenario, tmp_path, monkeypatch):
    from cryptography.hazmat.primitives.asymmetric import ec
    from shared.signatures import public_pem

    game = CatalogGame.model_validate(scenario.player.get("/games/catalog").json()["games"][0])
    valid = scenario.player.get(f"/games/{game.id}/download").content
    fake_key = tmp_path / "different_key.pem"
    fake_key.write_bytes(public_pem(ec.generate_private_key(ec.SECP256R1()).public_key()))
    library = GameLibrary(tmp_path / "library", fake_key)
    mock_download(monkeypatch, valid)
    with pytest.raises(PackageError, match="publisher signature"):
        library.download(game, "https://publisher.test")
    assert not list(library.directory().iterdir())

    good_key = scenario.directory / "publisher_public_key.pem"
    legacy = BytesIO()
    with ZipFile(BytesIO(valid)) as download, ZipFile(legacy, "w") as old:
        assert set(download.namelist()) == {*PUBLIC_FILES, BOOTSTRAP_NAME}
        assert sha256(download.read(BOOTSTRAP_NAME)) == BOOTSTRAP_SHA256
        for name in PUBLIC_FILES:
            old.writestr(name, download.read(name))
    path = tmp_path / "old.secureplay.zip"
    path.write_bytes(legacy.getvalue())
    assert read_package(path, trusted_publisher=good_key).digest == game.package_digest
    with ZipFile(path, "a") as replaced:
        replaced.writestr(BOOTSTRAP_NAME, b"fake bootstrap")
    with pytest.raises(PackageError):
        read_package(path, trusted_publisher=good_key)


def test_oversize_header_has_no_installed_or_partial_file(scenario, tmp_path, monkeypatch):
    from client.crypto_verifier import MAX_PACKAGE_DOWNLOAD

    game = CatalogGame.model_validate(scenario.player.get("/games/catalog").json()["games"][0])
    library = GameLibrary(tmp_path / "library", scenario.directory / "publisher_public_key.pem")

    def serve(request):
        return httpx.Response(200, headers={"Content-Type": "application/zip",
                                          "Content-Length": str(MAX_PACKAGE_DOWNLOAD + 1)})
    monkeypatch.setattr("client.game_library.connect", lambda *args: httpx.Client(
        base_url="https://publisher.test", transport=httpx.MockTransport(serve)))
    with pytest.raises(CatalogError, match="invalid size"):
        library.download(game, "https://publisher.test")
    assert not list(library.directory().iterdir())


def test_same_version_republish_offers_new_digest_and_atomically_updates(scenario, tmp_path, monkeypatch):
    from publisher.package_game import build_package
    from server.services.catalog import register

    catalog_url = "/games/catalog"
    game_id = scenario.manifest.game_id
    download_url = f"/games/{game_id}/download"
    library = GameLibrary(tmp_path / "library", scenario.directory / "publisher_public_key.pem")
    original = CatalogGame.model_validate(scenario.player.get(catalog_url).json()["games"][0])
    mock_download(monkeypatch, scenario.player.get(download_url).content)
    old = library.download(original, "https://publisher.test")

    script = tmp_path / "update.py"
    script.write_text("print('Updated demo build')", encoding="utf-8")
    output = tmp_path / "republished"
    build_package(script, output, scenario.settings.private, original.version, game_id,
                  store=scenario.store, title=original.title)
    register(scenario.settings, output, scenario.store)
    updated = CatalogGame.model_validate(scenario.player.get(catalog_url).json()["games"][0])
    assert updated.version == original.version and not old.matches(updated)
    updated_zip = scenario.player.get(download_url).content
    mock_download(monkeypatch, updated_zip)
    installed = library.download(updated, "https://publisher.test")
    assert installed.path == old.path and installed.matches(updated)
    assert installed.path.read_bytes() == updated_zip
    assert library.scan() == {game_id: installed}


def test_remove_download_keeps_publisher_package_and_allows_redownload(scenario, tmp_path, monkeypatch):
    from dataclasses import replace

    game = CatalogGame.model_validate(scenario.player.get("/games/catalog").json()["games"][0])
    library = GameLibrary(tmp_path / "library", scenario.directory / "publisher_public_key.pem")
    download_url = f"/games/{game.id}/download"
    publisher_file = scenario.directory / "game.enc"
    original = publisher_file.read_bytes()
    payload = scenario.player.get(download_url).content
    mock_download(monkeypatch, payload)
    local = library.download(game, "https://publisher.test")
    assert library.directory().is_absolute() and library.local_path(local) == local.path

    with pytest.raises(CatalogError, match="outside"):
        library.remove(replace(local, path=publisher_file))
    library.remove(local)
    assert not local.path.exists() and not library.scan()
    assert publisher_file.read_bytes() == original
    assert scenario.player.get(download_url).content == payload

    restored = library.download(game, "https://publisher.test")
    assert library.scan() == {game.id: restored}
    restored.path.unlink()
    assert library.scan() == {}
    library.remove(restored)  # The file could disappear after the player confirms.
