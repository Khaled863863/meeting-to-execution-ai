"""Local embeddings. Sentence-Transformers when installed with cached weights; otherwise a
deterministic hashing embedder (bilingual word + char n-grams). Both run fully locally."""
from __future__ import annotations

import hashlib
import logging
from functools import lru_cache

import numpy as np

from app.ai.textutil import normalize, tokens
from app.config import get_settings

log = logging.getLogger("m2e.embeddings")
DIM = 384


class HashingEmbedder:
    name = "hashing-ngram-384"

    def _idx(self, feat: str) -> tuple[int, float]:
        h = int.from_bytes(hashlib.blake2b(feat.encode(), digest_size=8).digest(), "little")
        return h % DIM, (1.0 if (h >> 63) & 1 else -1.0)

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = np.zeros(DIM, dtype=np.float32)
            toks = tokens(t)
            for tok in toks:
                i, s = self._idx("w:" + tok)
                v[i] += 2.0 * s
            for a, b in zip(toks, toks[1:]):
                i, s = self._idx(f"b:{a}_{b}")
                v[i] += 1.0 * s
            norm_t = normalize(t)
            for w in norm_t.split():
                w = f"#{w}#"
                for n in (3, 4):
                    for j in range(max(0, len(w) - n + 1)):
                        i, s = self._idx("c:" + w[j:j + n])
                        v[i] += 0.35 * s
            n = np.linalg.norm(v)
            out.append((v / n).tolist() if n else v.tolist())
        return out


class STEmbedder:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # optional dependency
        self.model = SentenceTransformer(model_name, local_files_only=True)
        self.name = model_name

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self.model.encode(texts, normalize_embeddings=True).tolist()


@lru_cache
def get_embedder():
    st = get_settings()
    if st.embedding_provider in ("auto", "sentence_transformers"):
        try:
            return STEmbedder(st.embedding_model)
        except Exception as e:  # not installed or weights not cached
            if st.embedding_provider == "sentence_transformers":
                log.warning("sentence-transformers unavailable (%s); falling back to hashing", type(e).__name__)
    return HashingEmbedder()


def cosine_matrix(query: list[float], matrix: list[list[float]]) -> np.ndarray:
    if not matrix:
        return np.zeros(0)
    m = np.asarray(matrix, dtype=np.float32)
    q = np.asarray(query, dtype=np.float32)
    if m.shape[1] != q.shape[0]:
        return np.zeros(len(matrix))
    return m @ q
