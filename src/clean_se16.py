"""Part 2c: clean the SE16 table downloads (customs, permits, party master).

Run:  python src/clean_se16.py      (run clean_legacy.py first: we cross-check with jobs.csv)

Writes data/clean/customs.csv, permits.csv, parties.csv

PRIVACY BY DESIGN - the party master (SE16_PTYMST.txt) is read with an ALLOW-LIST:
only PARTYID, NAME, PTYPE, COUNTRY and "has a company registration number" are kept.
NRIC, CONTACT, PHONE, EMAIL and ADDR are never copied anywhere. The tool does not need them.
For a party with an NRIC (a sole proprietor), the NAME is personal data too: we mark it
is_individual = True so the privacy gateway (Part 3) always masks it.
"""
import csv
from collections import Counter
from decimal import Decimal

from clean_utils import read_legacy_text
from config import settings

CLEAN_DIR = settings.data_dir / "clean"


def read_se16(file_name: str) -> list[dict]:
    """SE16 download: title lines, then a tab-separated header, maybe a ----- line, then rows."""
    lines = read_legacy_text(settings.exports_dir / file_name).splitlines()
    header_at = next(i for i, line in enumerate(lines) if line.count("\t") >= 2)
    header = [h.strip() for h in lines[header_at].split("\t")]
    rows = []
    for line in lines[header_at + 1:]:
        cells = [c.strip() for c in line.split("\t")]
        if not any(cells) or set("".join(cells)) <= set("-=| "):
            continue                                  # blank or separator line
        rows.append(dict(zip(header, cells)))
    return rows


def money(text: str) -> Decimal | None:
    return Decimal(text.replace(",", "")) if text else None


def write_csv(name: str, rows: list[dict]) -> None:
    with open(CLEAN_DIR / name, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    with open(CLEAN_DIR / "jobs.csv", encoding="utf-8") as handle:
        jobs = {row["job_no"]: row for row in csv.DictReader(handle)}

    # ---------------------------------------------------------------- customs
    customs = [{
        "job_no": r["JOBNO"].upper(),
        "form_type": r["FORMTYPE"].upper(),          # K1 = import, K2 = export
        "form_no": r["FORMNO"],
        "submitted": r.get("SUBMITDT") or None,      # already yyyy-mm-dd
        "customs_status": r["CUSSTATUS"].upper(),
        "approved": r.get("APPRDT") or None,
        "hs_code": r["HSCODE"],
        "cif_myr": money(r.get("CIFMYR", "")),
        "duty_myr": money(r.get("DUTYMYR", "")),
    } for r in read_se16("SE16_CUSREF.txt")]

    # ---------------------------------------------------------------- permits
    permits = [{
        "job_no": r["JOBNO"].upper(),
        "permit_type": r["PRMTYPE"],
        "permit_no": r["PRMNO"],
        "applied": r.get("APPLDT") or None,
        "approved": r.get("APPRDT") or None,
        "permit_status": r["STATUS"].upper(),
    } for r in read_se16("SE16_PRMMST.txt")]

    # ----------------------------------------------- parties (allow-list only!)
    parties = []
    for r in read_se16("SE16_PTYMST.txt"):
        parties.append({
            "party_id": r["PARTYID"],
            "name": r["NAME"],
            "party_type": r["PTYPE"],
            "country": r["COUNTRY"],
            "has_company_regno": bool(r.get("REGNO")),
            "is_individual": bool(r.get("NRIC")),     # sole proprietor: name = personal data
        })
        # r["NRIC"], r["CONTACT"], r["PHONE"], r["EMAIL"], r["ADDR"] are deliberately not used.

    # Link each job to its party. The job list cuts names to 21 characters,
    # so we compare the first 21 characters (case-insensitive).
    by_short_name: dict[str, list[dict]] = {}
    for party in parties:
        by_short_name.setdefault(party["name"][:21].strip().lower(), []).append(party)
    unmatched, ambiguous = [], []
    for job in jobs.values():
        matches = by_short_name.get(job["customer_name_short"].strip().lower(), [])
        if len(matches) == 1:
            job["party_id"] = matches[0]["party_id"]
        else:
            job["party_id"] = ""
            (unmatched if not matches else ambiguous).append(job["job_no"])

    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    write_csv("customs.csv", customs)
    write_csv("permits.csv", permits)
    write_csv("parties.csv", parties)
    write_csv("jobs.csv", list(jobs.values()))        # jobs.csv now also has party_id

    # ---- Summary: codes and counts only (no names) ----
    wrong_form = [c["job_no"] for c in customs if c["job_no"] in jobs and
                  (c["form_type"] == "K1") != (jobs[c["job_no"]]["direction"] == "IMPORT")]
    jobs_without_customs = sorted(set(jobs) - {c["job_no"] for c in customs})
    multi_customs = [job for job, n in Counter(c["job_no"] for c in customs).items() if n > 1]

    print("=== Part 2c: SE16 summary ===")
    print(f"customs rows : {len(customs)}  form types {dict(Counter(c['form_type'] for c in customs))}")
    print(f"   customs status codes : {dict(Counter(c['customs_status'] for c in customs))}")
    print(f"   not submitted / not approved : {sum(not c['submitted'] for c in customs)} / "
          f"{sum(not c['approved'] for c in customs)}")
    print(f"   jobs not in job list : {sorted({c['job_no'] for c in customs} - set(jobs))}")
    print(f"   jobs without a customs row : {jobs_without_customs}")
    print(f"   jobs with 2+ customs rows  : {multi_customs}")
    print(f"   K1/K2 does not match import/export : {wrong_form}")
    print(f"permit rows  : {len(permits)}  status codes {dict(Counter(p['permit_status'] for p in permits))}")
    print(f"   permit types : {dict(Counter(p['permit_type'] for p in permits))}")
    print(f"   not approved : {sum(not p['approved'] for p in permits)}")
    print(f"   jobs not in job list : {sorted({p['job_no'] for p in permits} - set(jobs))}")
    print(f"parties      : {len(parties)}  types {dict(Counter(p['party_type'] for p in parties))}")
    print(f"   countries {dict(Counter(p['country'] for p in parties))}")
    print(f"   individuals (sole proprietors, name is personal data): "
          f"{sum(p['is_individual'] for p in parties)}")
    print(f"   NRIC / phone / email / address / contact copied: 0 (allow-list)")
    print(f"jobs linked to a party : {len(jobs) - len(unmatched) - len(ambiguous)}/{len(jobs)}")
    print(f"   no match  : {unmatched[:10]}")
    print(f"   ambiguous : {ambiguous[:10]}")
    print(f"\nWritten to {CLEAN_DIR}")


if __name__ == "__main__":
    main()