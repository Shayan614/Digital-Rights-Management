"""Wire encoding shared by publisher, server, and standalone launcher."""
import base64
from datetime import UTC, datetime
import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return base64.b64encode(data).decode("ascii")


def decode(value, size):
    data = base64.b64decode(value, validate=True)
    if len(data) != size or encode(data) != value:
        raise ValueError("Invalid binary field")
    return data


def now():
    return int(datetime.now(UTC).timestamp())


def iso(timestamp):
    return datetime.fromtimestamp(timestamp, UTC).isoformat() if timestamp is not None else None


GameID = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Challenge = Digest
Version = Annotated[str, Field(pattern=r"^[0-9A-Za-z][0-9A-Za-z._-]{0,31}$")]
LicenseCode = Annotated[str, Field(pattern=r"^SP(?:-[A-Z2-7]{4}){8}$", min_length=42, max_length=42)]
Identifier = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class WireModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Manifest(WireModel):
    game_id: GameID
    title: Annotated[str, Field(min_length=1, max_length=80)]
    version: Version
    format_version: Literal[1]
    encryption: Literal["AES-256-GCM"]
    nonce: Annotated[str, Field(min_length=16, max_length=16)]
    payload_sha256: Digest
    created_at: int
    publisher_id: Digest


class Activation(WireModel):
    license: LicenseCode
    game_id: GameID
    package_digest: Digest
    challenge: Challenge


class Grant(WireModel):
    license_id: Identifier
    game_id: GameID
    package_digest: Digest
    challenge: Challenge
    issued_at: int
    expires_at: int
    grant_id: Identifier
    key_sha256: Digest


class Authorization(WireModel):
    grant: Grant
    signature: Annotated[str, Field(min_length=1, max_length=128)]
    content_key: Annotated[str, Field(min_length=44, max_length=44)]


def aad(metadata):
    return canonical({field: metadata[field] for field in ("game_id", "version", "format_version")})
