"""BM25 retrieval, pure Python.

Why not embeddings: the review runs on an unseen folder, unattended, on a laptop. BM25 needs no model
download, is deterministic (the same eval run twice gives the same retrieval), and its failures are
explainable in the report. The optimizer can still widen recall (top_k, chunk size, query expansion).
"""
from __future__ import annotations

import math
from collections import Counter

from .documents import Chunk
from .textutil import tokens


class BM25Index:
    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.doc_tokens = [tokens(c.text + " " + c.doc_id.replace("_", " ")) for c in chunks]
        self.tf = [Counter(t) for t in self.doc_tokens]
        self.lens = [len(t) for t in self.doc_tokens]
        self.avgdl = (sum(self.lens) / len(self.lens)) if self.lens else 1.0
        df = Counter()
        for t in self.doc_tokens:
            df.update(set(t))
        n = len(chunks)
        self.idf = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}

    def search(self, query: str, k: int = 4) -> list[tuple[Chunk, float]]:
        q = tokens(query)
        if not q or not self.chunks:
            return []
        scores = []
        for i, tf in enumerate(self.tf):
            s = 0.0
            for w in q:
                if w not in tf:
                    continue
                f = tf[w]
                s += self.idf.get(w, 0) * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.lens[i] / self.avgdl))
            if s > 0:
                scores.append((i, s))
        scores.sort(key=lambda x: -x[1])
        return [(self.chunks[i], s) for i, s in scores[:k]]

    def multi_search(self, queries: list[str], k: int) -> list[tuple[Chunk, float]]:
        """Reciprocal rank fusion over several phrasings of the same question."""
        fused: dict[str, float] = {}
        by_id = {}
        for q in queries:
            for rank, (c, _) in enumerate(self.search(q, k * 2)):
                fused[c.chunk_id] = fused.get(c.chunk_id, 0) + 1 / (60 + rank)
                by_id[c.chunk_id] = c
        ordered = sorted(fused.items(), key=lambda x: -x[1])[:k]
        return [(by_id[cid], s) for cid, s in ordered]
