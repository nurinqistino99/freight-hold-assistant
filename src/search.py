"""Part 6: search procedures and closed cases by meaning, by keywords, or both (hybrid).

Run:  python src/search.py "what to do when customs raise a K1 query"
      python src/search.py --mode keyword "K1 query"
      python src/search.py --mode semantic "..."
      (default mode: hybrid)

Procedures (RULES) and closed cases (HISTORY) are searched SEPARATELY and shown apart:
a case shows how something was handled before; it is never a rule and never evidence.
The question is masked by the gateway first (a staff member may type a name).
"""
import json
import math
import pickle
import re
import sys
from collections import Counter

import numpy as np

from config import PROJECT_DIR
from embeddings import Embedder

INDEX = PROJECT_DIR / "index"
MIN_SCORE = {"procedure": 0.35, "case": 0.45}   # semantic floor: below = "no match" (tune on own questions)
MIN_SCORE_TFIDF = {"procedure": 0.08, "case": 0.10}   # the fallback gives lower scores
RRF_K = 60                                       # Reciprocal Rank Fusion constant (the usual value)
TOKEN_RE = re.compile(r"[a-z0-9]+(?:/[a-z0-9]+)?")

# Domain knowledge, not AI: these words tell us whether a question is about an import or an export.
IMPORT_WORDS = re.compile(r"\bk ?1\b|\bimport|\bim26\d{4}\b|\bdelivery order\b|\bD/?O\b|\bconsignee\b|\bdischarg|"
                          r"\barriv|\bETA\b|\bduty\b|\bduti\b|\binspect|\bexamin|\bperiksa|\bsampai\b", re.I)
EXPORT_WORDS = re.compile(r"\bk ?2\b|\bexport|\bex26\d{4}\b|cut-?off|\bVGM\b|\brolled\b|\bshipper\b|\bempty container", re.I)


def direction_of(question: str) -> str | None:
    """'IMPORT', 'EXPORT' or None (unclear or both)."""
    imp, exp = bool(IMPORT_WORDS.search(question)), bool(EXPORT_WORDS.search(question))
    return "IMPORT" if imp and not exp else "EXPORT" if exp and not imp else None


def allowed(chunk: dict, direction: str | None) -> bool:
    """For an import question, leave out export procedures and export cases (and the reverse).
    General documents (policies, guides) always stay."""
    if direction is None:
        return True
    if chunk["kind"] == "case":
        return chunk.get("direction", "").upper() == direction
    other = "-EXP-" if direction == "IMPORT" else "-IMP-"
    return other not in chunk["doc"].upper()


class SearchIndex:
    def __init__(self):
        self.chunks = [json.loads(line) for line in open(INDEX / "chunks.jsonl", encoding="utf-8")]
        self.vectors = np.load(INDEX / "vectors.npy")
        meta = json.loads((INDEX / "meta.json").read_text())
        self.backend = meta["backend"]
        self.embedder = Embedder(prefer="fastembed" if meta["backend"].startswith("fastembed") else "tfidf")
        if (INDEX / "tfidf.pkl").exists() and self.embedder.backend == "tfidf":
            self.embedder._tfidf = pickle.loads((INDEX / "tfidf.pkl").read_bytes())
        self._direction = None
        self.min_score = MIN_SCORE if self.embedder.backend.startswith("fastembed") else MIN_SCORE_TFIDF
        self.tokens = [TOKEN_RE.findall(self.text_of(c).lower()) for c in self.chunks]
        self.doc_freq = Counter(t for tokens in self.tokens for t in set(tokens))
        self.avg_len = sum(map(len, self.tokens)) / max(len(self.tokens), 1)

    @staticmethod
    def text_of(chunk: dict) -> str:
        return f"{chunk['title']} | {chunk['section_title']}\n{chunk['text']}"

    def _ids(self, kind: str) -> list[int]:
        return [i for i, c in enumerate(self.chunks) if c["kind"] == kind and allowed(c, self._direction)]

    def context_for(self, chunk: dict) -> str:
        """The whole numbered section a hit belongs to (3.1 found -> 3.1, 3.2, 3.3 ...), so the
        answer can use a neighbouring item. Citations still point at the item that was found."""
        if chunk["kind"] != "procedure":
            return chunk["text"]
        top = chunk["section"].split(".")[0]
        siblings = [c for c in self.chunks if c["kind"] == "procedure" and c["doc"] == chunk["doc"]
                    and c["section"].split(".")[0] == top]
        lines = []
        for c in siblings:
            lines += [l for l in c["text"].splitlines() if l not in lines]
        return "\n".join(lines)

    def semantic_scores(self, question: str, kind: str) -> dict[int, float]:
        query = self.embedder.embed([question])[0]
        ids = self._ids(kind)
        scores = self.vectors[ids] @ query
        return {i: float(s) for i, s in zip(ids, scores)}

    def keyword_scores(self, question: str, kind: str, k1: float = 1.5, b: float = 0.75) -> dict[int, float]:
        """Plain BM25: the usual keyword ranking (what a search box does)."""
        terms = TOKEN_RE.findall(question.lower())
        n = len(self.chunks)
        result = {}
        for i in self._ids(kind):
            counts, length, score = Counter(self.tokens[i]), len(self.tokens[i]), 0.0
            for term in terms:
                if counts[term]:
                    idf = math.log(1 + (n - self.doc_freq[term] + 0.5) / (self.doc_freq[term] + 0.5))
                    score += idf * counts[term] * (k1 + 1) / (counts[term] + k1 * (1 - b + b * length / self.avg_len))
            if score > 0:
                result[i] = score
        return result

    def search(self, question: str, kind: str, mode: str = "hybrid", k: int = 3,
               use_direction: bool = True) -> list[tuple[float, dict]]:
        self._direction = direction_of(question) if use_direction else None
        semantic = self.semantic_scores(question, kind) if mode != "keyword" else {}
        keyword = self.keyword_scores(question, kind) if mode != "semantic" else {}
        if mode == "keyword":
            ranked = sorted(keyword.items(), key=lambda item: -item[1])
        elif mode == "semantic":
            ranked = [(i, s) for i, s in sorted(semantic.items(), key=lambda item: -item[1]) if s >= self.min_score[kind]]
        else:
            # Hybrid: Reciprocal Rank Fusion of both rankings. Only chunks that are at least
            # somewhat close in MEANING are allowed (stops keyword-only matches on unrelated text).
            fused: dict[int, float] = {}
            for ranking in (sorted(semantic, key=lambda i: -semantic[i]), sorted(keyword, key=lambda i: -keyword[i])):
                for rank, i in enumerate(ranking):
                    fused[i] = fused.get(i, 0) + 1 / (RRF_K + rank + 1)
            ranked = [(i, s) for i, s in sorted(fused.items(), key=lambda item: -item[1])
                      if semantic.get(i, 0) >= self.min_score[kind]]
        results, seen = [], set()
        for i, score in ranked:                       # drop near-duplicate texts
            fingerprint = re.sub(r"\W+", " ", self.chunks[i]["text"].lower())[:160]
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            results.append((score, self.chunks[i]))
            if len(results) == k:
                break
        return results


    # ------------------------------------------------------------ documents
    def search_documents(self, question: str, k: int = 3, use_direction: bool = True) -> list[tuple[float, str]]:
        """Rank whole PROCEDURES (the answer step reads the whole masked procedure).
        Score = best section match + 0.5 x match with the document TITLE, fused (RRF) with the
        keyword ranking. Only documents with at least one section close in meaning are kept."""
        self._direction = direction_of(question) if use_direction else None
        semantic = self.semantic_scores(question, "procedure")
        keyword = self.keyword_scores(question, "procedure")
        if not semantic:
            return []
        query = self.embedder.embed([question])[0]
        best_section: dict[str, float] = {}
        best_keyword: dict[str, float] = {}
        titles: dict[str, str] = {}
        for i, score in semantic.items():
            doc = self.chunks[i]["doc"]
            titles[doc] = self.chunks[i]["title"]
            best_section[doc] = max(best_section.get(doc, -1), score)
            best_keyword[doc] = max(best_keyword.get(doc, 0), keyword.get(i, 0))
        docs = list(best_section)
        title_vectors = self.embedder.embed([titles[d] for d in docs])
        title_score = dict(zip(docs, (title_vectors @ query).tolist()))
        combined = {d: best_section[d] + 0.5 * title_score[d] for d in docs}
        fused: dict[str, float] = {}
        for ranking in (sorted(docs, key=lambda d: -combined[d]), sorted(docs, key=lambda d: -best_keyword[d])):
            for rank, doc in enumerate(ranking):
                fused[doc] = fused.get(doc, 0) + 1 / (RRF_K + rank + 1)
        ranked = sorted((d for d in docs if best_section[d] >= self.min_score["procedure"]), key=lambda d: -fused[d])
        return [(fused[d], d) for d in ranked[:k]]


def citation(chunk: dict) -> str:
    """Document, section and page, plus a link the web app will serve (opens at that page)."""
    if chunk["kind"] == "procedure":
        label = f"{chunk['doc']} v{chunk['version']} §{chunk['section']}, page {chunk['page']}"
        folder = "procedures"
    else:
        label = f"closed case {chunk['doc']}, page {chunk['page']}"
        folder = "closed_cases"
    return f"{label}  /files/{folder}/{chunk['file']}#page={chunk['page']}"


def main() -> None:
    args = sys.argv[1:]
    mode = args[args.index("--mode") + 1] if "--mode" in args else "hybrid"
    question = " ".join(a for i, a in enumerate(args) if a != "--mode" and (i == 0 or args[i - 1] != "--mode"))
    from gateway import PrivacyGateway
    question = PrivacyGateway().mask(question, source="search", learn=False).text
    index = SearchIndex()
    print(f"[{mode}, {index.backend}, direction={direction_of(question) or 'any'}] {question}")
    procedures = index.search(question, "procedure", mode)
    cases = index.search(question, "case", mode)
    if not procedures and not cases:
        print("No matching procedure or case.")
        return
    print("Procedures (rules):" if procedures else "Procedures (rules): no matching procedure.")
    for score, chunk in procedures:
        print(f"  {score:6.3f} {citation(chunk)}")
        for line in index.context_for(chunk).splitlines()[:6]:
            print(f"         {line[:100]}")
    print("Similar closed cases (history only, not rules or evidence):" if cases else
          "Similar closed cases: none.")
    for score, chunk in cases:
        warn = "  (INCOMPLETE case: do not copy)" if chunk.get("incomplete") else ""
        first = chunk["text"].splitlines()[1] if len(chunk["text"].splitlines()) > 1 else ""
        print(f"  {score:6.3f} {citation(chunk)}{warn}\n         {first[:100]}")


if __name__ == "__main__":
    main()