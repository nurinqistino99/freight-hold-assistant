"""Part 3b: the privacy gateway. EVERY text that goes to the AI passes through mask().

Layers (in this order):
  1. Patterns  : IC numbers (date checked), emails, phone numbers
  2. Dictionary: every name already in the vault (contacts, staff, sole-proprietor companies)
  3. Structure : names after a title (Encik, Puan, Mr ...), in a greeting ("Dear Siti,")
                 and the name line of an email signature ("Best regards," + next line)
  4. Final check: the masked text is searched again for every real value in the vault.
                 If anything is still there, the text is BLOCKED (raises LeakBlocked).

Try it:  python src/gateway.py --demo
"""
import re
import sys
from dataclasses import dataclass, field

from vault import Vault, normalise

# --------------------------------------------------------------- layer 1
IC_RE = re.compile(r"(?<!\d)(\d{2})(\d{2})(\d{2})[- ]?(\d{2})[- ]?(\d{4})(?!\d)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE_RE = re.compile(
    r"(?<![\w/])(?:"
    r"(?:\+?60[\s-]?|0)(?:1\d|[3-9])[\s-]?\d{3,4}[\s-]?\d{4}"      # Malaysia: +60 12-555 1234, 03-1234 5678
    r"|\+\d{1,3}[\s-]?\(?\d{1,4}\)?[\s-]?\d{3,4}[\s-]?\d{3,4}"      # other countries: +86 21 5555 1234
    r")(?![\w/])"
)
# Bank accounts: the AI never needs one, and a sole proprietor's account is personal data.
BANK_RE = re.compile(r"\b(?P<label>(?:bank\s*)?(?:a/c|acc(?:ount)?\.?)\s*(?:no\.?|number|#)?\s*:?\s*)(?P<num>\d[\d -]{5,20}\d)",
                     re.I)
# Vehicle plates (lorry of a named driver on a delivery order): only next to a vehicle label,
# so container numbers and codes are never touched.
PLATE_RE = re.compile(r"\b(?P<label>(?:vehicle|lorry|truck|prime mover|kenderaan|no\.? plat|plate)\s*(?:no\.?)?\s*:?\s*)"
                      r"(?P<plate>[A-Z]{1,3}\s?\d{1,4}\s?[A-Z]?)\b", re.I)
PASSPORT_RE = re.compile(r"\b(?:passport|pasport)\s*(?:no\.?|number|#)?\s*:?\s*([A-Z]{1,2}\d{6,9})\b", re.I)


def looks_like_ic(match: re.Match) -> bool:
    """12 digits are also company registration numbers (202001012345). An IC starts with a real
    date (YYMMDD), so month 01-12 and day 01-31; a registration number like 2020 01 ... fails that."""
    _, month, day = (int(match[i]) for i in (1, 2, 3))
    return 1 <= month <= 12 and 1 <= day <= 31


# --------------------------------------------------------------- layer 3
TITLES = (r"En\.?|Encik|Pn\.?|Puan|Cik|Tuan|Sdr\.?|Sdri\.?|Dato'?|Datin|Datuk|Tan Sri|Dr\.?|"
          r"Haji|Hajah|Hj\.?|Mr\.?|Mrs\.?|Ms\.?|Miss|Mdm\.?|Madam")
NAME_WORDS = r"[A-Z][a-zA-Z'\-]+(?:\s+(?:bin|binti|bte|a/l|a/p|b\.|bt\.|[A-Z][a-zA-Z'\-]+)){0,3}"
TITLE_NAME_RE = re.compile(rf"\b(?P<title>{TITLES})\s+(?P<name>{NAME_WORDS})")
GREETING_RE = re.compile(rf"^(?P<greet>Dear|Hi|Hello|Hai|Salam|Assalamualaikum)\s+(?P<name>{NAME_WORDS})\s*[,!]",
                         re.M)
NOT_NAMES = {"team", "all", "sir", "madam", "sir/madam", "customer", "customers", "colleagues",
             "valued", "ops", "operations", "accounts", "finance", "everyone", "there", "both",
             "import", "export", "cs", "customer service", "partner", "partners",
             "valued customer", "valued customers", "shipper", "shippers", "consignee", "consignees",
             "forwarder", "haulier", "hauliers", "agent", "carrier", "sales", "accounts team",
             "finance team", "ops team", "operations team", "customs", "colleague"}
# "Mazlan Haulage": the owner's name is personal data, the business word is useful to the AI.
COMPANY_SUFFIX_RE = re.compile(r"^(?P<owner>.+?)\s+(?P<suffix>Haulage|Transport|Trucking|Trading|Enterprises?|"
                               r"Logistics|Services|Express|Freight|Motor|Agency)$", re.I)
CLOSING_RE = re.compile(r"^\s*(best regards|kind regards|warm regards|regards|thanks|thank you|"
                        r"terima kasih|sekian|salam hormat|yours sincerely|sincerely|cheers|br)\s*[,.!]?\s*$",
                        re.I)


NUMBER_RUN_RE = re.compile(r"\+?\d[\d \-().]{6,}\d")


def number_candidates(text: str) -> set[str]:
    """Every phone-like or IC-like number in the text, as normalised digits (exact matching).
    Separate numbers are never glued together, so a job number next to a container number
    cannot accidentally look like a phone number."""
    found = set()
    for run in NUMBER_RUN_RE.findall(text or ""):
        for part in re.split(r"\s{2,}|\s(?=\+)", run):       # two numbers side by side
            digits = re.sub(r"\D", "", part)
            if len(digits) >= 8:
                found.add(digits)
                if digits.startswith("60"):
                    found.add("0" + digits[2:])
    return found


class LeakBlocked(Exception):
    """Raised when masked text still contains a real value from the vault."""


@dataclass
class MaskResult:
    text: str
    counts: dict = field(default_factory=dict)     # e.g. {"PERSON": 3, "PHONE": 1}


class PrivacyGateway:
    def __init__(self, vault: Vault | None = None):
        self.vault = vault or Vault()
        self.reload()

    def reload(self) -> None:
        """Build the dictionary (layer 2) and the final-check list (layer 4) from the vault."""
        self._known: list[tuple[str, str]] = []     # (real value, token), longest first
        self._check: list[tuple[str, str]] = []     # (normalised real value, kind)
        self._known_numbers: dict[str, str] = {}    # normalised digits -> token
        for token, kind, value in self.vault.all_values():
            if kind in {"PHONE", "IC", "BANK"}:
                self._known_numbers[normalise(kind, value)] = token
            if kind in {"PERSON", "ORG_INDIVIDUAL", "ADDRESS"} and len(value.strip()) >= 3:
                self._known.append((value.strip(), token))
                if kind == "ORG_INDIVIDUAL":
                    # "Mohd Hafiz Enterprise" also appears as "Mohd Hafiz Enterpris" (job list cuts
                    # names at 21 characters) and the owner's name "Mohd Hafiz" can appear alone.
                    if len(value) > 21:
                        self._known.append((value[:21].strip(), token))
                    owner = re.sub(r"\s+(enterprises?|enterpris\w*|trading|services?|resources|store|"
                                   r"agency|motors?|& ?co\.?)\s*$", "", value.strip(), flags=re.I)
                    if owner != value.strip() and len(owner) >= 5:
                        self._known.append((owner, token))
                        for cut in range(len(owner) + 1, len(value.strip())):
                            self._known.append((value.strip()[:cut].strip(), token))  # every cut
            self._check.append((normalise(kind, value), kind))
        self._known.sort(key=lambda item: len(item[0]), reverse=True)
        self._known_re = None
        if self._known:
            alternatives = "|".join(re.escape(value) for value, _ in self._known)
            self._known_re = re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)", re.I)
            self._token_of = {value.lower(): token for value, token in self._known}

    # ----------------------------------------------------------------- mask
    def mask(self, text: str, source: str = "", learn: bool = True) -> MaskResult:
        """Replace personal data with tokens. learn=True adds newly found names to the vault."""
        counts: dict[str, int] = {}
        created_before = self.vault.created
        text = text or ""

        def token_for(kind: str, value: str) -> str:
            if kind == "PERSON":
                split = COMPANY_SUFFIX_RE.match(value.strip())
                if split:            # keep "Haulage", hide the owner's name
                    return f"{token_for('PERSON', split['owner'])} {split['suffix']}"
            counts[kind] = counts.get(kind, 0) + 1
            if learn:
                return self.vault.tokenize(kind, value, source)
            return self.vault.lookup(kind, value) or f"[{kind}]"

        # Layer 1: patterns
        text = IC_RE.sub(lambda m: token_for("IC", m[0]) if looks_like_ic(m) else m[0], text)
        text = EMAIL_RE.sub(lambda m: token_for("EMAIL", m[0]), text)
        text = PHONE_RE.sub(lambda m: token_for("PHONE", m[0]), text)
        text = PLATE_RE.sub(lambda m: m["label"] + token_for("PLATE", m["plate"]), text)
        text = BANK_RE.sub(lambda m: m["label"] + token_for("BANK", m["num"]), text)
        text = PASSPORT_RE.sub(lambda m: m[0].replace(m[1], token_for("PASSPORT", m[1])), text)

        # Layer 2a: numbers we already know (OCR may write a known phone in a shape the regex misses)
        if self._known_numbers:
            def known_number(m: re.Match) -> str:
                for part in re.split(r"\s{2,}|\s(?=\+)", m[0]):
                    digits = re.sub(r"\D", "", part)
                    for candidate in (digits, "0" + digits[2:] if digits.startswith("60") else None):
                        if candidate and candidate in self._known_numbers:
                            token = self._known_numbers[candidate]
                            kind = token[1:token.rindex("_")]
                            counts[kind] = counts.get(kind, 0) + 1
                            return m[0].replace(part, token)
                return m[0]
            text = NUMBER_RUN_RE.sub(known_number, text)

        # Layer 2b: names we already know
        if self._known_re:
            def known(m: re.Match) -> str:
                token = self._token_of[m[0].lower()]
                kind = token[1:token.rindex("_")]
                counts[kind] = counts.get(kind, 0) + 1
                return token
            text = self._known_re.sub(known, text)

        # Layer 3: structure
        def titled(m: re.Match) -> str:
            if m["name"].lower() in NOT_NAMES:
                return m[0]
            return f"{m['title']} {token_for('PERSON', m['name'])}"
        text = TITLE_NAME_RE.sub(titled, text)

        def greeting(m: re.Match) -> str:
            if m["name"].lower() in NOT_NAMES:
                return m[0]
            return m[0].replace(m["name"], token_for("PERSON", m["name"]), 1)
        text = GREETING_RE.sub(greeting, text)

        lines = text.split("\n")
        for i, line in enumerate(lines[:-1]):
            if CLOSING_RE.match(line):
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                candidate = lines[j].strip() if j < len(lines) else ""
                # A name line: 1-6 words, letters only, not already a token
                if candidate and "[" not in candidate and re.fullmatch(r"[A-Za-z'.\-/ ]{2,60}", candidate) \
                        and len(candidate.split()) <= 6 and candidate.lower() not in NOT_NAMES:
                    lines[j] = lines[j].replace(candidate, token_for("PERSON", candidate))
        text = "\n".join(lines)

        if self.vault.created != created_before:
            self.reload()          # newly learned names are found everywhere from now on

        # Layer 4: final check
        self.assert_clean(text)
        return MaskResult(text, counts)

    def assert_clean(self, text: str) -> None:
        lowered = " ".join(text.lower().split())
        numbers = number_candidates(text)
        for value, kind in self._check:
            if kind in {"PHONE", "IC", "BANK"}:
                if value in numbers:
                    raise LeakBlocked(f"a {kind} value is still in the text")
            elif len(value) >= 4 and re.search(rf"(?<!\w){re.escape(value)}(?!\w)", lowered):
                raise LeakBlocked(f"a {kind} value is still in the text")

    # ------------------------------------------------------------ structured
    def mask_name(self, name: str, is_individual: bool, source: str = "") -> str:
        """Company names stay (not personal data). A sole proprietor's name is a person's name."""
        if not name or not is_individual:
            return name
        # A cut or partial spelling of a name we know gets the SAME token as the full name.
        known = self._known_re and self._token_of.get(name.strip().lower())
        return known or self.vault.tokenize("ORG_INDIVIDUAL", name, source)

    def mask_staff(self, name: str, source: str = "") -> str:
        return self.vault.tokenize("PERSON", name, source) if name else name


def demo() -> None:
    """Fake sentences only. Uses a temporary vault, so the real vault is not touched."""
    import tempfile
    from pathlib import Path
    from cryptography.fernet import Fernet

    with tempfile.TemporaryDirectory() as folder:
        vault = Vault(Path(folder) / "demo.db", Fernet.generate_key().decode())
        vault.tokenize("PERSON", "Ali Test", "demo")                 # a contact we already know
        vault.tokenize("ORG_INDIVIDUAL", "Testa Bin Contoh Enterprise", "demo")
        gateway = PrivacyGateway(vault)
        samples = [
            "Dear Puan Siti Contoh,\nPlease call Ali Test at +60 12-000 1234 or ali.test@demo.example.\n"
            "Copy of IC 900101-14-0000 attached. Company reg 202001012345 is fine.\n"
            "Container TZWU8129542, job IM260001, B/L PLCN26188348, form K1/26/PKG/0000001.\n"
            "Best regards,\nRazak Contoh\nOperations Executive\nTel: 03-0000 1111",
            "Hi Ahmad, customer Testa Bin Contoh Enterpris asks why IM260001 is held. "
            "Testa Bin Contoh called again. Hi team, noted.",
        ]
        for sample in samples:
            result = gateway.mask(sample, source="demo")
            print("----- BEFORE\n" + sample + "\n----- AFTER\n" + result.text + f"\n----- counts {result.counts}\n")


if __name__ == "__main__":
    if "--demo" in sys.argv:
        demo()
    else:
        print(__doc__)