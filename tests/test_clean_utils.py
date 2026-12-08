"""Tests for the cleaning helpers. Made-up values only (no project data).

Run:  python tests/test_clean_utils.py
"""
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from clean_utils import is_valid_container, normalise_container, parse_amount, parse_date, parse_number  # noqa: E402


def test_dates():
    assert parse_date("20.11.2026") == date(2026, 11, 20)
    assert parse_date("05.07.26") == date(2026, 7, 5)       # 2-digit year
    assert parse_date("") is None


def test_amounts():
    assert parse_amount("720,00") == Decimal("720.00")
    assert parse_amount("1.320,00") == Decimal("1320.00")    # dot = thousands
    assert parse_amount("12.345.678,90") == Decimal("12345678.90")
    assert parse_amount("150,00-") == Decimal("-150.00")     # trailing minus
    assert parse_amount("") is None


def test_numbers_both_styles():
    """Seen in the real documents (8 Dec): '2.280,4 KG' next to '2,280.4 KG'."""
    assert parse_number("2,280.4") == parse_number("2.280,4") == 2280.4
    assert parse_number("12,450.00 KG") == parse_number("12.450,00") == 12450
    assert parse_number("1,656") == parse_number("1.656") == 1656
    assert parse_number("2,5") == 2.5
    assert parse_number("1,234,567") == 1234567
    assert parse_number("abc") is None


def test_containers():
    for messy in ["CSQU 305438 3", "csqu-3054383", "CSQU3054383", " csqu 3054383 "]:
        assert normalise_container(messy) == "CSQU3054383"
    assert is_valid_container("CSQU3054383")          # the textbook ISO 6346 example
    assert not is_valid_container("CSQU3054384")      # wrong check digit
    assert not is_valid_container("CSQU305438")       # too short


if __name__ == "__main__":
    for name, function in list(globals().items()):
        if name.startswith("test_"):
            function()
            print(f"[ OK ] {name}")
    print("All tests passed.")