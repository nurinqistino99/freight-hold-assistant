"""Part 2: clean the three legacy reports into tidy CSV tables.

Run:  python src/clean_legacy.py

Reads  : <LEGACY_DIR>/exports/LEGACY_JOB_LIST.txt, LEGACY_CONTAINER_LIST.csv, LEGACY_CHARGES.csv
Writes : data/clean/jobs.csv, containers.csv, charges.csv   (data/ is in .gitignore)
         data/clean/rejects.csv   every line we could not understand (nothing is lost silently)

The summary printed at the end shows only COUNTS, no names.
"""
import csv
import re
from decimal import Decimal

from clean_utils import (is_valid_container, normalise_container, parse_amount,
                         parse_date, read_legacy_text)
from config import settings

OUT_DIR = settings.data_dir / "clean"
rejects: list[dict] = []   # filled by all three parsers


def reject(source: str, line_no: int, reason: str) -> None:
    # We keep the line NUMBER, not the text, so the rejects file holds no personal data.
    rejects.append({"source": source, "line_no": line_no, "reason": reason})


# ---------------------------------------------------------------- 1. JOB LIST
# Data line example (customer is cut to 21 characters by the old report):
# EX260007   E Delta Rimba Sdn Bhd   PLCN26589344         PELICAN CREST     25.06.2026 CLS
JOB_LINE = re.compile(
    r"^(?P<job>[A-Z]{2}\d{6})\s+(?P<type>[IE]) (?P<middle>.*?)\s+"
    r"(?P<eta>\d{2}\.\d{2}\.\d{4})?\s*(?P<status>[A-Z]{2,4})\s*$"
)
CUSTOMER_WIDTH = 21


def parse_job_list() -> list[dict]:
    source = "LEGACY_JOB_LIST.txt"
    lines = read_legacy_text(settings.exports_dir / source).splitlines()
    jobs = []
    for line_no, line in enumerate(lines, start=1):
        stripped = line.strip()
        # Skip noise: blank lines, page headers, column headers, dashes, subtotals.
        if (not stripped or stripped.startswith(("SELATBESTARI", "JOB NO", "---", "***"))
                or "SUBTOTAL" in stripped):
            continue
        match = JOB_LINE.match(line)
        if not match:
            reject(source, line_no, "line does not look like a job")
            continue

        middle = match["middle"]
        customer = middle[:CUSTOMER_WIDTH].strip()
        rest = middle[CUSTOMER_WIDTH:].split(None, 1)   # -> [B/L, vessel]
        bl_no = rest[0] if rest else ""
        vessel = rest[1].strip() if len(rest) > 1 else ""
        if not re.fullmatch(r"[A-Z]{4}\d{6,}", bl_no):
            reject(source, line_no, f"unexpected B/L format (len {len(bl_no)})")

        jobs.append({
            "job_no": match["job"],
            "direction": "IMPORT" if match["type"] == "I" else "EXPORT",
            "customer_name_short": customer,   # cut to 21 chars; full name is in the party master
            "bl_no": bl_no,
            "vessel": vessel,
            "eta_etd": parse_date(match["eta"]) if match["eta"] else None,
            "status": match["status"],
        })
    return jobs


# ---------------------------------------------------------- 2. CONTAINER LIST
CONTAINER_DATE_COLUMNS = {"DISCH": "discharged", "GATE OUT": "gate_out",
                          "GATE IN": "gate_in", "EMPTY RTN": "empty_returned"}


def parse_container_list() -> list[dict]:
    source = "LEGACY_CONTAINER_LIST.csv"
    lines = read_legacy_text(settings.exports_dir / source).splitlines()
    header = None
    containers = []
    for line_no, line in enumerate(lines, start=1):
        fields = [field.strip() for field in line.split(";")]
        if not line.strip() or fields[0].startswith(("CONTAINER MOVEMENT", "--")):
            continue
        if fields[0] == "JOB":              # column header (may repeat on every page)
            header = fields
            continue
        if header is None or not re.fullmatch(r"[A-Z]{2}\d{6}", fields[0]):
            reject(source, line_no, "not a container row")
            continue

        row = dict(zip(header, fields))
        number = normalise_container(row.get("CNTR NO", ""))
        record = {
            "job_no": row["JOB"],
            "container_no": number,
            "container_no_raw": row.get("CNTR NO", ""),
            "check_digit_ok": is_valid_container(number),
            "size": row.get("SZ", ""),
            "type": row.get("TY", ""),
            "seal": row.get("SEAL", ""),
        }
        try:
            for column, name in CONTAINER_DATE_COLUMNS.items():
                record[name] = parse_date(row.get(column, ""))
        except ValueError as exc:
            reject(source, line_no, str(exc))
            continue
        containers.append(record)
    return containers


# ----------------------------------------------------------------- 3. CHARGES
def parse_charges() -> tuple[list[dict], list[str]]:
    source = "LEGACY_CHARGES.csv"
    lines = read_legacy_text(settings.exports_dir / source).splitlines()
    header = None
    charges = []
    report_totals: dict[str, Decimal] = {}
    for line_no, line in enumerate(lines, start=1):
        fields = [field.strip() for field in line.split(";")]
        if not line.strip():
            continue
        if fields[0] == "JOB":
            header = fields
            continue
        if fields[0].startswith("TOTAL"):
            # "TOTAL EX260007;;;;;5.390,00" -> keep it to CHECK our own sum later.
            job = fields[0].replace("TOTAL", "").strip()
            report_totals[job] = parse_amount(fields[5]) if len(fields) > 5 else None
            continue
        if header is None or not re.fullmatch(r"[A-Z]{2}\d{6}", fields[0]):
            reject(source, line_no, "not a charge row")
            continue

        row = dict(zip(header, fields))
        try:
            amount = parse_amount(row["AMOUNT"])
            rate = parse_amount(row.get("RATE", "")) or Decimal("1")
            charges.append({
                "job_no": row["JOB"],
                "line": int(row["LN"]),
                "code": row["CODE"],
                "description": row["DESCRIPTION"],
                "currency": row["CUR"],
                "amount": amount,
                "rate": rate,
                "amount_myr": (amount * rate).quantize(Decimal("0.01")),
                "invoice": row.get("INVOICE", ""),
                "posted": parse_date(row.get("POSTED", "")),
            })
        except (ValueError, KeyError) as exc:
            reject(source, line_no, f"bad value: {exc}")

    # Self-check: our sum per job must equal the report's own TOTAL line.
    # The report total is in MYR (amount x rate), so we compare with amount_myr.
    # Each line is rounded to sen, so allow a tiny difference (1 sen per line).
    problems = []
    for job, report_total in report_totals.items():
        lines_of_job = [c for c in charges if c["job_no"] == job]
        our_myr = sum((c["amount_myr"] for c in lines_of_job), Decimal("0"))
        our_raw = sum((c["amount"] for c in lines_of_job), Decimal("0"))
        tolerance = Decimal("0.01") * max(len(lines_of_job), 1)
        if report_total is None:
            continue
        if abs(our_myr - report_total) <= tolerance:
            continue                                   # matches in MYR: good
        currencies = sorted({c["currency"] for c in lines_of_job})
        problems.append(f"{job}: report {report_total} | our MYR {our_myr} | "
                        f"our raw {our_raw} | currencies {currencies}")
    return charges, problems


# -------------------------------------------------------------------- main
def write_csv(name: str, rows: list[dict]) -> None:
    if not rows:
        return
    with open(OUT_DIR / name, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    jobs = parse_job_list()
    containers = parse_container_list()
    charges, total_problems = parse_charges()

    write_csv("jobs.csv", jobs)
    write_csv("containers.csv", containers)
    write_csv("charges.csv", charges)
    write_csv("rejects.csv", rejects)

    job_numbers = {job["job_no"] for job in jobs}
    imports = sum(1 for job in jobs if job["direction"] == "IMPORT")
    orphan_containers = {c["job_no"] for c in containers} - job_numbers
    orphan_charges = {c["job_no"] for c in charges} - job_numbers
    bad_check_digit = sum(1 for c in containers if not c["check_digit_ok"])

    print("=== Part 2: cleaning summary ===")
    print(f"jobs        : {len(jobs)} ({imports} import, {len(jobs) - imports} export)")
    print(f"containers  : {len(containers)} (bad check digit: {bad_check_digit})")
    print(f"charges     : {len(charges)} lines")
    print(f"rejected    : {len(rejects)} lines -> see data/clean/rejects.csv")
    for item in rejects[:10]:                      # line numbers and reasons only, no data
        print(f"    {item['source']} line {item['line_no']}: {item['reason']}")
    currencies = sorted({c["currency"] for c in charges})
    print(f"currencies  : {currencies}")
    print(f"containers with a job not in the job list : {len(orphan_containers)}")
    print(f"charges with a job not in the job list    : {len(orphan_charges)}")
    print(f"charge totals that do not match the report: {len(total_problems)}")
    for problem in total_problems[:5]:
        print("   ", problem)
    print(f"\nClean files written to {OUT_DIR}")


if __name__ == "__main__":
    main()