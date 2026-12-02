# Security design

## Threat model

The design assumes the publisher's Windows account, signing key, AES store, authoritative clock, TLS CA, and server configuration are trusted. The player starts from an authentic public distribution with the intended publisher public key. The LAN may be monitored or tampered with. The game runs with the player's permissions.

The project protects pre-release confidentiality, blocks key issuance for invalid or revoked licenses, and keeps the source out of the public files. It rejects forged manifests, modified payloads, and old grants presented against a new challenge. Verified HTTPS protects the activation exchange against LAN interception. Changing the player's clock cannot make the server release a key early.

A compromised server, stolen signing key, replaced player trust anchor, shared license, or privileged access to an authorized client falls outside these guarantees. A player who saves a legitimately delivered AES key can reuse it after expiry or revocation. An authorized player can extract memory, reverse-engineer the game, or redistribute plaintext. The service must be reachable for fresh activation. Rate limiting is best-effort per peer IP. Users sharing an IP share its limit, and distributed or IP-changing traffic can bypass that particular control.

## Mechanisms

| Mechanism | What it is and where it runs | Why it is used and what it addresses | Limit |
|---|---|---|---|
| AES-256-GCM | Authenticated symmetric encryption via `AESGCM` in `publisher/crypto.py` and `client/crypto_verifier.py`. Uses a 256-bit key, fresh 96-bit nonce and a 128-bit authentication tag. | Keeps executable Snake unreadable without the key and detects changes to ciphertext, tag or associated metadata. | Anyone with the key can decrypt the payload and construct valid GCM ciphertext. A nonce must never repeat with the same key. |
| ECDSA P-256 | Public-key signatures via `shared/signatures.py`, using the P-256 curve and SHA-256. | The launcher authenticates the signed manifest and grants using the pinned publisher public key. | A stolen signer or substituted trust anchor defeats authenticity. Signatures leave the signed fields readable. |
| SHA-256 | A fixed 256-bit hash in `shared/protocol.py`. Used for ciphertext, public key fingerprints, license secrets and key binding. | Identifies a payload, links the returned key to the signed grant, and avoids storing plaintext license codes. | A bare hash gives no publisher authenticity and reveals guesses for low-entropy inputs. License codes have 160 random bits. |
| TLS | HTTPS via Uvicorn and an httpx SSL context using Windows trust or an explicit CA file. | Authenticates the service hostname/IP and protects the license and AES key in transit. | A compromised endpoint or CA can expose data. TLS does not prevent player-side extraction. |
| Secure RNG | `secrets` generates license codes, challenges, grant IDs and session tokens. `cryptography` generates cryptographic keys. | Prevents practical guessing and reduces replay collisions. Fresh keys and nonces are generated at packaging. | Unpredictability cannot stop disclosure. Snake's food placement uses `random` independently of security. |
| Authentication | Publisher password, random session cookie, and a session-bound CSRF token in `server/security.py` and `server/routes/admin.py`. | Blocks unauthenticated administration and cross-site requests that lack the CSRF token. A license authenticates possession of an entitlement. | A stolen admin session or a shared code can be used by its holder. A code conveys no verified real-world identity. |
| Authorization | `server/routes/activation.py` checks the license, game, package, expiry, revocation, and server release time. | Prevents early or ineligible key issuance. Denials count toward a five-failure, 60-second limit per source IP. | It governs the current key issuance. It cannot revoke a key already obtained. |
| Signatures | ECDSA signs purpose-tagged canonical JSON for the manifest and grant. | Authenticity and integrity cover the package digest, nonce, metadata and authorization context. Distinct purposes prevent cross-use of signed data. | The public key must be authentic. Signing gives no confidentiality. |
| Replay protection | Each launcher attempt generates a new 256-bit challenge, checked against the signed grant. | An earlier grant fails on a different challenge, even within its 60-second lifetime. | The server does not maintain a consumed-challenge ledger. A legitimate holder can request grants again, and possession of the AES key enables offline reuse. |
| Key management | A persistent P-256 private key and per-package AES keys are stored under `private`, using an owner-only Linux mode or a protected Windows ACL on newly created directories. | Keeps both secret types out of the distribution. The signing public key can be shared, and the TLS CA private key stays with the publisher. | Files are recoverable by the publisher account and privileged local processes. There is no HSM or client memory-erasure guarantee. |
| Integrity | Signed ciphertext SHA-256 and AES-GCM tag checks take place before execution. | Rejects transport or storage modification and incorrect metadata or key use. | Publisher-signed code is trusted. The signature does not evaluate code behavior. |
| Confidentiality | AES protects the packaged source and HTTPS protects activation traffic. The launcher keeps decrypted bytes in memory. | Casual inspection of the public package and passive sniffing do not reveal source or key when trust holds. | A debugger or process dump of an authorized machine can recover secrets. Python cannot guarantee their erasure from memory. |

## Hash, signature, and tag

A SHA-256 hash is an unkeyed fingerprint. Comparing it with the digest in a signed manifest links the observed encrypted file to a publisher-approved value. The ECDSA signature uses the publisher's private key and verifies with the matching public key, so it provides authenticity and integrity for the manifest and grant. The GCM tag is checked with the secret AES key and authenticates ciphertext and associated data during decryption. The tag covers the exact game ID, version, and format version that were used for encryption. Ciphertext is confidential because it is encrypted, and the grant travels inside TLS because a signature alone leaves its contents visible.

## Operational boundaries

- Accept the package and CA through a trusted channel. Substituting an entire package and public key can change the launcher's trust anchor.
- The admin service rejects LAN peers and loopback requests using non-loopback Host values. Proxy headers are disabled. The dashboard uses a separate cookie and CSRF token and serves local assets.
- Audit events retain timestamps, reasons, and a masked license reference where available. Validation errors use fixed messages. Activation and admin responses carry `Cache-Control: no-store`.
- A licensed activation runs the authenticated module using a pipe. The process boundary keeps Pygame and Tkinter event loops separate and provides no sandbox against publisher code. Post-release protection is limited once any player gets the key.
