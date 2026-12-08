"""Part 3b: fill the vault with the personal data we already know, then test the gateway on all emails.

Run:  python src/seed_vault.py              seed + mask all emails, print COUNTS only
      python src/seed_vault.py --show 2     also print 2 MASKED emails so you can check by eye

Purpose limitation: contact names, phones, emails, IC numbers and addresses are read here ONLY
to put them, encrypted, into the vault so the gateway can find and hide them. They are never
written anywhere in plain text and never sent to the AI.
"""
import csv
import re
import sys
from collections import Counter
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses

from openpyxl import load_workbook

from clean_se16 import read_se16
from config import settings
from gateway import CLOSING_RE, COMPANY_SUFFIX_RE, NOT_NAMES, LeakBlocked, PHONE_RE, PrivacyGateway
from vault import Vault

NOT_A_PERSON = re.compile(r"agency|ops|team|desk|customs|terminal|sdn|bhd|logistics|notification|"
                          r"no-?reply|admin|account|billing|support|department|unit|news|system|"
                          r"operations|import|export|documentation|centre|center", re.I)


def person_part(name: str) -> str:
    """'Mazlan Haulage' -> 'Mazlan' (only the owner's name goes into the vault)."""
    name = name.strip().strip('"')
    split = COMPANY_SUFFIX_RE.match(name)
    return split["owner"] if split else name


def looks_like_person(name: str) -> bool:
    name = name.strip().strip('"')
    return (2 <= len(name) <= 60 and name.lower() not in NOT_NAMES and not NOT_A_PERSON.search(name)
            and re.fullmatch(r"[A-Za-z'.\-/ ]+", name) is not None and len(name.split()) <= 6)


def seed_party_master(vault: Vault) -> Counter:
    added = Counter()
    for row in read_se16("SE16_PTYMST.txt"):
        source = f"seed-PTYMST:{row['PARTYID']}"
        if row.get("NRIC"):
            vault.tokenize("IC", row["NRIC"], source)
            vault.tokenize("ORG_INDIVIDUAL", row["NAME"], source)   # sole proprietor
            added["IC"] += 1
            added["ORG_INDIVIDUAL"] += 1
        for column, kind in [("CONTACT", "PERSON"), ("PHONE", "PHONE"), ("EMAIL", "EMAIL"), ("ADDR", "ADDRESS")]:
            if row.get(column):
                vault.tokenize(kind, row[column], source)
                added[kind] += 1
    return added


def seed_tracker(vault: Vault) -> Counter:
    added = Counter()
    workbook = load_workbook(settings.exports_dir / "Ops_Tracker.xlsx", read_only=True, data_only=True)
    for sheet in workbook.worksheets:
        rows = list(sheet.iter_rows(values_only=True))
        header_at = next((i for i, r in enumerate(rows) if sum(c not in (None, "") for c in r) >= 2), None)
        if header_at is None:
            continue
        header = [str(c or "").strip().lower() for c in rows[header_at]]
        for row in rows[header_at + 1:]:
            cells = dict(zip(header, row))
            for column in ("pic", "handler", "staff"):
                if cells.get(column):
                    vault.tokenize("PERSON", str(cells[column]).strip(), f"seed-tracker:{sheet.title}")
                    added["PERSON (staff)"] += 1
            contact = str(cells.get("cust contact") or "")
            if contact:
                for phone in PHONE_RE.findall(contact):
                    vault.tokenize("PHONE", phone, f"seed-tracker:{sheet.title}")
                    added["PHONE"] += 1
                name = PHONE_RE.sub("", contact).strip(" ,;-")
                if name:
                    vault.tokenize("PERSON", name, f"seed-tracker:{sheet.title}")
                    added["PERSON (contact)"] += 1
    return added


def read_emails():
    parser = BytesParser(policy=policy.default)
    for path in sorted((settings.exports_dir / "emails").glob("*.eml")):
        with path.open("rb") as handle:
            message = parser.parse(handle)
        part = message.get_body(preferencelist=("plain", "html"))
        yield path.name, message, (part.get_content() if part else "")


def seed_emails(vault: Vault) -> Counter:
    added = Counter()
    for name, message, body in read_emails():
        source = f"seed-email:{name}"
        for display, address in getaddresses(message.get_all("From", []) + message.get_all("To", [])
                                             + message.get_all("Cc", [])):
            if address:
                vault.tokenize("EMAIL", address, source)
                added["EMAIL (header)"] += 1
            if display and looks_like_person(display):
                vault.tokenize("PERSON", person_part(display), source)
                added["PERSON (header)"] += 1
        lines = body.split("\n")
        for i, line in enumerate(lines[:-1]):
            if CLOSING_RE.match(line):
                following = [l.strip() for l in lines[i + 1:i + 4] if l.strip()]
                if following and looks_like_person(following[0]):
                    vault.tokenize("PERSON", person_part(following[0]), source)
                    added["PERSON (signature)"] += 1
    return added


def main() -> None:
    vault = Vault()
    print("=== Seeding the vault (counts only) ===")
    for label, function in [("party master", seed_party_master), ("ops tracker", seed_tracker),
                            ("emails", seed_emails)]:
        print(f"{label:<13}: {dict(function(vault))}")
    print(f"vault now    : {vault.counts()}")

    gateway = PrivacyGateway(vault)
    show = int(sys.argv[sys.argv.index("--show") + 1]) if "--show" in sys.argv else 0
    totals, blocked, shown = Counter(), [], 0
    emails = list(read_emails())
    for name, message, body in emails:
        try:
            result = gateway.mask(f"Subject: {message['Subject']}\n\n{body}", source=f"email:{name}")
        except LeakBlocked as exc:
            blocked.append(f"{name}: {exc}")
            continue
        totals.update(result.counts)
        if shown < show and result.counts:
            shown += 1
            print(f"\n===== MASKED {name} =====\n{result.text}")

    print("\n=== Gateway on all emails ===")
    print(f"emails masked : {len(emails) - len(blocked)}/{len(emails)}")
    print(f"tokens placed : {dict(totals)}")
    print(f"BLOCKED by final check: {len(blocked)}")
    for item in blocked[:10]:
        print("    ", item)
    print(f"vault after   : {vault.counts()}")


if __name__ == "__main__":
    main()