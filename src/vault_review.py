"""Admin review of the vault, ON THIS COMPUTER ONLY.

Run:  python src/vault_review.py

Shows the names the gateway LEARNED from text (not from the party master or tracker), so a
person can spot false positives such as "Shipper" being treated as a name.
!! This prints real values. Do not share the output, screenshot it or paste it anywhere. !!
Every value shown is written to the vault's reveal_log (audit).
"""
from collections import Counter

from vault import Vault


def main() -> None:
    vault = Vault()
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(vault.path)) as db:
        rows = db.execute("SELECT token, kind, source FROM entities ORDER BY kind, token").fetchall()

    # Phones: how many come from email signatures, and how many emails used each one?
    phone_sources = Counter(source.split(":")[0] for _, kind, source in rows if kind == "PHONE")
    print(f"PHONE tokens by where first seen: {dict(phone_sources)}")
    print("(If almost every email signature gives a NEW phone number, the training data uses "
          "random numbers per email. That is a property of the data, not a gateway error.)\n")

    # Seeded values have a source starting with "seed-"; everything else was learned by the gateway.
    learned = [(token, source) for token, kind, source in rows
               if kind == "PERSON" and not source.startswith("seed-")]
    print(f"PERSON values learned from text: {len(learned)}")
    print("!! REAL VALUES BELOW - DO NOT SHARE !!")
    for token, source in learned:
        value = vault.reveal(token, staff="admin-review", reason="false-positive review")
        print(f"  {token:<14} {value!r:<35} first seen: {source}")


if __name__ == "__main__":
    main()