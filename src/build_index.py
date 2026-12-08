"""Part 6: build the search index of procedures (CURRENT versions only) and closed cases.

Run:  python src/build_index.py

Steps
  1. Read PROCEDURE_REGISTER.csv and pick the current version of each procedure.
     Superseded files are NOT indexed. The register is checked against each PDF's own footer.
  2. Cut every PDF into sections ("2.1 Reply to customs within 24 hours"), keeping the PAGE
     each section is on, so an answer can cite document + section + page.
  3. MASK every chunk with the privacy gateway BEFORE it is embedded or stored.
  4. Embed locally (embeddings.py) and save to index/ (ignored by git).

Writes index/chunks.jsonl (masked text + metadata), index/vectors.npy, index/meta.json
"""
import csv
import json
import re
from collections import Counter
from datetime import date, datetime

import numpy as np

from config import PROJECT_DIR, settings
from embeddings import Embedder
from gateway import LeakBlocked, PrivacyGateway
from pdf_tools import open_pdf, page_text

INDEX = PROJECT_DIR / "index"
COMPANY = settings.company_dir
SCENARIO_TODAY = date(2026, 11, 20)        # "Today" in this scenario (README section 2)

FOOTER_RE = re.compile(r"^(Selat Bestari Logistics\s*\||Fictional document|.*\bPage \d+ of \d+\s*$)", re.I)
HEADER_RE = re.compile(r"Document\s+(?P<code>[A-Z]+(?:-[A-Z]+)?-\d+),\s*version\s+(?P<version>\d+).*?"
                       r"Status:\s*(?P<status>\w+)", re.I)
LEVEL1_RE = re.compile(r"^(?P<num>\d+)\.\s+(?P<title>\S.*)$")
LEVEL2_RE = re.compile(r"^(?P<num>\d+\.\d+)\s+(?P<text>\S.*)$")
INCOMPLETE_RE = re.compile(r"\b(tbc|tbd|to be confirmed|pending|unknown|not recorded|belum|tiada maklumat)\b|^\s*-\s*$",
                           re.I)


def parse_date(text: str) -> date:
    return datetime.strptime(text.strip(), "%d/%m/%Y").date()


def read_csv(path) -> list[dict]:
    with open(path, encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def current_procedures() -> tuple[list[dict], list[str]]:
    """The current version of each doc_code. Returns (rows to index, notes for the report)."""
    register = read_csv(COMPANY / "procedures" / "PROCEDURE_REGISTER.csv")
    notes, chosen = [], []
    by_code: dict[str, list[dict]] = {}
    for row in register:
        by_code.setdefault(row["doc_code"], []).append(row)
    for code, rows in sorted(by_code.items()):
        candidates = [r for r in rows if r["status"].strip().lower() == "current"
                      and parse_date(r["effective_date"]) <= SCENARIO_TODAY]
        if not candidates:
            notes.append(f"{code}: no current version in force on {SCENARIO_TODAY}")
            continue
        best = max(candidates, key=lambda r: (parse_date(r["effective_date"]), int(r["version"])))
        if len(candidates) > 1:
            notes.append(f"{code}: {len(candidates)} rows say Current; using v{best['version']} (latest effective date)")
        chosen.append(best)
    return chosen, notes


def pages_of(path) -> list[list[str]]:
    pdf = open_pdf(path)
    pages = [[line.strip() for line in page_text(pdf, i).splitlines() if line.strip()] for i in range(len(pdf))]
    pdf.close()
    return pages


def chunk_document(pages: list[list[str]]) -> tuple[list[dict], dict]:
    """Sections with their page numbers. Level-2 items ("2.1 ...") become their own chunk,
    carrying their level-1 heading as context; a level-1 section without items is one chunk."""
    header, chunks, current = {}, [], None
    level1_title, level1_num = "", ""
    for page_no, lines in enumerate(pages, start=1):
        for line in lines:
            if FOOTER_RE.match(line):
                footer_status = re.search(r"\|\s*(CURRENT|SUPERSEDED)\s*$", line, re.I)
                if footer_status:
                    header.setdefault("footer_status", footer_status[1].title())
                continue
            match = HEADER_RE.search(line)
            if match and not header.get("code"):
                header.update(code=match["code"], version=match["version"], status=match["status"].title())
                continue
            level2, level1 = LEVEL2_RE.match(line), LEVEL1_RE.match(line)
            if level2:
                current = {"section": level2["num"], "section_title": level1_title, "page": page_no,
                           "lines": [f"{level1_num}. {level1_title}", line]}
                chunks.append(current)
            elif level1:
                level1_num, level1_title = level1["num"], level1["title"]
                current = {"section": level1_num, "section_title": level1_title, "page": page_no,
                           "lines": [line]}
                chunks.append(current)
            elif current is not None:
                current["lines"].append(line)           # table rows and wrapped lines stay with their section
            else:
                header.setdefault("title", line)        # first line of the document
    # A level-1 heading followed directly by level-2 items is only a heading: drop the empty chunk.
    chunks = [c for c in chunks if not (len(c["lines"]) == 1 and LEVEL1_RE.match(c["lines"][0])
                                        and any(o["section"].startswith(c["section"] + ".") for o in chunks))]
    for chunk in chunks:
        chunk["text"] = "\n".join(chunk.pop("lines"))
    return chunks, header


def main() -> None:
    gateway = PrivacyGateway()
    INDEX.mkdir(exist_ok=True)
    records, report = [], []

    # ---------------- procedures
    chosen, notes = current_procedures()
    report += notes
    register = read_csv(COMPANY / "procedures" / "PROCEDURE_REGISTER.csv")
    superseded = [r["file"] for r in register if r not in chosen]
    for row in chosen:
        path = COMPANY / "procedures" / row["file"]
        if not path.exists():
            report.append(f"{row['doc_code']}: file listed in register not found")
            continue
        chunks, header = chunk_document(pages_of(path))
        conflicts = [f"register {label} '{register_value}' but PDF says '{pdf_value}'"
                     for label, pdf_value, register_value in
                     [("status", header.get("footer_status") or header.get("status"), row["status"]),
                      ("version", header.get("version"), row["version"])]
                     if pdf_value and pdf_value.lower() != register_value.strip().lower()]
        if conflicts:
            # Safer to have no answer than an answer from a version that may be superseded.
            report.append(f"{row['doc_code']}: NOT indexed, needs admin check: {'; '.join(conflicts)}")
            continue
        for chunk in chunks:
            records.append({"kind": "procedure", "doc": row["doc_code"], "version": row["version"],
                            "title": row["title"], "file": row["file"], "effective": row["effective_date"],
                            **chunk})

    # ---------------- closed cases (history, never rules or evidence)
    headings = Counter()
    incomplete = set()
    for case in read_csv(COMPANY / "closed_cases" / "CASE_INDEX.csv"):
        path = COMPANY / "closed_cases" / case["file"]
        if not path.exists():
            report.append(f"{case['case_id']}: file not found")
            continue
        chunks, header = chunk_document(pages_of(path))
        for chunk in chunks:
            headings[chunk["section_title"]] += 1
            body = chunk["text"].split("\n", 1)[1] if "\n" in chunk["text"] else ""
            if not body.strip() or INCOMPLETE_RE.search(body):
                incomplete.add(case["case_id"])
        if not chunks:
            continue
        # One chunk per case: a single section ("documents were in.") means little on its own.
        records.append({"kind": "case", "doc": case["case_id"], "title": header.get("title", case["case_id"]),
                        "file": case["file"], "job_no": case["job_no"], "direction": case["direction"],
                        "carrier": case["carrier"], "closed": case["closed_date"],
                        "section": "1-" + chunks[-1]["section"], "section_title": "whole case",
                        "page": chunks[0]["page"],
                        "section_pages": {c["section"]: c["page"] for c in chunks},
                        "text": "\n".join(c["text"] for c in chunks)})
    for record in records:
        if record["kind"] == "case":
            record["incomplete"] = record["doc"] in incomplete

    # ---------------- mask BEFORE embedding
    kept = []
    for record in records:
        try:
            record["text"] = gateway.mask(record["text"], source=f"index:{record['doc']}").text
            record["section_title"] = gateway.mask(record["section_title"], source=f"index:{record['doc']}").text
            record["title"] = gateway.mask(record["title"], source=f"index:{record['doc']}").text
        except LeakBlocked:
            report.append(f"{record['doc']} section {record['section']}: blocked by gateway, not indexed")
            continue
        kept.append(record)

    embedder = Embedder()
    texts = [f"{r['title']} | {r['section_title']}\n{r['text']}" for r in kept]
    embedder.fit(texts)
    vectors = embedder.embed(texts)
    np.save(INDEX / "vectors.npy", vectors)
    if embedder._tfidf is not None:                      # the fallback must reuse its vocabulary
        import pickle
        (INDEX / "tfidf.pkl").write_bytes(pickle.dumps(embedder._tfidf))
    with open(INDEX / "chunks.jsonl", "w", encoding="utf-8") as handle:
        for record in kept:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    (INDEX / "meta.json").write_text(json.dumps({"backend": embedder.backend, "built": datetime.now().isoformat(),
                                                 "scenario_today": SCENARIO_TODAY.isoformat(),
                                                 "superseded_not_indexed": superseded}, indent=2))

    print("=== Part 6: index ===")
    print(f"embedding backend : {embedder.backend}")
    print(f"procedures indexed: {len(chosen)} current; superseded NOT indexed: {len(superseded)}")
    print(f"chunks            : {dict(Counter(r['kind'] for r in kept))}")
    print(f"pages cited       : {dict(Counter(r['page'] for r in kept))}")
    print(f"case section headings (appear in 10+ cases): "
          f"{ {h: n for h, n in headings.most_common() if n >= 10} }")
    print(f"cases marked incomplete: {len(incomplete)} of {len({r['doc'] for r in kept if r['kind'] == 'case'})}")
    print("notes:")
    for line in report or ["(none)"]:
        print(f"   - {line}")


if __name__ == "__main__":
    main()