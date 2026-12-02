# SecurePlay DRM

SecurePlay DRM is a Windows university Information Security project for distributing a pre-release game. Anyone can copy the encrypted Snake package. The publisher controls when the HTTPS activation service can issue a content key and which licenses qualify. After activation, the launcher verifies the signed authorization and decrypts the executable Snake module in memory.

## Architecture

| Component | Responsibility |
|---|---|
| Publisher packager | Encrypts the Snake module, signs the manifest, and builds the standalone player folder |
| FastAPI and SQLite | Store game and licensing state, enforce release using server UTC, and record audit events |
| Publisher dashboard | Manages release, license creation and revocation, and audit review over loopback |
| Tkinter launcher | Verifies the package, requests and verifies a grant, authenticates the ciphertext, and starts Pygame |
| Player distribution | Contains the launcher, dependencies list, public verification key, signed manifest, and encrypted module |

The stack uses Python 3.12, uv, FastAPI, Uvicorn, SQLite, httpx, `cryptography`, Tkinter, Pygame, and static HTML, CSS, and JavaScript. AES-256-GCM protects the game module, ECDSA P-256 with SHA-256 signs manifests and grants, and SHA-256 identifies ciphertext and binds the key to its grant. mkcert supplies the demonstration TLS certificates.

## Start on Laptop A

Use Windows 10 or 11, Python 3.12 with Tkinter, uv, Git, and mkcert. Open PowerShell in the checkout. If your local PowerShell policy blocks trusted scripts, you can run them in a new process using `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup.ps1`. Replace the script path to run the other project scripts the same way. The bypass applies only to that new process.

```powershell
.\scripts\setup.ps1
Copy-Item .env.example .env
notepad .env
```

Set `SECUREPLAY_ADMIN_PASSWORD` to a unique password of at least 16 characters, or supply it through the environment. Leave the default private store under `private` for the demo. If you already have a default build and its matching local keys, use the registration command below in place of the packaging script.

```powershell
.\scripts\package_game.ps1
Get-NetIPAddress -AddressFamily IPv4 |
  Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
  Format-Table IPAddress, InterfaceAlias
```

Use Laptop A's Wi-Fi or Ethernet IPv4 address in place of the example below. If mkcert is missing, install it with `winget install -e --id FiloSottile.mkcert`, then reopen PowerShell. The following uses a dedicated demo CA and prepares trust for the publisher browser. Keep its private key on Laptop A. [mkcert setup and CA distribution](https://github.com/FiloSottile/mkcert#installing-the-ca-on-other-systems)

```powershell
$PublisherIp = '192.168.1.15'
New-Item -ItemType Directory -Force -Path private/tls | Out-Null
$env:CAROOT = Join-Path $PWD 'private/tls/ca'
mkcert -install
mkcert -cert-file private/tls/server.pem -key-file private/tls/server-key.pem localhost 127.0.0.1 ::1 $PublisherIp $env:COMPUTERNAME
.\scripts\run_server.ps1
```

On Laptop A, open `https://localhost:8443/admin/login` and sign in. The game starts locked. If you package another build, choose a new output directory. Registering a different digest for an existing game resets its release schedule and keeps its game-level licenses.

```powershell
.\scripts\package_game.ps1 -Version 1.0.1 -Output distribution/SecurePlay-1.0.1
```

If the default package folder already exists with its matching local keys, or a build succeeded and registration failed, run `uv run --locked python -m server.main --register distribution/SecurePlay-Distribution`. Package output directories are immutable once created. If you use a different private store, store it outside Git and the distribution and pass matching TLS paths to `run_server.ps1`.

## Connect Laptop B

Put both laptops on the same trusted LAN. If Laptop B cannot reach TCP 8443 and Windows Firewall is blocking it, use an elevated PowerShell on A. Use a **Private** network profile. Remove the demo rule after class if you added it.

```powershell
New-NetFirewallRule -DisplayName 'SecurePlay DRM Demo' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8443 -Profile Private -RemoteAddress LocalSubnet
# Cleanup after the demo:
Remove-NetFirewallRule -DisplayName 'SecurePlay DRM Demo'
```

Copy only `distribution/SecurePlay-Distribution` and, separately, the public `private/tls/ca/rootCA.pem` to Laptop B. Verify the CA came from Laptop A through a trusted channel. The CA private key, server key, publisher signing key, database, and content keys stay on Laptop A. Keep the copied CA outside the player folder, for example one directory above it.

On Laptop B, open PowerShell inside `SecurePlay-Distribution` and run:

```powershell
uv venv --python 3.12
uv pip sync requirements.txt
.\.venv\Scripts\python.exe .\launcher.py --server https://192.168.1.15:8443 --ca ..\rootCA.pem
```

The `--ca` switch trusts this CA for the launcher without changing Windows trust settings. For a Windows trust-store demo, optionally import the verified public CA with `certutil -user -addstore Root ..\rootCA.pem` and omit `--ca`. For a local launcher dry run from the repository, run `.\scripts\run_client.ps1 -Ca private/tls/ca/rootCA.pem`. Use `-DevHttp` on both server and launcher and an explicit `http://127.0.0.1:8443` address only for local development. HTTPS is the default and LAN HTTP is rejected.

On A, generate a license and give it to B privately. B can try before release and see **Awaiting release**. On A, choose **Release Game Now**. B re-enters the code, activates, checks the Security Inspector, and plays Snake with the arrow keys. Use R to restart and Esc to quit. See the [5–8 minute demo](docs/DEMONSTRATION.md) for all scenarios and troubleshooting.

## Tests and documentation

```powershell
uv run --locked pytest -q
.\scripts\verify_demo.ps1
```

The suite builds temporary packages and databases, issues disposable keys, exercises the activation workflow over a real TLS socket, and runs the Pygame child with SDL's dummy video driver. The demo script runs the relevant scenarios against temporary state.

- [Architecture](docs/ARCHITECTURE.md)
- [Threat model and cryptography](docs/SECURITY.md)
- [Live demonstration](docs/DEMONSTRATION.md)
- [Viva guide](docs/VIVA_GUIDE.md)

## Threat model and limitations

With a trusted launcher and TLS CA, an uncompromised publisher, and the key kept server-side, SecurePlay blocks pre-release access, invalid key issuance, casual inspection of public files, forged manifests and modified payloads, LAN interception, stale grants presented for new challenges, release bypass via a player clock change, and fresh activation with a revoked code.

A compromised server or stolen signing key can defeat the publisher's controls. An authorized player can extract memory, save the key or plaintext, share a license, or redistribute a decrypted copy. A player can change the launcher or its trust anchor on a machine they control. Advanced reverse engineering and post-activation key reuse remain possible. Revocation stops later grants. Previously issued keys cannot be retracted. An outage prevents fresh activation. The route's loopback and TLS restrictions assume direct Uvicorn connections and a trusted publisher machine. mkcert is suitable for a controlled demonstration. [mkcert scope](https://github.com/FiloSottile/mkcert#installing-the-ca-on-other-systems)
