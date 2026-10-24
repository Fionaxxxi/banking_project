import math
import hashlib
import json
from pathlib import Path
from threading import Lock
import re
from typing import Any, Dict, List, Optional


DEFAULT_RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L6-v2"
DEFAULT_RERANK_REVISION = "c5ee24cb16019beea0893ab7796b1df96625c6b8"


class CrossEncoderReranker:
    """Lazily load a pinned Cross-Encoder and reorder retrieval candidates."""

    def __init__(
        self,
        model_id: str = DEFAULT_RERANK_MODEL,
        revision: Optional[str] = DEFAULT_RERANK_REVISION,
        max_length: int = 512,
        batch_size: int = 32,
        device: str = "cpu",
        asset_manifest: Optional[str] = None,
    ) -> None:
        self.model_id = model_id
        self.revision = revision
        self.max_length = max_length
        self.batch_size = batch_size
        self.device = device
        self._model: Optional[Any] = None
        self.asset_manifest = asset_manifest
        self._load_lock = Lock()

    @property
    def model(self) -> Any:
        with self._load_lock:
            if self._model is None:
                from sentence_transformers import CrossEncoder
                if self.asset_manifest:
                    root = Path(self.model_id).resolve()
                    manifest = json.loads(Path(self.asset_manifest).read_text(encoding="utf-8"))
                    if not manifest.get("files"):
                        raise ValueError("reranker asset manifest is empty")
                    for name, expected in manifest["files"].items():
                        path = (root / name).resolve()
                        if root not in path.parents or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                            raise ValueError("reranker asset hash mismatch")
                self._model = CrossEncoder(
                    self.model_id, revision=self.revision,
                    max_length=self.max_length, device=self.device,
                )
        return self._model

    def warmup(self) -> None:
        """Verify pinned assets and initialize inference before serving traffic."""
        self.model.predict(
            [("startup readiness", "Local reranker readiness check.")],
            batch_size=1, show_progress_bar=False, convert_to_numpy=True,
        )

    def rerank(
        self,
        query: str,
        candidates: List[Dict[str, Any]],
        top_n: int,
    ) -> List[Dict[str, Any]]:
        """Rerank a candidate prefix and preserve the remaining retrieval order."""
        if not candidates:
            return []

        limit = min(max(int(top_n), 1), len(candidates))
        prefix = candidates[:limit]
        # Source identity and period are often present only on a report's cover.
        # Give every passage its real title so repeated boilerplate does not win
        # merely because it repeats the issuer and filing year within its body.
        pairs = [(query, ("Source: " + str(item["title"]).replace("_", " ") + "\n" if item.get("title") else "")
                  + str(item.get("chunk_text", ""))) for item in prefix]
        raw_scores = self.model.predict(
            pairs,
            batch_size=self.batch_size,
            show_progress_bar=False,
            convert_to_numpy=True,
        )

        if len(raw_scores) != limit:
            raise RuntimeError(
                f"reranker_score_count_mismatch: expected {limit}, got {len(raw_scores)}"
            )

        scored = []
        for item, raw_score in zip(prefix, raw_scores):
            logit = float(raw_score)
            row = dict(item)
            row["retrieval_score"] = float(item.get("score", 0.0))
            row["rerank_score"] = _sigmoid(logit)
            row["score"] = row["rerank_score"]
            scored.append(row)

        scored.sort(key=lambda item: item["rerank_score"], reverse=True)
        return scored + candidates[limit:]


class EmbeddingReranker:
    """Offline-safe semantic reranker using the project's pinned embedding model."""

    model_id = "project-embedding-cosine-v1"

    def __init__(self, retrieval_weight: float = 0.25) -> None:
        self.retrieval_weight = max(0.0, min(1.0, retrieval_weight))

    def rerank(self, query: str, candidates: List[Dict[str, Any]], top_n: int) -> List[Dict[str, Any]]:
        if not candidates:
            return []
        from pipeline.embedder import embed_texts

        limit = min(max(int(top_n), 1), len(candidates))
        prefix = candidates[:limit]
        texts = [query] + [str(item.get("chunk_text", "")) for item in prefix]
        vectors = embed_texts(texts)
        query_vector = vectors[0]
        scored = []
        table_intent = any(token in query.lower() for token in ("表", "数据", "多少", "占比", "率", "金额", "同比", "环比"))
        exact_terms = {term.lower() for term in re.findall(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9]{1,9}(?![A-Za-z0-9])", query)}
        for item, vector in zip(prefix, vectors[1:]):
            semantic = (_cosine(query_vector, vector) + 1.0) / 2.0
            retrieval = float(item.get("score", 0.0))
            table_bonus = 0.06 if table_intent and item.get("chunk_type") == "table" else 0.0
            text_lower = str(item.get("chunk_text", "")).lower()
            exact_bonus = (0.15 * sum(term in text_lower for term in exact_terms) / len(exact_terms)) if exact_terms else 0.0
            score = (1.0 - self.retrieval_weight) * semantic + self.retrieval_weight * retrieval + table_bonus + exact_bonus
            row = dict(item)
            row["retrieval_score"] = retrieval
            row["rerank_score"] = min(1.0, score)
            row["score"] = row["rerank_score"]
            scored.append(row)
        scored.sort(key=lambda item: item["rerank_score"], reverse=True)
        return scored + candidates[limit:]


def _cosine(left, right) -> float:
    dot = sum(float(a) * float(b) for a, b in zip(left, right))
    ln = math.sqrt(sum(float(a) ** 2 for a in left))
    rn = math.sqrt(sum(float(b) ** 2 for b in right))
    return dot / (ln * rn) if ln and rn else 0.0


def _sigmoid(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exp_value = math.exp(value)
    return exp_value / (1.0 + exp_value)
