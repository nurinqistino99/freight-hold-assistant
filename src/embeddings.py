"""Part 6: turn text into vectors ON THIS COMPUTER. No text is sent anywhere to be embedded.

Backend 1 (normal): fastembed with a small multilingual model (English + Malay), run locally
                    through ONNX. The model (~220 MB) is downloaded once; after that it works offline.
Backend 2 (fallback): TF-IDF on character n-grams (scikit-learn). Used when the model cannot be
                    loaded, so search still works (graceful degradation). Clearly labelled.
"""
import os

import numpy as np

from config import PROJECT_DIR

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")   # harmless Windows warning
MODEL_DIR = PROJECT_DIR / "models"          # not in Temp (Windows may clean it); ignored by git

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


class Embedder:
    def __init__(self, prefer: str = "fastembed"):
        self.backend = "tfidf"
        self._model = None
        if prefer == "fastembed":
            try:
                from fastembed import TextEmbedding
                self._model = TextEmbedding(model_name=MODEL_NAME, cache_dir=str(MODEL_DIR))
                self.backend = f"fastembed:{MODEL_NAME}"
            except Exception as exc:  # noqa: BLE001 - any failure means: use the fallback
                print(f"   (embedding model not available: {type(exc).__name__}; using TF-IDF fallback)")
        self._tfidf = None

    def fit(self, texts: list[str]) -> None:
        """Only the TF-IDF fallback needs to learn a vocabulary first."""
        if self._model is None:
            from sklearn.feature_extraction.text import TfidfVectorizer
            self._tfidf = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
            self._tfidf.fit(texts)

    def embed(self, texts: list[str]) -> np.ndarray:
        if self._model is not None:
            vectors = np.array(list(self._model.embed(texts)), dtype=np.float32)
        else:
            vectors = self._tfidf.transform(texts).toarray().astype(np.float32)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors / np.maximum(norms, 1e-9)          # unit length: dot product = cosine