"""Part 6 preparation: what is in company_files/ (procedures, closed cases, Telegram files).

Run:  python src/peek_company.py

Safe to run while process_documents.py is busy in another terminal.
Shows: register and index columns, small categorical values (passed through the gateway),
page counts, how sections are numbered, and the masked first lines of one procedure.
Telegram files: column names and SHAPES only (they hold personal data).
"""
import csv
import re
from collections import Counter

from config import settings
from gateway import LeakBlocked, PrivacyGateway
from pdf_tools import MIN_TEXT_CHARS, open_pdf, page_text
from peek_headers import describe_columns, shape

COMPANY = settings.company_dir
SAFE_COLUMN_RE = re.compile(r"status|version|categor|type|lang|outcome|result|complete|direction|"
                            r"superseded|current|effective|valid", re.I)
SECTION_RE = re.compile(r"^\s*(\d+(?:\.\d+){0,3})[.)]?\s+\S")


def read_rows(path):
    with open(path, encoding="utf-8-sig", errors="replace") as handle:
        sample = handle.read(2048)
        handle.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:            # one column only: nothing to sniff
            dialect = csv.excel
        return list(csv.reader(handle, dialect))


def show_index(path, gateway) -> None:
    rows = [r for r in read_rows(path) if any(c.strip() for c in r)]
    header, data = rows[0], rows[1:]
    print(f"\n### {path.relative_to(COMPANY)}  rows={len(data)}")
    describe_columns(header, data)
    # Values are shown ONLY for columns whose NAME says they are safe (allow-list). A column such
    # as 'handler' can have few distinct values too, but those are people's names.
    for i, name in enumerate(header):
        if not SAFE_COLUMN_RE.search(name):
            continue
        values = Counter(r[i].strip() for r in data if i < len(r) and r[i].strip())
        if 0 < len(values) <= 12:
            try:
                shown = {gateway.mask(v, "peek", learn=False).text: n for v, n in values.items()}
            except LeakBlocked:
                shown = "(blocked by gateway)"
            print(f"    values of {name!r}: {shown}")


def show_pdfs(folder, gateway, sample_lines: int) -> None:
    files = sorted(folder.rglob("*.pdf"))
    pages, kinds, numbering = Counter(), Counter(), Counter()
    first_text = None
    for path in files:
        pdf = open_pdf(path)
        texts = [page_text(pdf, i) for i in range(len(pdf))]
        pdf.close()
        pages[len(texts)] += 1
        kinds["text" if all(len(t.strip()) >= MIN_TEXT_CHARS for t in texts) else "has scanned pages"] += 1
        for t in texts:
            for line in t.splitlines():
                match = SECTION_RE.match(line)
                if match:
                    numbering[f"{match[1].count('.') + 1}-level"] += 1
        if first_text is None and texts:
            first_text = (path.name, texts[0])
    print(f"\n### {folder.name}/  PDFs={len(files)}")
    print(f"    pages per PDF : {dict(sorted(pages.items()))}")
    print(f"    kinds         : {dict(kinds)}")
    print(f"    numbered lines: {dict(numbering)}  (e.g. '4.2 Customs query' = 2-level)")
    print(f"    file names look like: {sorted({shape(f.stem) for f in files})[:6]}")
    if first_text and sample_lines:
        name, text = first_text
        try:
            masked = gateway.mask(text, "peek", learn=False).text
        except LeakBlocked:
            print("    (sample blocked by gateway)")
            return
        print(f"    --- first {sample_lines} lines of {name} (masked)")
        for line in [l for l in masked.splitlines() if l.strip()][:sample_lines]:
            print(f"    | {line[:110]}")


def main() -> None:
    gateway = PrivacyGateway()
    for name in ["procedures/PROCEDURE_REGISTER.csv", "closed_cases/CASE_INDEX.csv"]:
        show_index(COMPANY / name, gateway)
    show_pdfs(COMPANY / "procedures", gateway, sample_lines=30)
    show_pdfs(COMPANY / "closed_cases", gateway, sample_lines=0)   # cases may hold personal data

    for name in ["telegram_contacts.csv", "sample_messages.csv"]:
        rows = [r for r in read_rows(COMPANY / name) if any(c.strip() for c in r)]
        print(f"\n### {name}  rows={len(rows) - 1}  (shapes only)")
        describe_columns(rows[0], rows[1:])


if __name__ == "__main__":
    main()