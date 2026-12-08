"""Part 2b: clean the operations team's Excel tracker into one tidy table.

Run:  python src/clean_tracker.py      (run clean_legacy.py first: we cross-check with jobs.csv)

Reads  : <LEGACY_DIR>/exports/Ops_Tracker.xlsx  (5 sheets, 5 different layouts)
Writes : data/clean/tracker.csv  one row per tracker line, with sheet + Excel row number,
         so an answer can cite its evidence as "Ops_Tracker.xlsx, sheet 'AUG 26', row 7".

Data minimisation: the 'Cust contact' column (customer name + phone) is NOT copied.
Nothing in this tool needs it.
"""
import csv
import re
from datetime import date, datetime

from openpyxl import load_workbook

from clean_utils import is_valid_container, normalise_container, parse_date
from config import settings

CLEAN_DIR = settings.data_dir / "clean"
DEFAULT_YEAR = 2026   # ASSUMPTION: dates written without a year ('14-Aug', cut-off '05/11') are in 2026

# Every sheet names its columns differently. Map each spelling to ONE standard name.
COLUMN_MAP = {
    "job": "job_no", "job no": "job_no", "job no.": "job_no",
    "customer": "party_name", "shipper": "party_name", "consignee": "party_name", "company": "party_name",
    "bl": "bl_no", "b/l no": "bl_no", "booking/bl": "bl_no",
    "container": "containers", "cntr no": "containers", "cont #": "containers",
    "eta": "date", "etd": "date", "arrival": "date", "eta pkl": "date",
    "cut-off": "cutoff",
    "status": "status",
    "remarks": "remarks", "remark": "remarks", "notes": "remarks", "status / remarks": "remarks",
    "pic": "staff", "handler": "staff", "staff": "staff",
}
DROPPED_COLUMNS = {"cust contact"}   # personal data we do not need


def parse_loose_date(value) -> date | None:
    """Accept every date style seen in the tracker. Day comes first (Malaysian style)."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    text = text.split(" ")[0] if re.match(r"\d{4}-\d{2}-\d{2} ", text) else text
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):                          # 2026-08-14
        return date.fromisoformat(text)
    if re.fullmatch(r"\d{1,2}\.\d{1,2}\.(\d{2}|\d{4})", text):            # 14.08.26
        return parse_date(text)
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{2}|\d{4}))?", text)  # 14/08/2026 or 14/08
    if match:
        day, month, year = match.groups()
        year = int(year) if year else DEFAULT_YEAR
        return date(year + 2000 if year < 100 else year, int(month), int(day))
    match = re.fullmatch(r"(\d{1,2})[- ]([A-Za-z]{3})[a-z]*", text)        # 14-Aug
    if match:
        return datetime.strptime(f"{match[1]} {match[2].title()} {DEFAULT_YEAR}", "%d %b %Y").date()
    raise ValueError(f"unknown date style (shape {re.sub(r'[0-9]', '9', text)})")


def split_containers(value) -> list[str]:
    """'ABCU1234567, abcu-7654321' -> ['ABCU1234567', 'ABCU7654321']."""
    parts = re.split(r"[,;/&\n]+", str(value or ""))
    return [normalise_container(part) for part in parts if normalise_container(part)]


def find_header(rows: list[tuple]) -> int | None:
    for index, row in enumerate(rows):
        if sum(1 for cell in row if cell not in (None, "")) >= 2:
            return index
    return None


def load_jobs() -> dict[str, dict]:
    with open(CLEAN_DIR / "jobs.csv", encoding="utf-8") as handle:
        return {row["job_no"]: row for row in csv.DictReader(handle)}


def load_containers_by_job() -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    with open(CLEAN_DIR / "containers.csv", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            result.setdefault(row["job_no"], set()).add(row["container_no"])
    return result


def main() -> None:
    jobs = load_jobs()
    containers_by_job = load_containers_by_job()
    workbook = load_workbook(settings.exports_dir / "Ops_Tracker.xlsx", read_only=True, data_only=True)

    records, problems = [], []
    unknown_columns: set[str] = set()
    dropped = 0

    for sheet in workbook.worksheets:
        rows = list(sheet.iter_rows(values_only=True))
        header_at = find_header(rows)
        if header_at is None:
            continue
        header = [str(cell or "").strip().lower() for cell in rows[header_at]]
        for name in header:
            if name and name not in COLUMN_MAP and name not in DROPPED_COLUMNS:
                unknown_columns.add(f"{sheet.title}: {name}")

        for offset, row in enumerate(rows[header_at + 1:], start=header_at + 2):
            excel_row = offset                       # Excel counts rows from 1
            cells = dict(zip(header, row))
            if not any(value not in (None, "") for value in row):
                continue
            dropped += sum(1 for name in DROPPED_COLUMNS if cells.get(name))

            record = {"sheet": sheet.title, "excel_row": excel_row}
            for name, value in cells.items():
                if name in COLUMN_MAP:
                    record[COLUMN_MAP[name]] = value

            job_no = str(record.get("job_no") or "").strip().upper()
            if not re.fullmatch(r"[A-Z]{2}\d{6}", job_no):
                problems.append(f"{sheet.title} row {excel_row}: no valid job number")
                continue

            try:
                record_date = parse_loose_date(record.get("date"))
            except ValueError as exc:
                problems.append(f"{sheet.title} row {excel_row}: {exc}")
                record_date = None
            try:
                cutoff = parse_loose_date(record.get("cutoff"))
            except ValueError as exc:
                problems.append(f"{sheet.title} row {excel_row}: cut-off {exc}")
                cutoff = None

            records.append({
                "sheet": sheet.title,
                "excel_row": excel_row,
                "job_no": job_no,
                "direction": "IMPORT" if job_no.startswith("IM") else "EXPORT",
                "party_name": str(record.get("party_name") or "").strip(),
                "bl_no": str(record.get("bl_no") or "").strip().upper(),
                "containers": " ".join(split_containers(record.get("containers"))),
                "date": record_date,
                "date_raw": "" if record.get("date") is None else str(record.get("date")),
                "cutoff": cutoff,
                "status": str(record.get("status") or "").strip().lower(),
                "remarks": str(record.get("remarks") or "").strip(),
                "staff": str(record.get("staff") or "").strip(),
            })

    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    with open(CLEAN_DIR / "tracker.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(records[0].keys()))
        writer.writeheader()
        writer.writerows(records)

    # ---- Cross-checks against the legacy job system (counts only, no names) ----
    not_in_jobs = sorted({r["job_no"] for r in records} - set(jobs))
    bl_mismatch = [r for r in records if r["job_no"] in jobs and r["bl_no"]
                   and r["bl_no"] != jobs[r["job_no"]]["bl_no"]]
    unknown_containers = [(r["job_no"], c) for r in records for c in r["containers"].split()
                          if c not in containers_by_job.get(r["job_no"], set())]
    bad_digits = [c for r in records for c in r["containers"].split() if not is_valid_container(c)]

    same, near, far = 0, 0, 0                   # does our day/month reading agree with the job list?
    for r in records:
        if r["date"] and r["job_no"] in jobs and jobs[r["job_no"]]["eta_etd"]:
            gap = abs((r["date"] - date.fromisoformat(jobs[r["job_no"]]["eta_etd"])).days)
            same += gap == 0
            near += 0 < gap <= 7
            far += gap > 7

    print("=== Part 2b: Ops tracker summary ===")
    print(f"tracker rows        : {len(records)} from {len(workbook.sheetnames)} sheets")
    print(f"'Cust contact' values dropped (data minimisation): {dropped}")
    print(f"columns not mapped  : {sorted(unknown_columns) or 'none'}")
    print(f"problems            : {len(problems)}")
    for problem in problems[:10]:
        print("    ", problem)
    print(f"jobs not in job list: {len(not_in_jobs)} {not_in_jobs[:10]}")
    print(f"B/L differs from job list      : {len(bl_mismatch)}")
    for r in bl_mismatch[:5]:
        print(f"     {r['job_no']} ({r['sheet']} row {r['excel_row']})")
    print(f"containers not in container list: {len(unknown_containers)} {unknown_containers[:5]}")
    print(f"containers with bad check digit : {len(bad_digits)} {bad_digits[:5]}")
    print(f"tracker date vs job list ETA/ETD: same {same}, 1-7 days apart {near}, >7 days apart {far}")
    print(f"\nWritten to {CLEAN_DIR / 'tracker.csv'}")


if __name__ == "__main__":
    main()