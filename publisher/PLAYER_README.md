# SecurePlay Player

This standalone folder contains the launcher and one demo package. Receive the launcher and its
publisher verification key through a trusted publisher channel. Keep the verification PEM in this
folder. Obtain the publisher's public TLS CA certificate separately.

On Windows with Python 3.12 and uv, open PowerShell here:

```powershell
uv venv --python 3.12
uv pip sync requirements.txt
.\.venv\Scripts\python.exe .\launcher.py --server https://192.168.1.15:8443 --ca ..\rootCA.pem
```

Use the publisher's actual address. If you already trust the CA in Windows, omit `--ca`.
In **Game catalog**, select a game and choose **Preload / Download**. The launcher checks the package
against the publisher key beside it and opens the activation tab after verification. You can also
use **Select downloaded game** to reopen a verified download. Downloads live under
`%LOCALAPPDATA%\SecurePlay\library` unless you pass a different `--library` path.

Manual import remains available under **Open downloaded ZIP**. The browser portal is at
`https://192.168.1.15:8443/games`. The optional `GameLocked.exe` in new packages displays
instructions for opening the encrypted game in SecurePlay.

Enter the game-specific activation code. The publisher must release that game before you can play.
A regular Python script runs in memory. A portable ZIP prompts for confirmation and is extracted
temporarily after cryptographic checks. Portable games run with your ordinary Windows user permissions.

Snake uses the arrow keys, R to restart, and Esc to quit. Pong uses W/S and the Up/Down arrows;
Esc quits. The scrollable Security Inspector shows current verification results.
