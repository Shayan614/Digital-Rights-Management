# Architecture

```mermaid
flowchart LR
  subgraph A["Laptop A · publisher"]
    Snake["Snake source"] --> Pack["Packager"]
    Pack --> Keys["Owner-only signing and content key store"]
    Pack --> Public["Standalone encrypted distribution"]
    Admin["Publisher browser on loopback"] -->|HTTPS and session + CSRF| Server["FastAPI on Uvicorn"]
    Server --> DB[("SQLite catalog, licenses, audit")]
    Server --> Keys
    Public -->|Register verified package locally| Server
  end
  subgraph B["Laptop B · player"]
    Launcher["Tkinter launcher"] -->|Verified source through stdin| Child["Python child running Pygame"]
  end
  Public -->|Copy public files| Launcher
  Launcher -->|HTTPS activation| Server
  Server -->|Signed grant and content key over HTTPS| Launcher
```

## Package and registration

The packager creates or loads a persistent P-256 signing key. It uses a newly generated 256-bit AES key and 12-byte nonce per build, and binds game ID, version, and format version as AES-GCM associated data. Its manifest records title, creation time as Unix seconds, encrypted payload SHA-256, encoded nonce, and the publisher ID derived from SHA-256 of the DER public key. A detached ECDSA signature covers the manifest. A staging folder is populated from an explicit player file allowlist before it is published. The AES key is addressed by ciphertext digest in the private store.

The publisher registers the output using the local CLI. Registration checks the manifest signature and payload digest, checks the publisher fingerprint against the server's private signer, and confirms that the referenced key exists with the expected length. The game ID is the catalog key, and each game has one current encrypted payload. Registering the same digest preserves the release schedule. Registering a new digest resets it and retains licenses for that game ID.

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
        S->>D: Read content key and record authorization
        S-->>L: Signed short-lived grant and content key
        L->>L: Check signature, challenge, package, expiry and key digest
        L->>L: Authenticate and decrypt ciphertext with AES-GCM
        L->>L: Pipe source to child Python and start Snake
    end
    opt Publisher releases the game
        A->>S: HTTPS release request with cookie and CSRF token
        S->>D: Set release timestamp using server UTC
    end
```

## Wire and execution boundaries

JSON model fields are strict and unknown fields are rejected. Signed documents use sorted keys with compact ASCII JSON and a purpose field that distinguishes manifests from grants. The grant includes license ID, game ID, package digest, challenge, issued and expiry times, random grant ID, and key SHA-256. The grant lasts 60 seconds. The launcher allows up to five seconds of future-issued timestamp skew and requires that its check occur before expiry.

The launcher handles package verification, network I/O and decryption on a worker thread and sends progress through a queue to Tkinter. After verification, the parent passes source bytes through an anonymous stdin pipe. A fixed isolated Python bootstrap uses `compile` and `exec`, then calls `main`. No plaintext source file, key file, or grant file is created by the client. The child process isolates GUI event loops. It runs publisher code under the player's account and should be trusted like any installed game.
