# Viva guide

**1. What is DRM?**  
Digital rights management controls access to distributed content. SecurePlay governs when and to whom the game key is issued.

**2. Why target pre-release distribution?**  
Students can copy the public build before the demo. The publisher can keep it unusable by withholding the AES key until release.

**3. What exactly is encrypted?**  
The complete executable Snake module, including movement, food, score, collision, and the event loop.

**4. Why AES instead of RSA for the source?**  
AES processes arbitrary-size payloads efficiently. RSA operates on limited-size inputs and is typically used in hybrid schemes to protect small secrets. SecurePlay uses AES for the payload, ECDSA for signatures, and TLS for transport.

**5. What is AES-GCM?**  
AES in Galois/Counter Mode is authenticated encryption. It returns ciphertext and an authentication tag and supports associated data.

**6. What are the key, nonce, and tag sizes?**  
32 bytes for the key, 12 bytes for the nonce, and 16 bytes for the tag.

**7. Why avoid nonce reuse?**  
Reusing a GCM nonce under the same key can leak relationships between plaintexts and undermine tag security. A SecurePlay build uses a fresh key and nonce.

**8. Can the nonce be public?**  
Yes. The signed manifest carries it, and the launcher needs it for decryption.

**9. What does the GCM tag cover?**  
It authenticates the ciphertext and associated data under the AES key. Changing the tag, ciphertext, AAD, or key causes decryption to fail.

**10. Which fields are associated data?**  
Game ID, version, and package format version encoded as compact sorted-key JSON. They bind the encrypted source to its package identity.

**11. How does a hash differ from encryption?**  
SHA-256 maps input to a fixed-length digest. AES-GCM produces ciphertext that a holder of the key can authenticate and decrypt.

**12. Why sign the SHA-256 digest of the payload?**  
A bare digest can be replaced along with a modified file. The manifest signature covers the digest, so the launcher can compare the observed ciphertext with a publisher-approved value.

**13. How does ECDSA work in this project?**  
A persistent P-256 private key signs a SHA-256-based ECDSA signature. The launcher uses the corresponding public key to verify the manifest and authorization grants.

**14. What do signatures provide?**  
The verified signature gives authenticity and integrity relative to the trusted publisher key. Signed fields remain readable.

**15. Why canonical JSON?**  
Sorting keys and using fixed separators produces consistent bytes for the same object. The purpose field separates manifest and grant signing domains.

**16. Where are the private keys stored?**  
The publisher stores the signing key and content keys under its protected private directory. Certificate and CA private keys remain on Laptop A.

**17. How is a license code different from an AES key?**  
The license proves possession of an entitlement during activation. The AES key authenticates and decrypts the common encrypted payload.

**18. What is stored for licenses?**  
SHA-256 of each code, a last-four identifier, game and owner labels, and lifecycle timestamps. A returned code is displayed at creation.

**19. Why is hashing the code sufficient for storage in this design?**  
The code is uniformly generated from 20 random bytes, giving 160 bits of entropy. Direct guessing against SHA-256 is impractical for that input space. Human-chosen passwords require a password-specific hashing scheme for storage.

**20. Is a license proof of identity?**  
It proves the request holds an entitlement. The owner label is for publisher records and does not verify real-world identity.

**21. Why use HTTPS if the game is encrypted?**  
Activation carries a license and the key that can decrypt the public ciphertext. Verified HTTPS authenticates the server hostname or IP and protects those bytes in transit.

**22. Which clock controls release?**  
The publisher's FastAPI service compares the stored release timestamp with its current UTC time during authorization.

**23. What happens if Laptop B advances its clock?**  
The service still uses Laptop A's clock. B's clock affects its TLS certificate validity and grant freshness checks.

**24. What happens when the publisher presses Release Game Now?**  
The admin request sets the current release timestamp to the server's UTC time after session and CSRF validation. Later eligible requests can receive a grant.

**25. What does the grant bind?**  
License ID, game ID, encrypted payload SHA-256, challenge, issue and expiry times, grant ID, and the content key's SHA-256.

**26. What does the challenge prevent?**  
An old signed grant is rejected in a new launcher attempt because the random 256-bit challenge changes.

**27. Can the same valid activation request be sent twice?**  
An eligible request can be submitted again while the license and game state allow it. The server does not track consumed challenges, and challenge matching does not constrain reuse of a saved key.

**28. What does revocation do?**  
It blocks fresh key issuance for that license. It cannot erase a previously delivered key or stop a copy already running.

**29. How does execution from memory work?**  
The parent passes authenticated plaintext bytes through the child process's anonymous stdin pipe. The child compiles and executes them, then calls `main`.

**30. What can an authorized player extract?**  
A privileged attacker can inspect the client or child process memory, intercept the pipe, or modify the launcher and save the key or plaintext.

**31. Why can DRM be broken after release?**  
A playable copy needs plaintext and a decryption key in a player-controlled environment. SecurePlay can control delivery, while the player's machine can retain what it receives.

**32. What if the server or signing key is compromised?**  
Server compromise can expose keys and rewrite authorization state. A stolen signing key can produce authentic-looking manifests and grants under the compromised identity.

**33. What if the service is down?**  
Fresh authorization fails closed. A game process already started can finish, and previously extracted copies remain usable.

**34. What does the rate limit do?**  
The sixth activation attempt after five failures in 60 seconds for the same IP is refused until the window clears. Peers sharing an IP share its limit.

**35. Why restrict the dashboard to loopback?**  
Laptop B needs only activation. The dashboard checks the actual peer IP and loopback Host, requires a local password session, and uses CSRF tokens for changes.

**36. What does package tampering look like?**  
Changing `game.enc` fails the signed digest comparison. Changing a manifest field fails ECDSA. An isolated tag-corruption test proves GCM independently rejects altered authenticated data.

**37. Where is the boundary before and after release?**  
Before release, the public package contains ciphertext and the server withholds its key. After release, eligible holders can get the key. No player-side control can guarantee it stays secret on their machines.

**38. Which threats are in scope?**  
Pre-release access, invalid issuance, casual public-file inspection, manifest forgery, payload modification, LAN interception with correct TLS, stale grants on new challenges, client-clock bypass, and fresh use of revoked licenses.

**39. Which threats remain?**  
A compromised publisher server or signing key, extraction on authorized machines, plaintext redistribution, license sharing, modified launchers or trust anchors, advanced reverse engineering, and reuse of a legitimately obtained key.
