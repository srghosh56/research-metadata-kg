"""Hybrid search: BM25 full text with facets + dense vectors, fused by RRF.

Two backends share one interface and the same fusion code:
- `LocalIndex`: in-process (Okapi BM25 + numpy cosine), persisted under
  data/index/. Used on a laptop without Docker and for the evaluation.
- `OpenSearchIndex`: OpenSearch single node (compose `search` profile) with a
  BM25 text mapping and a `knn_vector` field; results fused client-side.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

from kg.index.documents import SearchDoc
from kg.logging import get_logger
from kg.settings import data_dir, load_config

Vector = npt.NDArray[np.float32]

log = get_logger(__name__)

_TOKEN = re.compile(r"[\w]+", re.UNICODE)
_STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "were",
        "with",
    ]
)
RRF_K = 60


def tokenize(text: str) -> list[str]:
    return [
        t for t in (m.group(0).casefold() for m in _TOKEN.finditer(text)) if t not in _STOP and len(t) > 1
    ]


# ------------------------------------------------------------------ embeddings


class Embedder(Protocol):
    name: str

    def encode(self, texts: Sequence[str]) -> Vector: ...


class SentenceTransformerEmbedder:
    """CPU sentence-transformers model; the model cache lives in data/."""

    def __init__(self, model_name: str | None = None) -> None:
        os.environ.setdefault("HF_HOME", str(data_dir("hf_cache")))
        from sentence_transformers import SentenceTransformer

        self.name = model_name or str(load_config().section("embeddings").get("model"))
        self.model = SentenceTransformer(self.name, device="cpu")

    def encode(self, texts: Sequence[str]) -> Vector:
        vectors = self.model.encode(
            list(texts), batch_size=64, normalize_embeddings=True, show_progress_bar=False
        )
        return np.asarray(vectors, dtype=np.float32)


class HashEmbedder:
    """Deterministic mock embedder for tests: hashed bag of words, normalised."""

    name = "hash-embedder"

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim

    def encode(self, texts: Sequence[str]) -> Vector:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, text in enumerate(texts):
            for token in tokenize(text):
                out[i, int(hashlib.md5(token.encode()).hexdigest()[:8], 16) % self.dim] += 1.0
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        result: Vector = (out / np.maximum(norms, 1e-9)).astype(np.float32)
        return result


def get_embedder(mock: bool | None = None) -> Embedder:
    """The configured embedder. KG_EMBEDDINGS_MOCK=1 selects the hash embedder, so CI and
    the end-to-end test need neither sentence-transformers nor a model download."""
    if mock is None:
        mock = os.environ.get("KG_EMBEDDINGS_MOCK") == "1"
        mock = mock or bool(load_config().section("embeddings").get("mock", False))
    if mock:
        return HashEmbedder()
    return SentenceTransformerEmbedder()


# ------------------------------------------------------------------ results


@dataclass
class Hit:
    iri: str
    score: float
    title: str
    type: str
    ranks: dict[str, int]

    def as_dict(self) -> dict[str, Any]:
        return {
            "iri": self.iri,
            "score": round(self.score, 5),
            "title": self.title,
            "type": self.type,
            "ranks": self.ranks,
        }


def rrf(rankings: dict[str, list[str]], k: int = RRF_K) -> list[tuple[str, float, dict[str, int]]]:
    """Reciprocal rank fusion: score(d) = sum over systems of 1 / (k + rank)."""
    scores: dict[str, float] = defaultdict(float)
    ranks: dict[str, dict[str, int]] = defaultdict(dict)
    for system, ranked in rankings.items():
        for position, iri in enumerate(ranked, start=1):
            scores[iri] += 1.0 / (k + position)
            ranks[iri][system] = position
    return sorted(((iri, s, ranks[iri]) for iri, s in scores.items()), key=lambda x: (-x[1], x[0]))


Filters = dict[str, str | int]


def _passes(doc: SearchDoc, filters: Filters | None) -> bool:
    if not filters:
        return True
    for key, value in filters.items():
        if key == "type" and doc.type != value:
            return False
        if key == "licence" and doc.licence != value:
            return False
        if key == "year" and doc.year != int(value):
            return False
        if key == "subject" and value not in doc.subjects:
            return False
    return True


# ------------------------------------------------------------------ local backend


class LocalIndex:
    """BM25 (k1=1.2, b=0.75) over title/description/subjects/creators plus a
    dense matrix of normalised embeddings."""

    K1 = 1.2
    B = 0.75

    def __init__(self, embedder: Embedder | None = None, directory: Path | None = None) -> None:
        self.embedder = embedder
        self.dir = directory or data_dir("index")
        self.docs: dict[str, SearchDoc] = {}
        self.vectors: dict[str, Vector] = {}
        self._postings: dict[str, dict[str, int]] = {}
        self._lengths: dict[str, int] = {}
        self._matrix: Vector | None = None
        self._matrix_ids: list[str] = []

    # ---- building
    def upsert(self, docs: Sequence[SearchDoc]) -> int:
        if not docs:
            return 0
        for doc in docs:
            self.remove(doc.iri)
            self.docs[doc.iri] = doc
            terms = Counter(tokenize(doc.text()))
            self._lengths[doc.iri] = sum(terms.values())
            for term, tf in terms.items():
                self._postings.setdefault(term, {})[doc.iri] = tf
        if self.embedder is not None:
            vectors = self.embedder.encode([d.text() for d in docs])
            for row, doc in enumerate(docs):
                self.vectors[doc.iri] = vectors[row]
        self._matrix = None
        return len(docs)

    def remove(self, iri: str) -> bool:
        if iri not in self.docs:
            return False
        for term in set(tokenize(self.docs[iri].text())):
            postings = self._postings.get(term)
            if postings is not None:
                postings.pop(iri, None)
                if not postings:
                    del self._postings[term]
        self._lengths.pop(iri, None)
        self.vectors.pop(iri, None)
        del self.docs[iri]
        self._matrix = None
        return True

    # ---- querying
    def bm25(self, query: str, limit: int = 100, filters: Filters | None = None) -> list[tuple[str, float]]:
        n = len(self.docs)
        if n == 0:
            return []
        avg = sum(self._lengths.values()) / n
        scores: dict[str, float] = defaultdict(float)
        for term in set(tokenize(query)):
            postings = self._postings.get(term)
            if not postings:
                continue
            idf = math.log(1 + (n - len(postings) + 0.5) / (len(postings) + 0.5))
            for iri, tf in postings.items():
                denom = tf + self.K1 * (1 - self.B + self.B * self._lengths[iri] / avg)
                scores[iri] += idf * tf * (self.K1 + 1) / denom
        ranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))
        return [(i, s) for i, s in ranked if _passes(self.docs[i], filters)][:limit]

    def dense(self, query: str, limit: int = 100, filters: Filters | None = None) -> list[tuple[str, float]]:
        if self.embedder is None or not self.vectors:
            return []
        if self._matrix is None:
            self._matrix_ids = sorted(self.vectors)
            self._matrix = np.vstack([self.vectors[i] for i in self._matrix_ids])
        q = self.embedder.encode([query])[0]
        with np.errstate(all="ignore"):  # Accelerate BLAS raises spurious FP flags
            sims = self._matrix @ q
        order = np.argsort(-sims)
        out: list[tuple[str, float]] = []
        for idx in order:
            iri = self._matrix_ids[int(idx)]
            if _passes(self.docs[iri], filters):
                out.append((iri, float(sims[int(idx)])))
                if len(out) >= limit:
                    break
        return out

    def search(
        self,
        query: str,
        mode: str = "hybrid",
        limit: int = 10,
        filters: Filters | None = None,
        depth: int = 100,
    ) -> list[Hit]:
        rankings: dict[str, list[str]] = {}
        if mode in ("bm25", "hybrid"):
            rankings["bm25"] = [i for i, _ in self.bm25(query, depth, filters)]
        if mode in ("dense", "hybrid"):
            rankings["dense"] = [i for i, _ in self.dense(query, depth, filters)]
        fused = rrf(rankings)
        return [
            Hit(iri, score, self.docs[iri].title, self.docs[iri].type, ranks)
            for iri, score, ranks in fused[:limit]
        ]

    def facets(
        self, query: str | None = None, filters: Filters | None = None, top: int = 10
    ) -> dict[str, Any]:
        if query:
            iris = [i for i, _ in self.bm25(query, limit=10_000, filters=filters)]
        else:
            iris = [i for i, d in self.docs.items() if _passes(d, filters)]
        counters: dict[str, Counter[str]] = {k: Counter() for k in ("type", "licence", "year", "subject")}
        for iri in iris:
            doc = self.docs[iri]
            counters["type"][doc.type] += 1
            if doc.licence:
                counters["licence"][doc.licence] += 1
            if doc.year:
                counters["year"][str(doc.year)] += 1
            for subject in doc.subjects:
                counters["subject"][subject] += 1
        return {k: c.most_common(top) for k, c in counters.items()}

    # ---- persistence
    def save(self) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "docs.json").write_text(
            json.dumps([d.as_dict() for d in self.docs.values()], ensure_ascii=False), encoding="utf-8"
        )
        ids = sorted(self.vectors)
        meta = {"ids": ids, "embedder": getattr(self.embedder, "name", None)}
        (self.dir / "vectors.json").write_text(json.dumps(meta), encoding="utf-8")
        if ids:
            np.save(self.dir / "vectors.npy", np.vstack([self.vectors[i] for i in ids]))
        return self.dir

    @classmethod
    def load(cls, embedder: Embedder | None = None, directory: Path | None = None) -> LocalIndex:
        index = cls(embedder=None, directory=directory)
        docs_path = index.dir / "docs.json"
        if docs_path.exists():
            docs = [SearchDoc(**d) for d in json.loads(docs_path.read_text(encoding="utf-8"))]
            index.upsert(docs)
        meta_path = index.dir / "vectors.json"
        if meta_path.exists() and (index.dir / "vectors.npy").exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            matrix = np.load(index.dir / "vectors.npy")
            index.vectors = {iri: matrix[i] for i, iri in enumerate(meta["ids"])}
        index.embedder = embedder
        return index


# ------------------------------------------------------------------ OpenSearch backend


class OpenSearchIndex:
    """OpenSearch single node: BM25 text fields, keyword facets, knn_vector."""

    def __init__(self, embedder: Embedder, url: str | None = None, index_name: str | None = None) -> None:
        from opensearchpy import OpenSearch

        cfg = load_config().section("search")
        self.client = OpenSearch(url or str(cfg.get("opensearch_url", "http://localhost:9200")))
        self.index = index_name or str(cfg.get("index_name", "rmkg-outputs"))
        self.embedder = embedder

    def create(self, dim: int) -> None:
        if self.client.indices.exists(index=self.index):
            return
        self.client.indices.create(
            index=self.index,
            body={
                "settings": {"index": {"knn": True}},
                "mappings": {
                    "properties": {
                        "title": {"type": "text"},
                        "description": {"type": "text"},
                        "subjects": {"type": "text", "fields": {"raw": {"type": "keyword"}}},
                        "creators": {"type": "text"},
                        "organisations": {"type": "text", "fields": {"raw": {"type": "keyword"}}},
                        "type": {"type": "keyword"},
                        "licence": {"type": "keyword"},
                        "year": {"type": "integer"},
                        "vector": {"type": "knn_vector", "dimension": dim},
                    }
                },
            },
        )

    def upsert(self, docs: Sequence[SearchDoc]) -> int:
        from opensearchpy import helpers

        if not docs:
            return 0
        vectors = self.embedder.encode([d.text() for d in docs])
        self.create(int(vectors.shape[1]))
        actions = [
            {"_index": self.index, "_id": d.iri, "_source": {**d.as_dict(), "vector": v.tolist()}}
            for d, v in zip(docs, vectors, strict=True)
        ]
        helpers.bulk(self.client, actions)
        return len(actions)

    def remove(self, iri: str) -> bool:
        result = self.client.delete(index=self.index, id=iri, ignore=[404])
        return bool(result.get("result") == "deleted")

    def _filters(self, filters: Filters | None) -> list[dict[str, Any]]:
        mapping = {"type": "type", "licence": "licence", "year": "year", "subject": "subjects.raw"}
        return [{"term": {mapping[k]: v}} for k, v in (filters or {}).items() if k in mapping]

    def search(
        self,
        query: str,
        mode: str = "hybrid",
        limit: int = 10,
        filters: Filters | None = None,
        depth: int = 100,
    ) -> list[Hit]:
        rankings: dict[str, list[str]] = {}
        sources: dict[str, dict[str, Any]] = {}
        flt = self._filters(filters)
        if mode in ("bm25", "hybrid"):
            body = {
                "size": depth,
                "query": {
                    "bool": {
                        "must": {
                            "multi_match": {
                                "query": query,
                                "fields": ["title^3", "subjects^2", "description", "creators"],
                            }
                        },
                        "filter": flt,
                    }
                },
            }
            res = self.client.search(index=self.index, body=body)
            rankings["bm25"] = [h["_id"] for h in res["hits"]["hits"]]
            sources.update({h["_id"]: h["_source"] for h in res["hits"]["hits"]})
        if mode in ("dense", "hybrid"):
            vector = self.embedder.encode([query])[0].tolist()
            body = {
                "size": depth,
                "query": {
                    "knn": {"vector": {"vector": vector, "k": depth, "filter": {"bool": {"filter": flt}}}}
                },
            }
            res = self.client.search(index=self.index, body=body)
            rankings["dense"] = [h["_id"] for h in res["hits"]["hits"]]
            sources.update({h["_id"]: h["_source"] for h in res["hits"]["hits"]})
        return [
            Hit(iri, score, sources[iri].get("title", ""), sources[iri].get("type", ""), ranks)
            for iri, score, ranks in rrf(rankings)[:limit]
        ]
