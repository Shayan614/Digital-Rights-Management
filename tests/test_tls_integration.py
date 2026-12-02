from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
import socket
from subprocess import TimeoutExpired
from threading import Thread
from time import monotonic, sleep

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
import httpx
import pytest
import uvicorn

from client.crypto_verifier import PackageError
from client.drm_client import ActivationDenied, ConnectionFailed, activate, check_connection, server_url
from client.game_loader import start_game

SNAKE = Path(__file__).resolve().parents[1] / "publisher/game_source/snake.py"


def make_tls_files(directory):
    ca_key = ec.generate_private_key(ec.SECP256R1())
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    current = datetime.now(UTC)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Disposable SecurePlay test CA")])
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])

    def certificate(name):
        return (x509.CertificateBuilder().issuer_name(ca_name).subject_name(name)
                .serial_number(x509.random_serial_number())
                .not_valid_before(current - timedelta(minutes=1))
                .not_valid_after(current + timedelta(hours=1)))

    ca = (certificate(ca_name).public_key(ca_key.public_key())
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(True, False, False, False, False, True, True, False, False),
                         critical=True)
          .sign(ca_key, hashes.SHA256()))
    leaf = (certificate(leaf_name).public_key(leaf_key.public_key())
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .sign(ca_key, hashes.SHA256()))

    ca_path, cert, key = (directory / name for name in ("ca.pem", "cert.pem", "key.pem"))
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    cert.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(leaf_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    return ca_path, cert, key


@contextmanager
def https_service(app, cert, key):
    listener = socket.socket()
    with listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", proxy_headers=False,
                                               ssl_certfile=str(cert), ssl_keyfile=str(key)))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 10
            while not server.started and thread.is_alive() and monotonic() < deadline:
                sleep(0.02)
            assert server.started, "HTTPS server did not start"
            yield port
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()


def test_address_policy():
    assert server_url("https://localhost:8443/") == "https://localhost:8443"
    assert server_url("http://127.0.0.1:8443", dev_http=True) == "http://127.0.0.1:8443"
    for address in ("http://localhost:8443", "https://user:secret@localhost:8443", "https://localhost/api"):
        with pytest.raises(ConnectionFailed):
            server_url(address)
    with pytest.raises(ConnectionFailed):
        server_url("http://192.0.2.12:8443", dev_http=True)


def test_tls_activation_end_to_end(scenario, tmp_path, monkeypatch):
    ca, cert, key = make_tls_files(tmp_path)
    with https_service(scenario.app, cert, key) as port:
        url = f"https://localhost:{port}"
        with pytest.raises(ConnectionFailed):
            check_connection(url)
        with pytest.raises(ConnectionFailed):
            check_connection(f"https://127.0.0.1:{port}", ca)
        with pytest.raises(httpx.HTTPError):
            httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=3, trust_env=False)
        check_connection(url, ca)

        license = scenario.license()
        code = license["code"]
        checks = {}
        with pytest.raises(ActivationDenied) as denied:
            activate(scenario.directory, url, code, ca,
                     report=checks.__setitem__, clock=lambda: scenario.clock() + 86400)
        assert denied.value.code == "awaiting_release"
        assert "GCM tag" not in checks
        assert checks["TLS"] == "Certificate and hostname verified"

        scenario.release()
        checks.clear()
        source = activate(scenario.directory, url, code, ca,
                          report=checks.__setitem__, clock=scenario.clock)
        assert source == SNAKE.read_bytes()
        assert checks["Challenge validation"] == "Verified"
        assert checks["GCM tag"] == "Verified"
        assert checks["Decrypted in memory"] == "Yes"

        monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
        monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
        game = start_game(source)
        try:
            with pytest.raises(TimeoutExpired):
                game.wait(timeout=2)
        finally:
            game.terminate()
            game.wait(timeout=10)

        payload = scenario.directory / "game.enc"
        encrypted = payload.read_bytes()
        payload.write_bytes(encrypted[:-1] + bytes([encrypted[-1] ^ 1]))
        with pytest.raises(PackageError):
            activate(scenario.directory, url, code, ca, clock=scenario.clock)
        payload.write_bytes(encrypted)
        response = scenario.admin.post(f"/admin/api/licenses/{license['license_id']}/revoke",
                                       headers=scenario.csrf)
        assert response.is_success
        with pytest.raises(ActivationDenied) as revoked:
            activate(scenario.directory, url, code, ca, clock=scenario.clock)
        assert revoked.value.code == "invalid_license"


def test_encrypted_payload_cannot_compile(scenario):
    ciphertext = (scenario.directory / "game.enc").read_bytes()
    with pytest.raises(SyntaxError):
        compile(ciphertext, "game.enc", "exec")
