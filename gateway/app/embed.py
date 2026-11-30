"""Local text embeddings (fastembed, BAAI/bge-small-en-v1.5, 384 dims), cached in the shared model volume.
Stored knowledge is embedded as passages; search queries use the model's query instruction."""

from __future__ import annotations

import threading

from fastembed import TextEmbedding

DIMS = 384


class Embedder:
    def __init__(self, model: str, cache_dir: str) -> None:
        self.model_name = model
        self._cache_dir = cache_dir
        self._model: TextEmbedding | None = None
        self._lock = threading.Lock()
        self.error: str | None = None

    @property
    def ready(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        with self._lock:
            if self._model is None:
                try:
                    self._model = TextEmbedding(model_name=self.model_name, cache_dir=self._cache_dir, threads=2)
                    self.error = None
                except Exception as exc:  # noqa: BLE001 - surfaced through /health and tool errors
                    self.error = f"{type(exc).__name__}: {exc}"[:300]
                    raise

    def passages(self, texts: list[str]) -> list[list[float]]:
        model = self._get()
        with self._lock:
            return [[float(x) for x in v] for v in model.passage_embed(texts)]

    def query(self, text: str) -> list[float]:
        model = self._get()
        with self._lock:
            return [float(x) for x in next(iter(model.query_embed(text)))]

    def _get(self) -> TextEmbedding:
        if self._model is None:
            self.load()
        assert self._model is not None
        return self._model
