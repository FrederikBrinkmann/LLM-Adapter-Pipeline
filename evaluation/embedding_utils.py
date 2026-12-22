"""Semantische Ähnlichkeit für weiche Felder (Zusammenfassung, Beschreibung).

Nutzt sentence-transformers, wenn installiert (pip install -r evaluation/requirements.txt).
Sonst ein einfacher Textvergleich, damit die Auswertung auch in der CI läuft.
"""
from __future__ import annotations

from difflib import SequenceMatcher
from functools import lru_cache


@lru_cache(maxsize=1)
def _model():
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError:
        return None
    return SentenceTransformer("all-MiniLM-L6-v2")


def embedding_similarity(text1: str, text2: str) -> float:
    if not text1 or not text2:
        return 0.0
    model = _model()
    if model is None:
        return SequenceMatcher(None, text1.lower(), text2.lower()).ratio()
    import numpy as np

    a, b = model.encode([text1, text2], convert_to_numpy=True)
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def backend_name() -> str:
    return "sentence-transformers" if _model() is not None else "difflib"
