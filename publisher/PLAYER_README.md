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

Use the publisher's actual address. If you already trust the CA in Windows, omit `--ca`. Browse to
`https://192.168.1.15:8443/games` using a browser that trusts the CA and download the desired package.
In the launcher, select **Open downloaded ZIP**, or choose **Open package folder** for a demo folder.
The launcher checks the package against the publisher key next to the launcher.

Enter the game-specific activation code. The publisher must release that game before you can play.
A regular Python script runs in memory. A portable ZIP prompts for confirmation and is extracted
temporarily after cryptographic checks. Portable games run with your ordinary Windows user permissions.

Snake uses the arrow keys, R to restart, and Esc to quit. Pong uses W/S and the Up/Down arrows;
Esc quits. The scrollable Security Inspector shows current verification results.
