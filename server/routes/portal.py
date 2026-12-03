"""Public catalog and allowlisted encrypted downloads."""
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from client.crypto_verifier import PUBLIC_FILES, PackageError, read_limited, verify_package
from publisher.bootstrap_asset import bootstrap_bytes
from server.config import ROOT
from server.database import transaction
from shared.constants import BOOTSTRAP_NAME, BOOTSTRAP_SIZE
from shared.protocol import GameID, iso
from shared.signatures import fingerprint

router = APIRouter(prefix="/games")


@router.get("")
def portal_page():
    return FileResponse(ROOT / "server/templates/portal.html")


@router.get("/assets/{asset}")
def portal_asset(asset):
    filename = {"portal.js": "portal.js", "portal.css": "dashboard.css"}.get(asset)
    if filename is None:
        raise HTTPException(404, "Asset not found.")
    return FileResponse(ROOT / "server/static" / filename)


@router.get("/catalog")
def catalog(request: Request):
    state = request.app.state
    current = state.clock()
    with transaction(state.settings.database, write=False) as db:
        rows = db.execute(
            "SELECT id,title,version,release_at,package_location,package_digest FROM games ORDER BY title,id"
        ).fetchall()
    games = []
    for row in rows:
        directory = Path(row["package_location"])
        try:
            size = sum((directory / name).stat().st_size for name in PUBLIC_FILES) + BOOTSTRAP_SIZE
        except OSError:
            continue
        release = row["release_at"]
        status = "Locked" if release is None else "Released" if current >= release else "Scheduled"
        games.append(dict(id=row["id"], title=row["title"], version=row["version"],
                          size=size, release_at=iso(release), status=status,
                          package_digest=row["package_digest"]))
    return {"games": games}


@router.get("/{game_id}/download")
def download(game_id: GameID, request: Request):
    state = request.app.state
    with transaction(state.settings.database, write=False) as db:
        game = db.execute("SELECT package_location,package_digest FROM games WHERE id=?", (game_id,)).fetchone()
    if game is None:
        raise HTTPException(404, "Game not found.")
    directory = Path(game["package_location"])
    files = {}
    try:
        for name, limit in PUBLIC_FILES.items():
            with (directory / name).open("rb") as stream:
                files[name] = read_limited(stream, limit)
        package = verify_package(files.__getitem__)
        if (package.manifest.game_id != game_id or package.digest != game["package_digest"]
                or package.manifest.publisher_id != fingerprint(state.signer.public_key())):
            raise PackageError("The package differs from the catalog.")
    except (OSError, PackageError, ValueError):
        raise HTTPException(404, "Encrypted package unavailable.") from None
    try:
        files[BOOTSTRAP_NAME] = bootstrap_bytes()
    except (OSError, ValueError):
        raise HTTPException(503, "The public download could not be prepared.") from None
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return Response(output.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{game_id}.secureplay.zip"'})
