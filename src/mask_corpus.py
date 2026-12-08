"""Part 3c: build the MASKED corpus. Everything after this (cause engine, RAG, AI) reads ONLY
from data/masked/. data/clean/ and exports/ are never shown to the AI.

Run:  python src/mask_corpus.py      (after clean_all.py and seed_vault.py)

Writes data/masked/
  emails/<file>.txt   one masked email per file (sender DOMAIN kept: it is a company)
  email_index.csv     file, date, sender domain, jobs / containers / B/Ls mentioned
  jobs.csv            sole-proprietor customer names replaced by a token
  tracker.csv         staff names, sole-proprietor names and remarks masked
  parties.csv         sole-proprietor names replaced by a token
"""
import csv
import re
from email.utils import getaddresses, parsedate_to_datetime

from clean_utils import normalise_container
from config import settings
from gateway import PrivacyGateway
from seed_vault import read_emails

CLEAN = settings.data_dir / "clean"
MASKED = settings.data_dir / "masked"

JOB_RE = re.compile(r"\b(?:IM|EX)26\d{4}\b", re.I)
CONTAINER_RE = re.compile(r"\b[A-Z]{4}[ -]?\d{6}[ -]?\d\b", re.I)
BL_RE = re.compile(r"\b[A-Z]{4}\d{8}\b")


def read_csv(name: str) -> list[dict]:
    with open(CLEAN / name, encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_csv(path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def domain(address: str) -> str:
    return address.split("@")[-1].lower() if "@" in address else ""


def main() -> None:
    gateway = PrivacyGateway()
    (MASKED / "emails").mkdir(parents=True, exist_ok=True)

    # ---- parties / jobs: only sole-proprietor names are personal data
    parties = read_csv("parties.csv")
    individual = {p["party_id"] for p in parties if p["is_individual"] == "True"}
    for p in parties:
        p["name"] = gateway.mask_name(p["name"], p["party_id"] in individual, "parties")
    write_csv(MASKED / "parties.csv", parties)

    jobs = read_csv("jobs.csv")
    for j in jobs:
        j["customer_name_short"] = gateway.mask_name(j["customer_name_short"],
                                                     j["party_id"] in individual, "jobs")
    write_csv(MASKED / "jobs.csv", jobs)
    party_of_job = {j["job_no"]: j["party_id"] for j in jobs}

    # ---- tracker
    tracker = read_csv("tracker.csv")
    for row in tracker:
        source = f"tracker:{row['sheet']}:{row['excel_row']}"
        row["party_name"] = gateway.mask_name(row["party_name"],
                                              party_of_job.get(row["job_no"]) in individual, source)
        row["staff"] = gateway.mask_staff(row["staff"], source)
        row["remarks"] = gateway.mask(row["remarks"], source).text
    write_csv(MASKED / "tracker.csv", tracker)

    # ---- emails
    index = []
    for name, message, body in read_emails():
        source = f"email:{name}"
        senders = getaddresses(message.get_all("From", []))
        receivers = getaddresses(message.get_all("To", []) + message.get_all("Cc", []))
        subject = gateway.mask(str(message["Subject"] or ""), source).text
        masked_body = gateway.mask(body, source).text
        try:
            sent = parsedate_to_datetime(message["Date"]).isoformat()
        except (TypeError, ValueError):
            sent = ""
        from_domain = domain(senders[0][1]) if senders else ""
        to_domains = sorted({domain(a) for _, a in receivers if a})
        text = f"{subject}\n{masked_body}"
        index.append({
            "file": name,
            "date": sent,
            "from_domain": from_domain,
            "to_domains": " ".join(to_domains),
            "jobs": " ".join(sorted({j.upper() for j in JOB_RE.findall(text)})),
            "containers": " ".join(sorted({normalise_container(c) for c in CONTAINER_RE.findall(text)})),
            "bls": " ".join(sorted(set(BL_RE.findall(text)))),
        })
        (MASKED / "emails" / f"{name}.txt").write_text(
            f"File: {name}\nDate: {sent}\nFrom domain: {from_domain}\nTo domains: {' '.join(to_domains)}\n"
            f"Subject: {subject}\n\n{masked_body}\n", encoding="utf-8")
    write_csv(MASKED / "email_index.csv", index)

    linked = sum(1 for row in index if row["jobs"] or row["containers"] or row["bls"])
    print("=== Part 3c: masked corpus ===")
    print(f"parties: {len(parties)} ({len(individual)} names tokenised)")
    print(f"jobs   : {len(jobs)}   tracker rows: {len(tracker)}")
    print(f"emails : {len(index)} ({linked} mention a job, container or B/L)")
    print(f"vault  : {gateway.vault.counts()}")
    print(f"Written to {MASKED}")


if __name__ == "__main__":
    main()