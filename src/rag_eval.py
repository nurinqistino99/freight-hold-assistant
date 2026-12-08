"""Part 6: compare keyword (BM25), semantic and hybrid search on YOUR OWN test questions.

Run:  python src/rag_eval.py                       uses tests/rag_questions.csv
Writes docs/rag_comparison.md (no personal data: questions are yours, answers are doc codes).

tests/rag_questions.csv columns:
  question          the question as a staff member would type it (English or Malay)
  expected_doc      e.g. SOP-IMP-01   (or NONE if the right answer is "no matching procedure")
  expected_section  e.g. 3.3          (several allowed: "3.1|3.3"; leave empty to accept any section)
  also_ok           other correct answers, e.g. "POL-01 3; POL-02 3.2" (doc, space, sections with |)

Measures, per mode:
  doc@1     the first procedure is from the right document
  doc@3     the right document is among the first 3 (what the answer step reads)
  sec@3     the right document AND section is among the first 3
  none-ok   for NONE questions: the search correctly returns no procedure
"""
import csv
from datetime import date

from config import PROJECT_DIR
from search import SearchIndex

MODES = ["keyword", "semantic", "hybrid", "hybrid+direction", "documents"]


def run(index: SearchIndex, question: str, mode: str):
    if mode == "documents":
        # Document-level ranking; shown as chunks with an empty section so only doc@1/doc@3 count.
        return [(score, {"doc": doc, "section": ""}) for score, doc in index.search_documents(question)]
    if mode == "hybrid+direction":
        return index.search(question, "procedure", "hybrid", k=3, use_direction=True)
    return index.search(question, "procedure", mode, k=3, use_direction=False)


def main() -> None:
    path = PROJECT_DIR / "tests" / "rag_questions.csv"
    with open(path, encoding="utf-8-sig") as handle:
        questions = list(csv.DictReader(handle))
    index = SearchIndex()
    totals = {m: {"doc1": 0, "doc3": 0, "sec3": 0, "none_ok": 0} for m in MODES}
    answerable = [q for q in questions if q["expected_doc"].strip().upper() != "NONE"]
    unanswerable = [q for q in questions if q["expected_doc"].strip().upper() == "NONE"]
    rows = []
    for q in questions:
        expected_doc = q["expected_doc"].strip().upper()
        # Every acceptable (document, sections) pair: the expected one plus any in also_ok.
        accepted = {expected_doc: {s.strip() for s in q.get("expected_section", "").split("|") if s.strip()}}
        for item in (q.get("also_ok") or "").split(";"):
            if item.strip():
                doc, _, sections = item.strip().partition(" ")
                accepted[doc.upper()] = {s.strip() for s in sections.split("|") if s.strip()}
        cells = []
        for mode in MODES:
            results = run(index, q["question"], mode)
            if expected_doc == "NONE":
                ok = not results
                totals[mode]["none_ok"] += ok
                cells.append("none ✓" if ok else f"{results[0][1]['doc']} ✗")
                continue
            doc1 = bool(results) and results[0][1]["doc"].upper() in accepted
            doc3 = any(c["doc"].upper() in accepted for _, c in results)
            # "3" accepts 3, 3.1, 3.2 ...; "3.3" accepts only 3.3. Document mode has no sections.
            sec3 = mode != "documents" and any(
                c["doc"].upper() in accepted and
                (not accepted[c["doc"].upper()] or any(c["section"] == s or c["section"].startswith(s + ".")
                                                      for s in accepted[c["doc"].upper()]))
                for _, c in results)
            totals[mode]["doc1"] += doc1
            totals[mode]["doc3"] += doc3
            totals[mode]["sec3"] += sec3
            first = (f"{results[0][1]['doc']}" + (f" §{results[0][1]['section']}" if results[0][1]["section"] else "")
                     if results else "none")
            cells.append(f"{first} {'✓' if doc1 else ('top3' if doc3 else '✗')}{' sec✓' if sec3 else ''}")
        rows.append((q["question"], f"{q['expected_doc']} §{q.get('expected_section', '')}", cells))

    lines = [f"# Search comparison: keyword vs semantic vs hybrid", "",
             f"Run {date.today()}, {len(answerable)} answerable + {len(unanswerable)} 'no match' questions, "
             f"embedding backend `{index.backend}`.", "",
             "| Mode | doc@1 | doc@3 | section@3 | no-match correct |", "| --- | --- | --- | --- | --- |"]
    for mode in MODES:
        t = totals[mode]
        sec = "n/a" if mode == "documents" else f"{t['sec3']}/{len(answerable)}"
        lines.append(f"| {mode} | {t['doc1']}/{len(answerable)} | {t['doc3']}/{len(answerable)} | {sec} | "
                     f"{t['none_ok']}/{len(unanswerable)} |")
    lines += ["", "| Question | Expected | " + " | ".join(MODES) + " |", "| --- | --- | " + " | ".join("---" for _ in MODES) + " |"]
    lines += [f"| {question} | {expected} | " + " | ".join(cells) + " |" for question, expected, cells in rows]
    report = "\n".join(lines) + "\n"
    (PROJECT_DIR / "docs").mkdir(exist_ok=True)
    (PROJECT_DIR / "docs" / "rag_comparison.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()