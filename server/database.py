from contextlib import contextmanager
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, version TEXT NOT NULL,
    release_at INTEGER, package_digest TEXT NOT NULL, package_location TEXT NOT NULL,
    content_key_ref TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS licenses (
    id TEXT PRIMARY KEY, game_id TEXT NOT NULL REFERENCES games(id),
    secret_hash TEXT NOT NULL UNIQUE, masked_id TEXT NOT NULL,
    owner_label TEXT NOT NULL, created_at INTEGER NOT NULL, expires_at INTEGER,
    revoked INTEGER NOT NULL DEFAULT 0, revoked_at INTEGER
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY, timestamp INTEGER NOT NULL, event_type TEXT NOT NULL,
    game_id TEXT, license_id TEXT REFERENCES licenses(id), result TEXT NOT NULL,
    description TEXT NOT NULL, peer TEXT
);
CREATE INDEX IF NOT EXISTS audit_rate ON audit_logs(peer, event_type, result, timestamp);
"""


def initialize(path):
    with transaction(path) as db:
        db.executescript(SCHEMA)


@contextmanager
def transaction(path, write=True):
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def audit(db, current, event, result, reason, game=None, license_id=None, peer=None):
    db.execute(
        "INSERT INTO audit_logs(timestamp,event_type,game_id,license_id,result,description,peer) "
        "VALUES(?,?,?,?,?,?,?)",
        (current, event, game, license_id, result, reason, peer),
    )
