from dataclasses import dataclass
from pathlib import Path
import secrets

from fastapi.testclient import TestClient
import pytest

from publisher.key_store import KeyStore
from publisher.package_game import build_package
from server.config import Settings
from server.main import create_app
from server.services.catalog import register
from shared.protocol import now

SOURCE = Path(__file__).resolve().parents[1] / "publisher/game_source/snake.py"


@dataclass
class Clock:
    time: int

    def __call__(self):
        return self.time


@pytest.fixture
def scenario(tmp_path):
    directory = tmp_path / "public"
    private = tmp_path / "private"
    settings = Settings(private, private / "test.sqlite", secrets.token_urlsafe(24))
    store = KeyStore(private, secrets.token_bytes(32))
    manifest = build_package(SOURCE, directory, private, store=store)
    register(settings, directory, store)
    clock = Clock(now())
    app = create_app(settings, clock, key_store=store)
    with (
        TestClient(app, base_url="https://localhost", client=("127.0.0.1", 1234)) as admin,
        TestClient(app, base_url="https://publisher.test", client=("192.0.2.12", 5678)) as player,
    ):
        response = admin.post("/admin/api/login", json={"password": settings.admin_password})
        assert response.status_code == 200
        csrf = {"X-CSRF-Token": admin.get("/admin/api/overview").json()["csrf"]}
        yield Scenario(settings, directory, manifest, clock, admin, player, csrf, app, store)


@dataclass
class Scenario:
    settings: Settings
    directory: Path
    manifest: object
    clock: Clock
    admin: TestClient
    player: TestClient
    csrf: dict
    app: object
    store: KeyStore

    @property
    def endpoint(self):
        return f"/admin/api/games/{self.manifest.game_id}"

    def license(self, **fields):
        response = self.admin.post(self.endpoint + "/licenses", headers=self.csrf,
                                   json={"owner_label": "Student", **fields})
        assert response.status_code == 200
        return response.json()

    def release(self):
        response = self.admin.post(self.endpoint + "/release-now", headers=self.csrf)
        assert response.status_code == 200
        return response.json()

    def activate(self, code, **fields):
        return self.player.post("/api/activate", json=self.activation(code, **fields))

    def activation(self, code, **fields):
        return {"license": code, "challenge": secrets.token_hex(32),
                "game_id": self.manifest.game_id, "package_digest": self.manifest.payload_sha256,
                **fields}
