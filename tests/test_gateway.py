"""Tests for the privacy gateway. Made-up values only, temporary vault.

Run:  python tests/test_gateway.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from cryptography.fernet import Fernet  # noqa: E402

from gateway import LeakBlocked, PrivacyGateway  # noqa: E402
from vault import Vault  # noqa: E402

FOLDER = tempfile.TemporaryDirectory()
VAULT = Vault(Path(FOLDER.name) / "t.db", Fernet.generate_key().decode())
VAULT.tokenize("PERSON", "Lina Ujian")
VAULT.tokenize("ORG_INDIVIDUAL", "Hafiz Ujian Enterprise")
VAULT.tokenize("PHONE", "+60 12-000 7777")
GATEWAY = PrivacyGateway(VAULT)


def masked(text: str) -> str:
    return GATEWAY.mask(text, source="test").text


def test_patterns():
    out = masked("IC 900101-14-0000, 900101140000, phone +60 12-000 1234, 03-0000 2222, a.b@x.example")
    for secret in ["900101", "000 1234", "0000 2222", "a.b@x.example"]:
        assert secret not in out, out


def test_bank_account():
    out = masked("Payment: T/T 30 days. Bank A/C: 5123-456789. Account No: 1234 5678 9012")
    assert "456789" not in out and "9012" not in out, out


def test_known_number_in_odd_ocr_shape():
    """Seen on 8 Dec: OCR wrote a known phone in a shape the phone regex missed, so the final
    check blocked 3 documents. The known-number layer now replaces it."""
    out = masked("Tel 6012 000 7777 and 012 0007777")
    assert "7777" not in out, out


def test_vehicle_plate_on_delivery_order():
    out = masked("Driver: Encik Zul Kifli IC: 900101-14-0000 Vehicle: WXY 1234")
    assert "WXY" not in out and "Zul" not in out and "900101" not in out, out


def test_business_numbers_stay():
    text = "Reg 202001012345, IM260001, TZWU8129542, PLCN26188348, K1/26/PKG/0000001, RM 1.320,00, 2026-06-14"
    assert masked(text) == text, "shipment facts must not be masked"


def test_known_names_and_variants():
    out = masked("Lina Ujian, LINA UJIAN, Hafiz Ujian Enterpris and Hafiz Ujian called.")
    assert "Lina" not in out and "LINA" not in out and "Hafiz" not in out, out
    assert out.count("[ORG_INDIVIDUAL_1]") == 2


def test_structure():
    out = masked("Dear Encik Zul Kifli,\nHi Ahmad, please check.\nHi team, ok.\nBest regards,\nRina Staf\nTel: 03-0000 1111")
    for name in ["Zul", "Ahmad", "Rina"]:
        assert name not in out, out
    assert "Hi team" in out, "'team' is not a name"


def test_false_positives_found_in_review():
    """Words that were wrongly learned as names during the first real run (8 Dec)."""
    out = masked("Dear Valued Customer,\nDear Valued Customers,\nDear Shipper,\nok")
    assert "[PERSON" not in out, out
    out = masked("Best regards,\nTestman Haulage\n")
    assert "Testman" not in out and out.strip().endswith("Haulage"), out


def test_same_person_same_token():
    first, second = masked("Lina Ujian called"), masked("lina ujian emailed")
    assert first.split()[0] == second.split()[0]


def test_final_check_blocks():
    GATEWAY.reload()
    try:
        GATEWAY.assert_clean("leaked: Lina Ujian")
        raise AssertionError("should have been blocked")
    except LeakBlocked:
        pass


if __name__ == "__main__":
    for name, function in list(globals().items()):
        if name.startswith("test_"):
            function()
            print(f"[ OK ] {name}")
    print("All gateway tests passed.")