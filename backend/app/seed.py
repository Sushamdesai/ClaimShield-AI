"""Deterministic synthetic ledger. All demo identities and entities are isolated from real claims."""
import gzip
import json
import logging
import threading
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import func, select
from . import semantic
from .db import SessionLocal
from .models import AnalysisSnapshot, Claim, Evidence, Event, Note, User

from .synthetic import ASSETS, CUSTOMER_COUNT, case_note, evidence_record, person, synthetic_claims

_SEED_LOCK = threading.Lock()
_PROJECTION_LOCK = threading.Lock()
_projected = False
log = logging.getLogger(__name__)


def seed_demo(session):
    with _SEED_LOCK:
        if session.get(Claim, "CS-1001"):
            return {"claims": session.scalar(select(func.count()).select_from(Claim).where(Claim.demo.is_(True))),
                    "customers": CUSTOMER_COUNT, "vehicles": CUSTOMER_COUNT}
        book = list(synthetic_claims())
        session.add_all([User(id=f"demo-client-{i:04}", name=person(i), email=f"client-{i}@claimshield.invalid",
                              password_hash="!", role="customer", demo=True) for i in range(CUSTOMER_COUNT)])
        for role, name in [("investigator", "Alex Rivera"), ("adjuster", "Jordan Bell")]:
            session.add(User(id=f"demo-{role}", email=f"{role}@claimshield.invalid", password_hash="!",
                             role=role, name=name, demo=True))
        session.flush()
        report_path = ASSETS / "reports.json.gz"
        with gzip.open(report_path, "rt", encoding="utf-8") as f:
            reports = json.load(f)
        session.add_all([Claim(**c, analysis=reports.get(c["id"])) for c in book])
        session.flush()
        for i, c in enumerate(book):
            key = c["id"]
            if ev := evidence_record(i, key):
                session.add(Evidence(**ev))
            session.add(Note(id=f"{key}-N1", claim_id=key, author="Alex Rivera", body=case_note(c),
                             created_at=c["updated_at"]))
            for j, (action, text) in enumerate([("submitted", c["description"]), ("intake_review", case_note(c))]):
                session.add(Event(id=f"{key}-T{j}", claim_id=key, actor=c["claimant"] if not j else "Alex Rivera",
                                  action=action, detail=text, created_at=c["created_at"] + timedelta(minutes=j)))
            if report := reports.get(key):
                event_id = f"{key}-analysis"
                session.add(Event(id=event_id, claim_id=key, actor="ClaimShield", action="analysis_complete",
                                  detail=f"Initial review: {report['level']} priority, {report['score']}/100.",
                                  created_at=c["updated_at"]))
                session.add(AnalysisSnapshot(id=event_id, claim_id=key, result=report, created_at=c["updated_at"]))
            if c["status"] == "closed":
                session.add(Event(id=f"{key}-closed", claim_id=key, actor="Jordan Bell", action="decision",
                                  detail="Closed after documented adjuster review.", created_at=c["updated_at"]))
        session.commit()
        return {"claims": len(book), "customers": CUSTOMER_COUNT, "vehicles": CUSTOMER_COUNT}


def project_demo():
    global _projected
    if not _PROJECTION_LOCK.acquire(blocking=False):
        return
    try:
        if _projected:
            return
        cursor = ""
        while True:
            with SessionLocal() as session:
                rows = session.scalars(select(Claim).where(Claim.demo.is_(True), Claim.id > cursor)
                                       .order_by(Claim.id).limit(160)).all()
                if not rows:
                    break
                batch = [{col.name: getattr(c, col.name) for col in Claim.__table__.columns} for c in rows]
                cursor = rows[-1].id
                notes = defaultdict(list)
                for n in session.scalars(select(Note).where(Note.claim_id.in_([c.id for c in rows]))):
                    notes[n.claim_id].append({"id": n.id, "kind": "note", "text": n.body})
            # External model and network calls run outside the SQLite read transaction.
            if semantic.neo4j_enabled():
                semantic.sync_many([(c, c.get("assigned_to") or "") for c in batch])
            records = []
            for c in batch:
                documents = notes[c["id"]]
                for a in (c.get("analysis") or {}).get("artifacts", []):
                    if a.get("text"):
                        documents.append({"id": a["id"], "kind": a["kind"], "text": a["text"]})
                records.extend(semantic.records_for(c, documents))
            semantic.upsert_records(records)
        _projected = bool(cursor)
    except Exception:
        log.exception("Demo projection interrupted; opening demo mode retries the idempotent projection")
    finally:
        _PROJECTION_LOCK.release()
