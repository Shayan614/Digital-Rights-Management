"""Run locally authenticated games in an isolated Python child or a private temp directory."""
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from shared.archives import process_game_zip

# The command line contains a fixed bootstrap. Python source travels only through stdin.
LEGACY_BOOTSTRAP = """
import sys
module = {"__name__": "secureplay_verified_game"}
exec(compile(sys.stdin.buffer.read(), "<authenticated game>", "exec"), module)
module["main"]()
"""

SCRIPT_BOOTSTRAP = """
import sys
exec(compile(sys.stdin.buffer.read(), "<authenticated game>", "exec"),
     vars(sys.modules["__main__"]))
"""

ARCHIVE_BOOTSTRAP = """
import runpy
from pathlib import Path
import sys
entry = sys.argv.pop(1)
sys.argv[0] = entry
sys.path.insert(0, str(Path(entry).parent))
runpy.run_path(entry, run_name="__main__")
"""


def launch(command, **kwargs):
    return subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0, **kwargs,
    )


def start_game(authenticated_source, legacy=True):
    child = launch([sys.executable, "-I", "-B", "-c",
                    LEGACY_BOOTSTRAP if legacy else SCRIPT_BOOTSTRAP], stdin=subprocess.PIPE)
    try:
        with child.stdin:
            child.stdin.write(authenticated_source)
    except BrokenPipeError:
        if child.wait() != 0:
            raise
    except OSError:
        child.terminate()
        child.wait()
        raise
    return child


@dataclass
class ArchiveGame:
    process: subprocess.Popen
    temporary: TemporaryDirectory

    def wait(self, timeout=None):
        result = self.process.wait(timeout=timeout)
        self.temporary.cleanup()
        return result

    def poll(self):
        status = self.process.poll()
        if status is not None:
            self.temporary.cleanup()
        return status


def start_archive(authenticated_source, entry):
    if Path(entry).suffix.lower() == ".exe" and os.name != "nt":
        raise OSError("Windows is required to run this game.")
    temporary = TemporaryDirectory(prefix="secureplay-game-")
    try:
        directory = Path(temporary.name)
        target = process_game_zip(authenticated_source, entry, directory)
        command = ([str(target)] if target.suffix.lower() == ".exe" else
                   [sys.executable, "-I", "-B", "-c", ARCHIVE_BOOTSTRAP, str(target)])
        return ArchiveGame(launch(command, stdin=subprocess.DEVNULL, cwd=target.parent), temporary)
    except BaseException:
        temporary.cleanup()
        raise
