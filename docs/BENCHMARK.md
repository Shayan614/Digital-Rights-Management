# SecurePlay cryptographic benchmark

Measured on Windows AMD64 with Python 3.12.16 and cryptography 50.0.2. Timing is the median of 7 repetitions.

AES and SHA-256 process synthetic data. RSA wraps a 32-byte key and ECDSA signs canonical manifest metadata containing the digest. Their input sizes are independent of the payload. Times exclude key generation, file I/O, transport, and release checks. AES encryption timing includes generation of a fresh nonce.

| Payload (MiB) | Operation | Median (ms) | Throughput (MiB/s) |
|---:|---|---:|---:|
| 1 | AES-256-GCM encrypt | 0.5661 | 1,766.5 |
| 1 | AES-256-GCM decrypt | 0.5440 | 1,838.2 |
| 1 | RSA-3072 OAEP wrap | 0.0666 | — |
| 1 | RSA-3072 OAEP unwrap | 1.6882 | — |
| 1 | ECDSA P-256 sign | 0.0432 | — |
| 1 | ECDSA P-256 verify | 0.0803 | — |
| 1 | SHA-256 hash | 2.2564 | 443.2 |
| 10 | AES-256-GCM encrypt | 5.0129 | 1,994.9 |
| 10 | AES-256-GCM decrypt | 4.6935 | 2,130.6 |
| 10 | RSA-3072 OAEP wrap | 0.0461 | — |
| 10 | RSA-3072 OAEP unwrap | 1.6187 | — |
| 10 | ECDSA P-256 sign | 0.0546 | — |
| 10 | ECDSA P-256 verify | 0.0946 | — |
| 10 | SHA-256 hash | 22.1275 | 451.9 |
| 100 | AES-256-GCM encrypt | 64.2815 | 1,555.7 |
| 100 | AES-256-GCM decrypt | 57.3927 | 1,742.4 |
| 100 | RSA-3072 OAEP wrap | 0.0465 | — |
| 100 | RSA-3072 OAEP unwrap | 1.5872 | — |
| 100 | ECDSA P-256 sign | 0.0393 | — |
| 100 | ECDSA P-256 verify | 0.0733 | — |
| 100 | SHA-256 hash | 228.3842 | 437.9 |
