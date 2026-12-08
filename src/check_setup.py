"""Part 1 health check.

Run:  python src/check_setup.py

It checks that everything we need is in place. It only COUNTS files and never
prints their contents, so no personal data appears on screen.
"""
import shutil
import socket
import sys
import urllib.request
from collections import Counter

from config import settings, PROJECT_DIR

OK, BAD = "[ OK ]", "[FAIL]"
problems = 0


def report(passed: bool, message: str, hint: str = "") -> None:
    global problems
    print(f"{OK if passed else BAD} {message}")
    if not passed:
        problems += 1
        if hint:
            print(f"       -> {hint}")


print("=== 1. Python ===")
report(sys.version_info >= (3, 10), f"Python {sys.version.split()[0]}", "Install Python 3.10 or newer")

print("\n=== 2. Settings (.env) ===")
report((PROJECT_DIR / ".env").exists(), ".env file exists", "Copy .env.example to .env")
report(settings.legacy_dir.exists(), f"LEGACY_DIR found: {settings.legacy_dir}",
       "Set LEGACY_DIR in .env to the folder that has docker-compose.yml")

print("\n=== 3. Exported files (counts only) ===")
expected = ["LEGACY_JOB_LIST.txt", "LEGACY_CONTAINER_LIST.csv", "LEGACY_CHARGES.csv",
            "SE16_PTYMST.txt", "SE16_CUSREF.txt", "SE16_PRMMST.txt", "Ops_Tracker.xlsx"]
for name in expected:
    report((settings.exports_dir / name).exists(), name,
           "Start the legacy system and wait until exports/ is filled")
ref_files = list(settings.exports_dir.glob("REF_*.csv"))
report(len(ref_files) > 0, f"REF_*.csv files: {len(ref_files)}")

emails = list((settings.exports_dir / "emails").glob("*.eml"))
report(len(emails) > 0, f"emails/*.eml: {len(emails)} (expected about 570)")

docs = list((settings.exports_dir / "documents").rglob("*.pdf"))
report(len(docs) > 0, f"documents/*.pdf: {len(docs)}")

print("\n=== 4. Company files (counts only) ===")
procs = list((settings.company_dir / "procedures").rglob("*.pdf"))
cases = list((settings.company_dir / "closed_cases").rglob("*.pdf"))
report(len(procs) > 0, f"procedures PDFs: {len(procs)}")
report(len(cases) > 0, f"closed_cases PDFs: {len(cases)} (expected 180)")
for name in ["procedures/PROCEDURE_REGISTER.csv", "closed_cases/CASE_INDEX.csv",
             "telegram_contacts.csv", "sample_messages.csv"]:
    report((settings.company_dir / name).exists(), name)

print("\n=== 5. Legacy system and test tools ===")
for label, url in [("Job system screens", "http://127.0.0.1:8081/"),
                   ("Telegram simulator", "http://127.0.0.1:8082/")]:
    try:
        urllib.request.urlopen(url, timeout=5)
        report(True, f"{label} at {url}")
    except Exception as exc:  # noqa: BLE001 - we only want a yes/no here
        report(False, f"{label} at {url} ({exc.__class__.__name__})",
               "Run system_start.bat (or docker compose up -d) in the legacy folder")

try:
    with socket.create_connection((settings.smtp_host, settings.smtp_port), timeout=5):
        report(True, f"SMTP test mailbox at {settings.smtp_host}:{settings.smtp_port}")
except OSError:
    report(False, f"SMTP test mailbox at {settings.smtp_host}:{settings.smtp_port}")

print("\n=== 6. Tools we will need later ===")
report(shutil.which("tesseract") is not None, "Tesseract OCR (for scanned PDFs, Part 4)",
       "Install it later; Windows: https://github.com/UB-Mannheim/tesseract/wiki")
report(shutil.which("git") is not None, "Git")

# A quick look at what kinds of files are in documents/ (by extension only).
if docs:
    sizes = Counter("big (>1 MB)" if p.stat().st_size > 1_000_000 else "small" for p in docs)
    print(f"\n       documents by size: {dict(sizes)}")

print("\n" + ("All good! Ready for Part 2." if problems == 0
              else f"{problems} problem(s) above. Fix them, then run again."))