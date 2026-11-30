"""Text embeddings with fastembed (ONNX, CPU) and the resumable Article.text_embedding refresh."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Literal

import numpy as np
from fastembed import TextEmbedding

from .config import Settings
from .db import Graph
from .runs import analytics_run

log = logging.getLogger(__name__)

PAGE = 2_048        # articles read, embedded and written per transaction (the resume unit)
ENCODE_BATCH = 128  # texts per ONNX forward pass

ENSURE_INDEX = """
CREATE VECTOR INDEX article_text_vec IF NOT EXISTS
FOR (n:Article) ON n.text_embedding
OPTIONS { indexConfig: {
  `vector.dimensions`: $dims, `vector.similarity_function`: 'cosine', `vector.quantization.type`: 'none'
} }"""

COUNT_TODO = """
MATCH (a:Article)
WHERE a.text IS NOT NULL AND ($all OR a.text_embedding IS NULL OR a.text_embedding_model <> $model)
RETURN count(a) AS n"""

NEXT_PAGE = """
MATCH (a:Article)
WHERE a.text IS NOT NULL AND a.article_id > $after
  AND ($all OR a.text_embedding IS NULL OR a.text_embedding_model <> $model)
RETURN a.article_id AS article_id, a.text AS text
ORDER BY a.article_id LIMIT $limit"""

WRITE_PAGE = """
UNWIND $rows AS row
MATCH (a:Article {article_id: row.article_id})
SET a.text_embedding = row.vector, a.text_embedding_model = $model, a.text_embedding_run_id = $run_id"""


class Embedder:
    """Lazily loaded fastembed model, cached in the shared model volume."""

    def __init__(self, settings: Settings) -> None:
        self.model_name = settings.embed_model
        self.cache_dir = str(settings.model_cache)
        self._model: TextEmbedding | None = None
        self._lock = threading.Lock()

    @property
    def model(self) -> TextEmbedding:
        with self._lock:
            if self._model is None:
                log.info("loading embedding model %s", self.model_name)
                self._model = TextEmbedding(model_name=self.model_name, cache_dir=self.cache_dir, threads=4)
            return self._model

    @property
    def dims(self) -> int:
        return int(TextEmbedding.get_embedding_size(self.model_name))

    def embed(self, texts: list[str], kind: Literal["query", "passage"]) -> np.ndarray:
        encode = self.model.query_embed if kind == "query" else self.model.passage_embed
        vectors = np.asarray(list(encode(texts, batch_size=ENCODE_BATCH)), dtype=np.float32)
        return vectors.reshape(len(texts), self.dims)


def refresh_articles(graph: Graph, embedder: Embedder, only_missing: bool) -> dict[str, Any]:
    """Embed Article.text page by page; each page commits, so an interrupted refresh resumes."""
    version = graph.data_version()
    graph.query(ENSURE_INDEX, dims=embedder.dims)
    todo = graph.query(COUNT_TODO, all=not only_missing, model=embedder.model_name)[0]["n"]
    if todo == 0:  # nothing to do: keep the current run as the provenance of the stored vectors
        return {"run_id": None, "model": embedder.model_name, "dims": embedder.dims, "todo": 0, "written": 0}
    params = {"model": embedder.model_name, "dims": embedder.dims, "only_missing": only_missing,
              "page": PAGE, "encode_batch": ENCODE_BATCH}
    with analytics_run(graph, "text_embedding", version, params) as run:
        written, after, started = 0, "", time.monotonic()
        while True:
            page = graph.query(NEXT_PAGE, after=after, all=not only_missing,
                               model=embedder.model_name, limit=PAGE)
            if not page:
                break
            vectors = embedder.embed([row["text"] for row in page], "passage")
            rows = [{"article_id": row["article_id"], "vector": vec.tolist()}
                    for row, vec in zip(page, vectors, strict=True)]
            graph.query(WRITE_PAGE, rows=rows, model=embedder.model_name, run_id=run.id)
            written += len(rows)
            after = page[-1]["article_id"]
            log.info("embedded %d/%d articles (%.0f/s)", written, todo, written / (time.monotonic() - started))
        run.summary = {"todo": todo, "written": written,
                       "articles_per_s": round(written / max(time.monotonic() - started, 1e-9), 1)}
    return {"run_id": run.id, "model": embedder.model_name, "dims": embedder.dims, **run.summary}
