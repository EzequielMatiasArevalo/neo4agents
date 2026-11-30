"""Hybrid retrieval: vector SEARCH (in-index filter) plus full-text SEARCH, fused by reciprocal rank."""

from __future__ import annotations

from typing import Any, Literal

from neo4j import ManagedTransaction
from pydantic import Field

from ..catalog import Args, Out, tool
from ..registry import KINDS, ROLES
from ..runtime import Ctx
from ..text import clean, lucene_query
from .common import DATA_NOTICE, KNOWLEDGE_BRIEF, brief, evidence_refs

RRF_K = 60

_KNOWLEDGE_VEC = """
CYPHER 25 MATCH (k:Knowledge)
SEARCH k IN (VECTOR INDEX knowledge_vec FOR $vec WHERE k.status = $status LIMIT $n) SCORE AS score
RETURN k.id AS id, score"""
_KNOWLEDGE_VEC_KINDS = """
CYPHER 25 MATCH (k:Knowledge)
SEARCH k IN (VECTOR INDEX knowledge_vec FOR $vec WHERE k.status = $status AND k.kind IN $kinds LIMIT $n)
  SCORE AS score
RETURN k.id AS id, score"""
_KNOWLEDGE_FT = """
CYPHER 25 MATCH (k:Knowledge)
WHERE k.status = $status AND ($kinds IS NULL OR k.kind IN $kinds)
SEARCH k IN (FULLTEXT INDEX knowledge_ft FOR $q LIMIT 50) SCORE AS score
RETURN k.id AS id, score ORDER BY score DESC LIMIT $n"""
_ARTICLE_VEC = """
CYPHER 25 MATCH (a:Article)
SEARCH a IN (VECTOR INDEX article_text_vec FOR $vec LIMIT $n) SCORE AS score
RETURN a.article_id AS id, score"""
_ARTICLE_FT = """
CYPHER 25 MATCH (a:Article)
SEARCH a IN (FULLTEXT INDEX article_ft FOR $q LIMIT $n) SCORE AS score
RETURN a.article_id AS id, score"""


def rrf(*rankings: list[str]) -> list[str]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking):
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
    return sorted(scores, key=lambda k: (-scores[k], k))


class SearchKnowledge(Args):
    query: str = Field(min_length=2, max_length=500, description="What you want to know, in plain words")
    kinds: list[Literal[KINDS]] | None = Field(default=None, max_length=5)  # type: ignore[valid-type]
    status: Literal["active", "proposed", "disputed"] = Field(
        default="active", description="active (default, trusted); proposed/disputed only to review them")
    limit: int = Field(default=8, ge=1, le=8)


@tool("read", ROLES, writes=False)
def search_knowledge(ctx: Ctx, args: SearchKnowledge) -> Out:
    """Search the shared knowledge base (findings, insights, hypotheses, decisions, procedures) before
    planning or computing anything. Hybrid semantic + keyword search; returns at most 8 items with id,
    kind, confidence, age, author, scope and evidence ids. Only active items unless status is set."""
    query = clean(args.query)
    vec = ctx.svc.embedder.query(query)
    lucene = lucene_query(query)
    params: dict[str, Any] = {"vec": vec, "status": args.status, "kinds": args.kinds, "n": 24, "q": lucene}

    def work(tx: ManagedTransaction) -> tuple[list[str], list[str]]:
        vector = [r["id"] for r in tx.run(_KNOWLEDGE_VEC_KINDS if args.kinds else _KNOWLEDGE_VEC, params)]
        text = [r["id"] for r in tx.run(_KNOWLEDGE_FT, params)] if lucene else []
        return vector, text

    vector, text = ctx.db.read_tx(work, metadata=ctx.md())
    ids = rrf(vector, text)[: args.limit]
    rows = ctx.db.read(
        f"""
        UNWIND range(0, size($ids) - 1) AS i
        MATCH (k:Knowledge {{id: $ids[i]}})
        OPTIONAL MATCH (k)-[:SUPPORTED_BY]->(e)
        WITH i, k, collect([labels(e), coalesce(e.id, e.key, e.cache_key)])[..5] AS ev
        RETURN {KNOWLEDGE_BRIEF}, ev ORDER BY i
        """, {"ids": ids}, metadata=ctx.md())
    items = [brief({**r, "evidence": evidence_refs(r["ev"])}, ctx.data_version) for r in rows]

    def touch(tx: ManagedTransaction) -> None:
        tx.run("""UNWIND $ids AS id MATCH (k:Knowledge {id: id})
                  SET k.access_count = coalesce(k.access_count, 0) + 1, k.last_accessed_at = datetime()""",
               ids=ids).consume()
        ctx.record(tx, rows=len(items))

    ctx.db.write_tx(touch, metadata=ctx.md())
    return Out({"items": items, "data_notice": DATA_NOTICE,
                "hint": None if items else "nothing stored yet; compute it, then record what you learned"},
               rows=len(items), recorded=True)


class SearchArticles(Args):
    query: str = Field(min_length=2, max_length=300, description="Product words, e.g. 'black denim jacket'")
    product_type_no: str | None = Field(default=None, pattern=r"^-?\d{1,8}$")
    department_no: str | None = Field(default=None, pattern=r"^-?\d{1,8}$")
    limit: int = Field(default=10, ge=1, le=20)


@tool("read", ROLES)
def search_articles(ctx: Ctx, args: SearchArticles) -> Out:
    """Find catalogue articles by description: keyword search on name/description fused with semantic
    search on article text embeddings (when ml has computed them). Optional product type / department filter."""
    query = clean(args.query)
    lucene = lucene_query(query)
    vec = ctx.svc.embedder.query(query)

    def work(tx: ManagedTransaction) -> tuple[list[str], list[str]]:
        text = [r["id"] for r in tx.run(_ARTICLE_FT, q=lucene, n=100)] if lucene else []
        vector = [r["id"] for r in tx.run(_ARTICLE_VEC, vec=vec, n=100)]
        return vector, text

    vector, text = ctx.db.read_tx(work, metadata=ctx.md())
    ranked = rrf(vector, text)[:200]
    rows = ctx.db.read(
        """
        UNWIND range(0, size($ids) - 1) AS i
        MATCH (a:Article {article_id: $ids[i]})
        WHERE ($pt IS NULL OR EXISTS { (a)-[:OF_TYPE]->(:ProductType {product_type_no: $pt}) })
          AND ($dep IS NULL OR EXISTS { (a)-[:IN_DEPARTMENT]->(:Department {department_no: $dep}) })
        RETURN a.article_id AS article_id, a.prod_name AS prod_name, a.product_type_name AS product_type,
               a.colour_group_name AS colour, a.department_name AS department, left(a.detail_desc, 160) AS desc
        ORDER BY i LIMIT $limit
        """, {"ids": ranked, "pt": args.product_type_no, "dep": args.department_no, "limit": args.limit},
        metadata=ctx.md())
    items = [{"article_id": r["article_id"], "product_type": r["product_type"], "colour": r["colour"],
              "department": r["department"], "data": {"name": r["prod_name"], "description": r["desc"]}}
             for r in rows]
    return Out({"items": items, "modes": [m for m, hits in (("vector", vector), ("fulltext", text)) if hits],
                "data_notice": DATA_NOTICE}, rows=len(items))
