# Implementation plan

1. Initialize Git and uv and smoke-test Snake.
2. Encrypt Snake with AES-GCM and verify a decryption round trip.
3. Sign the manifest and verify the signature and ciphertext digest.
4. Add SQLite-backed game registration, licenses, and admin authentication.
5. Enforce release time and issue challenge-bound grants.
6. Build the launcher and execute the authenticated module in memory.
7. Add the publisher dashboard and live security inspector.
8. Configure HTTPS and validate trust and hostname checks.
9. Run the full test suite using disposable keys and databases.
10. Document the two-laptop demo, threat model, and viva questions.
