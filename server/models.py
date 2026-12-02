from datetime import datetime
from typing import Annotated

from pydantic import Field, StringConstraints, field_validator

from shared.protocol import WireModel


def as_timestamp(value):
    if value is None:
        return None
    if len(value) > 40:
        raise ValueError("Invalid timestamp")
    moment = datetime.fromisoformat(value)
    if moment.utcoffset() is None or not 1970 <= moment.year <= 9998:
        raise ValueError("Specify a timestamp with a UTC offset.")
    return int(moment.timestamp())


class Login(WireModel):
    password: Annotated[str, Field(min_length=1, max_length=1024)]


class LicenseInput(WireModel):
    owner_label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    expires_at: str | None = None

    @field_validator("expires_at")
    @classmethod
    def validate_expiry(cls, value):
        as_timestamp(value)
        return value


class ReleaseInput(WireModel):
    release_at: str | None

    @field_validator("release_at")
    @classmethod
    def validate_release(cls, value):
        as_timestamp(value)
        return value
