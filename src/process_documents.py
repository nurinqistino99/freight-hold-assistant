"""Part 4b: read every PDF in exports/documents (text and scanned), find what each page is,
split bundles, quarantine ID cards, pull out the fields we compare, link each document to its
job, and write a MASKED copy for the AI.

Run:  python src/process_documents.py            all PDFs (first run OCRs ~220 pages: be patient)
      python src/process_documents.py --limit 20 quick test on 20 PDFs

OCR runs on this computer only. Results are cached in data/ocr_cache/, so a second run is fast.

Writes
  data/clean/documents.csv      one row per document (a bundle gives several), fields unmasked
  data/clean/quarantine.csv     ID cards and unreadable pages: file + page + reason, NO text
  data/masked/documents.csv     the same rows with names masked (what the AI may see)
  data/masked/documents/<file>__p<page>.txt  masked page text, for evidence and citations
"""
import csv
import difflib
import hashlib
import json
import re
import sys
from collections import Counter

from clean_utils import is_valid_container, normalise_container, parse_number
from config import settings
from gateway import IC_RE, LeakBlocked, PrivacyGateway, looks_like_ic
from pdf_tools import MIN_TEXT_CHARS, available_languages, ocr_page, open_pdf, page_image, page_text

CLEAN = settings.data_dir / "clean"
MASKED = settings.data_dir / "masked"
CACHE = settings.data_dir / "ocr_cache"
UNREADABLE_CONFIDENCE = 40     # below this an OCR page is not trusted as evidence

# ---------------------------------------------------------------- page types
# The TITLE (first lines) decides the type. A packing list mentions "B/L No" lower down,
# so we look for a title word in the first 3 lines before looking further.
DOC_TYPES = [
    ("ID_CARD", r"mykad|kad pengenalan|identity card|warganegara"),
    ("PACKING_LIST", r"packing list|senarai pembungkusan"),
    ("INVOICE", r"commercial invoice|\binvoice\b|invois"),
    ("DELIVERY_ORDER", r"delivery order"),
    ("K1", r"\bK ?1\b|form k1|kastam no\.? ?1|import declaration"),
    ("K2", r"\bK ?2\b|form k2|kastam no\.? ?2|export declaration"),
    ("BILL_OF_LADING", r"bill of lading|sea ?way ?bill"),
    ("PERMIT", r"permit|licen[cs]e|certificate|approval|sijil|kelulusan"),
    ("NOTICE", r"notice|notis|arrival|demurrage|detention|advice"),
]


def classify(text: str) -> str:
    lines = [line for line in text.splitlines() if line.strip()]
    for window in (lines[:3], lines[:10]):
        head = "\n".join(window)
        for name, pattern in DOC_TYPES:
            if re.search(pattern, head, re.I):
                return name
    return "UNKNOWN"


def has_ic_number(text: str) -> bool:
    return any(looks_like_ic(m) for m in IC_RE.finditer(text))


# ---------------------------------------------------------------- fields
# Each standard field and the labels different forms (and OCR) use for it.
FIELD_LABELS = {
    "doc_no": ["b/l no", "b/l no.", "invoice no", "invoice no.", "declaration no", "declaration no.",
               "permit / application no", "permit / application no.", "do no", "do no.", "d/o no", "d/o no.",
               "packing list no"],
    "invoice_ref": ["invoice ref", "invoice ref."],
    "bl_no": ["b/l no", "b/l no.", "bill of lading no", "vessel / b/l"],
    "vessel": ["vessel / voyage", "vessel", "vessel / b/l"],
    "shipper": ["shipper", "seller", "exporter"],
    "consignee": ["consignee", "buyer", "importer", "released to", "release to", "deliver to"],
    "applicant": ["applicant"],
    "date": ["date", "date of issue", "submitted", "date issued"],
    "gross_weight": ["gross weight", "gross wt", "total gross weight", "weight"],
    "packages": ["packages", "no. of packages", "total packages", "cartons"],     # boxes (B/L, packing list)
    "quantity": ["quantity", "qty", "total quantity"],                          # units (invoice, K1, K2)
    "hs_code": ["hs code"],
    "description": ["description", "goods", "description of goods"],
    "status": ["status"],
}
ALL_LABELS = sorted({label for labels in FIELD_LABELS.values() for label in labels} |
                    {"notify party", "port of loading", "port of discharge", "container / seal", "containers",
                     "station", "declarant (licensed agent)", "incoterm", "attn", "contact", "container(s)",
                     "b/l"}, key=len, reverse=True)


def label_of(line: str) -> tuple[str | None, str]:
    """('consignee', rest of line) if the line starts with a known label. Fuzzy, for OCR typos."""
    clean = line.strip().lower().rstrip(":").strip()
    for label in ALL_LABELS:
        if clean == label or clean.startswith(label + ":") or clean.startswith(label + " "):
            rest = line.strip()[len(label):].lstrip(" :.")
            return label, rest
    if len(clean) <= 30:      # OCR may misread a letter: "CONS1GNEE"
        close = difflib.get_close_matches(clean, ALL_LABELS, n=1, cutoff=0.85)
        if close:
            return close[0], ""
    return None, ""


LABEL_WORDS = {w for label in ALL_LABELS for w in re.findall(r"[a-z]+", label)} | {"containers", "container", "seal"}


def looks_like_label(value: str) -> bool:
    """'CONTAINERS', 'CONSIGNEE', 'NOTIFY PARTY' are form labels, not values (seen on 8 Dec)."""
    if re.search(r"\d", value):              # '700 CARTONS' is a value, not a label
        return False
    words = re.findall(r"[a-z]+", value.lower())
    return bool(label_of(value)[0]) or (0 < len(words) <= 3 and value.strip().upper() == value.strip()
                                        and all(w in LABEL_WORDS for w in words))


def extract_fields(text: str, kind: str) -> dict:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    found: dict[str, str] = {}
    for i, line in enumerate(lines):
        label, rest = label_of(line)
        if not label:
            continue
        value = rest or (lines[i + 1] if i + 1 < len(lines) and not label_of(lines[i + 1])[0] else "")
        if value and looks_like_label(value):     # OCR left the value empty: the next LABEL is not a value
            value = ""
        for field, labels in FIELD_LABELS.items():
            if label in labels and field not in found and value:
                found[field] = value
    fields = {
        "doc_no": found.get("doc_no", ""), "invoice_ref": found.get("invoice_ref", ""),
        "bl_no": "", "vessel": found.get("vessel", "").split("/")[0].strip(),
        "shipper": found.get("shipper", ""), "consignee": found.get("consignee", ""),
        "applicant": found.get("applicant", ""), "date": found.get("date", ""),
        "gross_weight_kg": "", "packages": "", "quantity": "",
        "hs_code": re.sub(r"\D", "", found.get("hs_code", ""))[:8],
        "description": found.get("description", "")[:120], "status": found.get("status", "").upper(),
    }
    bl = re.search(r"\b[A-Z]{4}\d{8}\b", found.get("bl_no", "") + " " + text)
    fields["bl_no"] = bl[0] if bl else ""
    # GROSS weight only: a packing list total says "Net 9,999.9 kg Gross 9,999.9 kg" and the
    # first "kg" there is the NET weight (bug seen on the real PLs, 8 Dec).
    weight = (re.search(r"(\d[\d.,]*)\s*(kg|kgs|mt|tonnes?)\b", found.get("gross_weight", ""), re.I)
              or re.search(r"gross(?:\s*(?:weight|wt))?\.?\s*:?\s*(\d[\d.,]*)\s*(kg|kgs|mt|tonnes?)\b", text, re.I))
    number = parse_number(weight[1]) if weight else None
    if number is not None:
        fields["gross_weight_kg"] = round(number * 1000 if weight[2].lower() in {"mt", "tonne", "tonnes"} else number, 2)
    total = re.search(r"total\s*:?\s*(\d[\d.,]*)\s*(cartons?|ctns?|packages?|pkgs?|pallets?|bags?|drums?)", text, re.I)
    packages = re.search(r"(\d[\d.,]*)", found.get("packages", "")) or total
    number = parse_number(packages[1]) if packages else None
    if number is not None:
        fields["packages"] = int(round(number))
    units = re.search(r"(\d[\d.,]*)", found.get("quantity", ""))
    if units and parse_number(units[1]) is not None:
        fields["quantity"] = int(round(parse_number(units[1])))
    if kind == "INVOICE":      # sum the Qty column of item lines: "<description> 1,234 2.500 3,085.00"
        quantities = [parse_number(m[1]) for m in
                      re.finditer(r"^.+?\s(\d[\d.,]*)\s+\d[\d.,]*\s+\d[\d.,]*[.,]\d{2}\s*$", text, re.M)]
        if quantities and None not in quantities:
            fields["quantity"] = int(round(sum(quantities)))
    return fields


# ---------------------------------------------------------------- linking
OCR_DIGITS = str.maketrans({"O": "0", "o": "0", "D": "0", "Q": "0", "I": "1", "l": "1", "|": "1",
                            "S": "5", "s": "5", "B": "8", "Z": "2", "G": "6"})


def containers_in(text: str) -> set[str]:
    """Container numbers, also when OCR read a digit as a letter ('KMRU 14360B9' -> KMRU1436089).
    A repaired number is only accepted if its ISO 6346 check digit is right."""
    found = set()
    for m in re.finditer(r"\b([A-Z]{4})[ -]?([0-9OoDQIl|SsBZG]{6})[ -]?([0-9OoDQIl|SsBZG])\b", text):
        number = m[1] + (m[2] + m[3]).translate(OCR_DIGITS)
        if is_valid_container(number):
            found.add(number)
    return found


def bls_in(text: str, known_bls: set[str]) -> set[str]:
    """B/L numbers (4 letters + 8 digits), with the same OCR repair; repaired ones must be known."""
    found = set()
    for m in re.finditer(r"\b([A-Z]{4})([0-9OoDQIl|SsBZG]{8})\b", text):
        number = m[1] + m[2].translate(OCR_DIGITS)
        if number == m[0] or number in known_bls:
            found.add(number)
    return found


def load_links():
    with open(CLEAN / "jobs.csv", encoding="utf-8") as handle:
        jobs = list(csv.DictReader(handle))
    with open(CLEAN / "containers.csv", encoding="utf-8") as handle:
        containers = list(csv.DictReader(handle))
    by_bl = {j["bl_no"]: j["job_no"] for j in jobs}
    by_container: dict[str, set] = {}
    for c in containers:
        by_container.setdefault(c["container_no"], set()).add(c["job_no"])
    # Reference numbers from the SE16 tables: permit numbers and customs form numbers.
    by_reference: dict[str, str] = {}
    for name, column in [("permits.csv", "permit_no"), ("customs.csv", "form_no")]:
        if (CLEAN / name).exists():
            with open(CLEAN / name, encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    by_reference[row[column].upper()] = row["job_no"]
    return {j["job_no"] for j in jobs}, by_bl, by_container, by_reference


def link_job(text: str, file_name: str, fields: dict, known_jobs, by_bl, by_container,
             by_reference) -> tuple[str, str]:
    """(job_no, how). Strongest evidence first: job number, B/L, permit/customs form, containers."""
    jobs = {j.upper() for j in re.findall(r"\b(?:IM|EX)26\d{4}\b", f"{file_name} {text}", re.I)} & known_jobs
    if len(jobs) == 1:
        return jobs.pop(), "job number"
    bl_jobs = {by_bl[b] for b in bls_in(text, set(by_bl)) if b in by_bl}
    if len(bl_jobs) == 1:
        return bl_jobs.pop(), "B/L number"
    reference_jobs = {job for ref, job in by_reference.items() if ref and ref in text.upper()}
    if len(reference_jobs) == 1:
        return reference_jobs.pop(), "permit or customs form number (SE16)"
    container_jobs = set()
    for number in containers_in(text):
        container_jobs |= by_container.get(number, set())
    if len(container_jobs) == 1:
        return container_jobs.pop(), "container number"
    if len(jobs | bl_jobs | reference_jobs | container_jobs) > 1:
        return "", "ambiguous (more than one job)"
    return "", "no job, B/L or container found"


def same_name(a: str, b: str) -> bool:
    """'SURIA MESRA SDN. BHD.' equals 'Suria Mesra Sdn Bhd' (case, dots and spaces ignored)."""
    simplify = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
    return bool(a) and simplify(a) == simplify(b)


def link_second_pass(documents: list[dict], texts: dict) -> None:
    """Invoices often carry no job, B/L or container number. Try two more ways:
      1. another linked document of ONE job mentions this document's number
      2. weak: shipper AND consignee equal those on the B/L of exactly one job"""
    linked = [d for d in documents if d["job_no"]]
    for doc in documents:
        if doc["job_no"] or not doc["doc_no"]:
            continue
        number = re.escape(doc["doc_no"])
        jobs = {other["job_no"] for other in linked
                if re.search(rf"(?<![\w-]){number}(?![\w-])", texts[other["doc_id"]][0])}
        if len(jobs) == 1:
            doc["job_no"], doc["link_method"] = jobs.pop(), "number mentioned in a linked document"
    # A packing list names its invoice ("INVOICE REF."): the two belong to the same job.
    for _ in range(2):                       # twice, so a link found in one direction helps the other
        by_number = {d["doc_no"].strip().upper(): d for d in documents if d["doc_no"].strip()}
        for doc in documents:
            ref = doc.get("invoice_ref", "").strip().upper()
            other = by_number.get(ref) if ref else None
            if other is None:
                continue
            if doc["job_no"] and not other["job_no"]:
                other["job_no"], other["link_method"] = doc["job_no"], "packing list refers to this invoice"
            elif other["job_no"] and not doc["job_no"]:
                doc["job_no"], doc["link_method"] = other["job_no"], "refers to a linked invoice"
    bills = [d for d in documents if d["job_no"] and d["doc_type"] == "BILL_OF_LADING"]
    for doc in documents:
        if doc["job_no"]:
            continue
        jobs = {b["job_no"] for b in bills
                if same_name(doc["shipper"], b["shipper"]) and same_name(doc["consignee"], b["consignee"])}
        if len(jobs) == 1:
            doc["job_no"], doc["link_method"] = jobs.pop(), "weak: same shipper and consignee as a B/L"


# ---------------------------------------------------------------- OCR cache
def read_page(pdf, path, index: int, file_hash: str, langs: str) -> dict:
    text = page_text(pdf, index)
    if len(text.strip()) >= MIN_TEXT_CHARS:
        return {"text": text, "source": "text layer", "confidence": 100.0, "rotation": 0}
    cache_file = CACHE / f"{file_hash}_{index}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    text, confidence, rotation = ocr_page(page_image(pdf, index), langs)
    result = {"text": text, "source": "OCR", "confidence": confidence, "rotation": rotation}
    if classify(text) == "ID_CARD" or (has_ic_number(text) and classify(text) == "UNKNOWN"):
        result["text"] = ""            # never keep the text of an ID card, not even in the cache
        result["id_card"] = True
    CACHE.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(result), encoding="utf-8")
    return result


def write_csv(path, rows: list[dict]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    files = sorted((settings.exports_dir / "documents").rglob("*.pdf"))[:limit]
    langs = "eng+msa" if "msa" in available_languages() else "eng"
    known_jobs, by_bl, by_container, by_reference = load_links()
    gateway = PrivacyGateway()
    (MASKED / "documents").mkdir(parents=True, exist_ok=True)

    documents, masked_rows, quarantine = [], [], []
    texts: dict[str, tuple] = {}
    for number, path in enumerate(files, start=1):
        if number % 25 == 0:
            print(f"   ... {number}/{len(files)} PDFs", flush=True)
        if path.stat().st_size > 50_000_000:                   # safe file handling
            quarantine.append({"file": path.name, "page": "", "reason": "file too large (>50 MB)"})
            continue
        try:
            pdf = open_pdf(path)
        except Exception:  # noqa: BLE001 - a broken or password-protected PDF must not stop the run
            quarantine.append({"file": path.name, "page": "", "reason": "cannot open PDF"})
            continue
        file_hash = hashlib.sha1(path.read_bytes()).hexdigest()[:16]

        pages = []
        for index in range(len(pdf)):
            page = read_page(pdf, path, index, file_hash, langs)
            page_kind = classify(page["text"])
            if page.get("id_card") or page_kind == "ID_CARD" or \
                    (page_kind == "UNKNOWN" and has_ic_number(page["text"])):   # text-layer ID cards too
                quarantine.append({"file": path.name, "page": index + 1, "reason": "ID card copy"})
                continue
            if page["source"] == "OCR" and page["confidence"] < UNREADABLE_CONFIDENCE:
                quarantine.append({"file": path.name, "page": index + 1,
                                   "reason": f"unreadable scan (confidence {page['confidence']})"})
                continue
            pages.append((index, page, page_kind))
        pdf.close()

        # Bundle split: a page that starts a new type starts a new document.
        segments: list[list] = []
        for item in pages:
            if not segments or (item[2] != segments[-1][-1][2] and item[2] != "UNKNOWN"):
                segments.append([item])
            else:
                segments[-1].append(item)

        for part, segment in enumerate(segments, start=1):
            kind = segment[0][2]
            text = "\n".join(page["text"] for _, page, _ in segment)
            try:
                fields = extract_fields(text, kind)
                field_error = ""
            except Exception as exc:  # noqa: BLE001 - one odd document must not stop the run
                fields = extract_fields("", kind)
                field_error = f"{type(exc).__name__}"
            job, how = link_job(text, path.name, fields, known_jobs, by_bl, by_container, by_reference)
            first_page = segment[0][0] + 1
            row = {
                "doc_id": f"{path.stem}#{part}", "file": path.name, "pages": f"{first_page}-{segment[-1][0] + 1}",
                "first_page": first_page, "bundle_part": f"{part}/{len(segments)}", "doc_type": kind,
                "source": segment[0][1]["source"],
                "ocr_confidence": min(page["confidence"] for _, page, _ in segment),
                "rotation": max(page["rotation"] for _, page, _ in segment),
                "job_no": job, "link_method": how, **fields, "field_error": field_error,
            }
            documents.append(row)
            texts[row["doc_id"]] = (text, segment)

    link_second_pass(documents, texts)

    # Masked copy for the AI: page text and the name fields go through the gateway.
    for row in documents:
        text, segment = texts[row["doc_id"]]
        try:
            # EVERY text field is masked: OCR can put a name line under any label (leak test, 8 Dec).
            masked_row = {key: (gateway.mask(value, source=f"doc:{row['file']}").text
                                if isinstance(value, str) else value) for key, value in row.items()}
            gateway.assert_clean(" | ".join(str(v) for v in masked_row.values()))
            page_files = []
            for index, page, _ in segment:
                page_files.append((f"{row['file'][:-4]}__p{index + 1}.txt",
                                   f"File: {row['file']}\nPage: {index + 1}\nType: {row['doc_type']}\n"
                                   f"Job: {row['job_no'] or '(not linked)'} ({row['link_method']})\n"
                                   f"Read by: {page['source']} (confidence {page['confidence']})\n\n"
                                   f"{gateway.mask(page['text'], source=f'doc:{row["file"]}').text}\n"))
        except LeakBlocked as exc:
            quarantine.append({"file": row["file"], "page": row["first_page"], "reason": f"blocked by gateway: {exc}"})
            continue
        masked_rows.append(masked_row)
        for name, content in page_files:
            (MASKED / "documents" / name).write_text(content, encoding="utf-8")

    write_csv(CLEAN / "documents.csv", documents)
    write_csv(CLEAN / "quarantine.csv", quarantine)
    write_csv(MASKED / "documents.csv", masked_rows)

    # ---- summary: counts only
    print("=== Part 4b: documents ===")
    print(f"PDFs read: {len(files)}   documents found: {len(documents)} "
          f"(bundles split: {sum(1 for d in documents if not d['bundle_part'].endswith('/1'))} extra parts)")
    print(f"by type  : {dict(Counter(d['doc_type'] for d in documents))}")
    print(f"by source: {dict(Counter(d['source'] for d in documents))}   rotated pages fixed: "
          f"{sum(1 for d in documents if d['rotation'])}")
    print(f"linked   : {dict(Counter(d['link_method'] for d in documents))}")
    print(f"not linked, by type: {dict(Counter(d['doc_type'] for d in documents if not d['job_no']))}")
    print(f"quarantine: {dict(Counter(q['reason'].split(' (')[0] for q in quarantine))}")
    print(f"field extraction errors: {sum(1 for d in documents if d['field_error'])}")
    print("field fill rate per type (how often each field was found):")
    for kind in sorted({d["doc_type"] for d in documents}):
        rows = [d for d in documents if d["doc_type"] == kind]
        rates = {f: f"{sum(1 for d in rows if d[f] not in ('', None)) * 100 // len(rows)}%"
                 for f in ("bl_no", "shipper", "consignee", "gross_weight_kg", "packages", "quantity",
                           "hs_code", "invoice_ref", "status")}
        print(f"   {kind:<15} n={len(rows):<4} {rates}")


if __name__ == "__main__":
    main()