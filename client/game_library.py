"""Query the publisher catalog and store only verified encrypted ZIPs."""
from contextlib import suppress
from dataclasses import dataclass
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

import httpx
from pydantic import Field

from client.crypto_verifier import (
    MAX_PACKAGE_DOWNLOAD, PUBLIC_FILES, PackageError, ignore_check, read_limited, read_package,
)
from client.drm_client import ConnectionFailed, connect, report_transport, request
from shared.protocol import Digest, GameID, Manifest, Version, WireModel
from shared.signatures import fingerprint, load_public


class CatalogError(Exception):
    pass


class CatalogGame(WireModel):
    id: GameID
    title: Annotated[str, Field(min_length=1, max_length=80)]
    version: Version
    size: Annotated[int, Field(gt=0, le=MAX_PACKAGE_DOWNLOAD)]
    release_at: str | None
    status: Literal["Locked", "Scheduled", "Released"]
    package_digest: Digest


class Catalog(WireModel):
    games: list[CatalogGame]


@dataclass(frozen=True)
class LocalGame:
    path: Path
    manifest: Manifest
    size: int

    def matches(self, game):
        return (self.manifest.game_id, self.manifest.version, self.manifest.payload_sha256) == (
            game.id, game.version, game.package_digest
        )


def default_library():
    application_data = os.environ.get("LOCALAPPDATA")
    return (Path(application_data) if application_data else Path.home() / ".local/share") / "SecurePlay/library"


def fetch_catalog(address, ca=None, dev_http=False, report=ignore_check):
    with connect(address, ca, dev_http) as client:
        status, data = request(client, "GET", "/games/catalog", report)
    if status != 200:
        raise CatalogError("The server could not load the game catalog.")
    try:
        games = Catalog.model_validate(data).games
        result = {game.id: game for game in games}
        if len(result) != len(games):
            raise ValueError("Duplicate game ID")
        return result
    except ValueError:
        raise CatalogError("The server returned an invalid catalog. Check the server version.") from None


class GameLibrary:
    def __init__(self, root: Path, publisher: Path):
        self.root = root.resolve()
        self.publisher = publisher

    def directory(self):
        try:
            with self.publisher.open("rb") as stream:
                key = load_public(read_limited(stream, PUBLIC_FILES["publisher_public_key.pem"]))
        except (OSError, ValueError) as exc:
            raise CatalogError("A trusted publisher PEM is required. Use the publisher's launcher or --publisher-key.") from exc
        return self.root / fingerprint(key)

    def scan(self):
        try:
            directory = self.directory()
        except CatalogError:
            return {}
        result = {}
        for path in directory.glob("*.secureplay.zip"):
            if not path.is_file() or path.is_symlink():
                continue
            try:
                manifest = read_package(path, trusted_publisher=self.publisher).manifest
                size = path.stat().st_size
            except (PackageError, OSError):
                continue
            if path.name == f"{manifest.game_id}.secureplay.zip":
                result[manifest.game_id] = LocalGame(path, manifest, size)
        return result

    def local_path(self, game: LocalGame):
        directory = self.directory()
        expected = directory / f"{game.manifest.game_id}.secureplay.zip"
        if (game.path != expected or directory.is_symlink() or directory.is_junction()
                or expected.is_symlink()):
            raise CatalogError("This package is outside the local game library.")
        return expected

    def remove(self, game: LocalGame):
        path = self.local_path(game)
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise CatalogError("The local package could not be removed.") from exc

    def download(self, game, address, ca=None, dev_http=False, report=ignore_check,
                 progress=lambda received, total: None):
        directory = self.directory()
        destination = directory / f"{game.id}.secureplay.zip"
        staging = None
        try:
            directory.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=directory, prefix="download-", suffix=".part", delete=False) as stream:
                staging = Path(stream.name)
                size = self._receive(game.id, address, ca, dev_http, stream, report, progress)
            manifest = read_package(staging, report, self.publisher).manifest
            if (manifest.game_id != game.id or manifest.version != game.version
                    or manifest.payload_sha256 != game.package_digest):
                raise PackageError("The verified package differs from this catalog entry. Refresh the catalog.")
            staging.replace(destination)
            return LocalGame(destination, manifest, size)
        except OSError as exc:
            raise CatalogError("The encrypted package could not be saved to the local game library.") from exc
        finally:
            if staging is not None:
                with suppress(OSError):
                    staging.unlink(missing_ok=True)

    @staticmethod
    def _receive(game_id, address, ca, dev_http, output, report, progress):
        with connect(address, ca, dev_http) as client:
            try:
                with client.stream("GET", f"/games/{game_id}/download",
                                   headers={"Accept-Encoding": "identity"}) as response:
                    report_transport(client, report)
                    if response.status_code != 200:
                        raise CatalogError("The package is unavailable. Refresh the catalog and try again.")
                    if (response.headers.get("content-type", "").split(";")[0].strip() != "application/zip"
                            or response.headers.get("content-encoding", "identity").lower() != "identity"):
                        raise CatalogError("The server did not return a SecurePlay ZIP.")
                    length = response.headers.get("content-length")
                    try:
                        total = int(length) if length is not None else None
                        if total is not None and not 0 < total <= MAX_PACKAGE_DOWNLOAD:
                            raise ValueError("Invalid content length")
                    except ValueError:
                        raise CatalogError("The download has an invalid size.") from None
                    received = 0
                    progress(0, total)
                    for chunk in response.iter_raw():
                        received += len(chunk)
                        if received > MAX_PACKAGE_DOWNLOAD or (total is not None and received > total):
                            raise CatalogError("The download exceeds its size limit.")
                        output.write(chunk)
                        progress(received, total)
                    if not received or (total is not None and received != total):
                        raise CatalogError("The package download was incomplete.")
                    return received
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                raise ConnectionFailed("The download connection failed. Retry to download the package.") from exc
