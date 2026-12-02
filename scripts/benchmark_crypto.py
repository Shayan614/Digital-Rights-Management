"""Measure SecurePlay primitives with disposable keys and synthetic payloads."""
import argparse
from pathlib import Path
import platform
import secrets
from statistics import median
from time import perf_counter_ns

import cryptography
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from publisher.key_store import unwrap_key, wrap_key
from shared.protocol import sha256
from shared.signatures import sign, verify

MIB = 1024 * 1024


def measure(operation, runs):
    samples = []
    for _ in range(runs):
        before = perf_counter_ns()
        operation()
        samples.append((perf_counter_ns() - before) / 1_000_000)
    return median(samples)


def benchmark(runs):
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    rsa_public = rsa_key.public_key()
    signer = ec.generate_private_key(ec.SECP256R1())
    verifier = signer.public_key()
    aes_key = AESGCM.generate_key(bit_length=256)
    aes = AESGCM(aes_key)
    associated = b"secureplay-benchmark"
    wrapped = wrap_key(rsa_public, aes_key)
    assert unwrap_key(rsa_key, wrapped) == aes_key

    for size in (1, 10, 100):
        payload = b"\xa5" * (size * MIB)
        nonce = secrets.token_bytes(12)
        nonces = iter(secrets.token_bytes(12) for _ in range(runs))
        ciphertext = aes.encrypt(nonce, payload, associated)
        assert aes.decrypt(nonce, ciphertext, associated) == payload
        manifest = {"payload_sha256": sha256(ciphertext), "game_id": "benchmark", "version": "1.0"}
        signature = sign(signer, "manifest", manifest)
        verify(verifier, "manifest", manifest, signature)
        operations = (
            ("AES-256-GCM encrypt", lambda: aes.encrypt(next(nonces), payload, associated), True),
            ("AES-256-GCM decrypt", lambda: aes.decrypt(nonce, ciphertext, associated), True),
            ("RSA-3072 OAEP wrap", lambda: wrap_key(rsa_public, aes_key), False),
            ("RSA-3072 OAEP unwrap", lambda: unwrap_key(rsa_key, wrapped), False),
            ("ECDSA P-256 sign", lambda: sign(signer, "manifest", manifest), False),
            ("ECDSA P-256 verify", lambda: verify(verifier, "manifest", manifest, signature), False),
            ("SHA-256 hash", lambda: sha256(payload), True),
        )
        for name, operation, throughput in operations:
            elapsed = measure(operation, runs)
            speed = f"{size * 1000 / elapsed:,.1f}" if throughput else "—"
            yield f"| {size} | {name} | {elapsed:.4f} | {speed} |"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=7)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("Choose at least one repetition.")
    result = "\n".join([
        "# SecurePlay cryptographic benchmark",
        "",
        f"Measured on {platform.system()} {platform.machine()} with Python {platform.python_version()} and "
        f"cryptography {cryptography.__version__}. Timing is the median of {args.runs} repetitions.",
        "",
        "AES and SHA-256 process synthetic data. RSA wraps a 32-byte key and ECDSA signs canonical "
        "manifest metadata containing the digest. Their input sizes are independent of the payload. "
        "Times exclude key generation, file I/O, transport, and release checks. AES encryption timing "
        "includes generation of a fresh nonce.",
        "",
        "| Payload (MiB) | Operation | Median (ms) | Throughput (MiB/s) |",
        "|---:|---|---:|---:|",
        *benchmark(args.runs),
        "",
    ])
    if args.output:
        args.output.write_text(result, encoding="utf-8")
    else:
        print(result)


if __name__ == "__main__":
    main()
