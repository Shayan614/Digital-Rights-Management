# Two-laptop demonstration

Allow 5–8 minutes after installation. Laptop A runs the publisher on Windows 10 or 11. Laptop B has the player folder, Python 3.12, and uv. Both are on the same LAN. The commands below assume the example publisher IP is `192.168.1.15`. Substitute the IPv4 address shown on A and included in the mkcert certificate.

## Before presenting

1. On A, complete the [setup and TLS instructions](../README.md), then sign in at `https://localhost:8443/admin/login`. Keep the bundled Snake build for the tamper examples. Publish Pong from **Publish a game** using `publisher/game_source/pong.py` with entry point `pong.py` and a future release date. The CLI can also register bundled Pong. Use one Pong catalog entry for the demo.
2. On B, copy the player folder and the verified public CA file beside it. In PowerShell inside the player folder, run the following. **Check connection** should report that the service is reachable. Open the Security Inspector.

   ```powershell
   uv venv --python 3.12
   uv pip sync requirements.txt
   .\.venv\Scripts\python.exe .\launcher.py --server https://192.168.1.15:8443 --ca ..\rootCA.pem
   ```

3. On B, open `https://192.168.1.15:8443/games` in a browser that trusts the demo CA. Download Pong while its status is **Scheduled** and open it with **Open downloaded ZIP**. On A, generate Pong and Snake licenses. Share them privately and dismiss the full code before presenting. Use the same downloaded ZIP after release.

## Live script

| Time | Laptop and action | Expected result |
|---|---|---|
| 0:00 | B. Run the encrypted file as Python using the command below. Inspect the player folder. | Python rejects the encrypted module. Snake does not launch. |
| 0:30 | B. In the imported Pong package, enter Snake's license or an unissued sample below. | **Invalid license**, with verified TLS and a server rejection in the inspector. |
| 1:00 | B. Enter the Pong license and select **Activate and Play**. | **Awaiting release**. The release check records a denial and the GCM check remains pending. |
| 1:30 | B. Demonstrate the clock boundary with the test command below, or briefly advance B's clock and restore it after retrying. Check A's audit after refreshing. | An altered player clock cannot authorize release. If the clock breaks certificate validity, TLS fails before activation. |
| 2:15 | A. Select **Release Game Now** and confirm. B. Re-enter the valid code and activate. | **Game unlocked**. The inspector shows verified TLS, package signature and integrity, challenge, grant, and GCM tag. Play Pong with W/S and the Up/Down arrows. Press Esc to exit. Scroll to see the game identity and RSA storage policy. |
| 3:15 | B. Launch from a tampered copy using the commands below. | **Package verification failed**, signature verified and payload integrity failed. Run the isolated GCM tag test on A. |
| 4:15 | A. Revoke the issued license and confirm. B. Reopen the original Pong download, re-enter the code and activate. | **Invalid license**. A's refreshed audit identifies the revoked license by its masked identifier. |
| 5:00 | A. Run the stale-grant and forged-manifest tests. Optionally open a forged copy on B. | The valid grant from an earlier challenge fails. The changed manifest fails ECDSA verification. |
| 6:00 | B. Visit `https://192.168.1.15:8443/admin/login` from a browser that trusts the demo CA. | The LAN peer receives HTTP 403. Check A's overview and audit. |

For an optional ZIP demo, run `Compress-Archive -LiteralPath publisher/game_source/pong.py -DestinationPath $env:TEMP/secureplay-pong.zip` on A. Upload it with entry `pong.py`, release it with a new license, and show that B must confirm extraction after cryptographic verification. To present the measured timings, open the [benchmark report](BENCHMARK.md).

The server applies a five-failed-attempt limit in 60 seconds per IP. If you reach it, allow a minute for those attempts to age out. Revocation and release changes govern subsequent activations. Any key saved from an earlier activation remains usable on its ciphertext.

### Commands for the failure cases

Laptop B, in the clean player folder:

```powershell
.\.venv\Scripts\python.exe .\game.enc
'SP' + ('-AAAA' * 8)
```

Paste the unissued sample value into the launcher. For the tampered copy, use a fresh sibling path:

```powershell
Copy-Item . ..\SecurePlay-Tampered -Recurse
# Reuse the clean Python environment and send only the copied ciphertext through this edit.
.\.venv\Scripts\python.exe -c "from pathlib import Path; p=Path('../SecurePlay-Tampered/game.enc'); b=p.read_bytes(); p.write_bytes(bytes([b[0]^1])+b[1:])"
.\.venv\Scripts\python.exe ..\SecurePlay-Tampered\launcher.py --server https://192.168.1.15:8443 --ca ..\rootCA.pem
```

For a forged copy on B, again start from the clean folder:

```powershell
Copy-Item . ..\SecurePlay-Forged -Recurse
.\.venv\Scripts\python.exe -c "import json; from pathlib import Path; p=Path('../SecurePlay-Forged/manifest.json'); m=json.loads(p.read_bytes()); m['version']='999.0'; p.write_text(json.dumps(m),encoding='utf-8')"
.\.venv\Scripts\python.exe ..\SecurePlay-Forged\launcher.py --server https://192.168.1.15:8443 --ca ..\rootCA.pem
```

Laptop A, from the repository. These use disposable keys and databases. They cover the forward-shifted player clock, GCM tag corruption, stale-grant rejection, and manifest forgery:

```powershell
uv run --locked pytest -q tests/test_release.py tests/test_tls_integration.py
uv run --locked pytest -q 'tests/test_crypto.py::test_aes_authentication_rejects_changes[tag]'
uv run --locked pytest -q 'tests/test_grant.py::test_grant_rejects_faults[stale_challenge]' 'tests/test_crypto.py::test_modified_package_is_rejected[manifest.json]'
.\scripts\verify_demo.ps1
```

To change B's clock manually, record its current settings, open Windows **Settings → Time & language → Date & time**, temporarily disable **Set time automatically**, advance by one day, and retry before release. Restore automatic time, select **Sync now**, and verify the clock before the post-release attempt. Use the isolated test if date changes require unavailable administrator permission or may disrupt other work.

## Troubleshooting

- **Connection fails**. On B run `Test-NetConnection 192.168.1.15 -Port 8443`. Check A's IPv4 address, server startup, network profile, Windows Firewall, and Wi-Fi client isolation. The [README](../README.md#connect-laptop-b) has a Private-profile firewall command.
- **Certificate error**. Pass the public `rootCA.pem` from A using `--ca`. Confirm the address is included in the leaf certificate's DNS or IP SAN and both clocks are in range. Regenerate A's leaf certificate after an address change.
- **Dashboard returns 403**. Browse from A using `https://localhost:8443/admin/login`. LAN access to admin paths is denied by design.
- **License rejected after release**. Check expiry, revocation, the registered version, and the audit. A rebuilt game uses a new ciphertext digest and starts locked.
- **Tkinter or Pygame fails**. Verify the player uses the Python 3.12 environment that installed `requirements.txt`. The standard Windows CPython install includes Tcl/Tk. Test `.\.venv\Scripts\python.exe -m tkinter` and check the launcher after the child exits.
- **Inspector reports an expired grant**. Restore automatic time on B and retry. Grant freshness uses B's clock. Release authorization uses A's clock.
