import base64
import re
import secrets

from shared.protocol import sha256
from server.database import audit


def license_hash(code):
    return sha256(code.encode("ascii"))


def create_license(db, game_id, owner, expiry, current):
    # 20 random bytes encode to exactly 32 RFC 4648 base32 characters.
    if re.search(r"SP(?:-[A-Z2-7]{4}){8}", owner, re.IGNORECASE):
        raise ValueError("Owner label must not contain a license code.")
    alphabet = base64.b32encode(secrets.token_bytes(20)).decode("ascii")
    code = "SP-" + "-".join(alphabet[index:index + 4] for index in range(0, 32, 4))
    masked = "SP-••••-" + alphabet[-4:]
    license_id = secrets.token_hex(16)
    db.execute(
        "INSERT INTO licenses(id,game_id,secret_hash,masked_id,owner_label,created_at,expires_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (license_id, game_id, license_hash(code), masked, owner, current, expiry),
    )
    audit(db, current, "license_created", "SUCCESS", "License created.", game_id, license_id)
    return {"license_id": license_id, "masked_id": masked, "code": code}
