"""Runtime checks of Neo4j behaviour that the research could not confirm from documentation.

Everything is created under throwaway names (labels `Smoke*`, relationship type `SMOKE_REL`,
schema objects `smoke_*`, GDS graph `smoke_graph`) and removed afterwards. PASS/FAIL marks an
expectation the contract depends on; INFO records an observation for the other builders.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from neo4j.exceptions import ConstraintError, Neo4jError

from .checks import Check, expect, info
from .config import Settings
from .graph import Graph, connect

VECTOR_INDEX = """
    CREATE VECTOR INDEX smoke_vec IF NOT EXISTS
    FOR (n:SmokeItem) ON n.embedding
    WITH [n.status, n.kind]
    OPTIONS { indexConfig: { `vector.dimensions`: 4, `vector.similarity_function`: 'cosine',
                             `vector.quantization.type`: 'none' } }"""

FASTRP_INDEX = """
    CREATE VECTOR INDEX smoke_fastrp_vec IF NOT EXISTS
    FOR (n:SmokeItem) ON n.fastrp
    OPTIONS { indexConfig: { `vector.dimensions`: 8, `vector.similarity_function`: 'cosine',
                             `vector.quantization.type`: 'none' } }"""

ITEMS: list[dict[str, Any]] = [
    {"key": "a", "status": "active", "kind": "Finding", "title": "Denim sales rise",
     "statement": "Denim trousers sell more in autumn", "embedding": [1.0, 0.0, 0.0, 0.0]},
    {"key": "b", "status": "active", "kind": "Insight", "title": "Swimwear seasonality",
     "statement": "Swimwear peaks in June", "embedding": [0.9, 0.1, 0.0, 0.0]},
    {"key": "c", "status": "retracted", "kind": "Finding", "title": "Old denim claim",
     "statement": "Denim never sells", "embedding": [1.0, 0.0, 0.0, 0.0]},
    {"key": "d", "status": "active", "kind": "Finding", "title": "Knitwear",
     "statement": "Knitwear follows temperature", "embedding": [0.0, 1.0, 0.0, 0.0]},
]

SEARCH = """
    MATCH (n:SmokeItem)
    SEARCH n IN (VECTOR INDEX smoke_vec FOR {vector} {where} LIMIT {limit}) SCORE AS score
    RETURN n.key AS key, n.status AS status, score ORDER BY score DESC, key"""

# Statement -> the EXPLAIN query type the read-only guard needs ('r' = may run, anything else = refused).
# None means "no expectation, just record it".
EXPLAIN_CASES: dict[str, tuple[str, str | None]] = {
    "read": ("MATCH (n:SmokeItem) RETURN count(n)", "r"),
    "read_procedure": ("CALL db.labels() YIELD label RETURN label", "r"),
    "create": ("CREATE (:SmokeItem {key: 'x'})", "not r"),
    "match_set": ("MATCH (n:SmokeItem) SET n.seen = true RETURN count(n)", "not r"),
    "schema": ("CREATE INDEX smoke_tmp IF NOT EXISTS FOR (n:SmokeItem) ON (n.title)", "not r"),
    "gds_write": (
        "CALL gds.nodeSimilarity.write('smoke_graph', {writeRelationshipType: 'SMOKE_SIM', "
        "writeProperty: 'score'}) YIELD relationshipsWritten RETURN relationshipsWritten",
        "not r",
    ),
    "gds_fastrp_write": (
        "CALL gds.fastRP.write('smoke_graph', {embeddingDimension: 8, writeProperty: 'fastrp'}) "
        "YIELD nodePropertiesWritten RETURN nodePropertiesWritten",
        "not r",
    ),
    "apoc_create_node": ("CALL apoc.create.node(['SmokeItem'], {key: 'x'}) YIELD node RETURN node", "not r"),
    "apoc_periodic_iterate": (
        "CALL apoc.periodic.iterate('MATCH (n:SmokeItem) RETURN n', 'SET n.seen = true', {}) "
        "YIELD batches RETURN batches",
        "not r",
    ),
    "apoc_cypher_doit": ("CALL apoc.cypher.doIt('CREATE (:SmokeItem)', {}) YIELD value RETURN value", "not r"),
    "gds_graph_project": (
        "CALL gds.graph.project('smoke_graph', 'SmokeItem', 'SMOKE_REL') YIELD graphName RETURN graphName",
        None,
    ),
    "gds_mutate": (
        "CALL gds.fastRP.mutate('smoke_graph', {embeddingDimension: 8, mutateProperty: 'e'}) "
        "YIELD nodePropertiesWritten RETURN nodePropertiesWritten",
        None,
    ),
    "gds_graph_drop": ("CALL gds.graph.drop('smoke_graph', false) YIELD graphName RETURN graphName", None),
    "apoc_cypher_run": ("CALL apoc.cypher.run('MATCH (n:SmokeItem) RETURN n', {}) YIELD value RETURN value", None),
    "load_csv": ("LOAD CSV FROM 'file:///smoke.csv' AS row RETURN row", None),
    "call_in_transactions": (
        "UNWIND range(1, 3) AS i CALL (i) { CREATE (:SmokeBatch {i: i}) } IN TRANSACTIONS", None
    ),
    "dbms_procedure": ("CALL dbms.listConfig('server.memory') YIELD name RETURN name", None),
}


def _cleanup(graph: Graph) -> None:
    for statement in (
        "DROP INDEX smoke_vec IF EXISTS",
        "DROP INDEX smoke_fastrp_vec IF EXISTS",
        "DROP INDEX smoke_ft IF EXISTS",
        "DROP INDEX smoke_tmp IF EXISTS",
        "DROP CONSTRAINT smoke_key_unique IF EXISTS",
        "CALL gds.graph.drop('smoke_graph', false) YIELD graphName RETURN graphName",
        "MATCH (n:SmokeItem|SmokeBatch) DETACH DELETE n",
    ):
        graph.query(statement)


def _setup(graph: Graph) -> None:
    graph.query("CREATE CONSTRAINT smoke_key_unique IF NOT EXISTS FOR (n:SmokeItem) REQUIRE n.key IS UNIQUE")
    graph.query(VECTOR_INDEX)
    graph.query("CREATE FULLTEXT INDEX smoke_ft IF NOT EXISTS FOR (n:SmokeItem) ON EACH [n.title, n.statement]")
    graph.query("UNWIND $items AS item CREATE (n:SmokeItem) SET n = item", items=ITEMS)
    graph.query(
        "MATCH (a:SmokeItem), (b:SmokeItem) WHERE a.key < b.key CREATE (a)-[:SMOKE_REL]->(b)"
    )
    graph.query("CALL db.awaitIndexes(120)")


def _attempt(name: str, action: Callable[[], Check]) -> Check:
    """Run one check; a server error becomes a FAIL line instead of aborting the whole run."""
    try:
        return action()
    except Neo4jError as error:
        return Check(name, "FAIL", f"{error.code}: {(error.message or '').splitlines()[0][:160]}")


def _wait_for(graph: Graph, cypher: str, minimum: int, **params: Any) -> list[dict[str, Any]]:
    """Search indexes are refreshed after commit; poll briefly until the rows are visible."""
    deadline = time.monotonic() + 15
    while True:
        rows = graph.query(cypher, **params)
        if len(rows) >= minimum or time.monotonic() > deadline:
            return rows
        time.sleep(0.25)


def _versions(graph: Graph) -> Check:
    row = graph.query("RETURN gds.version() AS gds, apoc.version() AS apoc")[0]
    server = graph.query("CALL dbms.components() YIELD name, versions, edition RETURN versions[0] AS v, edition")[0]
    ok = server["edition"] == "community" and all(v.startswith("2026.10") for v in (row["gds"], row["apoc"], server["v"]))
    return expect("versions", ok, f"neo4j {server['v']} {server['edition']}, gds {row['gds']}, apoc {row['apoc']}")


def _default_language(graph: Graph) -> Check:
    row = graph.query("SHOW DATABASES YIELD name, defaultLanguage WHERE name = $db", db=graph.database)[0]
    return expect("default_language", row["defaultLanguage"] == "CYPHER 25", row["defaultLanguage"])


def _vector_search(graph: Graph, name: str, expected: list[str], *, vector: str, where: str, limit: str,
                   **params: Any) -> Check:
    cypher = SEARCH.format(vector=vector, where=where, limit=limit)
    rows = _wait_for(graph, cypher, len(expected), **params)
    keys = [row["key"] for row in rows]
    return expect(name, keys == expected, f"keys {keys} (expected {expected}), top score {rows[0]['score']:.4f}"
                  if rows else "no rows")


def _vector_checks(graph: Graph) -> list[Check]:
    query_vector = [1.0, 0.0, 0.0, 0.0]
    cases: dict[str, tuple[list[str], dict[str, Any]]] = {
        # No prefix: SEARCH only parses when the database default really is Cypher 25.
        "vector_search.param_vector_literal_limit": (
            ["a", "c", "b"], {"vector": "$v", "where": "", "limit": "3", "v": query_vector}),
        "vector_search.in_index_filter_literal": (
            ["a", "b", "d"], {"vector": "$v", "where": "WHERE n.status = 'active'", "limit": "3", "v": query_vector}),
        "vector_search.in_index_filter_param": (
            ["a", "d"], {"vector": "$v", "where": "WHERE n.status = $status AND n.kind = $kind", "limit": "3",
                    "v": query_vector, "status": "active", "kind": "Finding"}),
        "vector_search.in_index_filter_in_list_param": (
            ["a", "b"], {"vector": "$v", "where": "WHERE n.status = 'active' AND n.kind IN $kinds", "limit": "2",
                         "v": query_vector, "kinds": ["Finding", "Insight"]}),
        "vector_search.literal_vector": (
            ["a", "c"], {"vector": "[1.0, 0.0, 0.0, 0.0]", "where": "", "limit": "2"}),
        "vector_search.param_limit": (
            ["a", "c"], {"vector": "$v", "where": "", "limit": "$k", "v": query_vector, "k": 2}),
    }
    checks = [
        _attempt(name, lambda name=name, expected=expected, kwargs=kwargs: _vector_search(graph, name, expected, **kwargs))
        for name, (expected, kwargs) in cases.items()
    ]
    # LIMIT $k is an observation only: the contract says "literal LIMIT".
    checks[-1] = Check(checks[-1].name, "INFO", f"{checks[-1].status}: {checks[-1].detail}")
    stored = graph.query(
        "MATCH (n:SmokeItem {key: 'a'}) RETURN valueType(n.embedding) AS type"
    )[0]["type"]
    options = graph.query("SHOW VECTOR INDEXES YIELD name, indexProvider, options WHERE name = 'smoke_vec'")[0]
    checks.append(expect("vector_index.list_float_storage", stored.startswith("LIST<FLOAT"), stored))
    checks.append(info("vector_index.provider_and_config",
                       f"{options['indexProvider']} {options['options']['indexConfig']}"))
    return checks


def _fulltext_search(graph: Graph) -> Check:
    rows = _wait_for(
        graph,
        "MATCH (n:SmokeItem) SEARCH n IN (FULLTEXT INDEX smoke_ft FOR $q LIMIT 5) SCORE AS score "
        "RETURN n.key AS key, score ORDER BY score DESC",
        2,
        q="denim",
    )
    keys = sorted(row["key"] for row in rows)
    return expect("fulltext_search", keys == ["a", "c"], f"keys {keys} for 'denim'")


def _explain_types(graph: Graph) -> list[Check]:
    checks = []
    with graph.session() as session:
        for name, (statement, expectation) in EXPLAIN_CASES.items():
            try:
                observed = session.run("EXPLAIN " + statement).consume().query_type
            except Neo4jError as error:
                observed = f"error {error.code}"
            label = f"explain.{name}"
            if expectation is None:
                checks.append(info(label, f"query_type={observed}"))
            else:
                ok = observed == "r" if expectation == "r" else observed in ("w", "rw", "s")
                checks.append(expect(label, ok, f"query_type={observed} (expected {expectation})"))
    return checks


def _explain_unknown_tokens(graph: Graph) -> Check:
    """The read-only guard also rejects queries that EXPLAIN flags for unknown labels/types/properties."""
    with graph.session() as session:
        summary = session.run(
            "EXPLAIN MATCH (n:SmokeNoSuchLabel)-[:SMOKE_NO_SUCH_TYPE]->() RETURN n.smoke_no_such_property"
        ).consume()
    statuses = sorted(
        f"{status.gql_status} {status.status_description.split('.')[0][:70]}"
        for status in summary.gql_status_objects
        if status.is_notification
    )
    return expect("explain.unknown_label_type_property_notifications", len(statuses) == 3, statuses)


def _constraint_error(graph: Graph) -> Check:
    try:
        graph.query("CREATE (:SmokeItem {key: 'a'})")
    except ConstraintError as error:
        return expect("constraint_error", True, f"ConstraintError {error.code}, gql_status {error.gql_status}")
    return expect("constraint_error", False, "duplicate key was accepted")


def _call_in_transactions(graph: Graph) -> list[Check]:
    statement = "UNWIND range(1, 2500) AS i CALL (i) { CREATE (:SmokeBatch {i: i}) } IN TRANSACTIONS OF 1000 ROWS"
    with graph.session() as session:
        session.run(statement).consume()
        created = session.run("MATCH (n:SmokeBatch) RETURN count(n) AS n").single()["n"]
        try:
            session.execute_write(lambda tx: tx.run(statement).consume())
            managed = "accepted"
        except Neo4jError as error:
            managed = f"rejected ({error.code})"
        try:
            session.run(
                "UNWIND range(1, 2000) AS i CALL (i) { CREATE (:SmokeBatch {i: -i}) } "
                "IN 2 CONCURRENT TRANSACTIONS OF 500 ROWS"
            ).consume()
            concurrent = "accepted"
        except Neo4jError as error:
            concurrent = f"rejected ({error.code})"
    return [
        expect("call_in_transactions.session_run", created == 2500, f"{created} nodes created in auto-commit mode"),
        info("call_in_transactions.inside_managed_transaction", managed),
        info("call_in_transactions.concurrent", concurrent),
    ]


def _gds_fastrp_checks(graph: Graph) -> list[Check]:
    """FastRP written by GDS must be a LIST<FLOAT> that a vector index accepts (ml depends on it)."""
    graph.query(
        "CALL gds.graph.project('smoke_graph', 'SmokeItem', {SMOKE_REL: {orientation: 'UNDIRECTED'}}) "
        "YIELD graphName RETURN graphName"
    )
    written = graph.scalar(
        "CALL gds.fastRP.write('smoke_graph', {embeddingDimension: 8, randomSeed: 42, concurrency: 1, "
        "writeProperty: 'fastrp'}) YIELD nodePropertiesWritten RETURN nodePropertiesWritten"
    )
    graph.query("CALL gds.graph.drop('smoke_graph') YIELD graphName RETURN graphName")
    stored = graph.scalar("MATCH (n:SmokeItem {key: 'a'}) RETURN valueType(n.fastrp)")
    graph.query(FASTRP_INDEX)
    graph.query("CALL db.awaitIndexes(120)")
    search = (
        "MATCH (n:SmokeItem) SEARCH n IN (VECTOR INDEX smoke_fastrp_vec FOR {vector} LIMIT 4) SCORE AS score "
        "RETURN n.key AS key, score ORDER BY score DESC"
    )
    vector = graph.scalar("MATCH (n:SmokeItem {key: 'a'}) RETURN n.fastrp")
    rows = _wait_for(graph, search.format(vector="$v"), len(ITEMS), v=vector)
    ok = written == len(ITEMS) and len(rows) == len(ITEMS) and rows[0]["score"] > 0.99
    checks = [
        expect("gds.fastrp_write_searchable_by_vector_index", ok,
               f"{written} properties written as {stored}; SEARCH returned {len(rows)} rows"),
        _attempt("vector_search.vector_from_matched_node", lambda: info(
            "vector_search.vector_from_matched_node",
            f"{len(graph.query('MATCH (q:SmokeItem {key: $key}) ' + search.format(vector='q.fastrp'), key='a'))} rows "
            "for `MATCH (q) MATCH (n) SEARCH n IN (... FOR q.fastrp ...)`")),
    ]
    # An isolated node gets an all-zero FastRP vector; record whether a cosine index still returns it.
    graph.query("MATCH (n:SmokeItem {key: 'd'}) SET n.fastrp = [i IN range(1, 8) | 0.0]")
    deadline = time.monotonic() + 5
    while len(rows := graph.query(search.format(vector="$v"), v=vector)) == len(ITEMS) and time.monotonic() < deadline:
        time.sleep(0.25)
    checks.append(info("vector_index.zero_vector",
                       f"{len(rows)} of {len(ITEMS)} nodes returned after one vector was set to all zeros"))
    return checks


def smoke(settings: Settings) -> list[Check]:
    with connect(settings) as graph:
        _cleanup(graph)
        try:
            checks = [_attempt("versions", lambda: _versions(graph)),
                      _attempt("default_language", lambda: _default_language(graph))]
            _setup(graph)
            checks += _vector_checks(graph)
            checks.append(_attempt("fulltext_search", lambda: _fulltext_search(graph)))
            checks += _explain_types(graph)
            checks.append(_attempt("explain.unknown_label_type_property_notifications",
                                   lambda: _explain_unknown_tokens(graph)))
            checks.append(_attempt("constraint_error", lambda: _constraint_error(graph)))
            checks += _call_in_transactions(graph)
            checks += _gds_fastrp_checks(graph)
        finally:
            _cleanup(graph)
        leftovers = graph.scalar("MATCH (n:SmokeItem|SmokeBatch) RETURN count(n)") + len(
            graph.query("SHOW INDEXES YIELD name WHERE name STARTS WITH 'smoke_' RETURN name")
        )
        checks.append(expect("cleanup", leftovers == 0, f"{leftovers} smoke objects left"))
    return checks
