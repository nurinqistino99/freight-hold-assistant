"""List the outline of every CURRENT procedure in the index: document, title, sections.

Run:  python src/list_procedures.py > procedures_outline.txt

Procedures are company documents (not personal data) and the index text is already masked.
Closed cases are NOT listed. Use the outline to write test questions in tests/rag_questions.csv.
"""
import json

from config import PROJECT_DIR


def main() -> None:
    chunks = [json.loads(line) for line in open(PROJECT_DIR / "index" / "chunks.jsonl", encoding="utf-8")]
    current_doc = None
    for chunk in chunks:
        if chunk["kind"] != "procedure":
            continue
        if chunk["doc"] != current_doc:
            current_doc = chunk["doc"]
            print(f"\n## {chunk['doc']} v{chunk['version']}  {chunk['title']}  ({chunk['file']})")
        item = chunk["text"].splitlines()[-1] if "." in chunk["section"] else chunk["text"]
        print(f"  §{chunk['section']:<5} p{chunk['page']}  {item[:110]}")


if __name__ == "__main__":
    main()