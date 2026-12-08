"""Part 10: evaluation numbers, measured on the real (local) data. Writes docs/evaluation_metrics.md.

Run:  python src/evaluate.py      (after cause_engine.py --all, mismatches.py, leak_test.py, rag_eval.py)

The report holds counts, codes and job numbers only: no names or personal data.
"""
import csv
import json
import sqlite3
from collections import Counter
from datetime import date

from config import PROJECT_DIR, settings

MASKED, CLEAN = settings.data_dir / "masked", settings.data_dir / "clean"


def main() -> None:
    lines = [f"# Evaluation metrics (measured {date.today()})", ""]

    # 1. Causes
    explanations = [json.loads(l) for l in open(MASKED / "explanations.jsonl", encoding="utf-8")]
    causes = Counter(e["primary_cause"] for e in explanations)
    confidence = Counter(e["confidence"] for e in explanations)
    lines += ["## 1. Cause engine (100 jobs)", "",
              f"- Confidence: {dict(confidence)}",
              f"- Not enough evidence (no invented reason): {causes.get('NOT_ENOUGH_EVIDENCE', 0)}; "
              f"conflicting evidence handed to a person: {confidence.get('conflicting', 0)}",
              "", "| Cause | Jobs |", "| --- | --- |"]
    lines += [f"| {cause} | {n} |" for cause, n in causes.most_common()]

    # 2. D&D: our calculation against the DEM/DET billed in the legacy job system
    exact = close = differ = 0
    differences = []
    for e in explanations:
        dd = e.get("dd", {})
        billed = dd.get("billed_dem_det_myr")
        if billed is None or "total_myr" not in dd:
            continue
        gap = abs(dd["total_myr"] - billed)
        if gap < 0.01:
            exact += 1
        elif gap <= 0.05 * billed:
            close += 1
        else:
            differ += 1
            differences.append(f"{e['job_no']} (ours RM {dd['total_myr']:,.2f}, billed RM {billed:,.2f})")
    total = exact + close + differ
    lines += ["", "## 2. D&D amount: calculated in code vs billed in the job system", "",
              f"- Jobs with billed DEM/DET: {total}",
              f"- Exactly equal: {exact} ({exact * 100 // max(total, 1)}%)",
              f"- Within 5%: {close}",
              f"- Different: {differ}" + (f": {', '.join(differences[:10])}" if differences else "")]

    # 3. Document mismatches
    mismatches = list(csv.DictReader(open(MASKED / "mismatches.csv", encoding="utf-8")))
    lines += ["", "## 3. Document mismatches (rule SOP-IMP-07 v3 §2.2)", "",
              f"- By verdict: {dict(Counter(m['verdict'] for m in mismatches))}",
              f"- Real mismatches by field: {dict(Counter(m['field'] for m in mismatches if m['verdict'] == 'MISMATCH'))}",
              "- COSMETIC and WITHIN_TOLERANCE are ignored on purpose; CHECK_OCR goes to a person."]

    # 4. Documents
    documents = list(csv.DictReader(open(CLEAN / "documents.csv", encoding="utf-8")))
    quarantine = list(csv.DictReader(open(CLEAN / "quarantine.csv", encoding="utf-8"))) if (CLEAN / "quarantine.csv").exists() else []
    linked = sum(1 for d in documents if d["job_no"])
    lines += ["", "## 4. Documents", "",
              f"- Documents: {len(documents)} (by source {dict(Counter(d['source'] for d in documents))})",
              f"- Linked to a job: {linked} ({linked * 100 // max(len(documents), 1)}%)",
              f"- Quarantined: {dict(Counter(q['reason'].split(' (')[0] for q in quarantine))}"]

    # 5. Tickets, drafts and approvals
    db_path = settings.data_dir / "app.db"
    if db_path.exists():
        conn = sqlite3.connect(db_path)
        statuses = Counter(r[0] for r in conn.execute("SELECT status FROM tickets"))
        drafted = conn.execute("SELECT COUNT(*) FROM tickets WHERE draft_text<>'' AND prompt_version IS NOT NULL").fetchone()[0]
        edits = conn.execute("SELECT COUNT(DISTINCT ticket_id) FROM ticket_edits").fetchone()[0]
        unapproved_sent = conn.execute("SELECT COUNT(*) FROM tickets WHERE status='SENT' AND approved_by IS NULL").fetchone()[0]
        lines += ["", "## 5. Tickets: drafts versus manual hand-over", "",
                  f"- Status: {dict(statuses)}", f"- AI drafts: {drafted}; tickets edited before approval: {edits}",
                  f"- Replies sent without approval: {unapproved_sent} (must be 0)"]

    # 6. AI calls, tokens and cost
    log = PROJECT_DIR / "logs" / "llm_calls.jsonl"
    if log.exists():
        calls = [json.loads(l) for l in open(log, encoding="utf-8")]
        real = [c for c in calls if not c.get("cached") and c.get("tokens_in")]
        if real:
            tin = sum(c["tokens_in"] for c in real) / len(real)
            tout = sum(c["tokens_out"] for c in real) / len(real)
            cost = sum(c["cost_usd"] for c in real) / len(real)
            lines += ["", "## 6. AI calls (measured)", "",
                      f"- Calls: {len(calls)} ({len(calls) - len(real)} cached or failed)",
                      f"- Average tokens in {tin:.0f}, out {tout:.0f}; average cost USD {cost:.5f} per call",
                      f"- Prompt versions: {dict(Counter(c['prompt_version'] for c in calls))}"]

    # 7. Privacy and search (from their own reports)
    for name, title in [("logs/leak_test_report.md", "7. Leak test"), ("docs/rag_comparison.md", "8. Search comparison")]:
        path = PROJECT_DIR / name
        if path.exists():
            body = path.read_text(encoding="utf-8").splitlines()
            lines += ["", f"## {title} (from {name})", ""] + [l for l in body if l.startswith(("RESULT", "Findings", "Files", "Canary", "| "))][:12]

    out = PROJECT_DIR / "docs" / "evaluation_metrics.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()