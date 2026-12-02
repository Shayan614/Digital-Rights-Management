# SecurePlay Snake

On Windows with Python 3.12 and uv installed, open PowerShell in this folder and run:

```powershell
uv venv --python 3.12
uv pip sync requirements.txt
.\.venv\Scripts\python.exe .\launcher.py
```

Receive the server address, publisher's public CA certificate, and activation code through a trusted channel. Use the CA without changing your trust store by running `.\.venv\Scripts\python.exe .\launcher.py --ca C:\path\rootCA.pem`. You can omit the option if you already trust the CA in Windows. Confirm that the address matches the certificate name or IP.

Enter the HTTPS address and masked-input code. Select **Activate and Play** after the publisher releases the game. Use arrow keys to move, R to restart after a collision, and Esc to quit. The Security Inspector shows the checks completed during activation.

Keep your activation code private. Verify the package's origin with your publisher before launching it.
