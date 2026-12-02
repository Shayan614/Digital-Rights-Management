from pathlib import Path
import secrets

from fastapi.testclient import TestClient

from client.crypto_verifier import read_package, verify_grant
from publisher.generate_keys import protect_directory, write_secret
from publisher.package_game import seal
from server.config import Settings
from server.main import create_app
from server.services.catalog import register


def test_authoritative_release_and_signed_grant(tmp_path):
    public = tmp_path / "dist"
    public.mkdir()
    private = tmp_path / "private"
    settings = Settings(private, private / "test.sqlite", secrets.token_urlsafe(24))
    key, manifest, files = seal(b"def main(): pass", private)
    for name, data in files.items():
        (public / name).write_bytes(data)
    store = private / "content-keys"
    protect_directory(store)
    write_secret(store / f"{manifest.payload_sha256}.key", key)
    register(settings, public)

    server_time = 1800000000
    app = create_app(settings, clock=lambda: server_time)
    with TestClient(app, base_url="https://localhost", client=("127.0.0.1", 1)) as admin:
        assert admin.post("/admin/api/login", json={"password": settings.admin_password}).is_success
        csrf = {"X-CSRF-Token": admin.get("/admin/api/overview").json()["csrf"]}
        endpoint = f"/admin/api/games/{manifest.game_id}"
        license = admin.post(endpoint + "/licenses", json={"owner_label": "Demo"}, headers=csrf).json()
        request = {"license": license["code"], "game_id": manifest.game_id,
                   "package_digest": manifest.payload_sha256, "challenge": secrets.token_hex(32)}
        response = admin.post("/api/activate", json=request)
        assert response.status_code == 403 and response.json()["code"] == "awaiting_release"
        assert "content_key" not in response.json()
        # A player-supplied date is rejected and cannot advance server release time.
        assert admin.post("/api/activate", json={**request, "client_time": server_time + 86400}).status_code == 422
        assert admin.post("/api/activate", json=request).status_code == 403
        assert admin.post(endpoint + "/release-now", headers=csrf).is_success
        response = admin.post("/api/activate", json=request)
        assert response.status_code == 200
        assert verify_grant(read_package(public), response.json(), request["challenge"],
                            clock=lambda: server_time) == key
