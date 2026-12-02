"""Send authenticated source to an isolated Python child through an anonymous pipe."""
import os
import subprocess
import sys

# The command line contains only this fixed bootstrap. The source travels through stdin.
BOOTSTRAP = """
import sys
module = {"__name__": "secureplay_verified_game"}
exec(compile(sys.stdin.buffer.read(), "<authenticated Snake>", "exec"), module)
module["main"]()
"""


def start_game(authenticated_source):
    child = subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", BOOTSTRAP],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        with child.stdin:
            child.stdin.write(authenticated_source)
    except OSError:
        child.terminate()
        child.wait()
        raise
    return child
