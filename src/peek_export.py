"""Show the SHAPE of an export file so we can write a parser, with obvious personal data masked.

Run:  python src/peek_export.py LEGACY_JOB_LIST.txt
      python src/peek_export.py LEGACY_JOB_LIST.txt 60      (show 60 lines)

The masking here is simple (emails, phone numbers, IC numbers). It does NOT catch names,
so always read the output yourself before you share it with anyone, including an AI.
"""
import re
import sys

from config import settings

MASKS = [
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "<EMAIL>"),                 # emails
    (re.compile(r"\b\d{6}-?\d{2}-?\d{4}\b"), "<IC>"),                     # Malaysian IC: 900101-14-5678
    (re.compile(r"(\+?6?0)?1\d[- ]?\d{3,4}[- ]?\d{4}"), "<PHONE>"),        # mobile 012-345 6789
    (re.compile(r"\b0\d{1,2}[- ]?\d{3,4}[- ]?\d{4}\b"), "<PHONE>"),        # landline 03-1234 5678
    (re.compile(r"\b\d{3}-555\d? ?\d{4}\b|-555\d? ?\d{4}"), "<PHONE>"),     # project test numbers
]


def mask(line: str) -> str:
    for pattern, label in MASKS:
        line = pattern.sub(label, line)
    return line


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        return
    path = settings.exports_dir / sys.argv[1]
    max_lines = int(sys.argv[2]) if len(sys.argv) > 2 else 40

    raw = path.read_bytes()
    # The legacy reports are cp1252 (old Windows text). Try utf-8 first, fall back to cp1252.
    try:
        text, encoding = raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        text, encoding = raw.decode("cp1252"), "cp1252"

    lines = text.splitlines()
    print(f"# file={path.name} encoding={encoding} total_lines={len(lines)}")
    for number, line in enumerate(lines[:max_lines], start=1):
        # repr-like markers make tabs visible: a tab shows as  -->
        print(f"{number:>3}| {mask(line).replace(chr(9), ' --> ')}")


if __name__ == "__main__":
    main()