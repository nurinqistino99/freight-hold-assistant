"""Part 3c: LEAK TEST. Proves that what the AI can see contains no personal data.

Run:  python src/leak_test.py                      scan data/masked, logs, prompts
      python src/leak_test.py some/other/folder    scan other folders too

How it works:
  1. Canary check: we first hide fake personal data in a test text and make sure the scanner
     finds it. A scanner that finds nothing because it is broken would prove nothing.
  2. Every real value in the vault (names, phones, emails, IC numbers, addresses) is searched
     for in every text file. Phone and IC numbers are compared digits-only, so "012-555 1234"
     and "0125551234" both count.
  3. Patterns (IC, phone, email) catch personal data that is NOT in the vault.
Findings are reported as file + kind + count. The values themselves are never printed.
The report (logs/leak_test_report.md) contains no personal data, so it may be committed.
"""
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from config import PROJECT_DIR, settings
from gateway import EMAIL_RE, IC_RE, PHONE_RE, looks_like_ic, number_candidates
from vault import Vault, normalise

TEXT_TYPES = {".txt", ".csv", ".json", ".jsonl", ".md", ".log"}
SKIP_NAMES = {"leak_test_report.md"}


class Scanner:
    def __init__(self, values: list[tuple[str, str]]):
        self.words, self.numbers = [], []
        for kind, value in values:
            norm = normalise(kind, value)
            if kind in {"PHONE", "IC", "BANK"}:
                if len(norm) >= 8:
                    self.numbers.append((kind, norm))
            elif len(norm) >= 4:
                self.words.append((kind, norm))

    def scan(self, text: str) -> Counter:
        found = Counter()
        lowered = " ".join(text.lower().split())
        for kind, value in self.words:
            if value in lowered and re.search(rf"(?<!\w){re.escape(value)}(?!\w)", lowered):
                found[f"vault {kind}"] += 1
        # exact comparison of every phone-like / IC-like number (digits only)
        numbers = number_candidates(text)
        for kind, value in self.numbers:
            if value in numbers:
                found[f"vault {kind}"] += 1
        found["pattern IC"] += sum(1 for m in IC_RE.finditer(text) if looks_like_ic(m))
        found["pattern EMAIL"] += len(EMAIL_RE.findall(text))
        found["pattern PHONE"] += len(PHONE_RE.findall(text))
        return +found        # drop zero counts


def canary_check(scanner: Scanner) -> bool:
    canary = Scanner([("PERSON", "Canary Testperson"), ("PHONE", "+60 12-999 8877")])
    text = "Hello Canary Testperson, call 012-9998877, IC 880808-08-8888, x@canary.example"
    found = canary.scan(text)
    return all(found[k] for k in ["vault PERSON", "vault PHONE", "pattern IC", "pattern EMAIL", "pattern PHONE"])


def main() -> None:
    folders = [settings.data_dir / "masked", PROJECT_DIR / "index", PROJECT_DIR / "logs", PROJECT_DIR / "prompts"]
    folders += [Path(arg) for arg in sys.argv[1:]]
    vault = Vault()
    scanner = Scanner([(kind, value) for _, kind, value in vault.all_values()])

    lines = [f"# Leak test report", f"Run: {datetime.now().isoformat(timespec='seconds')}",
             f"Vault values checked: {len(scanner.words) + len(scanner.numbers)} "
             f"(by kind: {vault.counts()})"]
    canary_ok = canary_check(scanner)
    lines.append(f"Canary check (scanner finds planted fake data): {'PASS' if canary_ok else 'FAIL'}")

    files, findings = 0, {}
    for folder in folders:
        if not folder.exists():
            lines.append(f"- folder not found (skipped): {folder.name}")
            continue
        for path in sorted(folder.rglob("*")):
            if path.suffix.lower() in TEXT_TYPES and path.name not in SKIP_NAMES:
                files += 1
                found = scanner.scan(path.read_text(encoding="utf-8", errors="replace"))
                if found:
                    findings[str(path.relative_to(PROJECT_DIR))] = dict(found)

    total = Counter()
    for found in findings.values():
        total.update(found)
    passed = canary_ok and not findings
    lines += [f"Folders: {', '.join(f.name for f in folders)}", f"Files scanned: {files}",
              f"Findings: {dict(total) or 'none'}", f"RESULT: {'PASS' if passed else 'FAIL'}"]
    if findings:
        lines.append("\n## Files with findings (kind and count only)")
        lines += [f"- {name}: {found}" for name, found in list(findings.items())[:50]]

    report = "\n".join(lines)
    (PROJECT_DIR / "logs").mkdir(exist_ok=True)
    (PROJECT_DIR / "logs" / "leak_test_report.md").write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()