"""Show column NAMES and the SHAPE of values, never the values themselves.

Run:  python src/peek_headers.py

Shape: every letter becomes A/a and every digit becomes 9.
  'Ahmad Ali'       -> 'Aaaaa Aaa'
  '900101-14-5678'  -> '999999-99-9999'
So we can see the FORMAT of a column (to write a parser) without seeing personal data.
Still read the output yourself before sharing it: header rows are printed as they are.
"""
import csv
import io
import re

from clean_utils import read_legacy_text
from config import settings

MAX_SHAPE = 40


def shape(value) -> str:
    text = "" if value is None else str(value)
    text = re.sub(r"[A-Z]", "A", text)
    text = re.sub(r"[a-z]", "a", text)
    text = re.sub(r"\d", "9", text)
    text = re.sub(r"[^\x00-\x7f]", "?", text)       # accented letters etc.
    return text[:MAX_SHAPE] + ("..." if len(text) > MAX_SHAPE else "")


def describe_columns(header: list[str], rows: list[list[str]]) -> None:
    """For every column: how many rows are filled, and the shape of 2 example values."""
    for index, name in enumerate(header):
        values = [row[index].strip() for row in rows if index < len(row) and row[index].strip()]
        examples = " | ".join(shape(v) for v in values[:2])
        print(f"    {name[:28]:<28} filled {len(values):>4}/{len(rows):<4} {examples}")


def peek_table_file(path) -> None:
    text = read_legacy_text(path)
    lines = text.splitlines()
    # SE16 downloads start with title lines ("Data Browser: Table ..."), so the header is
    # the first line that contains a delimiter at least twice.
    header_at, delimiter = 0, ","
    for index, line in enumerate(lines):
        best = max(["\t", ";", ","], key=line.count)
        if line.count(best) >= 2:
            header_at, delimiter = index, best
            break
    for line in lines[:header_at]:
        if line.strip():
            print(f"    (line above header) {shape(line)}")
    rows = list(csv.reader(io.StringIO("\n".join(lines[header_at:])), delimiter=delimiter))
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    # Skip separator lines such as "-----" directly under the header.
    data = [row for row in rows[1:] if not set("".join(row).strip()) <= set("-=| ")]
    print(f"\n### {path.name}  (delimiter={delimiter!r}, header on line {header_at + 1}, rows={len(data)})")
    describe_columns([h.strip() for h in rows[0]], data)


def peek_excel(path) -> None:
    from openpyxl import load_workbook   # imported here so the rest works without it

    workbook = load_workbook(path, read_only=True, data_only=True)
    print(f"\n### {path.name}  sheets={workbook.sheetnames}")
    for sheet in workbook.worksheets:
        rows = [["" if v is None else str(v) for v in row] for row in sheet.iter_rows(values_only=True)]
        rows = [row for row in rows if any(cell.strip() for cell in row)]
        print(f"\n  --- sheet {sheet.title!r}: {len(rows)} non-empty rows")
        # The header is usually the first row with 2+ filled cells (layouts differ per sheet).
        header_at = next((i for i, row in enumerate(rows) if sum(1 for c in row if c.strip()) >= 2), None)
        if header_at is None:
            continue
        for i in range(header_at):                     # title rows above the header: shape only
            print(f"    (row above header) {[shape(c) for c in rows[i] if c.strip()]}")
        header = [c.strip() or f"col{n}" for n, c in enumerate(rows[header_at])]
        print(f"    header (non-empty row {header_at + 1}): {header}")
        describe_columns(header, rows[header_at + 1:])


def main() -> None:
    exports = settings.exports_dir
    for path in sorted(exports.glob("SE16_*.txt")) + sorted(exports.glob("REF_*.csv")):
        peek_table_file(path)
    peek_excel(exports / "Ops_Tracker.xlsx")


if __name__ == "__main__":
    main()