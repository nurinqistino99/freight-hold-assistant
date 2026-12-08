"""Part 4c: find REAL mismatches between the documents of one job, and ignore cosmetic ones.

Run:  python src/mismatches.py        (after process_documents.py)

Rule used (company procedure SOP-IMP-07 v3 §2.1-2.2):
  * consignee name, weight, quantity or description that differs between B/L, invoice,
    packing list or declaration is a mismatch;
  * a weight difference within 1 percent, or a punctuation difference in a company name,
    is NOT a mismatch.

What is compared (like with like only):
  party name   imports: consignee on B/L, invoice (buyer), packing list, K1 (importer), D/O
               exports: shipper on B/L, invoice (seller), K2 (exporter)
  gross weight B/L  vs packing list                     (tolerance 1 %)
  packages     B/L  vs packing list                     (boxes, exact)
  quantity     invoice vs K1 / K2                       (units, exact)
  HS code      K1 / K2 document vs the customs record (SE16_CUSREF)
  B/L number   every document vs the job's B/L number

Writes data/clean/mismatches.csv and data/masked/mismatches.csv (names masked, for the AI).
Every row names both documents (file + page) so the answer can cite them.
"""
import csv
import re
from collections import Counter
from difflib import SequenceMatcher
from itertools import combinations

from config import settings
from gateway import PrivacyGateway
from process_documents import looks_like_label

CLEAN = settings.data_dir / "clean"
MASKED = settings.data_dir / "masked"
WEIGHT_TOLERANCE = 0.01                      # SOP-IMP-07 v3 §2.2
OCR_TRUST = 80              # an OCR page below this confidence is not trusted for a number or a name
RULE = "SOP-IMP-07 v3 §2.1-2.2"

COMPANY_FORMS = [(r"\bsdn\.?\s*bhd\.?|\bs/b\b", "sdn bhd"), (r"\bberhad\b", "bhd"), (r"\bpvt\.?\b", "private"),
                 (r"\bltd\.?\b", "limited"), (r"\bco\.?\b", "company"), (r"&", " and "), (r"\bthe\b", "")]


def name_key(name: str) -> str:
    """'SURIA MESRA SDN. BHD.' and 'Suria Mesra Sdn Bhd' give the same key (cosmetic only)."""
    text = (name or "").lower()
    for pattern, replacement in COMPANY_FORMS:
        text = re.sub(pattern, replacement, text)
    return re.sub(r"[^a-z0-9]", "", text)


def compare_names(a: str, b: str) -> tuple[str, str]:
    key_a, key_b = name_key(a), name_key(b)
    if key_a == key_b:
        return ("SAME" if a.strip() == b.strip() else "COSMETIC"), "case, punctuation or company form only"
    if key_a.startswith(key_b) or key_b.startswith(key_a):
        return "COSMETIC", "one name is a shortened form of the other"
    similarity = SequenceMatcher(None, key_a, key_b).ratio()
    return "MISMATCH", f"different names (similarity {similarity:.0%})"


def as_float(value) -> float | None:
    try:
        return float(value) if value not in ("", None) else None
    except ValueError:
        return None


def read_csv(path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def where(doc: dict) -> str:
    return f"{doc['doc_type']} {doc['file']} p{doc['first_page']}"


def main() -> None:
    documents = [d for d in read_csv(CLEAN / "documents.csv") if d["job_no"]]
    jobs = {j["job_no"]: j for j in read_csv(CLEAN / "jobs.csv")}
    customs_hs = {c["job_no"]: c["hs_code"] for c in read_csv(CLEAN / "customs.csv")}
    by_job: dict[str, list[dict]] = {}
    for doc in documents:
        by_job.setdefault(doc["job_no"], []).append(doc)

    rows = []

    def add(job, field, a, value_a, b, value_b, verdict, detail):
        shaky = [d for d in (a, b) if isinstance(d, dict) and d["source"] == "OCR"
                 and float(d["ocr_confidence"] or 0) < OCR_TRUST]
        if verdict == "MISMATCH" and shaky:
            verdict = "CHECK_OCR"
            detail += f"; read by OCR at confidence {min(float(d['ocr_confidence']) for d in shaky):.0f}: a person must check"
        rows.append({"job_no": job, "field": field, "verdict": verdict, "detail": detail, "rule": RULE,
                     "doc_a": where(a), "value_a": value_a, "doc_b": where(b) if isinstance(b, dict) else b,
                     "value_b": value_b, "weak_link": "weak" in a["link_method"] or
                     (isinstance(b, dict) and "weak" in b["link_method"])})

    for job_no, docs in sorted(by_job.items()):
        job = jobs.get(job_no, {})
        importing = job.get("direction") == "IMPORT"
        party_field = "consignee" if importing else "shipper"
        party_types = ({"BILL_OF_LADING", "INVOICE", "PACKING_LIST", "K1", "DELIVERY_ORDER"} if importing
                       else {"BILL_OF_LADING", "INVOICE", "K2"})

        # 1. party name, every pair of documents that has one
        named = [d for d in docs if d["doc_type"] in party_types and d[party_field].strip()
                 and not looks_like_label(d[party_field])]
        for a, b in combinations(named, 2):
            verdict, detail = compare_names(a[party_field], b[party_field])
            if verdict != "SAME":
                add(job_no, party_field, a, a[party_field], b, b[party_field], verdict, detail)

        # 2. gross weight and 3. packages: B/L against packing list
        bills = [d for d in docs if d["doc_type"] == "BILL_OF_LADING"]
        packing = [d for d in docs if d["doc_type"] == "PACKING_LIST"]
        for a in bills:
            for b in packing:
                wa, wb = as_float(a["gross_weight_kg"]), as_float(b["gross_weight_kg"])
                if wa and wb and wa != wb:
                    gap = abs(wa - wb) / max(wa, wb)
                    add(job_no, "gross_weight_kg", a, wa, b, wb,
                        "WITHIN_TOLERANCE" if gap <= WEIGHT_TOLERANCE else "MISMATCH",
                        f"difference {abs(wa - wb):,.1f} kg ({gap:.2%}; tolerance 1%)")
                pa, pb = as_float(a["packages"]), as_float(b["packages"])
                if pa and pb and pa != pb:
                    add(job_no, "packages", a, int(pa), b, int(pb), "MISMATCH", f"difference {abs(pa - pb):,.0f} packages")

        # 4. quantity (units): invoice against the customs declaration
        invoices = [d for d in docs if d["doc_type"] == "INVOICE"]
        declarations = [d for d in docs if d["doc_type"] in {"K1", "K2"}]
        for a in invoices:
            for b in declarations:
                qa, qb = as_float(a["quantity"]), as_float(b["quantity"])
                if qa and qb and qa != qb:
                    add(job_no, "quantity", a, int(qa), b, int(qb), "MISMATCH", f"difference {abs(qa - qb):,.0f} units")

        # 5. HS code: declaration document against the customs record in the job system
        for a in declarations:
            recorded = customs_hs.get(job_no, "")
            if a["hs_code"] and recorded and a["hs_code"][:8] != recorded[:8]:
                add(job_no, "hs_code", a, a["hs_code"], "SE16_CUSREF (job system)", recorded, "MISMATCH",
                    "HS code on the declaration differs from the customs record")

        # 6. B/L number written on the document against the job's B/L
        for a in docs:
            if a["bl_no"] and job.get("bl_no") and a["bl_no"] != job["bl_no"]:
                add(job_no, "bl_no", a, a["bl_no"], "job list", job["bl_no"], "MISMATCH",
                    "document carries a different B/L number")

    fields = ["job_no", "field", "verdict", "detail", "rule", "doc_a", "value_a", "doc_b", "value_b", "weak_link"]
    for folder, transform in [(CLEAN, None), (MASKED, PrivacyGateway())]:
        with open(folder / "mismatches.csv", "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                if transform:     # the masked copy: names through the gateway
                    row = {k: transform.mask(str(v), source="mismatch").text if k in ("value_a", "value_b") else v
                           for k, v in row.items()}
                writer.writerow(row)

    real = [r for r in rows if r["verdict"] == "MISMATCH"]
    print("=== Part 4c: document mismatches ===")
    print(f"jobs with linked documents: {len(by_job)}")
    print(f"comparisons that differ   : {len(rows)}")
    print(f"   by verdict: {dict(Counter(r['verdict'] for r in rows))}")
    print(f"REAL mismatches by field  : {dict(Counter(r['field'] for r in real))}")
    print(f"jobs with a real mismatch : {len({r['job_no'] for r in real})}  "
          f"{sorted({r['job_no'] for r in real})[:15]}")
    print(f"   (of these, on a weak link only: {sum(1 for r in real if r['weak_link'])})")
    print(f"cosmetic differences ignored: {sum(1 for r in rows if r['verdict'] in ('COSMETIC', 'WITHIN_TOLERANCE'))}")


if __name__ == "__main__":
    main()