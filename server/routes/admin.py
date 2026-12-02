import hmac
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from server.config import ROOT
from server.database import audit, transaction
from server.models import LicenseInput, Login, ReleaseInput, as_timestamp
from server.security import COOKIE, authenticate, require_csrf
from server.services.catalog import publish
from server.services.licenses import create_license
from shared.archives import MAX_PAYLOAD
from shared.protocol import GameID, Identifier, Version, iso, sha256

router = APIRouter(prefix="/admin")
TEMPLATES = ROOT / "server" / "templates"
STATIC = ROOT / "server" / "static"


@router.get("/login")
def login_page():
    return FileResponse(TEMPLATES / "login.html")


@router.get("/assets/{asset}")
def static_asset(asset: str):
    if asset not in {"dashboard.css", "dashboard.js"}:
        raise HTTPException(404, "Asset not found.")
    return FileResponse(STATIC / asset)


@router.post("/api/login")
def login(body: Login, request: Request, response: Response):
    state = request.app.state
    if not hmac.compare_digest(sha256(body.password.encode("utf-8")),
                               sha256(state.settings.admin_password.encode("utf-8"))):
        raise HTTPException(401, "Invalid admin password.")
    state.sessions.remove(request.cookies.get(COOKIE))
    token = state.sessions.create()
    response.set_cookie(COOKIE, token, max_age=3600, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https", path="/admin")
    return {"status": "authenticated"}


@router.post("/api/logout", dependencies=[Depends(require_csrf)])
def logout(request: Request, response: Response):
    request.app.state.sessions.remove(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/admin")
    return {"status": "signed_out"}


@router.get("", dependencies=[Depends(authenticate)])
def dashboard():
    return FileResponse(TEMPLATES / "dashboard.html")


@router.post("/api/publish", status_code=201, dependencies=[Depends(require_csrf)])
async def upload_game(request: Request, title: str = Query(min_length=1, max_length=80),
                      entry: str = Query(min_length=1, max_length=180),
                      kind: str = Query(pattern=r"^(python|zip)$"),
                      version: Version = "1.0.0", release_at: str | None = None):
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Upload a Python file or ZIP as binary data.")
    title = title.strip()
    try:
        release = as_timestamp(release_at)
        if not title or any(ord(char) < 32 for char in title):
            raise ValueError("Enter a valid game title.")
    except ValueError:
        raise HTTPException(422, "Enter a valid title and release date.") from None
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_PAYLOAD:
            raise HTTPException(413, "The upload exceeds 32 MiB.")
        body.extend(chunk)
    state = request.app.state
    try:
        manifest = await run_in_threadpool(publish, state.settings, state.key_store, bytes(body),
                                           title, version, kind, entry, release, state.clock)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except OSError:
        raise HTTPException(500, "The publisher could not store this package.") from None
    return {"game_id": manifest.game_id, "version": manifest.version}


@router.get("/api/overview")
def overview(request: Request, session=Depends(authenticate)):
    state = request.app.state
    with transaction(state.settings.database, write=False) as db:
        current = state.clock()
        games = []
        for game in db.execute("SELECT * FROM games ORDER BY title"):
            licenses = []
            counts = dict(total=0, active=0, revoked=0)
            for row in db.execute(
                "SELECT id,masked_id,owner_label,created_at,expires_at,revoked,revoked_at "
                "FROM licenses WHERE game_id=? ORDER BY created_at DESC,id DESC", (game["id"],)
            ):
                license_data = dict(row)
                expired = row["expires_at"] is not None and current >= row["expires_at"]
                label = "revoked" if row["revoked"] else "expired" if expired else "active"
                counts["total"] += 1
                if label in counts:
                    counts[label] += 1
                license_data.update(status=label, created_at=iso(row["created_at"]),
                                    expires_at=iso(row["expires_at"]), revoked_at=iso(row["revoked_at"]))
                licenses.append(license_data)
            activation = dict.fromkeys(("SUCCESS", "DENIED", "ERROR"), 0)
            for row in db.execute(
                "SELECT result,COUNT(*) AS total FROM audit_logs WHERE game_id=? AND event_type=? GROUP BY result",
                (game["id"], "activation"),
            ):
                activation[row["result"]] = row["total"]
            directory = Path(game["package_location"])
            files = ("game.enc", "manifest.json", "manifest.sig", "publisher_public_key.pem")
            package_ready = all((directory / item).is_file() for item in files) and (
                state.settings.private / "content-keys" / game["content_key_ref"]
            ).is_file()
            games.append(dict(id=game["id"], title=game["title"], version=game["version"],
                              release_at=iso(game["release_at"]), package_digest=game["package_digest"],
                              package_location=game["package_location"], package_ready=package_ready,
                              released=game["release_at"] is not None and current >= game["release_at"],
                              counts=counts, licenses=licenses, activation=activation))
        events = []
        for row in db.execute(
            "SELECT a.timestamp,a.event_type,a.game_id,l.masked_id,a.result,a.description "
            "FROM audit_logs a LEFT JOIN licenses l ON a.license_id=l.id ORDER BY a.id DESC LIMIT 100"
        ):
            events.append({**dict(row), "timestamp": iso(row["timestamp"])})
    return {"csrf": session.csrf, "games": games, "events": events}


def require_game(db, game_id):
    if not db.execute("SELECT 1 FROM games WHERE id=?", (game_id,)).fetchone():
        raise HTTPException(404, "Game not found.")


@router.post("/api/games/{game_id}/licenses", dependencies=[Depends(require_csrf)])
def issue_license(game_id: GameID, body: LicenseInput, request: Request):
    state = request.app.state
    with transaction(state.settings.database) as db:
        require_game(db, game_id)
        current = state.clock()
        expiry = as_timestamp(body.expires_at)
        if expiry is not None and expiry <= current:
            raise HTTPException(422, "License expiry must be in the future.")
        try:
            return create_license(db, game_id, body.owner_label, expiry, current)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None


@router.post("/api/licenses/{license_id}/revoke", dependencies=[Depends(require_csrf)])
def revoke(license_id: Identifier, request: Request):
    state = request.app.state
    with transaction(state.settings.database) as db:
        row = db.execute("SELECT game_id,revoked FROM licenses WHERE id=?", (license_id,)).fetchone()
        if not row:
            raise HTTPException(404, "License not found.")
        if not row["revoked"]:
            current = state.clock()
            db.execute("UPDATE licenses SET revoked=1,revoked_at=? WHERE id=?", (current, license_id))
            audit(db, current, "license_revoked", "SUCCESS", "License revoked.", row["game_id"], license_id)
    return {"status": "revoked"}


def set_release(request, game_id, scheduled=None, immediate=False):
    state = request.app.state
    with transaction(state.settings.database) as db:
        require_game(db, game_id)
        current = state.clock()
        release_at = current if immediate else scheduled
        db.execute("UPDATE games SET release_at=? WHERE id=?", (release_at, game_id))
        reason = "Game released immediately." if immediate else "Release schedule updated."
        audit(db, current, "release_updated", "SUCCESS", reason, game_id)
    return {"release_at": iso(release_at)}


@router.post("/api/games/{game_id}/release", dependencies=[Depends(require_csrf)])
def schedule(game_id: GameID, body: ReleaseInput, request: Request):
    return set_release(request, game_id, as_timestamp(body.release_at))


@router.post("/api/games/{game_id}/release-now", dependencies=[Depends(require_csrf)])
def release_now(game_id: GameID, request: Request):
    return set_release(request, game_id, immediate=True)
