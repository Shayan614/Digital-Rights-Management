from pathlib import Path
import shutil
import subprocess
import sys

from publisher.package_game import PLAYER_FILES, ROOT
from shared.constants import BOOTSTRAP_NAME, BOOTSTRAP_SHA256
from shared.protocol import sha256


def test_distribution_allowlist_and_launcher_help(scenario):
    directory = scenario.directory
    public_files = {"game.enc", "manifest.json", "manifest.sig", "publisher_public_key.pem", BOOTSTRAP_NAME}
    assert sha256((directory / BOOTSTRAP_NAME).read_bytes()) == BOOTSTRAP_SHA256
    assert {file.relative_to(directory).as_posix() for file in directory.rglob("*") if file.is_file()} == (
        public_files | {target for _, target in PLAYER_FILES}
    )
    source = (ROOT / "publisher/game_source/snake.py").read_bytes()
    key = scenario.store.load(f"{scenario.manifest.payload_sha256}.key")
    for item in directory.rglob("*"):
        if item.is_file():
            data = item.read_bytes()
            assert b"PRIVATE KEY-----" not in data and source not in data and key not in data
    # Run outside the repo tree's import context, from another working directory.
    standalone = directory.parent / "copied"
    shutil.copytree(directory, standalone)
    result = subprocess.run([sys.executable, "-E", "-B", str(standalone / "launcher.py"), "--help"],
                            cwd=Path(sys.executable).parent, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0 and "--ca" in result.stdout
