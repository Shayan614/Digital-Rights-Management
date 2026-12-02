import json
import secrets

from fastapi.testclient import TestClient

from client.crypto_verifier import read_package, verify_grant
from publisher.generate_keys import protect_directory, write_secret
from publisher.crypto import encrypt_payload
from publisher.generate_keys import signing_key
from publisher.key_store import KeyStore
from shared.protocol import Manifest, encode, sha256
from shared.signatures import fingerprint, public_pem, sign
from server.config import Settings
from server.main import create_app
from server.services.catalog import register


def test_authoritative_release_and_signed_grant(tmp_path):
    public = tmp_path / "dist"
    public.mkdir()
    private = tmp_path / "private"
    settings = Settings(private, private / "test.sqlite", secrets.token_urlsafe(24))
    signer = signing_key(private, create=True)
    metadata = {"game_id": "secureplay-snake", "version": "1.0.0", "format_version": 1}
    source = b"def main(): pass"
    key, nonce, ciphertext = encrypt_payload(source, metadata)
    manifest = Manifest(**metadata, title="Legacy Snake", encryption="AES-256-GCM",
                        nonce=encode(nonce), payload_sha256=sha256(ciphertext), created_at=1700000000,
                        publisher_id=fingerprint(signer.public_key()))
    (public / "manifest.json").write_text(json.dumps(manifest.model_dump()), encoding="utf-8")
    (public / "manifest.sig").write_bytes(sign(signer, "manifest", manifest.model_dump()))
    (public / "publisher_public_key.pem").write_bytes(public_pem(signer.public_key()))
    (public / "game.enc").write_bytes(ciphertext)
    store = private / "content-keys"
    protect_directory(store)
    write_secret(store / f"{manifest.payload_sha256}.key", key)
    key_store = KeyStore(private, secrets.token_bytes(32))
    assert key_store.migrate() == 1
    register(settings, public, key_store)

    server_time = 1800000000
    app = create_app(settings, clock=lambda: server_time, key_store=key_store)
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
