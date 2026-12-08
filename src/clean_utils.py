"""Small helpers to turn messy legacy values into clean Python values.

Every function here is "pure": text in, clean value out, no files touched.
That makes them easy to test (see tests/test_clean_utils.py).
"""
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path


def read_legacy_text(path: Path) -> str:
    """Legacy reports are cp1252 (old Windows). Try utf-8 first, then cp1252."""
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def parse_date(text: str) -> date | None:
    """'20.11.2026' or '20.11.26' -> date(2026, 11, 20). Blank -> None."""
    text = (text or "").strip()
    if not text:
        return None
    match = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{2}|\d{4})", text)
    if not match:
        raise ValueError(f"not a dd.mm.yyyy date: {text!r}")
    day, month, year = (int(part) for part in match.groups())
    if year < 100:          # 2-digit year: 26 -> 2026
        year += 2000
    return date(year, month, day)


def parse_amount(text: str) -> Decimal | None:
    """European style money -> Decimal.

    '1.320,00'  -> 1320.00   (dot = thousands, comma = decimal)
    '150,00-'   -> -150.00   (trailing minus = negative, e.g. a credit note)
    '-150,00'   -> -150.00
    ''          -> None
    We use Decimal, not float, because float makes money errors (0.1 + 0.2 != 0.3).
    """
    text = (text or "").strip()
    if not text:
        return None
    negative = text.endswith("-") or text.startswith("-")
    text = text.strip("-").strip()
    text = text.replace(".", "").replace(",", ".")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"not an amount: {text!r}") from exc
    return -value if negative else value


def parse_number(text: str) -> float | None:
    """A number written in either style -> float. Documents mix both:
        '2,280.4'  -> 2280.4   (English: comma = thousands, dot = decimal)
        '2.280,4'  -> 2280.4   (European: dot = thousands, comma = decimal)
        '12,450'   -> 12450    (comma followed by exactly 3 digits = thousands)
        '2,5'      -> 2.5      (comma followed by 1-2 digits = decimal)
        '2.280'    -> 2280     ASSUMPTION: dot + exactly 3 digits = thousands (a 2.28 kg
                               container load is not realistic; written down in the README)
    """
    text = re.sub(r"[^\d.,-]", "", text or "")
    if not re.search(r"\d", text):
        return None
    if "," in text and "." in text:
        decimal = "," if text.rfind(",") > text.rfind(".") else "."
        thousands = "." if decimal == "," else ","
        text = text.replace(thousands, "").replace(decimal, ".")
    elif "," in text or "." in text:
        mark = "," if "," in text else "."
        if re.fullmatch(rf"-?\d{{1,3}}(\{mark}\d{{3}})+", text):
            text = text.replace(mark, "")            # thousands separators only
        else:
            text = text.replace(mark, ".") if text.count(mark) == 1 else text.replace(mark, "")
    try:
        return float(text)
    except ValueError:
        return None


# --- Container numbers (ISO 6346: 4 letters + 6 digits + 1 check digit) ---

def _iso6346_letter_values() -> dict[str, int]:
    values, number = {}, 10
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if number % 11 == 0:        # 11, 22, 33 are skipped by the standard
            number += 1
        values[letter] = number
        number += 1
    return values


_LETTER_VALUES = _iso6346_letter_values()


def normalise_container(text: str) -> str:
    """'HRDU 519352 2', 'tzwu-8129542', 'FQVU5223781' -> 'HRDU5193522' etc."""
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def is_valid_container(number: str) -> bool:
    """True if the format is right AND the check digit (last digit) is correct."""
    if not re.fullmatch(r"[A-Z]{4}\d{7}", number):
        return False
    total = 0
    for position, char in enumerate(number[:10]):
        value = _LETTER_VALUES[char] if char.isalpha() else int(char)
        total += value * (2 ** position)
    return (total % 11) % 10 == int(number[10])