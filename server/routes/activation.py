import secrets

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from server.database import audit, transaction
from server.services.licenses import license_hash
from shared.constants import GRANT_SECONDS
from shared.protocol import Activation, Authorization, Grant, encode, sha256
from shared.signatures import sign

router = APIRouter(prefix="/api")
RATE_WINDOW = 60
RATE_FAILURES = 5


def failure(status, code, detail):
    return JSONResponse({"code": code, "detail": detail}, status_code=status,
                        headers={"Retry-After": str(RATE_WINDOW)} if status == 429 else None)


@router.get("/health")
def health():
    return {"status": "ready"}


@router.post("/activate")
async def activate(request: Request):
    body = bytearray()
    activation = None
    if request.headers.get("content-type", "").split(";")[0].strip().lower() == "application/json":
        async for chunk in request.stream():
            if len(body) + len(chunk) > 4096:
                break
            body.extend(chunk)
        else:
            try:
                activation = Activation.model_validate_json(body)
            except ValueError:
                pass
    # FastAPI runs sync endpoints in a thread pool, but this endpoint streams the body async.
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(authorize, request, activation)


def authorize(request, activation):
    state = request.app.state
    peer = request.client.host
    with transaction(state.settings.database) as db:
        current = state.clock()
        limit_start = current - RATE_WINDOW
        failed = db.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE peer=? AND event_type=? AND result=? AND timestamp>?",
            (peer, "activation", "DENIED", limit_start),
        ).fetchone()[0]
        if failed >= RATE_FAILURES:
            warning = db.execute(
                "SELECT 1 FROM audit_logs WHERE peer=? AND event_type=? AND result=? AND timestamp>? LIMIT 1",
                (peer, "activation_rate", "WARNING", limit_start),
            ).fetchone()
            if not warning:
                audit(db, current, "activation_rate", "WARNING", "Repeated failed activation attempts.",
                      peer=peer)
            return failure(429, "rate_limited", "Too many failed activations. Retry in one minute.")
        if activation is None:
            audit(db, current, "activation", "DENIED", "Malformed activation request.", peer=peer)
            return failure(422, "malformed", "Malformed activation request.")
        game = db.execute("SELECT * FROM games WHERE id=?", (activation.game_id,)).fetchone()
        license_row = db.execute("SELECT * FROM licenses WHERE secret_hash=?",
                                 (license_hash(activation.license),)).fetchone()
        license_id = license_row["id"] if license_row else None

        def deny(status, code, detail):
            audit(db, current, "activation", "DENIED", detail,
                  activation.game_id, license_id, peer)
            return failure(status, code, detail)

        if not license_row or license_row["game_id"] != activation.game_id:
            return deny(403, "invalid_license", "License is invalid for this game.")
        if license_row["revoked"]:
            return deny(403, "invalid_license", "License has been revoked.")
        if license_row["expires_at"] is not None and current >= license_row["expires_at"]:
            return deny(403, "invalid_license", "License has expired.")
        if not game or game["package_digest"] != activation.package_digest:
            return deny(403, "wrong_package", "Package digest is not registered for this game.")
        if game["release_at"] is None or current < game["release_at"]:
            return deny(403, "awaiting_release", "Game has not been released.")
        try:
            reference = f"{game['package_digest']}.key"
            if game["content_key_ref"] != reference:
                raise ValueError("The content key reference differs from the package digest.")
            key = state.key_store.load(reference)
        except (OSError, ValueError):
            audit(db, current, "activation", "ERROR", "Registered content key unavailable.",
                  activation.game_id, license_id)
            return failure(503, "unavailable", "Content key is unavailable.")
        grant = Grant(license_id=license_id, game_id=activation.game_id,
                      package_digest=activation.package_digest, challenge=activation.challenge,
                      issued_at=current, expires_at=current + GRANT_SECONDS,
                      grant_id=secrets.token_hex(16), key_sha256=sha256(key))
        response = Authorization(grant=grant, content_key=encode(key),
                                 signature=encode(sign(state.signer, "grant", grant.model_dump())))
        audit(db, current, "activation", "SUCCESS", "Activation authorized.", activation.game_id,
              license_id, peer)
        return response
