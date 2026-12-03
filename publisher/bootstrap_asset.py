"""The fixed, message-only Windows executable distributed beside game.enc."""
from pathlib import Path

from shared.constants import BOOTSTRAP_NAME, BOOTSTRAP_SHA256, BOOTSTRAP_SIZE
from shared.protocol import sha256

BOOTSTRAP_PATH = Path(__file__).with_name("bootstrap") / BOOTSTRAP_NAME


def bootstrap_bytes():
    data = BOOTSTRAP_PATH.read_bytes()
    if len(data) != BOOTSTRAP_SIZE or sha256(data) != BOOTSTRAP_SHA256:
        raise ValueError("The distributed Game Locked executable failed its integrity check.")
    return data
