"""HTTP contract tests run against isolated SQLite with adapters replaced at their process boundaries."""
import io
import wave
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.orm import sessionmaker

from app import auth, db as database, main, seed
from app.models import AnalysisSnapshot, Claim, Event, Evidence, Note, User


CLAIM = {
    "claimant": "Charlie Ives", "phone": "+1 202 555 0100", "address": "9 Elm Street",
    "vehicle": "Van A", "repair_shop": "East St. Repairs", "incident_type": "Collision",
    "location": "Portland", "amount": 2450, "description": "A parked car was struck on the rear side.", "injury": False,
}
RESULT = {"score": 92, "level": "Critical", "recommendation": "SIU Investigation", "iterations": 2,
          "agents": [{"name": "Intake", "evidence": ["statement"], "reasoning": "Checked record",
                      "confidence": .9, "recommendation": "Review evidence"}],
          "summary": "Claim reviewed", "signals": ["duplicate evidence"],
          "artifacts": [{"id": "document1", "text": "Independent estimate", "kind": "document"}]}


@pytest.fixture()
def api(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/test.db", connect_args={"check_same_thread": False})
    Session = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    monkeypatch.setenv("JWT_SECRET", "isolated-test-secret-with-32-bytes-minimum")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.delenv("NEO4J_URI", raising=False)
    auth.signing_key.cache_clear()

    def local_session():
        with Session() as session:
            yield session

    main.app.dependency_overrides[database.get_db] = local_session
    monkeypatch.setattr(seed, "seed_demo", lambda _: {})
    monkeypatch.setattr(seed, "project_demo", lambda: None)
    monkeypatch.setattr(main.semantic, "index_claim", lambda *_: None)
    monkeypatch.setattr(main.semantic, "delete_claim", lambda *_: None)
    monkeypatch.setattr(main.semantic, "search_claim", lambda *_: [{"kind": "claim", "text": "Estimate", "score": 0.7}])
    captured = {}

    def fake_workflow(claim, evidence, context, progress_callback=None):
        captured.update(claim=claim, evidence=evidence, context=context)
        if progress_callback:
            progress_callback("intake", "started")
            progress_callback("intake", "completed")
        return RESULT

    monkeypatch.setattr(main.workflow, "analyze", fake_workflow)
    with TestClient(main.app) as client:
        tokens = {}
        with Session() as session:
            for role in ("manager", "investigator", "adjuster", "customer", "other", "demo"):
                user = User(id=role, email=f"{role}@example.org", name=role.title(),
                            role={"other": "customer", "demo": "manager"}.get(role, role), password_hash="!", demo=role == "demo")
                session.add(user)
                session.flush()
                tokens[role] = {"Authorization": "Bearer " + auth.session_info(user)["access_token"]}
            session.commit()

        def request(method, path, role="customer", **kwargs):
            headers = {**tokens[role], **kwargs.pop("headers", {})}
            return client.request(method, "/api" + path, headers=headers, **kwargs)

        def claim(role="customer", **changes):
            response = request("POST", "/claims", role, json=CLAIM | changes)
            assert response.status_code == 201, response.text
            return response.json()["id"]

        yield SimpleNamespace(client=client, req=request, claim=claim, session=Session, captured=captured)
    main.app.dependency_overrides.clear()
    auth.signing_key.cache_clear()
    engine.dispose()


def test_auth(api, monkeypatch):
    c = api.client
    assert c.get("/api/health").json()["status"] == "ok"
    assert c.get("/api/claims").status_code == 401
    assert c.get("/api/claims", headers={"Authorization": "Bearer edited"}).status_code == 401
    bad_sub = jwt.encode({"sub": "absent", "iat": 1, "exp": 9999999999, "iss": "claimshield", "aud": "claimshield-web"},
                         auth.signing_key(), algorithm="HS256")
    assert c.get("/api/auth/me", headers={"Authorization": "Bearer " + bad_sub}).status_code == 401
    user = {"email": " Alex@Example.Org ", "name": " Alex ", "password": "a sufficiently long password"}
    response = c.post("/api/auth/register", json=user)
    assert response.status_code == 201
    identity = response.json()
    assert identity["user"]["role"] == "customer" and identity["user"]["name"] == "Alex"
    assert c.post("/api/auth/register", json=user).status_code == 409
    assert c.post("/api/auth/register", json=user | {"email": "someone@demo.invalid"}).status_code == 422
    assert c.post("/api/auth/register", json=user | {"role": "manager"}).status_code == 422
    assert c.post("/api/auth/register", json=user | {"email": "aa!"}).status_code == 422
    assert c.post("/api/auth/register", json=user | {"name": " "}).status_code == 422
    credentials = {"email": "alex@example.org", "password": user["password"]}
    assert c.post("/api/auth/login", json=credentials).json()["user"]["id"] == identity["user"]["id"]
    assert c.post("/api/auth/login", json=credentials | {"password": "wrong"}).status_code == 401
    assert c.post("/api/auth/login", json=credentials | {"email": "nobody@example.org"}).status_code == 401
    assert c.get("/api/auth/me", headers={"Authorization": "Bearer " + identity["access_token"]}).json() == identity["user"]
    demo = c.post("/api/auth/demo").json()
    assert c.post("/api/auth/demo").json()["user"]["id"] == demo["user"]["id"]
    assert c.post("/api/auth/login", json={"email": demo["user"]["email"], "password": "!"}).status_code == 401
    monkeypatch.setenv("DEMO_MODE", "false")
    assert c.post("/api/auth/demo").status_code == 403
    assert c.get("/api/auth/me", headers={"Authorization": "Bearer " + demo["access_token"]}).status_code == 401


def test_lifecycle(api):
    key, other = api.claim(), api.claim("other")
    demo = api.claim("demo")
    prefix = f"/claims/{key}"
    f = {"file": ("../proof.txt", b"Independent repair estimate.", "text/plain")}
    assert api.req("POST", f"/claims/{other}/evidence", "manager", files=f).status_code == 201
    assert api.req("POST", f"/claims/{demo}/evidence", "demo", files=f).status_code == 201
    response = api.req("POST", prefix + "/evidence", files=f)
    evidence = response.json()
    assert response.status_code == 201 and evidence["name"] == "proof.txt" and "path" not in evidence
    assert api.req("GET", f"/evidence/{evidence['id']}/content").content == f["file"][1]
    assert api.req("GET", f"/evidence/{evidence['id']}/content", "other").status_code == 404
    assert api.req("GET", "/evidence/no-such-id/content").status_code == 404
    assert api.req("GET", f"/evidence/{evidence['id']}/preview").status_code == 415
    assert api.req("POST", prefix + "/notes", "manager", json={"body": "Staff-only referral"}).status_code == 201
    assert api.req("GET", prefix + "/search?q=estimate", "adjuster").json()[0]["kind"] == "claim"
    assert api.req("GET", "/copilot/" + key + "/search?q=%20", "manager").status_code == 422
    assert api.req("GET", "/graph/" + key, "manager").json()["nodes"][0]["id"] == key
    report = api.req("POST", prefix + "/analyze", "manager")
    assert report.json() == RESULT
    progress = api.req("GET", prefix + "/analysis-progress", "manager")
    assert progress.status_code == 200
    assert progress.json()["status"] == "completed"
    assert progress.json()["completed_agents"] == [main.workflow.INTAKE]
    assert [event["state"] for event in progress.json()["events"]][-3:] == [
        "started", "completed", "completed"
    ]
    assert api.req("GET", prefix + "/analysis-progress", "other").status_code == 404
    ctx = api.captured["context"]
    assert [c["id"] for c in ctx["previous_claims"]] == [other]
    assert ctx["duplicate_evidence"] == [f"{evidence['sha256']} · proof.txt also attached to {other}"]
    assert ctx["notes"] == ["Staff-only referral"]
    assert ctx["graph"]["nodes"] and ctx["semantic_matches"]
    assert api.req("POST", prefix + "/analyze").json() == {"claim_id": key, "status": "analysis_complete"}
    assert api.req("GET", "/investigators", "manager").json()[0]["id"] == "investigator"
    assert api.req("POST", prefix + "/assign", "manager", json={"investigator_id": "manager"}).status_code == 422
    assert api.req("POST", prefix + "/assign", "investigator", json={"investigator_id": "investigator"}).status_code == 403
    assigned = api.req("POST", prefix + "/assign", "adjuster", json={"investigator_id": "investigator"})
    assert assigned.json()["assigned_to"] == "investigator"
    params = "?q=Charlie&level=Critical&assigned_to=investigator&status=open&limit=1"
    for path in ["/fraud/alerts", "/investigation/queue", "/claims"]:
        listing = api.req("GET", path + params, "manager")
        assert listing.headers["X-Total-Count"] == "1"
        assert listing.json()[0]["id"] == key
    assert api.req("GET", "/claims?offset=100", "manager").json() == []
    assert api.req("GET", "/claims?level=Critical").status_code == 403
    assert api.req("GET", "/claims?q=%25").json() == []
    decision = {"decision": "Approve", "reason": "Independent estimate verified."}
    assert api.req("POST", prefix + "/decision", "investigator", json=decision).status_code == 403
    assert api.req("POST", prefix + "/decision", "manager", json=decision).json()["status"] == "closed"
    staff = api.req("GET", f"/copilot/{key}/report", "manager").json()
    assert staff["notes"][0]["body"] == "Staff-only referral"
    assert [e["action"] for e in staff["history"]] == ["submitted", "evidence_uploaded", "note_added", "analysis_complete",
                                                       "analysis_complete", "assigned", "decision"]
    assert staff["analysis"]["score"] == 92
    saved_ids = [e["report_id"] for e in staff["history"] if "report_id" in e]
    assert len(set(saved_ids)) == 2
    archive_path = f"/copilot/{key}/reports/{saved_ids[0]}"
    assert api.req("GET", archive_path, "manager").json()["score"] == 92
    assert api.req("GET", archive_path).status_code == 403
    assert api.req("GET", archive_path, "demo").status_code == 404
    assert api.req("GET", f"/copilot/{key}/reports/missing", "manager").status_code == 404
    visible = api.req("GET", prefix).json()
    assert visible["analysis"] is None and visible["notes"] == [] and not visible["score"]
    assert all(not e["detail"] for e in visible["history"])
    assert api.req("GET", prefix, "other").status_code == 404
    assert api.req("GET", prefix, "demo").status_code == 404
    assert api.req("GET", "/claims/" + demo, "manager").status_code == 404
    for url in (prefix + "/graph", prefix + "/report", prefix + "/search?q=estimate", "/fraud/alerts", "/investigation/queue"):
        assert api.req("GET", url).status_code == 403
    dash = api.req("GET", "/dashboard", "manager").json()
    assert (dash["open_claims"], dash["closed_claims"], dash["total_claims"], dash["risk_levels"]["Critical"],
            dash["fraud_alerts"], dash["total_analyzed"], dash["unknown"]) == (1, 1, 2, 1, 1, 1, 1)
    assert dash["activity"][-1]["closed"] == 1 and dash["activity"][-1]["submitted"] == 2
    assert api.req("GET", "/dashboard").json()["fraud_alerts"] == 0


def test_claim_title_is_saved_returned_and_searchable(api):
    title = "Kitchen water damage"
    claim_id = api.claim("manager", claimant="Maya Patel", claim_title=title)

    detail = api.req("GET", f"/claims/{claim_id}", "manager").json()
    assert detail["claim_title"] == title
    results = api.req("GET", "/claims?q=Kitchen%20water", "manager").json()
    assert [row["id"] for row in results] == [claim_id]


def test_claim_title_migration_preserves_existing_rows(tmp_path):
    legacy_engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with legacy_engine.begin() as connection:
        connection.execute(text("CREATE TABLE claims (id VARCHAR PRIMARY KEY)"))
        connection.execute(text("INSERT INTO claims (id) VALUES ('old-claim')"))

    database.ensure_claim_title_column(legacy_engine)

    with legacy_engine.connect() as connection:
        row = connection.execute(
            text("SELECT id, claim_title FROM claims WHERE id = 'old-claim'")
        ).one()
    assert row == ("old-claim", "")
    legacy_engine.dispose()


def test_claims_registry_lists_image_evidence_claims_first(api):
    with_image = api.claim("manager", claimant="Image evidence claim")
    image = io.BytesIO()
    Image.new("RGB", (100, 100), (30, 60, 90)).save(image, format="PNG")
    uploaded = api.req(
        "POST",
        f"/claims/{with_image}/evidence",
        "manager",
        files={"file": ("damage.png", image.getvalue(), "image/png")},
    )
    assert uploaded.status_code == 201

    without_image = api.claim("manager", claimant="Newer claim without image")
    with api.session() as session:
        session.execute(
            update(Claim)
            .where(Claim.id == with_image)
            .values(updated_at=datetime(2000, 1, 1))
        )
        session.commit()

    response = api.req("GET", "/claims?limit=2", "manager")
    assert [row["id"] for row in response.json()] == [with_image, without_image]


def test_claim_speech_is_staff_only_and_returns_audio(api, monkeypatch):
    claim_id = api.claim("manager")
    with api.session() as session:
        session.execute(
            update(Claim)
            .where(Claim.id == claim_id)
            .values(analysis={"summary": "A synthetic claim summary."})
        )
        session.commit()

    spoken = []
    monkeypatch.setattr(
        main.elevenlabs,
        "synthesize_speech",
        lambda text: spoken.append(text) or b"synthetic mp3",
    )
    response = api.req("POST", f"/claims/{claim_id}/speech", "manager")

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.headers["cache-control"] == "no-store"
    assert response.content == b"synthetic mp3"
    assert spoken == ["A synthetic claim summary."]
    assert api.req("POST", f"/claims/{claim_id}/speech", "customer").status_code == 403


def test_video_upload_streams_size_validates_and_stores(api, tmp_path, monkeypatch):
    claim_id = api.claim("manager")
    other_claim = api.claim("other")
    import av
    import numpy as np

    video_path = tmp_path / "synthetic.mp4"
    with av.open(str(video_path), mode="w", format="mp4") as output:
        stream = output.add_stream("mpeg4", rate=1)
        stream.width = 360
        stream.height = 360
        stream.pix_fmt = "yuv420p"
        frame = av.VideoFrame.from_ndarray(
            np.zeros((360, 360, 3), dtype=np.uint8), format="rgb24"
        )
        for packet in stream.encode(frame):
            output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
    video_bytes = video_path.read_bytes()
    item = None
    for selected_claim, role in ((claim_id, "manager"), (other_claim, "other")):
        response = api.req(
            "POST",
            f"/claims/{selected_claim}/video?filename=incident.mp4",
            role,
            content=video_bytes,
            headers={"Content-Type": "video/mp4"},
        )
        assert response.status_code == 201
        if selected_claim == claim_id:
            item = response.json()
    assert item and item["mime"] == "video/mp4" and item["size"] == len(video_bytes)
    preview = api.req("GET", f"/evidence/{item['id']}/preview", "manager")
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(preview.content)) as thumbnail:
        assert thumbnail.width <= 480 and thumbnail.height <= 320
    assert api.req("GET", f"/evidence/{item['id']}/preview", "other").status_code == 404
    with api.session() as session:
        evidence = session.get(Evidence, item["id"])
        assert Path(evidence.path).read_bytes() == video_bytes
        assert session.scalar(select(Event).where(
            Event.claim_id == claim_id, Event.action == "evidence_uploaded"
        ))

    wrong_type = api.req(
        "POST",
        f"/claims/{claim_id}/video?filename=incident.mp4",
        "manager",
        content=b"synthetic",
        headers={"Content-Type": "video/webm"},
    )
    assert wrong_type.status_code == 415
    unauthenticated = api.client.post(
        f"/api/claims/{claim_id}/video?filename=incident.mp4",
        content=b"synthetic",
    )
    assert unauthenticated.status_code == 401

    assert api.req("POST", f"/claims/{claim_id}/analyze", "manager").status_code == 200
    assert any("also attached to" in item for item in api.captured["context"]["duplicate_evidence"])

    monkeypatch.setattr(main, "MAX_VIDEO_UPLOAD", 4)
    too_large = api.req(
        "POST",
        f"/claims/{claim_id}/video?filename=incident.mp4",
        "manager",
        content=b"12345",
        headers={"Content-Type": "video/mp4"},
    )
    assert too_large.status_code == 413


def test_delete_claim_cleans_dependents_and_respects_portfolios(api):
    claim_id = api.claim()
    uploaded = api.req(
        "POST",
        f"/claims/{claim_id}/evidence",
        files={"file": ("estimate.txt", b"Repair estimate.", "text/plain")},
    )
    with api.session.begin() as session:
        evidence = session.scalar(select(Evidence).where(Evidence.id == uploaded.json()["id"]))
        evidence_path = evidence.path
        session.add(Note(claim_id=claim_id, author="Customer", body="Please correct this claim."))
        session.add(Event(claim_id=claim_id, actor="Customer", action="submitted", detail="Submitted"))
        session.add(AnalysisSnapshot(claim_id=claim_id, result=RESULT))

    assert api.req("DELETE", f"/claims/{claim_id}", "other").status_code == 404
    assert api.req("DELETE", f"/claims/{claim_id}", "demo").status_code == 404
    response = api.req("DELETE", f"/claims/{claim_id}")
    assert response.status_code == 204
    assert not Path(evidence_path).exists()
    with api.session() as session:
        assert session.get(Claim, claim_id) is None
        for model in (Evidence, Note, Event, AnalysisSnapshot):
            assert session.scalar(select(model).where(model.claim_id == claim_id)) is None


def test_customer_cannot_delete_reviewed_claim_but_staff_can(api):
    reviewed = api.claim()
    with api.session.begin() as session:
        row = session.get(Claim, reviewed)
        row.status = "in_review"
        row.analysis = {"score": 10}
    assert api.req("DELETE", f"/claims/{reviewed}").status_code == 409
    assert api.req("GET", f"/claims/{reviewed}").status_code == 200
    assert api.req("DELETE", f"/claims/{reviewed}", "manager").status_code == 204


def test_errors_and_retry(api, monkeypatch):
    def unavailable(*args):
        if len(args) > 3 and callable(args[3]):
            args[3]("fraud", "started")
        raise RuntimeError("service down")

    monkeypatch.setenv("NEO4J_URI", "bolt://unavailable:7687")
    monkeypatch.setattr(main.semantic, "index_claim", unavailable)
    monkeypatch.setattr(main.semantic, "sync_graph", unavailable)
    monkeypatch.setattr(seed, "project_demo", unavailable)
    assert api.client.post("/api/auth/demo").status_code == 200
    key = api.claim()
    prefix = "/claims/" + key
    assert api.req("GET", prefix + "/graph", "manager").status_code == 200
    assert api.req("GET", prefix + "/search?q=repair", "manager").status_code == 503
    assert api.req("POST", prefix + "/assign", "manager", json={"investigator_id": "investigator"}).status_code == 200
    assert api.req("POST", prefix + "/notes", "manager", json={"body": "On file"}).status_code == 201
    assert api.req("POST", prefix + "/analyze", "manager").json()["score"] == 92
    monkeypatch.setattr(main.workflow, "analyze", unavailable)
    assert api.req("POST", prefix + "/analyze").status_code == 503
    progress = api.req("GET", prefix + "/analysis-progress", "manager").json()
    assert progress["status"] == "failed"
    assert progress["failed_agent"] == main.workflow.FRAUD

    def concurrent_change(*args):
        with api.session.begin() as session:
            session.execute(update(Claim).where(Claim.id == key).values(status="escalated"))
        return RESULT

    monkeypatch.setattr(main.workflow, "analyze", concurrent_change)
    assert api.req("POST", prefix + "/analyze").status_code == 409
    assert api.req("GET", prefix).json()["status"] == "escalated"


def test_sqlite_graph_detects_rings_and_keeps_portfolios_separate(api):
    shared = {
        "phone": "+1 (202) 555-0199",
        "address": "  9 Elm Street, Portland ",
        "repair_shop": "Harbor Collision",
    }
    first = api.claim("customer", **shared)
    second = api.claim("other", **(shared | {"phone": "1-202-555-0199"}))
    demo_claim = api.claim("demo", **shared)
    with api.session.begin() as session:
        session.get(Claim, first).analysis = {"score": 90, "level": "Critical"}
        session.get(Claim, second).analysis = {"score": 60, "level": "High"}

    rings = api.req("GET", "/graph/rings", "manager").json()
    assert len(rings) == 1
    ring = rings[0]
    assert ring["member_count"] == 2 and ring["claim_count"] == 2
    assert ring["avg_fraud_score"] == 75 and ring["severity"] == "High"
    assert ring["related_repair_shops"] == ["Harbor Collision"]
    assert {item["type"] for item in ring["shared_indicators"]} == {"phone", "address"}

    overview = api.req("GET", "/graph?fraud_only=true&limit=1", "manager").json()
    assert overview["engine"] == "sqlite" and overview["truncated"]
    assert overview["stats"]["ring_count"] == 1
    assert demo_claim not in {node["id"] for node in overview["nodes"]}
    full_graph = api.req("GET", "/graph?limit=3", "manager").json()
    assert full_graph["stats"]["claim_count"] == 2
    assert full_graph["stats"]["displayed_claim_count"] == 2

    subgraph = api.req("GET", "/graph/ring/" + ring["id"], "manager").json()
    assert {node["id"] for node in subgraph["nodes"]} >= {first, second}
    assert any(edge["label"] == "SHARED_PHONE" for edge in subgraph["edges"])
    claim_graph = api.req("GET", "/graph/claim/" + first, "manager").json()
    assert claim_graph["nodes"][0]["id"] == first
    assert any(edge["label"] == "CONTACT_PHONE" for edge in claim_graph["edges"])
    assert api.req("GET", "/graph/rings").status_code == 403
    assert api.req("GET", "/graph/ring/missing", "manager").status_code == 404


def test_supported_uploads_and_limits(api, monkeypatch):
    key = api.claim()

    def upload(data, mime, name):
        return api.req("POST", f"/claims/{key}/evidence", files={"file": (name, data, mime)})

    image = io.BytesIO()
    Image.new("RGB", (12, 9)).save(image, format="PNG")
    audio = io.BytesIO()
    with wave.open(audio, "wb") as f:
        f.setparams((1, 2, 8000, 0, "NONE", "uncompressed"))
        f.writeframes(b"\0\0" * 80)
    document = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(88, 88)
    writer.write(document)
    for data, mime, name in [(image.getvalue(), "image/png", "photo.png"), (audio.getvalue(), "audio/x-wav", "a.wav"),
                             (document.getvalue(), "application/pdf", "estimate.pdf")]:
        assert upload(data, mime, name).status_code == 201
    for data, mime in [(b"", "text/plain"), (image.getvalue(), "image/jpeg"), (b"bad", "application/pdf"),
                       (b"bad", "audio/mpeg"), (b"\0\0", "text/plain")]:
        assert upload(data, mime, "bad").status_code == 422
    assert upload(audio.getvalue(), "video/mp4", "video.mp4").status_code == 415
    assert upload(audio.getvalue(), "audio/mpeg", "mismatch.mp3").status_code == 422
    pdf = io.BytesIO()
    writer.encrypt("locked")
    writer.write(pdf)
    assert upload(pdf.getvalue(), "application/pdf", "encrypted.pdf").status_code == 422
    monkeypatch.setattr(main, "MAX_UPLOAD", 10)
    assert upload(b"a" * 11, "text/plain", "limit.txt").status_code == 413
    assert upload(b"a" * 100000, "text/plain", "large.txt").status_code == 413
    with api.session.begin() as session:
        row = session.scalar(select(Evidence).where(Evidence.claim_id == key))
        row.path, eid = "/no/such/test/path", row.id
    assert api.req("GET", f"/evidence/{eid}/content").status_code == 404


def test_secret_storage_and_hashes(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DATA_DIR", tmp_path)
    monkeypatch.delenv("JWT_SECRET", raising=False)
    auth.signing_key.cache_clear()
    secret = auth.signing_key()
    auth.signing_key.cache_clear()
    assert auth.signing_key() == secret and len(secret) >= 32
    assert (tmp_path / ".jwt-secret").stat().st_mode & 0o077 == 0
    monkeypatch.setenv("JWT_SECRET", "short")
    auth.signing_key.cache_clear()
    with pytest.raises(RuntimeError):
        auth.signing_key()
    assert not auth.verify_password("something", "!")
    assert not auth.verify_password("something", "scrypt:>>>")
    auth.signing_key.cache_clear()


def test_staff_cli(api, monkeypatch):
    from unittest.mock import patch
    with api.session() as session:
        monkeypatch.setattr(database, "engine", session.get_bind())
    monkeypatch.setattr(database, "SessionLocal", api.session)
    monkeypatch.setattr("sys.argv", ["auth", "staff@claims.example", "--name", "New Manager", "--role", "manager"])
    with patch("getpass.getpass", return_value="secure password entered interactively"):
        auth.create_staff()
        with pytest.raises(SystemExit):
            auth.create_staff()
    assert api.client.post("/api/auth/login", json={"email": "staff@claims.example",
                                                    "password": "secure password entered interactively"}).json()["user"]["role"] == "manager"


def test_staff_intake_keeps_distinct_customers_and_matches_normalized_contacts(api):
    prefix = "/claims/"
    first = api.claim("adjuster", claimant="Sam Lane", phone="+1 (202) 555-0100",
                      address="9 Oak", repair_shop="North", vehicle="Red")
    second = api.claim("adjuster", claimant="Sam Lane", phone="1.202.555.0100",
                       address="10 Elm", repair_shop="South", vehicle="Green")
    rows = [api.req("GET", prefix + key, "manager").json() for key in [first, second]]
    assert rows[0]["customer_id"] != rows[1]["customer_id"]
    assert all(row["customer_id"] != "adjuster" and row["history"][0]["actor"] == "Adjuster" for row in rows)
    assert api.req("POST", prefix + first + "/analyze", "manager").status_code == 200
    assert second in [c["id"] for c in api.captured["context"]["previous_claims"]]
    for role, email, expected in [("customer", "other@example.org", 403), ("customer", "customer@example.org", 403),
                                  ("manager", "investigator@example.org", 422), ("manager", "missing@example.org", 422),
                                  ("demo", "customer@example.org", 422), ("manager", "invalid!", 422)]:
        res = api.req("POST", "/claims", role, json=CLAIM | {"customer_email": email})
        assert res.status_code == expected, res.text
    linked = api.claim("manager", customer_email="OTHER@example.org")
    assert api.req("GET", prefix + linked, "other").json()["customer_id"] == "other"
    assert api.req("GET", prefix + linked, "customer").status_code == 404


def test_concierge_authenticated_turns_then_explicit_confirmation(api):
    route = "/claims/intake/turn"
    assert api.client.post("/api" + route, json={}).status_code == 401
    def turn(draft=None, message="", field=None, role="customer"):
        response = api.req("POST", route, role, json={"draft": draft or {}, "message": message, "field": field})
        assert response.status_code == 200, response.text
        return response.json()

    greeting = turn()
    assert greeting["field"] == "description" and greeting["draft"] == {}
    report = "I'm Maya Patel. My parked sedan was rear-ended in Portland. Estimated damage is $2,450. Nobody was hurt."
    ready = turn(message=report)
    assert ready["ready"] and ready["field"] is None
    assert ready["draft"] == {"claimant": "Maya Patel", "incident_type": "Rear impact", "location": "Portland",
                              "amount": 2450, "description": report, "injury": False}
    assert {e["field"] for e in ready["explanation"]} == set(ready["draft"])
    for item in ready["explanation"]:
        assert item["evidence"] in report and item["reasoning"] and item["recommendation"] and 0 < item["confidence"] <= 1
    assert api.req("GET", "/claims").json() == []
    assert api.req("POST", "/claims", json=ready["draft"]).status_code == 201

    other = turn(message="Our vehicle was sideswiped.")
    assert other["field"] == "claimant"
    for answer, next_field in [("Alex Lee", "location"), ("South Austin", "amount"), ("1200.50", "injury"),
                               ("I don't know", "injury"), ("No, everyone is okay.", None)]:
        other = turn(other["draft"], answer, other["field"])
        assert other["field"] == next_field
    assert other["ready"] and other["draft"]["injury"] is False and other["draft"]["amount"] == 1200.50
    revised = turn(other["draft"], "Yes", "injury")
    assert revised["draft"]["injury"] is True
    uncertain = turn(revised["draft"], "I'm not sure", "injury")
    assert uncertain["field"] == "injury" and "injury" not in uncertain["draft"]
    assert len(api.req("GET", "/claims").json()) == 1


def test_concierge_ambiguity_validation_and_role_boundaries(api):
    route = "/claims/intake/turn"
    def send(body, role="customer"):
        return api.req("POST", route, role, json=body)

    for body in [{"draft": {"assigned_to": "manager"}}, {"draft": {"amount": -5}}, {"message": "a"*4001},
                 {"draft": {"claimant": "C"*121}}, {"field": "role"}, {"draft": {"customer_email": "bad email"}}]:
        assert send(body).status_code == 422
    assert send({"draft": {"customer_email": "someone@example.com"}}).status_code == 403
    assert send({"draft": {"customer_email": "someone@example.com"}}, "manager").status_code == 200
    doc = send({"message": "Name: Renée Diaz; location: brookfield; incident type: water intrusion; "
                           "description: A leak soaked the floor; amount: 5500; injury: yes"}).json()
    assert doc["ready"] and doc["draft"]["claimant"] == "Renée Diaz"
    assert doc["draft"]["incident_type"] == "water intrusion" and doc["draft"]["injury"] is True
    multi = send({"message": "I was hit. One quote is $700, the other is $900. I was not hurt but my passenger was injured."}).json()
    assert "amount" not in multi["draft"] and "injury" not in multi["draft"]
    assert "injury" not in send({"message": "Injury: yes; injury: no"}).json()["draft"]
    for message in ["maybe", "skip", "I don't know", "   "]:
        answer = send({"field": "description", "message": message}).json()
        assert answer["field"] == "description"
    assert "amount" not in send({"field": "amount", "message": "$1000000001"}).json()["draft"]
    assert "amount" not in send({"field": "amount", "message": "-10"}).json()["draft"]
    plain = send({"message": "The loss estimate is 2,052.30, including labor."}).json()
    assert plain["draft"]["amount"] == 2052.30
    labeled = send({"message": "my name is alex lee. the accident happened in denver. My deductible is $500."}).json()
    assert labeled["draft"]["claimant"] == "alex lee" and labeled["draft"]["location"] == "denver"
    assert "amount" not in labeled["draft"]
    for message, field, expected in [("Collision", "incident_type", "Collision"), ("a fence fell onto my garage", "description", "a fence fell onto my garage")]:
        assert send({"field": field, "message": message}).json()["draft"][field] == expected
