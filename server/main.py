"""Start SecurePlay with TLS, or explicitly opt into loopback-only development HTTP."""
import argparse
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
import uvicorn

from publisher.generate_keys import signing_key
from publisher.key_store import KeyStore, passphrase_from_terminal
from server.config import Settings, is_loopback
from server.database import initialize
from server.routes import activation, admin, portal
from server.security import Sessions
from server.services.catalog import register
from shared.constants import DEFAULT_PORT
from shared.protocol import now


def create_app(settings, clock=now, *, key_store):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.clock = clock
    app.state.sessions = Sessions()
    app.state.key_store = key_store
    app.state.signer = signing_key(settings.private, create=True)
    initialize(settings.database)

    @app.middleware("http")
    async def security_boundary(request, call_next):
        local = request.client is not None and is_loopback(request.client.host)
        if request.url.scheme != "https" and (not settings.dev_http or not local):
            response = JSONResponse({"detail": "HTTPS is required."}, status_code=403)
        elif (request.url.path == "/" or request.url.path.startswith("/admin")) and (
            not local or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
        ):
            response = JSONResponse({"detail": "Admin access is restricted to loopback."}, status_code=403)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def bad_input(request, exc):
        return JSONResponse({"detail": "Invalid request fields."}, status_code=422)

    @app.get("/")
    def index():
        return RedirectResponse("/admin/login")

    app.include_router(activation.router)
    app.include_router(admin.router)
    app.include_router(portal.router)
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--register", type=Path)
    parser.add_argument("--host")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--cert", type=Path)
    parser.add_argument("--tls-key", type=Path)
    parser.add_argument("--dev-http", action="store_true")
    args = parser.parse_args()
    try:
        settings = Settings.from_env(args.dev_http)
        key_store = KeyStore(settings.private, passphrase_from_terminal())
    except ValueError as exc:
        parser.error(str(exc))
    if args.register:
        try:
            manifest = register(settings, args.register, key_store)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(f"Registered {manifest.title} {manifest.version}.")
        return
    host = args.host or ("127.0.0.1" if args.dev_http else "0.0.0.0")
    if args.dev_http:
        if not is_loopback(host) or args.cert or args.tls_key:
            parser.error("Dev HTTP is limited to a loopback bind without TLS options.")
        print("DEV ONLY: HTTP loopback mode.")
    elif not (args.cert and args.tls_key and args.cert.is_file() and args.tls_key.is_file()):
        parser.error("HTTPS requires an existing certificate and TLS private key.")
    uvicorn.run(create_app(settings, key_store=key_store), host=host, port=args.port, proxy_headers=False,
                access_log=False, ssl_certfile=str(args.cert) if args.cert else None,
                ssl_keyfile=str(args.tls_key) if args.tls_key else None)


if __name__ == "__main__":
    main()
