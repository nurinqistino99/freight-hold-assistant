"""Admin review of the vault, ON THIS COMPUTER ONLY.

Run:  python src/vault_review.py

Writes the names the gateway LEARNED from text (not seeded from the party master, tracker or
email headers) to vault/review.txt, so a person can spot false positives such as "Shipper".
The real values go to a FILE inside vault/ (ignored by git), never to the screen, so they
cannot be copied into a chat by accident. Every value revealed is written to the audit log.
"""
import sqlite3
from collections import Counter
from contextlib import closing

from vault import Vault


def main() -> None:
    vault = Vault()
    with closing(sqlite3.connect(vault.path)) as db:
        rows = db.execute("SELECT token, kind, source FROM entities ORDER BY kind, token").fetchall()

    phone_sources = Counter(source.split(":")[0] for _, kind, source in rows if kind == "PHONE")
    learned = [(token, source) for token, kind, source in rows
               if kind == "PERSON" and not source.startswith("seed-")]

    out = vault.path.parent / "review.txt"
    with open(out, "w", encoding="utf-8") as handle:
        handle.write("!! REAL VALUES - CONFIDENTIAL - DO NOT SHARE, COPY OR SCREENSHOT !!\n\n")
        for token, source in learned:
            value = vault.reveal(token, staff="admin-review", reason="false-positive review")
            handle.write(f"{token:<14} {value!r:<35} first seen: {source}\n")

    # The screen shows COUNTS only.
    print(f"PHONE tokens by where first seen: {dict(phone_sources)}")
    print(f"PERSON values learned from text (not seeded): {len(learned)}")
    print(f"Details written to {out} (open it yourself; it stays on this computer).")


if __name__ == "__main__":
    main()