"""Part 4: inventory of exports/documents, COUNTS and SHAPES only.

Run:  python src/peek_documents.py            (OCR a sample of 15 scanned pages)
      python src/peek_documents.py 40         (OCR a sample of 40 scanned pages)

What you see:
  * how many PDFs and pages; text pages versus scanned pages; mixed PDFs
  * document types found by their title words (bill of lading, invoice, K1 ...), bundles
  * rotation and OCR confidence on a sample of scanned pages
  * one sample page per document type, passed through the privacy gateway first and then
    reduced to TEMPLATE words only: a word must appear in 10+ different PDFs to be shown,
    every other word is shown as its shape (Aaaa 9999). Names cannot pass both filters.
"""
import random
import re
import sys
from collections import Counter, defaultdict

from config import settings
from gateway import LeakBlocked, PrivacyGateway
from pdf_tools import MIN_TEXT_CHARS, available_languages, ocr_page, open_pdf, page_image, page_text
from process_documents import classify
from peek_headers import shape

DOC_TYPES = [   # (type, pattern) checked on the first lines of a page, in this order
    ("ID_CARD", r"mykad|kad pengenalan|identity card|warganegara"),
    ("K1", r"\bK ?1\b|kastam no\.? ?1|import declaration"),
    ("K2", r"\bK ?2\b|kastam no\.? ?2|export declaration"),
    ("BILL_OF_LADING", r"bill of lading|\bB/L\b"),
    ("PACKING_LIST", r"packing list"),
    ("INVOICE", r"commercial invoice|\binvoice\b|invois"),
    ("DELIVERY_ORDER", r"delivery order"),
    ("PERMIT", r"permit|licen[cs]e|certificate|approval|sijil|kelulusan"),
    ("NOTICE", r"notice|notis|arrival|demurrage|detention"),
]
TEMPLATE_MIN_PDFS = 10
WORD_RE = re.compile(r"[A-Za-z][A-Za-z'/&.-]*")


def doc_type(text: str) -> str:
    return classify(text)          # the same (fixed) classifier as the document pipeline


def filename_words(name: str) -> list[str]:
    known = {"bl", "inv", "invoice", "pl", "packing", "list", "k1", "k2", "permit", "do", "notice",
             "scan", "scanned", "bundle", "copy", "ic", "mykad", "declaration", "delivery", "order",
             "bill", "lading", "commercial", "licence", "license", "cert", "arrival", "pdf", "doc", "docs"}
    tokens = re.split(r"[_\-. ()]+", name.lower())
    return [t if t in known or re.fullmatch(r"(im|ex)26\d{4}", t) else shape(t) for t in tokens if t]


def main() -> None:
    sample_size = int(sys.argv[1]) if len(sys.argv) > 1 else 15
    files = sorted((settings.exports_dir / "documents").rglob("*.pdf"))
    langs = available_languages()
    print(f"=== {len(files)} PDFs ===   OCR languages available: {sorted(langs)}")
    if "msa" not in langs:
        print("   (msa missing: OCR will use eng only)")

    folders = Counter(str(f.parent.relative_to(settings.exports_dir / "documents")) for f in files)
    print(f"sub-folders: {dict(folders)}")
    print(f"file name words: {dict(Counter(w for f in files for w in filename_words(f.stem)).most_common(25))}")

    pages_per_pdf, kinds, types_by_pdf = Counter(), Counter(), {}
    page_texts: dict[str, list[str]] = {}
    scanned_pages, word_pdfs = [], defaultdict(set)
    for path in files:
        pdf = open_pdf(path)
        texts = [page_text(pdf, i) for i in range(len(pdf))]
        pages_per_pdf[len(pdf)] += 1
        text_pages = [t for t in texts if len(t.strip()) >= MIN_TEXT_CHARS]
        kinds["all text" if len(text_pages) == len(texts) else
              "all scanned" if not text_pages else "mixed"] += 1
        for i, t in enumerate(texts):
            if len(t.strip()) < MIN_TEXT_CHARS:
                scanned_pages.append((path, i))
        types_by_pdf[path.name] = [doc_type(t) if len(t.strip()) >= MIN_TEXT_CHARS else "SCAN" for t in texts]
        page_texts[path.name] = texts
        for word in {w.lower() for t in text_pages for w in WORD_RE.findall(t)}:
            word_pdfs[word].add(path.name)
        pdf.close()

    print(f"pages per PDF: {dict(sorted(pages_per_pdf.items()))}")
    print(f"PDF kinds: {dict(kinds)}   scanned pages: {len(scanned_pages)}")
    type_counts = Counter(t for types in types_by_pdf.values() for t in types)
    print(f"text pages by type: {dict(type_counts)}")
    bundles = [n for n, types in types_by_pdf.items() if len(set(types) - {'SCAN'}) >= 2]
    print(f"bundles (2+ document types in one PDF, text pages only): {len(bundles)}")

    # ---- OCR a sample of scanned pages (all on this computer)
    random.seed(7)
    sample = random.sample(scanned_pages, min(sample_size, len(scanned_pages)))
    rotations, confidences, ocr_types = Counter(), [], Counter()
    lang = "eng+msa" if "msa" in langs else "eng"
    for path, index in sample:
        pdf = open_pdf(path)
        text, confidence, rotation = ocr_page(page_image(pdf, index), lang)
        pdf.close()
        rotations[rotation] += 1
        confidences.append(confidence)
        ocr_types[doc_type(text)] += 1
    if sample:
        print(f"\nOCR sample of {len(sample)} scanned pages:")
        print(f"   rotation found: {dict(rotations)}")
        print(f"   types found   : {dict(ocr_types)}")
        print(f"   confidence    : min {min(confidences)}, mean {sum(confidences) / len(confidences):.1f}, "
              f"max {max(confidences)}  (below ~60 = poor scan)")

    # ---- one masked, template-only sample per type
    gateway = PrivacyGateway()
    template = {w for w, pdfs in word_pdfs.items() if len(pdfs) >= TEMPLATE_MIN_PDFS}
    template |= {"person", "phone", "email", "ic", "org_individual", "address", "passport"}  # tokens
    shown = set()
    for name, types in types_by_pdf.items():
        for index, kind in enumerate(types):
            if kind in shown or kind in {"SCAN", "ID_CARD"}:
                continue          # an ID card page is never shown, not even as shapes
            shown.add(kind)
            try:
                masked = gateway.mask(page_texts[name][index], source="peek", learn=False).text
            except LeakBlocked:
                print(f"\n--- {kind}: blocked by the gateway's final check")
                continue
            print(f"\n--- sample {kind} (file {shape(name)}, page {index + 1})")
            for line in masked.splitlines()[:25]:
                if line.strip():
                    out = WORD_RE.sub(lambda m: m[0] if m[0].lower() in template else shape(m[0]), line)
                    out = re.sub(r"\d", "9", out)
                    print(f"    | {out[:110]}")


if __name__ == "__main__":
    main()