"""Part 3a: the privacy vault.

The vault is the ONLY place where a token such as [PERSON_3] can be turned back into a real
name. It lives in vault/vault.db (ignored by git) on this computer. The AI never sees it.

How it stores a value:
  value_hash = HMAC-SHA256(key, normalised value)  -> to find "do we already have a token?"
  value_enc  = Fernet-encrypted real value          -> only readable with VAULT_KEY

Why HMAC and not a plain hash? A phone number has few possible values. Anyone with a plain
SHA-256 hash could try every phone number and find it. With HMAC they also need our key.

Make a key once:   python src/vault.py --new-key     (put it in .env as VAULT_KEY=...)
Self-test:         python src/vault.py --self-test
"""
import base64
import hashlib
import hmac
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from config import settings

KINDS = {"PERSON", "PHONE", "EMAIL", "IC", "PASSPORT", "ADDRESS", "ORG_INDIVIDUAL", "TELEGRAM", "BANK", "PLATE"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
    token      TEXT PRIMARY KEY,          -- e.g. [PERSON_3]
    kind       TEXT NOT NULL,
    value_hash TEXT NOT NULL UNIQUE,      -- HMAC of kind + normalised value
    value_enc  BLOB NOT NULL,             -- encrypted real value
    source     TEXT,                      -- where we first saw it (no personal data)
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reveal_log (   -- audit: who looked at a real value, and why
    at     TEXT NOT NULL,
    staff  TEXT NOT NULL,
    token  TEXT NOT NULL,
    reason TEXT
);
"""


def normalise(kind: str, value: str) -> str:
    """Make different spellings of the same thing equal, so they get the same token."""
    value = " ".join(str(value).split())
    if kind == "PHONE":
        digits = re.sub(r"\D", "", value)
        if digits.startswith("60"):          # +60 12-555 1234 and 012-555 1234 -> 0125551234
            digits = "0" + digits[2:]
        return digits
    if kind in {"IC", "BANK"}:
        return re.sub(r"\D", "", value)
    if kind == "PLATE":
        return re.sub(r"\s", "", value).upper()
    return value.lower()


class Vault:
    def __init__(self, path: Path | None = None, key: str | None = None):
        key = key or settings.vault_key
        if not key:
            raise SystemExit("VAULT_KEY is empty. Run: python src/vault.py --new-key  and put it in .env")
        self._fernet = Fernet(key.encode())
        # A separate key for HMAC, derived from the vault key (never use one key for two jobs).
        self._hmac_key = hashlib.sha256(b"hmac:" + base64.urlsafe_b64decode(key)).digest()
        self.created = 0          # how many new tokens this object made (the gateway reloads on change)
        self.path = path or settings.vault_dir / "vault.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    def _hash(self, kind: str, value: str) -> str:
        message = f"{kind}:{normalise(kind, value)}".encode()
        return hmac.new(self._hmac_key, message, hashlib.sha256).hexdigest()

    # ------------------------------------------------------------------ write
    def tokenize(self, kind: str, value: str, source: str = "") -> str:
        """Return the token for this value, creating one the first time we see it."""
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind}")
        value_hash = self._hash(kind, value)
        with closing(self._connect()) as db, db:
            row = db.execute("SELECT token FROM entities WHERE value_hash = ?", (value_hash,)).fetchone()
            if row:
                return row[0]
            # Next number for this kind. BEGIN IMMEDIATE locks the file so two processes
            # can never hand out the same number.
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT token FROM entities WHERE value_hash = ?", (value_hash,)).fetchone()
            if row:
                return row[0]
            count = db.execute("SELECT COUNT(*) FROM entities WHERE kind = ?", (kind,)).fetchone()[0]
            token = f"[{kind}_{count + 1}]"
            db.execute("INSERT INTO entities VALUES (?, ?, ?, ?, ?, ?)",
                       (token, kind, value_hash, self._fernet.encrypt(str(value).encode()),
                        source, datetime.now(timezone.utc).isoformat()))
            self.created += 1
            return token

    def lookup(self, kind: str, value: str) -> str | None:
        """Token for a value, or None. Does not create anything."""
        with closing(self._connect()) as db:
            row = db.execute("SELECT token FROM entities WHERE value_hash = ?",
                             (self._hash(kind, value),)).fetchone()
        return row[0] if row else None

    # ------------------------------------------------------------------- read
    def reveal(self, token: str, staff: str, reason: str = "") -> str | None:
        """Real value for a token, for SIGNED-IN STAFF only. Every call is written to the audit log.
        The role check (who may reveal) is done by the web app before calling this (Part 7)."""
        with closing(self._connect()) as db, db:
            row = db.execute("SELECT value_enc FROM entities WHERE token = ?", (token,)).fetchone()
            db.execute("INSERT INTO reveal_log VALUES (?, ?, ?, ?)",
                       (datetime.now(timezone.utc).isoformat(), staff, token, reason))
        if not row:
            return None
        try:
            return self._fernet.decrypt(row[0]).decode()
        except InvalidToken:
            return None

    def all_values(self) -> list[tuple[str, str, str]]:
        """(token, kind, real value) for every entry. Used IN MEMORY by the gateway to find
        known names in text and by the leak test. Never printed, logged or sent anywhere."""
        with closing(self._connect()) as db:
            rows = db.execute("SELECT token, kind, value_enc FROM entities").fetchall()
        return [(token, kind, self._fernet.decrypt(enc).decode()) for token, kind, enc in rows]

    def forget(self, token: str) -> None:
        """Delete one person's real value (PDPA deletion/retention). The token stays meaningless."""
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM entities WHERE token = ?", (token,))

    def counts(self) -> dict[str, int]:
        with closing(self._connect()) as db:
            return dict(db.execute("SELECT kind, COUNT(*) FROM entities GROUP BY kind").fetchall())


def self_test() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        vault = Vault(Path(folder) / "test.db", Fernet.generate_key().decode())
        a = vault.tokenize("PERSON", "Ali Test", "self-test")
        assert a == "[PERSON_1]"
        assert vault.tokenize("PERSON", "  ali   TEST ") == a, "same person, other spelling -> same token"
        assert vault.tokenize("PERSON", "Siti Test") == "[PERSON_2]"
        assert vault.tokenize("PHONE", "+60 12-000 0000") == vault.tokenize("PHONE", "012-0000000")
        assert vault.reveal(a, staff="tester", reason="self-test") == "Ali Test"
        raw = (Path(folder) / "test.db").read_bytes()
        assert b"Ali Test" not in raw, "real value must not be stored in plain text"
        vault.forget(a)
        assert vault.reveal(a, staff="tester") is None
        print("[ OK ] vault self-test passed:", vault.counts())


if __name__ == "__main__":
    if "--new-key" in sys.argv:
        print("VAULT_KEY=" + Fernet.generate_key().decode())
        print("Put this line in .env. Keep it secret. If you lose it, the vault cannot be read.")
    elif "--self-test" in sys.argv:
        self_test()
    else:
        print(__doc__)