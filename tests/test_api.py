import re
import secrets

from fastapi.testclient import TestClient
import pytest

from server.database import transaction
from server.routes.activation import RATE_FAILURES, RATE_WINDOW
from shared.protocol import iso, sha256


def assert_denial(response, status, code):
    assert response.status_code == status
    assert response.json()["code"] == code
    assert "content_key" not in response.json() and "grant" not in response.json()
    assert response.headers["cache-control"] == "no-store"


def test_license_storage_and_masked_overview(scenario):
    license = scenario.license(owner_label="Laptop B")
    code = license["code"]
    assert re.fullmatch(r"SP(?:-[A-Z2-7]{4}){8}", code)
    with transaction(scenario.settings.database, write=False) as db:
        row = db.execute("SELECT * FROM licenses WHERE id=?", (license["license_id"],)).fetchone()
        assert row["secret_hash"] == sha256(code.encode("ascii"))
        assert row["masked_id"].endswith(code[-4:])
        assert code not in str(dict(row))
    overview = scenario.admin.get("/admin/api/overview")
    assert code not in overview.text and "secret_hash" not in overview.text
    assert overview.json()["games"][0]["counts"] == {"active": 1, "revoked": 0, "total": 1}


@pytest.mark.parametrize("case", ["unknown", "malformed", "revoked", "expired", "wrong_game", "wrong_digest"])
def test_license_denials(scenario, case):
    expiry = iso(scenario.clock() + 60) if case == "expired" else None
    license = scenario.license(expires_at=expiry)
    scenario.release()
    code = license["code"]
    fields = {}
    status, error = 403, "invalid_license"
    if case == "unknown":
        code = "SP" + "-AAAA" * 8
    elif case == "malformed":
        code = "SP-bogus"
        status, error = 422, "malformed"
    elif case == "revoked":
        reply = scenario.admin.post(f"/admin/api/licenses/{license['license_id']}/revoke",
                                    headers=scenario.csrf)
        assert reply.is_success
    elif case == "expired":
        scenario.clock.time += 60
    elif case == "wrong_game":
        fields["game_id"] = "different-game"
    elif case == "wrong_digest":
        fields["package_digest"] = "0" * 64
        error = "wrong_package"
    assert_denial(scenario.activate(code, **fields), status, error)


def test_scheduled_release_boundary(scenario):
    license = scenario.license()
    next_release = scenario.clock() + 30
    response = scenario.admin.post(scenario.endpoint + "/release", headers=scenario.csrf,
                                   json={"release_at": iso(next_release)})
    assert response.is_success
    scenario.clock.time = next_release - 1
    assert_denial(scenario.activate(license["code"]), 403, "awaiting_release")
    scenario.clock.time = next_release
    assert scenario.activate(license["code"]).is_success


def test_rate_limit_counts_malformed_and_expires(scenario):
    license = scenario.license()
    scenario.release()
    for _ in range(RATE_FAILURES):
        assert_denial(scenario.activate("invalid"), 422, "malformed")
    denied = scenario.activate(license["code"])
    assert_denial(denied, 429, "rate_limited")
    assert "retry-after" in denied.headers
    events = scenario.admin.get("/admin/api/overview").json()["events"]
    assert sum(event["event_type"] == "activation_rate" for event in events) == 1
    scenario.clock.time += RATE_WINDOW
    assert scenario.activate(license["code"]).is_success


def test_admin_loopback_auth_csrf_and_proxy_boundary(scenario):
    for path in ["/", "/admin", "/admin/login", "/admin/assets/dashboard.css", "/admin/api/overview"]:
        response = scenario.player.get(path, headers={"X-Forwarded-For": "127.0.0.1",
                                                       "Host": "localhost"})
        assert response.status_code == 403
    remote_login = scenario.player.post("/admin/api/login",
                                        json={"password": scenario.settings.admin_password})
    assert remote_login.status_code == 403
    with TestClient(scenario.app, base_url="https://localhost", client=("127.0.0.1", 1)) as guest:
        assert guest.get("/admin").status_code == 401
        assert guest.get("/admin/api/overview").status_code == 401
        assert guest.post(scenario.endpoint + "/release-now").status_code == 401
        login = guest.post("/admin/api/login", json={"password": "improper"})
        assert login.status_code == 401
    with TestClient(scenario.app, base_url="http://localhost", client=("127.0.0.1", 1)) as http:
        assert http.get("/api/health").status_code == 403
    response = scenario.admin.post(scenario.endpoint + "/release-now")
    assert response.status_code == 403
    response = scenario.admin.post(scenario.endpoint + "/release-now",
                                   headers={"X-CSRF-Token": secrets.token_urlsafe(32)})
    assert response.status_code == 403
    assert scenario.admin.get("/admin").status_code == 200
    assert scenario.admin.post("/admin/api/logout", headers=scenario.csrf).status_code == 200
    assert scenario.admin.get("/admin/api/overview").status_code == 401


def test_secret_redaction(scenario, caplog):
    license = scenario.license()
    code = license["code"]
    leaking_body = {"owner_label": code}
    assert scenario.admin.post(scenario.endpoint + "/licenses", headers=scenario.csrf,
                               json=leaking_body).status_code == 422
    malformed = scenario.activate(code, unexpected="field")
    prerelease = scenario.activate(code)
    scenario.release()
    reply = scenario.activate(code)
    assert reply.is_success
    content_key = reply.json()["content_key"]
    audit = scenario.admin.get("/admin/api/overview")
    for text in (malformed.text, prerelease.text, audit.text, caplog.text):
        assert code not in text and content_key not in text and "PRIVATE KEY" not in text


def test_dev_http_is_loopback_only(scenario):
    from dataclasses import replace

    from server.main import create_app

    app = create_app(replace(scenario.settings, dev_http=True), scenario.clock, key_store=scenario.store)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1)) as local:
        assert local.get("/api/health").is_success
    with TestClient(app, base_url="http://localhost", client=("192.0.2.12", 2)) as remote:
        assert remote.get("/api/health").status_code == 403
