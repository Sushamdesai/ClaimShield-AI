"""Rebuildable projections. SQLite owns the claims and the authorization boundary."""
import hashlib
import os
from functools import lru_cache
from pathlib import Path
from threading import Lock

import chromadb
import numpy as np
import onnxruntime as ort
from .weights import cached_file
from neo4j import GraphDatabase
from tokenizers import Tokenizer

_GRAPH_WRITER = Lock()

MODEL = "Xenova/all-MiniLM-L6-v2"
REVISION = "751bff37182d3f1213fa05d7196b954e230abad9"


def neo4j_enabled():
    return bool(os.getenv("NEO4J_URI"))


@lru_cache(maxsize=1)
def encoder():
    def artifact(name, digest):
        local = os.environ.get("EMBEDDING_MODEL_DIR")
        if local:
            return str(Path(local) / name)
        return str(cached_file(MODEL, REVISION, name, digest))
    tokenizer = Tokenizer.from_file(artifact("tokenizer.json", "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0"))
    tokenizer.enable_truncation(max_length=256)
    tokenizer.enable_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    model = ort.InferenceSession(artifact("onnx/model_quantized.onnx", "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1"), options,
                                 providers=["CPUExecutionProvider"])
    return tokenizer, model


def embed(texts):
    tokenizer, model = encoder()
    tokens = tokenizer.encode_batch(texts)
    ids = np.asarray([row.ids for row in tokens], dtype=np.int64)
    mask = np.asarray([row.attention_mask for row in tokens], dtype=np.int64)
    inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
    hidden = model.run(None, {key.name: inputs[key.name] for key in model.get_inputs()})[0]
    pooled = (hidden * mask[..., None]).sum(axis=1) / mask.sum(axis=1, keepdims=True).clip(min=1)
    return (pooled / np.linalg.norm(pooled, axis=1, keepdims=True).clip(min=1e-10)).astype("float32").tolist()


@lru_cache(maxsize=1)
def collection():
    host = os.environ.get("CHROMA_HOST")
    client = (chromadb.HttpClient(host=host, port=int(os.getenv("CHROMA_PORT", "8000")))
              if host else chromadb.PersistentClient(path=str(Path(os.getenv("DATA_DIR", "data")) / "chroma")))
    return client.get_or_create_collection("claimshield_minilm_v1", embedding_function=None,
                                           configuration={"hnsw": {"space": "cosine"}})


def records_for(claim, documents):
    docs = [{"id": "intake", "kind": "claim", "text": str(claim.get("description", ""))}, *documents]
    if (analysis := claim.get("analysis")) and analysis.get("summary"):
        docs.append({"id": "continuity", "kind": "summary", "text": analysis["summary"]})
    records = {}
    for doc in docs:
        content = str(doc.get("text") or "").strip()
        # Short overlapping chunks preserve the tail of long reports within MiniLM's token budget.
        words = content.split()
        for start in range(0, len(words), 90):
            key = f"{claim['id']}:{doc['kind']}:{doc['id']}:{start}"
            chunk = " ".join(words[start:start+110])
            records[key] = (key, chunk, {"claim_id": claim["id"], "kind": doc["kind"],
                             "source_id": str(doc["id"]), "digest": hashlib.sha256(chunk.encode()).hexdigest()})
            if start + 110 >= len(words):
                break
    return list(records.values())


def upsert_records(records):
    db = collection()
    for i in range(0, len(records), 48):
        batch = records[i:i+48]
        ids, texts, metadata = map(list, zip(*batch))
        db.upsert(ids=ids, documents=texts, embeddings=embed(texts), metadatas=metadata)


def index_claim(claim: dict, documents: list[dict]):
    records = records_for(claim, documents)
    db = collection()
    existing = db.get(where={"claim_id": claim["id"]}, include=["metadatas"])
    fingerprints = {key: meta.get("digest") for key, meta in zip(existing["ids"], existing["metadatas"])}
    changed = [r for r in records if fingerprints.get(r[0]) != r[2]["digest"]]
    if changed:
        upsert_records(changed)
    stale = set(existing["ids"]) - {r[0] for r in records}
    if stale:
        db.delete(ids=sorted(stale))


def delete_claim(claim_id: str):
    collection().delete(where={"claim_id": claim_id})
    if neo4j_enabled():
        client = driver()
        with client.session() as session:
            session.execute_write(
                lambda tx: tx.run(
                    "MATCH (c:Claim {id:$id}) OPTIONAL MATCH (c)-[:LINK]->(entity) "
                    "WITH c, collect(entity) AS entities DETACH DELETE c "
                    "WITH entities UNWIND entities AS entity "
                    "WITH entity WHERE entity IS NOT NULL AND NOT (entity)<-[:LINK]-(:Claim) "
                    "DETACH DELETE entity",
                    id=claim_id,
                ).consume()
            )


def search_claim(claim_id: str, query: str):
    result = collection().query(query_embeddings=embed([query]), n_results=5,
                                where={"claim_id": claim_id}, include=["documents", "metadatas", "distances"])
    return [{"id": key, "text": text, "kind": meta["kind"], "source_id": meta["source_id"],
             "score": round(max(0, 1 - float(distance)), 4)}
            for key, text, meta, distance in zip(result["ids"][0], result["documents"][0],
                                                 result["metadatas"][0], result["distances"][0])]


@lru_cache(maxsize=1)
def driver():
    password = os.getenv("NEO4J_PASSWORD")
    if auth_file := os.getenv("NEO4J_AUTH_FILE"):
        password = Path(auth_file).read_text().strip().split("/", 1)[1]
    return GraphDatabase.driver(os.getenv("NEO4J_URI", "bolt://localhost:7687"),
                                auth=(os.getenv("NEO4J_USER", "neo4j"), password) if password else None,
                                connection_timeout=4, max_transaction_retry_time=8)


def links_for(claim, investigator=""):
    scope = "demo" if claim.get("demo") else "operations"
    fields = [("Customer", "FILED_BY", claim.get("customer_id"), claim.get("claimant")),
              ("Vehicle", "INVOLVES", claim.get("vehicle"), claim.get("vehicle")),
              ("RepairShop", "REPAIRED_AT", claim.get("repair_shop"), claim.get("repair_shop")),
              ("Phone", "CONTACT_PHONE", claim.get("phone"), claim.get("phone")),
              ("Address", "CONTACT_ADDRESS", claim.get("address"), claim.get("address")),
              ("Investigator", "ASSIGNED_TO", investigator, investigator)]
    for kind, relation, value, label in fields:
        if not value:
            continue
        norm = " ".join(str(value).lower().split())
        if kind == "Phone":
            norm = "".join(ch for ch in norm if ch.isdigit())
        key = hashlib.sha256(f"{scope}|{kind}|{norm}".encode()).hexdigest()[:24]
        yield {"claim": claim["id"], "key": key, "kind": kind, "label": str(label or value),
               "relation": relation}


@lru_cache(maxsize=1)
def graph_schema():
    driver().execute_query("CREATE CONSTRAINT claimshield_id IF NOT EXISTS "
                           "FOR (n:ClaimsEntity) REQUIRE n.id IS UNIQUE")


def sync_many(pairs):
    client = driver()
    rows = [row for claim, staff in pairs for row in links_for(claim, staff)]
    # Replace outgoing relationships in the same transaction, including stale assignments.
    def write(tx):
        tx.run("UNWIND $ids AS id MERGE (c:ClaimsEntity {id:id}) SET c:Claim, c.label=id, c.kind='Claim' "
               "WITH c OPTIONAL MATCH (c)-[r:LINK]->() DELETE r", ids=[c["id"] for c, _ in pairs]).consume()
        tx.run("UNWIND $rows AS row MATCH (c:ClaimsEntity {id:row.claim}) "
               "MERGE (e:ClaimsEntity {id:row.key}) SET e.kind=row.kind, e.label=row.label "
               "MERGE (c)-[r:LINK {kind:row.relation}]->(e)", rows=rows).consume()
    # Bulk import and interactive assignment may touch the same high-degree nodes.
    with _GRAPH_WRITER:
        graph_schema()
        with client.session() as session:
            session.execute_write(write)


def sync_graph(claim: dict, investigator: str = ""):
    sync_many([(claim, investigator)])


def graph_for(claim_id: str):
    # Cap neighbours per entity so a frequently used shop cannot flood the workspace.
    rows, _, _ = driver().execute_query(
        "MATCH (c:Claim {id:$id})-[r:LINK]->(e) "
        "CALL (c,e) { MATCH (other:Claim)-[s:LINK]->(e) WHERE other <> c "
        "RETURN other.id AS peer, s.kind AS peer_relation ORDER BY peer LIMIT 8 } "
        "RETURN e.id AS id,e.kind AS kind,e.label AS label,r.kind AS relation,peer,peer_relation "
        "UNION ALL MATCH (c:Claim {id:$id})-[r:LINK]->(e) "
        "RETURN e.id AS id,e.kind AS kind,e.label AS label,r.kind AS relation,null AS peer,null AS peer_relation",
        id=claim_id)
    nodes = {claim_id: {"id": claim_id, "label": claim_id, "type": "Claim"}}
    edges = {}
    for row in rows:
        key = row["id"]
        nodes[key] = {"id": key, "label": row["label"], "type": row["kind"]}
        for source, rel in [(claim_id, row["relation"]), (row["peer"], row["peer_relation"])]:
            if source:
                nodes.setdefault(source, {"id": source, "label": source, "type": "Claim"})
                edges[(source, key)] = {"source": source, "target": key, "label": rel}
    return {"nodes": list(nodes.values()), "edges": list(edges.values())}
