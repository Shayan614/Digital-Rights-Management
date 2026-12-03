"""Verified HTTP transport and launcher activation workflow."""
import ipaddress
from pathlib import Path
import secrets
import ssl
from urllib.parse import urlsplit

import httpx

from client.crypto_verifier import decrypt_payload, ignore_check, read_package, verify_grant
from shared.protocol import Activation


class ConnectionFailed(Exception):
    pass


class ActivationDenied(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def server_url(address, dev_http=False):
    try:
        parsed = urlsplit(address.strip())
        port = parsed.port
        if not parsed.hostname or parsed.username is not None or parsed.password is not None:
            raise ValueError
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment or port == 0:
            raise ValueError
        if parsed.scheme == "http" and dev_http:
            try:
                local = ipaddress.ip_address(parsed.hostname).is_loopback
            except ValueError:
                local = parsed.hostname == "localhost"
            if local:
                return parsed.geturl().rstrip("/")
        if parsed.scheme == "https":
            return parsed.geturl().rstrip("/")
    except ValueError:
        pass
    raise ConnectionFailed("Enter an HTTPS server address with its port.")


def connect(address, ca: Path | None = None, dev_http=False):
    url = server_url(address, dev_http)
    try:
        # System trust includes Windows roots. An explicit CA file scopes trust to that CA.
        context = ssl.create_default_context(cafile=str(ca) if ca else None)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        return httpx.Client(base_url=url, verify=context, trust_env=False, follow_redirects=False,
                            timeout=8)
    except (OSError, ValueError, httpx.InvalidURL) as exc:
        raise ConnectionFailed("Could not configure the server address or trusted CA.") from exc


def request(client, method, path, report, **kwargs):
    try:
        response = client.request(method, path, **kwargs)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        report("TLS", "Connection or verification failed")
        raise ConnectionFailed("Could not connect with the configured trust and address.") from exc
    report_transport(client, report)
    try:
        data = response.json()
    except (ValueError, UnicodeError):
        raise ConnectionFailed("The server returned an unexpected response.") from None
    if not isinstance(data, dict):
        raise ConnectionFailed("The server returned an unexpected response.")
    return response.status_code, data


def report_transport(client, report):
    report("TLS", "Certificate and hostname verified" if client.base_url.scheme == "https"
           else "DEV ONLY • loopback HTTP")


def check_connection(address, ca=None, dev_http=False, report=ignore_check):
    with connect(address, ca, dev_http) as client:
        status, data = request(client, "GET", "/api/health", report)
        if status != 200 or data.get("status") != "ready":
            raise ConnectionFailed("SecurePlay activation service is unavailable.")


def activate(directory, address, license_code, ca=None, dev_http=False, report=ignore_check,
             clock=None):
    return unlock_game(directory, address, license_code, ca, dev_http, report, clock)[1]


def unlock_game(path, address, license_code, ca=None, dev_http=False, report=ignore_check, clock=None,
                trusted_publisher=None):
    package = read_package(path, report, trusted_publisher)
    challenge = secrets.token_hex(32)
    try:
        activation = Activation(license=license_code.strip().upper(), game_id=package.manifest.game_id,
                                package_digest=package.digest, challenge=challenge)
    except ValueError:
        report("License status", "Invalid format")
        raise ActivationDenied("malformed", "Enter the activation code supplied by the publisher.") from None
    with connect(address, ca, dev_http) as client:
        status, data = request(client, "POST", "/api/activate", report, json=activation.model_dump())
    if status != 200:
        code = data.get("code")
        if status == 403 and code == "awaiting_release":
            report("License status", "Accepted by server")
            report("Release status", "Awaiting release")
            raise ActivationDenied(code, "The publisher has not released this game yet.")
        if status in {403, 422} and code in ("invalid_license", "malformed"):
            report("License status", "Rejected by server")
            raise ActivationDenied(code, "The server rejected this activation code.")
        if status == 403 and code == "wrong_package":
            raise ActivationDenied(code, "This package is not registered on the server.")
        if status == 429 and code == "rate_limited":
            raise ActivationDenied(code, "Too many failed attempts. Retry in one minute.")
        raise ConnectionFailed("The server could not authorize the request.")
    options = {"clock": clock} if clock else {}
    key = verify_grant(package, data, challenge, report, **options)
    report("License status", "Authorized")
    report("Release status", "Released")
    return package.manifest, decrypt_payload(package, key, report)
