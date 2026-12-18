import hashlib
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app import graph, seed, semantic, synthetic
from app.db import Base
from app.models import Claim, Evidence, Event, Note, User


def test_projection_identity_and_neighbours(monkeypatch):
    claim = next(seed.synthetic_claims())
    pairs = [(claim, "Rivera")]
    client = MagicMock()
    monkeypatch.setattr(semantic, "driver", lambda: client)
    session = client.session.return_value.__enter__.return_value
    session.execute_write.side_effect = lambda callback: callback(MagicMock())
    semantic.graph_schema.cache_clear()
    semantic.sync_graph(claim, "Rivera")
    client.execute_query.assert_called_once()
    rows = list(semantic.links_for(claim, "Rivera"))
    assert {r["kind"] for r in rows} == {"Customer", "Vehicle", "Phone", "RepairShop", "Address", "Investigator"}
    assert {r["key"] for r in rows}.isdisjoint(r["key"] for r in semantic.links_for({**claim, "demo": False}, "Rivera"))
    assert not list(semantic.links_for({"id": "empty"}))
    client.execute_query.return_value = ([{"id": "phone1", "kind": "Phone", "label": "555-0199",
                                         "relation": "CONTACT_PHONE", "peer": "CS-1002",
                                         "peer_relation": "CONTACT_PHONE"}], None, None)
    graph = semantic.graph_for("CS-1001")
    assert {n["id"] for n in graph["nodes"]} == {"CS-1001", "phone1", "CS-1002"}
    assert len(graph["edges"]) == 2
    semantic.graph_schema.cache_clear()


def test_vector_records_chunk_search_and_scopes(monkeypatch):
    model = MagicMock()
    model.get_inputs.return_value = [SimpleNamespace(name="input_ids"), SimpleNamespace(name="attention_mask")]
    model.run.return_value = [np.ones((1, 2, 3))]
    tok = MagicMock()
    tok.encode_batch.return_value = [SimpleNamespace(ids=[1, 2], attention_mask=[1, 1])]
    monkeypatch.setattr(semantic, "encoder", lambda: (tok, model))
    out = semantic.embed(["bumper"])
    assert np.isclose(np.linalg.norm(out), 1)
    c = {"id": "CS-1", "description": "collision", "analysis": {"summary": "investigator brief"}}
    docs = [{"id": "A", "kind": "note", "text": "scratch " * 300}]
    rows = semantic.records_for(c, docs)
    assert len(rows) > 3 and all(r[-1]["claim_id"] == c["id"] for r in rows)
    db = MagicMock()
    db.get.return_value = {"ids": ["old-chunk"], "metadatas": [{}]}
    db.query.return_value = dict(ids=[["k"]], documents=[["collision"]], metadatas=[[rows[0][2]]], distances=[[.2]])
    monkeypatch.setattr(semantic, "collection", lambda: db)
    monkeypatch.setattr(semantic, "embed", lambda texts: [[.2, .4] for _ in texts])
    semantic.index_claim(c, docs)
    db.delete.assert_called_once_with(ids=["old-chunk"])
    assert db.upsert.call_args.kwargs["ids"][0] == "CS-1:claim:intake:0"
    assert semantic.search_claim(c["id"], "impact")[0]["score"] == .8
    assert db.query.call_args.kwargs["where"] == {"claim_id": c["id"]}
    db.get.return_value = {"ids": [r[0] for r in rows], "metadatas": [r[2] for r in rows]}
    semantic.index_claim(c, docs)
    assert db.upsert.call_count == 1


def test_clients_and_encoder(monkeypatch, tmp_path):
    cache = tmp_path / "models"
    monkeypatch.setenv("EMBEDDING_MODEL_DIR", str(cache))
    monkeypatch.setattr(semantic, "Tokenizer", MagicMock())
    monkeypatch.setattr(semantic.ort, "InferenceSession", MagicMock())
    semantic.encoder.cache_clear()
    tok, _ = semantic.encoder()
    tok.enable_padding.assert_called_once()
    monkeypatch.delenv("EMBEDDING_MODEL_DIR")
    monkeypatch.setattr(semantic, "cached_file", lambda *a, **kw: "/test/model")
    semantic.encoder.cache_clear()
    semantic.encoder()
    semantic.encoder.cache_clear()
    for host in ["service", ""]:
        monkeypatch.setenv("CHROMA_HOST", host)
        mock = MagicMock()
        monkeypatch.setattr(semantic.chromadb, "HttpClient" if host else "PersistentClient", mock)
        semantic.collection.cache_clear()
        semantic.collection()
        assert mock.called
    semantic.collection.cache_clear()
    auth = tmp_path / "cred"
    auth.write_text("neo4j/test-password")
    monkeypatch.setenv("NEO4J_AUTH_FILE", str(auth))
    fake = MagicMock()
    monkeypatch.setattr(semantic.GraphDatabase, "driver", fake)
    semantic.driver.cache_clear()
    semantic.driver()
    assert fake.call_args.kwargs["auth"] == ("neo4j", "test-password")
    semantic.driver.cache_clear()


def test_full_demo_seed_projection_and_license_manifest(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/demo.db")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        counts = seed.seed_demo(session)
        assert counts["claims"] >= 1000 and counts["customers"] >= 500
        assert seed.seed_demo(session) == counts
        assert session.scalar(select(func.count()).select_from(Evidence)) == len(synthetic.EVIDENCE)
        assert session.scalar(select(func.count()).select_from(Note)) == counts["claims"]
        assert session.scalar(select(func.count()).select_from(Event)) > 2 * counts["claims"]
        assert session.scalar(select(func.count()).select_from(User)) > 500
        rows = session.scalars(select(Claim).order_by(Claim.id)).all()
        assert len({c.vehicle for c in rows}) >= 500
        assert [c.analysis["level"] for c in rows[:4]] == ["Low", "Medium", "High", "Critical"]
        assert sum(c.analysis["level"] != "Low" for c in rows) >= 100
        users = {user.id: user for user in session.scalars(select(User)).all()}
        rings = graph.detect_fraud_rings(rows, users, "demo")
        assert rings and any(ring["member_count"] >= 3 for ring in rings)
        assert any(ring["related_repair_shops"] for ring in rings)
        portfolio_graph = graph.build_graph(rows, users, "demo", fraud_only=True, limit=50)
        assert portfolio_graph["engine"] == "sqlite" and portfolio_graph["truncated"]
        assert portfolio_graph["stats"]["ring_count"] == len(rings)
    monkeypatch.setattr(seed, "SessionLocal", lambda: Session(engine))
    many = MagicMock()
    monkeypatch.setattr(semantic, "sync_many", many)
    monkeypatch.setattr(semantic, "upsert_records", MagicMock())
    monkeypatch.setattr(seed, "_projected", False)
    monkeypatch.delenv("NEO4J_URI", raising=False)
    seed.project_demo()
    assert not many.called and seed._projected
    monkeypatch.setenv("NEO4J_URI", "bolt://test-neo4j:7687")
    monkeypatch.setattr(seed, "_projected", False)
    seed.project_demo()
    assert many.call_count > 1 and seed._projected
    seed.project_demo()
    assert seed.evidence_record(999, "CS-abc") is None
    for entry in json.loads((seed.ASSETS / "images" / "manifest.json").read_text()):
        img = seed.ASSETS / "images" / entry["file"]
        assert hashlib.sha256(img.read_bytes()).hexdigest() == entry["sha256"]
    assert len(list((seed.ASSETS / "audio").glob("*.wav"))) == 12


def test_network_ground_truth():
    book = list(seed.synthetic_claims())
    files = {book[i]["id"]: seed.evidence_record(i, book[i]["id"]) for i in synthetic.EVIDENCE}
    get = synthetic.scenario_context(book, files)
    assert get(book[0])["duplicate_evidence"] == []
    assert get(book[3])["duplicate_evidence"] == [book[4]["id"]]
    assert sum(p["customer_id"] == book[900]["customer_id"] for p in get(book[900])["previous_claims"]) >= 3
    peers = get(book[2])["previous_claims"]
    assert len({p["customer_id"] for p in peers if p["phone"] == book[2]["phone"]}) == 2


def test_portfolio_distribution_names_and_chronology():
    from collections import Counter
    from datetime import datetime, timezone

    anchor = datetime(2026, 12, 2, 19, tzinfo=timezone.utc)
    claims = list(synthetic.synthetic_claims(anchor))
    assert claims == list(synthetic.synthetic_claims(anchor))
    assert len({row["claimant"] for row in claims}) == synthetic.CUSTOMER_COUNT
    assert len({row["description"] for row in claims}) > 500
    assert len({synthetic.case_note(row) for row in claims}) > 700
    counts = Counter((anchor.date() - row["created_at"].date()).days for row in claims)
    assert len({counts[age] for age in range(30)}) > 8
    assert all(row["created_at"] <= row["updated_at"] <= anchor for row in claims)
    weekends = sum(row["created_at"].weekday() >= 5 for row in claims)
    assert weekends / 2 < (len(claims) - weekends) / 5
    for age, city, peril in synthetic.STORMS:
        assert sum((anchor.date() - row["created_at"].date()).days == age and row["location"] == city
                   and row["incident_type"] == peril for row in claims) >= 10


def test_written_estimates_reproduce_and_score(tmp_path):
    import gzip
    import re
    import runpy

    from app.workflow import _estimate

    script = synthetic.ASSETS.parent / "scripts" / "generate_estimates.py"
    runpy.run_path(str(script))["generate"](tmp_path)
    expected = json.loads(gzip.decompress((synthetic.ASSETS / "reports.json.gz").read_bytes()))
    claims = list(synthetic.synthetic_claims())
    for i in synthetic.ESTIMATE_CASES:
        row = claims[i]
        evidence = synthetic.evidence_record(i, row["id"])
        file = tmp_path / evidence["name"]
        assert evidence["mime"] == "text/plain"
        assert hashlib.sha256(file.read_bytes()).hexdigest() == evidence["sha256"]
        content = file.read_text()
        total = _estimate(content)
        parts = re.findall(r"^  .+?\$\s*([\d,]+\.\d{2})$", content, flags=re.M)
        assert len(parts) == 3 and sum(float(v.replace(",", "")) for v in parts) == total
        assert row["claimant"] in content and row["repair_shop"] in content
        assert (total < row["amount"]) == (i >= 150)
        report = expected[row["id"]]
        assert report["artifacts"][0]["kind"] == "document" and report["artifacts"][0]["ready"]
        assert ("Amount exceeds submitted estimate" in report["signals"]) == (i >= 150)


def test_labels_are_reproducible_and_identify_authored_cases():
    labels = json.loads((synthetic.ASSETS / "scenario_labels.json").read_text())
    assert labels == synthetic.scenario_labels()
    injected = set().union(*(v for k, v in labels.items() if k != "legitimate_featured"))
    assert len(injected) == 246
    assert "CS-1001" not in injected
