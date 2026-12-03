# SecurePlay DRM

SecurePlay DRM is a Windows university Information Security project for distributing encrypted games before release. The publisher packages standalone Python games and small portable ZIPs, sets independent release schedules, and issues game-specific activation codes. The desktop launcher downloads encrypted packages over HTTPS and decrypts them locally after activation. The browser portal also provides manual downloads. Snake and Pong are included as demonstration games.

## Architecture

| Component | Responsibility |
|---|---|
| Publisher packager | Encrypts a Python or ZIP game, signs the manifest, and wraps the content key |
| Download portal | Lists encrypted packages before and after release and serves an allowlisted ZIP |
| FastAPI and SQLite | Store game and licensing state, enforce release using server UTC, and record audit events |
| Publisher dashboard | Manages release, license creation and revocation, and audit review over loopback |
| Tkinter launcher | Browses the catalog, preloads encrypted games, and verifies authorization before running a selected game |
| Player distribution | Contains the launcher, dependencies list, public verification key, signed manifest, and encrypted module |

The stack uses Python 3.12, uv, FastAPI, Uvicorn, SQLite, httpx, `cryptography`, Tkinter, Pygame, and static HTML, CSS, and JavaScript. AES-256-GCM encrypts the payload. RSA-3072 with OAEP and SHA-256 wraps each 32-byte AES key in publisher storage. ECDSA P-256 with SHA-256 signs manifests and grants. SHA-256 also identifies ciphertext and binds a returned key to its grant. Verified HTTPS protects licenses and keys in transit. mkcert supplies the demonstration TLS certificates.

## Start on Laptop A

Use Windows 10 or 11, Python 3.12 with Tkinter, uv, Git, and mkcert. Open PowerShell in the checkout. If your local PowerShell policy blocks trusted scripts, you can run them in a new process using `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup.ps1`. Replace the script path to run the other project scripts the same way. The bypass applies only to that new process.

```powershell
.\scripts\setup.ps1
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

Set `SECUREPLAY_ADMIN_PASSWORD` to a unique password of at least 16 characters, or supply it through the environment. Use a different, strong RSA passphrase of at least 16 bytes at the hidden terminal prompt. For automation, inject `SECUREPLAY_RSA_PASSPHRASE` into the process environment from a secret manager. Keep it out of `.env`, terminal commands, and the private store. Remember the passphrase separately so you can reopen the RSA key.

For an existing installation, follow [migration](#migrate-an-existing-installation) before starting the upgraded service. For a fresh setup run the commands below. Each package command runs the packager and then registers its output, so expect two prompts unless you supplied the passphrase in the process environment.

```powershell
.\scripts\package_game.ps1 -Game Snake
.\scripts\package_game.ps1 -Game Pong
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

If a build succeeded and registration failed, run `uv run --locked python -m server.main --register distribution/SecurePlay-Distribution` after fixing the cause. Package output directories are immutable once created. If you use a different private store, keep it outside Git and pass matching TLS paths to `run_server.ps1`.

### Publish from the dashboard

In **Publish a game**, enter a title, select a Python script or portable ZIP, provide its relative entry point, and optionally schedule release using Laptop A's local time. Select **Encrypt and Publish**. The service assigns a unique game ID. Choose that game in the dashboard before issuing its license or changing its release time. Each dashboard upload creates a separate game. The existing CLI supports explicit game IDs and a single active build per game.

- A standalone `.py` entry runs in memory and must start under `__main__`. It can use installed dependencies such as Pygame and should carry its own game logic.
- A ZIP can launch a `.py` script with sibling modules or a Windows PE `.exe` with its portable assets. Use forward slashes and exact member names, for example `Game/play.exe`. ZIPs are limited to 32 MiB uploaded, 128 MiB unpacked, and 512 entries. A Python entry is limited to 1 MiB. Encrypted archives, links, traversal paths, case conflicts, special entries, and unsupported compression are rejected.
- The publisher validates uploads without executing them. The launcher verifies the publication and activation, then asks before extracting and running an archive. The temporary directory is cleaned on normal game exit. A forced shutdown can leave files behind.

### Migrate an existing installation

1. Stop the publisher server and packager. Back up the whole `private` directory to an access-controlled location, including the SQLite database and ECDSA key. Keep the original package directories too.
2. Run `uv run --locked python -m publisher.key_store migrate` and supply a new RSA passphrase if setting up RSA for the first time. It creates the protected encrypted RSA PKCS#8 file and replaces each legacy 32-byte AES key file atomically with its verified wrapped form. Names and SQLite references stay the same. Rerun to resume a partial migration using the same passphrase.
3. Restart the service with the same RSA passphrase. Existing format-v1 packages, ECDSA identity, release schedules and licenses remain usable. A pre-upgrade standalone launcher needs to be replaced by a trusted updated player folder to open the new downloads. To build one without replacing your existing Snake registration, run `uv run --locked python -m publisher.package_game --output distribution/SecurePlay-Player`. The player folder contains the updated launcher and the trusted publisher key. Use its **Game catalog** to preload existing published games.
4. To roll back, stop the upgraded server, restore the protected backup and package directories, and use the old software. Keep any new publisher state separately before restoring. Treat the backup as sensitive because it contains legacy plaintext AES keys. The RSA passphrase and key are both needed to recover newly wrapped keys.

## Connect Laptop B

Put both laptops on the same trusted LAN. If Laptop B cannot reach TCP 8443 and Windows Firewall is blocking it, use an elevated PowerShell on A. Use a **Private** network profile. Remove the demo rule after class if you added it.

```powershell
New-NetFirewallRule -DisplayName 'SecurePlay DRM Demo' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8443 -Profile Private -RemoteAddress LocalSubnet
# Cleanup after the demo:
Remove-NetFirewallRule -DisplayName 'SecurePlay DRM Demo'
```

Copy only `distribution/SecurePlay-Distribution` and, separately, the public `private/tls/ca/rootCA.pem` to Laptop B. Verify the CA came from Laptop A through a trusted channel. The CA private key, server key, publisher signing key, database, and content keys stay on Laptop A. Keep the copied CA outside the player folder, for example one directory above it.

On Laptop B, use the publisher's trusted updated player folder. In PowerShell inside that folder run:

```powershell
uv venv --python 3.12
uv pip sync requirements.txt
.\.venv\Scripts\python.exe .\launcher.py --server https://192.168.1.15:8443 --ca ..\rootCA.pem
```

The `--ca` switch trusts this CA for the launcher without changing Windows trust settings. For a Windows trust-store demo, optionally import the verified public CA with `certutil -user -addstore Root ..\rootCA.pem` and omit `--ca`. For a local launcher dry run from the repository, run `.\scripts\run_client.ps1 -Ca private/tls/ca/rootCA.pem`. Use `-DevHttp` on both server and launcher and an explicit `http://127.0.0.1:8443` address only for local development. HTTPS is the default and LAN HTTP is rejected.

In **Game catalog**, choose a game and select **Preload / Download**. The launcher shows received bytes and stores the ZIP under `%LOCALAPPDATA%\SecurePlay\library` after checking the publisher signature and encrypted payload digest. It selects the verified download for you. Choose **Select downloaded game** to reopen a game already on disk. The catalog displays the absolute library path, including its publisher subfolder. Select a downloaded title to **Open Game Folder** in Explorer or **Remove Downloaded Game** from this device. Use **Refresh catalog** to update release status and detect files removed in Explorer, or `--library` to override the library root.

You can still download from `https://192.168.1.15:8443/games` in a browser and use **Open downloaded ZIP** on the activation tab. Newly served ZIPs and newly built standalone folders include `GameLocked.exe`. It displays how to activate the encrypted package in SecurePlay DRM. Use an updated launcher for ZIPs that include this helper. The launcher pins the publisher key distributed with it. When launching from the repository, explicitly supply a trusted PEM using `uv run --locked python -m client.launcher --publisher-key path/to/publisher_public_key.pem`.

On A, generate a license for the selected game and give it to B privately. B tries before release and sees **Awaiting release**. On A, choose **Release Game Now**. B re-enters the code, checks the scrollable Security Inspector, and plays using the existing download. Snake uses the arrow keys, R to restart, and Esc to quit. Pong uses W/S for the left paddle, Up/Down for the right paddle, and Esc to quit. See the [5–8 minute demo](docs/DEMONSTRATION.md).

## Tests and documentation

```powershell
uv run --locked pytest -q
.\scripts\verify_demo.ps1
uv run --locked python -m scripts.benchmark_crypto --output docs/BENCHMARK.md
```

The suite builds temporary packages and databases, issues disposable keys, exercises the activation workflow over a real TLS socket, and runs the Pygame child with SDL's dummy video driver. The demo script runs the relevant scenarios against temporary state.

- [Architecture](docs/ARCHITECTURE.md)
- [Threat model and cryptography](docs/SECURITY.md)
- [Live demonstration](docs/DEMONSTRATION.md)
- [Viva guide](docs/VIVA_GUIDE.md)
- [Measured benchmark report](docs/BENCHMARK.md)

## Threat model and limitations

With a trusted launcher and TLS CA, an uncompromised publisher, and the key kept server-side, SecurePlay blocks pre-release access, invalid key issuance, casual inspection of public files, forged manifests and modified payloads, LAN interception, stale grants presented for new challenges, release bypass via a player clock change, and fresh activation with a revoked code.

A compromised running server can unwrap keys and a stolen signing key defeats publisher authenticity. RSA wrapping protects offline key files while the RSA private key and passphrase stay secure. Portable games run with the player's permissions and should come from publishers they trust. An authorized player can extract memory, save the key or plaintext, share a license, or redistribute a decrypted copy. A player can change the launcher or its trust anchor on a machine they control. Advanced reverse engineering and post-activation key reuse remain possible. Revocation stops later grants. Previously issued keys cannot be retracted. An outage prevents fresh activation. The route's loopback and TLS restrictions assume direct Uvicorn connections and a trusted publisher machine. mkcert is suitable for a controlled demonstration. [mkcert scope](https://github.com/FiloSottile/mkcert#installing-the-ca-on-other-systems)
