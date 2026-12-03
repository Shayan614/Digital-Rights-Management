# Architecture

```mermaid
flowchart LR
  subgraph A["Laptop A · publisher"]
    Source["Standalone Python game or portable ZIP"] --> Pack["Packager"]
    Pack --> Keys["ECDSA signing key and RSA-wrapped AES keys"]
    Pack --> Public["Encrypted package and signed public manifest"]
    Admin["Publisher browser on loopback"] -->|HTTPS and session + CSRF| Server["FastAPI on Uvicorn"]
    Server --> DB[("SQLite catalog, licenses, audit")]
    Server --> Keys
    Public -->|Register verified package locally| Server
  end
  subgraph B["Laptop B · player"]
    Browser["Player download portal"] -->|Optional manual import| Launcher["Tkinter launcher"]
    Launcher -->|Verified encrypted downloads| Library["Local game library"]
    Launcher -->|Verified Python through stdin| Child["Python child"]
    Launcher -->|Confirm and extract verified ZIP| Game["Portable game process"]
  end
  Public -->|Allowlisted HTTPS download| Browser
  Public -->|Catalog and encrypted ZIP via HTTPS| Launcher
  Launcher -->|HTTPS activation| Server
  Server -->|Signed grant and content key over HTTPS| Launcher
```

## Package and registration

The publisher uploads a single Python file or a portable ZIP to a loopback-only authenticated endpoint with CSRF protection. A raw binary upload is read into bounded memory. Python syntax or ZIP entries are validated without executing the game. AES-256-GCM uses a fresh key and 12-byte nonce for each build. Format 2 binds game ID, version, format version, package type, and entry point as associated data. Legacy format 1 retains its original AAD and signed schema.

The ECDSA manifest commits to the immutable metadata, the ciphertext SHA-256 digest and the publisher identity. RSA-3072 OAEP with SHA-256 and MGF1-SHA-256 wraps the 32-byte AES key. The OAEP label binds it to its digest-based key filename. The publisher RSA private key is stored as encrypted PKCS#8 and unlocked with a separate passphrase when the service starts. The signing key is independent.

Dashboard uploads register automatically after packaging, and local demo builds use the registration CLI. Registration checks the manifest signature and payload digest, compares the key fingerprint with the server's signer, and checks the wrapped file's size. The public download route verifies the registered signature and digest, then serves four verification and ciphertext files plus the fixed message-only `GameLocked.exe`. The browser portal and launcher share that route and can download before release. The game ID is the catalog key, and each game has one current encrypted payload. Registering the same digest preserves the release schedule. Registering a new digest resets it and retains licenses for that game ID.

## License and release state

The admin browser authenticates with the configured password. A successful login establishes a time-limited session via an HttpOnly, SameSite=Strict cookie with Secure set over HTTPS. State-changing authenticated endpoints require a separate session-bound CSRF token. The admin paths accept actual loopback peers and loopback Host names. Uvicorn ignores proxy headers.

The admin issues a license for a game ID. SQLite stores its SHA-256, last-four masked display identifier, owner label, and lifecycle timestamps. The code is shown in the creation response and cleared from the dashboard on dismissal or navigation. Expired and revoked licenses fail future requests. The game starts with a null release timestamp. The publisher can schedule a time with an offset or set the timestamp to server UTC immediately. Server authorization compares integer UTC seconds inside the same SQLite write transaction that evaluates rate limits and records the outcome.

```mermaid
sequenceDiagram
    participant A as Publisher browser
    participant L as Player launcher
    participant S as Activation service
    participant D as SQLite and key store
    L->>L: Verify publisher signature and ciphertext digest
    L->>L: Generate 32-byte random challenge
    L->>S: HTTPS POST license, game, digest, challenge
    S->>D: Check rate, license, package and server release time
    alt Denied
        S->>D: Record reason with license reference when known
        S-->>L: Generic failure or actionable status
    else Released and eligible
        S->>D: Read and RSA-unwrap content key, then record authorization
        S-->>L: Signed short-lived grant and content key
        L->>L: Check signature, challenge, package, expiry and key digest
        L->>L: Authenticate and decrypt ciphertext with AES-GCM
        L->>L: Pipe Python source or confirm and extract bounded game ZIP
    end
    opt Publisher releases the game
        A->>S: HTTPS release request with cookie and CSRF token
        S->>D: Set release timestamp using server UTC
    end
```

## Wire and execution boundaries

JSON model fields are strict and unknown fields are rejected. Signed documents use sorted keys with compact ASCII JSON and a purpose field that distinguishes manifests from grants. The grant includes license ID, game ID, package digest, challenge, issued and expiry times, random grant ID, and key SHA-256. The grant lasts 60 seconds. The launcher allows up to five seconds of future-issued timestamp skew and requires that its check occur before expiry.

The launcher streams downloads into temporary files and reports bytes received. It checks the pinned ECDSA key, signed ciphertext digest, and the catalog game ID, version and digest before renaming the ZIP into the local library. Legacy ZIPs and folder selection remain supported. The library stores encrypted files and is namespaced by the trusted publisher fingerprint. The Windows helper is a fixed message-only binary, checked independently of the signed game manifest. The launcher never runs that helper. It handles verification and decryption on a worker thread. Authenticated standalone Python bytes go over stdin to a fixed Python bootstrap. For a verified portable ZIP, the player confirms launch before the launcher writes bounded files, starts the specified entry in a fresh temporary directory, and cleans up on normal exit. No client key or grant file is created. The child separates GUI event loops and runs with the player's permissions.
