from dataclasses import dataclass
import ipaddress
import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    private: Path
    database: Path
    admin_password: str
    dev_http: bool = False

    @classmethod
    def from_env(cls, dev_http=False):
        private = private_directory()
        database = private / "secureplay.sqlite"
        password = setting("SECUREPLAY_ADMIN_PASSWORD", "")
        if len(password) < 16:
            raise ValueError("Set SECUREPLAY_ADMIN_PASSWORD to at least 16 characters.")
        return cls(private, database, password, dev_http)


def setting(name, default):
    return os.getenv(name, dotenv_values(ROOT / ".env").get(name) or default)


def private_directory():
    return ROOT / setting("SECUREPLAY_PRIVATE", "private")


def is_loopback(host):
    try:
        address = ipaddress.ip_address(host)
        return (getattr(address, "ipv4_mapped", None) or address).is_loopback
    except ValueError:
        return False
